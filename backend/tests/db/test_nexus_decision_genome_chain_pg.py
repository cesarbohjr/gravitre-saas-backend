"""NEXUS-DG-001: recommendation -> approved action -> measured outcome -> one credit -> eligible reuse.

Synthetic only, over a disposable PostgreSQL holding the real receipt ledger, the real outcome
ledger (with its claim/decision unique indexes), the real learning-signal table and the real
strategy ledger table. The registered code runs unchanged: the ACTIONED bridge, the Outcome Pack
measurement engine, objective credit, the learning-signal aggregator, the strategy ledger and the
objective planner's ranking. Only the provider re-read is a fixture reader, and receipts are written
in the state the governed dispatch commit leaves them (dispatch itself is proven by the S2 journey).

A recorded result is not treated as proof: every case asserts what a LATER plan does.
"""
import re
from datetime import datetime, timedelta, timezone
from uuid import UUID

import psycopg
import pytest

# Needs the approved-measurement-source and decision-lineage modules that are on development
# but not yet on the Nexus branch: this file runs on a tree that has both sides.
pytest.importorskip("app.services.approved_measurement_source")
pytest.importorskip("app.services.objective_decision_lineage")
from psycopg.types.json import Jsonb

from app.services import execution_outcome as eo
from app.services import learning_signal_aggregator as lsa
from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as measurement
from app.services import strategy_performance_ledger as spl
from app.services.execution_outcome import ExecutionOutcomeEvent
from app.services.objective_decision_lineage import plan_decision_resolves, plan_decision_id
from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_UCB
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, ENV, GOAL, ORG, PLAN, WF
from tests.db.test_objective_receipt_outcome_pg import ACCOUNT, ACTION, CONNECTOR, Client, _ledger_sql

OTHER_ORG = str(UUID(int=77))
METRIC = "tickets_resolved_within_sla"
SEGMENT = f"objective:{METRIC}"
PLAY, RIVAL_AFTER, RIVAL_BEFORE = "sla-rescue", "zzz-rival", "aaa-rival"
NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def _learning_sql() -> list[str]:
    text = (MIGRATIONS / "20260703120000_intelligence_learning_signals.sql").read_text()
    return re.findall(r"CREATE TABLE IF NOT EXISTS public\.(?:intelligence_learning_signals|strategy_performance_records)"
                      r" \(.*?\);", text, flags=re.S)


def _ids(i: int) -> tuple[str, str, int]:
    return str(UUID(int=1000 + i)), str(UUID(int=2000 + i)), 4200 + i


def _decision(play: str) -> str:
    return plan_decision_id(org_id=ORG, objective_id=GOAL, revision_id=PLAN, step_key=play)


def _source(ticket: int, account: str = ACCOUNT) -> dict[str, str]:
    return {"connector_id": CONNECTOR, "environment": "synthetic", "account": account, "record_id": str(ticket)}


def _resource(key: str) -> dict:
    return {"playKey": key, "name": key, "objective": f"why {key}", "status": "ready", "movesPrimary": True,
            "capabilities": [], "approvals": [], "measurement": {}}


