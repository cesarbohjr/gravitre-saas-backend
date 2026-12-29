"""A database call on the event loop stops every other request until it returns. These ran in each Chat turn (found by tracing, 2026-12-29)."""
import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.operators import react_engine
from app.operators.react_engine import ReActEngine
from app.services import outcome_learning_service, proactive_guidance_service, response_evaluation_service, user_intelligence
from app.services.tool_types import ToolContext


class Database:
    """Answers anything with no rows, and notes who asked."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, threading.Thread]] = []

    def table(self, name):
        query = MagicMock()
        for step in ("select", "insert", "eq", "gte", "limit", "order", "in_"):
            getattr(query, step).return_value = query
        query.execute = lambda: (self.asked.append((name, threading.current_thread())), SimpleNamespace(data=[]))[1]
        return query


def off_the_loop(db: Database, *tables: str) -> None:
    assert {name for name, _ in db.asked} >= set(tables), db.asked
    assert not [name for name, thread in db.asked if thread is threading.main_thread()]


def test_what_was_asked_is_noted(monkeypatch):
    db = Database()
    monkeypatch.setattr(user_intelligence, "get_supabase_client", lambda *_: db)
    asyncio.run(user_intelligence.UserIntelligenceService().record_query(None, org_id="o", user_id="u", query="How is my goal?"))
    off_the_loop(db, "user_query_patterns")


def test_it_is_still_noted_when_the_person_leaves(monkeypatch):
    db = Database()
    held, table = threading.Event(), db.table
    monkeypatch.setattr(db, "table", lambda name: setattr(query := table(name), "execute", lambda ask=query.execute: (held.wait(2), ask())[1]) or query)
    monkeypatch.setattr(user_intelligence, "get_supabase_client", lambda *_: db)

    async def main():
        turn = asyncio.create_task(user_intelligence.UserIntelligenceService().record_query(None, org_id="o", user_id="u", query="How is my goal?"))
        await asyncio.sleep(0.05)
        turn.cancel()
        with pytest.raises(asyncio.CancelledError):
            await turn
        held.set()
        await asyncio.sleep(0.2)

    asyncio.run(main())
    off_the_loop(db, "user_query_patterns")


def test_suggestions_the_person_turned_off(monkeypatch):
    db = Database()
    monkeypatch.setattr(proactive_guidance_service, "get_supabase_client", lambda *_: db)
    service = proactive_guidance_service.ProactiveGuidanceService(SimpleNamespace())
    assert asyncio.run(service._load_suppressed("u", "o", None)) == set()
    off_the_loop(db, "user_preferences")


def test_recent_feedback():
    db = Database()
    assert asyncio.run(response_evaluation_service.consolidate_recent(None, "o", client=db)) == []
    off_the_loop(db, "message_feedback")


@pytest.mark.parametrize("strict", [False, True])
def test_the_learning_ledger(monkeypatch, strict):
    db = Database()
    service = outcome_learning_service.OutcomeLearningService(SimpleNamespace())
    monkeypatch.setattr(service, "_mirror_clickhouse", lambda *_: None)
    by = []
    monkeypatch.setattr("app.core.durable_insert.insert_once", lambda *a, **k: (by.append(threading.current_thread()), (True, False))[1])
    asyncio.run(service._insert_event({"org_id": "o"}, client=db, strict=strict))
    if strict:
        assert by and by[0] is not threading.main_thread()
    else:
        off_the_loop(db, service.TABLE)


def test_a_failed_strict_write_is_still_raised(monkeypatch):
    service = outcome_learning_service.OutcomeLearningService(SimpleNamespace())
    monkeypatch.setattr("app.core.durable_insert.insert_once", lambda *a, **k: (False, False))
    with pytest.raises(RuntimeError):
        asyncio.run(service._insert_event({"org_id": "o"}, client=Database(), strict=True))


def test_the_write_gate_and_a_stop_pressed_while_it_answers():
    by, stopped = [], []
    engine = ReActEngine(settings=SimpleNamespace(), registry=MagicMock())
    engine.registry.list_connected_integrations = lambda *a, **k: by.append(threading.current_thread()) or ["freshservice"]
    engine.registry.execute_tool = AsyncMock(return_value={"success": True})
    ctx = ToolContext(settings=SimpleNamespace(), client=MagicMock(), org_id="o", actor_id="u", conversation_id="c")

    def gate(*_a, **_k):  # The workspace lets this one run unasked; the person presses Stop at that moment.
        by.append(threading.current_thread())
        stopped.append(True)

    with patch("app.services.react_write_gate.block_react_write_execution", gate), \
         patch("app.services.react_write_gate.tool_requires_user_write_approval", lambda *a, **k: (True, "freshservice.tickets.update_status", "freshservice", "Update")), \
         patch.object(react_engine, "_react_loop_stop_requested", lambda _ctx: bool(stopped)):
        seen = asyncio.run(engine._execute_tool_call(ctx, "freshservice_tickets_update_status", {}))
    assert len(by) == 2 and threading.main_thread() not in by
    assert seen["error_code"] == "write_commit_interrupted" and seen["provider_invoked"] is False
    engine.registry.execute_tool.assert_not_awaited()


def test_the_answers_trust_note_and_the_live_approval_lookup_are_not_on_the_loop():
    """Both read the database, deep inside one long turn, so the call itself is checked."""
    import ast
    import inspect

    from app.operators import agent_intelligence
    from app.services import unified_turn_reasoning_service

    for module, name in ((agent_intelligence, "build_trust_metadata"), (unified_turn_reasoning_service, "resolve_user_write_approval_required")):
        tree = ast.parse(inspect.getsource(module))
        named = lambda node: getattr(node, "attr", None) or getattr(node, "id", None)  # noqa: E731
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
        assert not [c for c in calls if named(c.func) == name]
        assert [c for c in calls if named(c.func) == "run_io" and c.args and named(c.args[0]) == name]
