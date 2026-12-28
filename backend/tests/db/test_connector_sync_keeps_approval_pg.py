"""A sync between approval and execution leaves the approved action valid; a real change still cancels it.

Approvals pin the connector row's ``updated_at``. Real: the approval pin checks, the workflow
worker and write spine, the sync route, the sync scheduler and the ``connectors`` triggers from
the migrations, on a disposable PostgreSQL. Stand-ins: the providers' HTTP answers.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.config import Settings
from app.connectors import health_monitor_service as health
from app.connectors.constants import ACTIVE_CONNECTOR_STATUSES
from app.connectors.hubspot_oauth import mark_connector_oauth_failure
from app.routers import connectors as routes
from app.services import hubspot_knowledge_sync_service as hubspot_sync
from app.services import knowledge_sync_service as sync
from app.services import managed_service_desk_tools as desk
from app.services import objective_capability_binding as binding_service
from app.services import source_copy_policy
from app.services.connector_sync_progress import SYNC_PROGRESS_KEYS, save_sync_progress
from app.services.tool_types import ToolValidationError
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db import test_objective_freshservice_receipt_pg as receipt
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_freshservice_prewrite_binding_pg import WRITE, _register_observed_lineage
from tests.db.test_goal_environment_handoff_pg import ENV, Query
from tests.db.test_objective_reviewer_eligibility_pg import _rpc
from tests.services.test_freshservice_write_binding import CONNECTOR, Provider, _binding

ORG, RUN = worker.ORG_A, worker.RUN
HUBSPOT = str(UUID(int=77))
REVISION_MIGRATION = MIGRATIONS / "20261227120000_connector_revision_ignores_sync_progress.sql"
SCHEMA = """
ALTER TABLE connectors ADD COLUMN IF NOT EXISTS name text, ADD COLUMN IF NOT EXISTS vendor text,
    ADD COLUMN sync_frequency text NOT NULL DEFAULT '1h', ADD COLUMN last_sync_at timestamptz,
    ADD COLUMN last_sync_id text, ADD COLUMN records_synced int NOT NULL DEFAULT 0;
CREATE TABLE knowledge_sync_jobs(id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, connector_id uuid,
    source_type text, environment text, status text, trigger_type text, scheduled_at timestamptz, started_at timestamptz,
    completed_at timestamptz, pages_synced int, ingest_jobs_queued int, chunks_added int, error_message text,
    result jsonb, created_by uuid);
