"""ECO-012, DEC-003: every way the live path hands a chat turn to the older one, through the whole turn, with the audit rows read
back from PostgreSQL. The model's decision is given; no provider is called.
"""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.services import unified_turn_classical_fallback as fallback
from app.services import unified_turn_reasoning_service as live
from app.services.unified_turn_fallthrough import LIVE_FALLTHROUGH_REASONS
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.pg_rest import PgRestClient
from tests.operators.test_typed_live_streaming import _complete, _run_typed_turn

pytestmark = requires_pg
SETUP = """CREATE TABLE public.organizations (id uuid primary key, settings jsonb);
CREATE TABLE public.audit_events (id uuid primary key default gen_random_uuid(), org_id uuid not null, action text not null, resource_type text, resource_id uuid not null,
  actor_id uuid not null, metadata jsonb, created_at timestamptz default clock_timestamp());
CREATE TABLE public.audit_logs (id uuid primary key default gen_random_uuid(), org_id uuid not null, action text not null, resource_type text, resource_id uuid,
  actor_id uuid, details jsonb, created_at timestamptz default clock_timestamp());"""
READ = "What changed in my workspace since yesterday?"
PENDING = {"pending_task": {"type": "connector_action", "status": "awaiting_confirm", "params": {"invoke_action": "gmail.messages.send"}}}


def said(kind: str, text: str = "", **more) -> dict:
    return {"outcome_kind": kind, "user_message": text, **more}


# reason: what the model decided, and the turn it was in.
WAYS: dict[str, tuple[dict | None, dict]] = {
    "live_disabled": (None, {"enabled": False}),
    "pending_family_classical_resume": (None, {"message": "yes", "task_state": PENDING}),
    "evidence_plan_required_read": (said("conversational_reply", "Your pipeline is fine."), {"task_state": {"capability_evidence_plan": {"required": [{"action_key": "hubspot_search_deals"}]}}}),
    "outcome_skipped": (said("skipped"), {}),
    "outcome_error": (said("error", error="provider unavailable"), {}),
    "defer_classical_tool_sse": (said("conversational_reply", "Two are.", needs_tool_sse=True), {}),
    "defer_connector_tool_proposal": (said("connector_tool_proposal", tool_name="hubspot_search_contacts"), {"defer": True}),  # Nothing asks for this one today
    "violates_no_pending_hold": (said("conversational_reply", "Reply `abandon` or `hold` first."), {}),
    "false_connector_disconnect_claim": (said("conversational_reply", "HubSpot is not connected to this workspace."), {}),
    "write_plan_unavailable": (said("connector_tool_proposal", tool_name="hubspot_make_tea", requires_write_approval=True), {}),
    "read_tool_classical": (said("connector_tool_proposal", tool_name="hubspot_search_contacts"), {}),
    "promised_read": (said("conversational_reply", "I'll check your workflow runs now."), {"message": READ}),
    "unhandled_kind_future_kind": (said("future_kind", "Something new."), {}),
}


@pytest.fixture(scope="module")
def pg():
    with pg_cluster() as cluster:
        cluster.psql(SETUP)
        yield cluster


async def turn(pg, decision: dict | None, *, message="Explain what a churn rate means.", task_state=None, enabled=True, defer=False):
    """A whole typed turn. Only the model's decision, and the state the turn starts in, are arranged."""
    org, user, conversation, served = str(uuid4()), str(uuid4()), str(uuid4()), []
    pg.psql(f"INSERT INTO public.organizations VALUES ('{org}', '{{}}')")
    result = live.UnifiedTurnShadowResult(**decision) if decision else None
    apply = live.apply_unified_turn_live
    client = PgRestClient(pg)

    async def through(**kwargs):
        kwargs.update(org_id=org, user_id=user, conversation_id=conversation, client=client, message=message, task_state=dict(task_state or {}),
                      settings=MagicMock(unified_turn_live_enabled=enabled, openai_api_key="sk-test"), classification={"requires_action": False})
        kwargs["connected_integrations"] = ["hubspot"]
        served.append(await apply(**kwargs))
        return served[-1]

    with (
        patch.object(live, "run_unified_turn_shadow", AsyncMock(return_value=result)),
        patch("app.services.unified_turn_pending_live.resolve_unified_live_pending_reply", AsyncMock(return_value=None)),
        patch.object(fallback, "should_defer_unified_turn_live_to_classical", (lambda **_k: True) if defer else fallback.should_defer_unified_turn_live_to_classical),
    ):
        timeline = await _run_typed_turn(through, query=f"{message} {uuid4().hex[:6]}")
    rows = [SimpleNamespace(**row) for row in json.loads(pg.value(
        "SELECT coalesce(json_agg(r ORDER BY r.created_at), '[]') FROM (SELECT action, metadata, resource_id, actor_id, created_at FROM public.audit_events "
        f"WHERE org_id='{org}' AND action LIKE 'unified_turn.%') r"))]
    logs = pg.value(f"SELECT count(*) FROM public.audit_logs WHERE org_id='{org}' AND action LIKE 'unified_turn.%'")
    return SimpleNamespace(served=served, rows=rows, logs=logs, said=_complete(timeline).full_content, user=user, conversation=conversation)


