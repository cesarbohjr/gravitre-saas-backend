"""NEXUS-DG-001 qualification slice: approved action -> measurement -> one credit -> scoped reuse.

Synthetic only, over a disposable PostgreSQL holding the real receipt ledger, the real outcome
ledger (with its claim/decision unique indexes), the real learning-signal table and the real
strategy ledger table. The registered code runs unchanged: the ACTIONED bridge, the Outcome Pack
measurement engine, objective credit, the learning-signal aggregator, the strategy ledger and the
objective planner's ranking. Only the provider re-read is a fixture reader, and receipts are written
in the state the governed dispatch commit leaves them (dispatch itself is proven by the S2 journey).

No model attestation or live scheduler is implied. Reuse is opt-in and synthetic-only.
A recorded result is not treated as proof: every case asserts what a LATER plan does.
"""
import re
from datetime import datetime, timedelta, timezone
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
from types import SimpleNamespace

import psycopg
import pytest

from psycopg.types.json import Jsonb

from app.services import execution_outcome as eo
from app.services.business_metrics_service import compute_business_metrics as real_business_metrics
from app.services import learning_signal_aggregator as lsa
from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as measurement
from app.services import strategy_performance_ledger as spl
from app.services.execution_outcome import ExecutionOutcomeEvent
from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_UCB
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, ENV, GOAL, ORG, PLAN, WF, registration_dependencies
from tests.db.test_objective_receipt_outcome_pg import ACCOUNT, ACTION, Client, _ledger_sql
from tests.db.test_measurement_origin_scope_pg import CONNECTORS

