import asyncio
import json
from dataclasses import asdict, replace
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from openai import AsyncOpenAI

from app.config import Settings
from app.services import decision_intelligence_service as decisions
from app.services import model_router
from app.services.nexus_scoped_llm_reader import LLMReadScope
from app.services.model_selector import ModelSelector
from app.services.planner_decision_handoff import issue_planner_decision
from app.services.providers import openai_adapter
from app.services.providers.base import ProviderInvalidResponseError
from tests.master_qa.nexus_sales_benchmark import ARMS, Usage
from tests.master_qa.nexus_sales_reconciliation import (
    Invocation, MeterEntry, assemble_blind_run, canonical_digest, cases_digest, committed_blind_digest,
    labels_digest, score_frozen_run, summarize_frozen_latency,
)
from tests.master_qa.nexus_sales_transport import OfflineTransportObserver
from tests.master_qa.test_nexus_sales_benchmark import CASE, LABELS
from tests.master_qa.test_nexus_sales_reconciliation import PLAN, PINS

MODEL = "gpt-5.4-mini"
SCOPED_MODEL = "gpt-5.4-nano"  # Distinct allowed wire model for the synthetic selector fixture.
SINGLE = replace(PLAN, budget=Usage(2, 60, 40), inputs_sha256=cases_digest((CASE,)), labels_sha256=labels_digest(LABELS[:1]))
KEYS = {arm: Invocation(SINGLE.run_id, SINGLE.scope, CASE.case_id, arm) for arm in ARMS}


class SyntheticProvider:
    """Independent fixture receipts. No billing conclusion is inferred from status alone."""
    def __init__(self, first, genome_model=MODEL):
        self.first = first
        self.genome_model = genome_model
        self.blocked = asyncio.Event()
        self.attempts = {}
        self.receipts = []

    async def handle(self, request, attempt):
        key = attempt.invocation
        count = self.attempts[key] = self.attempts.get(key, 0) + 1
        assert request.headers["authorization"] == "Bearer offline-fixture"
        body = json.loads(request.content)
        expected = self.genome_model if key.arm == "decision-genome" else MODEL
        assert body["model"] == expected and body["max_completion_tokens"] == 96
        assert CASE.facts[0].text in json.dumps(body) and "crm:outcome" not in json.dumps(body)
        if key.arm == "model-only" and count == 1:
            if self.first == "cancel":
                self.blocked.set()
                await asyncio.Event().wait()
            if self.first == "timeout":
                raise httpx.ReadTimeout("fixture has no usage receipt for that attempt", request=request)
            if self.first in {"retry", "rejected"}:
                # The independent fixture counter confirms no usage for this
                # controlled rejection. An arbitrary 429/400 is not proof of that.
                self.receipts.append(MeterEntry(key, attempt.attempt_id, "zero-" + attempt.attempt_id, 0, 0))
                if self.first == "retry":
                    return httpx.Response(429, json={"error": {"message": "fixture limit"}},
                                          headers={"retry-after": "0"})
                return httpx.Response(400, json={"error": {"message": "fixture rejection"}})
        self.receipts.append(MeterEntry(key, attempt.attempt_id, "meter-" + attempt.attempt_id, 28, 14))
        return httpx.Response(200, json={
            "id": "completion-" + attempt.attempt_id, "object": "chat.completion", "created": 0, "model": expected,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": '{"recommendation_id":"defer"}'},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28},
        })