class World:
    def __init__(self, db, monkeypatch):
        self.db, self.client = db, Client(db)
        db.execute("INSERT INTO organizations VALUES (%s),(%s)", (ORG, OTHER_ORG))
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
        db.execute("INSERT INTO goals VALUES (%s,%s,'objective',%s,'active')",
                   (GOAL, ORG, Jsonb({"contract": {"environmentId": ENV, "metricKey": METRIC}})))
        db.execute("ALTER TABLE goals ADD COLUMN created_at timestamptz DEFAULT '2026-12-01'")
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,'[]')",
                   (PLAN, ORG, GOAL, Jsonb({"revision": 1, "environmentId": ENV})))
        monkeypatch.setattr("app.services.cognitive_metrics.get_org_metric_semantics", lambda *_: {})
        monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics",
                            lambda *_a, **_k: {"metrics": []})
        # The real aggregator and the real strategy ledger, on this database.
        monkeypatch.setattr(lsa, "get_supabase_client", lambda *_a, **_k: self.client)
        monkeypatch.setattr(spl, "get_supabase_client", lambda *_a, **_k: self.client)
        monkeypatch.setattr(lsa, "get_learning_signal_aggregator", lambda *_a, **_k: lsa.LearningSignalAggregator())
        monkeypatch.setattr(spl, "get_strategy_performance_ledger", lambda *_a, **_k: spl.StrategyPerformanceLedger())

        class _Profile:
            async def update_segment_weight(self, *_a, **_k):
                return None
        monkeypatch.setattr("app.services.org_learning_profile_service.get_org_learning_profile_service",
                            lambda *_a, **_k: _Profile())

    def act(self, i: int, *, receipt: bool = True, play: str = PLAY):
        """One approved run with its bound write and (optionally) its committed receipt; returns the ACTIONED row."""
        run, receipt_id, ticket = _ids(i)
        args = {"ticket_id": ticket, "status": 4, "connector_id": CONNECTOR}
        definition = {"steps": [{"id": "write-1", "type": "invoke_tool", "config": {"action": ACTION}}],
                      "_core_objective_binding": {"version": 1, "action": ACTION,
                                                  "scope": {"org_id": ORG, "environment_name": "synthetic",
                                                            "objective_id": GOAL, "revision_id": PLAN},
                                                  "arguments": args}}
        self.db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,run_type,status,approval_status,definition_snapshot,parameters,environment)
                      VALUES (%s,%s,%s,'execute','completed','approved',%s,%s,'synthetic')""",
                        (run, ORG, WF, Jsonb(definition), Jsonb({
                            "_core_objective_environment": ENV,
                            "play": {"key": play, "version": "1", "objective_id": GOAL,
                                     "plan_revision_id": PLAN, "decision_id": _decision(play)}})))
        if receipt:
            self.db.execute("""INSERT INTO write_invoke_idempotency(id,org_id,idempotency_key,invoke_action,status,claim_generation,
                                  authority_run_id,dispatch_claim_generation,dispatch_committed_at,connector_id,original_args)
                              VALUES (%s,%s,%s,%s,'completed',1,%s,1,'2026-12-08T10:00:00Z',%s,%s)""",
                            (receipt_id, ORG, f"invoke:fixture:{i}", ACTION, run, CONNECTOR,
                             Jsonb({**args, "_approved_measurement_source": _source(ticket)})))
        return self.bridge(i)

    def bridge(self, i: int):
        run, _receipt, ticket = _ids(i)
        event = ExecutionOutcomeEvent(org_id=ORG, status="completed", source="api", run_id=run, workflow_id=WF,
                                      metadata={"connector_output_refs": [
                                          {"success": True, "invoke_action": ACTION, "ticket_id": ticket}]})
        assert eo._record_play_actioned_result(self.client, event, "completed", "2026-12-08T10:00:01Z") is True
        return self.db.execute("""SELECT to_jsonb(e.*) FROM intelligence_outcome_events e
            WHERE metadata->>'verification_state'='ACTIONED' AND workflow_run_id=%s ORDER BY created_at""",
                               (run,)).fetchall()[-1][0]

    def measure(self, row, *, in_sla: bool = True, account: str = ACCOUNT):
        from app.services.approved_measurement_source import READ_EXPECTED_SOURCE

        def reader(_recipe, record_id, windows):
            record = {"current": {"ticket": {"id": int(record_id), "created_at": "2026-12-08T08:00:00Z",
                                             "due_by": "2026-12-08T14:00:00Z",
                                             "stats": {"resolved_at": "2026-12-08T12:00:00Z" if in_sla
                                                       else "2026-12-08T20:00:00Z"}}}, "baseline": None}
            if windows.get(READ_EXPECTED_SOURCE) is not None:
                record["measurement_source"] = _source(int(record_id), account)
            return record
        row = {**row, "created_at": (NOW - timedelta(hours=12)).isoformat()}
        return measurement.measure_actioned_row(self.client, ORG, row, reader=reader, now=NOW)

    def rows(self, table: str, where: str = "true", params: tuple = ()):
        return [r[0] for r in self.db.execute(f"SELECT to_jsonb(t.*) FROM {table} t WHERE {where}", params).fetchall()]

    def ledger(self, org: str = ORG, play: str = PLAY, segment: str = SEGMENT):
        return self.rows("strategy_performance_records", "org_id=%s AND strategy_key=%s AND segment_key=%s",
                         (org, f"play:{play}", segment))

    def plan(self, rivals=(RIVAL_AFTER,), org: str = ORG, metric: str = METRIC):
        keys = [PLAY, *rivals]
        evidence = composer.strategy_evidence(org, metric, keys, environment_name="synthetic")
        plan = composer.recommend_plan({}, [_resource(k) for k in keys], evidence=evidence)
        return [s["playKey"] for s in plan["steps"]], plan["strategySelection"]["evidenceUsed"], evidence

    def credit(self):
        return composer.objective_progress(self.client, ORG, GOAL)


@pytest.fixture()
def world(monkeypatch):
    with pg_cluster(DDL, "CREATE TABLE organizations(id uuid PRIMARY KEY);", *_ledger_sql(), *_learning_sql()) as pg, \
            psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        yield World(db, monkeypatch)


@requires_pg
def test_one_action_traces_from_plan_to_receipt_to_measurement_to_one_credit(world):
    """The recommended Play's approved write is measured from its own source and credited exactly once."""
    order, used, _ = world.plan()
    assert order == [PLAY, RIVAL_AFTER] and used is False  # no evidence yet: name order
    run, receipt_id, ticket = _ids(1)
    actioned = world.act(1)
    assert world.ledger() == [] and world.credit()["attributedToObjective"] == {}  # dispatch is not an outcome

    summary = world.measure(actioned)
    assert summary.verified >= 1, summary.as_dict()
    record, = world.ledger()
    meta = record["metadata"]
    # Strategy ledger -> verified result -> ACTIONED row -> receipt -> approved run and its bound write.
    assert record["outcome_polarity"] == "win" and meta["strategy_key"] == f"play:{PLAY}"
    assert meta["objective_id"] == GOAL and meta["governed_receipt_id"] == receipt_id
    verified, = world.rows("intelligence_outcome_events", "id=%s", (meta["verified_result_id"],))
    vmeta = verified["metadata"]
    assert vmeta["verification_state"] == "VERIFIED SUCCESS" and vmeta["metric_key"] == METRIC
    assert vmeta["verified_from_actioned_outcome_id"] == actioned["id"] and verified["workflow_run_id"] == run
    assert vmeta["governed_receipt"]["receiptId"] == receipt_id and vmeta["governed_receipt"]["runId"] == run
    assert vmeta["governed_receipt"]["action"] == ACTION
    # The recommendation the run was opened for: Objective, plan revision and decision.
    assert vmeta["governed_receipt"]["lineage"] == {
        "objectiveId": GOAL, "planRevisionId": PLAN, "decisionId": _decision(PLAY)}
    assert plan_decision_resolves(org_id=ORG, objective_id=GOAL, revision_id=PLAN, step_key=PLAY,
                                 decision_id=meta["decision_id"])
    assert meta["plan_revision_id"] == PLAN
    assert vmeta["measurement_source"] == vmeta["governed_receipt"]["source"] == _source(ticket)
    receipt, = world.rows("write_invoke_idempotency", "id=%s", (receipt_id,))
    run_row, = world.rows("workflow_runs", "id=%s", (run,))
    bound = run_row["definition_snapshot"]["_core_objective_binding"]
    assert run_row["approval_status"] == "approved" and run_row["parameters"]["play"]["key"] == PLAY
    assert receipt["invoke_action"] == bound["action"] == ACTION
    assert {k: v for k, v in receipt["original_args"].items() if k != "_approved_measurement_source"} == bound["arguments"]
    credited = world.credit()["attributedToObjective"]
    assert credited.get(METRIC) == 1.0

    # Credit once: a measurement rerun, a duplicate bridge and its measurement add nothing anywhere.
    signals = len(world.rows("intelligence_learning_signals"))
    assert world.measure(actioned).verified == 0
    world.measure(world.bridge(1))
    assert len(world.ledger()) == 1 and len(world.rows("intelligence_learning_signals")) == signals
    assert world.credit()["attributedToObjective"] == credited
    # One recorded win does not change a later plan.
    assert world.plan()[:2] == ([PLAY, RIVAL_AFTER], False)


