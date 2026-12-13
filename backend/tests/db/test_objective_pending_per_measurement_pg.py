"""Objective progress: pending is per original action and per required measurement.

Synthetic only, over a disposable PostgreSQL with the real receipt and outcome
ledgers. The registered writers run unchanged: the ACTIONED bridge
(``_record_play_actioned_result``), the only VERIFIED writer
(``record_source_verified_play_result``), the measurement engine
(``measure_actioned_row`` with the Freshservice ticket recipe, which owes five
measurements per written ticket) and ``objective_progress``. Only the provider
re-read is a fixture reader.

The ledger is append-only: an action's ACTIONED row stays after its decisions.
This pins that
* a verified contribution clears only its own measurement, never another that
  is still due, and an action leaves pending only when every required
  measurement is decided;
* terminal no-credit (failure, inconclusive) is counted apart from pending;
* an unrelated pending action of the same Objective stays pending throughout;
* a decision is tied to its action by the original action identity, so a row
  that merely copies this Objective's id and receipt earns nothing;
* nothing is rewritten: decisions only append.
"""
from datetime import datetime, timedelta, timezone
from uuid import UUID

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.outcome_packs.registry import recipes_for_action
from app.plays.verification import SourceVerificationEvidence, record_source_verified_play_result
from app.services import execution_outcome as eo
from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as measurement
from app.services.execution_outcome import ExecutionOutcomeEvent
from app.services.play_outcome_measurement import claim_key
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, ENV, GOAL, ORG, PLAN, WF
from tests.db.test_objective_progress_assistant_read_pg import Client
from tests.db.test_objective_receipt_outcome_pg import ACTION, CONNECTOR, _ledger_sql, approved_source, observing

RUN_A, RUN_B, RECEIPT_A, RECEIPT_B, OTHER_GOAL, STRAY = (str(UUID(int=i)) for i in range(501, 507))
TICKET_A, TICKET_B = 42, 43
(_PACK, RECIPE), = recipes_for_action(ACTION)
REQUIRED = [c.metric_key for c in RECIPE.contributions]


def _run(db, run_id, receipt_id, ticket):
    definition = {"steps": [{"id": "write-1", "type": "invoke_tool", "config": {"action": ACTION}}],
                  "_core_objective_binding": {"version": 1, "action": ACTION,
                                              "scope": {"org_id": ORG, "environment_name": "synthetic"},
                                              "arguments": {"ticket_id": ticket, "status": 4,
                                                            "connector_id": CONNECTOR}}}
    db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,run_type,status,approval_status,definition_snapshot,parameters,environment)
                  VALUES (%s,%s,%s,'execute','completed','approved',%s,%s,'synthetic')""",
               (run_id, ORG, WF, Jsonb(definition), Jsonb({
                   "_core_objective_environment": ENV,
                   "play": {"key": "sla-rescue", "version": "1", "objective_id": GOAL}})))
    # The receipt as the governed dispatch leaves it: the approved source bound before the send.
    args = {"ticket_id": ticket, "status": 4, "connector_id": CONNECTOR,
            "_approved_measurement_source": approved_source("synthetic", record=ticket)}
    db.execute("""INSERT INTO write_invoke_idempotency(id,org_id,idempotency_key,invoke_action,status,claim_generation,
                      authority_run_id,dispatch_claim_generation,dispatch_committed_at,connector_id,original_args)
                  VALUES (%s,%s,%s,%s,'completed',1,%s,1,'2026-12-08T10:00:00Z',%s,%s)""",
               (receipt_id, ORG, f"invoke:{run_id}", ACTION, run_id, CONNECTOR, Jsonb(args)))


def _actioned(client, db, run_id, ticket):
    event = ExecutionOutcomeEvent(org_id=ORG, status="completed", source="api", run_id=run_id, workflow_id=WF,
                                  metadata={"connector_output_refs": [
                                      {"success": True, "invoke_action": ACTION, "ticket_id": ticket}]})
    assert eo._record_play_actioned_result(client, event, "completed", "2026-12-08T10:00:01Z") is True
    row, = [r[0] for r in db.execute("""SELECT to_jsonb(e.*) FROM intelligence_outcome_events e
        WHERE metadata->>'verification_state'='ACTIONED' AND workflow_run_id=%s""", (run_id,)).fetchall()]
    return row


def _decide_one(client, actioned, metric, *, value=1.0):
    """The engine's first decision for one contribution, through the only VERIFIED writer."""
    meta = actioned["metadata"]
    candidate = meta["source_record_candidates"][0]
    ck = claim_key(metric, candidate["system"], candidate["record_type"], candidate["record_id"])
    record_source_verified_play_result(
        client, org_id=ORG, actioned_outcome_id=actioned["id"],
        evidence=SourceVerificationEvidence(system=candidate["system"], record_type=candidate["record_type"],
                                            record_id=candidate["record_id"], method=RECIPE.verification_method,
                                            observed_at="2026-12-08T12:00:00Z", baseline_value=0.0,
                                            result_value=value, outcome_type="business_metric",
                                            metric_key=metric, unit="count"),
        success=True,
        extra_metadata={"claim_key": ck, "decision_key": f"{actioned['id']}|{ck}", "recipe_key": RECIPE.key,
                        "objective_id": GOAL, "governed_receipt": meta["governed_receipt"],
                        "measurement_source": meta["governed_receipt"]["source"],
                        "counted_in_total": True, "measurement_engine": "outcome_pack_recipe/v1"})


