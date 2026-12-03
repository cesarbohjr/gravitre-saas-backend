"""Core finalizer and real outbox using mixed persisted workflow steps."""
from datetime import datetime, timezone

import pytest

from app import config
from app.services import core_partial_play_outcome as partial
from app.services import domain_events, execution_outcome as outcome
from app.workflows import repository
from tests.db.pg_harness import requires_pg
from tests.db.test_domain_event_outbox_pg import ORG, _PsqlRpcClient
from tests.master_qa.canonical_pg_repository import PgRepositoryClient, canonical_pg_cluster
from tests.master_qa.test_canonical_repository_persistence_pg import _core_effect_tables

pytestmark = requires_pg
WORKFLOW = "22222222-2222-4222-8222-222222222222"
VERSION = "33333333-3333-4333-8333-333333333333"
TOOL = "hubspot.contacts.create"
ORIGINAL_ENV = "ad222222-2222-4222-8222-222222222222"
OTHER_ENV = "ad333333-3333-4333-8333-333333333333"
OTHER_ORG = "ad444444-4444-4444-8444-444444444444"


def _snapshot(resource, *, observed=None, read="hubspot.contacts.get", verified=True):
    return {
        "invoke_action": TOOL, "id": resource, "success": True, "outcome_effect": "created",
        "outcome_verified": verified,
        "verification": {
            "action": TOOL, "read_action": read, "resource_id": observed or resource,
            "verified": verified, "verified_at": "2026-12-01T00:00:00Z",
        },
    }


def _run(pg):
    client = PgRepositoryClient(pg)
    pg.psql(f"INSERT INTO public.workflows (id,org_id,name) VALUES ('{WORKFLOW}','{ORG}','Mixed Play')")
    created = repository.create_execute_run(
        client, ORG, WORKFLOW, None, {"steps": []},
        {"play": {"key": "customer-rescue", "execution_authority": "canonical_workflow_runtime"}},
        "mixed-run", "running", "approved", 0, [], workflow_version_id=VERSION, environment_name="sandbox",
    )
    run = created["id"]
    step_ids = {}
    for i, (key, status, snapshot) in enumerate([
        ("first", "completed", _snapshot("same-contact")),
        ("second", "completed", _snapshot("same-contact")),
        ("unverified", "completed", _snapshot("unverified", verified=False)),
        ("failed", "failed", _snapshot("failed-step")),
        ("mismatch", "completed", _snapshot("provider-one", observed="provider-two")),
        ("not-independent", "completed", _snapshot("self", read=TOOL)),
        ("unregistered-read", "completed", _snapshot("wrong-method", read="hubspot.contacts.find")),
        ("noop", "completed", {**_snapshot("unchanged"), "outcome_effect": "noop"}),
    ]):
        step = repository.create_step(client, run, ORG, key, i, "Same UI label", "invoke_tool")
        repository.update_step(client, step["id"], status, output_snapshot=snapshot,
                               completed_at=datetime.now(timezone.utc).isoformat())
        step_ids[key] = step["id"]
    return run, step_ids


def _finalize(client, run):
    return outcome.finalize_execution_outcome(
        client, org_id=ORG, run_id=run, workflow_id=WORKFLOW, status="partial_success", source="api",
        # Projection-only payload is not an authority, even if it claims success.
        metadata={partial.MODE_KEY: partial.MODE, "connector_output_refs": [
            {"invoke_action": TOOL, "entity_id": "untrusted-reference", "success": True}
        ]},
    )


def _actioned(client, run):
    return (client.table("intelligence_outcome_events").select("*")
            .eq("workflow_run_id", run).eq("org_id", ORG)
            .eq("outcome_event", "play_business_result").execute().data or [])