OTHER_ORG = str(UUID(int=77))
# Use a real DB-compatible connector identity; no mocked origin lookup.
CONNECTOR = str(UUID(int=902))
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
    return str(uuid5(NAMESPACE_URL, f"gravitre:fixture:{ORG}:{GOAL}:{PLAN}:{play}"))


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
        db.execute("INSERT INTO connectors VALUES (%s,%s,'synthetic','active',NULL)", (CONNECTOR, ORG))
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
        monkeypatch.setattr(spl, "_now", lambda: NOW)
        monkeypatch.setattr(spl, "get_supabase_client", lambda *_a, **_k: self.client)
        monkeypatch.setattr(lsa, "get_learning_signal_aggregator", lambda *_a, **_k: lsa.LearningSignalAggregator())
        monkeypatch.setattr(spl, "get_strategy_performance_ledger", lambda *_a, **_k: spl.StrategyPerformanceLedger())

        class _Profile:
            async def update_segment_weight(self, *_a, **_k):
                return None
        monkeypatch.setattr("app.services.org_learning_profile_service.get_org_learning_profile_service",
                            lambda *_a, **_k: _Profile())

    def act(self, i: int, *, receipt: bool = True, play: str = PLAY, attest: bool = False):
        """One approved run with its bound write and (optionally) its committed receipt; returns the ACTIONED row."""
        run, receipt_id, ticket = _ids(i)
        args = {"ticket_id": ticket, "status": 4, "connector_id": CONNECTOR}
        definition = {"steps": [{"id": "write-1", "type": "invoke_tool", "config": {"action": ACTION}}],
                      "_core_objective_binding": {"version": 1, "action": ACTION,
                                                  "scope": {"org_id": ORG, "environment_name": "synthetic",
                                                            "objective_id": GOAL, "revision_id": PLAN},
                                                  "arguments": args}}
        self.db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,run_type,status,approval_status,definition_snapshot,parameters,environment,environment_id)
                      VALUES (%s,%s,%s,'execute','completed','approved',%s,%s,'synthetic',%s)""",
                        (run, ORG, WF, Jsonb(definition), Jsonb({
                            "_core_objective_environment": ENV,
                            "play": {"key": play, "version": "1", "objective_id": GOAL,
                                     "plan_revision_id": PLAN, "decision_id": _decision(play)}}), ENV))
        if attest:
            self.register_attestation(i, run)
        if receipt:
            self.db.execute("""INSERT INTO write_invoke_idempotency(id,org_id,idempotency_key,invoke_action,status,claim_generation,
                                  authority_run_id,dispatch_claim_generation,dispatch_committed_at,connector_id,original_args)
                              VALUES (%s,%s,%s,%s,'completed',1,%s,1,'2026-12-08T10:00:00Z',%s,%s)""",
                            (receipt_id, ORG, f"invoke:fixture:{i}", ACTION, run, CONNECTOR,
                             Jsonb({**args, "_approved_measurement_source": _source(ticket)})))
        return self.bridge(i)

    def register_attestation(self, i, run):
        step, call, decision = uuid4(), uuid4(), uuid4()
        with self.db.transaction():
            self.db.execute(
                "UPDATE workflow_runs SET status='pending_approval', approval_status='pending_approval', "
                "environment_id=%s, workflow_version_id=%s, run_hash=%s WHERE id=%s",
                (ENV, uuid4(), f"fixture-{i}", run),
            )
            self.db.execute(
                "INSERT INTO workflow_steps(id,run_id,org_id,step_id,step_index,step_name,step_type,status) "
                "VALUES(%s,%s,%s,'write-1',0,'write','invoke_tool','pending')", (step, run, ORG),
            )
            self.db.execute("INSERT INTO model_calls(id,org_id,task_type,provider,model_name) "
                            "VALUES(%s,%s,'decision_reasoning','fixture','model')", (call, ORG))
            self.db.execute("SET LOCAL request.jwt.claim.role='service_role'")
            self.db.execute("SET LOCAL ROLE gravitre_model_attestor")
            assert self.db.execute(
                "SELECT attest_nexus_moderated_model_call(%s,%s,%s,%s,'model','fixture',%s,%s)",
                (call, ORG, ENV, decision, f"rec-{i}", ACTION),
            ).fetchone() == (True,)
            self.db.execute("SET LOCAL ROLE service_role")
            assert self.db.execute(
                "SELECT register_nexus_observed_handoff(%s,%s,'synthetic',%s,%s,%s,%s,"
                "'model-selector','v1',%s,'llm:fast',%s,'model','fixture',%s)",
                (ORG, ENV, run, step, ACTION, decision, SEGMENT, call, f"rec-{i}"),
            ).fetchone() == ("pinned",)
            self.db.execute("RESET ROLE")
            self.db.execute("UPDATE workflow_runs SET status='completed', approval_status='approved' WHERE id=%s", (run,))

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
        evidence = composer.strategy_evidence(org, metric, keys, environment_name="synthetic", environment_id=ENV)
        plan = composer.recommend_plan({}, [_resource(k) for k in keys], evidence=evidence)
        return [s["playKey"] for s in plan["steps"]], plan["strategySelection"]["evidenceUsed"], evidence

    def credit(self):
        return composer.objective_progress(self.client, ORG, GOAL)


@pytest.fixture()
def world(monkeypatch):
    with pg_cluster(DDL, "CREATE TABLE organizations(id uuid PRIMARY KEY);", CONNECTORS, *_ledger_sql(), *_learning_sql()) as pg, \
            psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        yield World(db, monkeypatch)


@requires_pg
def test_one_action_traces_from_plan_to_receipt_to_measurement_to_one_credit(world):
    """The approved write is measured from its own source and credited exactly once."""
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
    # This fixture inserts an approved run and receipt but no model attestation.
    # The current bridge must not infer a recommendation from fixture parameters.
    assert not actioned.get("recommendation_id") and not verified.get("recommendation_id")
    assert meta.get("verified_recommendation_id") is None
    assert "lineage" not in vmeta["governed_receipt"]
    assert meta.get("plan_revision_id") is None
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

    def later_plan(org=ORG, metric=METRIC, environment="synthetic", *, app_env="test", opt_in=True):
        plan = composer.plan_objective(world.client, org, "Resolve more tickets within SLA",
                                       metric_key=metric, environment_name=environment,
                                       settings=SimpleNamespace(app_env=app_env, objective_verified_reuse_qualification_enabled=opt_in))["plan"]
        return [s["playKey"] for s in plan["steps"]], plan.get("strategySelection", {}).get("evidenceUsed", False), plan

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
    assert later_plan(opt_in=False)[:2] == ([RIVAL_BEFORE, PLAY], False)
    assert later_plan(app_env="production")[:2] == ([RIVAL_BEFORE, PLAY], False)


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


@pytest.fixture()
def attested_world(monkeypatch):
    from types import SimpleNamespace
    schema = [DDL, *registration_dependencies(), CONNECTORS, *_ledger_sql(), *_learning_sql(),
              *(next(MIGRATIONS.glob(f"{v}*")).read_text() for v in ("20261210004000", "20261212110000", "20261220063000"))]
    with pg_cluster(*schema) as pg, psycopg.connect(
            host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        fixture = World(db, monkeypatch)
        db.execute(
            "INSERT INTO nexus_exact_learning_consent(grant_id,org_id,environment_id,consumer,"
            "policy_version,segment_key,granted_at,expires_at) VALUES(%s,%s,%s,'model-selector','v1',%s,"
            "clock_timestamp()-interval '1 minute', clock_timestamp()+interval '1 hour')",
            (uuid4(), ORG, ENV, SEGMENT),
        )

        def lookup(name, args):
            assert name == "observed_recommendation_for_receipt"
            with db.transaction():
                db.execute("SET LOCAL request.jwt.claim.role='service_role'")
                db.execute("SET LOCAL ROLE service_role")
                value = db.execute("SELECT public.observed_recommendation_for_receipt(%s,%s,%s)",
                                   (args["p_org_id"], args["p_run_id"], args["p_receipt_id"])).fetchone()[0]
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=value))

        monkeypatch.setattr(fixture.client, "rpc", lookup, raising=False)
        yield fixture


@requires_pg
def test_real_attestation_measurement_exact_credit_and_later_plan(attested_world):
    """Real SQL attestor, registration and lookup; provider and model inputs remain synthetic."""
    world = attested_world
    floor = MIN_SAMPLES_FOR_UCB
    for i in range(floor-1):
        assert world.measure(world.act(i, attest=True)).verified > 0
    assert world.plan(rivals=(RIVAL_BEFORE,))[:2] == ([RIVAL_BEFORE, PLAY], False)
    prior = world.credit()["attributedToObjective"][METRIC]
    actioned = world.act(97, attest=True)
    assert actioned["recommendation_id"] == "rec-97"
    assert world.credit()["attributedToObjective"][METRIC] == prior
    assert world.measure(actioned).verified > 0
    assert world.measure(actioned).verified == 0
    rows = world.rows("intelligence_outcome_events",
                      "metadata->>'verified_from_actioned_outcome_id'=%s", (actioned["id"],))
    [verified] = [row for row in rows if row["metadata"]["verification_state"] == "VERIFIED SUCCESS"
                  and row["metadata"]["metric_key"] == METRIC]
    assert verified["recommendation_id"] == "rec-97"
    rows = [r for r in world.ledger() if r["metadata"].get("verified_result_id") == str(verified["id"])]
    [strategy_vote] = rows
    assert strategy_vote["metadata"]["verified_recommendation_id"] == "rec-97"
    assert strategy_vote["metadata"]["governed_receipt_id"] == _ids(97)[1]
    assert verified["metadata"]["measurement_source"] == actioned["metadata"]["governed_receipt"]["source"]
    assert world.credit()["attributedToObjective"][METRIC] == prior + 1
    assert world.plan(rivals=(RIVAL_BEFORE,))[:2] == ([PLAY, RIVAL_BEFORE], True)
    assert world.plan(org=OTHER_ORG, rivals=(RIVAL_BEFORE,))[:2] == ([RIVAL_BEFORE, PLAY], False)


def _assert_matched_fifth_vote(*, before_evidence, after_evidence, before_votes, after_votes,
                               fifth_vote, contract, saved_plan, decision_at):
    """Read-only matched control: remove only the new verified receipt from the planner input.

    This synthetic SQL qualification does not establish live model value or a signed-in revenue
    result. Both arms invoke the canonical planner with identical resources, scope and clock;
    the control uses the actual four-vote snapshot taken before the scheduler measured the fifth.
    """
    floor = MIN_SAMPLES_FOR_UCB
    assert set(before_evidence) == set(after_evidence) == {PLAY, RIVAL_BEFORE}
    assert before_evidence[RIVAL_BEFORE] == after_evidence[RIVAL_BEFORE]
    old, new = before_evidence[PLAY], after_evidence[PLAY]
    assert type(old["decidedSamples"]) is type(new["decidedSamples"]) is int
    assert (old["decidedSamples"], new["decidedSamples"]) == (floor - 1, floor)
    assert old["winRate"] == new["winRate"] == 1.0
    # The synthetic ledger does not admit staging-only shadow candidates. Every other
    # evidence field, including strategy and metric segment, must be exactly unchanged.
    assert {k: v for k, v in old.items() if k != "decidedSamples"} == {
        k: v for k, v in new.items() if k != "decidedSamples"}

    def by_receipt(rows):
        identities = {row["metadata"]["governed_receipt_id"]: row for row in rows}
        assert len(identities) == len(rows)
        assert len({row["metadata"]["verified_result_id"] for row in rows}) == len(rows)
        assert all(row["outcome_polarity"] == "win" for row in rows)
        return identities

    before, after = by_receipt(before_votes), by_receipt(after_votes)
    receipt = fifth_vote["metadata"]["governed_receipt_id"]
    assert len(before) == floor - 1 and len(after) == floor
    assert set(after) - set(before) == {receipt} and receipt not in before
    assert after[receipt] == fifth_vote
    assert {key: after[key] for key in before} == before

    resources = [_resource(RIVAL_BEFORE), _resource(PLAY)]
    assert all(r["status"] == "ready" and r["movesPrimary"] is True for r in resources)
    control = composer.recommend_plan(contract, resources, evidence=before_evidence)
    actual = composer.recommend_plan(contract, resources, evidence=after_evidence)
    assert [step["playKey"] for step in control["steps"]] == [RIVAL_BEFORE, PLAY]
    assert [step["playKey"] for step in actual["steps"]] == [PLAY, RIVAL_BEFORE]
    assert control["strategySelection"]["evidenceUsed"] is False
    assert actual["strategySelection"]["evidenceUsed"] is True

    def bindings(plan):
        return {s["playKey"]: {k: v for k, v in s.items() if k != "strategyEvidence"}
                for s in plan["steps"]}
    assert bindings(control) == bindings(actual)
    assert saved_plan["proposed_steps"] == actual["steps"]
    assert saved_plan["estimated_impact"]["strategySelection"] == {
        **actual["strategySelection"], "decisionAt": decision_at.isoformat()}
    assert saved_plan["estimated_impact"]["strategyComparison"] == actual["strategyComparison"]


@requires_pg
@pytest.mark.parametrize("below_target", [False, True], ids=["verified_rank", "fresh_shortfall"])
def test_scheduled_tick_measures_then_persists_one_scoped_revision(attested_world, monkeypatch, below_target):
    """Run the real promotion tick and persisted replan with a synthetic provider read."""
    import asyncio

    from app.schedulers import memory_promotion_scheduler as scheduler
    from app.services import outcome_attribution_service as attribution
    from app.services import capability_availability
    from tests.db.test_objective_receipt_outcome_pg import _Query

    world = attested_world
    world.db.execute("ALTER TABLE goals ADD COLUMN updated_at timestamptz DEFAULT now()")
    world.db.execute("ALTER TABLE goal_plans ALTER COLUMN id SET DEFAULT gen_random_uuid(), "
                     "ADD COLUMN required_connectors jsonb, ADD COLUMN approval_gates jsonb")
    world.db.execute("CREATE TABLE agent_action_outcomes(org_id uuid, measured_at timestamptz)")
    old_steps = [{"playKey": key, "capabilityVendors": {}} for key in
                 ((PLAY, RIVAL_BEFORE) if below_target else (RIVAL_BEFORE, PLAY))]
    world.db.execute("UPDATE goal_plans SET proposed_steps=%s, estimated_impact="
                     "estimated_impact || %s WHERE id=%s",
                     (Jsonb(old_steps), Jsonb({"planned_at": (NOW if below_target else NOW-timedelta(days=8)).isoformat()}),
                      PLAN))
    if below_target:
        # Freshservice's registered SLA recipe has no business-effective date.
        # Retain the actual rolling count contract; never fabricate a dated
        # observation. Dated CRM evidence is tested against its registered recipe.
        world.db.execute("UPDATE goals SET success_metrics=%s WHERE id=%s", (Jsonb({"contract": {
            "environmentId": ENV, "metricKey": METRIC, "unit": "count", "direction": "increase",
            "definitionConfirmed": True, "definitionSource": "platform",
            "target": {"value": 3, "period": "week"},
        }}), GOAL))
        world.db.execute("CREATE TABLE org_metric_definitions(org_id uuid, metric_key text)")
        from app.services import business_metrics_service as metrics
        # Only the synthetic clock is fixed; the metric is aggregated from the
        # real SQL-backed independently verified outcomes, not a canned count.
        class FixedClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return NOW if tz else NOW.replace(tzinfo=None)
        monkeypatch.setattr(metrics, "datetime", FixedClock)
        # The real range calculation uses the supplied decision_at; do not stub it.
        monkeypatch.setattr(metrics, "compute_business_metrics", real_business_metrics)
    eq = _Query.eq

    def pg_eq(query, key, val):
        return eq(query, key, str(val).lower() if isinstance(val, bool) else val)

    def pg_is_empty_outcomes(query, column, value):
        assert (query.table, column, value) == ("agent_action_outcomes", "measured_at", "null")
        assert world.db.execute("SELECT count(*) FROM agent_action_outcomes").fetchone() == (0,)
        return query

    monkeypatch.setattr(_Query, "is_", pg_is_empty_outcomes, raising=False)
    monkeypatch.setattr(_Query, "eq", pg_eq)
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    monkeypatch.setattr(measurement, "_now", lambda: NOW)
    monkeypatch.setattr(capability_availability, "load_blocks", lambda *_a, **_k: [])

    def build_contract(*_args, metric_key=None, **_kwargs):
        return {"metricKey": metric_key}

    def context(_client, org, *, environment_name, settings):
        assert org == ORG and environment_name == "synthetic"
        return {"connected": [], "blocks": [], "webResearch": {}, "plan": {}}

    monkeypatch.setattr(composer, "build_objective_contract", build_contract)
    monkeypatch.setattr(composer, "org_context", context)
    monkeypatch.setattr(composer, "discover_resources",
                        lambda *_a, **_k: [_resource(RIVAL_BEFORE), _resource(PLAY)])
    monkeypatch.setattr(composer, "compose", lambda *_a, **_k: {})
    monkeypatch.setattr(composer, "assess_feasibility", lambda *_a, **_k: {})
    monkeypatch.setattr(composer, "summarize", lambda *_a, **_k: "")

    if below_target:
        # A separately verified counted success establishes real progress;
        # an out-of-SLA resolution alone is not a zero-valued counted result.
        assert world.measure(world.act(150, attest=True)).verified > 0
        baseline = world.credit()
        assert baseline["currentStatus"] == "verified" and baseline["current"] == 1
        assert baseline["remaining"] == 2
    else:
        for i in range(MIN_SAMPLES_FOR_UCB - 1):
            assert world.measure(world.act(i, attest=True)).verified > 0
        before_votes = world.ledger()
        before_contract = composer.load_objective(world.client, ORG, GOAL)["success_metrics"]["contract"]
        before_evidence = composer.strategy_evidence(
            ORG, METRIC, [RIVAL_BEFORE, PLAY], environment_name="synthetic",
            environment_id=ENV, decision_at=NOW)
        assert len(before_votes) == MIN_SAMPLES_FOR_UCB - 1
        assert world.plan(rivals=(RIVAL_BEFORE,))[:2] == ([RIVAL_BEFORE, PLAY], False)
    prior_credit = world.credit()["attributedToObjective"].get(METRIC, 0)
    actioned = world.act(151, attest=True)
    if not below_target:
        # Dispatch alone must not alter the matched cohort or order.
        assert {r["id"]: r for r in world.ledger()} == {r["id"]: r for r in before_votes}
        assert world.plan(rivals=(RIVAL_BEFORE,))[:2] == ([RIVAL_BEFORE, PLAY], False)
    world.db.execute("UPDATE intelligence_outcome_events SET created_at=%s WHERE id=%s",
                     (NOW - timedelta(hours=12), actioned["id"]))

    def tool_reader(_client, org, _settings, *, environment_name, connector_id, provider_binding):
        assert org == ORG and environment_name == "synthetic" and connector_id == CONNECTOR
        assert provider_binding["action"] == ACTION
        assert provider_binding["scope"] == {"org_id": ORG, "environment_name": "synthetic",
                                             "objective_id": GOAL, "revision_id": PLAN}
        assert provider_binding["arguments"]["connector_id"] == CONNECTOR

        def read(_recipe, record_id, _windows):
            return {"current": {"ticket": {"id": int(record_id),
                                            "created_at": "2026-12-08T08:00:00Z",
                                            "due_by": "2026-12-08T14:00:00Z",
                                            "stats": {"resolved_at": ("2026-12-08T20:00:00Z" if below_target
                                                                       else "2026-12-08T12:00:00Z")}}},
                    "baseline": None, "measurement_source": _source(int(record_id))}
        return read

    class Promotion:
        async def run_evaluation(self, org):
            assert org == ORG
            return {}

    settings = SimpleNamespace(app_env="test", objective_verified_reuse_qualification_enabled=True)
    service = attribution.OutcomeAttributionService(settings)
    monkeypatch.setattr(service, "_client", lambda: world.client)
    monkeypatch.setattr(scheduler, "get_active_org_ids", lambda *_a, **_k: [ORG])
    monkeypatch.setattr(scheduler, "get_memory_promotion_service", lambda _settings: Promotion())
    monkeypatch.setattr(attribution, "get_outcome_attribution_service", lambda _settings: service)
    monkeypatch.setattr(measurement, "tool_reader", tool_reader)

    asyncio.run(scheduler._run_promotion_eval(settings))
    plan = composer.load_objective(world.client, ORG, GOAL)["plan"]
    assert plan["id"] != PLAN and plan["estimated_impact"]["revision"] == 2
    assert plan["estimated_impact"]["environmentId"] == ENV
    if below_target:
        impact = plan["estimated_impact"]
        progress = impact["verifiedProgress"]
        assert impact["reason"] == "below_target"
        assert impact["predecessorId"] == PLAN and impact["shortfallSignal"]
        assert progress == {"current": 1, "remaining": 2, "currentStatus": "verified"}
        assert "datedOutcome" not in progress
        assert [step["playKey"] for step in plan["proposed_steps"]] == [RIVAL_BEFORE, PLAY]
        assert world.credit()["attributedToObjective"].get(METRIC, 0) == prior_credit == 1
        # The out-of-SLA resolution is still independently recorded for the
        # separate resolution metric, but must not earn another SLA credit.
        assert world.credit()["attributedToObjective"]["tickets_resolved"] == 2
        credit_before_replay = world.credit()["attributedToObjective"]
        asyncio.run(scheduler._run_promotion_eval(settings))
        assert world.credit()["attributedToObjective"] == credit_before_replay
        assert composer.load_objective(world.client, ORG, GOAL)["plan"]["id"] == plan["id"]
        assert len(world.rows("goal_plans")) == 2
        return
    assert [step["playKey"] for step in plan["proposed_steps"]] == [PLAY, RIVAL_BEFORE]
    assert plan["proposed_steps"][0]["strategyEvidence"]["decidedSamples"] == MIN_SAMPLES_FOR_UCB
    [verified] = [row for row in world.rows("intelligence_outcome_events",
                      "metadata->>'verified_from_actioned_outcome_id'=%s", (actioned["id"],))
                  if row["metadata"]["verification_state"] == "VERIFIED SUCCESS"
                  and row["metadata"]["metric_key"] == METRIC]
    [vote] = [r for r in world.ledger() if r["metadata"].get("verified_result_id") == str(verified["id"])]
    assert actioned["recommendation_id"] == verified["recommendation_id"] == vote["metadata"]["verified_recommendation_id"] == "rec-151"
    assert vote["metadata"]["governed_receipt_id"] == _ids(151)[1]
    after_votes = world.ledger()
    assert len(after_votes) == MIN_SAMPLES_FOR_UCB
    assert world.credit()["attributedToObjective"][METRIC] == prior_credit + 1
    after_contract = composer.load_objective(world.client, ORG, GOAL)["success_metrics"]["contract"]
    assert after_contract == before_contract
    after_evidence = composer.strategy_evidence(
        ORG, METRIC, [RIVAL_BEFORE, PLAY], environment_name="synthetic",
        environment_id=ENV, decision_at=NOW)
    _assert_matched_fifth_vote(
        before_evidence=before_evidence, after_evidence=after_evidence,
        before_votes=before_votes, after_votes=after_votes, fifth_vote=vote,
        contract=after_contract, saved_plan=plan, decision_at=NOW)
    asyncio.run(scheduler._run_promotion_eval(settings))
    assert world.credit()["attributedToObjective"][METRIC] == prior_credit + 1
    assert composer.load_objective(world.client, ORG, GOAL)["plan"]["id"] == plan["id"]
    assert len(world.ledger()) == MIN_SAMPLES_FOR_UCB
    assert len(world.rows("goal_plans")) == 2
    # A new environment with a reused name cannot inherit the old Objective.
    world.db.execute("UPDATE environments SET is_active=false WHERE id=%s", (ENV,))
    world.db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (uuid4(), ORG))
    monkeypatch.setattr(composer, "_now", lambda: NOW+timedelta(days=8))
    assert composer.replan_due_objectives(world.client, org_id=ORG, settings=settings) == {
        "scanned": 1, "replanned": 0
    }
    assert len(world.rows("goal_plans")) == 2


@requires_pg
def test_future_receipt_vote_cannot_reorder_a_current_plan(world, monkeypatch):
    """The upper boundary is SQL-backed; a future fifth vote is not today's evidence."""
    for i in range(MIN_SAMPLES_FOR_UCB):
        assert world.measure(world.act(i)).verified >= 1
    last = world.ledger()[-1]
    later = NOW + timedelta(seconds=1)
    world.db.execute("UPDATE strategy_performance_records SET created_at=%s WHERE id=%s",
                     (later, last["id"]))
    order, used, evidence = world.plan(rivals=(RIVAL_BEFORE,))
    assert (order, used) == ([RIVAL_BEFORE, PLAY], False)
    assert evidence[PLAY]["decidedSamples"] == MIN_SAMPLES_FOR_UCB - 1
    monkeypatch.setattr(spl, "_now", lambda: later)
    order, used, evidence = world.plan(rivals=(RIVAL_BEFORE,))
    assert (order, used) == ([PLAY, RIVAL_BEFORE], True)
    assert evidence[PLAY]["decidedSamples"] == MIN_SAMPLES_FOR_UCB


