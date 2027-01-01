import inspect
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.policy import engine
from app.routers import workflows
from app.workflows import builder_sync, policy


@pytest.mark.parametrize(("role", "may"), [("owner", True), ("admin", True), ("member", False), ("viewer", False), ("support_lead", False), ("", False)])
def test_owners_and_admins_save_restore_and_promote_versions(role, may):
    asked = (engine.can_manage_workflow_versions, engine.can_activate_workflow_version, engine.can_promote_workflow_version)
    assert [ask(role) for ask in asked] == [may] * 3


@pytest.mark.parametrize("route", ["create_workflow_version_route", "activate_workflow_version_route", "promote_workflow_version_route"])
def test_a_viewer_is_told_no_instead_of_getting_an_error(route):
    """A viewer isn't in the list of roles ``get_user_role`` knows, and that came back as a failure of ours."""
    asked = {"workflow_id": uuid4(), "version_id": uuid4(), "current_user": {"user_id": "u1"}, "org_id": "o1", "environment_name": "production",
             "settings": MagicMock(), "body": MagicMock(target_environment="staging", to_environment="staging")}
    ask = getattr(workflows, route)
    with patch.object(workflows, "get_supabase_client"), patch.object(workflows, "require_feature"), patch.object(workflows, "get_plan_for_org"), \
         patch.object(workflows, "get_workflow_def", return_value={"id": "w"}), \
         patch.object(workflows, "get_user_role", side_effect=policy.PolicyResolutionError("unknown role")), \
         patch.object(policy, "get_member_role", return_value="viewer"), pytest.raises(HTTPException) as refused:
        ask(**{name: value for name, value in asked.items() if name in inspect.signature(ask).parameters})
    assert refused.value.status_code == 403


class _Tables:
    """A database holding one agent, which counts what is deleted and keeps what is written."""
    def __init__(self, held):
        self.held, self.asked = held, []

    def table(self, name):
        chain = MagicMock()
        chain.select.return_value = chain.eq.return_value = chain
        chain.in_.side_effect = lambda _column, ids: self.asked.append(name) or MagicMock(
            execute=lambda: MagicMock(data=[{"id": i} for i in ids if i in self.held]))
        return chain


def test_a_step_whose_agent_is_gone_is_saved_without_the_link(monkeypatch):
    """The database refused the link after the saved canvas had been deleted, so the whole canvas was lost."""
    here, gone = str(uuid4()), str(uuid4())
    client, order, saved = _Tables({here}), [], []
    monkeypatch.setattr(builder_sync, "_preflight_builder_definition", lambda *a, **k: {})
    monkeypatch.setattr(builder_sync, "delete_workflow_graph", lambda *a, **k: order.append(list(client.asked)))
    monkeypatch.setattr(builder_sync, "create_workflow_node", lambda _c, payload=None, **k: saved.append({**(payload or {}), **k}) or {"id": (payload or k)["id"], **(payload or k)})
    for name in ("create_workflow_edge", "create_workflow_version", "set_active_workflow_version", "sync_legacy_workflow_to_contract", "assert_bindings_valid"):
        monkeypatch.setattr(builder_sync, name, lambda *a, **k: {"id": "v"})
    monkeypatch.setattr(builder_sync, "get_next_workflow_version_number", lambda *a, **k: 1)
    nodes = [{"id": str(uuid4()), "type": "agent", "name": n, "position": {"x": 0, "y": 0}, "config": {"agent_id": a, "task": "t"}} for n, a in (("Here", here.upper()), ("Gone", gone), ("Odd", "sales"))]
    builder_sync.sync_builder_graph(client, org_id="o1", workflow_id=str(uuid4()), environment_name="production", nodes=nodes, edges=[], created_by=None)
    assert order == [["operators"]]  # Looked up before anything is deleted.
    assert [n["operator_id"] for n in saved] == [here, None, None]
    assert saved[1]["config"]["agent_id"] == gone  # The step still says which agent it means.
