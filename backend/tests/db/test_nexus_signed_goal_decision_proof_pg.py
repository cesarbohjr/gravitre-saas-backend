"""NEXUS-DG-001 joined proof (Nexus): signed Goal -> approval -> receipt -> verified outcome -> decision.

Reuses CesarJr's ReviewProbe and the signed installed SLA Rescue fixture unchanged, and adds:

* the safe fallback, asserted: the Goal contract measures through the registered Freshservice
  recipe, while this fixture writes and verifies through the stand-in ``proof_sdk`` vendor. The
  verified result is credited once but isn't counted as Goal progress, so the scheduled replan
  must abstain (``progress_unknown``) and save no successor, now and on replay;
* refusal controls: consent revoked before registration, a recommendation that no longer matches
  its attestation, and erasure of the receipt's learning. Each keeps the single credit and never
  attributes a recommendation or a vote it can't prove.

The scheduled arm uses the worker's own source selection for the SDK control.
The native Freshservice trigger separately checks the dispatch fence and the
worker's unbound-source refusal even after the provider reports a resolution.

Downstream control only: Core's seeded Freshservice receipt fixture (real approve route,
worker dispatch, receipt, independent re-read) under a Goal whose contract is the registered
``tickets_resolved_within_sla`` metric with a rolling target. Production's own ``objective_claims``
seeds the Play claim and the run is approved, so the real scheduled tick proves the receipt ran
under revision 1, sees its measurements settle, reads verified progress 1 of 3, and saves exactly
one ``below_target`` successor whose lineage names the measurement. Trusted-source rules are not
broadened; the stand-in arms above keep wrong-source abstention.

The ``replay_tick`` arm runs a second scheduled tick: it saves no third revision from the same
single outcome.
"""
from datetime import UTC
from types import SimpleNamespace

import pytest
from psycopg import sql

from tests.db import test_installed_sla_rescue_pg as installed
from tests.db.pg_harness import requires_pg
from tests.db.test_installed_sla_recommendation_pg import REGISTER, ReviewProbe
from tests.db.test_installed_sla_rescue_pg import ORG, pack_definition  # noqa: F401  (autouse fixture)
from tests.db.test_nexus_dg_play_learning_erasure_pg import (
    LEARNING_TABLES,
    _ErasingQuery,
)

pytestmark = requires_pg
DATED_GOAL = {"statement": "Rescue 10 tickets this year", "metricKey": "tickets_rescued",
              "definitionConfirmed": True, "target": 10}


def _plans(db):
    return db.execute("SELECT id::text FROM goal_plans ORDER BY id").fetchall()


def _votes(db):
    return db.execute("SELECT id, metadata FROM strategy_performance_records ORDER BY id").fetchall()