@requires_pg
def test_later_plan_changes_only_at_the_evidence_minimum_and_only_in_scope(world):
    """Verified, receipted failures demote the Play in a later plan; below the minimum nothing moves."""
    for i in range(MIN_SAMPLES_FOR_UCB):
        assert world.plan()[:2] == ([PLAY, RIVAL_AFTER], False), i
        summary = world.measure(world.act(i), in_sla=False)
        assert summary.failed >= 1, summary.as_dict()
    assert [r["outcome_polarity"] for r in world.ledger()] == ["loss"] * MIN_SAMPLES_FOR_UCB
    order, used, evidence = world.plan()
    assert order == [RIVAL_AFTER, PLAY] and used is True
    assert evidence[PLAY]["decidedSamples"] == MIN_SAMPLES_FOR_UCB and evidence[PLAY]["winRate"] == 0.0
    assert METRIC not in world.credit()["attributedToObjective"]  # a failed measurement earns that metric nothing
    # Scope: another metric's plan and another tenant's plan are unchanged.
    assert world.plan(metric="tickets_rescued_other")[:2] == ([PLAY, RIVAL_AFTER], False)
    assert world.plan(org=OTHER_ORG)[:2] == ([PLAY, RIVAL_AFTER], False)


@requires_pg
def test_separate_fifth_success_is_credited_once_and_changes_later_plan(world, monkeypatch):
    """Four eligible outcomes are below the floor; only the new fifth outcome changes the plan."""
    monkeypatch.setattr(composer, "build_objective_contract",
                        lambda *_a, metric_key=None, **_k: {"metricKey": metric_key})
    monkeypatch.setattr(composer, "org_context", lambda *_a, **_k: {
        "connected": [], "blocks": [], "webResearch": {}, "plan": {}})
    monkeypatch.setattr(composer, "discover_resources",
                        lambda *_a, **_k: [_resource(PLAY), _resource(RIVAL_BEFORE)])
    monkeypatch.setattr(composer, "compose", lambda *_a, **_k: {})
    monkeypatch.setattr(composer, "assess_feasibility", lambda *_a, **_k: {})
    monkeypatch.setattr(composer, "summarize", lambda *_a, **_k: "")

    def later_plan(org=ORG, metric=METRIC, without_result=frozenset(), environment="synthetic"):
        plan = composer.plan_objective(world.client, org, "Resolve more tickets within SLA",
                                       metric_key=metric, environment_name=environment,
                                       without_result=without_result)["plan"]
        return [s["playKey"] for s in plan["steps"]], plan["strategySelection"]["evidenceUsed"], plan

    threshold = MIN_SAMPLES_FOR_UCB
    assert threshold == 5
    assert later_plan()[:2] == ([RIVAL_BEFORE, PLAY], False)
    for i in range(threshold - 1):
        assert world.measure(world.act(i)).verified >= 1
    assert later_plan()[:2] == ([RIVAL_BEFORE, PLAY], False)
    prior = world.credit()["attributedToObjective"][METRIC]
    def signal_rows():
        return world.rows("intelligence_learning_signals", "strategy_key=%s AND department=%s",
                          (f"play:{PLAY}", SEGMENT))
    signal_count = len(signal_rows())
    separate = world.act(100)
    assert world.credit()["attributedToObjective"][METRIC] == prior  # dispatch only
    assert later_plan()[:2] == ([RIVAL_BEFORE, PLAY], False)

    assert world.measure(separate, account="wrong-account").verified == 0
    assert world.credit()["attributedToObjective"][METRIC] == prior
    assert later_plan()[:2] == ([RIVAL_BEFORE, PLAY], False)
    assert world.measure(separate).verified >= 1
    assert world.credit()["attributedToObjective"][METRIC] == prior + 1
    assert len(signal_rows()) == signal_count + 1
    wins = world.ledger()
    receipt = separate["metadata"]["governed_receipt"]
    counted, = [r for r in wins if r["metadata"]["governed_receipt_id"] == receipt["receiptId"]]
    result, = world.rows("intelligence_outcome_events", "id=%s", (counted["metadata"]["verified_result_id"],))
    assert result["metadata"]["verified_from_actioned_outcome_id"] == separate["id"]
    assert result["metadata"]["measurement_source"] == receipt["source"]
    assert world.measure(separate).verified == 0
    world.measure(world.bridge(100))
    assert world.credit()["attributedToObjective"][METRIC] == prior + 1
    assert len(world.ledger()) == threshold
    assert len(signal_rows()) == signal_count + 1

    order, used, plan = later_plan()
    assert (order, used) == ([PLAY, RIVAL_BEFORE], True)
    assert plan["steps"][0]["strategyEvidence"]["decidedSamples"] == threshold
    assert len({r["metadata"]["governed_receipt_id"] for r in wins}) == threshold
    assert later_plan(environment="production")[:2] == ([RIVAL_BEFORE, PLAY], False)
    assert later_plan(org=OTHER_ORG)[:2] == ([RIVAL_BEFORE, PLAY], False)
    assert later_plan(metric="tickets_rescued_other")[:2] == ([RIVAL_BEFORE, PLAY], False)
    assert later_plan(without_result={PLAY})[:2] == ([RIVAL_BEFORE], False)