@pytest.fixture
def isolated(monkeypatch):
    with canonical_pg_cluster() as pg:
        _core_effect_tables(pg)
        pg.psql(
            "CREATE TABLE public.environments (id uuid PRIMARY KEY, org_id uuid NOT NULL "
            "REFERENCES public.organizations(id), name text NOT NULL, is_active boolean NOT NULL DEFAULT true,"
            "UNIQUE(org_id,name)); "
            "ALTER TABLE public.workflow_runs ADD COLUMN environment_id uuid "
            "REFERENCES public.environments(id) ON DELETE SET NULL; "
            f"INSERT INTO public.environments VALUES ('{ORIGINAL_ENV}','{ORG}','sandbox',true);"
        )
        pg.psql("ALTER TABLE public.intelligence_outcome_events ADD COLUMN agent_id uuid, "
                "ADD COLUMN connector_id uuid, ADD COLUMN confidence_score numeric, "
                "ADD COLUMN before_value numeric, ADD COLUMN after_value numeric")
        monkeypatch.setattr(outcome, "_record_learning", lambda *_: "workflow_partial_success")
        yield pg


def test_partial_outcome_relay_recovers_after_first_durable_step(isolated, monkeypatch):
    pg = isolated
    settings = config.Settings(app_env="test", core_partial_play_step_outcomes_enabled=True)
    monkeypatch.setattr(config, "get_settings", lambda: settings)
    run, steps = _run(pg)
    assert pg.value("SELECT environment_id FROM public.workflow_runs") == ORIGINAL_ENV
    real = PgRepositoryClient(pg)

    class InterruptedRecorder(PgRepositoryClient):
        def table(self, name):
            adapter = super().table(name)
            if name == "intelligence_outcome_events":
                original = adapter.insert

                def insert(row):
                    if (row.get("metadata") or {}).get("core_workflow_step_row_id") == steps["second"]:
                        raise RuntimeError("synthetic outage after first durable step")
                    return original(row)
                adapter.insert = insert
            return adapter

    first = _finalize(InterruptedRecorder(pg), run)
    assert first.status == "partial_success" and not first.fanout["play_actioned_recorded"]
    (persisted,) = _actioned(real, run)
    assert persisted["metadata"]["core_workflow_step_row_id"] == steps["first"]
    assert pg.value("SELECT status FROM public.domain_event_outbox") == "pending"
    assert pg.value("SELECT parameters->>'outcome_finalized' FROM public.workflow_runs") == "true"

    class RelayClient(PgRepositoryClient):
        def rpc(self, name, params):
            return _PsqlRpcClient(pg).rpc(name, params)

    domain_events.reset_domain_event_handlers_for_tests()
    try:
        assert partial.register_partial_outcome_recovery(settings)
        assert partial.register_partial_outcome_recovery(settings)
        relay = domain_events.DomainEventRelay(RelayClient(pg), worker_id="partial-core-recovery")
        delivery = relay.run_once()
        assert (delivery.claimed, delivery.delivered, delivery.errors) == (1, 1, [])
        assert relay.run_once().claimed == 0
    finally:
        domain_events.reset_domain_event_handlers_for_tests()
    retry = _finalize(PgRepositoryClient(pg), run)
    assert retry.fanout["idempotent_skip"] and retry.fanout["play_actioned_recorded"]
    rows = _actioned(real, run)
    assert len(rows) == 2 and {r["entity_id"] for r in rows} == {"same-contact"}
    assert {r["metadata"]["core_workflow_step_row_id"] for r in rows} == {steps["first"], steps["second"]}
    assert persisted in rows
    for r in rows:
        meta = r["metadata"]
        assert meta["verification_state"] == "ACTIONED" and meta["verified"] is False
        assert meta["core_run_environment_id"] == ORIGINAL_ENV
        assert meta["source_record_candidates"] == [] and "nexus_core_receipt_id" not in meta


