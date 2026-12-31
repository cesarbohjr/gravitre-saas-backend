"""AUTO-3c / DEC-012: installed catalog version to recovered Objective credit.

Disposable SQL, synthetic signed identities and SDK source. The signed-trigger
arm uses the Marketplace Play installer and earns action mode via HTTP. The other
arms use fixture versions. Local sinks only. No run, approval, receipt, business
event, terminal status or credit is inserted by the test.
"""
import asyncio
import hashlib
import hmac
import json
import multiprocessing
import os
import threading
import subprocess
import sys
import time
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import jwt
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb

from app.config import Settings
from app.connectors.sdk import clear_partner_registry
from app.connectors.sdk.loader import register_from_manifest
from app.connectors.sdk.registry import get_public_partner_action
from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.marketplace.service import install_asset, marketplace_entity_id
from app.outcome_packs import registry
from app.outcome_packs.manifests import msp_service_desk
from app.outcome_packs.registry import get_pack
from app.routers import goals, plays, workflows
from app.routers.webhooks import workflow_triggers as hooks
from app.schedulers import domain_event_relay_scheduler as relay
from app.services import domain_events
from app.services import execution_outcome as terminal
from app.services import objective_ticket_trigger as admission
from app.services import outcome_receipt_recovery as recovery
from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as measurement
from app.services.gate_write_seal import GATE_SEALS_KEY
from app.services.objective_outcome_receipts import objective_receipt_metadata
from app.services.outcome_receipt_recovery import recover_outcome_receipt
from app.services.tool_types import NormalizedResult
from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY
from app.workflows import handlers, repository
from tests.db import test_objective_freshservice_receipt_pg as s1
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_objective_receipt_outcome_pg import Client as EventClient
from tests.db.test_sdk_definition_plan_and_gate_pg import (
    ACCOUNT, CONNECTOR, ENV_ID, ENVIRONMENT, ORG, OTHER_CONNECTOR, OTHER_ORG,
    REQUESTER, REVIEWER, SCHEMA_ADDITIONS, VENDOR, WF, _Client, _PgQuery,
)
from tests.db.test_sdk_sla_rescue_pg import ACTIONS, ACTIVITY, BINDINGS, PLAY, READ, WRITE, manifest

pytestmark = requires_pg
METRIC = "tickets_resolved_within_sla"
SECOND = str(uuid4())
SCHEMA = """
-- Match the Play migration's native array, including the conditional empty-array filter.
ALTER TABLE play_runs ALTER COLUMN workflow_run_ids TYPE uuid[] USING '{}'::uuid[],
                     ALTER COLUMN workflow_run_ids SET NOT NULL,
                     ALTER COLUMN workflow_run_ids SET DEFAULT '{}'::uuid[];
ALTER TABLE workflow_steps ALTER COLUMN is_retryable SET DEFAULT false;
CREATE TABLE play_installations(id uuid PRIMARY KEY, org_id uuid, play_key text, environment_name text,
                               operating_mode text, status text);
CREATE TABLE workflow_defs(id uuid PRIMARY KEY, org_id uuid, name text, config jsonb, updated_at timestamptz);
ALTER TABLE workflow_defs ADD COLUMN webhook_config jsonb, ADD COLUMN status text DEFAULT 'active',
                          ADD COLUMN definition jsonb, ADD COLUMN created_by uuid;
ALTER TABLE workflow_defs ADD COLUMN description text, ADD COLUMN schema_version text;
CREATE TABLE workflows(id uuid PRIMARY KEY, org_id uuid, name text, description text, status text,
                       environment text, nodes jsonb, edges jsonb, config jsonb, version text, created_by uuid);
ALTER TABLE agents ADD COLUMN org_id uuid, ADD COLUMN status text, ADD COLUMN config jsonb,
    ADD COLUMN name text, ADD COLUMN purpose text, ADD COLUMN description text, ADD COLUMN role text,
    ADD COLUMN department text, ADD COLUMN model text, ADD COLUMN capabilities jsonb, ADD COLUMN systems jsonb,
    ADD COLUMN guardrails jsonb;
CREATE TABLE operators(id uuid PRIMARY KEY, org_id uuid, status text, config jsonb, allowed_environments jsonb,
    name text, description text, system_prompt text, role text, capabilities jsonb, requires_admin boolean,
    requires_approval boolean, approval_roles jsonb, created_by uuid);
CREATE TABLE marketplace_assets(id uuid PRIMARY KEY, org_id uuid, slug text, title text, asset_type text,
    status text, visibility text, config jsonb, required_connectors jsonb, install_count integer DEFAULT 0);
CREATE TABLE marketplace_installs(id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, asset_id uuid,
    asset_version integer, installed_entity_type text, installed_entity_id uuid, install_variables jsonb,
    status text, installed_by uuid, installed_at timestamptz, updated_at timestamptz, metadata jsonb);
CREATE TABLE workflow_active_versions(org_id uuid, workflow_id uuid, environment text, active_version_id uuid);
CREATE TABLE workflow_versions(id uuid PRIMARY KEY, org_id uuid, workflow_id uuid, environment text, definition jsonb);
ALTER TABLE play_installations ALTER COLUMN id SET DEFAULT gen_random_uuid(), ADD COLUMN play_version text,
    ADD COLUMN goal_id uuid, ADD COLUMN configuration jsonb, ADD COLUMN created_by uuid,
    ADD COLUMN updated_at timestamptz, ADD UNIQUE(org_id,environment_name,play_key);
ALTER TABLE workflow_versions ALTER COLUMN id SET DEFAULT gen_random_uuid(), ADD COLUMN version integer,
    ADD COLUMN schema_version text, ADD COLUMN created_at timestamptz DEFAULT now(), ADD COLUMN created_by uuid;
ALTER TABLE workflow_active_versions ADD COLUMN updated_at timestamptz, ADD COLUMN updated_by uuid,
    ADD UNIQUE(org_id,environment,workflow_id);
CREATE TABLE fixture_source(connector uuid, account text, ticket text, state text, due_by timestamptz,
                            resolved_at timestamptz, writes int DEFAULT 0, PRIMARY KEY(connector, ticket));
CREATE TABLE fixture_delivery(run_id uuid, channel text, PRIMARY KEY(run_id, channel));
"""


# Use the shipped receipt relation, without the unrelated migration's other tables.
RECEIPTS = (MIGRATIONS / "20261011192411_phase1_security_rls.sql").read_text()
RECEIPT_TABLE = "CREATE TABLE IF NOT EXISTS public.webhook_event_receipts"
SCHEMA += RECEIPT_TABLE + RECEIPTS.split(RECEIPT_TABLE)[1].split(";", 1)[0] + ";"


class SetupQuery(_PgQuery):
    """Translate installation, activation, Play and event admission writes to SQL."""

    def execute(self):
        # Query sends lists as jsonb. Bind the native uuid[] input as a validated
        # array literal instead, leaving the production equality predicate intact.
        if self.table == sql.Identifier("play_runs") and "workflow_run_ids" in self.data:
            ids = self.data["workflow_run_ids"]
            literal = "{" + ",".join(str(UUID(str(v))) for v in ids) + "}"
            self.data = {**self.data, "workflow_run_ids": literal}
        return super().execute()

    def upsert(self, payload, *, on_conflict, ignore_duplicates=False):
        columns = list(map(sql.Identifier, payload))
        updates = sql.SQL(",").join(sql.SQL("{}=EXCLUDED.{}").format(c, c) for c in columns)
        conflict = sql.SQL("DO NOTHING") if ignore_duplicates else sql.SQL("DO UPDATE SET ") + updates
        stmt = sql.SQL("INSERT INTO {} AS t ({}) VALUES ({}) ON CONFLICT ({}) {} RETURNING to_jsonb(t.*)").format(
            self.table, sql.SQL(",").join(columns), sql.SQL(",").join(sql.Placeholder() for _ in columns),
            sql.SQL(",").join(map(sql.Identifier, on_conflict.split(","))), conflict)
        args = [Jsonb(v) if isinstance(v, (dict, list)) else v for v in payload.values()]
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=[r[0] for r in self.db.execute(stmt, args)]))


class ScanQuery(_PgQuery):
    scanning = False

    def contains(self, column, value):
        assert column == "parameters"
        self.scanning = True
        self.scan_filters.append((sql.SQL("parameters @> %s::jsonb"), Jsonb(value)))
        return self

    def execute(self):
        result = super().execute()
        if self.scanning:
            self.scans.append([r["id"] for r in result.data])
        return result


def projection_schema():
    """Use the actual run, approval and inbox columns, including the run FK."""
    contract = (MIGRATIONS / "20260424_gravitre_frontend_contract_schema.sql").read_text()
    inbox = (MIGRATIONS / "20260708150000_notifications.sql").read_text()
    yield """
        ALTER TABLE workflow_runs ADD COLUMN IF NOT EXISTS created_at timestamptz DEFAULT now();
        CREATE TABLE IF NOT EXISTS auth.users(id uuid PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS public.users(id uuid PRIMARY KEY, email text, full_name text);
    """
    for name, source in (("runs", contract), ("run_steps", contract), ("approvals", contract),
                         ("notifications", inbox)):
        begin = source.index(f"CREATE TABLE IF NOT EXISTS public.{name} (")
        yield source[begin:source.index(");", begin)+2]
    for name, source in (("audit_events", (MIGRATIONS / "20250204000004_create_workflow_tables.sql").read_text()),
                         ("audit_logs", contract)):
        begin = source.index(f"public.{name} (")
        yield "CREATE TABLE " + source[begin:source.index(");", begin)+2]
    for filename in ("20260531000000_activate_billing_tables.sql", "20260531000100_billing_idempotency.sql",
                     "20261016032048_atomic_usage_all_sources.sql"):
        yield (MIGRATIONS / filename).read_text()
    yield (MIGRATIONS / "20260727120000_approvals_numeric_value.sql").read_text()
    yield (MIGRATIONS / "20261116164627_atomic_run_projection_refresh.sql").read_text()


