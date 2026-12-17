"""DATA-RETENTION-001: legacy connector syncs keep no durable source copy by default.

Synthetic connectors and a canary string only. Every legacy entry point must
refuse before it writes a sync job, RAG source, ingest job, queue payload or a
log line carrying source content, unless an org admin recorded a valid,
purpose-scoped approval on that connector. Jobs already queued for an
unapproved connector are held by the worker, not indexed and not deleted.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.connectors.nango_client import customer_connector_config
from app.services import source_copy_policy as policy

ORG = "00000000-0000-4000-8000-00000000d12a"
CANARY = "CANARY-proprietary-board-minutes-7f3a"
NOW = datetime(2026, 12, 13, 12, tzinfo=UTC)


def _approval(**overrides):
    base = {"approved": True, "purpose": "Answer support questions from the help-centre space",
            "approved_by": "admin-1", "approved_at": "2026-12-01T00:00:00+00:00", "environment": "production",
            "expires_at": (max(NOW, datetime.now(UTC)) + timedelta(days=30)).isoformat()}
    base.update(overrides)
    return base


def _connector(vendor="notion", approval=None, environment="production"):
    config = {"notion_sync_targets": [{"id": "page-1", "type": "page", "title": CANARY}],
              "confluence_sync_targets": [{"id": "space-1"}], "workday_sync_targets": [{"id": "w"}],
              "hubspot_knowledge_sync_enabled": True, "zendesk_knowledge_sync_enabled": True}
    if approval is not None:
        config[policy.APPROVAL_KEY] = approval
    return {"id": f"conn-{vendor}", "org_id": ORG, "type": vendor, "vendor": vendor, "name": "Synthetic",
            "status": "active", "environment": environment, "config": config}


class _Store:
    """In-memory PostgREST stand-in that records every write."""

    def __init__(self, tables):
        self.tables = {name: [dict(r) for r in rows] for name, rows in tables.items()}
        self.writes: list[tuple[str, str, dict]] = []

    def table(self, name):
        return _Query(self, name)

    def rpc(self, name, params):  # pragma: no cover - must not be reached
        self.writes.append(("rpc", name, params))
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=None))


class _Query:
    def __init__(self, store, name):
        self.store, self.name, self.filters, self.op, self.payload = store, name, [], "select", None

    def select(self, *_a, **_k):
        return self

    def eq(self, col, value):
        self.filters.append((col, value))
        return self

    def is_(self, *_a):
        return self

    def limit(self, *_a):
        return self

    def order(self, *_a, **_k):
        return self

    def insert(self, row):
        self.op, self.payload = "insert", row
        return self

    def update(self, row):
        self.op, self.payload = "update", row
        return self

    def upsert(self, row, **_k):
        self.op, self.payload = "insert", row
        return self

    def execute(self):
        rows = [r for r in self.store.tables.get(self.name, [])
                if all(str(r.get(c)) == str(v) for c, v in self.filters)]
        if self.op == "select":
            return SimpleNamespace(data=rows)
        self.store.writes.append((self.op, self.name, self.payload))
        if self.op == "update":
            for r in rows:
                r.update(self.payload)
            return SimpleNamespace(data=rows)
        self.store.tables.setdefault(self.name, []).append(dict(self.payload))
        return SimpleNamespace(data=[{"id": "new-row", **self.payload}])


SETTINGS = SimpleNamespace(existing_ingestion_requires_lifecycle=False, storage_quota_enforcement_enabled=False,
                           disable_ingestion=False)


# --------------------------------------------------------------------------- approval rules


def test_no_approval_means_no_durable_copy():
    assert policy.durable_copy_hold_reason(_connector()) == "durable_source_copy_not_approved"
    assert policy.durable_copy_hold_reason({}) == "durable_source_copy_not_approved"
    assert policy.durable_copy_hold_reason(None) == "durable_source_copy_not_approved"


def test_a_valid_approval_allows_the_copy():
    assert policy.durable_copy_hold_reason(_connector(approval=_approval()), now=NOW) is None
    future = _approval(expires_at=(NOW + timedelta(days=30)).isoformat())
    assert policy.durable_copy_hold_reason(_connector(approval=future), now=NOW) is None


@pytest.mark.parametrize(("approval", "reason"), [
    (_approval(approved="yes"), "durable_source_copy_not_approved"),
    (_approval(revoked_at="2026-12-10T00:00:00+00:00"), "durable_source_copy_not_approved"),
    (_approval(purpose="  "), "durable_source_copy_purpose_missing"),
    (_approval(approved_by=""), "durable_source_copy_approver_missing"),
    (_approval(approved_at="not-a-date"), "durable_source_copy_approver_missing"),
    (_approval(environment="staging"), "durable_source_copy_scope_mismatch"),
    (_approval(expires_at="2026-12-01T00:00:00+00:00"), "durable_source_copy_expired"),
    (_approval(expires_at="soon"), "durable_source_copy_expired"),
    (_approval(expires_at=None), "durable_source_copy_expired"),
    (_approval(approved_by="system"), "durable_source_copy_approver_missing"),
    (_approval(approved_at="2099-01-01T00:00:00Z"), "durable_source_copy_approver_missing"),
])
def test_incomplete_or_stale_approvals_are_refused(approval, reason):
    assert policy.durable_copy_hold_reason(_connector(approval=approval), now=NOW) == reason


def test_a_caller_cannot_approve_its_own_copy_through_connector_config():
    submitted = {"notion_sync_targets": [], policy.APPROVAL_KEY: _approval()}
    assert policy.APPROVAL_KEY not in customer_connector_config(submitted)


def test_admin_approval_is_purpose_scoped_and_revocable():
    store = _Store({"connectors": [_connector()]})
    with pytest.raises(ValueError):
        policy.approve_durable_source_copy(store, ORG, "conn-notion", actor_id="admin-1", purpose=" ")
    with pytest.raises(ValueError):
        policy.approve_durable_source_copy(store, ORG, "conn-notion", actor_id="system", purpose="x")
    with pytest.raises(ValueError):
        policy.approve_durable_source_copy(store, ORG, "conn-notion", actor_id="admin-1", purpose="x",
                                           expires_at="2026-01-01T00:00:00+00:00", now=NOW)
    with pytest.raises(ValueError):
        policy.approve_durable_source_copy(store, "other-org", "conn-notion", actor_id="admin-1", purpose="x")
    result = policy.approve_durable_source_copy(store, ORG, "conn-notion", actor_id="admin-1",
                                                purpose="Help-centre answers", expires_at=(max(NOW, datetime.now(UTC)) + timedelta(days=30)).isoformat(), now=NOW)
    assert result["approved"] is True and result["environment"] == "production"
    stored = store.tables["connectors"][0]
    assert policy.durable_copy_hold_reason(stored) is None
    revoked = policy.revoke_durable_source_copy(store, ORG, "conn-notion", actor_id="admin-1", now=NOW)
    assert revoked["approved"] is False
    assert policy.durable_copy_hold_reason(store.tables["connectors"][0]) == "durable_source_copy_not_approved"


# --------------------------------------------------------------------------- every legacy entry point


def _runner(vendor):
    from app.services import (confluence_sync_service, hubspot_knowledge_sync_service, notion_sync_service,
                              workday_sync_service, zendesk_knowledge_sync_service)

    return {
        "notion": notion_sync_service.run_notion_sync,
        "confluence": confluence_sync_service.run_confluence_sync,
        "hubspot": hubspot_knowledge_sync_service.run_hubspot_knowledge_sync,
        "zendesk": zendesk_knowledge_sync_service.run_zendesk_knowledge_sync,
        "workday": workday_sync_service.run_workday_sync,
    }[vendor]


@pytest.mark.parametrize("vendor", sorted(policy.CONNECTOR_SOURCE_TYPES))
def test_unapproved_sync_refuses_before_any_write_or_provider_call(vendor, caplog, monkeypatch):
    store = _Store({"connectors": [_connector(vendor)]})
    touched: list[str] = []
    for module, name in [("notion_sync_service", "ensure_notion_session"),
                         ("confluence_sync_service", "ensure_confluence_session"),
                         ("workday_sync_service", "ensure_workday_session"),
                         ("hubspot_knowledge_sync_service", "ensure_hubspot_access_token")]:
        monkeypatch.setattr(f"app.services.{module}.{name}",
                            lambda *_a, _n=name, **_k: touched.append(_n) or (None, "stop"), raising=False)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(policy.DurableSourceCopyNotApprovedError):
            _runner(vendor)(store, ORG, f"conn-{vendor}", SETTINGS, actor_id="admin-1")
    assert store.writes == []
    assert touched == []
    assert CANARY not in caplog.text
    assert "durable_source_copy_refused" in caplog.text


def test_scheduled_sync_holds_unapproved_connectors_without_a_job(monkeypatch):
    from app.services import knowledge_sync_service as ks

    approved, unapproved = _connector("notion", approval=_approval()), _connector("confluence")
    approved["id"], unapproved["id"] = "conn-approved", "conn-unapproved"
    store = _Store({"connectors": [approved, unapproved]})
    monkeypatch.setattr(ks, "list_due_knowledge_connectors", lambda _c: [approved, unapproved])
    monkeypatch.setattr("app.services.storage_meter.storage_quota_block_reason", lambda *_a, **_k: None)
    monkeypatch.setattr("app.core.ingestion_kill_switch.ingestion_disabled", lambda *_a: False)
    ran: list[str] = []
    monkeypatch.setattr(ks, "execute_knowledge_sync_job",
                        lambda _c, _s, _j, connector, **_k: ran.append(connector["id"]) or {"pages_synced": 0})
    result = ks.run_scheduled_knowledge_syncs(SETTINGS, client=store)
    held = [o for o in result["outcomes"] if o["status"] == "held"]
    assert ran == ["conn-approved"]
    assert held == [{"connector_id": "conn-unapproved", "status": "held", "reason": "durable_source_copy_not_approved"}]
    assert [w for w in store.writes if w[1] == "knowledge_sync_jobs" and w[2].get("connector_id") == "conn-unapproved"] == []


def test_manual_and_webhook_trigger_refuses_before_a_job_row(monkeypatch):
    from app.services import knowledge_sync_service as ks

    store = _Store({"connectors": [_connector("notion")]})
    monkeypatch.setattr("app.core.ingestion_kill_switch.ensure_ingestion_enabled", lambda *_a: None)
    with pytest.raises(policy.DurableSourceCopyNotApprovedError):
        ks.trigger_connector_knowledge_sync(store, SETTINGS, ORG, "conn-notion", actor_id="admin-1")
    assert store.writes == []


# --------------------------------------------------------------------------- queued jobs and the worker


def _job_store(*, source_type="notion", connector=None, metadata=True):
    source = {"id": "src-1", "org_id": ORG, "type": source_type,
              "metadata": {"connector_id": "conn-notion"} if metadata else {}}
    return _Store({"rag_sources": [source], "connectors": [connector] if connector else []})


JOB = {"id": "job-1", "org_id": ORG, "source_id": "src-1", "request_payload": {"text": CANARY}}


def test_queued_job_of_an_unapproved_connector_is_held():
    assert policy.job_durable_copy_hold_reason(_job_store(connector=_connector()), JOB) == "durable_source_copy_not_approved"
    assert policy.job_durable_copy_hold_reason(_job_store(connector=_connector(approval=_approval())), JOB) is None
    assert policy.job_durable_copy_hold_reason(_job_store(connector=None), JOB) == "durable_source_copy_connector_missing"
    assert policy.job_durable_copy_hold_reason(_job_store(metadata=False), JOB) == "durable_source_copy_connector_unknown"
    absent_source = _Store({"rag_sources": [], "connectors": []})
    assert policy.job_durable_copy_hold_reason(absent_source, JOB) == "durable_source_copy_unverified"
    # An explicit upload is not a connector sync and is not this path.
    assert policy.job_durable_copy_hold_reason(_job_store(source_type="upload", metadata=False), JOB) is None


def test_lookup_failure_holds_the_job():
    class _Broken:
        def table(self, _n):
            raise RuntimeError("db down")

    assert policy.job_durable_copy_hold_reason(_Broken(), JOB) == "durable_source_copy_unverified"


def test_standalone_worker_releases_rather_than_indexes_an_unapproved_job(monkeypatch):
    from app.rag import worker

    store = _job_store(connector=_connector())
    released, processed = [], []
    monkeypatch.setattr(worker, "_claim_job", lambda *_a, **_k: dict(JOB, worker_id="w"))
    monkeypatch.setattr("app.schedulers.rag_ingest_pilot_scheduler._release_job",
                        lambda _c, job, reason: released.append(reason))
    monkeypatch.setattr(worker, "process_job", lambda *_a: processed.append(1))
    monkeypatch.setattr("app.schedulers.rag_ingest_pilot_scheduler.pilot_org_ids", lambda _s: set())
    assert worker.run_worker_once(SETTINGS, store, "w") == "released"
    assert released == ["durable_source_copy_not_approved"] and processed == []


# --------------------------------------------------------------------------- HTTP boundary


@pytest.mark.asyncio
async def test_refusal_answers_403_with_its_own_code(monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from app.core.errors import durable_source_copy_not_approved_handler
    from app.routers import notion_sync as route

    store = _Store({"connectors": [_connector("notion")]})
    app = FastAPI()
    app.include_router(route.router)
    app.add_exception_handler(policy.DurableSourceCopyNotApprovedError, durable_source_copy_not_approved_handler)
    app.dependency_overrides[route.get_org_context] = lambda: ORG
    app.dependency_overrides[route.get_current_user] = lambda: {"user_id": "admin-1"}
    app.dependency_overrides[route.require_admin] = lambda: None
    app.dependency_overrides[route.get_settings] = lambda: SETTINGS
    monkeypatch.setattr(route, "shared_service_client", lambda *_a, **_k: store)
    monkeypatch.setattr(route, "_load_notion_connector", lambda *_a: _connector("notion"))
    monkeypatch.setattr(route, "ingestion_disabled", lambda *_a: False)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        response = await client.post("/api/connectors/conn-notion/notion-sync/run", json={})
    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "DURABLE_SOURCE_COPY_NOT_APPROVED"
    assert CANARY not in response.text
    assert store.writes == []