class DecisionProbe(ReviewProbe):
    """The observed reviewer, plus the control named by ``arm``."""

    def __init__(self, arm):
        super().__init__(True)
        self.arm = arm
        self.scheduled_measurement = arm == "scheduled"

    def install(self, app, db):
        super().install(app, db)
        if self.arm == "revoked":
            # The member withdraws exact-learning consent before the pending step registers.
            db.execute("UPDATE nexus_exact_learning_consent SET revoked_at=now() WHERE grant_id=%s", (self.grant,))

    def pending(self, db, run, goal, revision, snapshot):
        if self.arm != "revoked":
            super().pending(db, run, goal, revision, snapshot)
        else:
            self.goal, self.revision = goal, revision
            assert len(self.targets) == 1
            registered = [value for name, value in self.executed if name == REGISTER]
            assert registered == ["unconsented"], self.executed
            # The planner's canonical handoff still exists; no consent is pinned to it.
            self.unconsented = db.execute("SELECT observed_model_call_id::text, observed_recommendation_id "
                                          "FROM core_planner_step_handoffs").fetchall()
            assert len(self.unconsented) == 1, self.unconsented
            assert db.execute("SELECT count(*) FROM nexus_step_consent_pins").fetchone() == (0,)
        if self.arm == "tampered":
            # The stored observation no longer matches the attested model call.
            assert db.execute("UPDATE core_planner_step_handoffs SET observed_recommendation_id='tampered'"
                              ).rowcount == 1
        if self.arm in {"revoked", "tampered"}:
            # From here the base assertions are the unproven-recommendation ones:
            # no recommendation on ACTIONED, VERIFIED or the vote; policy default read.
            self.expected, self.observed = None, False

    def measured(self, client, action, verified, receipt, http, headers, settings):
        from app.services.objective_capability_composer import (
            objective_progress,
            replan_below_target,
        )
        from app.services.verified_play_learning import (
            deliver_verified_play_learning,
            erase_play_learning_inputs,
        )

        db = client.db
        plans = _plans(db)
        assert len(plans) == 1
        # Base: one credit, one vote bound to the receipt and proven revision, the scheduled
        # tick, idempotent delivery and a replay tick with no change.
        super().measured(client, action, verified, receipt, http, headers, settings)

        def credit():
            return objective_progress(client, ORG, self.goal)["attributedToObjective"]

        # Safe fallback, asserted rather than tolerated.
        assert self.successors == 0 and _plans(db) == plans
        for _ in range(2):
            below = replan_below_target(client, ORG, self.goal, settings=settings, trigger="schedule")
            assert below["outcome"] == "progress_unknown" and below["revisionId"] == self.revision, below
        progress = objective_progress(client, ORG, self.goal)
        assert progress["metricKey"] == "tickets_rescued" and progress["remaining"] is None
        assert credit() == {installed.METRIC: 1.0}
        votes = _votes(db)
        assert len(votes) == 1 and votes[0][1].get("verified_recommendation_id") == self.expected

        if self.arm == "erased":
            # The shared adapter has no DELETE or nested JSON paths; reuse the erasure test's query.
            eraser = SimpleNamespace(db=db, table=lambda name: _ErasingQuery(db, name), rpc=client.rpc)
            erased = erase_play_learning_inputs(eraser, ORG, receipt_id=receipt, reason="member_request")
            assert erased, erased
            assert _votes(db) == []
            # Redelivery and later ticks never restore the erased vote or add a decision.
            sweeping = SimpleNamespace(db=db, rpc=client.rpc, table=lambda name: (
                _ErasingQuery(db, name) if name in LEARNING_TABLES else client.table(name)))
            deliver_verified_play_learning(sweeping, ORG, verified["id"])
            assert _votes(db) == []
            below = replan_below_target(client, ORG, self.goal, settings=settings, trigger="schedule")
            assert below["outcome"] == "progress_unknown"
            # The independently verified outcome itself is a record, not learning: credit stays once.
            assert credit() == {installed.METRIC: 1.0} and _plans(db) == plans
        else:
            assert deliver_verified_play_learning(client, ORG, verified["id"]) == "complete"
            assert _votes(db) == votes and _plans(db) == plans and credit() == {installed.METRIC: 1.0}
        self.checked = True


@pytest.mark.parametrize("arm", ["attested", "revoked", "tampered", "erased", "scheduled"])
def test_signed_goal_outcome_reaches_decision_or_safe_fallback(monkeypatch, arm):
    monkeypatch.setattr(installed, "ENVIRONMENT", "staging")
    probe = DecisionProbe(arm)
    installed.run_installed_sla_rescue(monkeypatch, interrupt=True, triggered=True, restart=False,
                                       review_probe=probe, dated_goal=DATED_GOAL)
    assert probe.checked


