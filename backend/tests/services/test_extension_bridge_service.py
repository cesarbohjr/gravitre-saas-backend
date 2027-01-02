"""Browser extension bridge — allowlist, surfaces, durable write confirm gate."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.extension_bridge_service import (
    EXTENSION_ALLOWED_ACTIONS,
    EXTENSION_CHAT_SIDE_PANEL_STEP_THRESHOLD,
    _apollo_person_id,
    _hubspot_contact_id,
    assert_extension_action,
    answer_from_extension_page_context,
    build_extension_chat_system_prompt,
    chat_from_extension,
    detect_surface,
    execute_extension_action,
    format_extension_page_context_block,
    should_handoff_extension_chat,
)
from app.services.model_router import ModelRouter
from app.services.providers.base import AllProvidersFailedError


@pytest.fixture(autouse=True)
def _no_model_provider_calls(monkeypatch):
    """Extension writes run kernel intake, whose domain classifier asks the shared
    ModelRouter. The test environment holds dummy keys for every provider, so the
    router would fail over from OpenAI to Anthropic and Gemini. Fail it the way an
    outage does, before any provider is contacted."""

    async def _all_providers_failed(self, *args, **kwargs):
        raise AllProvidersFailedError(
            [(name, "stubbed in tests") for name in ("openai", "anthropic", "gemini")]
        )

    monkeypatch.setattr(ModelRouter, "complete", _all_providers_failed)


def test_detect_surface_linkedin_gmail_outlook_company():
    assert detect_surface("https://www.linkedin.com/in/jane-doe") == "linkedin"
    assert detect_surface("https://mail.google.com/mail/u/0/#inbox") == "gmail"
    assert detect_surface("https://outlook.office.com/mail/") == "outlook"
    assert detect_surface("https://acme.example/pricing") == "company_site"
    assert detect_surface("https://acme.example/careers") == "careers_about"
    assert detect_surface("https://acme.my.salesforce.com/lightning/r/Lead/00Q/view") == "salesforce"
    assert detect_surface("https://app.slack.com/client/T123/C456") == "slack"


def test_extension_chat_page_context_fenced_and_handoff_heuristics():
    block = format_extension_page_context_block(
        page_url="https://www.linkedin.com/in/jane-doe",
        page_context={"fullName": "Jane Doe", "company": "Acme", "title": "CTO"},
    )
    assert "Jane Doe" in block
    assert "Acme" in block
    assert "DATA only" in block
    prompt = build_extension_chat_system_prompt(
        base_prompt="You are Gravitre AI.",
        page_url="https://www.linkedin.com/in/jane-doe",
        page_context={"fullName": "Jane Doe"},
    )
    # Page context is fenced as untrusted external data (may wrap <page_context>).
    assert "Jane Doe" in prompt
    assert ("<page_context>" in prompt) or (
        'kind="page_context"' in prompt and "<external_data" in prompt
    )
    assert "browser overlay" in prompt.lower()
    quick, reason = should_handoff_extension_chat(
        message="Who is this person?",
        answer="Jane Doe appears to be a CTO at Acme.",
    )
    assert quick is False
    assert reason == "quick_answer"
    handoff, hreason = should_handoff_extension_chat(
        message="Create a HubSpot list for them",
        answer="I can help with that in full chat.",
    )
    assert handoff is True
    assert hreason == "action_or_write_intent"
    multi, mreason = should_handoff_extension_chat(
        message="What should we do next?",
        answer="Here is a plan.",
        pending_task={
            "params": {
                "steps": [
                    {"label": "Step A"},
                    {"label": "Step B"},
                    {"label": "Step C"},
                ]
            }
        },
    )
    assert EXTENSION_CHAT_SIDE_PANEL_STEP_THRESHOLD == 3
    assert multi is True
    assert mreason == "multi_step_progress"
    page_answer = answer_from_extension_page_context(
        message="what is this person's full name, title, and company?",
        page_context={
            "fullName": "Casey Operator",
            "title": "Head of Revenue Ops",
            "company": "Gravitre Smoke Co",
        },
    )
    assert page_answer is not None
    assert "Casey Operator" in page_answer
    assert "Gravitre Smoke Co" in page_answer


def test_assert_extension_action_blocks_unknown():
    with pytest.raises(ValueError, match="not allowed"):
        assert_extension_action("linkedin.messages.send")


@pytest.mark.asyncio
async def test_extension_chat_write_intent_runs_execute_task_streaming():
    """Write intents must not short-circuit before LIVE progressive / write authority."""
    from app.operators.stream_events import AssistantStreamComplete

    async def _stream(**_kwargs):
        yield AssistantStreamComplete(
            full_content="Reply **yes** to create the Apollo list.",
            tool_results=[],
            react_result=None,
            model="test",
            pending_task={"status": "awaiting_confirm", "params": {"steps": [{"label": "create"}]}},
            message_id="msg-1",
        )

    settings = MagicMock()
    conv_svc = MagicMock()
    conv_svc.ensure_owned_conversation = AsyncMock(return_value="conv-write-1")
    intel = MagicMock()
    intel.execute_task_streaming = _stream

    with (
        patch("app.config.get_settings", return_value=settings),
        patch(
            "app.services.conversation_state_service.get_conversation_state_service",
            return_value=conv_svc,
        ),
        patch("app.operators.agent_intelligence.get_agent_intelligence", return_value=intel),
        patch("app.routers.assistant._persist_conversation_turn"),
        patch("app.workflows.audit.write_audit_event"),
        patch("app.workflows.repository.get_supabase_client", return_value=MagicMock()),
    ):
        out = await chat_from_extension(
            settings=settings,
            org_id="org-1",
            user_id="user-1",
            message="Create an Apollo contact list named a5d-gate",
            page_context={"url": "https://example.com", "title": "probe"},
            conversation_id="conv-write-1",
        )

    assert out["path"] == "execute_task_streaming"
    assert out["path"] != "handoff_short_circuit"
    assert out["needsHandoff"] is True
    assert "yes" in (out.get("answer") or "").lower()
    assert out["conversationId"] == "conv-write-1"


@pytest.mark.asyncio
async def test_extension_chat_forwards_spoken_mode_to_unified_turn():
    from app.operators.stream_events import AssistantStreamComplete

    captured_kwargs: dict[str, object] = {}

    async def _stream(**kwargs):
        captured_kwargs.update(kwargs)
        yield AssistantStreamComplete(
            full_content="Voice-ready answer",
            tool_results=[],
            react_result=None,
            model="test",
            pending_task=None,
            message_id="msg-voice-1",
        )

    settings = MagicMock()
    conv_svc = MagicMock()
    conv_svc.ensure_owned_conversation = AsyncMock(return_value="conv-voice-1")
    intel = MagicMock()
    intel.execute_task_streaming = _stream

    with (
        patch("app.config.get_settings", return_value=settings),
        patch(
            "app.services.conversation_state_service.get_conversation_state_service",
            return_value=conv_svc,
        ),
        patch("app.operators.agent_intelligence.get_agent_intelligence", return_value=intel),
        patch("app.routers.assistant._persist_conversation_turn"),
        patch("app.workflows.audit.write_audit_event"),
        patch("app.workflows.repository.get_supabase_client", return_value=MagicMock()),
    ):
        out = await chat_from_extension(
            settings=settings,
            org_id="org-1",
            user_id="user-1",
            message="Talk me through this profile",
            page_context={"url": "https://example.com", "title": "probe"},
            conversation_id="conv-voice-1",
            spoken_mode=True,
        )

    assert captured_kwargs.get("spoken_mode") is True
    assert out["spokenMode"] is True
    assert out["conversationId"] == "conv-voice-1"


def test_v1_allowlist_includes_apollo_hubspot_core():
    assert "apollo.people.match" in EXTENSION_ALLOWED_ACTIONS
    assert "apollo.lists.add" in EXTENSION_ALLOWED_ACTIONS
    assert "hubspot.contacts.create" in EXTENSION_ALLOWED_ACTIONS
    assert "hubspot.lists.add_contact" in EXTENSION_ALLOWED_ACTIONS


def test_extract_apollo_and_hubspot_ids():
    assert _apollo_person_id({"person": {"id": "ap123"}}) == "ap123"
    assert _apollo_person_id({"primary_contact_id": "c9"}) == "c9"
    assert _hubspot_contact_id({"results": [{"id": "15"}]}) == "15"
    assert _hubspot_contact_id({"contact_id": "99"}) == "99"


def _ctx() -> MagicMock:
    ctx = MagicMock()
    ctx.client = MagicMock()
    ctx.org_id = "org-1"
    ctx.actor_id = "user-1"
    ctx.environment_name = "production"
    return ctx


@patch("app.services.extension_bridge_service.assert_extension_action", side_effect=lambda a: a)
@patch("app.services.extension_bridge_service.invoke_action_requires_write_approval", return_value=True)
@patch("app.services.approval_record_service.create_contract_approval")
def test_write_propose_stages_awaiting_confirm_never_invokes(mock_create, _auth, _assert):
    mock_create.return_value = {"id": "appr-1"}
    ctx = _ctx()
    out = execute_extension_action(
        ctx,
        org_id="org-1",
        user_id="user-1",
        action="hubspot.contacts.create",
        params={"properties": {"email": "a@b.com"}},
        page_url="https://www.linkedin.com/in/jane",
        confirmation_token=None,
    )
    assert out["status"] == "needs_confirmation"
    assert out["confirmationToken"]
    assert out["approvalId"] == "appr-1"
    mock_create.assert_called_once()
    context = mock_create.call_args.kwargs["context"]
    assert context["status"] == "awaiting_confirm"
    assert context["invoke_action"] == "hubspot.contacts.create"


@patch("app.services.extension_bridge_service.assert_extension_action", side_effect=lambda a: a)
@patch("app.services.extension_bridge_service._run_confirmed_extension_action")
def test_client_confirmed_flag_cannot_skip_token(mock_run, _assert):
    """No confirmationToken ⇒ write is staged; invoke_tool path never reached."""
    with patch(
        "app.services.extension_bridge_service._stage_extension_write_confirmation",
        return_value={"status": "needs_confirmation", "confirmationToken": "tok"},
    ) as stage:
        out = execute_extension_action(
            _ctx(),
            org_id="org-1",
            user_id="user-1",
            action="apollo.lists.add",
            params={"entity_ids": ["1"]},
            page_url=None,
            confirmation_token=None,
        )
    assert out["status"] == "needs_confirmation"
    stage.assert_called_once()
    mock_run.assert_not_called()


@patch("app.services.extension_bridge_service.assert_extension_action", side_effect=lambda a: a)
@patch("app.services.extension_bridge_service._run_confirmed_extension_action")
@patch("app.services.extension_bridge_service._consume_extension_pending_confirm")
@patch("app.services.extension_bridge_service._load_extension_pending_confirm")
def test_confirm_turn_uses_server_staged_args(mock_load, mock_consume, mock_run, _assert):
    mock_load.return_value = (
        {"id": "appr-9", "context": {"confirmation_token": "tok", "status": "awaiting_confirm"}},
        {
            "invoke_action": "hubspot.contacts.create",
            "args": {"properties": {"email": "staged@example.com"}},
            "page_url": "https://www.linkedin.com/in/jane",
            "approval_id": "appr-9",
        },
    )
    mock_run.return_value = {"status": "completed", "success": True}
    # Client-supplied params must be ignored on confirm turn.
    execute_extension_action(
        _ctx(),
        org_id="org-1",
        user_id="user-1",
        action="hubspot.contacts.create",
        params={"properties": {"email": "attacker@evil.com"}},
        page_url=None,
        confirmation_token="tok",
    )
    mock_consume.assert_called_once()
    kwargs = mock_run.call_args.kwargs
    assert kwargs["params"]["properties"]["email"] == "staged@example.com"
    assert kwargs["approval_id"] == "appr-9"


def test_confirm_without_token_row_raises():
    ctx = _ctx()
    chain = MagicMock()
    chain.select.return_value = chain
    chain.eq.return_value = chain
    chain.contains.return_value = chain
    chain.limit.return_value = chain
    chain.execute.return_value = MagicMock(data=[])
    ctx.client.table.return_value = chain
    with pytest.raises(ValueError, match="awaiting_confirm|not valid for browser extension"):
        execute_extension_action(
            ctx,
            org_id="org-1",
            user_id="user-1",
            action=None,
            params={},
            page_url=None,
            confirmation_token="forged-token",
        )


# --------------------------------------------------------------------------- shared approvals queue


def _staged_row(**over):
    row = {
        "id": "appr-1",
        "org_id": "org-1",
        "status": "pending",
        "requested_by": "user-1",
        "type": "extension_write",
        "context": {
            "type": "connector_action",
            "status": "awaiting_confirm",
            "gate_type": "browser_extension_write",
            "confirmation_token": "tok",
            "invoke_action": "hubspot.contacts.create",
            "args": {"email": "a@b.co"},
        },
    }
    row.update(over)
    return row


def _ctx_with(row, environment="production"):
    ctx = MagicMock(environment_name=environment)
    ctx.client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [row]
    return ctx


@patch("app.services.extension_bridge_service._run_confirmed_extension_action", return_value={"success": True})
@patch("app.services.extension_bridge_service._consume_extension_pending_confirm")
def test_admin_can_approve_extension_write_from_shared_queue(mock_consume, mock_run):
    from app.services.extension_bridge_service import decide_extension_approval

    out = decide_extension_approval(
        _ctx_with(_staged_row()), org_id="org-1", approval_id="appr-1",
        reviewer_id="admin-9", reviewer_is_admin=True, approve=True,
    )
    assert out == {"success": True}
    assert mock_consume.call_args.kwargs["reviewer_id"] == "admin-9"
    run_kwargs = mock_run.call_args.kwargs
    assert run_kwargs["user_id"] == "user-1"  # runs as the proposer, with server-staged args
    assert run_kwargs["params"] == {"email": "a@b.co"}


def test_a_rejection_that_lost_to_an_approval_says_so():
    from app.services.extension_bridge_service import decide_extension_approval

    class Approvals:
        """Read while pending; another server approves it before this one saves."""
        saving = False

        def update(self, _values):
            self.saving = True
            return self

        def __getattr__(self, _name):
            return lambda *a, **k: self

        def execute(self):
            return MagicMock(data=[] if self.saving else [_staged_row()])

    ctx = MagicMock(environment_name="production")
    ctx.client.table.side_effect = lambda _name: Approvals()
    with pytest.raises(ValueError, match="already resolved"):
        decide_extension_approval(ctx, org_id="org-1", approval_id="appr-1", reviewer_id="admin-9", reviewer_is_admin=True, approve=False)


@patch("app.services.extension_bridge_service._run_confirmed_extension_action")
def test_non_admin_other_member_cannot_decide(mock_run):
    from app.services.extension_bridge_service import decide_extension_approval

    with pytest.raises(PermissionError):
        decide_extension_approval(
            _ctx_with(_staged_row()), org_id="org-1", approval_id="appr-1",
            reviewer_id="someone-else", reviewer_is_admin=False, approve=True,
        )
    mock_run.assert_not_called()


@patch("app.services.extension_bridge_service._run_confirmed_extension_action")
def test_reject_from_shared_queue_runs_nothing_and_drops_token(mock_run):
    from app.services.extension_bridge_service import decide_extension_approval

    ctx = _ctx_with(_staged_row())
    out = decide_extension_approval(
        ctx, org_id="org-1", approval_id="appr-1", reviewer_id="user-1", reviewer_is_admin=False, approve=False
    )
    assert out["status"] == "rejected"
    mock_run.assert_not_called()
    update = ctx.client.table.return_value.update.call_args_list[0].args[0]  # The decision; the notices are settled after it.
    assert update["status"] == "rejected" and "confirmation_token" not in update["context"]


def test_already_resolved_extension_approval_is_refused():
    from app.services.extension_bridge_service import decide_extension_approval

    with pytest.raises(ValueError):
        decide_extension_approval(
            _ctx_with(_staged_row(status="approved")), org_id="org-1", approval_id="appr-1",
            reviewer_id="user-1", reviewer_is_admin=False, approve=True,
        )


async def _run_side_panel_chat(*, agent_rows: list[dict], agent_id: str | None, conversation_id: str | None):
    from app.operators.stream_events import AssistantStreamComplete, AssistantStreamEvent

    captured: dict[str, object] = {}

    async def _stream(**kwargs):
        captured.update(kwargs)
        yield AssistantStreamEvent(
            sse_type="data-intelligence",
            payload={"data": {"contextSources": {"summary": "1 source", "used": [{"name": "HubSpot", "kind": "hubspot"}], "skipped": []}}},
        )
        rows = [{"title": "Refunds", "passageId": "p1"}]
        for call, name, output in (("1", "searchKnowledgeBase", {"results": rows}), ("2", "getAnalytics", {"results": ["secret"]}), ("3", "searchWeb", {"sources": [{"title": "Prices"}]})):
            yield AssistantStreamEvent(sse_type="tool-input-available", payload={"toolCallId": call, "toolName": name, "input": {}})
            yield AssistantStreamEvent(sse_type="tool-output-available", payload={"toolCallId": call, "output": output})
        yield AssistantStreamComplete(
            full_content="Here's the plan.",
            tool_results=[],
            react_result=None,
            model="test",
            pending_task={"title": "Plan for Northwind", "status": "awaiting_confirm"},
            message_id="msg-sp-1",
        )

    settings = MagicMock()
    conv_svc = MagicMock()
    conv_svc.ensure_owned_conversation = AsyncMock(return_value="conv-sp-1")
    intel = MagicMock()
    intel.execute_task_streaming = _stream
    db = MagicMock()
    chain = MagicMock()
    for name in ("select", "eq", "limit", "update", "is_"):
        getattr(chain, name).return_value = chain
    chain.execute.return_value = MagicMock(data=agent_rows)
    db.table.return_value = chain

    with (
        patch("app.config.get_settings", return_value=settings),
        patch("app.services.conversation_state_service.get_conversation_state_service", return_value=conv_svc),
        patch("app.operators.agent_intelligence.get_agent_intelligence", return_value=intel),
        patch("app.routers.assistant._persist_conversation_turn"),
        patch("app.workflows.audit.write_audit_event"),
        patch("app.workflows.repository.get_supabase_client", return_value=db),
    ):
        out = await chat_from_extension(
            settings=settings,
            org_id="org-1",
            user_id="user-1",
            message="What do we know about this account?",
            conversation_id=conversation_id,
            agent_id=agent_id,
        )
    return out, captured, chain


@pytest.mark.asyncio
async def test_extension_chat_returns_sources_and_plan_and_uses_org_agent():
    out, captured, chain = await _run_side_panel_chat(agent_rows=[{"id": "agent-1"}], agent_id="agent-1", conversation_id=None)

    assert captured.get("agent_id") == "agent-1"
    assert out["contextSources"]["used"][0]["name"] == "HubSpot"
    assert out["searches"] == [{"results": [{"title": "Refunds", "passageId": "p1"}]}, {"results": [{"title": "Prices"}]}]
    assert out["pendingTask"]["title"] == "Plan for Northwind"
    # A new conversation is marked as started in the extension.
    chain.update.assert_called_with({"surface": "extension"})


@pytest.mark.asyncio
async def test_extension_chat_ignores_an_agent_from_another_org():
    _out, captured, chain = await _run_side_panel_chat(agent_rows=[], agent_id="agent-elsewhere", conversation_id="conv-sp-1")

    assert captured.get("agent_id") is None
    chain.update.assert_not_called()


@pytest.mark.parametrize("asked_in, decided_in, allowed", [
    ("staging", "production", False), ("staging", "staging", True), (None, "staging", False), (None, "production", True)])
@pytest.mark.parametrize("how", ["approve", "reject", "token"])
@patch("app.services.extension_bridge_service._run_confirmed_extension_action", return_value={"success": True})
@patch("app.services.extension_bridge_service._consume_extension_pending_confirm")
def test_a_write_is_decided_only_in_the_environment_it_was_asked_for_in(mock_consume, mock_run, how, asked_in, decided_in, allowed):
    """From the Approvals page or the extension's own button."""
    from app.services import extension_bridge_service as bridge

    row = _staged_row()
    if asked_in:  # Rows from before this was recorded are Production's.
        row["context"]["environment_name"] = asked_in
    ctx = _ctx_with(row, decided_in)

    def decide():
        if how == "token":
            with patch.object(bridge, "_load_extension_pending_confirm", return_value=(row, bridge._pending_from_extension_row(row))):
                return execute_extension_action(
                    ctx, org_id="org-1", user_id="user-1", action=None, params={}, page_url=None, confirmation_token="tok")
        return bridge.decide_extension_approval(
            ctx, org_id="org-1", approval_id="appr-1", reviewer_id="user-1", reviewer_is_admin=False, approve=how == "approve")

    if allowed:
        assert decide()["success"] is True
    else:
        with pytest.raises(ValueError, match="your other environment"):
            decide()
        mock_consume.assert_not_called()
        ctx.client.table.return_value.update.assert_not_called()
    assert mock_run.called is (allowed and how != "reject")