@pytest.mark.parametrize("opts", [
    {},
    {"app_env": "production", "core_partial_play_step_outcomes_enabled": True},
    {"core_partial_play_step_outcomes_enabled": True, "nexus_durable_core_handoff_enabled": True},
])
def test_historical_default_and_disallowed_cohorts_keep_legacy_behavior(isolated, monkeypatch, opts):
    pg = isolated
    settings = config.Settings(app_env="test").model_copy(update=opts)
    monkeypatch.setattr(config, "get_settings", lambda: settings)
    assert not partial.register_partial_outcome_recovery(settings)
    run, _ = _run(pg)
    real = PgRepositoryClient(pg)
    assert _finalize(real, run).fanout["play_actioned_recorded"]
    (row,) = _actioned(real, run)
    assert row["entity_id"] == "untrusted-reference"  # existing legacy behavior unchanged
    assert "core_workflow_step_row_id" not in row["metadata"]
    settings = config.Settings(app_env="test", core_partial_play_step_outcomes_enabled=True)
    assert _finalize(real, run).fanout["idempotent_skip"]
    assert _actioned(real, run) == [row]


@pytest.mark.parametrize("change", ["recreated", "renamed", "inactive", "foreign-tenant"])
def test_recovery_never_rebinds_original_environment(isolated, monkeypatch, change):
    pg = isolated
    settings = config.Settings(app_env="test", core_partial_play_step_outcomes_enabled=True)
    monkeypatch.setattr(config, "get_settings", lambda: settings)
    run, _ = _run(pg)
    real = PgRepositoryClient(pg)
    assert pg.value("SELECT environment_id FROM public.workflow_runs") == ORIGINAL_ENV

    class UnavailableWriter(PgRepositoryClient):
        def table(self, name):
            if name == "intelligence_outcome_events":
                raise RuntimeError("synthetic outcome storage interruption")
            return super().table(name)

    assert not _finalize(UnavailableWriter(pg), run).fanout["play_actioned_recorded"]
    assert _actioned(real, run) == []
    if change == "recreated":
        pg.psql(f"DELETE FROM public.environments WHERE id='{ORIGINAL_ENV}'; "
                f"INSERT INTO public.environments VALUES ('{OTHER_ENV}','{ORG}','sandbox',true);")
        assert pg.value("SELECT environment_id IS NULL FROM public.workflow_runs") == "t"
    elif change == "renamed":
        pg.psql(f"UPDATE public.environments SET name='other' WHERE id='{ORIGINAL_ENV}'; "
                f"INSERT INTO public.environments VALUES ('{OTHER_ENV}','{ORG}','sandbox',true);")
    elif change == "inactive":
        pg.psql(f"UPDATE public.environments SET is_active=false WHERE id='{ORIGINAL_ENV}'")
    else:
        pg.psql(f"INSERT INTO public.organizations VALUES ('{OTHER_ORG}'); "
                f"UPDATE public.environments SET org_id='{OTHER_ORG}' WHERE id='{ORIGINAL_ENV}'; "
                f"INSERT INTO public.environments VALUES ('{OTHER_ENV}','{ORG}','sandbox',true);")

    class RelayClient(PgRepositoryClient):
        def rpc(self, name, params):
            return _PsqlRpcClient(pg).rpc(name, params)

    domain_events.reset_domain_event_handlers_for_tests()
    try:
        assert partial.register_partial_outcome_recovery(settings)
        relay = domain_events.DomainEventRelay(RelayClient(pg), worker_id="partial-core-mismatch")
        delivery = relay.run_once()
        assert (delivery.claimed, delivery.delivered, delivery.retried) == (1, 0, 1)
        assert any("original active environment" in error for error in delivery.errors)
    finally:
        domain_events.reset_domain_event_handlers_for_tests()
    assert pg.value("SELECT status FROM public.domain_event_outbox") == "pending"
    retry = _finalize(real, run)
    assert retry.fanout["idempotent_skip"] and not retry.fanout["play_actioned_recorded"]
    assert _actioned(real, run) == []
