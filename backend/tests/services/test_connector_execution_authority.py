"""Offline account authority checks at catalog, Core, and agent registry boundaries."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.connectors.constants import connector_environment_candidates
from app.connectors.repository import get_connector, get_connector_by_type, list_connectors
from app.services.connector_execution_authority import account_vendor, bind_repository_account, bind_write_account
from app.services.tool_service import _resolve_tool_executor, invoke_tool
from app.services.tool_types import NormalizedResult, ToolConnectorNotConnectedError, ToolContext
from tests.services.fake_supabase_db import FakeSupabaseDB


def ctx(db=None, env="staging"):
    return ToolContext(settings=SimpleNamespace(private_connector_runtime_enabled=False),
                       client=db if db is not None else MagicMock(), org_id="o", actor_id="u", environment_name=env)


def row(cid, vendor, env, **kw):
    return {"id": cid, "org_id": "o", "vendor": vendor, "type": vendor, "status": "active",
            "environment": env, "deleted_at": None, "updated_at": "2026-01-01", **kw}


def test_repository_never_reads_production_for_staging_and_preserves_legacy_alias():
    db = FakeSupabaseDB()
    db.tables["connectors"] = [row("prod", "asana", "production"), row("legacy", "jira", "default")]
    assert connector_environment_candidates("stage") == ["staging"]
    assert get_connector(db, "o", "prod", environment_name="staging") is None
    assert get_connector_by_type(db, "o", "asana", environment_name="staging") is None
    assert get_connector(db, "o", "legacy")["id"] == "legacy"
    assert list_connectors(db, "o", environment_name="staging") == []
    db.tables["connectors"].pop(0)
    assert list_connectors(db, "o") == [db.tables["connectors"][0]]


@pytest.mark.parametrize("action,want", [
    ("hubspot.contacts.create", "hubspot"),
    ("slack.post_message", "slack"),
    ("freshservice.tickets.update_status", "freshservice"),
    ("okta.users.suspend", "okta"),
    ("apollo.lists.create", "apollo"),
    ("notion.pages.create", "notion"),
    ("shopify.products.create", "shopify"),
    ("twilio.messages.create", "twilio"),
    ("email.send", None),
    ("webhook.post", None),
])
def test_adapter_declares_actual_repository_vendor(action, want):
    executor = _resolve_tool_executor(action, ctx())
    if executor is None:
        pytest.fail(f"Fixture action must be registered: {action}")
    assert account_vendor(action, executor) == want


def test_new_catalog_adapter_inherits_account_binding_without_vendor_allowlist():
    from app.connectors.catalog_http.executor import make_catalog_http_executor
    executor = make_catalog_http_executor("notion.pages.create")
    db = FakeSupabaseDB()
    db.tables["connectors"] = [row("production", "notion", "production"), row("stage", "notion", "staging")]
    bound = bind_write_account(ctx(db), "notion.pages.create", {}, executor)
    assert bound.connector_id == "stage"


@pytest.mark.parametrize("selected", [
    row("x", "notion", "production"),
    row("x", "slack", "staging"),
    row("x", "notion", "staging", org_id="other"),
    row("x", "notion", "staging", status="revoked"),
])
def test_wrong_account_rejected_even_if_repository_returns_it(selected):
    with patch("app.connectors.repository.get_connector", return_value=selected):
        with pytest.raises(ToolConnectorNotConnectedError):
            bind_repository_account(ctx(), "notion", {"connector_id": "x"})


def test_conflicting_account_fields_refused_before_lookup():
    with patch("app.connectors.repository.get_connector") as lookup:
        with pytest.raises(ToolConnectorNotConnectedError):
            bind_repository_account(replace(ctx(), connector_id="bound"), "notion", {"connector_id": "other"})
        lookup.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("returned,bound,want", [("actual", None, True), ("actual", "wrong", False), (None, None, False)])
async def test_registry_verification_uses_only_actual_account(returned, bound, want):
    from app.services.tool_registry import _settle_write_payload
    from app.services.outcome_verification import VerificationEvidence
    caller = replace(ctx(), connector_id=bound)
    with patch("app.services.outcome_verification.verify_write_now", return_value=VerificationEvidence(True, "entity_get")) as verify:
        result = await _settle_write_payload(caller, tool="create", action="hubspot.contacts.create",
            params={}, payload={"success": True, "connector_id": returned, "result": {"id": "record"}}, verify=True)
    assert result["outcome_verified"] is want
    if want:
        assert verify.call_args.kwargs["ctx"].connector_id == "actual"
        assert verify.call_args.kwargs["environment_name"] == "staging"
    else:
        verify.assert_not_called()


def test_shared_invoke_pins_account_before_dispatch_and_withholds_mismatched_response():
    executor = MagicMock(return_value=NormalizedResult(success=True, action="notion.pages.create",
                                                       connector_id="wrong", data={"id": "record"}))
    executor.connector_account_vendor = "notion"
    caller = ctx()
    with (
        patch("app.services.tool_service._resolve_tool_executor", return_value=executor),
        patch("app.connectors.repository.get_connector_by_type", return_value=row("correct", "notion", "staging")),
        patch("app.services.tool_service._write_tool_audit"),
        patch("app.services.tool_service.assert_agent_tool_permission"),
        patch("app.services.tool_service._invoke_attempt_budget", return_value=1),
        patch("app.services.write_preflight.enforce_invoke_write_preflight", side_effect=lambda _ctx, _action, args: args),
    ):
        result = invoke_tool(caller, "notion.pages.create", {})
    assert executor.call_args.args[0].connector_id == "correct"
    assert executor.call_count == 1
    assert result.success is False
    assert result.error_code == "outcome_uncertain"


def test_explicit_read_account_cannot_be_substituted_across_vendors():
    executor = MagicMock()
    executor.connector_account_vendor = "notion"
    with (
        patch("app.services.tool_service._resolve_tool_executor", return_value=executor),
        patch("app.connectors.repository.get_connector", return_value=row("wrong", "slack", "staging")),
    ):
        with pytest.raises(ToolConnectorNotConnectedError):
            invoke_tool(ctx(), "notion.pages.get", {"connector_id": "wrong", "page_id": "1"})
    executor.assert_not_called()