class FreshserviceTriggerProbe(ReviewProbe):
    """Registered native actions with a disposable managed transport and no prepared v1 binding."""

    freshservice = True
    bound = False

    @staticmethod
    def schema():
        return [*ReviewProbe.schema(), "CREATE TABLE IF NOT EXISTS org_metric_definitions(org_id uuid, metric_key text)"]

    read_action = "freshservice.tickets.get"
    write_action = "freshservice.tickets.update_status"
    actions = {"support.ticket.read": read_action, "support.ticket.activities": "freshservice.tickets.activities",
               "support.ticket.update": write_action}

    def transport(self, monkeypatch, db, calls):
        import json

        import httpx
        import psycopg
        from psycopg.types.json import Jsonb

        from app.connectors import managed_health, nango_client
        from app.services import managed_service_desk_tools as tools
        from tests.services.test_freshservice_write_binding import Provider

        provider = Provider()
        connector = installed.CONNECTOR
        config = provider.connector["config"]
        self.source = {"connector_id": connector, "environment": installed.ENVIRONMENT,
                       "account": config["freshservice_subdomain"], "record_id": "42"}
        if not self.bound:
            # Valid connection for a governed write, insufficient provider scope for measurement.
            config.pop("freshservice_client_id")
        self.provider = provider
        provider.connection["tags"].update(organization_id=ORG, connector_id=connector)
        assert db.execute("UPDATE connectors SET config=%s,updated_at=now() WHERE org_id=%s AND id=%s "
                          "AND environment=%s AND vendor='freshservice'",
                          (Jsonb(config), ORG, connector, installed.ENVIRONMENT)).rowcount == 1

        # Health discovery, ownership verification and the proxy use separate
        # clients. Exercise all three with the same disposable HTTP peer.
        connection_path = "/connections/" + config["managed_connection_id"]
        self.health_reads = 0
        self.connection_reads = 0

        def respond(request):
            assert request.url.host == "127.0.0.1" and request.url.port == 1
            method = request.method
            if request.url.path == connection_path:
                assert method == "GET" and request.url.params["provider_config_key"] == "freshservice"
                self.connection_reads += 1
                return httpx.Response(200, json=provider.connection)
            assert request.headers["Connection-Id"] == config["managed_connection_id"]
            assert request.headers["Provider-Config-Key"] == "freshservice"
            endpoint = request.url.path
            assert endpoint in {"/proxy/api/v2/tickets/42", "/proxy/api/v2/tickets/42/activities"}
            if endpoint.endswith("/activities"):
                assert method == "GET"
                calls.append(self.actions["support.ticket.activities"])
                return httpx.Response(200, json={"activities": []}, request=request)
            if method == "PUT":
                assert json.loads(request.content) == {"status": 4}
                # Observe the committed fence from a different connection before
                # the provider changes any state. Never synthesize receipt fields.
                with psycopg.connect(db.info.dsn, autocommit=True) as observer:
                    [dispatch] = observer.execute("""
                        SELECT i.id::text, i.dispatch_claim_generation, i.original_args->>'ticket_id',
                               i.original_args->'_approved_measurement_source'
                        FROM write_invoke_idempotency i JOIN workflow_runs r
                          ON r.id::text=i.authority_run_id::text AND r.org_id=i.org_id
                        WHERE r.org_id=%s AND r.id=%s AND r.environment_id=%s AND r.environment=%s
                          AND i.connector_id=%s AND i.invoke_action=%s
                          AND i.dispatch_committed_at IS NOT NULL
                          AND i.dispatch_claim_generation=i.claim_generation
                    """, (ORG, self.run, installed.ENV_ID, installed.ENVIRONMENT,
                          connector, self.write_action)).fetchall()
                    if self.bound:  # What the ticket held just before the write travels with its source.
                        assert dispatch[3].pop("observed_before")["status"] is not None
                    self.dispatch = dispatch
                    assert dispatch[3] == (self.source if self.bound else None)
                calls.append(self.write_action)
                assert db.execute("UPDATE fixture_source SET state='resolved',writes=writes+1 "
                                  "WHERE connector=%s AND ticket='42'", (connector,)).rowcount == 1
            else:
                assert method == "GET"
                calls.append(self.read_action)
            state, due, resolved = db.execute(
                "SELECT state,due_by,resolved_at FROM fixture_source WHERE connector=%s AND ticket='42'",
                (connector,)).fetchone()
            from datetime import timedelta

            ticket = {**provider.ticket["ticket"], "id": 42, "status": 4 if state == "resolved" else 2,
                      "created_at": (due - timedelta(hours=4)).isoformat(), "due_by": due.isoformat(),
                      "stats": {"resolved_at": resolved.isoformat() if resolved else None,
                                "first_responded_at": (due - timedelta(hours=3)).isoformat() if resolved else None}}
            return httpx.Response(200, json={"ticket": ticket}, request=request)

        def health(request):
            assert request.url.path == connection_path
            self.health_reads += 1
            return respond(request)

        def local_http(peer):
            def local_client(*, timeout):
                return httpx.Client(transport=httpx.MockTransport(peer), timeout=timeout, trust_env=False)
            return SimpleNamespace(Client=local_client, HTTPError=httpx.HTTPError)

        monkeypatch.setattr(managed_health, "httpx", local_http(health))
        monkeypatch.setattr(nango_client, "httpx", local_http(respond))
        monkeypatch.setattr(tools, "enforce_rate_limit", lambda *_: None)

    def pending(self, db, run, goal, revision, snapshot):
        super().pending(db, run, goal, revision, snapshot)
        self.run = run
        assert "_core_objective_binding" not in snapshot
        assert ("_core_ticket_measurement" in snapshot) == self.bound
        contract, = db.execute("SELECT success_metrics->'contract' FROM goals WHERE id=%s AND org_id=%s",
                               (goal, ORG)).fetchone()
        assert contract["environmentId"] == installed.ENV_ID
        assert contract["metricKey"] == "tickets_rescued"
        assert contract["target"]["value"] == 3 and contract["target"]["period"] == "week"
        assert contract["sourceSystem"] == "freshservice"
        assert contract["verificationRecipe"] == "freshservice-ticket-resolution"
        assert _plans(db) == [(revision,)] and not _votes(db)

    def written(self, db, run):
        assert self.health_reads > 0
        assert db.execute("SELECT status,dispatch_committed_at IS NOT NULL,dispatch_claim_generation=claim_generation "
                          "FROM write_invoke_idempotency WHERE authority_run_id=%s AND org_id=%s AND invoke_action=%s",
                          (run, ORG, self.write_action)).fetchall() == [("completed", True, True)]

    def check_bound(self, client, run, receipt, http, headers, calls, settings):
        from datetime import datetime, timedelta
        from unittest.mock import patch

        from app.services import objective_capability_composer as composer
        from app.services import play_outcome_measurement as measurement

        db = client.db
        metric = "tickets_rescued"
        now = datetime.now(UTC) + timedelta(hours=3)
        assert db.execute("SELECT approver_id::text FROM run_approvals WHERE run_id=%s AND status='approved'",
                          (run,)).fetchall() == [(installed.REVIEWER,)]
        assert installed.REVIEWER != installed.REQUESTER

        def events(state):
            return [r[0] for r in db.execute("""SELECT to_jsonb(e.*) FROM intelligence_outcome_events e
                WHERE org_id=%s AND workflow_run_id=%s AND metadata->>'verification_state'=%s ORDER BY id""",
                                             (ORG, run, state))]

        action, = events("ACTIONED")
        governed = action["metadata"]["governed_receipt"]
        assert (governed["receiptId"], governed["action"], governed["source"]) == (
            receipt, self.write_action, self.source)
        assert self.dispatch == (receipt, governed["dispatchGeneration"], "42", self.source)
        assert action["recommendation_id"] == self.expected
        assert not events("VERIFIED SUCCESS") and not _votes(db)

        def tick():
            result = measurement.measure_pending_play_results(client, org_id=ORG, settings=settings, now=now)
            assert result["scanned"] == 1 and not result["measurement_scan_failed"], result
            return result

        foreign = measurement.measure_pending_play_results(client, org_id=installed.OTHER_ORG, settings=settings, now=now)
        assert not foreign["measurement_scan_failed"] and foreign["scanned"] == foreign["errors"] == 0
        before = len(calls)
        pending = tick()
        assert pending["pending"] and not pending["verified"] and not pending["errors"], pending
        assert calls[before:] == [self.read_action]
        assert db.execute("""UPDATE fixture_source SET resolved_at=due_by-interval '1 minute'
                             WHERE connector=%s AND ticket='42' AND state='resolved'
                               AND writes=1 AND resolved_at IS NULL""", (installed.CONNECTOR,)).rowcount == 1
        # The same ticket number on another account or in a moved workspace is not evidence.
        def refused():
            # invoke_compiled_read returns a failed NormalizedResult. This is
            # missing evidence for every contribution, not a worker exception.
            outcome = tick()
            assert outcome["pending"] == 5 and not any(outcome[k] for k in (
                "verified", "assisted", "failed", "inconclusive", "errors")), outcome
            assert len(outcome["exceptions"]) == 5
            assert all(gap["kind"] == "evidence_gap" and gap["outcomeId"] == action["id"]
                       and gap["message"].endswith("approved measurement source unavailable")
                       for gap in outcome["exceptions"])
            assert not events("VERIFIED SUCCESS") and not _votes(db)

        before = len(calls)
        connection_reads = self.connection_reads
        with patch.dict(self.provider.connection["connection_config"], subdomain="other-msp"):
            refused()
            assert self.connection_reads > connection_reads and len(calls) == before
        with patch.dict(self.provider.ticket["ticket"], workspace_id=8):
            refused()
            assert calls[before:] == [self.read_action]
        assert not events("VERIFIED SUCCESS") and not _votes(db) and _plans(db) == [(self.revision,)]

        before = len(calls)
        result = tick()
        assert result["verified"] == 5 and result["errors"] == result["learning_pending"] == 0, result
        assert calls[before:] == [self.read_action]
        # One read settles five separate recipe contributions, only one for the Goal metric.
        verified = events("VERIFIED SUCCESS")
        assert len(verified) == 5
        for event in verified:
            meta = event["metadata"]
            assert meta["measurement_source"] == self.source and meta["recipe_key"] == "freshservice-ticket-resolution"
            assert meta["verified_from_actioned_outcome_id"] == action["id"]
            assert event["recommendation_id"] == self.expected
        target, = [row for row in verified if row["metadata"]["metric_key"] == metric]
        votes = _votes(db)
        vote, = [v for _, v in votes if v["metric_key"] == metric]
        assert vote["verified_result_id"] == target["id"] and vote["governed_receipt_id"] == receipt
        assert vote["verified_recommendation_id"] == self.expected and vote["decision_id"] is None
        assert vote["plan_revision_id"] == self.revision and vote["objective_id"] == self.goal
        assert vote["measurement_environment_id"] == installed.ENV_ID

        def progress():
            response = http.get(f"/api/goals/objectives/{self.goal}/progress", headers=headers)
            assert response.status_code == 200
            summary = response.json()
            assert summary["attributedToObjective"][metric] == 1.0
            assert summary["actionsAwaitingVerification"] == 0
            assert (summary["current"], summary["target"], summary["remaining"]) == (1, 3, 2), summary
            return summary["revisionId"], summary["planHistory"], summary["plan"]

        def plans():
            return db.execute("""SELECT id::text,estimated_impact FROM goal_plans WHERE org_id=%s AND goal_id=%s
                                 ORDER BY (estimated_impact->>'revision')::int""", (ORG, self.goal)).fetchall()

        before = list(calls)
        with patch.object(composer, "_now", return_value=now):
            assert progress()[0] == self.revision
            settled = composer.revision_results(client, ORG, composer.load_objective(client, ORG, self.goal))
            assert settled and settled["settled"] and settled["revisionId"] == self.revision
            assert settled["measurementId"] in {row["id"] for row in verified}
            assert composer.replan_due_objectives(client, org_id=ORG, settings=settings, now=now) == {
                "scanned": 1, "replanned": 1}
            saved = plans()
            [(first, _), (successor, impact)] = saved
            assert first == self.revision != successor
            assert impact["revision"] == 2 and impact["environmentId"] == installed.ENV_ID
            assert impact["predecessorId"] == first and impact["reason"] == "below_target"
            lineage = impact["replanLineage"]
            assert lineage["basedOnMeasurementId"] == settled["measurementId"]
            assert lineage["previousRevisionId"] == self.revision
            assert lineage["trigger"] == "schedule"
            assert lineage["measured"] == {"current": 1.0, "target": 3, "remaining": 2.0, "metricKey": metric}
            view = progress()
            assert view[0] == successor and len(view[1]) == 2
            replay = tick()
            assert replay["verified"] == replay["errors"] == replay["learning_pending"] == 0, replay
            assert composer.replan_due_objectives(client, org_id=ORG, settings=settings, now=now) == {
                "scanned": 1, "replanned": 0}
            assert plans() == saved and progress() == view
        assert calls == before and calls.count(self.write_action) == 1
        assert events("ACTIONED") == [action] and events("VERIFIED SUCCESS") == verified and _votes(db) == votes
        assert db.execute("SELECT id::text FROM write_invoke_idempotency WHERE authority_run_id=%s",
                          (run,)).fetchall() == [(receipt,)]
        self.checked = True

    def check_unbound(self, client, run, receipt, http, headers, calls, settings):
        from datetime import datetime, timedelta
        from unittest.mock import patch

        from app.services import play_outcome_measurement as measurement
        from app.services.objective_capability_composer import replan_due_objectives

        db = client.db
        assert db.execute("SELECT connector::text,ticket,state,writes FROM fixture_source WHERE writes<>0 "
                          "OR state<>'open'").fetchall() == [(installed.CONNECTOR, "42", "resolved", 1)]
        assert db.execute("SELECT approver_id::text FROM run_approvals WHERE run_id=%s AND status='approved'",
                          (run,)).fetchall() == [(installed.REVIEWER,)]
        assert installed.REVIEWER != installed.REQUESTER
        action, = db.execute("""SELECT to_jsonb(e.*) FROM intelligence_outcome_events e
            WHERE org_id=%s AND workflow_run_id=%s AND metadata->>'verification_state'='ACTIONED'""",
                             (ORG, run)).fetchone()
        governed = action["metadata"]["governed_receipt"]
        assert governed["receiptId"] == receipt and governed["action"] == self.write_action
        assert "source" not in governed
        assert self.dispatch == (receipt, governed["dispatchGeneration"], "42", None)
        candidate, = action["metadata"]["source_record_candidates"]
        assert (candidate["recipe_key"], candidate["system"], candidate["record_type"], candidate["record_id"]) == (
            "freshservice-ticket-resolution", "freshservice", "ticket", "42")
        assert action["recommendation_id"] == self.expected
        assert action["metadata"]["objective_credit_basis"] == "durable_receipt"
        before = list(calls)

        def refuse_default(*args):
            pytest.fail("Unscoped ticket read attempted")

        # Independently resolve the disposable ticket after the effect readback.
        # Even an on-time result cannot supply missing pre-dispatch authority.
        assert db.execute("""UPDATE fixture_source SET resolved_at=due_by-interval '1 minute'
                             WHERE connector=%s AND ticket='42' AND state='resolved'
                               AND writes=1 AND resolved_at IS NULL""", (installed.CONNECTOR,)).rowcount == 1
        now = datetime.now(UTC) + timedelta(hours=3)
        foreign = measurement.measure_pending_play_results(client, org_id=installed.OTHER_ORG, settings=settings, now=now)
        assert not foreign["measurement_scan_failed"] and foreign["scanned"] == foreign["errors"] == 0
        for _ in range(2):
            with pytest.raises(measurement.MeasurementScopeUnavailable, match="originating receipt scope"):
                measurement.originating_read_scope(client, ORG, action)
            # The scheduler must actually find the persisted event and refuse
            # during scope resolution. A failed query or an empty scan is no proof.
            with patch.object(measurement, "logger", wraps=measurement.logger) as log:
                scheduled = measurement.measure_pending_play_results(client, org_id=ORG, settings=settings, now=now)
            failures = [call.args[1:] for call in log.warning.call_args_list
                        if call.args and call.args[0] == "play_measurement_row_failed outcome_id=%s err=%s"]
            [(failed_id, error)] = failures
            assert failed_id == action["id"] and isinstance(error, measurement.MeasurementScopeUnavailable)
            assert "originating receipt scope" in str(error)
            assert not scheduled["measurement_scan_failed"] and scheduled["scanned"] == 1
            assert scheduled["errors"] == 1 and scheduled["learning_delivery"]["scanned"] == 0
            assert not scheduled["learning_delivery"]["errors"]
            assert all(scheduled[k] == 0 for k in ("verified", "failed", "assisted", "inconclusive"))
            result = measurement.measure_actioned_row(client, ORG, action, reader=refuse_default, now=now)
            assert result.pending >= 1 and not result.errors
            assert (result.verified, result.assisted, result.failed, result.inconclusive) == (0, 0, 0, 0)
            progress = http.get(f"/api/goals/objectives/{self.goal}/progress", headers=headers)
            assert progress.status_code == 200
            assert not progress.json()["attributedToObjective"]
            assert progress.json()["revisionId"] == self.revision
            assert replan_due_objectives(client, org_id=ORG, settings=settings) == {"scanned": 1, "replanned": 0}
        assert calls == before and not _votes(db) and _plans(db) == [(self.revision,)]
        assert db.execute("SELECT count(*) FROM intelligence_outcome_events "
                          "WHERE metadata->>'verification_state'='VERIFIED SUCCESS'").fetchone() == (0,)
        self.checked = True


