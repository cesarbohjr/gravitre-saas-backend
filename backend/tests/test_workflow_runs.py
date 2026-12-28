"""Workflow runs API regression tests (BUILD/INSIGHTS audit spec)."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from tests.support.build_insights import authenticate, chain_mock, clear_overrides, client, table_client


@pytest.fixture(autouse=True)
def _reset_deps():
    yield
    clear_overrides()


@patch("app.routers.workflows.get_supabase_client")
def test_run_list_returns_real_data(mock_client):
    runs = [
        {
            "id": "run-1",
            "workflow_id": "wf-1",
            "run_type": "execute",
            "status": "completed",
            "approval_status": "not_required",
            "created_at": "2026-06-07T10:00:00+00:00",
            "environment": "production",
            "triggered_by": "user-7",
        }
    ]
    wf_chain = chain_mock(data=[{"id": "wf-1", "name": "sync-customers"}])
    runs_chain = chain_mock(data=runs, count=1)
    sb = table_client({"workflow_runs": runs_chain, "workflows": wf_chain, "workflow_defs": wf_chain,
                       "users": chain_mock(data=[{"auth_user_id": "user-7", "full_name": "Maya Torres"}])})
    mock_client.return_value = sb
    authenticate()
    response = client.get("/api/runs")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["runs"][0]["workflowName"] == "sync-customers"
    # Pages show who started a run by name; the id alone means nothing to them.
    assert body["runs"][0]["triggeredByName"] == "Maya Torres"
    assert client.get("/api/workflows/runs").json()["runs"][0]["triggered_by_name"] == "Maya Torres"


@patch("app.routers.workflows._execute_workflow_with_context")
@patch("app.routers.workflows.get_supabase_client")
def test_auto_retry_updates_run_status(mock_client, mock_execute):
    run_id = uuid4()
    workflow_id = str(uuid4())
    new_run_id = str(uuid4())
    select_chain = chain_mock(
        data=[{"id": str(run_id), "status": "failed", "workflow_id": workflow_id, "parameters": {}}]
    )
    sb = MagicMock()

    def _table(name: str):
        table = MagicMock()
        if name == "workflow_runs":
            table.select.return_value = select_chain
        return table

    sb.table.side_effect = _table
    mock_client.return_value = sb
    mock_execute.return_value = {
        "run_id": new_run_id,
        "status": "running",
        "approval_required": False,
        "steps": [],
        "errors": [],
    }
    authenticate(as_admin=True)
    response = client.post(f"/api/runs/{run_id}/retry", json={})
    assert response.status_code == 200
    body = response.json()
    assert body["run_id"] == new_run_id
    assert body["status"] == "running"
    mock_execute.assert_called_once()
    assert mock_execute.call_args.kwargs["workflow_id"] == workflow_id
    assert mock_execute.call_args.kwargs["trigger_type"] == "manual"  # the only value of the two the database accepts


@patch("app.routers.workflows.get_supabase_client")
@patch("app.routers.workflows.list_workflows", return_value=[{"status": "active"}])
def test_run_stats_calculated_correctly(mock_list, mock_client):
    runs_chain = chain_mock(
        data=[
            {"id": "r1", "status": "completed", "created_at": "2026-06-07T10:00:00+00:00"},
            {"id": "r2", "status": "failed", "created_at": "2026-06-07T11:00:00+00:00"},
        ]
    )
    mock_client.return_value = table_client({"workflow_runs": runs_chain})
    authenticate()
    response = client.get("/api/workflows/stats")
    assert response.status_code == 200
    body = response.json()
    assert body["totalRunsThisWeek"] == 2
    assert body["overallSuccessRate"] == 50.0


@patch("app.routers.workflows.get_supabase_client")
@patch("app.routers.workflows.list_workflows", return_value=[])
def test_global_stats_not_hardcoded(mock_list, mock_client):
    mock_client.return_value = table_client({"workflow_runs": chain_mock(data=[])})
    authenticate()
    response = client.get("/api/workflows/stats")
    assert response.status_code == 200
    body = response.json()
    assert body["totalRunsThisWeek"] == 0
    assert body["overallSuccessRate"] is None
    assert body["total"] == 0