class InstalledClient(_Client):
    interrupt = False

    def table(self, name):
        meter = getattr(self.pg, "meter", None)
        if meter and name in {"usage_tracking", "overage_usage", "billing_period_allowances"}:
            return meter.client.table(name)
        if name in {"agents", "play_installations", "workflow_active_versions", "webhook_event_receipts",
                    "workflows", "workflow_defs", "domain_event_outbox", "play_runs", "usage_tracking", "overage_usage"}:
            return SetupQuery(self.db, name, lambda: None)
        if name == "workflow_runs" and hasattr(self, "scans"):
            query = ScanQuery(self.db, name, lambda: None)
            query.scans = self.scans
            return query
        if getattr(self.pg, "review_probe", None) and name in {"intelligence_learning_signals", "strategy_performance_records"}:
            return EventClient(self.db).table(name)
        if name == "intelligence_outcome_events":
            return EventClient(self.db).table(name)
        return super().table(name)

    def rpc(self, name, args):
        meter = getattr(self.pg, "meter", None)
        if meter and name in {"record_usage_with_overage_atomic", "record_usage_with_allowance_contract"}:
            return meter.client.rpc(name, args)
        probe = getattr(self.pg, "review_probe", None)
        if probe and name in probe.service_reads_and_registration:
            return probe.request(self.db, name, args)
        if name == "increment_marketplace_asset_counter":
            assert args["p_counter"] == "install_count"
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=self.db.execute(
                "UPDATE marketplace_assets SET install_count=install_count+1 WHERE id=%s RETURNING install_count",
                (args["p_asset_id"],)).fetchone()[0]))
        if name in {"claim_domain_events", "complete_domain_event", "fail_domain_event"}:
            def invoke():
                query = sql.SQL("SELECT to_jsonb(e) FROM public.{}({}) e").format(
                    sql.Identifier(name), sql.SQL(", ").join(
                        sql.SQL("{} => %s").format(sql.Identifier(k)) for k in args))
                rows = [r[0] for r in self.db.execute(query, list(args.values()))]
                return SimpleNamespace(data=rows if name == "claim_domain_events" else rows[0])
            return SimpleNamespace(execute=invoke)
        if name not in {"persist_workflow_run_outcome", "checkpoint_workflow_run_outcome",
                        "refresh_workflow_run_projection", "record_usage_with_overage_atomic"}:
            return super().rpc(name, args)

        def execute():
            stmt = sql.SQL("SELECT public.{}({})").format(
                sql.Identifier(name), sql.SQL(", ").join(
                    sql.SQL("{} => %s").format(sql.Identifier(k)) for k in args))
            result, = self.db.execute(stmt, [Jsonb(v) if isinstance(v, dict) else v for v in args.values()]).fetchone()
            if name == "persist_workflow_run_outcome" and self.interrupt and result["accepted"]:
                # Simulate loss of the worker's acknowledgement after PostgreSQL commits.
                self.interrupt = False
                raise ConnectionError("fixture lost terminal acknowledgement")
            return result

        return SimpleNamespace(execute=lambda: SimpleNamespace(data=execute()))


@pytest.fixture(autouse=True)
def pack_definition(monkeypatch):
    # Supply declarative partner data at manifest load, preserving the original
    # Freshservice recipe. No replacement of lookup, measurement or scoring.
    original = msp_service_desk.build

    def build():
        pack = original()
        pack["config"]["verification_recipes"] = [*pack["config"]["verification_recipes"], {
            "key": "sdk-ticket-sla", "source_system": VENDOR, "record_type": "ticket",
            "match_actions": [WRITE], "read_action": READ, "record_id_param": "ticket_id",
            "record_id_fields": ["ticket_id"], "verification_method": "service_desk_ticket_reread",
            "measure_after_hours": 1, "measure_window_days": 14,
            "contributions": [{"metric_key": METRIC, "when": {"all": [
                {"field": "current.ticket.stats.resolved_at", "op": "exists"},
                {"field": "current.ticket.stats.resolved_at", "op": "lte", "value_field": "current.ticket.due_by"}]},
                "fail_when": {"field": "current.ticket.stats.resolved_at", "op": "gt",
                              "value_field": "current.ticket.due_by"}}],
        }]
        return pack

    monkeypatch.setattr(msp_service_desk, "build", build)
    clear_partner_registry()
    registry.clear_cache()
    # Both admission repair and scheduled outcome pickup start the relay.
    # Stop clears its heartbeat, but subscriptions are process-wide.
    before = {k: list(v) for k, v in domain_events._handlers.items()}
    with monkeypatch.context() as subscriptions:
        subscriptions.setattr(domain_events, "_handlers", {k: list(v) for k, v in before.items()})
        yield
    assert domain_events._handlers == before
    registry.clear_cache()
    clear_partner_registry()


def local_services(monkeypatch, client, *, triggered):
    def noop(*args, **kwargs):
        return None

    monkeypatch.setattr("app.auth.dependencies._get_cached_service_client", lambda _: client)
    monkeypatch.setattr("app.auth.dependencies.is_platform_admin", lambda *_: False)
    monkeypatch.setattr(plays, "get_supabase_client", lambda _: client)
    monkeypatch.setattr(plays, "write_audit_event", noop)
    for module in (plays, workflows):
        monkeypatch.setattr(module, "resolve_policy", lambda *_: (1, ["admin"]))
    if not triggered:
        for name in ("_record_workflow_run_usage", "emit_execute_created", "emit_execute_pending_approval"):
            monkeypatch.setattr(workflows, name, noop)
    monkeypatch.setattr("app.services.approval_record_service.sync_workflow_pending_approval", noop)
    monkeypatch.setattr("app.services.notification_emitter.emit_notification", noop)
    monkeypatch.setattr("app.services.cognitive_metrics.get_org_metric_semantics", lambda *_: {})
    if not getattr(client.pg.review_probe, "freshservice", False):
        monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics",
                            lambda *a, **kw: {"metrics": []})

    def sink(channel):
        def record(store, event, *_):
            store.db.execute("INSERT INTO fixture_delivery VALUES (%s,%s)", (event.run_id, channel))
            return channel
        return record

    for channel in ("_write_audit", "_emit_notification", "_record_learning"):
        monkeypatch.setattr(terminal, channel, sink(channel))