@requires_pg
def test_sdk_definition_receipted_outcome_changes_later_plan_at_same_threshold(world, monkeypatch):
    """A fifth governed outcome from a different SDK definition feeds the existing ledger.

    Uses the existing disposable PostgreSQL receipt/learning relations and
    shared ACTIONED bridge, independent SDK read, credit, and ranking. As
    with World.act, the approved run/receipt is a post-dispatch fixture;
    this is not a signed-in third-connector or actual dispatch claim proof.
    """
    from unittest.mock import Mock

    from app.connectors.sdk import clear_partner_registry
    from app.connectors.sdk.registry import get_public_partner_executor, register_partner_connector
    from app.outcome_packs import registry as packs
    from app.services.approved_measurement_source import approved_write_source
    from app.services.connector_output_refs import collect_connector_output_refs, enrich_invoke_tool_snapshot
    from app.services.gate_write_seal import _fingerprint
    from app.services.tool_types import NormalizedResult
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY
    from tests.connectors.sdk.test_partner_outcome_verification import (
        READ as sdk_read, WRITE as sdk_write, VENDOR as sdk_vendor, handler_map, manifest,
    )

    rivals = (RIVAL_BEFORE,)
    assert world.plan(rivals=rivals)[:2] == ([RIVAL_BEFORE, PLAY], False)
    for i in range(MIN_SAMPLES_FOR_UCB - 1):
        assert world.measure(world.act(i)).verified >= 1
    prior = world.credit()["attributedToObjective"][METRIC]
    assert world.plan(rivals=rivals)[:2] == ([RIVAL_BEFORE, PLAY], False)

    # Register only a new provider definition and matching business recipe.
    # The recipe uses the existing SLA semantics and the SDK's declared ID
    # argument "record" (not a built-in provider name or _id suffix).
    definitions = packs.verification_recipes()
    template_pack, template = next((p, r) for p, r in definitions
        if ACTION in r.match_actions and any(c.metric_key == METRIC for c in r.contributions))
    recipe = template.model_copy(update={
        "key": "sdk-qualification-sla", "source_system": sdk_vendor, "match_actions": [sdk_write],
        "read_action": sdk_read, "record_type": "ticket", "record_id_param": "key",
        "record_id_fields": ["record"], "read_params": {}, "baseline_read": False,
    })
    monkeypatch.setattr(packs, "verification_recipes", lambda: [*definitions, (template_pack, recipe)])

    # Test-owned connector row and independent provider table; no real token,
    # remote network, provider calls, model calls or framework registration changes.
    world.db.execute("ALTER TABLE connectors ADD COLUMN type text, ADD COLUMN vendor text")
    world.db.execute("UPDATE connectors SET type=%s,vendor=%s WHERE id=%s", (sdk_vendor, sdk_vendor, CONNECTOR))
    world.db.execute("CREATE TABLE fixture_sdk_records(id int PRIMARY KEY, account text, state text, priority int)")
    run, receipt, ticket = _ids(100)
    args = {"record": str(ticket), "status": "resolved", "priority": 2, "connector_id": CONNECTOR}
    account = "fixture-sdk-account"

    def scoped_connector(client, org_id, connector_id, *, environment_name):
        rows = world.rows("connectors", "id=%s AND org_id=%s AND environment=%s AND deleted_at IS NULL",
                          (connector_id, org_id, environment_name))
        return rows[0] if len(rows) == 1 else None
    monkeypatch.setattr("app.connectors.repository.get_connector", scoped_connector)
    monkeypatch.setattr("app.connectors.rate_limit.enforce_rate_limit", lambda *_a, **_k: None)

    actions = handler_map()
    def sdk_provider_read(ctx, params):
        # Provider evidence comes from its independent fixture table, not the
        # caller's expected source or the committed write payload.
        assert ctx.expected_measurement_source is None
        observed_id, observed_account, state, priority = world.db.execute(
            "SELECT id,account,state,priority FROM fixture_sdk_records WHERE id=%s", (int(params["key"]),)
        ).fetchone()
        source = {"connector_id": ctx.connector_id, "environment": ctx.environment_name,
                  "account": observed_account, "record_id": str(observed_id)}
        return NormalizedResult(True, sdk_read, {"ticket": {
            "id": observed_id, "state": state, "priority": priority,
            "created_at": "2026-12-08T08:00:00Z", "due_by": "2026-12-08T14:00:00Z",
            "stats": {"resolved_at": "2026-12-08T12:00:00Z"},
        }}, connector_id=ctx.connector_id, measurement_source=source)
    actions["records.get"] = Mock(side_effect=sdk_provider_read)
    clear_partner_registry()
    try:
        register_partner_connector(manifest(), actions, readiness=Mock(return_value=True),
            measurement_identity=lambda _client, org, row: account if (
                org == ORG and row["id"] == CONNECTOR and row["environment"] == "synthetic"
            ) else None)
        source = approved_write_source(world.client, ORG, environment="synthetic",
                                       connector_id=CONNECTOR, action=sdk_write, arguments=args)
        assert source == _source(ticket, account)

        # Same generic in-run seal/receipt contract as S2. The fixture inserts
        # the completed approved run and dispatch-committed receipt, NOT a
        # fabricated claim that the real approval/dispatch route executed.
        fp = _fingerprint(sdk_write, args)
        assert fp and fp != _fingerprint(sdk_write, {**args, "status": "other"})
        definition = {"steps": [{"id": "write-1", "type": "invoke_tool", "config": {"action": sdk_write}}]}
        parameters = {"_core_objective_environment": ENV,
            "play": {"key": PLAY, "version": "1", "objective_id": GOAL,
                     "plan_revision_id": PLAN, "decision_id": _decision(PLAY)},
            APPROVAL_SCOPE_KEY: {"gate_sealed_writes": [
                {"node_id": "write-1", "gate_node_id": "approval", "invoke_action": sdk_write,
                 "arguments": args, "fingerprint": fp}]}}
        world.db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,run_type,status,approval_status,
                         definition_snapshot,parameters,environment,environment_id)
                         VALUES (%s,%s,%s,'execute','completed','approved',%s,%s,'synthetic',%s)""",
                         (run, ORG, WF, Jsonb(definition), Jsonb(parameters), ENV))
        world.db.execute("""INSERT INTO write_invoke_idempotency(id,org_id,idempotency_key,invoke_action,status,
                         claim_generation,authority_run_id,dispatch_claim_generation,dispatch_committed_at,
                         connector_id,original_args) VALUES (%s,%s,%s,%s,'completed',1,%s,1,
                         '2026-12-08T10:00:00Z',%s,%s)""",
                         (receipt, ORG, "invoke:sdk:qualification", sdk_write, run, CONNECTOR,
                          Jsonb({**args, "_approved_measurement_source": source})))
        # Independent fixture provider state initially has the wrong account.
        world.db.execute("INSERT INTO fixture_sdk_records VALUES (%s,'wrong-account','resolved',2)", (ticket,))
        snap = enrich_invoke_tool_snapshot(action=sdk_write, data={"accepted": True}, params=args)
        refs = collect_connector_output_refs([{"status": "completed", "output_snapshot": snap}])
        event = ExecutionOutcomeEvent(org_id=ORG,status="completed",source="api",run_id=run,workflow_id=WF,
                                      metadata={"connector_output_refs": refs})
        assert eo._record_play_actioned_result(world.client,event,"completed","2026-12-08T10:00:01Z")
        actioned, = world.rows("intelligence_outcome_events",
                               "workflow_run_id=%s AND metadata->>'verification_state'='ACTIONED'", (run,))
        assert actioned["metadata"]["governed_receipt"]["source"] == source
        assert actioned["metadata"]["source_record_candidates"][0]["record_id"] == str(ticket)
        assert world.credit()["attributedToObjective"][METRIC] == prior

        # Execute the real SDK guarded executor for every independent read.
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read",
                            lambda ctx, action, params: get_public_partner_executor(action)(ctx, params))
        reader = measurement.tool_reader(world.client, ORG, settings=SimpleNamespace(),
                                          environment_name="synthetic", connector_id=CONNECTOR)
        row = {**actioned, "created_at": (NOW - timedelta(hours=12)).isoformat()}
        assert measurement.measure_actioned_row(world.client, ORG, row, reader=reader, now=NOW).verified == 0
        assert world.credit()["attributedToObjective"][METRIC] == prior
        assert world.plan(rivals=rivals)[:2] == ([RIVAL_BEFORE, PLAY], False)
        world.db.execute("UPDATE fixture_sdk_records SET account=%s WHERE id=%s", (account, ticket))
        result = measurement.measure_actioned_row(world.client, ORG, row, reader=reader, now=NOW)
        assert result.verified >= 1, result.as_dict()
        assert world.credit()["attributedToObjective"][METRIC] == prior + 1
        assert world.plan(rivals=rivals)[:2] == ([PLAY, RIVAL_BEFORE], True)
        assert world.plan(rivals=rivals, org=OTHER_ORG)[:2] == ([RIVAL_BEFORE, PLAY], False)
        assert measurement.measure_actioned_row(world.client, ORG, row, reader=reader, now=NOW).verified == 0
        assert world.credit()["attributedToObjective"][METRIC] == prior + 1
        assert len(world.ledger()) == MIN_SAMPLES_FOR_UCB
        actions["records.change"].assert_not_called()
    finally:
        clear_partner_registry()