def test_signed_freshservice_trigger_without_source_cannot_credit(monkeypatch):
    """The installed ticket trigger cannot borrow the prepared-ticket source or earn progress from a PUT."""
    monkeypatch.setattr(installed, "ENVIRONMENT", "staging")
    probe = FreshserviceTriggerProbe(True)
    installed.run_installed_sla_rescue(
        monkeypatch, interrupt=True, triggered=True, restart=False, review_probe=probe,
        dated_goal={"statement": "Rescue 3 tickets per week", "metricKey": "tickets_rescued",
                    "definitionConfirmed": True, "target": 3, "period": "week"})
    assert probe.checked


def test_signed_freshservice_trigger_measures_and_replans_once(monkeypatch):
    """A signed Goal, two approvals and a recovered native receipt earn one same-source successor."""
    monkeypatch.setattr(installed, "ENVIRONMENT", "staging")
    probe = FreshserviceTriggerProbe(True)
    probe.bound = True
    installed.run_installed_sla_rescue(
        monkeypatch, interrupt=True, triggered=True, restart=False, review_probe=probe,
        dated_goal={"statement": "Rescue 3 tickets per week", "metricKey": "tickets_rescued",
                    "definitionConfirmed": True, "target": 3, "period": "week"})
    assert probe.checked


