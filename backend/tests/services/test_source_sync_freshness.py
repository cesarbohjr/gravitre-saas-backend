"""Phase 1: a source health check must not claim a data sync (no last_sync_at write)."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.data.connection_service import run_connection_test
from app.routers import sources
from app.services import source_sync_service as svc


def test_health_check_records_check_time_not_last_sync_at():
    client = MagicMock()
    settings = SimpleNamespace(encryption_key=None)
    row = {"id": "src-1", "type": "postgresql", "metadata": {}, "status": "connected"}
    with patch.object(svc, "run_connection_test", AsyncMock(return_value={"tables": 3, "records": 10})), patch.object(
        svc, "discover_schema", AsyncMock(return_value={"tableCount": 3})
    ), patch.object(svc, "write_audit_event"):
        result = asyncio.run(
            svc.sync_source_row(client, settings, org_id="org-1", row=row, environment="production", actor_id="u")
        )
    assert result["success"] is True
    final = client.table.return_value.update.call_args_list[-1][0][0]
    assert "last_sync_at" not in final
    assert final["status"] == "connected"
    assert final["metadata"]["lastCheckedAt"]


def test_is_due_uses_last_check_time():
    now = datetime.now(timezone.utc)
    recent = (now - timedelta(seconds=30)).isoformat()
    old = (now - timedelta(days=2)).isoformat()
    assert svc._is_due({"metadata": {"lastCheckedAt": recent}, "last_sync_at": old}, now=now) is False
    assert svc._is_due({"metadata": {"lastCheckedAt": old}, "last_sync_at": None}, now=now) is True
    # Rows written before checks were recorded separately keep working.
    assert svc._is_due({"metadata": {}, "last_sync_at": recent}, now=now) is False


class _Database:
    """Enough of the client: remembers each question, and refuses one asked on a running event loop."""

    def __init__(self, rows, table=None, asked=None):
        self.rows, self.name, self.asked, self.steps = rows, table, [] if asked is None else asked, []

    def table(self, name):
        return _Database(self.rows, name, self.asked)

    @property
    def not_(self):
        self.steps.append("not")
        return self

    def __getattr__(self, step):
        def call(*args, **_kwargs):
            self.steps.append((step, *args))
            return self
        return call

    def execute(self):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise AssertionError(f"{self.name} was asked on the event loop")
        self.asked.append((self.name, self.steps))
        rows = self.rows.get(self.name, [])
        if ("is_", "connection_string_encrypted", "null") in self.steps:
            rows = [r for r in rows if r.get("connection_string_encrypted")]
        return SimpleNamespace(data=rows)


def _tick(rows, *, fails=False):
    database = _Database({"rag_sources": rows})
    outcome = svc.ConnectionTestError("refused") if fails else None
    told = MagicMock(side_effect=lambda client, **_k: client.table("user_notifications").execute())
    with patch.object(svc, "shared_service_client", lambda *_a: database), patch.object(
        svc, "run_connection_test", AsyncMock(return_value={"tables": 3, "records": 1}, side_effect=outcome)
    ), patch.object(svc, "discover_schema", AsyncMock(return_value={})), patch.object(
        svc, "write_audit_event", lambda client, **_k: client.table("audit_events").execute()
    ), patch("app.services.ops_notifications.notify_source_attention", told):
        done = asyncio.run(svc.run_scheduled_source_syncs(SimpleNamespace(encryption_key=None)))
    return done, database.asked, told


def test_the_scheduled_check_never_asks_the_database_on_the_event_loop():
    row = {"id": "s1", "org_id": "o1", "type": "postgresql", "status": "connected", "metadata": {}, "connection_string_encrypted": "x"}
    for fails in (False, True):
        done, asked, told = _tick([row], fails=fails)
        assert done == {"due_count": 1, "processed": 1, "errors": int(fails)}
        assert [name for name, _ in asked] == ["rag_sources"] * 3 + ["user_notifications"] * fails + ["audit_events"]
        assert told.called is fails


def test_a_document_has_no_connection_to_check():
    rows = [{"id": "d1", "org_id": "o1", "type": kind, "status": "connected", "metadata": {}, "connection_string_encrypted": None}
            for kind in ("manual", "notion")]
    done, asked, told = _tick(rows)
    assert done["due_count"] == 0 and len(asked) == 1 and not told.called
    assert ("is_", "connection_string_encrypted", "null") in asked[0][1] and "not" in asked[0][1]


def test_a_linked_connector_is_looked_up_off_the_event_loop():
    database = _Database({"connectors": [{"id": "c1", "type": "notion", "status": "active", "environment": "production"}]})
    found = asyncio.run(run_connection_test("notion", {"connector_id": "c1"}, client=database, org_id="o1"))
    assert found["success"] and [name for name, _ in database.asked] == ["connectors"]


def test_asking_to_sync_a_document_says_why_not_and_changes_nothing():
    database = MagicMock()
    question = database.table.return_value.select.return_value
    question.eq.return_value = question.is_.return_value = question.limit.return_value = question
    question.execute.return_value = SimpleNamespace(data=[{"id": "d1", "type": "manual", "connection_string_encrypted": None}])
    check = AsyncMock()
    with patch.object(sources, "shared_service_client", lambda *_a: database), patch.object(sources, "sync_source_row", check):
        with pytest.raises(HTTPException) as refused:
            asyncio.run(sources.sync_source_route(uuid.uuid4(), sources.SourceSyncRequest(), ({"user_id": "u"}, "o1"), "production", SimpleNamespace()))
    assert refused.value.status_code == 400 and not check.called and not database.table.return_value.update.called