@requires_pg
@pytest.mark.parametrize("case", ["no_receipt", "source_mismatch"])
def test_ineligible_outcomes_never_reach_a_later_plan(world, case):
    """An outcome the Objective cannot be credited for must not teach the planner either."""
    for i in range(MIN_SAMPLES_FOR_UCB):
        actioned = world.act(i, receipt=case != "no_receipt")
        world.measure(actioned, account="other-msp" if case == "source_mismatch" else ACCOUNT)
    assert world.credit()["attributedToObjective"] == {}
    assert world.ledger() == [], [r["metadata"] for r in world.ledger()]
    assert world.plan(rivals=(RIVAL_BEFORE,))[:2] == ([RIVAL_BEFORE, PLAY], False)


@requires_pg
def test_ledger_rows_without_a_verified_receipted_result_never_reach_a_later_plan(world):
    """Feedback, approvals or a replayed signal under the Play's key are not outcome evidence."""
    from app.core.async_bridge import run_coro_sync

    aggregator = lsa.LearningSignalAggregator()
    for i in range(MIN_SAMPLES_FOR_UCB * 2):
        run_coro_sync(aggregator.ingest_feedback(ORG, "response_quality", {
            "helpful": True, "strategy_key": f"play:{PLAY}", "segment_key": SEGMENT}), timeout=10)
    assert len(world.ledger()) == MIN_SAMPLES_FOR_UCB * 2  # the rows exist in the shared ledger
    assert world.plan(rivals=(RIVAL_BEFORE,))[:2] == ([RIVAL_BEFORE, PLAY], False)

    # One verified, receipted result replayed into the ledger many times still counts once.
    world.measure(world.act(1))
    record, = [r for r in world.ledger() if r["metadata"].get("verified_result_id")]
    for _ in range(MIN_SAMPLES_FOR_UCB):
        run_coro_sync(spl.StrategyPerformanceLedger().record(
            ORG, record["strategy_key"], "win", segment_key=SEGMENT, metadata=record["metadata"]), timeout=10)
    order, used, evidence = world.plan(rivals=(RIVAL_BEFORE,))
    assert evidence[PLAY]["decidedSamples"] == 1 and (order, used) == ([RIVAL_BEFORE, PLAY], False)


