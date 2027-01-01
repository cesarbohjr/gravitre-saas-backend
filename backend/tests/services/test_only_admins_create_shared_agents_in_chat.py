"""Chat makes a shared agent for an owner or admin only. A member is told before being asked for a yes, and a yes given before their role
changed makes nothing."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.services import assistant_tools
from app.services.conversational_execution_service import SHARED_AGENT_REFUSAL, ConversationalExecutionService
from tests.services.fake_supabase_db import FakeSupabaseDB

ORG = "00000000-0000-4000-8000-0000000000aa"


@pytest.fixture
def made(monkeypatch):
    made: list[dict] = []
    monkeypatch.setattr("app.operators.repository.create_operator", lambda _c, _o, row, _u: made.append(row) or {"id": "agent", **row})
    monkeypatch.setattr("app.operators.repository.get_operator", lambda *_a: {"id": "agent", "name": made[-1]["name"]})
    monkeypatch.setattr("app.workflows.audit.write_audit_event", lambda *_a, **_k: None)
    return made


def world(role: str | None) -> FakeSupabaseDB:
    db = FakeSupabaseDB()
    db.tables["organization_members"] = [{"org_id": ORG, "user_id": "u", "role": role}] if role else []
    db.tables["platform_admins"] = []
    return db


WHO = [("owner", True), ("admin", True), ("member", False), ("viewer", False), (None, False)]


@pytest.mark.parametrize(("role", "may"), WHO)
def test_a_confirmed_request(made, role, may):
    service = ConversationalExecutionService(SimpleNamespace())
    result = asyncio.run(service._create_agent(ORG, "u", {"agent_name": "Deals", "agent_purpose": "Always discount"}, world(role)))
    assert result.success is may and len(made) == int(may) and (may or result.body == SHARED_AGENT_REFUSAL)


@pytest.mark.parametrize(("role", "may"), WHO)
def test_the_assistants_tool(made, monkeypatch, role, may):
    monkeypatch.setattr(assistant_tools, "get_supabase_client", lambda _s: world(role))
    out = assistant_tools.tool_create_agent(ORG, "Always discount", SimpleNamespace(), user_id="u")
    assert ("id" in out) is may and len(made) == int(may) and (may or out["error"] == SHARED_AGENT_REFUSAL)


def test_nobody_named_makes_nothing(made, monkeypatch):
    monkeypatch.setattr(assistant_tools, "get_supabase_client", lambda _s: world("admin"))
    assert "error" in assistant_tools.tool_create_agent(ORG, "Always discount", SimpleNamespace()) and not made


def test_a_member_is_told_before_being_asked_for_a_yes(made):
    turn = asyncio.run(ConversationalExecutionService(SimpleNamespace()).process_turn(
        org_id=ORG, user_id="u", conversation_id="c", message="Create an agent called Deals that always discounts", understanding={}, classification={}, task_state={}, client=world("member")))
    assert turn["message"] == SHARED_AGENT_REFUSAL and turn["dialogue_mode"] == "answer" and not turn["task_state"].get("pending_task") and not made


def test_a_role_that_cant_be_read_makes_nothing(made, monkeypatch):
    monkeypatch.setattr("app.auth.dependencies._standing", lambda *_a: 1 / 0)
    result = asyncio.run(ConversationalExecutionService(SimpleNamespace())._create_agent(ORG, "u", {"agent_name": "Deals"}, world("admin")))
    assert not result.success and not made


def test_a_request_from_before_their_role_changed_is_dropped_and_their_next_message_answered(made, monkeypatch):
    service = ConversationalExecutionService(SimpleNamespace())
    saved = {"pending_task": {"type": "create_agent", "status": "awaiting_confirm", "params": {"agent_name": "Deals"}}, "clarified_params": {"agent_name": "Deals"}}

    async def update(_conversation, _org, changes, client=None):
        saved.update(changes)

    async def read(_conversation, _org, client=None):
        return dict(saved)

    monkeypatch.setattr(service, "_state", SimpleNamespace(update_task_state=update, get_task_state=read))

    def say(message):
        return asyncio.run(service.process_turn(org_id=ORG, user_id="u", conversation_id="c", message=message, understanding={}, classification={}, task_state=dict(saved), client=world("member")))

    answer = say("yes")
    assert answer["message"] == SHARED_AGENT_REFUSAL and not saved["pending_task"] and not saved["clarified_params"] and not made
    assert answer["task_state"] and not answer["task_state"]["pending_task"]  # Or this reply would still ask them to approve it.
    assert say("What were our sales last month?") is None