"""


def _revision_sql(*, fixed: bool = True) -> str:
    """The trigger the product runs: the original definition, then this change."""
    core = (MIGRATIONS / "20260427000200_connectors_core.sql").read_text()
    function = re.search(r"CREATE OR REPLACE FUNCTION public\.set_updated_at.*?\$\$;", core, re.S).group()
    trigger = re.search(r"DROP TRIGGER IF EXISTS connectors_set_updated_at.*?set_updated_at\(\);", core, re.S).group()
    return "\n".join([SCHEMA, function, trigger, REVISION_MIGRATION.read_text() if fixed else ""])


class Table(Query):
    """PostgREST reads whole rows here; the revision comes back exactly as the API renders it."""


def _client(db):
    return SimpleNamespace(table=lambda name: Table(db, name, lambda: None), rpc=_rpc(db))


def _connector(db, connector=CONNECTOR) -> dict:
    return db.execute("SELECT to_jsonb(c) FROM connectors c WHERE id=%s", (connector,)).fetchone()[0]


def _merge(db, config: dict, connector=CONNECTOR) -> None:
    db.execute("UPDATE connectors SET config = config || %s WHERE id=%s", (Jsonb(config), connector))


def _press_sync_now(db) -> None:
    """The registered "Sync now" route for a connector without a knowledge sync."""
    with patch.object(routes, "shared_service_client", lambda *_: _client(db)), \
            patch.object(routes, "write_audit_event", lambda *_a, **_k: None):
        answer = asyncio.run(routes.sync_connector_route_alias(
            UUID(CONNECTOR), ({"user_id": str(uuid4())}, ORG), "acceptance", Settings()))
    assert answer["status"] == "syncing"


def _routine_health_check(db) -> None:
    """The scheduled check; it renames "syncing" to "healthy" and stores its reading."""
    with patch.object(health, "resolve_connector_auth_status", lambda *_a, **_k: "connected"):
        row = _connector(db)
        health._persist_health_result(_client(db), row, health.check_connector_health(_client(db), row, Settings()))


def _sync_progress(db) -> None:
    """Every progress key any knowledge sync saves, through the one writer they share."""
    save_sync_progress(_client(db), ORG, CONNECTOR, {key: f"value of {key}" for key in SYNC_PROGRESS_KEYS})


def _sync_then_health(db) -> None:
    _press_sync_now(db)
    assert _connector(db)["status"] == "syncing"
    _routine_health_check(db)
    assert _connector(db)["status"] == "healthy"


def _drop_and_restore(db) -> None:
    db.execute("UPDATE connectors SET status='error' WHERE id=%s", (CONNECTOR,))
    db.execute("UPDATE connectors SET status='active' WHERE id=%s", (CONNECTOR,))


def _change_during_sync(db) -> None:
    """A reconnect lands while a sync holds an older copy of the settings; the sync saves afterwards."""
    stale = _connector(db)["config"]
    _merge(db, {"managed_auth_confirmed_attempt_id": "attempt-2"})
    save_sync_progress(_client(db), ORG, CONNECTOR, {**stale, "hubspot_last_synced_at": "2026-12-27T10:00:00+00:00"})
    saved = _connector(db)["config"]
    assert saved["managed_auth_confirmed_attempt_id"] == "attempt-2"  # the sync did not undo the reconnect
    assert saved["hubspot_last_synced_at"] == "2026-12-27T10:00:00+00:00"


def _replace_key(db) -> None:
    """An administrator replaces the stored key and nothing else, through the registered route."""
    body = routes.ConnectorUpdateRequest(name=_connector(db)["name"], api_key="new-key")
    with patch.object(routes, "shared_service_client", lambda *_: _client(db)), \
            patch.object(routes, "store_connector_api_key", lambda *_a, **_k: None), \
            patch.object(routes, "write_audit_event", lambda *_a, **_k: None), \
            patch.object(routes, "get_connector_route_alias", AsyncMock(return_value={})):
        asyncio.run(routes.update_connector_route(
            UUID(CONNECTOR), body, ({"user_id": str(uuid4())}, ORG), "acceptance", Settings()))


def _revoked_during_health_check(db) -> None:
    """A permission is revoked while the health check still holds the older settings."""
    _merge(db, {"source_copy_approval": {"approved": True}})
    db.execute("UPDATE connectors SET status='syncing' WHERE id=%s", (CONNECTOR,))
    row = _connector(db)
    with patch.object(health, "resolve_connector_auth_status", lambda *_a, **_k: "connected"):
        checked = health.check_connector_health(_client(db), row, Settings())
    _merge(db, {"source_copy_approval": {"approved": False}})
    health._persist_health_result(_client(db), row, checked)
    assert _connector(db)["config"]["source_copy_approval"] == {"approved": False}


SYNCS = {"nothing_happened": lambda _db: None, "sync_now": _press_sync_now,
         "sync_now_then_health_check": _sync_then_health, "sync_progress": _sync_progress}
CHANGES = {
    "reconnected": lambda db: _merge(db, {"managed_auth_confirmed_attempt_id": "attempt-2"}),
    "workspace_changed": lambda db: _merge(db, {"freshservice_workspace_id": 8}),
    "account_changed": lambda db: _merge(db, {"freshservice_subdomain": "other-msp"}),
    "permission_revoked": lambda db: _merge(db, {"source_copy_approval": {"approved": False}}),
    "authorization_removed": lambda db: db.execute(
        "UPDATE connectors SET config = config - 'auth_provider' WHERE id=%s", (CONNECTOR,)),
    "disabled": lambda db: db.execute("UPDATE connectors SET status='inactive' WHERE id=%s", (CONNECTOR,)),
    "deleted": lambda db: db.execute("UPDATE connectors SET deleted_at=now() WHERE id=%s", (CONNECTOR,)),
    "moved_environment": lambda db: db.execute("UPDATE connectors SET environment='production' WHERE id=%s", (CONNECTOR,)),
    "key_replaced": _replace_key,
    "revoked_during_health_check": _revoked_during_health_check,
    "error_then_restored": _drop_and_restore,
    "unknown_setting": lambda db: _merge(db, {"a_setting_nobody_listed": 1}),
    "touched": lambda db: db.execute("UPDATE connectors SET updated_at=updated_at+interval '1 second' WHERE id=%s", (CONNECTOR,)),
    "sync_and_change_together": lambda db: _merge(db, {"hubspot_last_synced_at": "x", "freshservice_client_id": 10}),
    "change_during_sync": _change_during_sync,
    "sync_after_change": lambda db: (CHANGES["reconnected"](db), _press_sync_now(db)),
}


def _approved_freshservice_run(db, monkeypatch, provider):
    """An approved, sealed Freshservice write that has not executed, pinned to the live connector row."""
    step = receipt._seed(db)
    provider.connection["tags"]["organization_id"] = ORG
    row = provider.connector
    db.execute("""INSERT INTO connectors(id,org_id,environment,type,vendor,status,config,created_at,updated_at)
                  VALUES (%s,%s,%s,'freshservice','freshservice','active',%s,now(),now())""",
               (CONNECTOR, ORG, row["environment"], Jsonb(row["config"])))
    sealed = _binding()
    sealed = {**sealed, "scope": {**sealed["scope"], "org_id": ORG}, "connectorRevision": _connector(db)["updated_at"]}
    db.execute("UPDATE workflow_runs SET definition_snapshot = definition_snapshot || %s WHERE id=%s",
               (Jsonb({"_core_objective_binding": sealed}), RUN))
    _register_observed_lineage(db, step)
    receipt.approve_directly(db)
    db.execute("UPDATE workflow_steps SET status='running' WHERE id=%s", (step,))
    db.execute("SET request.jwt.claim.role='service_role'")
    monkeypatch.setattr(worker, "ACTION", desk.FRESHSERVICE_STATUS_WRITE)
    monkeypatch.setattr(worker.PgClient, "table", lambda _, name: Table(db, name, lambda: None), raising=False)
    monkeypatch.setattr("app.services.write_success_verification.schedule_write_success_verification", lambda **_: None)
    provider.install(monkeypatch)
    # The write reads the connector the syncs and changes below really touched.
    monkeypatch.setattr(desk, "get_connector", lambda _c, org, cid, environment_name=None: (
        next((r for r in [_connector(db)] if (r["org_id"], r["id"], r["environment"]) == (org, cid, environment_name)
              and r["deleted_at"] is None), None)))


def _execute(pg):
    try:
        return worker.child_worker(
            pg.host, pg.port, "", "lineage", "", lineage=True, local_executor=desk._freshservice_ticket_update_status,
            write_params=dict(WRITE), settings_override=Settings(
                write_authority_mode="enforce", write_invoke_idempotency_enabled=True,
                private_connector_runtime_enabled=False, nexus_durable_core_handoff_enabled=True,
                nango_secret_key="fixture-only", nango_webhook_signing_key="fixture-only"))
    except AssertionError:
        return None


@requires_pg
@pytest.mark.parametrize("event", [*SYNCS, *CHANGES])
def test_approved_write_after_a_sync_or_a_real_change(event, monkeypatch):
    provider = Provider()
    with pg_cluster(*receipt._schema(), _revision_sql()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        _approved_freshservice_run(db, monkeypatch, provider)
        {**SYNCS, **CHANGES}[event](db)
        done = _execute(pg)
        writes = [call for call in provider.calls if call[0] == "PUT"]
        receipts = db.execute("""SELECT status, dispatch_committed_at IS NOT NULL, authority_run_id::text
                                 FROM write_invoke_idempotency""").fetchall()
        if event in SYNCS:
            assert done and len(writes) == 1
            assert receipts == [("completed", True, RUN)]
        else:
            assert not done and writes == []
            # Refused before anything was sent; an unusable connector is refused before a receipt is even reserved.
            assert receipts == ([] if event in {"disabled", "deleted", "moved_environment"} else [("failed", False, RUN)])


@requires_pg
def test_scheduled_hubspot_sync_keeps_a_confirmed_and_approved_write(monkeypatch):
    """The background scheduler's own path, against the version 2 checks at execute and at dispatch."""
    from app.services.objective_capability_binding import BindingScope

    with pg_cluster(*receipt._schema(), _revision_sql()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        receipt._seed(db)
        db.execute("ALTER TABLE environments ADD COLUMN IF NOT EXISTS created_at timestamptz DEFAULT '2026-12-01'")
        db.execute("UPDATE goal_plans SET proposed_steps=%s WHERE id=%s", (Jsonb([{
            "playKey": "play-1", "capabilityActions": {"w": "hubspot.contacts.create"},
            "capabilityVendors": {"w": "hubspot"}}]), receipt.PLAN))
        db.execute("""INSERT INTO connectors(id,org_id,name,environment,type,vendor,status,config,created_at,updated_at)
                      VALUES (%s,%s,'CRM','acceptance','hubspot','hubspot','active',%s,now(),now())""",
                   (HUBSPOT, ORG, Jsonb({"auth_provider": "managed", "hub_id": 1})))
        client = _client(db)
        approved_at = _connector(db, HUBSPOT)["updated_at"]
        scope = BindingScope(org_id=ORG, environment_id=ENV, environment_name="acceptance", actor_id=receipt.REQUESTER,
                             objective_id=receipt.GOAL, revision_id=receipt.PLAN, play_key="play-1")
        args = {"email": "a@example.test", "connector_id": HUBSPOT}
        marker = {"version": 2, "action": "hubspot.contacts.create", "connectorRevision": approved_at, "arguments": args,
                  "recordId": None, "readAction": None, "observedDigest": None,
                  "scope": {"org_id": ORG, "environment_name": "acceptance"}}
        ctx = SimpleNamespace(client=client, org_id=ORG, environment_name="acceptance", settings=Settings())

        def still_approved():
            binding_service.recheck_prepared_connector(client, scope, marker)
            binding_service.verify_governed_write_before_dispatch(ctx, dict(args), marker)

        still_approved()
        # A first sync reads recent changes only, so the note has to be recent whenever this runs.
        changed_at = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        note = {"id": "n1", "properties": {"hs_note_body": "hello", "hs_lastmodifieddate": changed_at}}
        monkeypatch.setattr(source_copy_policy, "durable_copy_hold_reason", lambda *_a, **_k: None)
        monkeypatch.setattr("app.services.storage_meter.ensure_storage_quota", lambda *_a, **_k: None)
        monkeypatch.setattr("app.services.storage_meter.storage_quota_block_reason", lambda *_a, **_k: None)
        monkeypatch.setattr(sync, "write_audit_event", lambda *_a, **_k: None)
        for name, value in {"ensure_hubspot_access_token": ("token", None), "create_source": {"id": "source-1"},
                            "list_notes_since": [note], "list_emails_since": [], "create_ingest_job": {"id": "job-1"},
                            "_write_company_entities": {}}.items():
            monkeypatch.setattr(hubspot_sync, name, lambda *_a, _value=value, **_k: _value)
        ran = sync.run_scheduled_knowledge_syncs(Settings(), client=client)
        assert [o["status"] for o in ran["outcomes"]] == ["completed"], ran
        saved = _connector(db, HUBSPOT)
        assert saved["config"]["hubspot_sync_cursors"]["note"]["ids_at_since"] == ["n1"]
        assert saved["config"]["hubspot_rag_source_id"] == "source-1" and saved["last_sync_at"] and saved["records_synced"] == 1
        assert saved["config"]["hub_id"] == 1 and saved["updated_at"] == approved_at
        still_approved()

        _merge(db, {"hub_id": 2}, HUBSPOT)  # the connection now points at another account
        with pytest.raises(binding_service.CapabilityBindingRequired, match="approval snapshot changed"):
            binding_service.recheck_prepared_connector(client, scope, marker)
        with pytest.raises(ToolValidationError) as refused:
            binding_service.verify_governed_write_before_dispatch(ctx, dict(args), marker)
        assert refused.value.code == "governed_binding_connector"


@requires_pg
def test_a_finished_sync_never_reenables_a_connector():
    core = """CREATE TABLE connectors(id uuid PRIMARY KEY, org_id uuid, environment text, type text, status text,
                  config jsonb, created_at timestamptz, updated_at timestamptz, deleted_at timestamptz);"""
    with pg_cluster(core, _revision_sql()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        db.execute("INSERT INTO connectors(id,org_id,type,status,config) VALUES (%s,%s,'hubspot','inactive','{}')", (HUBSPOT, ORG))
        sync._update_connector_after_sync(_client(db), ORG, HUBSPOT, pages_synced=3, ingest_jobs_queued=3,
                                          source_type="hubspot", last_synced_at="2026-12-27T10:00:00+00:00")
        saved = _connector(db, HUBSPOT)
        assert (saved["status"], saved["records_synced"]) == ("inactive", 3)
        db.execute("UPDATE connectors SET status='active' WHERE id=%s", (HUBSPOT,))
        sync._update_connector_after_sync(_client(db), ORG, HUBSPOT, pages_synced=0, ingest_jobs_queued=0,
                                          source_type="hubspot", last_synced_at="2026-12-27T11:00:00+00:00")
        assert _connector(db, HUBSPOT)["status"] == "healthy"


@requires_pg
def test_a_check_that_marks_the_failure_itself_is_still_audited(monkeypatch):
    """A failed token refresh marks the row during the check, so the monitor's own save finds it changed."""
    core = """CREATE TABLE connectors(id uuid PRIMARY KEY, org_id uuid, environment text, type text, status text,
                  config jsonb, created_at timestamptz, created_by uuid, updated_at timestamptz, deleted_at timestamptz);"""
    events = []
    with pg_cluster(core, _revision_sql()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        db.execute("""INSERT INTO connectors(id,org_id,environment,type,status,config,created_by,updated_at)
                      VALUES (%s,%s,'acceptance','hubspot','active','{}',%s,now())""", (HUBSPOT, ORG, str(uuid4())))

        def refresh_fails(client, org_id, connector_id, *_a, **_k):
            mark_connector_oauth_failure(client, org_id, connector_id, "Token refresh failed")
            return "auth_expired"

        monkeypatch.setattr(health, "resolve_connector_auth_status", refresh_fails)
        monkeypatch.setattr(health, "write_audit_event", lambda _c, **event: events.append(event["action"]))
        monkeypatch.setattr(health, "shared_service_client", lambda *_: _client(db))
        ticks = [health.run_connector_health_monitor(Settings()) for _ in range(2)]
        assert [(t["updated"], t["errors"]) for t in ticks] == [(1, 0), (0, 0)]
        saved = _connector(db, HUBSPOT)
    assert events == ["connector.auth.failed"]
    assert saved["status"] == "error" and saved["config"]["oauth_error"] == "Token refresh failed"


def test_the_database_and_the_syncs_name_the_same_progress():
    sql = REVISION_MIGRATION.read_text()
    listed = re.search(r"progress_keys CONSTANT text\[\] := ARRAY\[(.*?)\];", sql, re.S).group(1)
    assert set(re.findall(r"'([a-z_]+)'", listed)) == SYNC_PROGRESS_KEYS | {"health"}
    usable = re.search(r"usable CONSTANT text\[\] := ARRAY\[(.*?)\];", sql).group(1)
    assert set(re.findall(r"'(\w+)'", usable)) == ACTIVE_CONNECTOR_STATUSES


@pytest.mark.parametrize("module", ["notion_sync", "confluence_sync", "workday_sync",
                                    "hubspot_knowledge_sync", "zendesk_knowledge_sync", "knowledge_sync"])
def test_syncs_save_through_the_shared_writer(module):
    """Only a person's own target and department settings may still write the connector directly."""
    source = (MIGRATIONS.parents[1] / "backend/app/services" / f"{module}_service.py").read_text()
    direct = re.findall(r'^def (\w+)|table\("connectors"\)\s*\.update\(', source, re.M)
    writers = [direct[i - 1] for i, name in enumerate(direct) if not name]
    assert all(w.startswith("set_") or w.startswith("update_") for w in writers), writers
