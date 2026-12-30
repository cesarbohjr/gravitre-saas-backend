"""STA-124: Integration health score service."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from app.services.integration_health_score_service import (
    compute_integration_health_score,
    get_integration_health_score,
    grade_from_score,
    list_integration_health_history,
    record_integration_health_snapshot,
    score_agent_utilization,
    score_approval_latency,
    score_connectors_live,
    score_workflow_success,
)


def _table(select_data: list | None = None) -> MagicMock:
    mock = MagicMock()
    mock.select.return_value = mock
    mock.eq.return_value = mock
    mock.gte.return_value = mock
    mock.in_.return_value = mock
    mock.range.return_value = mock
    mock.order.return_value = mock
    mock.limit.return_value = mock
    mock.execute.return_value = MagicMock(data=select_data or [])

    insert_mock = MagicMock()
    insert_mock.execute.return_value = MagicMock(data=[])
    mock.insert.return_value = insert_mock

    return mock


def test_score_connectors_live_all_active():
    dim = score_connectors_live(
        [
            {"status": "active", "type": "hubspot"},
            {"status": "active", "type": "slack"},
        ]
    )
    assert dim["score"] == 100
    assert dim["activeConnectors"] == 2


def test_score_connectors_live_penalizes_unhealthy():
    dim = score_connectors_live(
        [
            {"status": "active", "type": "hubspot"},
            {"status": "unhealthy", "type": "slack"},
        ]
    )
    assert dim["score"] < 100


def test_score_workflow_success_rate():
    dim = score_workflow_success(
        [
            {"status": "completed"},
            {"status": "completed"},
            {"status": "failed"},
        ]
    )
    assert dim["successRate"] == 66.7
    assert dim["score"] == 50


def test_score_agent_utilization():
    dim = score_agent_utilization(
        [
            {"status": "completed"},
            {"status": "completed"},
            {"status": "completed"},
            {"status": "failed"},
        ]
    )
    assert dim["utilizationRate"] == 75.0
    assert dim["score"] == 100


def test_score_approval_latency_fast():
    run_created = datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)
    approval_created = datetime(2026, 6, 1, 10, 30, tzinfo=timezone.utc)
    dim = score_approval_latency(
        [{"id": "run-1", "created_at": run_created.isoformat(), "status": "completed"}],
        [{"run_id": "run-1", "created_at": approval_created.isoformat(), "status": "approved"}],
    )
    assert dim["score"] == 100
    assert dim["p95LatencyMinutes"] == 30.0


def test_compute_integration_health_score_weighted():
    result = compute_integration_health_score(
        connectors=[{"status": "active"}],
        exec_runs=[{"status": "completed"}, {"status": "completed"}],
        agent_jobs=[{"status": "completed"}],
        approvals=[],
    )
    assert 0 <= result["score"] <= 100
    assert result["grade"] in {"healthy", "at_risk", "critical"}
    assert len(result["dimensions"]) == 4


def test_what_was_never_measured_gets_no_score_and_no_weight():
    result = compute_integration_health_score(
        connectors=[{"status": "active"}, {"status": "inactive"}], exec_runs=[], agent_jobs=[], approvals=[])
    scores = {key: dim["score"] for key, dim in result["dimensions"].items()}
    assert scores == {"connectorsLive": 50, "workflowSuccessRate": None, "agentUtilization": None, "approvalLatency": None}
    assert (result["score"], [risk["dimension"] for risk in result["risks"]]) == (50, ["connectorsLive"])


def test_an_empty_workspace_has_no_score_and_records_none():
    client = MagicMock()
    client.table.side_effect = lambda _name: _table([])
    out = record_integration_health_snapshot(client, "org-1", actor_id="u")
    assert (out["snapshot"], out["health"]["score"], out["health"]["grade"], out["health"]["risks"]) == (None, None, None, [])
    assert "integration_health_snapshots" not in [call.args[0] for call in client.table.call_args_list]


def test_grade_from_score_bands():
    assert grade_from_score(90) == "healthy"
    assert grade_from_score(70) == "at_risk"
    assert grade_from_score(40) == "critical"


@patch("app.services.integration_health_score_service.fetch_health_inputs")
def test_get_integration_health_score(mock_fetch):
    mock_fetch.return_value = {
        "connectors": [{"status": "active"}],
        "execRuns": [{"status": "completed"}],
        "agentJobs": [{"status": "completed"}],
        "approvals": [],
    }
    client = MagicMock()
    health = get_integration_health_score(client, "org-1", lookback_days=30)
    assert "score" in health
    assert health["lookbackDays"] == 30


@patch("app.services.integration_health_score_service.write_audit_event")
@patch("app.services.integration_health_score_service.get_integration_health_score")
def test_record_integration_health_snapshot(mock_health, mock_audit):
    mock_health.return_value = {
        "score": 88,
        "grade": "healthy",
        "dimensions": {},
        "risks": [],
        "weights": {},
        "lookbackDays": 30,
        "computedAt": "2026-06-09T00:00:00+00:00",
    }
    table = _table([])
    table.insert.return_value.execute.return_value = MagicMock(
        data=[
            {
                "id": "snap-1",
                "org_id": "org-1",
                "score": 88,
                "grade": "healthy",
                "dimensions": {},
                "risks": [],
                "lookback_days": 30,
                "recorded_at": "2026-06-09T00:00:00+00:00",
            }
        ]
    )
    client = MagicMock()
    client.table.return_value = table
    result = record_integration_health_snapshot(client, "org-1", actor_id="user-1")
    assert result["snapshot"]["score"] == 88
    mock_audit.assert_called_once()


def test_list_integration_health_history():
    table = _table(
        [
            {
                "id": "snap-1",
                "org_id": "org-1",
                "score": 80,
                "grade": "at_risk",
                "dimensions": {},
                "risks": [],
                "lookback_days": 30,
                "recorded_at": "2026-06-09T00:00:00+00:00",
            }
        ]
    )
    client = MagicMock()
    client.table.return_value = table
    rows = list_integration_health_history(client, "org-1")
    assert rows[0]["grade"] == "at_risk"


def test_list_integration_health_history_missing_table():
    table = _table([])
    table.execute.side_effect = Exception('relation "integration_health_snapshots" does not exist')
    client = MagicMock()
    client.table.return_value = table
    assert list_integration_health_history(client, "org-1") == []


@patch("app.services.integration_health_score_service.record_integration_health_snapshot")
def test_backfill_missing_integration_health_snapshots(mock_record):
    orgs = _table([{"id": "org-1"}, {"id": "org-2"}])
    snapshots = _table([{"org_id": "org-2"}])

    def table_router(name: str):
        if name == "organizations":
            return orgs
        if name == "integration_health_snapshots":
            return snapshots
        return _table([])

    mock_record.return_value = {
        "snapshot": {"id": "snap-1"},
        "health": {"score": 72, "grade": "at_risk"},
    }
    client = MagicMock()
    client.table.side_effect = table_router

    from app.services.integration_health_score_service import backfill_missing_integration_health_snapshots

    payload = backfill_missing_integration_health_snapshots(client, limit=10, actor_id="user-1")
    assert payload["requested"] == 1
    assert payload["backfilled"] == 1
    mock_record.assert_called_once_with(client, "org-1", lookback_days=30, actor_id="user-1")


def test_empty_workspaces_never_hold_up_a_measured_one():
    from app.services.integration_health_score_service import backfill_missing_integration_health_snapshots
    from tests.services.fake_supabase_db import FakeSupabaseDB

    db = FakeSupabaseDB()
    db.tables["organizations"] = [{"id": f"empty-{i}", "created_at": f"2026-12-0{i + 2}T00:00:00+00:00"} for i in range(3)]
    db.tables["organizations"].append({"id": "old", "created_at": "2026-12-01T00:00:00+00:00"})
    db.tables["connectors"] = [{"id": "c", "org_id": "old", "status": "active"}]
    db.tables["integration_health_snapshots"] = []
    out = backfill_missing_integration_health_snapshots(db, limit=1)
    assert (out["requested"], out["backfilled"], out["notMeasured"], out["errors"]) == (4, 1, 3, [])
    assert [row["org_id"] for row in db.tables["integration_health_snapshots"]] == ["old"]
    assert backfill_missing_integration_health_snapshots(db, limit=1)["backfilled"] == 0
