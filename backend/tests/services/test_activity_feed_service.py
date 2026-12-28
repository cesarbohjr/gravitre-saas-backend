"""Tests for activity feed service."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from app.services.activity_feed_service import list_recent_activity, record_activity_event


def test_record_activity_event_inserts_connector_write():
    client = MagicMock()
    client.table.return_value.insert.return_value.execute.return_value.data = [{"id": "act-1"}]

    activity_id = record_activity_event(
        client,
        org_id="org-1",
        user_id="user-1",
        source="connector_write",
        event_type="task_completed",
        title="Post to Slack #sales",
        body="Message posted to Slack #sales.",
        integration="slack",
        url="https://example.slack.com/archives/C123/p456",
    )

    assert activity_id == "act-1"
    row = client.table.return_value.insert.call_args[0][0]
    assert row["source"] == "connector_write"
    assert row["integration"] == "slack"


def test_list_recent_activity_returns_normalized_rows():
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.order.return_value.limit.return_value.execute.return_value = SimpleNamespace(data=[
        {
            "id": "act-1",
            "source": "connector_write",
            "event_type": "task_completed",
            "title": "Created HubSpot deal",
            "body": 'Created HubSpot deal "Acme" (id: 42).',
            "status": "completed",
            "integration": "hubspot",
            "created_at": "2026-07-07T12:00:00+00:00",
        }
    ])

    rows = list_recent_activity(client, org_id="org-1", user_id="user-1", limit=5)

    assert len(rows) == 1
    assert rows[0]["title"] == "Created HubSpot deal"
    assert rows[0]["integration"] == "hubspot"


def test_recent_activity_distinguishes_empty_from_unavailable(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.routers import activity

    app = FastAPI()
    app.include_router(activity.router)
    app.dependency_overrides[activity.get_current_user] = lambda: {"user_id": "user-1"}
    app.dependency_overrides[activity.get_org_context] = lambda: "org-1"
    app.dependency_overrides[activity.get_settings] = lambda: object()
    query = MagicMock()
    for method in ("select", "eq", "order", "limit"):
        getattr(query, method).return_value = query
    db = MagicMock()
    db.table.return_value = query
    monkeypatch.setattr(activity, "shared_service_client", lambda *_: db)
    query.execute.side_effect = [
        SimpleNamespace(data=[]),
        ConnectionError("private storage detail"),
        SimpleNamespace(data=[], error="table does not exist"),
        SimpleNamespace(data=None),
    ]
    with TestClient(app) as client:
        response = client.get("/api/activity/recent")
        assert response.status_code == 200
        assert response.json() == {"events": []}
        query.eq.assert_any_call("org_id", "org-1")
        query.eq.assert_any_call("user_id", "user-1")
        for _ in range(3):
            response = client.get("/api/activity/recent")
            assert response.status_code == 503
            assert response.json() == {"detail": "Activity feed unavailable"}


def _run_feed(broken: bool = False):
    calls: list[tuple] = []
    data = {
        "activity_events": [
            {"id": "a1", "event_type": "run_completed", "title": "Workflow run completed", "status": "completed",
             "entity_type": "workflow_run", "entity_id": "r1", "metadata": {"notification_id": "n1"}},
            {"id": "a2", "event_type": "run_completed", "title": "Workflow run finished with partial success",
             "status": "completed", "entity_type": "workflow_run", "entity_id": "r2"},
            {"id": "a3", "event_type": "run_completed", "title": "Workflow run completed", "status": "completed",
             "entity_type": "workflow_run", "entity_id": "r3"},
        ],
        "workflow_runs": [{"id": "r1", "workflow_id": "w1"}, {"id": "r2", "workflow_id": "w2"}],
        "workflows": [{"id": "w1", "name": "Close stalled tickets"}],
        "workflow_defs": [{"id": "w2", "name": "Weekly digest"}],
    }

    class Query:
        def __init__(self, table):
            self.table = table

        def __getattr__(self, method):
            def step(*args, **_kwargs):
                calls.append((self.table, method, args))
                return self
            return step

        def execute(self):
            if broken and self.table == "workflow_runs":
                raise ConnectionError("down")
            return SimpleNamespace(data=data[self.table])

    return SimpleNamespace(table=Query), calls


def test_run_entries_name_their_workflow_and_never_show_partial_as_done():
    client, calls = _run_feed()
    rows = list_recent_activity(client, org_id="org-1", user_id="user-1")

    assert [r["metadata"].get("workflow_name") for r in rows] == ["Close stalled tickets", "Weekly digest", None]
    assert rows[0]["metadata"]["notification_id"] == "n1"
    assert [r["status"] for r in rows] == ["completed", "partial_success", "completed"]
    # Every lookup stays inside the workspace.
    for table in ("activity_events", "workflow_runs", "workflows", "workflow_defs"):
        assert (table, "eq", ("org_id", "org-1")) in calls


def test_failed_name_lookup_keeps_the_feed():
    client, _ = _run_feed(broken=True)
    rows = list_recent_activity(client, org_id="org-1", user_id="user-1")
    assert [r["id"] for r in rows] == ["a1", "a2", "a3"]
    assert rows[1]["status"] == "partial_success"
