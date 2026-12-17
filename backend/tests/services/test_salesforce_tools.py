from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from tests.services.connector_binding_fixture import bound_connector_fixture

from app.services.tool_service import invoke_tool, list_registered_actions
from app.services.tool_types import ToolContext


@pytest.fixture
def tool_ctx() -> ToolContext:
    settings = SimpleNamespace(disable_connectors=False, connector_secrets_encryption_key="k" * 32)
    return ToolContext(
        settings=settings,
        client=MagicMock(),
        org_id="org-1",
        actor_id="user-1",
        agent_id="agent-sales",
        environment_name="production",
    )


def test_salesforce_actions_registered():
    actions = list_registered_actions()
    for action in (
        "salesforce.leads.get",
        "salesforce.leads.update",
        "salesforce.leads.create",
        "salesforce.leads.search",
        "salesforce.accounts.get",
        "salesforce.accounts.create",
        "salesforce.accounts.update",
        "salesforce.opportunities.create",
        "salesforce.opportunities.get",
        "salesforce.opportunities.update",
        "salesforce.opportunities.update_stage",
        "salesforce.tasks.create",
    ):
        assert action in actions


def test_salesforce_opportunities_update_stage_success(tool_ctx: ToolContext):
    conn = {"id": "sf-conn", "type": "salesforce", "status": "active", "environment": "production"}
    with bound_connector_fixture(conn):
        with patch("app.services.tool_service.enforce_rate_limit"):
            with patch(
                "app.services.tool_service.ensure_salesforce_session",
                return_value=("access-token", "https://example.my.salesforce.com", None),
            ):
                with patch(
                    "app.services.tool_service.update_opportunity_stage",
                    return_value={},
                ):
                    with patch("app.services.tool_service.write_audit_event"):
                        with patch(
                            "app.services.agent_tool_permissions.list_agent_tool_permissions",
                            return_value=[
                                {
                                    "connector_type": "salesforce",
                                    "scopes": ["salesforce:opportunities:write"],
                                    "expires_at": None,
                                }
                            ],
                        ):
                            result = invoke_tool(
                                tool_ctx,
                                "salesforce.opportunities.update_stage",
                                {
                                    "opportunity_id": "006xx",
                                    "stage_name": "Qualification",
                                },
                            )
    assert result.success is True
    assert result.data["opportunity"]["StageName"] == "Qualification"


def test_salesforce_leads_update_requires_fields(tool_ctx: ToolContext):
    conn = {"id": "sf-conn", "type": "salesforce", "status": "active", "environment": "production"}
    with bound_connector_fixture(conn):
        with patch("app.services.tool_service.enforce_rate_limit"):
            with patch(
                "app.services.tool_service.ensure_salesforce_session",
                return_value=("access-token", "https://example.my.salesforce.com", None),
            ):
                with patch("app.services.tool_service.write_audit_event"):
                    with patch(
                        "app.services.agent_tool_permissions.list_agent_tool_permissions",
                        return_value=[
                            {
                                "connector_type": "salesforce",
                                "scopes": ["salesforce:leads:write"],
                                "expires_at": None,
                            }
                        ],
                    ):
                        result = invoke_tool(
                            tool_ctx,
                            "salesforce.leads.update",
                            {"lead_id": "00Qxx"},
                        )
    assert result.success is False
    assert result.error_code == "validation_error"


def test_shared_salesforce_read_and_exact_pinned_write(tool_ctx):
    from dataclasses import replace
    from app.connectors.salesforce import canonical_salesforce_id
    from app.services.tool_types import ToolValidationError
    from app.workflows.handlers import _listed_record_ids
    from app.services.gate_write_seal import GATE_SEALS_KEY, _fingerprint, matching_gate_seal

    rid = canonical_salesforce_id("006ABC000000001", "006")
    conn = {"id": "sf-conn", "type": "salesforce", "status": "active", "environment": "production"}
    args = {"deal_id": rid, "properties": {"NextStep": "Call buyer"}, "connector_id": "sf-conn"}
    action = "capability.crm.deal.update"
    seal = {"node_id": "write", "invoke_action": action, "arguments": args,
            "fingerprint": _fingerprint(action, args)}
    scope = {GATE_SEALS_KEY: [seal]}
    with (bound_connector_fixture(conn),
          patch("app.services.tool_service.enforce_rate_limit"),
          patch("app.services.tool_service.ensure_salesforce_session",
                return_value=("token", "https://fixture.invalid", None)),
          patch("app.services.tool_service.read_open_opportunities",
                return_value={"results": [{"Id": rid, "IsClosed": False}]}),
          patch("app.services.tool_service.update_opportunity", return_value={}) as update,
          patch("app.services.tool_service.write_audit_event"),
          patch("app.services.agent_tool_permissions.list_agent_tool_permissions", return_value=[
              {"connector_type": "salesforce", "scopes": ["salesforce:query:read", "salesforce:opportunities:write"],
               "expires_at": None}])):
        read = invoke_tool(tool_ctx, "capability.crm.pipeline.open.read",
                           {"max_records": 20, "_connected_integrations": ["salesforce"]})
        assert read.success and read.connector_id == "sf-conn" and _listed_record_ids(read.data) == {rid}
        assert matching_gate_seal(scope, action, args, "write") == seal
        assert matching_gate_seal(scope, action, {**args, "connector_id": "other"}, "write") is None
        with pytest.raises(ToolValidationError):
            invoke_tool(tool_ctx, action, {**args, "connector_id": "other",
                                          "_connected_integrations": ["salesforce"]})
        for invalid in ({"opportunity_id": "other"}, {"properties": {"StageName": "Closed Won"}},
                        {"fields": {"NextStep": "Different"}}):
            with pytest.raises(ToolValidationError):
                invoke_tool(tool_ctx, action, {**args, **invalid, "_connected_integrations": ["salesforce"]})
        with pytest.raises(ToolValidationError, match="approval"):
            invoke_tool(replace(tool_ctx, autonomous_write_guarded=True, run_id="unapproved"),
                        action, {**args, "_connected_integrations": ["salesforce"]})
        update.assert_not_called()
        result = invoke_tool(tool_ctx, action, {**args, "_connected_integrations": ["salesforce"]})
        assert result.success and result.connector_id == "sf-conn"
        update.assert_called_once_with("https://fixture.invalid", "token", rid, {"NextStep": "Call buyer"})