def test_every_known_reason_has_a_way_here():
    assert LIVE_FALLTHROUGH_REASONS <= set(WAYS)


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", sorted(WAYS))
async def test_a_turn_handed_over_is_saved_as_handed_over_and_still_answered(pg, reason):
    decision, turned = WAYS[reason]
    seen = await turn(pg, decision, **turned)
    assert seen.served == [None]
    # One row, and it never says the live path finished it.
    assert [(r.action, r.actor_id, r.resource_id) for r in seen.rows] == [("unified_turn.live.fallthrough", seen.user, seen.conversation)]
    saved = seen.rows[0].metadata
    assert (saved["fallthrough_reason"], saved["live_served"], saved["classical_path_active"]) == (reason, False, True)
    assert "turn_terminal_state" not in saved and seen.logs == "1"
    assert seen.said.strip()  # The other path answered.


@pytest.mark.asyncio
async def test_a_turn_the_live_path_answers_is_saved_as_completed_once(pg):
    seen = await turn(pg, said("conversational_reply", "It is the share of customers who leave."))
    assert [r.action for r in seen.rows] == ["unified_turn.live.completed"] and seen.rows[0].metadata["live_served"] is True
    assert "share of customers who leave" in seen.said


@pytest.mark.asyncio
@pytest.mark.parametrize("live_checks", [True, False])
async def test_a_promise_to_do_something_is_reworded_and_saved_as_it_was_said(pg, live_checks):
    """Its words are in the log only while the live checks, which read them there, are switched on."""
    with patch.object(live, "get_settings", return_value=SimpleNamespace(unified_turn_audit_keeps_words=live_checks)):
        seen = await turn(pg, said("conversational_reply", "I'll look into the export now."))
    assert [r.action for r in seen.rows] == ["unified_turn.live.completed"]
    saved = seen.rows[0].metadata
    assert "haven't run it yet" in seen.said and ("haven't run it yet" in saved["user_message"]) is live_checks
    assert saved["user_message_chars"] > 20 and (live_checks or saved["user_message"] == "")


@pytest.mark.asyncio
async def test_a_promised_read_that_runs_at_once_is_saved_as_completed_once(pg):
    ran = AsyncMock(return_value={"message": "Three runs changed.", "terminal_state": "COMPLETED", "execution_observations": []})
    with patch("app.services.offered_action_continuation.resolve_offered_action_turn", return_value=SimpleNamespace(kind="execute_read", offered=MagicMock())), patch(
            "app.services.offered_action_continuation.execute_offered_read", ran), patch("app.services.offered_action_continuation.persist_offered_action", AsyncMock(return_value={})):
        seen = await turn(pg, said("conversational_reply", "I'll check your workflow runs now."), message=READ)
    ran.assert_awaited_once()
    assert [r.action for r in seen.rows] == ["unified_turn.live.completed"] and seen.served != [None]


@pytest.mark.asyncio
async def test_a_stopped_turn_is_saved_as_cancelled_and_nobody_else_answers(pg):
    seen = await turn(pg, said("skipped", "Half a sentence", fallthrough_reason="chat_stop", error="stopped"))
    assert [r.action for r in seen.rows] == ["unified_turn.live.cancelled"] and seen.served[0]["turn_terminal_state"] == "cancelled"
    assert not seen.said.strip()