async def _rehearse(monkeypatch, fault, excess_budget=None, *, from_selector=False):
    fixture = SyntheticProvider(fault, SCOPED_MODEL if from_selector else MODEL)
    observer = OfflineTransportObserver(fixture.handle)
    settings = Settings(openai_api_key="", anthropic_api_key="", gemini_api_key="", redis_url="",
                        ai_failover_enabled=False, domain_adaptive_learning_enabled=False)
    router = model_router.ModelRouter(settings)
    router._adapters = {"openai": router._adapters["openai"]}
    monkeypatch.setattr(model_router.ModelRouter, "_assert_model_policy", lambda *_: None)
    monkeypatch.setattr(model_router.ModelRouter, "_enforce_rate_and_budget", lambda *_: None)
    monkeypatch.setattr(model_router.ModelRouter, "_log_model_call", AsyncMock(side_effect=lambda **_: str(uuid4())))
    monkeypatch.setattr(model_router.ModelRouter, "_log_guardrail_event", AsyncMock())
    monkeypatch.setattr(model_router.ModelRouter, "_attest_moderated_nexus_call", AsyncMock())
    monkeypatch.setattr(model_router, "moderate_input", AsyncMock())
    monkeypatch.setattr(model_router, "moderate_output", AsyncMock())
    monkeypatch.setattr(model_router, "get_model_router", lambda: router)
    monkeypatch.setattr(openai_adapter, "asyncio", SimpleNamespace(sleep=AsyncMock()))
    monkeypatch.setattr(decisions, "get_knowledge_graph_service", lambda: SimpleNamespace(
        answer_business_question=AsyncMock(return_value={"status": "missing"})))
    monkeypatch.setattr(decisions, "get_optimization_suggestion_service", lambda _: SimpleNamespace(
        list_suggestions=AsyncMock(return_value={"suggestions": [
            {"id": "qualify", "title": "qualify", "confidence": 0.5},
        ]})))
    monkeypatch.setattr(decisions, "resolve_average_source_reliability", AsyncMock(return_value=None))
    advice = decisions.DecisionIntelligenceService(settings)
    scope = SINGLE.scope
    evidence = CASE.facts[0].text
    options = tuple(decisions.ScopedRecommendationOption(scope.org_id, key, key, evidence)
                    for key in CASE.allowed_options)
    shortlist = json.dumps([{"recommendation_id": o.recommendation_id, "evidence": o.evidence_summary}
                            for o in options], ensure_ascii=True)
    matched_answers = {}

    async def produce(arm):
        if arm == "model-only":
            result = await router.complete(model_router.TaskType.DECISION_REASONING, shortlist,
                                           system_prompt="Choose one listed recommendation_id without taking action.",
                                           response_format=decisions._ScopedRecommendationAnswer, org_id=scope.org_id,
                                           model_override=MODEL, max_tokens=96, use_cache=False)
            return result.parsed["recommendation_id"], 0.75
        if arm == "current-nexus":
            result = await advice.recommend_next_action(scope.org_id, shortlist)
            assert result["advisory_only"]
            option, = result["recommendations"]
            return option["id"], 0.5
        model_scope = LLMReadScope(scope.environment_id, scope.environment, "v2")
        if from_selector:
            selector = ModelSelector(settings)
            selector._router = SimpleNamespace(route_for_sensitivity=lambda *_: MODEL,
                                               resolve_scoped_llm_tier=lambda _: SCOPED_MODEL)
            monkeypatch.setattr("app.services.model_selector.get_supabase_client", lambda _: object())
            monkeypatch.setattr("app.services.model_selector.read_scoped_llm_choice",
                                AsyncMock(return_value="llm:reasoning"))
            selected, decision = await selector.select_scoped_llm_with_decision(scope.org_id, {
                "department": "sales", "intent": "objective_review", "risk_level": "low",
            }, model_scope)
            assert selected["llm_model"] == SCOPED_MODEL and decision is not None
        else:
            decision = issue_planner_decision(scope.org_id, model_scope, "sales:objective_review",
                                              "llm:reasoning", MODEL)
        result = await advice.review_scoped_recommendation(scope.org_id, decision, options)
        assert result is not None and result._observation is not None
        return result._observation.recommendation_id, 0.75

    async def evaluate(arm):
        async def terminal_answer():
            try:
                return await produce(arm)
            except ProviderInvalidResponseError:
                if fault != "rejected" or arm != "model-only":
                    raise
                return None, 0.0
        return await observer.observe_answer(KEYS[arm], PINS[arm], terminal_answer)

    async with httpx.AsyncClient(transport=observer.client_transport(), trust_env=False) as http:
        async with AsyncOpenAI(api_key="offline-fixture", base_url="https://benchmark.invalid/v1",
                               http_client=http, max_retries=0) as sdk:
            router._openai = sdk
            for arm in sorted(ARMS - {"model-only"}):
                matched_answers[KEYS[arm]] = await evaluate(arm)
            if fault == "cancel":
                pending = asyncio.create_task(evaluate("model-only"))
                try:
                    await asyncio.wait_for(fixture.blocked.wait(), timeout=2)
                    assert not observer.trace(KEYS["model-only"], PINS["model-only"]).complete
                finally:
                    pending.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await pending
                matched_answers[KEYS["model-only"]] = (None, 0.0)
            else:
                matched_answers[KEYS["model-only"]] = await evaluate("model-only")
    plan = SINGLE if excess_budget is None else replace(SINGLE, budget=excess_budget)
    digest = canonical_digest(asdict(plan))
    return observer, dict(plan=plan, cases=(CASE,), approved_manifest_digest=digest,
                          observed_source_sha=plan.source_sha, observed_runner_sha256=plan.runner_sha256,
                          traces=tuple(observer.trace(key, PINS[arm]) for arm, key in KEYS.items()),
                          meter_entries=tuple(fixture.receipts), answers=matched_answers,
                          blind_key=b"isolated-test-blinding-key")


async def test_adapter_retry_and_deterministic_arm_reconcile_on_same_case(monkeypatch):
    observer, payload = await _rehearse(monkeypatch, "retry")
    assert observer.states(KEYS["model-only"]) == ("http-429", "http-200")
    assert observer.states(KEYS["current-nexus"]) == ()
    assert observer.states(KEYS["decision-genome"]) == ("http-200",)
    run, reveal = assemble_blind_run(**payload)
    usage = {reveal[blind]: rows[0].usage for blind, rows in run.predictions}
    assert usage == {"model-only": Usage(2, 28, 14), "current-nexus": Usage(0, 0, 0),
                     "decision-genome": Usage(1, 28, 14)}
    scores = score_frozen_run(SINGLE, run, LABELS[:1], approved_manifest_digest=payload["approved_manifest_digest"],
                              prelabel_run_digest=committed_blind_digest(run))
    assert all(score.total == 1 for score in scores.values())