class _Reads(_ErasingQuery):
    """The shared test query plus ``in_`` (PostgREST ``in.(...)``), for bounded reads by id."""

    def in_(self, col, values):
        self.anys = [*getattr(self, "anys", []), (col, [str(v) for v in values])]
        return self

    def execute(self):
        anys = getattr(self, "anys", [])
        if not anys or self.row is not None or self.deleting:
            return super().execute()
        clauses = [(sql.Identifier(c) + sql.SQL(f" {op} %s::timestamptz") if c == "created_at" and op in {">=", "<="}
                    else self._col(c) + sql.SQL(f" {op} %s")) for c, op, _ in self.filters]
        clauses += [self._col(c) + sql.SQL(" = ANY(%s)") for c, _ in anys]
        params = [str(v).lower() if isinstance(v, bool) else str(v) for *_, v in self.filters]
        params += [values for _, values in anys]
        stmt = sql.SQL("SELECT to_jsonb(t.*) FROM {} t WHERE ").format(sql.Identifier(self.table))
        stmt += sql.SQL(" AND ").join(clauses)
        if self.ordering:
            stmt += sql.SQL(" ORDER BY {} {}").format(sql.Identifier(self.ordering[0]),
                                                      sql.SQL("DESC" if self.ordering[1] else "ASC"))
        if self.cap:
            stmt += sql.SQL(" LIMIT {}").format(sql.Literal(int(self.cap)))
        return SimpleNamespace(data=[r[0] for r in self.db.execute(stmt, params).fetchall()], count=None)


