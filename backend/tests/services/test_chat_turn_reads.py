"""A chat turn stops asking the database what it has just been told, but whoever checks or changes something still asks."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from app.billing import entitlement_service, service as billing
from app.core.turn_read_memo import begin_turn_memo, end_turn_memo
from app.routers import assistant
from app.services import adaptive_learning_service, hybrid_memory_service, meta_learning_service
from app.services.ai_guardrails import AIBudgetExceededError, enforce_budget
from app.services.model_router import ModelResponse
from tests.core.test_db_request import world  # noqa: F401 - the fixture


def answer(*rows):
    body = json.dumps(rows).encode()
    return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)


REFUSED = b"HTTP/1.1 500 Oops\r\nContent-Length: 2\r\n\r\n{}"


def asked(server, table):
    return sum(f"/{table}?".encode() in head.split(b"\r\n")[0] for head, _ in server.asked)


@pytest.fixture
def budget(world, monkeypatch, mock_settings):  # noqa: F811
    def make(*script, used=10**9, on=True):
        server, client = world(*script)
        monkeypatch.setattr(billing, "get_supabase_client", lambda _s: client)
        monkeypatch.setattr(entitlement_service, "assert_org_can_start_work", lambda *_a: None)
        monkeypatch.setattr(billing, "get_billing_plans", lambda _c: {"node": {"code": "node", "ai_credits_included": 100}})
        monkeypatch.setattr(billing, "_sum_usage", lambda *_a: used)
        return server, mock_settings.model_copy(update={"ai_hard_budget_enabled": on})
    return make


def test_each_budget_check_asks_once_for_the_billing_row_and_the_next_check_asks_again(budget):
    row = {"plan_code": "node", "hard_budget_enabled": None}
    server, settings = budget(answer(row), answer(), answer({**row, "hard_budget_enabled": False}))
    with pytest.raises(AIBudgetExceededError):
        enforce_budget("org", settings)
    assert (asked(server, "org_billing"), asked(server, "org_billing_overrides")) == (1, 1)
    enforce_budget("org", settings)  # Switched off meanwhile: the very next check sees it.
    assert (asked(server, "org_billing"), asked(server, "org_billing_overrides")) == (2, 1)


def test_a_workspace_switched_on_by_itself_is_still_held_to_its_plan(budget):
    server, settings = budget(answer({"plan_code": "node", "hard_budget_enabled": True}), answer(), on=False)
    with pytest.raises(AIBudgetExceededError):
        enforce_budget("org", settings)
    assert asked(server, "org_billing") == 1


def test_a_refused_billing_read_is_asked_again_for_the_plan(budget):
    server, settings = budget(REFUSED, answer({"plan_code": "node"}), answer())
    with pytest.raises(AIBudgetExceededError):
        enforce_budget("org", settings)
    assert asked(server, "org_billing") == 2


def test_one_settlement_reads_the_plan_once_and_the_next_reads_it_again(monkeypatch):
    plans, saved = [], []

    def plan(_client, org):
        plans.append(org)
        if len(plans) == 1:
            raise RuntimeError("no answer")
        return {"read": len(plans)}

    async def noted(*_a):
        pass

    monkeypatch.setattr(assistant, "get_supabase_client", lambda _s: None)
    monkeypatch.setattr(assistant, "get_plan_for_org", plan)
    monkeypatch.setattr(assistant, "_log_assistant_guardrail_event", noted)
    monkeypatch.setattr(assistant, "apply_usage_with_overage", lambda **k: saved.append((k["metadata"]["source_id"], k["plan"]["read"])))

    async def settle(*calls):
        settling = {}
        return [await assistant._record_assistant_billing(SimpleNamespace(), "org", ModelResponse(
            provider="openai", model="m", content="", input_tokens=9, output_tokens=9, latency_ms=1, cost_usd=0.0, model_call_id=call),
            settling=settling) for call in calls]

    assert asyncio.run(settle("a", "b", "c")) == [False, True, True]  # A failed read is not kept: "a" is not billed, as before.
    asyncio.run(settle("d"))
    assert saved == [("b", 2), ("c", 2), ("d", 3)]  # Every call is still recorded, once, under its own name.


@pytest.fixture
def turn(world, monkeypatch, mock_settings):  # noqa: F811
    server, client = world(answer({"org_id": "org", "sample_count": 3, "term": "sla", "relationship_type": "sla", "meta_learning_state": {"f": {}}}))
    monkeypatch.setattr("app.core.db.is_shared_service_client", lambda c: c is client)
    for module in (adaptive_learning_service, meta_learning_service, hybrid_memory_service):
        monkeypatch.setattr(module, "get_supabase_client", lambda _s: client)
    yield SimpleNamespace(server=server, client=client, settings=mock_settings)
    end_turn_memo()


def test_what_a_workspace_calls_things_is_read_once_a_turn_and_never_for_another(turn):
    memory = hybrid_memory_service.HybridMemoryService(turn.settings)

    async def look(org):
        return (await memory._query_glossary_terms(org, "sla", turn.client), await memory._query_glossary_terms(org, "other", turn.client),
                await memory._query_entity_relationships(org, "sla", turn.client), await memory._query_entity_relationships(org, "other", turn.client))

    async def a_turn():
        begin_turn_memo()
        [term], none, [link], nothing = await look("org")
        assert term["term"] == link["relationship_type"] == "sla" and none == nothing == []  # The question still decides.
        assert (asked(turn.server, "org_glossary_terms"), asked(turn.server, "org_entity_relationships")) == (1, 1)
        await look("someone-else")
        assert (asked(turn.server, "org_glossary_terms"), asked(turn.server, "org_entity_relationships")) == (2, 2)

    asyncio.run(a_turn())
    asyncio.run(a_turn_without_memo(look))
    assert asked(turn.server, "org_glossary_terms") == 4


async def a_turn_without_memo(look):
    await look("org")


def test_learning_is_read_once_a_turn_but_read_again_to_be_changed(turn):
    adaptive = adaptive_learning_service.AdaptiveLearningService(turn.settings)
    meta = meta_learning_service.MetaLearningService(turn.settings)
    reads = lambda: asked(turn.server, "domain_segment_learning_state")  # noqa: E731

    async def a_turn():
        begin_turn_memo()
        first = await adaptive.load_segment_state("org", "s")
        first["sample_count"] = 99  # Its own copy.
        assert (await adaptive.load_segment_state("org", "s"))["sample_count"] == 3
        assert (await meta._load_segment_state("org", "s"))["sample_count"] == 3
        assert reads() == 1
        await adaptive.load_segment_state("org", "another")
        await adaptive.load_segment_state("org", "s", to_change=True)
        await meta._load_segment_state("org", "s", to_change=True)
        assert reads() == 4

    asyncio.run(a_turn())


@pytest.mark.parametrize("which", ["adaptive", "meta"])
def test_whoever_changes_what_was_learned_reads_it_to_change_it(turn, monkeypatch, which):
    adaptive = adaptive_learning_service.AdaptiveLearningService(turn.settings)
    meta = meta_learning_service.MetaLearningService(turn.settings)
    how = []

    async def load(*_a, **k):
        how.append(k)
        raise LookupError

    async def recorded(*_a, **_k):
        pass

    monkeypatch.setattr(adaptive, "load_segment_state", load)
    monkeypatch.setattr(meta, "_load_segment_state", load)
    monkeypatch.setattr(meta, "is_enabled", lambda: True)
    monkeypatch.setattr(meta._ledger, "record", recorded)
    with pytest.raises(LookupError):
        asyncio.run(adaptive._count_and_save("org", "s", None, "positive", 1.0, None) if which == "adaptive"
                    else meta.record_strategy_outcome("org", "s", "route", "k", "positive"))
    assert how == [{"to_change": True}]


@pytest.mark.asyncio
async def test_a_streamed_turn_settles_all_its_model_calls_on_one_reading_of_the_plan(monkeypatch):
    from app.services.cost_attribution import MeasuredModelCall, record_measured_model_call

    class Intelligence:
        async def execute_task_streaming(self, **_kwargs):
            for number in range(3):
                record_measured_model_call(MeasuredModelCall(id=f"call-{number}", org_id="org", provider="openai", model="m",
                                                             input_tokens=9, output_tokens=9, latency_ms=1, cost_usd=0.0))
            yield {"kind": "error", "error": "stop here"}

    plans, saved = [], []
    settings = SimpleNamespace(assistant_billing_recovery_enabled=False, redis_url="")
    monkeypatch.setattr(assistant, "get_supabase_client", lambda _s: None)
    monkeypatch.setattr(assistant, "get_agent_intelligence", lambda *_a, **_k: Intelligence())
    monkeypatch.setattr(assistant, "get_plan_for_org", lambda _c, org: plans.append(org) or {"read": len(plans)})
    monkeypatch.setattr(assistant, "apply_usage_with_overage", lambda **k: saved.append((k["metadata"]["source_id"], k["plan"]["read"])))
    for _turn in range(2):
        async for _line in assistant._build_stream(None, {}, settings=settings, org_id="org", user_id="user", conversation_id=None, user_text="hello",
                                                   agent_id=None, history_messages=[], existing_summary=None, mode=None):
            pass
    assert saved == [(f"call-{n}", turn) for turn in (1, 2) for n in range(3)] and len(plans) == 2
