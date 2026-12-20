"""Signed MTTR grading on the installed SLA Rescue path. No seeded execution history."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import psycopg
import pytest

from tests.db import test_installed_sla_rescue_pg as installed
from tests.db import test_nexus_signed_goal_decision_proof_pg as signed
from tests.db.test_installed_sla_recommendation_pg import ReviewProbe
from tests.db.test_installed_sla_rescue_pg import ORG, pack_definition  # noqa: F401

REFERENCE = 120


class GradingProbe(signed.FreshserviceTriggerProbe):
    bound = True

    def transport(self, monkeypatch, db, calls):
        super().transport(monkeypatch, db, calls)
        # The existing peer exposes created_at four hours before due_by.
        # Freeze it 30 minutes before dispatch so even the fast resolution follows the write.
        assert db.execute("""UPDATE fixture_source SET due_by=now()+interval '210 minutes'
                             WHERE connector=%s AND ticket='42' AND writes=0""", (installed.CONNECTOR,)).rowcount == 1

    def pending(self, db, run, goal, revision, snapshot):
        ReviewProbe.pending(self, db, run, goal, revision, snapshot)
        self.run = run
        assert "_core_ticket_measurement" in snapshot and "_core_objective_binding" not in snapshot
        contract, = db.execute("SELECT success_metrics->'contract' FROM goals WHERE id=%s AND org_id=%s",
                               (goal, ORG)).fetchone()
        assert contract["environmentId"] == installed.ENV_ID
        assert contract["sourceSystem"] == "freshservice"
        assert contract["verificationRecipe"] == "freshservice-ticket-resolution"
        assert (contract["metricKey"], contract["unit"], contract["direction"]) == ("mttr", "minutes", "decrease")
        assert (contract["target"]["period"], contract["target"]["value"]) == ("week", REFERENCE)
        from app.services.objective_performance_identity import performance_contract_identity

        identity = performance_contract_identity(contract)
        assert identity and db.execute("""SELECT estimated_impact->>'performanceContractId' FROM goal_plans
                                         WHERE id=%s AND goal_id=%s AND org_id=%s""",
                                       (revision, goal, ORG)).fetchone() == (identity,)
        assert signed._plans(db) == [(revision,)] and not signed._votes(db)

    def check_bound(self, client, run, receipt, http, headers, calls, settings):
        from app.services import objective_capability_composer as composer
        from app.services import play_outcome_measurement as measurement
        from app.services.verified_play_learning import deliver_verified_play_learning

        db = client.db
        now = datetime.now(UTC) + timedelta(hours=4)
        assert installed.REVIEWER != installed.REQUESTER
        assert db.execute("SELECT approver_id::text FROM run_approvals WHERE run_id=%s AND status='approved'",
                          (run,)).fetchall() == [(installed.REVIEWER,)]
        assert self.dispatch[0] == receipt and self.dispatch[2:] == ("42", self.source)

        def tick(at=now):
            result = measurement.measure_pending_play_results(client, org_id=ORG, settings=settings, now=at)
            assert not result["measurement_scan_failed"] and not result["errors"], result
            return result

        def readback():
            with psycopg.connect(db.info.dsn) as observer:
                observer.execute("SET TRANSACTION READ ONLY")
                rows = observer.execute("""SELECT id::text,after_value,metadata FROM intelligence_outcome_events
                    WHERE org_id=%s AND workflow_run_id=%s AND metadata->>'metric_key'='mttr'
                    AND metadata->>'verification_state'<>'ACTIONED' ORDER BY id""", (ORG, run)).fetchall()
                votes = observer.execute("""SELECT id::text,outcome_polarity,metadata FROM strategy_performance_records
                    WHERE metadata->>'metric_key'='mttr' ORDER BY id""").fetchall()
                return rows, votes

        assert tick()["pending"] and readback() == ([], [])
        assert db.execute("""UPDATE fixture_source SET resolved_at=due_by-interval '4 hours'+%s*interval '1 minute'
                             WHERE connector=%s AND ticket='42' AND state='resolved'
                               AND writes=1 AND resolved_at IS NULL""", (self.minutes, installed.CONNECTOR)).rowcount == 1
        with patch.dict(self.provider.connection["connection_config"], subdomain="other-msp"):
            assert tick()["pending"] == 5 and readback() == ([], [])
        drift = self.drift
        if drift:
            # Negative fixture only. Change the Goal after dispatch, never the approved
            # revision, the receipt, the observed minutes or any learning record.
            assert db.execute("""UPDATE goals SET success_metrics=jsonb_set(
                    success_metrics, '{contract,target,value}', '240'::jsonb)
                    WHERE id=%s AND org_id=%s""", (self.goal, ORG)).rowcount == 1
        outcome = tick()
        rows, votes = readback()
        with patch.object(composer, "_now", return_value=now):
            response = http.get(f"/api/goals/objectives/{self.goal}/progress", headers=headers)
        assert response.status_code == 200
        view = response.json()
        assert view["revisionId"] == self.revision and view["target"] == (240 if drift else REFERENCE)
        if self.minutes <= 0:
            assert not votes
            assert not rows and outcome["pending"] >= 1, [(r[1], r[2]["verification_state"]) for r in rows]
            assert "mttr" not in view["attributedToObjective"] and view["current"] is None
            assert tick(now + timedelta(days=31))["inconclusive"] >= 1
            rows, votes = readback()
            assert not votes and len(rows) == 1
            assert rows[0][2]["verification_state"] == "INCONCLUSIVE"
            assert rows[0][2]["counted_in_total"] is False
        elif drift:
            (result, actual, metadata), = rows
            assert actual == view["current"] == self.minutes and metadata["counted_in_total"] is True
            assert "objective_target_grade" not in metadata and not votes
            assert deliver_verified_play_learning(client, ORG, result) == "ineligible"
        else:
            (result, actual, metadata), = rows
            assert metadata["verification_state"] == "VERIFIED SUCCESS" and metadata["counted_in_total"] is True
            assert metadata["measurement_source"] == self.source and actual == self.minutes
            assert metadata["objective_target_grade"] == {
                "metric_key": "mttr", "direction": "decrease", "objective_id": self.goal,
                "target": REFERENCE, "value": self.minutes, "beats_target": self.polarity == "win"}
            if self.polarity is None:
                assert self.minutes == REFERENCE and not votes, [v[1] for v in votes]
            else:
                (_, polarity, vote), = votes
                assert polarity == self.polarity and vote["verified_result_id"] == result
                assert vote["verified_recommendation_id"] == self.expected and vote["governed_receipt_id"] == receipt
                assert vote["objective_id"] == self.goal and vote["plan_revision_id"] == self.revision
                assert vote["measurement_environment_id"] == installed.ENV_ID
            assert view["attributedToObjective"]["mttr"] == view["current"] == self.minutes
            expected = "complete" if self.polarity else "ineligible"
            assert deliver_verified_play_learning(client, ORG, result) == expected
        assert not tick(now + timedelta(days=32))["verified"]
        assert readback() == (rows, votes)
        assert calls.count(self.write_action) == 1
        assert db.execute("SELECT id::text FROM write_invoke_idempotency WHERE authority_run_id=%s",
                          (run,)).fetchall() == [(receipt,)]
        self.checked = True


@pytest.mark.parametrize(("minutes", "polarity", "drift"), [
    pytest.param(60, "win", False, id="improved"),
    pytest.param(120, None, False, id="unchanged"),
    pytest.param(180, "loss", False, id="worse"),
    pytest.param(-60, None, False, id="reversed"),
    pytest.param(0, None, False, id="zero"),
    pytest.param(180, None, True, id="edited-target"),
])
def test_signed_mttr_grading(monkeypatch, minutes, polarity, drift):
    monkeypatch.setattr(installed, "ENVIRONMENT", "staging")
    probe = GradingProbe(True)
    probe.minutes, probe.polarity, probe.drift = minutes, polarity, drift
    installed.run_installed_sla_rescue(
        monkeypatch, interrupt=True, triggered=True, restart=False, review_probe=probe,
        dated_goal={"statement": "Resolve tickets faster", "metricKey": "mttr",
                    "definitionConfirmed": True, "target": REFERENCE, "period": "week"})
    assert probe.checked
