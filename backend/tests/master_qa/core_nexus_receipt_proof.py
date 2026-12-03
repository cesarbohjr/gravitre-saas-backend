"""Test-only adapter over actual Core records; no shipping learning caller."""
from dataclasses import replace
from datetime import datetime, timezone
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.config import Settings
from app.plays.verification import SourceVerificationEvidence, record_source_verified_play_result
from app.services.execution_outcome import ExecutionOutcomeEvent, _record_play_actioned_result
from app.services.intelligence_router import IntelligenceRouter
from app.services.model_selector import ModelSelector
from app.services.nexus_governed_decision_binding import (
    Actioned, Boundary, Decision, Eligibility, Receipt, Scope, SourceRecord, Step,
    VerifiedResult, resolve_attribution,
)
from app.services.nexus_outcome_provenance import verified_play_result
from app.services.strategy_performance_ledger import StrategyPerformanceLedger
from app.workflows.repository import get_run_with_steps
from tests.db.test_nexus_environment_scope_pg import FIXTURE, apply, read, rollback, sql_value
from tests.db.test_nexus_governed_receipt_planner_pg import ScopedPlannerRead, TASK
from tests.master_qa.canonical_pg_repository import PgRepositoryClient


async def prove_core_receipt_to_scoped_planner(pg, monkeypatch, *, org, run_id, captured, observed_contact):
    """Reuse real persisted run, step and settled write ledger; keep learn test-only."""
    assert len(captured) == 1
    step_id, key = captured.pop()
    client = PgRepositoryClient(pg)
    run = get_run_with_steps(client, org, run_id, "synthetic")
    assert run["status"] == "completed"
    assert get_run_with_steps(client, org, run_id, "other") is None
    step, = [s for s in run["steps"] if s["step_id"] == step_id]
    observation = step["output_snapshot"]
    assert step["status"] == "completed" and observation["outcome_verified"] is True
    rows = json.loads(pg.value(
        "SELECT coalesce(json_agg(row_to_json(w)), '[]') FROM public.write_invoke_idempotency w "
        "WHERE org_id=" + sql_value(org) + " AND authority_run_id=" + sql_value(run_id) +
        " AND idempotency_key=" + sql_value(key)
    ))
    stored, = rows
    assert stored["status"] == "completed" and stored["dispatch_committed_at"]
    assert stored["dispatch_claim_generation"] == stored["claim_generation"]
    assert stored["connector_id"] == "local-conn" and stored["invoke_action"] == "hubspot.contacts.create"
    record_id = stored["result"]["data"]["id"]
    assert record_id == observation["verification"]["resource_id"] == observed_contact["id"]

    # The shared master-QA fixture stores the compact execution event only.
    # Extend that disposable fixture with the real Play outcome fields and
    # run the canonical projection once from durable verified output.
    pg.psql("ALTER TABLE public.intelligence_outcome_events "
            "ADD COLUMN agent_id uuid, ADD COLUMN connector_id uuid, ADD COLUMN confidence_score numeric, "
            "ADD COLUMN before_value numeric, ADD COLUMN after_value numeric;")
    now = datetime.now(timezone.utc).isoformat()
    assert _record_play_actioned_result(client, ExecutionOutcomeEvent(
        org_id=org, status="completed", source="workflow", run_id=run_id,
        workflow_id=run["workflow_id"],
        metadata={"invoke_action": stored["invoke_action"], "result_data": stored["result"]["data"],
                  "verification": {"verified": True}},
    ), "completed", now)
    actioned, = client.table("intelligence_outcome_events").select("*").eq(
        "org_id", org).eq("workflow_run_id", run_id).eq("outcome_event", "play_business_result").execute().data
    assert actioned["metadata"]["verification_state"] == "ACTIONED"
    # The distinct measurement is a synthetic fixture count of the
    # independently re-read record, not a customer/business KPI.
    evidence = SourceVerificationEvidence(
        "hubspot", "contact", record_id, "local_fixture_independent_readback", now,
        0, int(observed_contact["id"] == record_id), "business_metric", metric_key="fixture_record_observed",
    )
    measured = record_source_verified_play_result(
        client, org_id=org, actioned_outcome_id=actioned["id"], evidence=evidence, success=True,
    )
    measured, = client.table("intelligence_outcome_events").select("*").eq(
        "org_id", org).eq("id", measured["id"]).execute().data
    assert measured["metadata"]["verified_from_actioned_outcome_id"] == actioned["id"]
    verified = verified_play_result(measured, org, "business_metric_improved")
    assert verified and not verified_play_result(actioned, org, "business_metric_improved")

    # The explicit decision reference, policy and strategy are test-only.
    # Do not infer them from the action, or claim this link already exists in Core.
    boundary = Boundary(org, run["environment"])
    scope = Scope(boundary, "model-selector", "v2", "sales:objective_review")
    authority = Step(run_id, run["workflow_id"], 1, step_id)
    source = SourceRecord(stored["connector_id"], evidence.record_type, record_id)
    linked = Actioned(boundary, actioned["id"], stored["id"], authority, key, stored["invoke_action"], source)
    receipt = Receipt(boundary, stored["id"], authority, key, stored["invoke_action"], source,
                      "qa-decision", stored["dispatch_claim_generation"], stored["claim_generation"], "finalized", True)
    keys = frozenset({"llm:fast", "llm:standard"})
    decision = Decision(scope, "qa-decision", authority, "llm:fast", keys)
    result = VerifiedResult(boundary, measured["id"], actioned["id"], run_id, source, verified, "success")
    eligibility = Eligibility(scope, keys, True, True)
    def resolve(receipt_row=receipt, eligible=eligibility):
        return resolve_attribution(result, actioned=[linked], receipts=[receipt_row],
                                   decisions=[decision], eligibility=eligible)
    assert resolve(replace(receipt, verified_write=False)) is None
    assert resolve(replace(receipt, receipt_id="missing")) is None
    assert resolve(eligible=replace(eligibility, scope=replace(scope, boundary=Boundary(org, "other")))) is None
    attributed = resolve()
    assert attributed and attributed.receipt_id == stored["id"]

    pg.psql(FIXTURE.read_text())
    pg.psql("INSERT INTO scope_proof.environment VALUES (" + sql_value(org) + ",'synthetic'),(" +
            sql_value(org) + ",'other')")
    settings = Settings(openai_api_key="", anthropic_api_key="", gemini_api_key="", redis_url="",
                        domain_adaptive_learning_enabled=False)
    monkeypatch.setattr("app.services.meta_learning_service.get_meta_learning_service",
                        lambda _: SimpleNamespace(is_enabled=lambda: False))
    monkeypatch.setattr("app.services.intelligence_overview_policy.load_overview_policy", lambda *_: {})
    monkeypatch.setattr("app.services.org_learning_profile_service.get_org_learning_profile_service",
                        lambda _: SimpleNamespace(load_profile=AsyncMock(return_value={})))

    async def later(s):
        completed = []
        def ledger_factory(_):
            ledger = StrategyPerformanceLedger(settings)
            monkeypatch.setattr(ledger, "_client", lambda: ScopedPlannerRead(pg, s, completed))
            async def rank(org_id, candidates, *, segment_key):
                assert (org_id, segment_key) == (s.boundary.tenant_id, s.segment_key)
                return [dict(strategy_key=k, decided_samples=5, win_rate=1., ucb_score=1.8) for k in candidates]
            monkeypatch.setattr(ledger, "rank_strategies", rank)
            return ledger
        monkeypatch.setattr("app.services.model_selector.get_strategy_performance_ledger", ledger_factory)
        router = IntelligenceRouter.__new__(IntelligenceRouter)
        router.settings, router._model_selector = settings, ModelSelector(settings)
        selected, _ = await router._select_model_and_overview(s.boundary.tenant_id, TASK)
        assert len(completed) == 2
        return selected["llm_tier"]

    assert await later(scope) == "standard"
    kwargs = dict(org=org, evidence=attributed.evidence_id, segment=scope.segment_key,
                  strategy=attributed.selected_key, consumer=scope.consumer, policy=scope.policy_version)
    update = apply(pg, "synthetic", **kwargs)
    assert update["status"] == "applied"
    assert apply(pg, "synthetic", **kwargs)["status"] == "duplicate"
    assert await later(scope) == "fast"
    assert await later(replace(scope, boundary=Boundary(org, "other"))) == "standard"
    assert read(pg, "synthetic", org=org, segment=scope.segment_key, strategy="llm:standard") is None
    kwargs.pop("evidence")
    assert rollback(pg, "other", update["history_id"], **kwargs) == "not_found"
    assert rollback(pg, "synthetic", update["history_id"], **kwargs) == "rolled_back"
    assert await later(scope) == "standard"
