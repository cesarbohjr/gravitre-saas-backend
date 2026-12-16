"""Write-authority parity across every surface that can perform a connector write.

The parity proof previously covered chat direct-create only. These tests pin the
decision each surface actually makes, so a divergence becomes a failure rather
than an assumption.

Workflow steps apply the shared authority classification and require an approved run.
"""
from __future__ import annotations

import inspect

import pytest
from unittest.mock import MagicMock

from app.services.catalog_write_authority import (
    invoke_action_requires_write_approval,
    mcp_tool_requires_write_approval,
)
from app.services.react_write_gate import (
    PLATFORM_WRITE_TOOLS,
    tool_requires_user_write_approval,
)
from app.services.tool_registry import get_tool_registry

WRITE_SAMPLES = [
    ("hubspot_contacts_create", "hubspot.contacts.create"),
    ("slack_post_message", "slack.post_message"),
    ("notion_pages_create", "notion.pages.create"),
]
READ_TOOL, READ_ACTION = "hubspot_contacts_get", "hubspot.contacts.get"


@pytest.mark.parametrize(("tool_name", "invoke_action"), WRITE_SAMPLES)
def test_chat_react_gates_catalog_writes(tool_name, invoke_action):
    requires, resolved, _integration, _label = tool_requires_user_write_approval(
        tool_name, get_tool_registry()
    )
    assert requires is True
    assert resolved


def test_chat_react_does_not_gate_reads():
    requires, _action, _integration, _label = tool_requires_user_write_approval(
        READ_TOOL, get_tool_registry()
    )
    assert requires is False


def _mcp_registry(meta: dict) -> MagicMock:
    registry = MagicMock()
    registry.get_mcp_tool_meta.return_value = meta
    return registry


def test_mcp_write_routes_through_shared_authority():
    registry = _mcp_registry(
        {
            "capability_tier": "write",
            "requires_approval": True,
            "read_only_hint": False,
            "destructive_hint": False,
            "label": "Create record",
        }
    )
    requires, action, integration, _label = tool_requires_user_write_approval(
        "mcp_acme_create_record", registry
    )
    assert requires is True
    assert integration == "mcp"
    assert action == "mcp.mcp_acme_create_record"
    # Same verdict when the shared authority is consulted directly.
    assert (
        mcp_tool_requires_write_approval(
            capability_tier="write",
            requires_approval=True,
            read_only_hint=False,
            destructive_hint=False,
        )
        is True
    )


def test_mcp_read_is_not_gated():
    registry = _mcp_registry(
        {
            "capability_tier": "read",
            "requires_approval": False,
            "read_only_hint": True,
            "destructive_hint": False,
            "label": "List records",
        }
    )
    requires, _action, _integration, _label = tool_requires_user_write_approval(
        "mcp_acme_list_records", registry
    )
    assert requires is False


def test_extension_bridge_imports_shared_authority():
    import app.services.extension_bridge_service as ext

    assert "invoke_action_requires_write_approval" in inspect.getsource(ext)


@pytest.mark.parametrize(("tool_name", "invoke_action"), WRITE_SAMPLES)
def test_extension_bridge_agrees_with_chat(tool_name, invoke_action):
    """The bridge gates on invoke_action; chat gates on tool_name. Same verdict."""
    bridge = invoke_action_requires_write_approval(invoke_action)
    chat, _action, _integration, _label = tool_requires_user_write_approval(
        tool_name, get_tool_registry()
    )
    assert bridge is True
    assert bridge == chat


def test_extension_bridge_does_not_gate_reads():
    assert invoke_action_requires_write_approval(READ_ACTION) is False


@pytest.mark.parametrize(("_tool_name", "action"), WRITE_SAMPLES)
@pytest.mark.parametrize(("required", "status", "allowed"), [
    (0, "approved", False),
    (1, "pending_approval", False),
    (1, "rejected", False),
    (1, "approved", True),
])
def test_workflow_steps_enforce_shared_write_authority(_tool_name, action, required, status, allowed):
    from app.services.canvas_write_gate import block_canvas_write_step
    from app.services.workflow_approval_scope import seal_approval_scope

    assert invoke_action_requires_write_approval(action) is True
    definition = {"steps": [{"type": "invoke_tool", "config": {"action": action}}]}
    scope = seal_approval_scope(definition)
    blocked = block_canvas_write_step(
        step_type="invoke_tool",
        config={"action": action},
        run_row={"required_approvals": required, "approval_status": status,
                 "definition_snapshot": definition},
        run_parameters={"approval_scope": scope},
    )
    assert (blocked is None) == allowed
    assert "assistant_execute_workflow" in PLATFORM_WRITE_TOOLS


def test_workflow_read_does_not_require_write_approval():
    from app.services.canvas_write_gate import block_canvas_write_step

    assert block_canvas_write_step(
        step_type="invoke_tool",
        config={"action": READ_ACTION},
        run_row={"required_approvals": 0, "approval_status": "pending_approval"},
    ) is None


@pytest.mark.parametrize(("_tool_name", "action"), WRITE_SAMPLES)
def test_workflow_approval_without_scope_is_insufficient(_tool_name, action):
    from app.services.canvas_write_gate import block_canvas_write_step

    blocked = block_canvas_write_step(
        step_type="invoke_tool", config={"action": action},
        run_row={"required_approvals": 1, "approval_status": "approved"},
    )
    assert blocked and blocked["reason"] == "approval_scope_missing"
