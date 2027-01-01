"""Changing what an agent is told leaves a record of who did it, and not the text."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from tests.support.build_insights import authenticate, chain_mock, clear_overrides, client

ROW = {"id": "ins-1", "name": "Tone", "content": "SECRET WORDING", "agent_id": "agent-1", "kind": "guardrail", "department": None}


@pytest.fixture
def told():
    authenticate(as_admin=True)
    table = MagicMock()
    for change in ("insert", "update", "delete"):
        getattr(table, change).return_value = chain_mock(data=[ROW])
    with patch("app.routers.training.create_client") as create, patch("app.routers.training.write_audit_event") as audit:
        create.return_value.table.return_value = table
        yield table, audit
    clear_overrides()


@pytest.mark.parametrize(("method", "path", "body", "change", "fields"), [
    ("post", "", {"name": "Tone", "content": "SECRET WORDING", "agent_id": "agent-1", "kind": "guardrail"}, "added", None),
    ("patch", "/ins-1", {"content": "SECRET WORDING", "is_active": False}, "changed", ["content", "is_active"]),
    ("delete", "/ins-1", None, "removed", None),
])
def test_each_change_is_recorded_with_its_person(told, method, path, body, change, fields):
    _table, audit = told
    response = client.request(method, f"/api/training/instructions{path}", json=body)
    assert response.status_code in (200, 201), response.text
    (call,) = audit.call_args_list
    assert call.kwargs["action"] == f"agent.instruction.{change}" and call.kwargs["actor_id"] and call.kwargs["resource_id"] == "ins-1"
    assert call.kwargs["metadata"].get("fields") == fields and call.kwargs["metadata"]["agent_id"] == "agent-1"
    assert "SECRET" not in str(call)


@pytest.mark.parametrize(("method", "body"), [("patch", {"name": "Other"}), ("delete", None)])
def test_nothing_is_recorded_when_nothing_changed(told, method, body):
    table, audit = told
    table.update.return_value = table.delete.return_value = chain_mock(data=[])
    client.request(method, "/api/training/instructions/ins-9", json=body)
    audit.assert_not_called()