async def test_retry_counts_against_shared_invocation_cap(monkeypatch):
    _, payload = await _rehearse(monkeypatch, "retry", excess_budget=Usage(1, 60, 40))
    with pytest.raises(ValueError, match="exceeds the common budget"):
        assemble_blind_run(**payload)


@pytest.mark.parametrize(("fault", "states"), [
    ("timeout", ("transport-error", "http-200")),
    ("cancel", ("cancelled",)),
])
async def test_unknown_metering_rejects_timed_out_or_cancelled_attempt(monkeypatch, fault, states):
    observer, payload = await _rehearse(monkeypatch, fault)
    assert observer.states(KEYS["model-only"]) == states
    with pytest.raises(ValueError, match="no meter receipt"):
        assemble_blind_run(**payload)


async def test_terminal_rejection_with_independent_zero_receipt_still_counts(monkeypatch):
    observer, payload = await _rehearse(monkeypatch, "rejected")
    assert observer.states(KEYS["model-only"]) == ("http-400",)
    run, reveal = assemble_blind_run(**payload)
    reply, = [rows[0] for blind, rows in run.predictions if reveal[blind] == "model-only"]
    assert reply.option is None and reply.usage == Usage(1, 0, 0)


async def test_unscoped_and_late_background_http_cannot_enter_benchmark_trace():
    never = AsyncMock()
    observer = OfflineTransportObserver(never)
    request = httpx.Request("POST", "https://benchmark.invalid/v1/chat/completions")
    with pytest.raises(ValueError, match="unscoped"):
        await observer.handle(request)
    release = asyncio.Event()

    async def late():
        await release.wait()
        await observer.handle(request)

    with observer.observe(KEYS["model-only"]):
        task = asyncio.create_task(late())
    release.set()
    with pytest.raises(ValueError, match="unscoped"):
        await task
    never.assert_not_awaited()
    assert observer.trace(KEYS["model-only"], PINS["model-only"]).observed_attempt_ids == ()


async def test_bound_terminal_outputs_include_zero_call_arm_and_observed_latency(monkeypatch):
    _, payload = await _rehearse(monkeypatch, "retry")
    assert all(t.answer_sha256 and t.elapsed_ns > 0 for t in payload["traces"])
    timing = summarize_frozen_latency(**{key: value for key, value in payload.items() if key != "answers"})
    assert len(timing) == 3 and all(t.count == 1 and t.p50_ns == t.p95_ns == t.p99_ns > 0
                                    for t in timing.values())


async def test_answer_export_cannot_be_replaced_even_if_metering_is_intact(monkeypatch):
    _, payload = await _rehearse(monkeypatch, "retry")
    payload["answers"][KEYS["model-only"]] = ("qualify", 0.75)
    with pytest.raises(ValueError, match="observed terminal answer"):
        assemble_blind_run(**payload)


async def test_cancellation_cannot_seal_a_terminal_answer(monkeypatch):
    observer, _ = await _rehearse(monkeypatch, "cancel")
    trace = observer.trace(KEYS["model-only"], PINS["model-only"])
    assert trace.answer_sha256 is trace.elapsed_ns is None


async def test_observer_cannot_relabel_or_reseal_a_completed_invocation(monkeypatch):
    observer, _ = await _rehearse(monkeypatch, "retry")
    key = KEYS["model-only"]
    with pytest.raises(ValueError, match="another arm configuration"):
        observer.trace(key, "9" * 64)
    never = AsyncMock(return_value=("qualify", 1.0))
    with pytest.raises(ValueError, match="already open or recorded"):
        await observer.observe_answer(key, PINS["model-only"], never)
    never.assert_not_awaited()


@pytest.mark.asyncio
async def test_request_body_and_attempt_status_can_be_exported_into_receipt_reconciliation(monkeypatch):
    observer, _ = await _rehearse(monkeypatch, "retry")
    models, states = observer.receipt_attempt_evidence(KEYS["model-only"])
    assert tuple(models.values()) == (MODEL, MODEL)
    assert tuple(states.values()) == ("retryable_failure", "completed")
    assert models.keys() == states.keys()
    assert observer.receipt_attempt_evidence(KEYS["current-nexus"]) == ({}, {})


@pytest.mark.asyncio
async def test_cancelled_call_cannot_export_receipt_attempt_evidence(monkeypatch):
    observer, _ = await _rehearse(monkeypatch, "cancel")
    with pytest.raises(ValueError, match="sealed terminal output"):
        observer.receipt_attempt_evidence(KEYS["model-only"])


@pytest.mark.asyncio
async def test_scoped_selector_model_reaches_governed_advisory_request(monkeypatch):
    observer, payload = await _rehearse(monkeypatch, "retry", from_selector=True)
    controls, _ = observer.receipt_attempt_evidence(KEYS["model-only"])
    candidate, states = observer.receipt_attempt_evidence(KEYS["decision-genome"])
    assert set(controls.values()) == {MODEL}
    assert list(candidate.values()) == [SCOPED_MODEL] and list(states.values()) == ["completed"]
    assemble_blind_run(**payload)  # Both control retries and the distinct model have independent meter receipts.