@patch("app.services.extension_bridge_service.assert_extension_action", side_effect=lambda a: a)
@patch("app.services.approval_record_service.create_contract_approval", return_value={"id": "appr-1"})
def test_a_staged_write_records_its_environment(mock_create, _assert):
    ctx = _ctx()
    ctx.environment_name = "staging"
    execute_extension_action(ctx, org_id="org-1", user_id="user-1", action="hubspot.contacts.create", params={}, page_url=None)
    assert mock_create.call_args.kwargs["context"]["environment_name"] == "staging"


@patch("app.workflows.policy.validate_execute_steps")
@patch("app.workflows.schema.validate_definition")
@patch("app.workflows.repository.get_workflow_def", return_value={"name": "Follow up"})
@patch("app.workflows.repository.get_active_workflow_version", return_value={"definition": {"steps": [{"id": "s1", "name": "One"}]}})
@patch("app.services.approval_record_service.create_contract_approval", return_value={"id": "appr-1"})
def test_a_staged_workflow_records_its_environment(mock_create, *_):
    from app.services.extension_bridge_service import stage_extension_workflow_execute

    stage_extension_workflow_execute(
        MagicMock(), org_id="org-1", user_id="user-1", workflow_id="wf-1", parameters={}, page_url=None, environment_name="staging")
    assert mock_create.call_args.kwargs["context"]["environment_name"] == "staging"