def _ledger_rows(db):
    return db.execute("SELECT id, metadata FROM intelligence_outcome_events ORDER BY created_at, id").fetchall()


@requires_pg
def test_pending_is_per_action_and_per_required_measurement(monkeypatch):
    assert len(REQUIRED) > 1, "the recipe must owe several measurements for this control"
    with pg_cluster(DDL, "CREATE TABLE organizations(id uuid PRIMARY KEY);", *_ledger_sql()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        db.execute("INSERT INTO organizations VALUES (%s)", (ORG,))
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
        db.execute("INSERT INTO goals VALUES (%s,%s,'objective',%s,'active')",
                   (GOAL, ORG, Jsonb({"contract": {"environmentId": ENV, "metricKey": "tickets_resolved_within_sla"}})))
        db.execute("ALTER TABLE goals ADD COLUMN created_at timestamptz DEFAULT '2026-12-01'")
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,'[]')",
                   (PLAN, ORG, GOAL, Jsonb({"revision": 1, "environmentId": ENV})))
        _run(db, RUN_A, RECEIPT_A, TICKET_A)
        _run(db, RUN_B, RECEIPT_B, TICKET_B)
        client = Client(db)
        monkeypatch.setattr("app.services.cognitive_metrics.get_org_metric_semantics", lambda *_: {})
        monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics",
                            lambda *_a, **_k: {"metrics": []})

        def progress():
            p = composer.objective_progress(client, ORG, GOAL)
            return {k: p[k] for k in ("attributedToObjective", "actionsAwaitingVerification",
                                      "measurementsAwaitingVerification", "measurementsClosedWithoutCredit",
                                      "verifiedWithoutReceipt")}

        a = _actioned(client, db, RUN_A, TICKET_A)
        read_a = observing(approved_source("synthetic", record=TICKET_A))  # the original source A was written to
        b = _actioned(client, db, RUN_B, TICKET_B)  # unrelated action of the same Objective, never measured here
        owed = len(REQUIRED)

        # 1. Dispatched, nothing measured: both actions owe every measurement.
        assert progress() == {"attributedToObjective": {}, "actionsAwaitingVerification": 2,
                              "measurementsAwaitingVerification": 2 * owed,
                              "measurementsClosedWithoutCredit": 0, "verifiedWithoutReceipt": 0}

        # 2. One contribution of A is verified: credited, but A's other measurements stay due.
        _decide_one(client, a, "tickets_resolved_within_sla")
        step2 = progress()
        assert step2["attributedToObjective"] == {"tickets_resolved_within_sla": 1.0}
        assert step2["actionsAwaitingVerification"] == 2
        assert step2["measurementsAwaitingVerification"] == 2 * owed - 1

        # 3. A row that copies this Objective's id and A's receipt, but belongs to another
        #    action, earns nothing and clears nothing.
        db.execute("""INSERT INTO intelligence_outcome_events(id,org_id,outcome_event,workflow_run_id,metadata)
                      SELECT %s, org_id, outcome_event, workflow_run_id,
                             (metadata - 'governed_receipt') || jsonb_build_object('objective_id', %s::text)
                      FROM intelligence_outcome_events WHERE id=%s""", (OTHER_GOAL, OTHER_GOAL, b["id"]))
        db.execute("""INSERT INTO intelligence_outcome_events(id,org_id,outcome_event,workflow_run_id,metadata)
                      SELECT %s, org_id, outcome_event, %s, metadata || jsonb_build_object(
                          'verified_from_actioned_outcome_id', %s::text, 'metric_key', 'tickets_rescued',
                          'decision_key', 'stray|tickets_rescued', 'claim_key', 'stray|tickets_rescued')
                      FROM intelligence_outcome_events
                      WHERE metadata->>'verified_from_actioned_outcome_id'=%s""",
                   (STRAY, RUN_A, OTHER_GOAL, a["id"]))
        assert progress() == step2

        # 3b. A decision on A that carries a receipt other than A's own (same run id) is
        #     not credited; it shows as verified without receipt and clears no measurement.
        forged = {"receiptId": RECEIPT_B, "runId": RUN_A, "action": ACTION}
        db.execute("""INSERT INTO intelligence_outcome_events(id,org_id,outcome_event,workflow_run_id,metadata)
                      SELECT %s, org_id, outcome_event, workflow_run_id, metadata || jsonb_build_object(
                          'governed_receipt', %s::jsonb, 'decision_key', 'forged|tickets_resolved',
                          'claim_key', 'forged|tickets_resolved', 'metric_key', 'tickets_resolved')
                      FROM intelligence_outcome_events
                      WHERE metadata->>'verified_from_actioned_outcome_id'=%s""",
                   (str(UUID(int=507)), Jsonb(forged), a["id"]))
        step3b = progress()
        assert step3b == {**step2, "verifiedWithoutReceipt": 1}
        db.execute("DELETE FROM intelligence_outcome_events WHERE id=%s", (str(UUID(int=507)),))
        assert progress() == step2

        # 4. The engine measures A inside its window: it skips the decided contribution and
        #    decides what the re-read settles. Whatever stays undecided is still due.
        now = datetime(2026, 12, 9, tzinfo=timezone.utc)
        row = {**a, "created_at": (now - timedelta(hours=12)).isoformat()}
        measurement.measure_actioned_row(client, ORG, row, reader=read_a, now=now)
        decided = {r[0] for r in db.execute("""SELECT metadata->>'decision_key' FROM intelligence_outcome_events
            WHERE metadata->>'verified_from_actioned_outcome_id'=%s""", (a["id"],)).fetchall()}
        due_a = owed - len(decided)
        step4 = progress()
        assert step4["attributedToObjective"]["tickets_resolved_within_sla"] == 1.0, "no double credit"
        assert step4["measurementsAwaitingVerification"] == owed + due_a
        assert step4["actionsAwaitingVerification"] == (2 if due_a else 1)

        # 5. A's window closes: undecided contributions become INCONCLUSIVE (terminal, no credit).
        before = {r[0]: r[1] for r in _ledger_rows(db)}
        late = now + timedelta(days=RECIPE.measure_window_days + 1)
        measurement.measure_actioned_row(client, ORG, {**a, "created_at": (now - timedelta(hours=12)).isoformat()},
                                         reader=read_a, now=late)
        after = {r[0]: r[1] for r in _ledger_rows(db)}
        assert all(after[k] == v for k, v in before.items()), "decisions only append"
        final = progress()
        assert final["actionsAwaitingVerification"] == 1, "only the unrelated action B is still pending"
        assert final["measurementsAwaitingVerification"] == owed
        inconclusive = db.execute("""SELECT count(*) FROM intelligence_outcome_events
            WHERE metadata->>'verified_from_actioned_outcome_id'=%s
              AND metadata->>'verification_state' IN ('INCONCLUSIVE','VERIFIED FAILURE')""", (a["id"],)).fetchone()[0]
        assisted = db.execute("""SELECT count(*) FROM intelligence_outcome_events
            WHERE metadata->>'verified_from_actioned_outcome_id'=%s
              AND metadata->>'verification_state'='VERIFIED SUCCESS'
              AND metadata->>'counted_in_total'='false'""", (a["id"],)).fetchone()[0]
        assert final["measurementsClosedWithoutCredit"] == inconclusive + assisted
        assert final["verifiedWithoutReceipt"] == 0
        assert final["attributedToObjective"] == step4["attributedToObjective"]

        # 6. Replaying the engine changes nothing.
        measurement.measure_actioned_row(client, ORG, {**a, "created_at": (now - timedelta(hours=12)).isoformat()},
                                         reader=read_a, now=late)
        assert progress() == final
