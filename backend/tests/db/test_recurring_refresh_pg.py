"""A connected source is synced again by itself only once an owner or admin turns that on, and doing so cancels nothing.

Real: the scheduler, the choice, and the ``connectors`` table and triggers from the migrations, on a disposable
PostgreSQL. Stand-ins: HubSpot's answers, the storage meter and the plan check's reads.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.billing import entitlement_service as billing
from app.config import Settings
from app.services import hubspot_knowledge_sync_service as hubspot_sync
from app.services import knowledge_refresh as refresh
from app.services import knowledge_sync_service as sync
from app.services import source_copy_policy
from tests.db import test_objective_freshservice_receipt_pg as receipt
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_connector_sync_keeps_approval_pg import HUBSPOT, ORG, _client, _connector, _merge, _revision_sql

ADMIN = str(UUID(int=5))
pytestmark = requires_pg


@pytest.fixture(scope="module")
def server():
    with pg_cluster(*receipt._schema(), _revision_sql()) as pg:
        yield pg


@pytest.fixture
def db(server, monkeypatch):
    monkeypatch.setattr(source_copy_policy, "durable_copy_hold_reason", lambda *_a, **_k: None)
    monkeypatch.setattr("app.services.storage_meter.storage_quota_block_reason", lambda *_a, **_k: None)
    monkeypatch.setattr(sync, "write_audit_event", lambda *_a, **_k: None)
    monkeypatch.setattr(billing, "assert_org_can_start_work", lambda *_a, **_k: None)
    for name, value in {"ensure_hubspot_access_token": ("token", None), "create_source": {"id": "source-1"},
                        "list_notes_since": [], "list_emails_since": [], "_write_company_entities": {}}.items():
        monkeypatch.setattr(hubspot_sync, name, lambda *_a, _value=value, **_k: _value)
    with psycopg.connect(host=server.host, port=server.port, user="postgres", dbname="postgres", autocommit=True) as conn:
        conn.execute("TRUNCATE connectors, knowledge_sync_jobs")
        conn.execute("CREATE TABLE IF NOT EXISTS rag_sources(id text, org_id uuid, type text, environment text, metadata jsonb, deleted_at timestamptz)")
        conn.execute("""INSERT INTO connectors(id,org_id,name,environment,type,vendor,status,config,last_sync_at,created_at,updated_at)
                        VALUES (%s,%s,'CRM','acceptance','hubspot','hubspot','healthy',%s,now()-interval '3 hours',now(),now())""",
                     (HUBSPOT, ORG, Jsonb({"auth_provider": "managed"})))
        yield conn


def _tick(db) -> list[str]:
    return [o.get("reason") or o["status"] for o in sync.run_scheduled_knowledge_syncs(Settings(), client=_client(db))["outcomes"]]


def _last_sync(db, hours: float) -> None:
    db.execute("UPDATE connectors SET last_sync_at=now()-%s, config=config-'hubspot_last_synced_at'", (timedelta(hours=hours),))


def test_a_synced_source_is_left_alone_until_someone_turns_it_on(db):
    _last_sync(db, 24 * 30)
    assert _tick(db) == []
    assert refresh.choose_refresh(_client(db), ORG, HUBSPOT, every="1h", actor_id=ADMIN) == "1h"
    assert _connector(db, HUBSPOT)["config"][refresh.REFRESH_KEY]["by"] == ADMIN
    assert (_tick(db), _tick(db)) == (["completed"], [])  # Synced, and not again until an hour has passed.
    _last_sync(db, 1.1)
    db.execute("UPDATE connectors SET last_sync_id=NULL")
    assert _tick(db) == ["completed"]
    refresh.choose_refresh(_client(db), ORG, HUBSPOT, every="off", actor_id=ADMIN)
    _last_sync(db, 24 * 30)
    db.execute("UPDATE connectors SET status='active', last_sync_id=NULL")
    assert _tick(db) == []  # Turned off stays off, even for a connection just made again.


def test_a_refresh_does_not_count_as_a_change_to_the_connection(db):
    """An approved action is pinned to the connector's revision; a refresh in between must not cancel it."""
    refresh.choose_refresh(_client(db), ORG, HUBSPOT, every="24h", actor_id=ADMIN)
    _last_sync(db, 25)
    pinned = _connector(db, HUBSPOT)["updated_at"]
    assert _tick(db) == ["completed"]
    refresh.choose_refresh(_client(db), ORG, HUBSPOT, every="24h", actor_id=ADMIN)  # The same choice again changes nothing.
    assert _connector(db, HUBSPOT)["updated_at"] == pinned