@requires_pg
@pytest.mark.parametrize("scheduler_tick", [False, True], ids=["direct-measurement", "scheduler-loop"])
def test_open_opportunity_exact_credit_then_later_plan(world, monkeypatch, scheduler_tick):
    """Component proof using actual SQL, measurement and ranking; dispatch/auth are not exercised."""
    from app.services.approved_measurement_source import READ_EXPECTED_SOURCE, RECEIPT_SOURCE_ARG
    from app.services.gate_write_seal import _fingerprint
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY
    from app.services.objective_outcome_receipts import credit_objective_results
    from tests.db.test_write_receipt_verified_create_pg import MIGRATION

    db = world.db
    db.execute(MIGRATION.read_text(), prepare=False)
    metric, play, create = "opportunities_created", "meeting-to-opportunity", "hubspot.deals.create"
    rival = "aaa-rival"
    monkeypatch.setattr(composer, "build_objective_contract",
                        lambda *_a, **_k: {"metricKey": metric})
    monkeypatch.setattr(composer, "org_context", lambda *_a, **_k: {
        "connected": [], "blocks": [], "webResearch": {}, "plan": {}})
    monkeypatch.setattr(composer, "discover_resources", lambda *_a, **_k: [_resource(play), _resource(rival)])
    monkeypatch.setattr(composer, "compose", lambda *_a, **_k: {})
    monkeypatch.setattr(composer, "assess_feasibility", lambda *_a, **_k: {})
    monkeypatch.setattr(composer, "summarize", lambda *_a, **_k: "")

    def plan():
        return composer.plan_objective(world.client, ORG, "Convert held meetings into opportunities",
                                       environment_name="synthetic")["plan"]

    def credit():
        return credit_objective_results(world.rows("intelligence_outcome_events", "org_id=%s", (ORG,)), GOAL)

    def bridge(run, deal):
        event = ExecutionOutcomeEvent(org_id=ORG, status="completed", source="api", run_id=run, workflow_id=WF,
                                      metadata={"connector_output_refs": [
                                          {"success": True, "invoke_action": create, "deal_id": deal}]})
        assert eo._record_play_actioned_result(world.client, event, "completed", "2026-12-07T10:00:00Z") is True
        row = world.rows("intelligence_outcome_events",
                         "workflow_run_id=%s AND metadata->>'verification_state'='ACTIONED'", (run,))[-1]
        return row

    def record_verified_create(key, deal):
        db.execute("SET ROLE service_role")
        try:
            return db.execute("SELECT public.record_verified_create(%s,%s,%s,%s)",
                              (ORG, key, 1, str(deal))).fetchone()[0]
        finally:
            db.execute("RESET ROLE")

    def governed_create(i):
        run, receipt, deal = _ids(i)
        key = f"opportunity:{i}"
        props = {"dealname": f"Disposable discovery {i}", "pipeline": "default",
                 "dealstage": "appointmentscheduled"}
        args = {"contact_id": str(9300000 + i), "properties": props}
        source = _source(deal)
        scope = {APPROVAL_SCOPE_KEY: {"gate_sealed_writes": [{
            "node_id": "write-opportunity", "invoke_action": create, "arguments": args,
            "fingerprint": _fingerprint(create, args)}]}}
        db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,run_type,status,approval_status,
                      definition_snapshot,parameters,environment) VALUES (%s,%s,%s,'execute','completed',
                      'approved','{}',%s,'synthetic')""",
                   (run, ORG, WF, Jsonb({**scope, "_core_objective_environment": ENV, "play": {
                       "key": play, "version": "1", "objective_id": GOAL,
                       "plan_revision_id": PLAN, "decision_id": _decision(play)}})))
        db.execute("""INSERT INTO write_invoke_idempotency(id,org_id,idempotency_key,invoke_action,status,
                      claim_generation,authority_run_id,dispatch_claim_generation,dispatch_committed_at,
                      connector_id,original_args) VALUES (%s,%s,%s,%s,'completed',1,%s,1,
                      '2026-12-07T09:59:59Z',%s,%s)""",
                   (receipt, ORG, key, create, run, CONNECTOR, Jsonb({**args, "connector_id": CONNECTOR,
                    RECEIPT_SOURCE_ARG: {k: v for k, v in source.items() if k != "record_id"}})))
        assert record_verified_create(key, deal) == {"outcome": "recorded", "already": False}
        return run, receipt, deal, key, props

    def measure(actioned, props, source, *, wrong_record=False):
        def reader(_recipe, record_id, windows):
            assert record_id == source["record_id"] and windows[READ_EXPECTED_SOURCE] == source
            observed = {**source, "record_id": "999999" if wrong_record else record_id}
            return {"current": {"deal": {"id": observed["record_id"], "properties": props},
                                "evidence": {"stage_outcome": "open"}}, "baseline": None,
                    "measurement_source": observed}

        actioned = {**actioned, "created_at": (NOW - timedelta(hours=30)).isoformat()}
        return measurement.measure_actioned_row(world.client, ORG, actioned, reader=reader, now=NOW)

    assert plan()["steps"][0]["playKey"] == rival
    for i in range(MIN_SAMPLES_FOR_UCB - 1):
        run, _, deal, _, props = governed_create(i)
        assert measure(bridge(run, deal), props, _source(deal)).verified == 1
    before = credit()
    assert before["attributedToObjective"] == {metric: 4.0} and before["creditedReceipts"] == 4
    assert plan()["strategySelection"]["evidenceUsed"] is False

    run, receipt, deal, key, props = governed_create(90)
    actioned = bridge(run, deal)
    pending = credit()
    assert pending["attributedToObjective"] == before["attributedToObjective"]
    assert pending["creditedReceipts"] == before["creditedReceipts"]
    assert pending["actionsAwaitingVerification"] == before["actionsAwaitingVerification"] + 1
    assert measure(actioned, props, _source(deal), wrong_record=True).verified == 0
    assert credit() == pending
    if scheduler_tick:
        import asyncio
        from types import SimpleNamespace

        from app.schedulers import memory_promotion_scheduler as scheduler
        from app.services import outcome_attribution_service as attribution
        from app.services import objective_continuation

        # Use the real promotion loop, measurement scan and SQL persistence.
        # Stub only time, external services and unrelated work in the tick.
        db.execute("CREATE TABLE agent_action_outcomes(id uuid PRIMARY KEY, org_id uuid, measured_at timestamptz)")
        settings = SimpleNamespace()
        service = attribution.OutcomeAttributionService(settings)
        original_table = world.client.table

        def table(name):
            query = original_table(name)
            if name == "agent_action_outcomes":
                # This unrelated ledger is empty in the disposable schema.
                def is_null(column, value):
                    assert (column, value) == ("measured_at", "null")
                    query.execute = lambda: SimpleNamespace(data=[
                        row[0] for row in db.execute(
                            "SELECT to_jsonb(t.*) FROM agent_action_outcomes t"
                            " WHERE org_id=%s AND measured_at IS NULL LIMIT 500", (ORG,)
                        ).fetchall()
                    ])
                    return query
                query.is_ = is_null
            return query

        monkeypatch.setattr(world.client, "table", table)
        monkeypatch.setattr(service, "_client", lambda: world.client)
        monkeypatch.setattr(attribution, "get_outcome_attribution_service", lambda _: service)
        monkeypatch.setattr(scheduler, "get_active_org_ids", lambda *_a, **_k: [ORG])

        async def evaluate(_org):
            return {}

        async def do_not_continue(*_a):
            return None

        monkeypatch.setattr(scheduler, "get_memory_promotion_service",
                            lambda _: SimpleNamespace(run_evaluation=evaluate))
        monkeypatch.setattr(composer, "replan_due_objectives", lambda *_a, **_k: None)
        monkeypatch.setattr(objective_continuation, "continue_due_objectives", do_not_continue)

        source = _source(deal)
        provider_reads = []

        def provider_read(_recipe, record_id, windows):
            assert record_id == source["record_id"] and windows[READ_EXPECTED_SOURCE] == source
            provider_reads.append(record_id)
            return {"current": {"deal": {"id": record_id, "properties": props},
                                "evidence": {"stage_outcome": "open"}},
                    "baseline": None, "measurement_source": source}

        monkeypatch.setattr(measurement, "_default_reader", lambda *_a: provider_read)
        created_at = actioned["created_at"]
        if isinstance(created_at, str):
            created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))

        class EndOfTestTick(Exception):
            pass

        async def tick(at):
            monkeypatch.setattr(measurement, "_now", lambda: at)
            sleeps = []

            async def sleep(delay):
                sleeps.append(delay)
                if len(sleeps) == 2:
                    raise EndOfTestTick

            monkeypatch.setattr(scheduler, "asyncio", SimpleNamespace(sleep=sleep, to_thread=asyncio.to_thread))
            with pytest.raises(EndOfTestTick):
                await scheduler._promotion_loop(120, settings)
            assert sleeps == [120, 120]

        asyncio.run(tick(created_at + timedelta(hours=23)))
        assert provider_reads == [] and credit() == pending
        asyncio.run(tick(created_at + timedelta(hours=25)))
        assert provider_reads and set(provider_reads) == {str(deal)}
    else:
        assert measure(actioned, props, _source(deal)).verified == 1
    after = credit()
    assert after["attributedToObjective"] == {metric: 5.0} and after["creditedReceipts"] == 5
    decisions = world.rows("intelligence_outcome_events",
                           "workflow_run_id=%s AND metadata->>'verification_state'='VERIFIED SUCCESS'", (run,))
    verified, = decisions
    meta = verified["metadata"]
    assert meta["verified_from_actioned_outcome_id"] == actioned["id"]
    assert meta["governed_receipt"]["receiptId"] == receipt
    assert meta["measurement_source"] == _source(deal)
    assert meta["metric_key"] == metric and meta["delta_value"] == 1
    assert record_verified_create(key, deal) == {"outcome": "recorded", "already": True}
    if scheduler_tick:
        asyncio.run(tick(created_at + timedelta(hours=26)))
        assert set(provider_reads) == {str(deal)}
    else:
        assert measure(bridge(run, deal), props, _source(deal)).verified == 0
    assert credit() == after
    assert world.rows("intelligence_outcome_events",
                      "workflow_run_id=%s AND metadata->>'verification_state'='VERIFIED SUCCESS'", (run,)) == decisions
    learned = world.ledger(play=play, segment=f"objective:{metric}")
    matching, = [r for r in learned if r["metadata"].get("verified_result_id") == verified["id"]]
    assert matching["metadata"]["governed_receipt_id"] == receipt and len(learned) == 5
    later = plan()
    assert later["strategySelection"]["evidenceUsed"] is True
    assert [s["playKey"] for s in later["steps"]] == [play, rival]
