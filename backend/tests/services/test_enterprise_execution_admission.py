"""Offline concurrency and provider-admission probes using the real service code."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
from types import SimpleNamespace

import pytest

from app.operators.repository import claim_operator_action, finalize_operator_action, OperatorStepAlreadyClaimed
from app.outcome_packs.memory_store import MemoryStore
from app.services import model_router as models
from app.services.autonomous_budget_service import AutonomousBudgetExceededError, AutonomousBudgetUnavailableError
from app.services.providers.base import CompletionOptions, CircuitBreaker, ProviderUnavailableError, ProviderResponse, StreamChunk
from app.services.providers.failover import run_failover, run_failover_stream


def _store(tokens=100_000):
    db = MemoryStore()
    db.tables["organizations"] = [{"id": "org", "settings": {}}]
    db.tables["operators"] = [{"id": "op", "org_id": "org", "status": "active", "execution_mode": "auto_trusted_scopes",
                               "auto_run_max_tokens_per_day": tokens, "auto_run_max_spend_usd_per_day": 10}]
    return db


def _router(db, monkeypatch):
    router = models.ModelRouter.__new__(models.ModelRouter)
    router.settings = SimpleNamespace()
    monkeypatch.setattr(models, "get_supabase_client", lambda _: db)
    return router


class Adapter:
    def __init__(self, fail=False, available=True):
        self.fail, self.available, self.calls = fail, available, 0
    def is_available(self):
        return self.available
    async def complete(self, messages, model, options):
        self.calls += 1
        if self.fail:
            raise ProviderUnavailableError("openai", "uncertain attempt")
        return ProviderResponse(content="ok", prompt_tokens=1, completion_tokens=1, total_tokens=2,
                                model_used=model, provider_used="openai", latency_ms=1)
    async def stream(self, messages, model, options):
        response = await self.complete(messages, model, options)
        yield StreamChunk(done=True, response=response)


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_provider_refusal_is_before_egress_and_never_fails_over(monkeypatch, stream):
    db = _store(tokens=0)
    router = _router(db, monkeypatch)
    messages = [{"role": "user", "content": "test"}]
    options = CompletionOptions(max_tokens=20)
    admission = router._autonomous_attempt_admission("org", "op", messages, options)
    primary, rival = Adapter(), Adapter()
    kwargs = dict(before_attempt=admission)
    args = ({"openai": primary, "anthropic": rival},
            [("openai", "gpt-5.5"), ("anthropic", "claude-sonnet-4-6")], messages, options, CircuitBreaker())
    with pytest.raises(AutonomousBudgetExceededError):
        if stream:
            async for _ in run_failover_stream(*args, **kwargs):
                pytest.fail("unexpected provider chunk")
        else:
            await run_failover(*args, **kwargs)
    assert primary.calls == rival.calls == 0
    assert not db.rows("operator_autonomous_usage_daily")


@pytest.mark.asyncio
async def test_each_attempt_is_reserved_unavailable_is_free_and_uncertain_charge_is_retained(monkeypatch):
    db = _store()
    router = _router(db, monkeypatch)
    messages = [{"role": "system", "content": "authority"}, {"role": "user", "content": "x" * 200}]
    options = CompletionOptions(max_tokens=20)
    absent, primary, rival = Adapter(available=False), Adapter(fail=True), Adapter()
    admission = router._autonomous_attempt_admission("org", "op", messages, options)
    await run_failover({"gemini": absent, "openai": primary, "anthropic": rival},
        [("gemini", "unknown"), ("openai", "gpt-5.5"), ("anthropic", "claude-sonnet-4-6")],
        messages, options, CircuitBreaker(), before_attempt=admission)
    row, = db.rows("operator_autonomous_usage_daily")
    assert absent.calls == 0 and primary.calls == rival.calls == 1
    assert row["token_count"] > 2 * 9 * 220
    assert row["spend_usd"] > 0
    # A subsequent call has a fresh debit, not an allowance inherited from the prior call.
    prior = row["token_count"]
    await admission("openai", "gpt-5.5")
    assert db.rows("operator_autonomous_usage_daily")[0]["token_count"] > prior


@pytest.mark.asyncio
async def test_unreadable_operator_and_unknown_price_fail_closed(monkeypatch):
    db = _store()
    router = _router(db, monkeypatch)
    admission = router._autonomous_attempt_admission("org", "op", [{"role": "user", "content": "x"}],
                                                    CompletionOptions(max_tokens=10))
    with pytest.raises(AutonomousBudgetUnavailableError):
        await admission("openai", "unknown-price")
    db.tables["operators"] = []
    with pytest.raises(AutonomousBudgetUnavailableError):
        await admission("openai", "gpt-5.5")
    assert not db.rows("operator_autonomous_usage_daily")


def test_manual_and_automatic_step_attempt_share_one_durable_claim():
    class Store(MemoryStore):
        barrier = Barrier(2)
        lock = Lock()
        def table(self, name):
            query = super().table(name)
            execute = query.execute
            def wrapped():
                with self.lock:
                    result = execute()
                if query.op == "select":
                    self.barrier.wait(timeout=5)
                return result
            query.execute = wrapped
            return query
    db = Store()
    args = dict(org_id="org", operator_id="op", session_id="session", plan_id="plan",
                operator_version_id="v", step_id="step", action_type="execute_workflow", created_by="actor")
    def run(_):
        try:
            return claim_operator_action(db, **args)
        except OperatorStepAlreadyClaimed:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = [row for row in pool.map(run, range(2)) if row]
    assert len(claims) == 1
    action = finalize_operator_action(db, claims[0], status="running", workflow_run_id="run")
    assert action["workflow_run_id"] == "run"
    assert len(db.rows("operator_actions")) == 1


def test_historical_claim_and_uncertain_dispatch_cannot_replay():
    db = MemoryStore()
    args = dict(org_id="org", operator_id="op", session_id="session", plan_id="plan",
                operator_version_id="v", step_id="step", action_type="execute_workflow", created_by="actor")
    claim_operator_action(db, **args)
    # No completion was recorded; crash could have occurred after dispatch.
    with pytest.raises(OperatorStepAlreadyClaimed):
        claim_operator_action(db, **args)
    assert db.rows("operator_actions")[0]["status"] == "requested"


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_model_router_complete_and_prepared_stream_reject_before_model_egress(monkeypatch, stream):
    db = _store(tokens=0)
    router = _router(db, monkeypatch)
    router.settings = SimpleNamespace(disable_ai=False, ai_failover_enabled=False)
    router._cache = {}
    provider = Adapter()
    router._adapters = {"openai": provider}
    router._breaker = CircuitBreaker()
    router._start_input_moderation = lambda _: None
    router._assert_model_policy = lambda *_: None
    router._enforce_rate_and_budget = lambda *_: None
    router._reserve_trial_call = lambda *args: args[-1]
    args = dict(task_type=models.TaskType.WORKFLOW_PLANNING, prompt="test", org_id="org",
                operator_id="op", autonomous_run=True, max_tokens=20, model_override="gpt-5.5")
    if stream:
        prepared = await router.prepare_stream(**args)
        assert not db.rows("operator_autonomous_usage_daily")
        with pytest.raises(AutonomousBudgetExceededError):
            async for _ in router.stream(prepared):
                pytest.fail("unexpected provider response")
    else:
        with pytest.raises(AutonomousBudgetExceededError):
            await router.complete(**args)
    assert provider.calls == 0


@pytest.mark.asyncio
async def test_observed_excess_is_charged_not_forgiven(monkeypatch):
    db = _store()
    router = _router(db, monkeypatch)
    admission = router._autonomous_attempt_admission("org", "op", [{"role": "user", "content": "x"}],
                                                    CompletionOptions(max_tokens=20))
    await admission("openai", "gpt-5.5")
    reserved = db.rows("operator_autonomous_usage_daily")[0]["token_count"]
    await admission.observe(reserved + 5, 0, 0)
    assert db.rows("operator_autonomous_usage_daily")[0]["token_count"] == reserved + 5
    with pytest.raises(AutonomousBudgetUnavailableError):
        await admission.observe(reserved + 5, 0, 0)
