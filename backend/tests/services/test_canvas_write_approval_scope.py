from app.services.canvas_write_gate import block_canvas_write_step
from app.services.workflow_approval_scope import seal_approval_scope


def test_block_step_outside_approval_scope():
    definition = {"steps": [{"type": "invoke_tool", "config": {"action": "hubspot.contacts.create"}}]}
    run_row = {"approval_status": "approved", "required_approvals": 1, "definition_snapshot": definition}
    scope = seal_approval_scope(definition)
    blocked = block_canvas_write_step(
        step_type="invoke_tool",
        config={"action": "hubspot.deals.create"},
        run_row=run_row,
        run_parameters={"approval_scope": scope},
    )
    assert blocked is not None
    assert blocked.get("reason") == "approval_scope_mismatch"


def test_approved_but_terminal_run_is_never_write_authorized():
    """An old approval must not survive cancellation or terminalization."""
    from app.services.canvas_write_gate import run_allows_catalog_write_execution
    import pytest

    for terminal in ("cancelled", "canceled", "rejected", "failed", "completed"):
        row = {"status": terminal, "approval_status": "approved", "required_approvals": 1}
        assert run_allows_catalog_write_execution(row) is False

    assert run_allows_catalog_write_execution({
        "status": "running", "approval_status": "approved", "required_approvals": 1,
    }) is True


def test_live_authority_rejects_cancelled_run_with_stale_approval():
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from app.services.canvas_write_gate import require_approved_authority_run
    from app.services.tool_types import ToolValidationError
    import pytest

    row = {"id": "run-1", "status": "running", "approval_status": "approved",
           "required_approvals": 1}
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.side_effect = (
        lambda: SimpleNamespace(data=[dict(row)])
    )
    assert require_approved_authority_run(
        client=client, org_id="org-1", run_id="run-1", authority_ref="run-1"
    )["status"] == "running"
    row["status"] = "cancelled"
    for _ in range(3):
        with pytest.raises(ToolValidationError):
            require_approved_authority_run(
                client=client, org_id="org-1", run_id="run-1", authority_ref="run-1"
            )