async def scheduled_pickup(monkeypatch, client):
    """Exercise the application scheduler, including its own loop and scan.

    The empty outbox and unrelated maintenance are isolated. No tenant or
    run identifier is supplied to the relay or the recovery worker.
    """
    client.scans = []
    config = SimpleNamespace(domain_event_relay_enabled=False, domain_event_relay_interval_seconds=1,
                             domain_event_relay_batch_size=5, domain_event_relay_lease_seconds=120,
                             domain_event_retention_days=14, outcome_learning_handler_enabled=False)
    monkeypatch.setattr(relay, "get_settings", lambda: config)
    monkeypatch.setattr(relay, "shared_service_client", lambda *_: client)
    monkeypatch.setattr(relay.DomainEventRelay, "run_once", lambda _: SimpleNamespace(claimed=0))
    monkeypatch.setattr(relay, "domain_event_outbox_stats", lambda _: {})
    monkeypatch.setattr(relay, "prune_domain_events", lambda *a, **kw: 0)
    monkeypatch.setattr(relay.lifecycle_runtime, "probe_lifecycle_database", lambda _: {"ok": True})
    assert relay.start_domain_event_relay_scheduler() is None

    class AfterGrace(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(minutes=3)

    config.domain_event_relay_enabled = True
    task = relay.start_domain_event_relay_scheduler()
    assert task is not None
    try:
        async with asyncio.timeout(20):
            while not client.scans:
                await asyncio.sleep(0.05)
            assert client.scans == [[]]
            monkeypatch.setattr(recovery, "datetime", AfterGrace)
            while len(client.scans) < 3:
                await asyncio.sleep(0.05)
    finally:
        await relay.stop_domain_event_relay_scheduler(task)
    return client.scans


def crash_on_repair(host, port, org=None, run_id=None):
    """Child interpreter only. Lose the process immediately after its first SQL checkpoint."""
    class RepairClient(InstalledClient):
        def rpc(self, name, args):
            assert name == "checkpoint_workflow_run_outcome"
            method = super().rpc(name, args)

            def checkpoint():
                assert method.execute().data["accepted"]
                os._exit(73)

            return SimpleNamespace(execute=checkpoint)

    with psycopg.connect(host=host, port=int(port), user="postgres", dbname="postgres", autocommit=True) as db:
        db.execute("SET request.jwt.claim.role='service_role'")
        if org is None:
            assert run_id is None
            with pytest.MonkeyPatch.context() as patch:
                asyncio.run(scheduled_pickup(patch, RepairClient(db, None)))
        else:
            recover_outcome_receipt(RepairClient(db, None), org_id=org, run_id=run_id)
    raise AssertionError("repair did not reach the committed checkpoint")


def activate(db, *, bound):
    # Immutable installed version. Only the evidence read gets a tenant-owned
    # input. No caller parameter, write target, status or gate output is injected.
    play = next(p for p in get_pack("msp-service-desk").raw_config["plays"] if p["key"] == PLAY)
    steps = deepcopy(play["workflow_steps"])
    if bound:
        ticket, connector = db.execute("""
            SELECT s.ticket,c.id::text FROM fixture_source s JOIN connectors c ON c.id=s.connector
            WHERE c.org_id=%s AND c.environment=%s AND c.vendor=%s AND c.status IN ('active','healthy')
              AND c.deleted_at IS NULL AND s.account=%s AND s.ticket=%s""",
            (ORG, ENVIRONMENT, VENDOR, ACCOUNT, "42")).fetchone()
        config = steps[0]["config"]
        assert config["param_sources"]["ticket_id"] == "$TICKET_ID"
        config["param_sources"]["ticket_id"] = ticket
        config["connector_id"] = connector
    version = str(uuid4())
    db.execute("INSERT INTO workflow_versions VALUES (%s,%s,%s,%s,%s)",
               (version, ORG, WF, ENVIRONMENT, Jsonb(definition_with_sequential_graph(steps))))
    db.execute("UPDATE workflow_active_versions SET active_version_id=%s WHERE org_id=%s AND workflow_id=%s",
               (version, ORG, WF))
    return version


def interrupt_admission(pg, client, deliver, stage):
    # The child inherits synthetic SDK registrations, never a connection for
    # use. Stop on a committed boundary, before the workflow link.
    def submit():
        with psycopg.connect(host=pg.host, port=pg.port, user="postgres",
                             dbname="postgres", autocommit=True) as isolated:
            client.db = isolated
            isolated.execute("SET request.jwt.claim.role='service_role'")
            def stop_after(fn):
                def wrapped(*args, **kwargs):
                    fn(*args, **kwargs)
                    os._exit(74)
                return wrapped

            if stage == "admission":
                plays.reserve_objective_play = lambda *_: os._exit(74)
            elif stage == "reservation":
                plays.reserve_objective_play = stop_after(plays.reserve_objective_play)
            elif stage == "creation":
                workflows.create_execute_run = stop_after(workflows.create_execute_run)
            elif stage in {"usage", "overage_ack"}:
                from app.billing import service
                service.apply_usage_with_overage = stop_after(service.apply_usage_with_overage)
            elif stage == "audit":
                from app.core import durable_insert
                insert_once = durable_insert.insert_once

                def partial(store, table, row, **kwargs):
                    result = insert_once(store, table, row, **kwargs)
                    if table == "audit_events" and row["action"] == "workflow.execute.created":
                        assert result == (True, True)
                        os._exit(74)
                    return result

                durable_insert.insert_once = partial
            elif stage == "steps":
                workflows.create_step = stop_after(workflows.create_step)
            elif stage == "approval":
                from app.services import approval_record_service
                approval_record_service.sync_workflow_pending_approval = stop_after(
                    approval_record_service.sync_workflow_pending_approval)
            else:
                assert stage == "link"
                admission.TicketTrigger.link = lambda *_: os._exit(74)
            deliver()

    child = multiprocessing.get_context("fork").Process(target=submit)
    child.start()
    child.join(45)
    if child.is_alive():
        child.terminate()
        child.join(5)
    assert child.exitcode == 74


async def recover_admission(patch, pg, settings, send_again, stage):
    """Start the real registered relay and race redelivery against its reservation."""
    reached, proceed = threading.Event(), threading.Event()
    reserved = int(stage != "admission")
    reserve = admission.TicketTrigger.require_reservation if reserved else plays.reserve_objective_play
    failures = []
    reconnect = admission.TicketTrigger.reconnect

    def checked(*args, **kwargs):
        try:
            return reconnect(*args, **kwargs)
        except admission.HTTPException as exc:
            failures.append(exc.status_code)
            raise

    patch.setattr(admission.TicketTrigger, "reconnect", checked)

    def pause(*args):
        reached.set()
        assert proceed.wait(20)
        return reserve(*args)

    with psycopg.connect(host=pg.host, port=pg.port, user="postgres",
                         dbname="postgres", autocommit=True) as fresh:
        fresh.execute("SET request.jwt.claim.role='service_role'")
        store = InstalledClient(fresh, pg)
        store.scans = []
        if reserved:
            patch.setattr(admission.TicketTrigger, "require_reservation", pause)
            patch.setattr(plays, "reserve_objective_play", lambda *_: pytest.fail("second reservation"))
        else:
            patch.setattr(plays, "reserve_objective_play", pause)
        # Separate the service connection on the relay thread from HTTP.
        patch.setattr(relay, "shared_service_client", lambda *_: store)
        for module in (plays, workflows, hooks):
            previous = module.get_supabase_client
            patch.setattr(module, "get_supabase_client",
                          lambda s, prev=previous: store if s is worker_settings else prev(s))
        previous_goals = goals.shared_service_client
        patch.setattr(goals, "shared_service_client",
                      lambda s, *a: store if s is worker_settings else previous_goals(s, *a))
        worker_settings = settings.model_copy(update={
            "domain_event_relay_enabled": True, "domain_event_relay_interval_seconds": 1})
        patch.setattr(relay, "get_settings", lambda: worker_settings)
        patch.setattr("app.config.get_settings", lambda: worker_settings)
        patch.setattr(relay, "domain_event_outbox_stats", lambda _: {})
        patch.setattr(relay, "prune_domain_events", lambda *a, **kw: 0)
        patch.setattr(relay.lifecycle_runtime, "probe_lifecycle_database", lambda _: {"ok": True})

        def state():
            return fresh.execute("SELECT status, attempts, delivered_handlers, last_error "
                                 "FROM domain_event_outbox WHERE event_type=%s", (admission.ADMISSION,)).fetchone()

        async def wait_for(predicate):
            async with asyncio.timeout(35):
                while not predicate():
                    await asyncio.sleep(0.05)

        # The signer was eligible on receipt but cannot act after revocation.
        fresh.execute("UPDATE organization_members SET role='viewer' WHERE user_id=%s", (REQUESTER,))
        task = relay.start_domain_event_relay_scheduler()
        assert task is not None
        try:
            await wait_for(lambda: state()[:2] == ("pending", 1))
            assert not reached.is_set()
            assert state()[2] == [] and state()[3].endswith("SLA Rescue admission not confirmed")
            assert fresh.execute("SELECT count(*) FROM play_runs").fetchone() == (reserved,)
            fresh.execute("UPDATE organization_members SET role='admin' WHERE user_id=%s", (REQUESTER,))

            def ready():
                # Advance only the deadline. SQL owns delivery and leases.
                fresh.execute("UPDATE domain_event_outbox SET available_at=now() WHERE event_type=%s",
                              (admission.ADMISSION,))

            ready()
            await wait_for(reached.is_set)
            assert state()[:2] == ("processing", 2)
            assert send_again().status_code == 409
            assert fresh.execute("SELECT count(*) FROM play_runs").fetchone() == (reserved,)
            attempts = 3 if stage in {"link", "overage_rollback"} else 2
            if stage == "overage_rollback":
                # The old v1 positive-allowance stamp cannot establish that
                # usage and overage committed together. Refuse it before metering.
                (saved,) = fresh.execute("SELECT parameters FROM workflow_runs").fetchone()
                old = admission._digest({"version": 1, "floor": False, "included": 1})
                assert old != saved["_core_ticket_creation"]
                fresh.execute("UPDATE workflow_runs SET parameters=%s",
                              (Jsonb({**saved, "_core_ticket_creation": old}),))
                proceed.set()
                await wait_for(lambda: state()[0] != "processing")
                assert state()[:3] == ("pending", 2, []) and failures == [409]
                assert fresh.execute("SELECT idempotency_key FROM usage_tracking").fetchall() == [("fixture-prior-run",)]
                assert fresh.execute("SELECT count(*) FROM overage_usage").fetchone() == (0,)
                assert fresh.execute("SELECT count(*) FROM approvals").fetchone() == (0,)
                fresh.execute("UPDATE workflow_runs SET parameters=%s", (Jsonb(saved),))
                reached.clear()
                proceed.clear()
                failures.clear()
                ready()
                await wait_for(reached.is_set)
                assert state()[:2] == ("processing", 3)
                if pg.meter:
                    # Drop the writer after the relay's successful read-only probe.
                    with pg.meter.without_overage_insert():
                        proceed.set()
                        await wait_for(lambda: state()[0] != "processing")
                        assert state()[:3] == ("pending", 3, []) and not failures
                        pg.meter.assert_unbilled("42501")
                        assert fresh.execute("SELECT workflow_run_ids FROM play_runs").fetchall() == [([],)]
                    reached.clear()
                    proceed.clear()
                    failures.clear()
                    ready()
                    await wait_for(reached.is_set)
                    attempts = 4
                    assert state()[:2] == ("processing", attempts)
            if stage == "link":
                assert not failures
                # The row must match the original sealed workspace, even with
                # the correct workflow, Play, actor and deterministic run ID.
                fresh.execute("""UPDATE workflow_runs SET parameters=jsonb_set(
                    parameters,'{_core_objective_environment}',to_jsonb(gen_random_uuid()::text))""")
                proceed.set()
                await wait_for(lambda: state()[0] != "processing")
                assert state()[:3] == ("pending", 2, []) and failures == [409]
                assert fresh.execute("SELECT workflow_run_ids FROM play_runs").fetchall() == [([],)]
                assert fresh.execute("SELECT status FROM workflow_runs").fetchall() == [("pending_approval",)]
                fresh.execute("""UPDATE workflow_runs SET parameters=jsonb_set(
                    parameters,'{_core_objective_environment}',to_jsonb(environment_id::text))""")
                reached.clear()
                proceed.clear()
                failures.clear()
                ready()
                await wait_for(reached.is_set)
                assert state()[:2] == ("processing", 3)
            proceed.set()
            await wait_for(lambda: state()[0] != "processing")
            assert state()[:3] == ("delivered", attempts, [admission.CONSUMER]), (state(), failures)
        finally:
            proceed.set()
            await relay.stop_domain_event_relay_scheduler(task)


def read_creation(db, run_id, workflow_id, *, legacy, metered):
    """Read back independently of the worker's PostgREST adapter."""
    from app.core.durable_insert import outcome_delivery_id

    (usage,) = db.execute("""
        SELECT u.id,u.org_id::text,u.environment,u.metric_type,u.quantity,u.source,u.source_id,
               u.idempotency_key,u.period_start,u.period_end,r.created_at
          FROM usage_tracking u CROSS JOIN workflow_runs r WHERE r.id=%s
            AND u.idempotency_key IS DISTINCT FROM 'fixture-prior-run'
    """, (run_id,)).fetchall()
    assert usage[1:5] == (ORG, ENVIRONMENT, "workflow_runs", 1)
    assert usage[8:10] == workflows.get_current_period(usage[10].astimezone(UTC))
    if legacy:
        assert usage[5:7] == (None, None)
    else:
        assert usage[5:8] == ("workflow_run", run_id, f"{ORG}:workflow_run:{run_id}:{usage[8]}")
    ids = [usage[0]]
    overage = db.execute("""SELECT id,org_id::text,environment,metric_type,quantity,period_start,period_end,
                                  idempotency_key FROM overage_usage""").fetchall()
    if metered:
        assert db.execute("SELECT count(*) FROM usage_tracking").fetchone() == (2,)
        (extra,) = overage
        assert extra[1:] == (ORG, ENVIRONMENT, "workflow_runs", 1, usage[8], usage[9], usage[7] + ":overage")
        ids.append(extra[0])
    else:
        assert not overage
    for action in ("workflow.execute.created", "workflow.execute.pending_approval"):
        for table, column in (("audit_events", "metadata"), ("audit_logs", "details")):
            (row,) = db.execute(sql.SQL("""
                SELECT id,org_id::text,actor_id::text,resource_type,resource_id::text,{}
                  FROM {} WHERE action=%s
            """).format(sql.Identifier(column), sql.Identifier(table)), (action,)).fetchall()
            assert row[1:5] == (ORG, REQUESTER, "workflow_run", run_id)
            assert row[5]["workflow_id"] == workflow_id
            if not legacy:
                assert str(row[0]) == outcome_delivery_id(ORG, run_id, "pending_approval", action)
            ids.append(row[0])
    return ids


def race_creation(patch, client, pg, *, legacy_first):
    """Race the shared INSERT with the pre-contract and current parameters.

    Use the retained unkeyed usage and audit functions for the legacy protocol.
    Both generations use the same full snapshot comparison on reconnect.
    """
    from concurrent.futures import ThreadPoolExecutor

    reconnect = admission.TicketTrigger.reconnect
    create = workflows.create_execute_run
    captured = {}

    def capture(trigger, store, claim, **snapshot):
        assert store is client
        captured.update(trigger=trigger, claim=claim, snapshot=deepcopy(snapshot))
        if legacy_first:
            del snapshot["parameters"]["_core_ticket_creation"]
        else:
            del captured["snapshot"]["parameters"]["_core_ticket_creation"]
        return reconnect(trigger, store, claim, **snapshot)

    def compete(**fields):
        db = client.db
        with psycopg.connect(host=pg.host, port=pg.port, user="postgres",
                             dbname="postgres", autocommit=True) as other, ThreadPoolExecutor(1) as pool:
            other.execute("SET request.jwt.claim.role='service_role'")
            other.execute("SET lock_timeout='15s'")
            rival = InstalledClient(other, pg)
            shadow = captured["snapshot"]
            with db.transaction():
                run = create(**fields)
                blocked = pool.submit(create, **{**fields, "client": rival, "parameters": shadow["parameters"]})
                deadline = time.monotonic() + 10
                while not db.execute("SELECT pg_backend_pid()=ANY(pg_blocking_pids(%s::int))",
                                     (other.info.backend_pid,)).fetchone()[0]:
                    assert not blocked.done() and time.monotonic() < deadline
                    time.sleep(0.01)
            with pytest.raises(psycopg.errors.UniqueViolation):
                blocked.result(timeout=10)
            # A stale worker retry cannot cross the protocol boundary, even
            # before any steps, audit, usage, approval or notice are written.
            with pytest.raises(admission.HTTPException) as refusal:
                reconnect(replace(captured["trigger"], delivery={}), rival, captured["claim"], **shadow)
            assert refusal.value.status_code == 409
            assert other.execute("SELECT count(*) FROM workflow_steps").fetchone() == (0,)
            return run

    patch.setattr(admission.TicketTrigger, "reconnect", capture)
    patch.setattr(workflows, "create_execute_run", compete)
    if legacy_first:
        def unkeyed(trigger, store, run_id, plan, floor):
            assert not floor
            # What builds before the run-keyed charge did: a random key.
            start, end = workflows.get_current_period()
            workflows.apply_usage_with_overage(
                client=store, org_id=ORG, environment=ENVIRONMENT, metric_type="workflow_runs", quantity=1,
                plan=plan, period_start=start, period_end=end)
            workflows.emit_execute_created(store, ORG, REQUESTER, run_id, trigger.event.workflow_id)
            workflows.emit_execute_pending_approval(store, ORG, REQUESTER, run_id, trigger.event.workflow_id)

        patch.setattr(admission.TicketTrigger, "record_creation", unkeyed)


@pytest.mark.parametrize("interrupt,triggered,restart",
                         [(False, False, False), (True, False, False), (True, True, False), (True, True, "admission"),
                          (True, True, "reservation"), (True, True, "steps"), (True, True, "link"),
                          (True, True, "approval"), (True, True, "creation"), (True, True, "usage"),
                          (True, True, "audit"), (True, True, "legacy_first"), (True, True, "current_first"),
                          (True, True, "allowance_hold"), (True, True, "overage_rollback"), (True, True, "overage_ack")],
                         ids=["normal", "lost_ack", "signed_trigger", "admission_restart",
                              "reservation_restart", "steps_restart", "link_restart", "approval_restart",
                              "creation_restart", "usage_restart", "audit_restart", "legacy_first", "current_first",
                              "allowance_hold", "overage_rollback", "overage_ack"])
def test_installed_sla_rescue(monkeypatch, interrupt, triggered, restart):
    run_installed_sla_rescue(monkeypatch, interrupt, triggered, restart)


def test_planner_write_requires_readback_and_identity():
    from app.connectors.sdk.registry import get_partner_manifest, register_partner_connector

    handlers = {action.id: lambda *_: None for action in manifest().actions}
    package = manifest()
    with pytest.raises(ValueError, match="measurement identity"):
        register_partner_connector(package, handlers, readiness=lambda *_: True, planner_bindings=BINDINGS)
    assert get_partner_manifest(VENDOR) is None
    next(item for item in package.actions if item.kind == "write").write_verification = None
    with pytest.raises(ValueError, match="verified readback"):
        register_partner_connector(package, handlers, readiness=lambda *_: True, planner_bindings=BINDINGS,
                                   measurement_identity=lambda *_: ACCOUNT)
    assert get_partner_manifest(VENDOR) is None


def test_undeclared_sdk_actions_cannot_plan_ticket(monkeypatch):
    run_installed_sla_rescue(monkeypatch, False, True, False, undeclared=True)


def run_installed_sla_rescue(monkeypatch, interrupt, triggered, restart, *, metering=None,
                             dated_goal=None, after_recovery=None, undeclared=False, review_probe=None):
    desk = review_probe if getattr(review_probe, "freshservice", False) else None
    if desk:
        assert triggered and dated_goal and not restart and not undeclared
    vendor = "freshservice" if desk else VENDOR
    actions = desk.actions if desk else ACTIONS
    ticket_read, history, write = (actions["support.ticket." + key] for key in ("read", "activities", "update"))
    proposed_status = 4 if desk else "resolved"
    with pg_cluster(*s1._schema(), SCHEMA_ADDITIONS, SCHEMA, *(
            (MIGRATIONS / filename).read_text() for filename in (
                "20261116160849_atomic_workflow_run_parameters.sql",
                "20261116161807_atomic_outcome_and_monotonic_receipts.sql",
                "20261206202000_bind_workflow_run_environment_at_insert.sql",
                "20261012024141_domain_event_outbox.sql",
                "20261013020000_domain_event_claim_handled_types.sql",
            )), *(projection_schema() if triggered else ()),
            *(review_probe.schema() if review_probe else ())) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db, (
                metering(pg, db) if metering else nullcontext()) as meter:
        pg.meter = meter
        pg.review_probe = review_probe
        client = InstalledClient(db, pg)
        from app.services import approval_record_service, notification_emitter
        sync_approval = approval_record_service.sync_workflow_pending_approval
        emit = notification_emitter.emit_notification
        local_services(monkeypatch, client, triggered=triggered)
        if triggered:
            # Only the approval bell uses the live implementation. The SDK,
            # channel preferences, external sends and activity sinks remain local.
            monkeypatch.setattr(approval_record_service, "sync_workflow_pending_approval", sync_approval)

            def approval_bell(*args, **kwargs):
                if kwargs.get("event_type") == "approval_needed":
                    return emit(*args, **kwargs)

            monkeypatch.setattr(notification_emitter, "emit_notification", approval_bell)
            monkeypatch.setattr("app.services.notification_preference_service.channel_enabled",
                                lambda *a, **kw: False)
            monkeypatch.setattr(notification_emitter, "_record_connector_activity", lambda *a, **kw: None)
            db.execute("INSERT INTO auth.users(id) VALUES (%s),(%s)", (REQUESTER, REVIEWER))
        db.execute("INSERT INTO organizations VALUES (%s, NULL)", (ORG,))
        db.execute("INSERT INTO environments VALUES (%s,%s,%s,true)", (ENV_ID, ORG, ENVIRONMENT))
        for user in (REQUESTER, REVIEWER):
            db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ORG, user))
        # The definition's connector rows: this workspace's, and another tenant's with the same vendor.
        for connector, org in ((SECOND, ORG), (CONNECTOR, ORG), (OTHER_CONNECTOR, OTHER_ORG)):
            db.execute("INSERT INTO connectors(id,org_id,environment,vendor,type,status) "
                       "VALUES (%s,%s,%s,%s,%s,'active')", (connector, org, ENVIRONMENT, vendor, vendor))
        db.execute("SET request.jwt.claim.role='service_role'")

        settings = Settings(app_env="dev", supabase_url="http://127.0.0.1:1",
                            supabase_anon_key="fixture", supabase_service_role_key="fixture",
                            supabase_jwt_secret="disposable-ticket-key-only-not-a-real-secret",
                            connector_secrets_encryption_key="a" * 64,
                            disable_execute=False, disable_connectors=False)

        if review_probe:
            # Disposable loopback only. Use the existing workspace-scoped compiler
            # before snapshot hashing, with no changes to deployed defaults.
            settings = settings.model_copy(update={
                "app_env": "test", "objective_verified_reuse_qualification_enabled": True,
                "objective_verified_reuse_qualification_org_id": ORG,
                "objective_verified_reuse_qualification_environment_id": ENV_ID,
            })

        if desk:
            settings = settings.model_copy(update={"nango_secret_key": "fixture-only",
                                                    "nango_webhook_signing_key": "fixture-only",
                                                    "nango_api_base_url": "http://127.0.0.1:1"})
            monkeypatch.setattr("app.config.get_settings", lambda: settings)

        def noop(*_a, **_k):
            return None
        monkeypatch.setattr(goals, "shared_service_client", lambda *_a, **_k: client)
        monkeypatch.setattr(workflows, "get_supabase_client", lambda _: client)
        metered = restart in {"allowance_hold", "overage_rollback", "overage_ack"}
        plan = {"workflow_runs_included": 1 if metered else 0}
        monkeypatch.setattr(workflows, "get_plan_for_org", lambda *_: plan)
        monkeypatch.setattr("app.billing.service.get_plan_for_org", lambda *_: plan)
        monkeypatch.setattr("app.marketplace.service.get_plan_for_org", lambda *_: plan)
        for name in ("emit_execute_approval_recorded", "emit_execute_approved", "emit_execute_started",
                     "emit_execute_rejected", "require_feature"):
            monkeypatch.setattr(workflows, name, noop)
        if not triggered:
            monkeypatch.setattr(repository, "mirror_legacy_run_to_contract", noop)
            monkeypatch.setattr("app.services.approval_record_service.finalize_contract_approval", noop)
        monkeypatch.setattr("app.services.transparency_service.record_human_override", noop)
        monkeypatch.setattr("app.connectors.rate_limit.enforce_rate_limit", noop)

        async def advisory_only(_target):
            return None

        for cid, account, ticket in ((SECOND, "second", "42"), (OTHER_CONNECTOR, "foreign", "42"),
                                     (CONNECTOR, ACCOUNT, "42"), (CONNECTOR, ACCOUNT, "43")):
            db.execute("INSERT INTO fixture_source VALUES (%s,%s,%s,'open',now()+interval '2 hours',NULL,0)",
                       (cid, account, ticket))
        app = FastAPI()
        app.state.goal_recommendation_reviewer = advisory_only
        if review_probe:
            review_probe.install(app, db)
        app.include_router(goals.router)
        app.include_router(workflows.router)
        app.include_router(workflows.approvals_router)
        app.include_router(plays.router)
        app.include_router(hooks.router)
        monkeypatch.setattr(workflows, "write_audit_event", noop)
        app.dependency_overrides[hooks.get_execution_service] = lambda: None
        monkeypatch.setattr(hooks, "get_supabase_client", lambda _: client)
        monkeypatch.setattr(hooks, "resolve_entitlements", lambda *_: {"features": {"custom_webhooks": True}})
        if triggered:
            monkeypatch.setattr("app.workflows.audit._schedule_siem_dispatch", noop)
            billing = settings.model_copy(update={
                "usage_atomic_enabled": metered or restart in {"usage", "audit"},
                "assistant_billing_recovery_enabled": bool(meter and meter.wrapper),
            })
            monkeypatch.setattr("app.billing.service.get_settings", lambda: billing)
        else:
            monkeypatch.setattr("app.workflows.audit.write_audit_event", noop)
        for module in (goals, workflows):
            app.dependency_overrides.update({
                module.get_org_context: lambda: ORG,
                module.get_environment_context: lambda: ENVIRONMENT, module.get_settings: lambda: settings})
        if dated_goal is not None:
            # Exercise the real workspace header and membership readers for the dated journey.
            db.execute("ALTER TABLE organization_members ADD COLUMN created_at timestamptz DEFAULT now()")
            for module in (goals, workflows):
                app.dependency_overrides.pop(module.get_org_context, None)
                app.dependency_overrides.pop(module.get_environment_context, None)
        http = TestClient(app)

        def auth(actor):
            now = int(time.time())
            token = jwt.encode({"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                                "iat": now, "exp": now + 300}, settings.supabase_jwt_secret, algorithm="HS256")
            scope_headers = {"x-org-id": ORG, "x-environment": ENVIRONMENT} if dated_goal is not None else {}
            return {"Authorization": f"Bearer {token}", **scope_headers}

        queue = "/api/workflows/approvals/pending"

        def decision_queue():
            reply = http.get("/api/approvals?type=workflow", headers=auth(REVIEWER))
            assert reply.status_code == 200, reply.text
            return [row["id"] for row in reply.json()["approvals"]]

        def assert_hidden():
            assert http.get(queue, headers=auth(REVIEWER)).json()["items"] == []
            assert decision_queue() == []

        calls = []

        def observe(ctx, params, action):
            assert ctx.org_id == ORG and str(ctx.connector_id) == CONNECTOR
            assert params["ticket_id"] == "42"
            calls.append(action)

        def read(ctx, params):
            observe(ctx, params, READ)
            account, ticket, state, due, resolved = ctx.client.db.execute(
                "SELECT account,ticket,state,due_by,resolved_at FROM fixture_source WHERE connector=%s AND ticket=%s",
                (ctx.connector_id, params["ticket_id"])).fetchone()
            source = {"account": account, "connector_id": str(ctx.connector_id),
                      "environment": ctx.environment_name, "record_id": ticket}
            return NormalizedResult(True, READ, {"ticket": {
                "id": ticket, "status": state, "due_by": due.isoformat(),
                "stats": {"resolved_at": resolved.isoformat() if resolved else None}}},
                connector_id=ctx.connector_id, measurement_source=source)

        def activities(ctx, params):
            observe(ctx, params, ACTIVITY)
            return NormalizedResult(True, ACTIVITY, {"activities": []}, connector_id=ctx.connector_id)

        def update(ctx, params):
            observe(ctx, params, WRITE)
            assert ctx.run_id == run_id
            db.execute("UPDATE fixture_source SET state=%s, writes=writes+1 WHERE connector=%s AND ticket=%s",
                       (params["status"], ctx.connector_id, params["ticket_id"]))
            return NormalizedResult(True, WRITE, {"id": "42"}, connector_id=ctx.connector_id)

        if desk:
            desk.transport(monkeypatch, db, calls)
        else:
            register_from_manifest(
                manifest(), {"tickets.get": read, "tickets.activities": activities, "tickets.update": update},
                planner_bindings=None if undeclared else BINDINGS,
                readiness=lambda _client, org, row, *_a, **_k: org == ORG and str(row["id"]) in {CONNECTOR, SECOND},
                measurement_identity=lambda _client, org, row: ACCOUNT if (
                    org == ORG and str(row["id"]) == CONNECTOR and row["environment"] == ENVIRONMENT) else None)

        body = dated_goal or {"statement": "Improve SLA compliance", "definitionConfirmed": True}
        if dated_goal is not None:
            foreign = {**auth(REQUESTER), "x-org-id": OTHER_ORG}
            assert http.post("/api/goals/objectives", json=body, headers=foreign).status_code == 403
            assert db.execute("SELECT count(*) FROM goals").fetchone() == (0,)
        assert http.post("/api/goals/objectives", json=body).status_code == 401
        created = http.post("/api/goals/objectives", json=body, headers=auth(REQUESTER))
        assert created.status_code == 200, created.text
        objective = composer.load_objective(client, ORG, created.json()["objectiveId"])
        revision = objective["plan"]
        planned = {s["playKey"]: s for s in revision["proposed_steps"]}
        if undeclared:
            # Fail the positive eligibility requirement at the first missing boundary.
            # Action names alone never establish capability authority.
            from app.capability_ontology.registry import capability_actions

            assert all(get_public_partner_action(action) is not None for action in ACTIONS.values())
            missing = {key for key, action in ACTIONS.items() if action not in capability_actions(key)}
            assert missing == set(ACTIONS)
            assert planned.get(PLAY, {}).get("status") != "ready"
            assert not calls and db.execute("SELECT count(*) FROM play_runs").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM workflow_runs").fetchone() == (0,)
            return
        assert PLAY in planned, revision["proposed_steps"]
        step = planned[PLAY]
        assert step["status"] == "ready", step
        assert step["capabilityActions"] == actions
        assert {"approval": "always", "capability": "support.ticket.update"} in step["approvals"]
        assert composer.org_context(client, OTHER_ORG, environment_name=ENVIRONMENT, settings=settings)["connected"] == []
        if triggered:
            recipe = next(p for p in get_pack("msp-service-desk").raw_config["plays"] if p["key"] == PLAY)
            # A private disposable listing of the catalog's capability Play. Do
            # not repurpose the published Freshservice v1 listing or force install.
            asset_id = str(uuid4())
            db.execute("""INSERT INTO marketplace_assets
                (id,org_id,slug,title,asset_type,status,visibility,config,required_connectors)
                VALUES (%s,%s,%s,%s,'play','published','private',%s,%s)""",
                (asset_id, ORG, PLAY, recipe["name"], Jsonb(recipe),
                 Jsonb([{"connectorType": vendor, "required": True}])))
            assert db.execute("SELECT count(*) FROM agents").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM operators").fetchone() == (0,)
            result = install_asset(client, ORG, asset_id, actor_id=REQUESTER, environment_name=ENVIRONMENT)
            assert result["installed"] and result["connectorChecklist"][0]["connected"]
            installed = result["entities"]
            agent = marketplace_entity_id(ORG, asset_id, "agent:msp-service-coordinator")
            assert db.execute("""SELECT a.id::text FROM agents a JOIN operators o ON a.id=o.id AND a.org_id=o.org_id
                WHERE a.org_id=%s AND a.config->>'marketplaceAssetId'=%s AND o.config->>'marketplaceAssetId'=%s
                AND o.allowed_environments=%s AND o.status='active' AND a.status='active'""",
                (ORG, asset_id, asset_id, Jsonb([ENVIRONMENT]))).fetchall() == [(agent,)]
            assert db.execute("""SELECT installed_entity_id::text FROM marketplace_installs
                WHERE org_id=%s AND asset_id=%s AND installed_by=%s AND status='active'""",
                (ORG, asset_id, REQUESTER)).fetchall() == [(installed["playInstallationId"],)]
            workflow_id = installed["workflowId"]
            assert installed["operatingMode"] == "OBSERVE" and installed["agentIds"] == [agent]
            version, = db.execute("SELECT active_version_id::text FROM workflow_active_versions "
                                  "WHERE workflow_id=%s AND org_id=%s AND environment=%s",
                                  (workflow_id, ORG, ENVIRONMENT)).fetchone()
            installed_play = http.put(f"/api/plays/{PLAY}/installation", headers=auth(REQUESTER), json={
                "playVersion": installed["playVersion"], "goalId": objective["id"],
                "operatingMode": "ACT WITH APPROVAL", "status": "active"})
            assert installed_play.status_code == 200, installed_play.text
            assert installed_play.json()["installation"]["id"] == installed["playInstallationId"]
        else:
            client.table("play_installations").insert({
                "id": str(uuid4()), "org_id": ORG, "environment_name": ENVIRONMENT, "play_key": PLAY,
                "operating_mode": "ACT WITH APPROVAL", "status": "active"}).execute()
            db.execute("INSERT INTO workflow_defs VALUES (%s,%s,'SLA Rescue',%s,now())",
                       (WF, ORG, Jsonb({"play": {"key": PLAY, "version": "1"}})))
            db.execute("INSERT INTO workflow_active_versions VALUES (%s,%s,%s,NULL)", (ORG, WF, ENVIRONMENT))
            version = activate(db, bound=False)
        installs = composer.org_context(client, ORG, environment_name=ENVIRONMENT)["playInstallations"]
        request, = [r for r in composer.execution_requests(revision["proposed_steps"], installs, objective["id"])
                    if r["state"] == "runnable"]
        assert request["playKey"] == PLAY and not calls

        execute = f"/api/goals/objectives/{objective['id']}/execute"
        missing = http.post(execute, json={}, headers=auth(REQUESTER))
        assert missing.status_code == 200 and not missing.json()["started"], missing.text
        blocked, = [r for r in missing.json()["steps"] if r["playKey"] == PLAY]
        assert blocked["state"] == "needs_member_input" and "TICKET_ID" in blocked["reason"]["missingInputs"], blocked
        assert not calls and db.execute("SELECT count(*) FROM workflow_runs").fetchone() == (0,)

        assert http.post(execute, json={}, headers=auth(str(uuid4()))).status_code == 403
        if triggered:
            original, = db.execute("SELECT definition FROM workflow_versions WHERE id=%s", (version,)).fetchone()
            assert original["steps"][0]["config"]["param_sources"]["ticket_id"] == "$TICKET_ID"
            assert not original["steps"][0]["config"].get("connector_id")
            assert original["steps"][2]["metadata"]["agent_id"] == agent
            path = f"/api/webhooks/triggers/{workflow_id}"
            scope = dict(objective_id=objective["id"], revision_id=revision["id"], installation_id=request["installationId"],
                         environment=ENVIRONMENT, environment_id=ENV_ID, version_id=version, connector_id=CONNECTOR)

            def configure(actor=REQUESTER, **changes):
                return http.put(path + "/config", headers=auth(actor), json={
                    "enabled": True, "sla_rescue": {**scope, **changes}})

            def send(key, *, header="threshold-1", **changes):
                event = dict(workflow_id=workflow_id, event_id="threshold-1", ticket_id="42", sla_minutes_remaining=60)
                raw = json.dumps({**event, **changes}).encode()
                timestamp = str(int(time.time()))
                signature = hmac.new(key.encode(), timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
                return http.post(path, content=raw, headers={"X-Gravitre-Signature": signature,
                    "X-Gravitre-Timestamp": timestamp, "X-Gravitre-Event-Id": header, "Content-Type": "application/json"})

            assert configure(actor=str(uuid4())).status_code == 403
            for drift in (dict(connector_id=OTHER_CONNECTOR), dict(version_id=str(uuid4())),
                          dict(environment_id=str(uuid4())), dict(revision_id=str(uuid4())),
                          dict(installation_id=str(uuid4()))):
                stale = configure(**drift).json()["secret"]
                rejected = send(stale)
                assert rejected.status_code == 409, rejected.text
            key = configure().json()["secret"]
            assert send(stale).status_code == 401
            assert send(key, header="another").status_code == 400
            assert send(key, workflow_id=str(uuid4())).status_code == 400
            assert send(key, ticket_id=True).status_code == 400
            assert send(key, sla_minutes_remaining=61).status_code == 400
            assert send(key, connector_id=SECOND).status_code == 400
            assert send(key, status="resolved").status_code == 400
            assert send(key, approved=True).status_code == 400
            db.execute("UPDATE organization_members SET role='viewer' WHERE user_id=%s", (REQUESTER,))
            assert send(key).status_code == 403
            db.execute("UPDATE organization_members SET role='admin' WHERE user_id=%s", (REQUESTER,))
            for state in ("draft", "ready", "archived", "paused"):
                db.execute("UPDATE play_installations SET status=%s", (state,))
                assert send(key).status_code == 409
            db.execute("UPDATE play_installations SET status='active'")
            db.execute("UPDATE agents SET org_id=%s", (OTHER_ORG,))
            assert send(key).status_code == 409
            db.execute("UPDATE agents SET org_id=%s", (ORG,))
            db.execute("UPDATE operators SET allowed_environments=%s", (Jsonb(["other"]),))
            assert send(key).status_code == 409
            db.execute("UPDATE operators SET allowed_environments=%s", (Jsonb([ENVIRONMENT]),))
            db.execute("UPDATE connectors SET status='error'")
            assert send(key).status_code == 409
            db.execute("UPDATE connectors SET status='healthy'")  # what a finished sync leaves; the Goal still starts
            assert not calls and db.execute("SELECT count(*) FROM play_runs").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM webhook_event_receipts").fetchone() == (0,)
            db.execute("ALTER TABLE webhook_event_receipts RENAME TO unavailable_receipts")
            assert send(key).status_code == 503
            db.execute("ALTER TABLE unavailable_receipts RENAME TO webhook_event_receipts")
            assert db.execute("SELECT count(*) FROM play_runs").fetchone() == (0,)
            if metered:
                # Consume the one included run with a distinct, synthetic source.
                start, end = workflows.get_current_period()
                db.execute("""INSERT INTO usage_tracking(org_id,environment,metric_type,quantity,period_start,
                    period_end,idempotency_key) VALUES (%s,%s,'workflow_runs',1,%s,%s,'fixture-prior-run')""",
                           (ORG, ENVIRONMENT, start, end))

                def held():
                    reply = send(key)
                    assert reply.status_code == 503, reply.text
                    assert reply.json()["detail"] == (
                        "SLA Rescue is on hold. Atomic usage and overage metering could not be confirmed. "
                        "Retry with the same event ID.")
                    assert not calls
                    assert db.execute("SELECT count(*) FROM fixture_source WHERE writes<>0").fetchone() == (0,)
                    assert db.execute("SELECT idempotency_key FROM usage_tracking").fetchall() == [("fixture-prior-run",)]
                    assert db.execute("SELECT count(*) FROM overage_usage").fetchone() == (0,)
                    assert db.execute("SELECT count(*) FROM approvals").fetchone() == (0,)
                    assert db.execute("SELECT count(*) FROM notifications WHERE type='approval_needed'").fetchone() == (0,)
                    assert_hidden()

            if restart == "allowance_hold":
                def audits():
                    return db.execute("""
                        SELECT 'events',id,action,to_jsonb(e) FROM public.audit_events e
                        UNION ALL
                        SELECT 'logs',id,action,to_jsonb(l) FROM public.audit_logs l ORDER BY 1,2
                    """).fetchall()

                # The six earlier signed webhook configuration changes have
                # already populated both audit projections. Preserve them exactly.
                prior_audits = audits()
                for source in ("events", "logs"):
                    assert sum(row[0] == source and row[2] == "workflow.webhook_config.updated"
                               for row in prior_audits) == 6
                billing.usage_atomic_enabled = False
                held()
                billing.usage_atomic_enabled = True
                if meter:
                    meter.check_revoked(held)
                # Flag on, but the actual RPC or its required overage table is missing.
                db.execute("""ALTER FUNCTION public.record_usage_with_overage_atomic
                            RENAME TO unavailable_meter""")
                held()
                db.execute("ALTER FUNCTION public.unavailable_meter RENAME TO record_usage_with_overage_atomic")
                db.execute("ALTER TABLE overage_usage RENAME TO unavailable_overage")
                reply = send(key)
                assert reply.status_code == 503 and "metering" in reply.json()["detail"]
                db.execute("ALTER TABLE unavailable_overage RENAME TO overage_usage")
                assert db.execute("SELECT count(*) FROM domain_event_outbox WHERE event_type=%s",
                                  (admission.ADMISSION,)).fetchone() == (0,)
                for table in ("webhook_event_receipts", "play_runs", "workflow_runs", "workflow_steps",
                              "overage_usage", "write_invoke_idempotency"):
                    assert db.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))).fetchone() == (0,), table
                assert audits() == prior_audits
                assert db.execute("SELECT count(*) FROM usage_tracking").fetchone() == (1,)
                assert not calls
                response = send(key)
                assert response.status_code == 200 and response.json()["status"] == "pending_approval"
                # A linked event remains readable even if metering later becomes unavailable.
                billing.usage_atomic_enabled = False
            mixed = restart in {"legacy_first", "current_first"}
            if mixed:
                with monkeypatch.context() as patch:
                    race_creation(patch, client, pg, legacy_first=restart == "legacy_first")
                    response = send(key)
                assert response.status_code == 200 and response.json()["status"] == "pending_approval", response.text
            elif restart and restart != "allowance_hold":
                if restart == "overage_rollback":
                    # The sequence survives rollback and proves execution reached
                    # the overage INSERT with the run usage visible in its transaction.
                    db.execute("""
                        CREATE SEQUENCE public.interrupted_overage;
                        CREATE FUNCTION public.stop_overage() RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
                        BEGIN
                            IF EXISTS (SELECT 1 FROM public.usage_tracking WHERE org_id=NEW.org_id
                                       AND idempotency_key || ':overage'=NEW.idempotency_key) THEN
                                PERFORM pg_catalog.nextval('public.interrupted_overage'::regclass);
                            END IF;
                            RAISE EXCEPTION 'fixture interrupted overage';
                        END $$;
                        CREATE TRIGGER interrupt_meter BEFORE INSERT ON public.overage_usage
                            FOR EACH ROW EXECUTE FUNCTION public.stop_overage();
                    """)
                    if meter:
                        db.execute("GRANT USAGE ON SEQUENCE public.interrupted_overage TO service_role")
                    held()
                    if meter:
                        meter.assert_unbilled("P0001")
                    assert db.execute("SELECT last_value,is_called FROM interrupted_overage").fetchone() == (1, True)
                    db.execute("DROP TRIGGER interrupt_meter ON overage_usage")
                    billing.usage_atomic_enabled = False
                    held()
                    billing.usage_atomic_enabled = True
                else:
                    interrupt_admission(pg, client, lambda: send(key), restart)
                if restart == "overage_ack":
                    (saved_pair,) = db.execute("""SELECT u.id,o.id FROM usage_tracking u JOIN overage_usage o
                        ON o.org_id=u.org_id AND o.idempotency_key=u.idempotency_key || ':overage'""").fetchall()
                assert db.execute("SELECT count(*) FROM webhook_event_receipts").fetchone() == (1,)
                reserved = restart != "admission"
                has_run = restart in {"creation", "steps", "usage", "audit", "link", "approval",
                                      "overage_rollback", "overage_ack"}
                assert db.execute("SELECT count(*) FROM play_runs").fetchone() == (int(reserved),)
                assert db.execute("SELECT count(*) FROM workflow_runs").fetchone() == (int(has_run),)
                if reserved:
                    (pinned, ids, status), = db.execute(
                        "SELECT metadata->>'ticket_workflow_run_id',workflow_run_ids,status FROM play_runs").fetchall()
                    assert pinned and ids == [] and status == "running"
                if has_run:
                    (original_run, sealed), = db.execute("SELECT id::text,parameters FROM workflow_runs").fetchall()
                    assert original_run == pinned and APPROVAL_SCOPE_KEY in sealed
                    assert_hidden()
                    if restart in {"approval", "link"}:
                        if restart == "link":
                            # An older writer committed random primary keys.
                            db.execute("UPDATE approvals SET id=gen_random_uuid()")
                            db.execute("UPDATE notifications SET id=gen_random_uuid() WHERE user_id=%s", (REQUESTER,))
                        (saved_approval,) = db.execute(
                            "SELECT id,requested_at FROM approvals WHERE run_id=%s AND status='pending'",
                            (pinned,)).fetchall()
                        notices = db.execute("SELECT id,created_at FROM notifications WHERE user_id=%s", (REQUESTER,)).fetchall()
                        assert len(notices) == int(restart == "link")
                        if notices:
                            db.execute("UPDATE notifications SET is_read=true")
                    else:
                        assert db.execute("SELECT count(*) FROM approvals").fetchone() == (0,)
                    prefix = db.execute("SELECT id FROM workflow_steps ORDER BY step_index").fetchall()
                    assert len(prefix) == {"creation": 0, "steps": 1}.get(restart, len(original["steps"]))
                    if restart in {"creation", "steps", "usage", "audit"}:
                        before_usage = db.execute("SELECT id FROM usage_tracking").fetchall()
                        before_events = db.execute("SELECT id FROM audit_events WHERE resource_id=%s", (pinned,)).fetchall()
                        assert len(before_usage) == int(restart in {"usage", "audit"})
                        assert len(before_events) == int(restart == "audit")
                        assert db.execute("SELECT count(*) FROM audit_logs WHERE resource_id=%s", (pinned,)).fetchone() == (0,)
                        if restart == "creation":
                            # A worker may resume in another UTC billing month.
                            db.execute("UPDATE workflow_runs SET created_at='2025-12-31 23:59:59+00'")
                    for decision in ("approve", "reject"):
                        early = http.post(f"/api/workflows/runs/{pinned}/{decision}", json={}, headers=auth(REVIEWER))
                        assert early.status_code == 409 and not calls
                    assert db.execute("SELECT count(*) FROM run_approvals").fetchone() == (0,)
                    assert db.execute("SELECT status FROM workflow_runs").fetchall() == [("pending_approval",)]
                (pending_event,) = db.execute("SELECT payload FROM domain_event_outbox WHERE status='pending'").fetchall()
                assert set(pending_event[0]) == {"event", "actor", "claim_digest", "config_digest", "play_run_id"}
                assert key not in json.dumps(pending_event)
                assert send(key, ticket_id="43").status_code == 409
                with monkeypatch.context() as patch:
                    asyncio.run(recover_admission(patch, pg, settings, lambda: send(key), restart))
                assert db.execute("SELECT id::text FROM play_runs").fetchall() == [(pending_event[0]["play_run_id"],)]
            elif not restart:
                response = send(key)
                assert response.status_code == 200 and response.json()["status"] == "pending_approval", response.text
            duplicate = send(key)
            assert duplicate.status_code == 200 and duplicate.json()["status"] == "duplicate", duplicate.text
            assert send(key, ticket_id="43").status_code == 409
            assert not calls
            assert db.execute("SELECT definition FROM workflow_versions WHERE id=%s", (version,)).fetchall() == [(original,)]
            assert db.execute("SELECT trigger_type FROM play_runs").fetchall() == [("webhook",)]
            assert db.execute("SELECT trigger_type,triggered_by::text FROM workflow_runs").fetchall() == [
                ("webhook", REQUESTER)]
        else:
            version = activate(db, bound=True)
            response = http.post(execute, json={}, headers=auth(REQUESTER))
            assert response.status_code == 200 and response.json()["started"] == [PLAY], response.text
        (run_id, params, snapshot, installed, state), = db.execute(
            "SELECT id::text,parameters,definition_snapshot,workflow_version_id::text,status FROM workflow_runs"
        ).fetchall()
        assert (installed, state) == (version, "pending_approval")
        if review_probe:
            review_probe.pending(db, run_id, objective["id"], revision["id"], snapshot)
        if triggered:
            assert run_id == duplicate.json()["run_id"]
            # Reopen the registered queue with the distinct signed reviewer.
            assert http.get(queue).status_code == 401
            assert decision_queue() == [run_id]
            if restart == "link":
                # A replacement workspace can have exactly the old name.
                replacement = str(uuid4())
                db.execute("UPDATE environments SET is_active=false WHERE id=%s", (ENV_ID,))
                db.execute("INSERT INTO environments VALUES (%s,%s,%s,true)", (replacement, ORG, ENVIRONMENT))
                assert_hidden()
                db.execute("UPDATE environments SET is_active=false WHERE id=%s", (replacement,))
                db.execute("UPDATE environments SET is_active=true WHERE id=%s", (ENV_ID,))
                assert decision_queue() == [run_id]
            inbox = http.get(queue, headers=auth(REVIEWER))
            assert inbox.status_code == 200, inbox.text
            item, = inbox.json()["items"]
            assert (item["run_id"], item["workflow_id"], item["approvals_received"]) == (run_id, workflow_id, 0)
            app.dependency_overrides[workflows.get_environment_context] = lambda: "sibling"
            try:
                assert_hidden()
            finally:
                if dated_goal is not None:
                    app.dependency_overrides.pop(workflows.get_environment_context, None)
                else:
                    app.dependency_overrides[workflows.get_environment_context] = lambda: ENVIRONMENT

            assert db.execute("SELECT id::text,org_id::text,approval_status FROM runs").fetchall() == [
                (run_id, ORG, "pending")]
            assert db.execute("SELECT count(*) FROM run_steps WHERE run_id=%s", (run_id,)).fetchone() == (
                len(snapshot["steps"]),)
            (approval_id, requested_at, request_by, context), = db.execute(
                "SELECT id,requested_at,requested_by,context FROM approvals "
                "WHERE org_id=%s AND run_id=%s AND status='pending'", (ORG, run_id)).fetchall()
            assert request_by == REQUESTER and context["workflow_id"] == workflow_id
            assert context["parameters"][APPROVAL_SCOPE_KEY] == params[APPROVAL_SCOPE_KEY]
            (notice_id, created_at, recipient, url, read), = db.execute(
                "SELECT id,created_at,user_id::text,url,is_read FROM notifications "
                "WHERE type='approval_needed' AND org_id=%s AND entity_id=%s AND user_id=%s", (ORG, run_id, REQUESTER)).fetchall()
            # Whoever else may decide is told as well, once, however often admission was interrupted.
            assert db.execute("SELECT user_id::text,entity_id::text,url FROM notifications WHERE user_id<>%s", (REQUESTER,)).fetchall() == [
                (REVIEWER, run_id, f"/approvals?id={run_id}")]
            assert (recipient, url, read) == (REQUESTER, f"/approvals?id={run_id}", restart == "link")
            if restart in {"approval", "link"}:
                assert (approval_id, requested_at) == saved_approval
                if restart == "link":
                    assert notices == [(notice_id, created_at)]
            identities = read_creation(db, run_id, workflow_id, legacy=restart == "legacy_first", metered=metered)
            if restart == "overage_ack":
                assert tuple(identities[:2]) == saved_pair
            if restart in {"usage", "audit"}:
                assert before_usage == [(identities[0],)]
                if restart == "audit":
                    assert before_events == [(identities[1],)]
            if not restart or mixed or restart == "allowance_hold":
                assert response.json()["run_id"] == run_id
            elif reserved:
                assert run_id == pinned
                steps = db.execute("SELECT id FROM workflow_steps ORDER BY step_index").fetchall()
                assert len(steps) == len(snapshot["steps"])
                if has_run:
                    assert steps[:len(prefix)] == prefix and params == sealed
        assert params["_core_objective_environment"] == ENV_ID and params["play"]["objective_id"] == objective["id"]
        bound_config = snapshot["steps"][0]["config"]
        assert bound_config["connector_id"] == CONNECTOR and bound_config["param_sources"]["ticket_id"] == "42"
        assert "TICKET_ID" not in params
        assert db.execute("SELECT to_jsonb(workflow_run_ids) FROM play_runs").fetchall() == [([run_id],)]
        if interrupt:
            # Historical nullable rows must remain non-retryable when projected.
            assert db.execute("UPDATE workflow_steps SET is_retryable=NULL WHERE run_id=%s AND step_id=%s",
                              (run_id, "sla-approved-status-update")).rowcount == 1

        async def analysis(*args, **kwargs):
            return {"source_output": {"answer": json.dumps({"status": proposed_status}, separators=(",", ":")),
                                      "summary": "analysis", "tool_calls": []},
                    "summary": "analysis"}

        monkeypatch.setattr(handlers, "execute_agent_step_with_handoff", analysis)
        approve = f"/api/workflows/runs/{run_id}/approve"
        resume = f"/api/workflows/runs/{run_id}/resume"
        assert http.post(approve, json={}, headers=auth(REQUESTER)).status_code == 403
        assert not calls
        started = http.post(approve, json={}, headers=auth(REVIEWER))
        assert started.status_code == 200, started.text
        if triggered:
            assert db.execute("SELECT id,status,reviewed_by FROM approvals").fetchall() == [
                (approval_id, "approved", REVIEWER)]
            assert http.get(queue, headers=auth(REVIEWER)).json()["items"] == []
        pending, = [s for s in started.json()["steps"] if s["step_id"] == "sla-approved-status-update"]
        assert pending["status"] == "pending" and pending["is_retryable"] is False

        def parameters_now():
            return db.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (run_id,)).fetchone()[0]

        def receipts():
            return db.execute("SELECT status, connector_id::text, invoke_action, dispatch_committed_at IS NOT NULL "
                              "FROM write_invoke_idempotency WHERE org_id=%s AND authority_run_id=%s",
                              (ORG, run_id)).fetchall()

        assert not receipts() and write not in calls
        assert calls == [ticket_read, history], (
            calls, [(step["step_id"], step["status"], step.get("error_code"))
                    for step in started.json()["steps"] if step["status"] == "failed"])
        assert started.json()["status"] == "awaiting_approval", started.text
        graph = parameters_now()["_graph_execution"]
        shown, = graph["approval_context"]["proposed_writes"]
        assert shown["arguments"] == {"ticket_id": "42", "status": proposed_status, "connector_id": CONNECTOR}
        # Only the scoped reviewer fixture compiles the concrete write before
        # approval. The ordinary installed Play still presents the capability.
        assert shown["invoke_action"] == (write if review_probe else "capability.support.ticket.update")
        if review_probe:
            assert shown["invoke_action"] == review_probe.targets[0].action_key
        assert http.post(resume, json={"decision": "approved"}, headers=auth(REQUESTER)).status_code == 403
        client.interrupt = interrupt
        if interrupt:
            with pytest.raises(RuntimeError, match="Canonical workflow terminal persistence failed"):
                http.post(resume, json={"decision": "approved"}, headers=auth(REVIEWER))
            assert not client.interrupt
        else:
            result = http.post(resume, json={"decision": "approved"}, headers=auth(REVIEWER))
            assert result.status_code == 200 and result.json()["status"] == "completed", result.text
        if review_probe:
            review_probe.written(db, run_id)
        preflight = [ticket_read] if desk and desk.bound else []
        assert calls == [ticket_read, history, *preflight, write, ticket_read], calls
        assert receipts() == [("completed", CONNECTOR, write, True)]
        approved, = parameters_now()[APPROVAL_SCOPE_KEY][GATE_SEALS_KEY]
        assert approved["arguments"] == shown["arguments"]
        assert approved["invoke_action"] == shown["invoke_action"]
        assert approved["fingerprint"] == shown["fingerprint"]
        assert http.post(resume, json={"decision": "approved"}, headers=auth(REVIEWER)).status_code == 400
        assert db.execute("SELECT status FROM workflow_runs").fetchall() == [("completed",)]
        assert parameters_now()["terminal_outcome_version"] == 2
        assert parameters_now()["outcome_finalized"] is (not interrupt), parameters_now()["outcome_fanout"]
        if interrupt:
            assert db.execute("SELECT count(*) FROM intelligence_outcome_events").fetchone() == (0,)

            child = subprocess.run([
                sys.executable, "-c",
                "import sys; from tests.db.test_installed_sla_rescue_pg import crash_on_repair; "
                "crash_on_repair(*sys.argv[1:])", str(pg.host), str(pg.port), *([] if triggered else [ORG, run_id]),
            ], timeout=90, check=False)
            assert child.returncode == 73
            after_crash = parameters_now()["outcome_fanout"]
            assert after_crash["run_persisted"] is True and after_crash["complete"] is False

        with psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as fresh:
            fresh.execute("SET request.jwt.claim.role='service_role'")
            restored = InstalledClient(fresh, pg)
            if triggered:
                with monkeypatch.context() as patch:
                    scans = asyncio.run(scheduled_pickup(patch, restored))
                assert scans == [[], [run_id], []], (scans, parameters_now()["outcome_fanout"])
                assert send(key).json()["status"] == "duplicate"
                if after_recovery is not None:
                    after_recovery(restored, run_id)
                # Even a second authorized signer cannot replay the same provider event
                # as another actor with a separate Objective slot.
                rebound = configure(actor=REVIEWER).json()["secret"]
                assert send(rebound).status_code == 409
                assert fresh.execute("SELECT count(*) FROM play_runs").fetchone() == (1,)
                assert fresh.execute("SELECT org_id::text,provider,event_id FROM webhook_event_receipts").fetchall() == [
                    (ORG, "webhook", f"threshold-1:{workflow_id}")]
            else:
                assert recover_outcome_receipt(restored, org_id=OTHER_ORG, run_id=run_id) == "skipped"
                for _ in range(2):
                    assert recover_outcome_receipt(restored, org_id=ORG, run_id=run_id) == "complete", parameters_now()["outcome_fanout"]
            assert parameters_now()["outcome_finalized"] is True
            assert fresh.execute("SELECT count(*) FROM fixture_delivery WHERE run_id=%s", (run_id,)).fetchone() == (3,)
            (receipt_id, source), = fresh.execute("""
                SELECT id::text, original_args->'_approved_measurement_source' FROM write_invoke_idempotency
                WHERE authority_run_id=%s AND dispatch_claim_generation=claim_generation""", (run_id,)).fetchall()
            if desk:
                assert read_creation(fresh, run_id, workflow_id, legacy=False, metered=False) == identities
                if desk.bound:
                    assert {k: v for k, v in source.items() if k != "observed_before"} == desk.source
                    desk.check_bound(restored, run_id, receipt_id, http, auth(REQUESTER), calls, settings)
                else:
                    assert source is None
                    desk.check_unbound(restored, run_id, receipt_id, http, auth(REQUESTER), calls, settings)
                return
            assert source == {"connector_id": CONNECTOR, "environment": ENVIRONMENT,
                              "account": ACCOUNT, "record_id": "42"}

            def events(state):
                return [r[0] for r in fresh.execute("SELECT to_jsonb(e.*) FROM intelligence_outcome_events e "
                                                   "WHERE metadata->>'verification_state'=%s", (state,)).fetchall()]

            action, = events("ACTIONED")
            assert action["workflow_run_id"] == run_id
            assert action["metadata"]["objective_credit_basis"] == "durable_receipt"
            receipt = action["metadata"]["governed_receipt"]
            assert receipt["receiptId"] == receipt_id and receipt["source"] == source, receipt

            # Isolate the receipt gate: same vendor and ticket, different
            # approval connector. The persisted run and receipt stay intact.
            saved = parameters_now()
            candidate = [{"record_id": "42", "record_type": "ticket", "system": VENDOR}]

            def receipt_for(parameters):
                return objective_receipt_metadata(
                    restored, ORG, run_id, WRITE, candidate, snapshot, parameters)["governed_receipt"]

            assert receipt_for(saved)["source"] == source
            changed = deepcopy(saved)
            changed[APPROVAL_SCOPE_KEY][GATE_SEALS_KEY][0]["arguments"]["connector_id"] = SECOND
            assert "source" not in receipt_for(changed)
            assert receipt_for(parameters_now())["source"] == source

            def credit():
                return composer.objective_progress(restored, ORG, objective["id"])["attributedToObjective"]

            assert not credit() and not events("VERIFIED SUCCESS")
            now = datetime.now(UTC) + timedelta(hours=3)
            scheduled = getattr(review_probe, "scheduled_measurement", False)
            if not scheduled:
                reader = measurement.tool_reader(restored, ORG, settings=settings, environment_name=ENVIRONMENT,
                                                 connector_id=CONNECTOR)

            def measure():
                if scheduled:
                    # The worker must recover the row, original workspace and
                    # connector itself. Do not inject a reader or an event.
                    tick = measurement.measure_pending_play_results(restored, org_id=ORG, settings=settings, now=now)
                    assert not tick["measurement_scan_failed"] and tick["scanned"] == 1
                    assert tick["errors"] == tick["learning_pending"] == 0
                    assert tick["failed"] == tick["assisted"] == tick["inconclusive"] == 0
                    delivery = tick["learning_delivery"]
                    assert not delivery["errors"] and delivery["complete"] == delivery["scanned"]
                    return tick
                return measurement.measure_actioned_row(restored, ORG, action, reader=reader, now=now).as_dict()

            # A status write alone is not proof of timely resolution.
            before = len(calls)
            pending = measure()
            assert pending["verified"] == 0 and calls[before:] == [READ] and not credit(), pending
            fresh.execute("UPDATE fixture_source SET resolved_at=due_by-interval '1 minute' "
                          "WHERE connector=%s AND ticket='42'", (CONNECTOR,))
            # The expected receipt stays fixed. A read observing the same
            # ticket on another provider account cannot supply credit.
            fresh.execute("UPDATE fixture_source SET account='second' WHERE connector=%s AND ticket='42'", (CONNECTOR,))
            before = len(calls)
            mismatch = measure()
            assert mismatch["verified"] == 0 and calls[before:] == [READ] and not credit(), mismatch
            fresh.execute("UPDATE fixture_source SET account=%s WHERE connector=%s AND ticket='42'", (ACCOUNT, CONNECTOR))
            before = len(calls)
            measured = measure()
            assert measured["verified"] == 1 and calls[before:] == [READ], measured
            assert credit().get(METRIC) == 1.0, credit()
            verified, = events("VERIFIED SUCCESS")
            before = len(calls)
            replay = measure()
            assert replay["verified"] == 0 and events("VERIFIED SUCCESS") == [verified]
            if scheduled:
                assert pending["pending"] == mismatch["pending"] == 1
                assert measured["learning_delivery"]["complete"] == replay["learning_delivery"]["complete"] == 1
                assert len(calls) == before
                assert verified["metadata"]["measurement_source"] == source
                assert verified["metadata"]["verified_from_actioned_outcome_id"] == action["id"]
            assert events("ACTIONED") == [action] and credit()[METRIC] == 1.0
            if review_probe:
                review_probe.measured(restored, action, verified, receipt_id, http, auth(REQUESTER), settings)
            assert calls.count(WRITE) == 1 and len(receipts()) == 1
            if triggered:
                assert read_creation(fresh, run_id, workflow_id, legacy=restart == "legacy_first",
                                     metered=metered) == identities
                assert fresh.execute("SELECT id,status,reviewed_by FROM approvals").fetchall() == [
                    (approval_id, "approved", REVIEWER)]
                assert fresh.execute("SELECT id FROM notifications WHERE type='approval_needed' AND user_id=%s", (REQUESTER,)).fetchall() == [
                    (notice_id,)]
                # Asked twice, to start and at the stop inside the run, and each decision settled its own notice on every device.
                assert sorted(fresh.execute("SELECT user_id::text,url,is_read FROM notifications WHERE type='approval_needed'").fetchall()) == sorted([
                    (REQUESTER, f"/approvals?id={run_id}", True), (REVIEWER, f"/approvals?id={run_id}", True), (REVIEWER, f"/runs/{run_id}", True)])
            assert fresh.execute("SELECT connector::text,ticket,state,writes FROM fixture_source WHERE writes<>0 "
                                 "OR state<>'open'").fetchall() == [(CONNECTOR, "42", "resolved", 1)]
            assert fresh.execute("SELECT count(*) FROM intelligence_outcome_events WHERE org_id<>%s", (ORG,)).fetchone() == (0,)
