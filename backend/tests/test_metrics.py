"""Metrics dashboard regression tests (BUILD/INSIGHTS audit spec)."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.metrics.service import weekly_throughput_metrics
from tests.support.build_insights import authenticate, chain_mock, clear_overrides, client, make_test_settings


@pytest.fixture(autouse=True)
def _reset_deps():
    yield
    clear_overrides()


def _metrics_client(*, workflow_defs=None, runs=None, connectors=None) -> MagicMock:
    client = MagicMock()

    def _table(name: str) -> MagicMock:
        table = MagicMock()
        if name == "workflow_defs":
            table.select.return_value = workflow_defs or chain_mock(data=[])
        elif name == "workflow_runs":
            table.select.return_value = runs or chain_mock(data=[])
        elif name == "connectors":
            table.select.return_value = connectors or chain_mock(data=[])
        elif name == "rag_retrieval_logs":
            table.select.return_value = chain_mock(data=[])
        return table

    client.table.side_effect = _table
    return client


@patch("app.routers.metrics.create_client")
def test_summary_calculates_from_real_data(mock_create):
    mock_create.return_value = _metrics_client(
        workflow_defs=chain_mock(data=[{"id": "wf-1", "status": "active"}]),
        runs=chain_mock(
            data=[
                {"id": "r1", "status": "completed", "duration_ms": 100},
                {"id": "r2", "status": "failed", "duration_ms": 200},
            ]
        ),
        connectors=chain_mock(
            data=[
                {"id": "c1", "status": "active"},
                {"id": "c2", "status": "inactive"},
            ]
        ),
    )

    with patch("app.routers.metrics.overview_metrics", return_value={"range": "7d", "ingestion": {"chunks_embedded_total": 1200}, "rag": {"retrieval_requests_total": 0}}):
        authenticate()
        response = client.get("/api/metrics/overview?range=7d")

    assert response.status_code == 200
    body = response.json()
    assert body["totalRuns"] == 2
    assert body["successRate"] == 50.0
    assert body["recordsProcessed"] == 1200
    assert body["avgLatency"] == 150.0
    assert body["activeConnectors"] == 1
    assert body["totalConnectors"] == 2
    # Both periods return the same runs here. Records aren't measured by period or by day, so no figure is given for them.
    assert body["changes"] == {"totalRuns": 0.0, "successRate": 0.0, "recordsProcessed": None, "avgLatency": 0.0}
    assert body["trends"]["recordsProcessed"] == []
    assert "trends" in body


@patch("app.routers.metrics.create_client")
def test_no_hardcoded_values_in_insights(mock_create):
    mock_create.return_value = _metrics_client(
        runs=chain_mock(data=[]),
        connectors=chain_mock(
            data=[
                {"id": "c1", "status": "active"},
                {"id": "c2", "status": "inactive"},
            ]
        ),
    )
    authenticate()
    response = client.get("/api/metrics/insights?range=7d")
    assert response.status_code == 200
    titles = [item["title"] for item in response.json()["insights"]]
    assert "Latency spike detected at 14:32" not in titles


@patch("app.routers.metrics.create_client")
def test_execution_volume_returns_time_series(mock_create):
    mock_create.return_value = _metrics_client(
        runs=chain_mock(
            data=[
                {"created_at": "2026-06-07T10:00:00+00:00", "status": "completed"},
                {"created_at": "2026-06-07T11:00:00+00:00", "status": "failed"},
            ]
        ),
    )
    authenticate()
    response = client.get("/api/metrics/runs?range=7d")
    assert response.status_code == 200
    body = response.json()
    assert "series" in body
    assert "runVolume" in body
    assert body["runVolume"][0]["time"] == "2026-06-07"
    assert body["runVolume"][0]["completed"] == 1


@patch("app.routers.metrics.create_client")
def test_metrics_export_csv(mock_create):
    mock_create.return_value = _metrics_client(
        workflow_defs=chain_mock(data=[]),
        runs=chain_mock(data=[]),
        connectors=chain_mock(data=[]),
    )
    with patch("app.routers.metrics.overview_metrics", return_value={"range": "7d", "ingestion": {}, "rag": {}}):
        authenticate()
        response = client.get("/api/metrics/export?range=7d&format=csv")

    assert response.status_code == 200
    assert "text/csv" in response.headers.get("content-type", "")
    assert "Total Runs" in response.text


@patch("app.routers.metrics.weekly_throughput_metrics")
def test_weekly_throughput_endpoint(mock_weekly):
    mock_weekly.return_value = {
        "weekStart": "2026-06-08",
        "target": 100,
        "days": [{"day": "Mon", "records": 50, "target": 100}],
    }
    authenticate()
    response = client.get("/api/metrics/weekly-throughput")
    assert response.status_code == 200
    assert response.json()["days"][0]["records"] == 50


@patch("app.metrics.service._client")
@patch("app.metrics.service._start_of_week_utc")
def test_meson_insights_generated_from_operational_data(mock_week_start, mock_client):
    from datetime import datetime, timezone
    from types import SimpleNamespace

    mock_week_start.return_value = datetime(2026, 6, 8, 0, 0, tzinfo=timezone.utc)

    def _table(_name: str) -> MagicMock:
        chain = MagicMock()
        chain.select.return_value = chain
        chain.eq.return_value = chain
        chain.gte.return_value = chain
        chain.order.return_value = chain
        chain.limit.return_value = chain
        chain.execute.return_value = SimpleNamespace(data=[])
        return chain

    mock_client.return_value = MagicMock()
    mock_client.return_value.table.side_effect = _table

    result = weekly_throughput_metrics(make_test_settings(), "org-1")
    assert len(result["days"]) == 7
    assert result["target"] == 0


def test_no_percentage_without_an_earlier_period():
    from app.metrics.service import _pct_change

    assert _pct_change(5, 0) is None and _pct_change(0, 0) is None
    assert _pct_change(0, 4) == -100.0 and _pct_change(6, 4) == 50.0


def test_untimed_runs_give_no_time_change_and_no_zero_on_the_time_line():
    from datetime import datetime, timezone

    from app.metrics.service import dashboard_run_stats

    now = [{"status": "completed", "duration_ms": None, "created_at": "2026-01-02T10:00:00+00:00"}]
    before = [{"status": "completed", "duration_ms": 400}]
    runs = MagicMock()
    for name in ("select", "eq", "gte", "lt"):
        getattr(runs, name).return_value = runs
    runs.execute.side_effect = [MagicMock(data=now), MagicMock(data=before)]
    db = MagicMock()
    db.table.return_value = runs
    got = dashboard_run_stats(db, "org", datetime(2026, 1, 2, tzinfo=timezone.utc), datetime(2026, 1, 3, tzinfo=timezone.utc))
    assert got["changes"]["avgLatency"] is None and got["trends"]["avgLatency"] == []
    assert got["changes"]["totalRuns"] == 0.0