class _ReadClient:
    def __init__(self, db):
        self.db = db

    def table(self, name):
        return _Reads(self.db, name)


# --- Registered Freshservice source: one verified outcome must save exactly one later decision ---

ROLLING_CONTRACT = {"metricKey": "tickets_resolved_within_sla", "unit": "count", "direction": "increase",
                    "definitionConfirmed": True, "definitionSource": "platform",
                    "target": {"value": 3, "period": "week"}}


@pytest.mark.parametrize("replay", [False, True], ids=["decision", "replay_tick"])
def test_registered_freshservice_outcome_saves_one_later_decision(monkeypatch, replay):
    from contextlib import contextmanager
    from datetime import datetime
    from uuid import uuid4

    import psycopg
    from psycopg.types.json import Jsonb

    from app.services import business_metrics_service as business_metrics
    from tests.db import test_objective_freshservice_receipt_pg as fresh
    from tests.db.test_goal_environment_handoff_pg import ENV, GOAL, PLAN
    from tests.db.test_nexus_decision_genome_chain_pg import _learning_sql

    real_business_metrics = business_metrics.compute_business_metrics
    NOW = datetime(2026, 12, 9, 12, tzinfo=UTC)  # the fixture measured at 2026-12-09
    INSTALLATION, claims = str(uuid4()), []
    continued = []
    original_cluster, original_seed = fresh.pg_cluster, fresh._seed

    def seed(db, **kwargs):
        step = original_seed(db, **kwargs)
        # The Goal's registered metric and Freshservice source, with a countable rolling target,
        # set before the run exists. Nothing about the measurement source is broadened.
        db.execute("UPDATE goals SET success_metrics=%s WHERE id=%s",
                   (Jsonb({"contract": {"environmentId": ENV, **ROLLING_CONTRACT}}), GOAL))
        # The canonical Play claim production writes before dispatch, built by production's own
        # objective_claims over revision 1's ready step, so the receipt is provably executed
        # under that revision. The claim's id and marker are derived, not chosen.
        from app.services.objective_execution_scope import objective_claims

        steps = [{"playKey": "sla-rescue", "status": "ready", "capabilityVendors": {}}]
        db.execute("UPDATE goal_plans SET proposed_steps=%s WHERE id=%s", (Jsonb(steps), PLAN))
        [claim] = objective_claims(org_id=fresh.ORG, environment_id=ENV, actor_id=fresh.REQUESTER, objective_id=GOAL,
                                   plan={"id": PLAN, "proposed_steps": steps},
                                   requests=[{"playKey": "sla-rescue"}], key=None)
        claims.append(claim.run_id)
        db.execute("INSERT INTO play_runs(id,org_id,installation_id,play_key,workflow_run_ids,created_by,metadata) "
                   "VALUES (%s,%s,%s,'sla-rescue',%s,%s,%s)",
                   (claim.run_id, fresh.ORG, INSTALLATION, Jsonb([fresh.RUN]), fresh.REQUESTER,
                    Jsonb({"objective_id": GOAL, "execution_authority": "canonical_workflow_runtime",
                           "objective_execution": claim.marker()})))
        db.execute("UPDATE workflow_runs SET parameters=jsonb_set(parameters,'{play}',parameters->'play' || %s) "
                   "WHERE id=%s", (Jsonb({"run_id": claim.run_id, "installation_id": INSTALLATION,
                                          "execution_authority": "canonical_workflow_runtime"}), fresh.RUN))
        return step

    def continuation(db):
        from app.plays.outcomes import list_play_business_results
        from app.services import capability_availability
        from app.services import objective_capability_composer as composer
        from app.services.objective_outcome_receipts import credit_objective_results
        from app.services.verified_play_learning import deliver_verified_play_learning
        from tests.db.test_nexus_decision_genome_chain_pg import _resource

        # Core's fixture stubs the metric aggregate; the decision must read the real one.
        monkeypatch.setattr(business_metrics, "compute_business_metrics", real_business_metrics)
        # Discovery, composition and narration are outside this proof; measurement, the
        # settled-revision gate, progress and the save are the real code.
        monkeypatch.setattr(capability_availability, "load_blocks", lambda *_a, **_k: [])
        monkeypatch.setattr(composer, "_now", lambda: NOW)
        monkeypatch.setattr(composer, "build_objective_contract",
                            lambda *_a, metric_key=None, **_k: {"metricKey": metric_key})

        def context(_client, org, *, environment_name, settings):
            assert org == fresh.ORG and environment_name == "acceptance"
            return {"connected": [], "blocks": [], "webResearch": {}, "plan": {}}

        monkeypatch.setattr(composer, "org_context", context)
        monkeypatch.setattr(composer, "discover_resources",
                            lambda *_a, **_k: [_resource("sla-rescue"), _resource("aaa-rival")])
        monkeypatch.setattr(composer, "compose", lambda *_a, **_k: {})
        monkeypatch.setattr(composer, "assess_feasibility", lambda *_a, **_k: {})
        monkeypatch.setattr(composer, "summarize", lambda *_a, **_k: "")

        db.execute("SET request.jwt.claim.role='service_role'")
        client = _ReadClient(db)

        def credit():
            rows = list_play_business_results(client, fresh.ORG, limit=5000, max_limit=5000)
            return credit_objective_results(rows, GOAL)

        def plans():
            return db.execute("SELECT id::text, estimated_impact FROM goal_plans WHERE goal_id=%s "
                              "ORDER BY (estimated_impact->>'revision')::int", (GOAL,)).fetchall()

        def votes():
            return [db.execute(f"SELECT to_jsonb(t.*)::text FROM {table} t ORDER BY 1").fetchall()
                    for table in LEARNING_TABLES]

        [(verified,)] = db.execute("""SELECT id::text FROM intelligence_outcome_events
            WHERE metadata->>'verification_state'='VERIFIED SUCCESS'
              AND metadata->>'metric_key'='tickets_resolved_within_sla'""").fetchall()
        decisions = {r for (r,) in db.execute("""SELECT id::text FROM intelligence_outcome_events
            WHERE metadata->>'verification_state'='VERIFIED SUCCESS'""").fetchall()}
        assert deliver_verified_play_learning(client, fresh.ORG, verified) == "complete"
        before = credit()
        assert before["attributedToObjective"]["tickets_resolved_within_sla"] == 1.0
        assert before["creditedReceipts"] == 1 and before["actionsAwaitingVerification"] == 0
        assert len(plans()) == 1
        ledger = votes()

        # The real scheduled tick: results-driven replanning runs first.
        assert composer.replan_due_objectives(client, org_id=fresh.ORG, now=NOW) == {"scanned": 1, "replanned": 1}
        [(first, _), (successor, impact)] = plans()
        lineage = impact["replanLineage"]
        assert first == PLAN != successor
        assert impact["revision"] == 2 and impact["environmentId"] == ENV
        assert impact["reason"] == "below_target" and impact["predecessorId"] == PLAN
        assert lineage["basedOnMeasurementId"] in decisions and lineage["trigger"] == "schedule"
        assert lineage["measured"] == {"current": 1.0, "target": 3, "remaining": 2.0,
                                       "metricKey": "tickets_resolved_within_sla"}

        # Replay: another tick and another learning delivery add no revision, credit or vote.
        if replay:
            assert composer.replan_due_objectives(client, org_id=fresh.ORG, now=NOW) == {"scanned": 1, "replanned": 0}
        assert deliver_verified_play_learning(client, fresh.ORG, verified) == "complete"
        assert len(plans()) == 2 and votes() == ledger
        assert credit()["attributedToObjective"] == before["attributedToObjective"]
        continued.append(True)

    @contextmanager
    def cluster(*schema):
        # Production's run_approvals (20250204000006) records when each approval was made.
        with original_cluster(*schema, *_learning_sql(),
                              "ALTER TABLE run_approvals ADD COLUMN created_at timestamptz NOT NULL DEFAULT now()",
                              "CREATE TABLE org_metric_definitions(org_id uuid, metric_key text)",
                              "ALTER TABLE goals ADD COLUMN updated_at timestamptz DEFAULT now()",
                              "ALTER TABLE goal_plans ALTER COLUMN id SET DEFAULT gen_random_uuid(), "
                              "ADD COLUMN required_connectors jsonb, ADD COLUMN approval_gates jsonb") as pg:
            yield pg
            with psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres",
                                 autocommit=True) as db:
                continuation(db)

    from tests.db import test_objective_receipt_outcome_pg as receipt_fixture
    original_ticket = receipt_fixture._resolved_ticket

    def acknowledged_ticket(recipe, record_id, windows):
        # A real Freshservice ticket carries its first-response time; without it the registered
        # recipe's mtta contribution stays undecided and the revision never settles.
        record = original_ticket(recipe, record_id, windows)
        record["current"]["ticket"]["stats"]["first_responded_at"] = "2026-12-08T09:00:00Z"
        return record

    monkeypatch.setattr(receipt_fixture, "_resolved_ticket", acknowledged_ticket)
    monkeypatch.setattr(fresh, "pg_cluster", cluster)
    monkeypatch.setattr(fresh, "_seed", seed)
    fresh.test_freshservice_objective_receipt_then_independent_credit("committed", monkeypatch)
    assert continued == [True]
