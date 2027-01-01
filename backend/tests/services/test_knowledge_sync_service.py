from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
import pytest

from app.services.knowledge_sync_service import (
    connector_is_due,
    parse_sync_interval,
    run_scheduled_knowledge_syncs,
)

@pytest.fixture(autouse=True)
def its_turn(monkeypatch):
    """The turn is taken on a stored row, which these lists don't have. See tests/db/test_recurring_refresh_pg.py."""
    monkeypatch.setattr("app.services.knowledge_refresh.take_turn", lambda *_a, **_k: True)



def test_parse_sync_interval_hours():
    assert parse_sync_interval("1h") == timedelta(hours=1)
    assert parse_sync_interval("24h") == timedelta(hours=24)


def test_parse_sync_interval_daily():
    assert parse_sync_interval("daily") == timedelta(hours=24)


def test_connector_is_due_without_last_sync():
    connector = {
        "type": "notion",
        "sync_frequency": "24h",
        "config": {"notion_sync_targets": [{"id": "p1", "type": "page"}]},
    }
    assert connector_is_due(connector) is True


def test_connector_is_not_due_after_recent_sync():
    now = datetime.now(timezone.utc)
    connector = {
        "type": "notion",
        "sync_frequency": "24h",
        "config": {
            "notion_sync_targets": [{"id": "p1"}],
            "notion_last_synced_at": now.isoformat(),
        },
    }
    assert connector_is_due(connector, now=now) is False


def test_run_scheduled_knowledge_syncs_processes_due():
    connector = {
        "id": "c1",
        "org_id": "org-1",
        "type": "notion",
        "environment": "production",
        "sync_frequency": "24h",
        "config": {"notion_sync_targets": [{"id": "p1"}]},
    }
    with patch(
        "app.services.knowledge_sync_service.list_due_knowledge_connectors",
        return_value=[connector],
    ):
        with patch(
            "app.services.knowledge_sync_service.create_knowledge_sync_job",
            return_value={"id": "job-1"},
        ):
            with patch(
                "app.services.knowledge_sync_service.execute_knowledge_sync_job",
                return_value={"pages_synced": 2, "jobs_queued": 2},
            ):
                client = MagicMock()
                summary = run_scheduled_knowledge_syncs(
                    MagicMock(),
                    client=client,
                )
    assert summary["due_count"] == 1
    assert summary["processed"] == 1
    assert summary["outcomes"][0]["status"] == "completed"


@pytest.mark.parametrize("source", ["notion", "confluence", "hubspot", "zendesk"])
@pytest.mark.parametrize("exception_type", [ValueError, RuntimeError])
def test_sync_failure_does_not_retain_dependency_payload(monkeypatch, caplog, source, exception_type):
    from app.services import knowledge_sync_service as sync
    from app.services import storage_meter

    private = "synthetic-private-document-body"
    connector = {"id": "c1", "org_id": "org-1", "type": source, "environment": "synthetic"}
    job = {"id": "j1", "org_id": "org-1", "source_type": source}
    updates = MagicMock()
    audit = MagicMock()
    monkeypatch.setattr(sync, "_update_knowledge_sync_job", updates)
    monkeypatch.setattr(sync, "write_audit_event", audit)
    for name in ("get_notion_sync_targets", "get_confluence_sync_targets",
                 "hubspot_knowledge_sync_enabled", "zendesk_knowledge_sync_enabled"):
        monkeypatch.setattr(sync, name, lambda _: True)
    runner = MagicMock(side_effect=exception_type(private))
    monkeypatch.setitem(sync._RUNNERS, source, runner)

    settings, client = MagicMock(), MagicMock()
    with pytest.raises(exception_type) as raised:
        sync.execute_knowledge_sync_job(client, settings, job, connector, actor_id="admin")
    assert str(raised.value) == "Knowledge sync failed"
    assert raised.value.__context__ is None
    assert updates.call_args.args[-1]["status"] == "failed"
    assert updates.call_args.args[-1]["error_message"] == "Knowledge sync failed"
    assert audit.call_args.kwargs["metadata"] == {
        "connector_id": "c1", "source_type": source, "error": "Knowledge sync failed",
    }

    monkeypatch.setattr(sync, "list_due_knowledge_connectors", lambda _: [connector])
    monkeypatch.setattr(sync, "create_knowledge_sync_job", lambda *args, **kwargs: job)
    monkeypatch.setattr(storage_meter, "storage_quota_block_reason", lambda *args: None)
    summary = sync.run_scheduled_knowledge_syncs(settings, client=client)
    assert summary["outcomes"] == [{
        "connector_id": "c1", "job_id": "j1", "status": "failed", "error": "Knowledge sync failed",
    }]
    assert private not in caplog.text
    assert runner.call_count == 2


def test_sync_keeps_fixed_preflight_diagnostic(monkeypatch):
    from app.services import knowledge_sync_service as sync

    monkeypatch.setattr(sync, "_update_knowledge_sync_job", MagicMock())
    monkeypatch.setattr(sync, "write_audit_event", MagicMock())
    connector = {"id": "c1", "org_id": "org-1", "type": "notion"}
    job = {"id": "j1", "org_id": "org-1", "source_type": "notion"}
    with pytest.raises(ValueError, match="^No Notion sync targets configured$"):
        sync.execute_knowledge_sync_job(MagicMock(), MagicMock(), job, connector, actor_id="admin")


@pytest.fixture(autouse=True)
def _approved_durable_source_copy(approved_durable_source_copy):
    """These tests cover what an approved legacy sync does.

    The DATA-RETENTION-001 default (no durable copy without a connector approval)
    is covered in tests/services/test_source_copy_policy.py.
    """
