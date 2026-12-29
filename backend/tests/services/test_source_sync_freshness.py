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
    ), patch.object(svc, "write_audit_event"), patch("app.services.ops_notifications.settle_source_attention"):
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
    ), patch("app.services.ops_notifications.notify_source_attention", told), patch("app.services.ops_notifications.settle_source_attention"):
        done = asyncio.run(svc.run_scheduled_source_syncs(SimpleNamespace(encryption_key=None)))
    return done, database.asked, told


def test_the_scheduled_check_never_asks_the_database_on_the_event_loop():
    row = {"id": "s1", "org_id": "o1", "type": "postgresql", "status": "connected", "metadata": {"failedChecks": 1}, "connection_string_encrypted": "x"}
    for fails in (False, True):
        done, asked, told = _tick([row], fails=fails)
        assert done == {"due_count": 1, "processed": 1, "errors": int(fails)}
        assert [name for name, _ in asked] == ["rag_sources"] * 2 + ["user_notifications"] * fails + ["rag_sources", "audit_events"]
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


GOOD = {"status": "connected", "metadata": {"typeId": "rest_api", "lastCheckedAt": "monday"}}


def _checked(row, answer=None, raises=None, tables=None, told=1, deleted=False):
    """One check of a stored source: what is saved about it, and who is told."""
    database, notify, settle, saved = MagicMock(), MagicMock(return_value=told), MagicMock(), []
    database.table.return_value.update.side_effect = lambda change: saved.append(change) or MagicMock(**{"eq.return_value.is_.return_value.execute.return_value.data": [] if deleted else [1]})
    with patch.object(svc, "run_connection_test", AsyncMock(return_value=answer or {"tables": 0}, side_effect=raises)), patch.object(
        svc, "discover_schema", AsyncMock(return_value={}, side_effect=tables)
    ), patch.object(svc, "write_audit_event"), patch("app.services.ops_notifications.notify_source_attention", notify), patch(
        "app.services.ops_notifications.settle_source_attention", settle
    ):
        try:
            asyncio.run(svc.sync_source_row(database, SimpleNamespace(encryption_key=None), org_id="o1", row={"id": "s1", **row}, environment="production", actor_id="a"))
        except OSError:
            pass
    return saved[-1], notify, settle


REFUSED = {"raises": svc.ConnectionTestError("refused")}


def test_a_source_that_does_not_answer_or_answers_with_an_error_is_failing():
    for given, words in (({"raises": OSError("connect to 10.0.0.9 failed")}, "The source could not be reached."), ({"answer": {"success": False, "message": "HTTP 503"}}, "HTTP 503")):
        saved, notify, settle = _checked(GOOD, **given)
        assert saved["status"] == "error" and saved["metadata"]["lastSyncError"] == words
        assert not notify.called and not settle.called  # Once can be a slow moment.
        saved, notify, _ = _checked(saved, **given)
        assert notify.call_args.kwargs["failing_since"] == "monday" and notify.call_args.kwargs["error"] == words
        assert not _checked(saved, **given)[1].called


def test_our_own_fault_leaves_a_linked_source_as_it_was():
    for before, after in (("connected", "connected"), ("error", "error"), ("syncing", "connected")):
        saved, notify, settle = _checked({"status": before, "metadata": {"typeId": "notion", "failedChecks": 5}}, raises=OSError("database away"))
        assert saved == {"status": after} and not notify.called and not settle.called


def test_tables_that_could_not_be_listed_do_not_make_it_failing():
    assert _checked(GOOD, tables=OSError("slow"))[0]["status"] == "connected"
    assert _checked(GOOD, tables=svc.ConnectionTestError("not allowed"))[0]["status"] == "error"


def test_people_are_told_later_if_it_did_not_work_the_first_time():
    once = _checked(GOOD, **REFUSED)[0]
    saved, notify, _ = _checked(once, told=0, **REFUSED)
    assert notify.called and not saved["metadata"]["attentionTold"]
    assert _checked({**once, "status": "syncing"}, **REFUSED)[1].call_args.kwargs["failing_since"] == "monday"  # Cut short after telling: the same one.
    assert _checked(saved, **REFUSED)[1].called


def test_every_good_check_settles_and_so_does_a_deleted_source():
    for row in (GOOD, {"status": "error", "metadata": {"failingSince": "monday", "failedChecks": 3, "attentionTold": True}}):
        saved, notify, settle = _checked(row)
        assert not notify.called and settle.call_args.kwargs == {"org_id": "o1", "source_id": "s1"}
        assert not {"failingSince", "failedChecks", "attentionTold"} & set(saved["metadata"])
    twice = _checked(GOOD, **REFUSED)[0]
    assert _checked(twice, deleted=True, **REFUSED)[2].called and not _checked(twice, **REFUSED)[2].called


def test_one_that_was_failing_before_this_was_kept_is_not_told_again():
    saved, notify, _ = _checked({"status": "error", "metadata": {}}, **REFUSED)
    assert not _checked(saved, **REFUSED)[1].called and not notify.called


def test_each_admin_has_one_notice_per_time_it_fails(monkeypatch):
    from app.services import ops_notifications as ops

    sent = []
    monkeypatch.setattr(ops, "org_member_user_ids", lambda *_a: ["ana", "ben"])
    monkeypatch.setattr(ops, "emit_notification", lambda _c, **said: sent.append(said["delivery_id"]) or "id")
    for since in ("monday", "monday", "friday"):
        ops.notify_source_attention(None, org_id="o1", source={"id": "s1"}, error=None, failing_since=since)
    assert len(sent) == 6 and len(set(sent)) == 4