def test_one_server_syncs_it_and_a_sync_that_never_finished_is_tried_again(db):
    refresh.choose_refresh(_client(db), ORG, HUBSPOT, every="1h", actor_id=ADMIN)
    listed = sync.list_due_knowledge_connectors(_client(db))
    now = datetime.now(UTC)
    assert [refresh.take_turn(_client(db), listed[0], now=now) for _ in range(2)] == [True, False]
    assert _tick(db) == []
    assert refresh.take_turn(_client(db), listed[0], now=now + refresh.TURN + timedelta(seconds=1)) is True


def test_a_first_sync_nobody_chose_is_done_by_one_server(db):
    db.execute("UPDATE connectors SET status='active', last_sync_at=NULL")
    listed = sync.list_due_knowledge_connectors(_client(db))
    assert [refresh.take_turn(_client(db), listed[0]) for _ in range(2)] == [True, False] and _tick(db) == []
    db.execute("UPDATE connectors SET last_sync_id=NULL")
    assert (_tick(db), _tick(db)) == (["completed"], [])


@pytest.mark.parametrize("change", ["turned_off", "disconnected", "deleted"])
def test_a_change_after_the_list_was_made_is_respected(db, change):
    refresh.choose_refresh(_client(db), ORG, HUBSPOT, every="1h", actor_id=ADMIN)
    listed = sync.list_due_knowledge_connectors(_client(db))
    if change == "turned_off":
        _merge(db, {refresh.REFRESH_KEY: {"every": "off"}}, HUBSPOT)
    else:
        db.execute("UPDATE connectors SET " + ("status='inactive'" if change == "disconnected" else "deleted_at=now()"))
    assert refresh.take_turn(_client(db), listed[0]) is False


def test_the_plan_the_approval_to_keep_a_copy_and_storage_are_still_checked(db, monkeypatch):
    refresh.choose_refresh(_client(db), ORG, HUBSPOT, every="1h", actor_id=ADMIN)

    def unpaid(*_a, **_k):
        raise billing.PlanRequiredError("past_due")

    with monkeypatch.context() as m:
        m.setattr(billing, "assert_org_can_start_work", unpaid)
        assert _tick(db) == ["plan_required"]
    with monkeypatch.context() as m:
        m.setattr(source_copy_policy, "durable_copy_hold_reason", lambda *_a, **_k: "durable_source_copy_expired")
        assert _tick(db) == ["durable_source_copy_expired"]
    with monkeypatch.context() as m:
        m.setattr("app.services.storage_meter.storage_quota_block_reason", lambda *_a, **_k: "full")
        assert _tick(db) == ["storage_quota_exceeded"]
    assert db.execute("SELECT count(*) FROM knowledge_sync_jobs").fetchone() == (0,)
    assert _tick(db) == ["completed"]


def test_only_a_listed_choice_for_a_source_of_this_workspace_is_saved(db):
    for org, connector, every in ((ORG, HUBSPOT, "5m"), (str(UUID(int=9)), HUBSPOT, "1h"), (ORG, str(UUID(int=8)), "1h")):
        with pytest.raises(ValueError):
            refresh.choose_refresh(_client(db), org, connector, every=every, actor_id=ADMIN)
    db.execute("UPDATE connectors SET type='slack'")
    with pytest.raises(ValueError, match="isn't a knowledge source"):
        refresh.choose_refresh(_client(db), ORG, HUBSPOT, every="1h", actor_id=ADMIN)
    assert refresh.REFRESH_KEY not in _connector(db, HUBSPOT)["config"]
