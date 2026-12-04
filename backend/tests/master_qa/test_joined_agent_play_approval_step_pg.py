"""P27-02/03 joined offline journey through actual routing and step handler.

Real: AgentSelector.select (separate observation), governed opportunity handoff,
Play run router preflight/dispatch, approval route,
execute_workflow_steps registered invoke_tool handler, Canvas authorization
and dispatch, sealed read gate, SQL workflow status trigger, outbox relay and
idempotent durable consumer.

Adapted: upstream opportunity evidence discovery, local tenant connector query,
deterministic version/policy/billing,
outbound vendor transport, verification read transport and optional delivery channels. Canonical terminal
proof/receipt persistence and core audit/inbox/learning writers execute unchanged.
Canonical repository methods and legacy/contract run, step and approval
tables are real, backed by disposable PostgreSQL via a SQL transport adapter.
This is NOT an unmodified production API/worker, process crash or external
provider readback certification.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import UUID

import pytest
from fastapi import HTTPException

from tests.db.pg_harness import MIGRATIONS, requires_pg
from tests.db.test_domain_event_outbox_pg import ORG, _PsqlRpcClient
from tests.master_qa.canonical_pg_repository import (
    PgRepositoryClient, canonical_pg_cluster,
)

@pytest.fixture
def pg():
    with canonical_pg_cluster() as database:
        yield database

pytestmark = requires_pg

@pytest.mark.asyncio
@pytest.mark.parametrize("decision,agent_handoff", [
    (decision, False) for decision in (
        "approve", "approve_reserved", "approve_reserved_voice", "approve_reserved_pcm_play", "pin_reserved_pcm_play", "consume_reserved_pcm_play", "reject_reserved_without_policy", "approve_write", "reject", "forbidden_approver", "foreign_tenant",
        "cancel_before_dispatch", "cancel_write_before_dispatch",
        "revoke_before_dispatch", "cancel_during_finalize", "terminal_persistence_failure",
    )
] + [(decision, True) for decision in (
    "approve_write", "cancel_write_before_dispatch", "revoke_before_dispatch", "foreign_tenant",
)])
async def test_agent_play_approval_real_step_to_durable_consumer(pg, monkeypatch, tmp_path, request, decision, agent_handoff):
    from app.services import agent_selector, domain_events, tool_service, work_loop_links
    from app.routers import plays, workflows
    from app.workflows.registry import StepContext
    from app.workflows import execute, handlers, repository
    from app.services.tool_types import NormalizedResult
    from app.services.connector_resource_resolver import ResourceResolution

    reserved = decision in {"approve_reserved", "approve_reserved_voice", "approve_reserved_pcm_play", "pin_reserved_pcm_play", "consume_reserved_pcm_play", "reject_reserved_without_policy"}
    workflow_id = "22222222-2222-4222-8222-222222222222"
    # Start from the actual goal-to-canvas compiler, not a hand-written
    # workflow definition. The established approval/runtime and canonical
    # PostgreSQL repository remain the only execution authorities.
    from app.workflows.sales_growth_recipe import (
        compile_sales_growth_goal, verified_sales_observations,
    )
    from app.workflows.graph_model import build_execution_graph, validate_execution_graph
    compiled = compile_sales_growth_goal(
        goal="I need to increase sales",
        recognized_objective="increase_sales",
        connected_integrations=["hubspot"],
        action_entries=[SimpleNamespace(
            connector_id="hubspot", action_key="hubspot.contacts.search",
            display_name="Inspect CRM leads", kind="read",
            chat_executable=True, invoke_tool_handler="hubspot.contacts.search",
            implementation_status="executable",
        )],
    )
    validate_execution_graph(build_execution_graph(
        compiled.graph["nodes"], compiled.graph["edges"],
    ))
    assert compiled.capabilities == ("hubspot.contacts.search",)
    assert compiled.status == "READ_DIAGNOSTIC_READY"
    assert compiled.observation_status == "NOT_RUN"
    definition = compiled.workflow_definition
    revoked_before_dispatch = decision == "revoke_before_dispatch"
    cancel_write_before_dispatch = decision == "cancel_write_before_dispatch"
    voice_joined = decision in {"approve_reserved_pcm_play", "pin_reserved_pcm_play", "consume_reserved_pcm_play"}
    voice_consume = decision == "consume_reserved_pcm_play"
    voice_lineage = decision == "pin_reserved_pcm_play" or voice_consume
    reviewer_id = "66666666-6666-4666-8666-666666666666" if voice_joined else "44444444-4444-4444-8444-444444444444"
    approve_write = decision == "approve_write" or voice_joined
    governed_write = revoked_before_dispatch or cancel_write_before_dispatch or approve_write
    if governed_write:
        # Persist the write in the saved Canvas version so the approval
        # covers the action that would have reached the provider.
        step = definition["steps"][0]
        config = {
            "action": "hubspot.contacts.create",
            "connector_id": "local-conn",
            "params": {
                "email": "fixture@example.invalid",
                "properties": {"email": "fixture@example.invalid"},
                "portal_id": "99887",
            },
        }
        definition = {**definition, "steps": [{**step, "config": config}]}
    settings = SimpleNamespace(
        disable_execute=False, disable_connectors=False,
        write_authority_mode="enforce",
        connector_secrets_encryption_key="k" * 32,
        policy_allowed_envs="synthetic",
        policy_max_steps=10, policy_max_runtime_seconds=60,
        nexus_durable_core_handoff_enabled=approve_write and agent_handoff,
        domain_adaptive_learning_enabled=False,
    )
    client = PgRepositoryClient(pg)
    if reserved:
        from uuid import uuid4

        settings.app_env = "test"
        settings.disable_connectors = True
        reserved_env = str(uuid4())
        pg.psql("CREATE TABLE public.environments(id uuid PRIMARY KEY, org_id uuid NOT NULL, name text NOT NULL,"
                " is_active boolean NOT NULL); ALTER TABLE public.workflow_runs ADD COLUMN environment_id uuid "
                "REFERENCES public.environments(id) ON DELETE SET NULL;")
        client.table("environments").insert({
            "id": reserved_env, "org_id": ORG, "name": "synthetic", "is_active": True,
        }).execute()
    captured_write = set()
    if (approve_write and agent_handoff) or voice_consume:
        # Observe the real step-scoped key. No execution or authorization
        # is replaced, and no key is reconstructed from an entity ID.
        from app.services import write_invoke_idempotency as write_ids
        original_key = write_ids.build_write_idempotency_key

        def capture_key(ctx, action, params):
            key, logical_id = original_key(ctx, action, params)
            if action == "hubspot.contacts.create" and ctx.run_id and ctx.step_id:
                if not captured_write:
                    from tests.master_qa.core_nexus_receipt_proof import restart_workers_stage
                    restart_workers_stage(pg, ctx, action, key)
                    from tests.master_qa.nexus_recorder_owner_proof import pin_fixture_recorder_before_dispatch
                    pin_fixture_recorder_before_dispatch(pg, ctx, key)
                captured_write.add((str(ctx.step_id), key))
            return key, logical_id

        monkeypatch.setattr(write_ids, "build_write_idempotency_key", capture_key)
    if approve_write:
        from tests.db.test_autonomous_full_dispatcher_pg import PgClient
        from tests.db.write_recovery_context_fixture import AUTH_ROLE_SQL, CONTEXT_SQL

        pg.psql(AUTH_ROLE_SQL)
        for migration in (
            "20261016032018_write_invoke_idempotency.sql",
            "20261016032029_write_invoke_idempotency_grants.sql",
            "20261102095000_autonomous_atomic_write_claim.sql",
        ):
            pg.psql((MIGRATIONS / migration).read_text())
        pg.psql(CONTEXT_SQL)
        pg.psql((MIGRATIONS / "20261128150000_run_write_dispatch_commit.sql").read_text())
        pg.psql((MIGRATIONS / "20261203003051_core_governed_decision_link.sql").read_text())
        ledger = PgClient(pg.host, pg.port)
        repository_rpc = client.rpc
        ledger_rpcs = {
            "claim_approved_autonomous_write", "bind_write_recovery_context",
            "finalize_write_invoke_idempotency", "commit_run_write_dispatch",
        }

        def rpc(name, params):
            if name not in ledger_rpcs:
                return repository_rpc(name, params)
            if name == "commit_run_write_dispatch" and original_decision is not None:
                from tests.master_qa.core_nexus_receipt_proof import (
                    verify_recreated_environment_cannot_commit_dispatch,
                )
                verify_recreated_environment_cannot_commit_dispatch(pg, original_decision, params)
            return ledger.rpc(name, params)

        monkeypatch.setattr(client, "rpc", rpc)
    original_decision = None
    if approve_write and agent_handoff:
        from tests.master_qa.core_nexus_receipt_proof import plan_original_decision

        # Produce the original decision before the Play and approval exist.
        original_decision = await plan_original_decision(pg, monkeypatch, ORG)
        pg.psql((MIGRATIONS / "20261203005517_nexus_durable_core_handoff.sql").read_text())
    from tests.master_qa.test_canonical_repository_persistence_pg import (
        _core_effect_tables, _disable_optional_delivery,
    )
    _core_effect_tables(pg)
    if original_decision is not None:
        from tests.master_qa.nexus_joined_evidence_schema import install_nexus_joined_evidence_schema
        install_nexus_joined_evidence_schema(pg)
        from tests.master_qa.nexus_recorder_owner_proof import FIXTURE as RECORDER_OWNER_FIXTURE
        pg.psql(RECORDER_OWNER_FIXTURE.read_text())
    if voice_lineage:
        from tests.master_qa.core_nexus_receipt_proof import plan_original_decision
        from tests.master_qa.nexus_joined_evidence_schema import install_nexus_joined_evidence_schema

        voice_choice = await plan_original_decision(pg, monkeypatch, ORG, existing_environment_id=reserved_env)
        pg.psql((MIGRATIONS / "20261203005517_nexus_durable_core_handoff.sql").read_text())
        install_nexus_joined_evidence_schema(pg)
        if voice_consume:
            from tests.master_qa.nexus_recorder_owner_proof import FIXTURE as RECORDER_OWNER_FIXTURE
            pg.psql(RECORDER_OWNER_FIXTURE.read_text())
    _disable_optional_delivery(monkeypatch)
    pg.psql("ALTER TABLE public.audit_logs ALTER COLUMN id SET DEFAULT gen_random_uuid();"
            "ALTER TABLE public.audit_events ALTER COLUMN id SET DEFAULT gen_random_uuid();")
    pg.psql("CREATE TABLE public.agent_jobs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), "
            "org_id uuid NOT NULL, created_by text, environment text, kind text, session_id text, "
            "payload jsonb, status text, max_attempts integer, queued_at timestamptz, "
            "timeout_at timestamptz, retry_count integer, result jsonb, error text, "
            "finished_at timestamptz, updated_at timestamptz, started_at timestamptz, attempts integer DEFAULT 0, "
            "goal_id uuid, work_object_id uuid);")
    pg.psql((MIGRATIONS / "20260606200000_agent_execution_interrupts.sql").read_text())
    def connector_table(name):
        assert name == "connectors"
        class Query:
            def __init__(self): self.filters = []
            def select(self, *args): return self
            def eq(self, k, v): self.filters.append((k, v)); return self
            def execute(self):
                return SimpleNamespace(data=[{"provider": "hubspot", "org_id": ORG,
                    "status": "connected"}] if ("org_id", ORG) in self.filters else [])
        return Query()
    monkeypatch.setattr(agent_selector, "get_supabase_client", lambda _: SimpleNamespace(table=connector_table))
    monkeypatch.setattr("app.services.meta_learning_service.get_meta_learning_service",
                        lambda _: SimpleNamespace(is_enabled=lambda: False))
    selected = await agent_selector.AgentSelector(settings=settings).select(
        ORG, {"department": "sales", "intent": "sales_task",
              "requires_action": True, "agent_manifest_role": "qa"})
    assert selected["agent_manifest"]["role"] == "qa"
    assert selected["requires_swarm"]
    assert "hubspot" in await agent_selector.AgentSelector(settings=settings)._get_connected(ORG)

    run_id = None
    play_parameters = None
    baseline = {}
    def count_after_agent(table):
        return str(int(pg.value(f"SELECT count(*) FROM public.{table}")) - baseline.get(table, 0))
    monkeypatch.setattr(plays, "get_supabase_client", lambda _: client)
    monkeypatch.setattr(plays, "_load_installation", lambda *a, **kw:
                        {"id": "fixture-install", "operating_mode": "ACT WITH APPROVAL"})
    monkeypatch.setattr(work_loop_links, "resolve_run_links", lambda *a, **kw: (None, None))
    monkeypatch.setattr(plays, "connected_vendors", lambda *a, **kw: {"hubspot"})
    monkeypatch.setattr(plays, "resolve_play_readiness", lambda *a, **kw:
                        SimpleNamespace(act_with_approval_ready=True))
    monkeypatch.setattr(plays, "_observed_signals", lambda *a, **kw: set())
    monkeypatch.setattr(plays, "list_play_workflow_bindings", lambda *a, **kw:
                        [{"workflowId": workflow_id}])
    monkeypatch.setattr(plays, "get_workflow_def", lambda *a, **kw: {"id": workflow_id})
    monkeypatch.setattr(plays, "resolve_policy", lambda *a, **kw: (1, ["admin"]))
    monkeypatch.setattr(plays, "write_audit_event", lambda *a, **kw: None)

    # Exercise production execute_workflow from Play dispatch. Policy, active
    # version, billing and notification side dependencies are deterministic;
    # repository creation/step insertion remain the original implementations.
    pg.psql(f"INSERT INTO public.workflows (id, org_id, name) "
            f"VALUES ('{workflow_id}', '{ORG}', 'Synthetic QA Play workflow')")
    monkeypatch.setattr(workflows, "get_supabase_client", lambda _: client)
    monkeypatch.setattr(workflows, "get_plan_for_org", lambda *a: {"features": {"approvals": True}})
    monkeypatch.setattr(workflows, "get_workflow_def", lambda *a: {"id": workflow_id})
    monkeypatch.setattr(workflows, "play_binding_for_workflow",
                        lambda *a, **kw: {"key": "customer-rescue", "version": "1"})
    monkeypatch.setattr(workflows, "get_active_workflow_version",
                        lambda *a: {"id": "33333333-3333-4333-8333-333333333333",
                                    "definition": definition})
    monkeypatch.setattr("app.workflows.definition_resolver.resolve_executable_definition",
                        lambda _client, _org, _workflow, definition, _env: definition)
    monkeypatch.setattr(workflows, "validate_definition", lambda value: value)
    monkeypatch.setattr(workflows, "validate_execute_steps", lambda value: None)
    monkeypatch.setattr(workflows, "enrich_vertical_workflow_parameters",
                        lambda _org, _workflow, parameters, _wf, **kw: parameters)
    monkeypatch.setattr(workflows, "resolve_policy", lambda *a: (1, ["admin"]))
    monkeypatch.setattr(workflows, "get_user_role", lambda *a: "admin")
    monkeypatch.setattr(workflows, "check_concurrency", lambda *a, **kw: None)
    monkeypatch.setattr(workflows, "evaluate_policy", lambda ctx:
                        SimpleNamespace(allowed=True, required_approvals=1,
                                        approver_roles=["admin"], approval_floor_applied=False))
    monkeypatch.setattr("app.services.org_approval_rules.required_approvals_for_definition",
                        lambda *a: 1)
    monkeypatch.setattr(workflows, "require_feature", lambda *a: None)
    monkeypatch.setattr(workflows, "_record_workflow_run_usage", lambda *a: None)
    monkeypatch.setattr(workflows, "write_audit_event", lambda *a, **kw: None)
    if not governed_write:
        monkeypatch.setattr("app.services.workflow_approval_scope.persist_run_approval_scope",
                            lambda *a, **kw: None)
    monkeypatch.setattr("app.services.approval_record_service.sync_workflow_pending_approval",
                        lambda *a, **kw: None)
    for event_name in ("emit_execute_created", "emit_execute_pending_approval"):
        monkeypatch.setattr(workflows, event_name, lambda *a, **kw: None)
    # Use actual repository functions without replacing their write logic.
    monkeypatch.setattr(workflows, "create_execute_run", repository.create_execute_run)
    monkeypatch.setattr(workflows, "create_step", repository.create_step)
    production_execute = workflows._execute_workflow if reserved else workflows.execute_workflow

    async def initial_execute(body, *, current_user, org_id, environment_name, settings, **kwargs):
        nonlocal run_id, play_parameters
        assert count_after_agent("workflow_runs") == "0"
        assert org_id == ORG and str(body.workflow_id) == workflow_id
        assert body.play_key == "customer-rescue"
        result = await production_execute(
            body, current_user=current_user, org_id=org_id,
            environment_name=environment_name, settings=settings, **kwargs)
        run_id = result["run_id"]
        play_parameters = repository.get_run_with_steps(client, ORG, run_id,
                                                         "synthetic")["parameters"]
        assert play_parameters["play"]["execution_authority"] == "canonical_workflow_runtime"
        return result

    # Thin inspection wrapper, not an execution stub.
    monkeypatch.setattr(workflows, "_execute_workflow" if reserved else "execute_workflow", initial_execute)
    # Exercise the real upstream governed opportunity handoff, not a
    # manually assembled Play request. Evidence discovery alone is adapted;
    # confirmation, candidate selection, dispatch and attribution are real.
    from app.routers import goals

    crm_id = "44444444-4444-4444-8444-444444444444"
    analytics_id = "55555555-5555-4555-8555-555555555555"
    opportunity_id = "fixture-opportunity"
    member = ({"user_id": "33333333-3333-4333-8333-333333333333"}, ORG, "admin")

    def preview(body, *, _user, org_id, environment_name, settings):
        assert org_id == ORG and environment_name == "synthetic"
        assert body.crm_run_id == crm_id and body.analytics_run_id == analytics_id
        return {
            "source_runs": {"crm": crm_id, "analytics": analytics_id},
            "opportunities": [{
                "id": opportunity_id, "status": "REVIEW_REQUIRED",
                "play_key": "customer-rescue", "installation_id": "fixture-install",
                "workflow_id": workflow_id,
            }],
        }

    monkeypatch.setattr(goals, "preview_cross_source_opportunities", preview)
    handoff_args = dict(crmRunId=crm_id, analyticsRunId=analytics_id,
                        opportunityId=opportunity_id)
    agent_lineage = None
    if agent_handoff:
        from app.operators import agent_jobs
        from app.operators.agent_intelligence import AgentResult
        pg.psql((MIGRATIONS / "20261125040000_agent_job_run_binding.sql").read_text())
        pg.psql((MIGRATIONS / "20261125050000_atomic_assignment_tracking_job.sql").read_text())
        monkeypatch.setattr(agent_jobs, "get_supabase_client", lambda _: client)
        # Deterministic advisory inference boundary, not a replacement for the
        # worker, job claim, atomic run creation, completion or Play dispatcher.
        advisory = AsyncMock(return_value=AgentResult(
            answer="Review the customer-rescue opportunity; human approval required for the Play.",
            summary="Review customer rescue", status="completed", react_status="completed",
            outcome={"status": "completed", "consequential": 0}))
        monkeypatch.setattr("app.operators.agent_intelligence.get_agent_intelligence",
                            lambda: SimpleNamespace(execute_task=advisory))
        monkeypatch.setattr("app.services.agent_activity_notifications.notify_agent_started", lambda *a, **kw: None)
        monkeypatch.setattr("app.services.approval_record_service.maybe_create_agent_job_approval", lambda *a: None)
        monkeypatch.setattr(agent_jobs, "_notify_swarm_job_finished", AsyncMock())
        requested = {"opportunity_id": opportunity_id,
                     "source_run_ids": {"crm": crm_id, "analytics": analytics_id},
                     "play_key": "customer-rescue", "installation_id": "fixture-install",
                     "workflow_id": workflow_id}
        job = agent_jobs.create_job(client, ORG, kind="operator_task", environment="synthetic",
            created_by=member[0]["user_id"], create_tracking_run=True,
            payload={"task": "Assess the customer-rescue opportunity",
                     "context": {"play_handoff": requested}})
        handoff_args["agentJobId"] = job["id"]
        async def submit_with(**overrides):
            return await goals.handoff_cross_source_opportunity(
                goals.GovernedOpportunityHandoffRequest(**{**handoff_args,
                    "confirmSubmitToPlay": True, **overrides}), member, "synthetic", settings)
        with pytest.raises(HTTPException) as pending:
            await submit_with()
        assert pending.value.status_code == 409
        assert pg.value("SELECT count(*) FROM public.play_runs") == "0"
        assert await agent_jobs._process_job_id(settings, job["id"])
        completed = agent_jobs.get_job(PgRepositoryClient(pg), ORG, job["id"])
        assert completed["status"] == "completed" and completed["attempts"] == 1
        assert completed["result"]["aiStatus"] == "ok"
        assert advisory.await_count == 1 and advisory.await_args.kwargs["run_id"] is None
        assert not await agent_jobs._process_job_id(settings, job["id"])
        tracking_id = completed["bound_run_id"]
        tracking = repository.get_run_with_steps(PgRepositoryClient(pg), ORG, tracking_id, "synthetic")
        assert tracking["status"] == "completed" and tracking["parameters"]["outcome_finalized"] is True
        agent_lineage = {"agent_job_id": job["id"], "agent_run_id": tracking_id, "authority": "advisory_only"}
        for overrides in ({"agentJobId": "99999999-9999-4999-8999-999999999999"}, {"agentJobId": "forged"}):
            with pytest.raises(HTTPException) as forged:
                await submit_with(**overrides)
            assert forged.value.status_code == 409
        # The real SQL trigger must reject identity mutation before it can
        # reach the handoff. Do not disable it to simulate a forged row.
        from psycopg.errors import RaiseException
        foreign_id = "99999999-9999-4999-8999-999999999999"
        for field, wrong in (("created_by", foreign_id), ("org_id", foreign_id),
                             ("environment", "other"), ("bound_run_id", None)):
            with pytest.raises(RaiseException, match="Persisted job run binding is immutable"):
                client.table("agent_jobs").update({field: wrong}).eq("id", job["id"]).execute()
            assert agent_jobs.get_job(PgRepositoryClient(pg), ORG, job["id"])[field] == completed[field]
        # Independently exercise the handoff resolver with genuine persisted
        # jobs belonging to another actor/environment or lacking a bound run.
        from app.operators.agent_run_binding import resolve_completed_agent_play_lineage
        for actor, env in ((foreign_id, "synthetic"), (member[0]["user_id"], "other")):
            with pytest.raises(ValueError, match="Agent handoff unavailable"):
                resolve_completed_agent_play_lineage(client, org_id=ORG, actor_id=actor,
                    environment=env, job_id=job["id"], **requested)
        unbound = agent_jobs.create_job(client, ORG, kind="operator_task",
            environment="synthetic", created_by=member[0]["user_id"],
            payload={"task": "Unbound assignment", "context": {"play_handoff": requested}})
        assert agent_jobs.claim_job_by_id(client, unbound["id"])
        agent_jobs.complete_job(client, unbound["id"], completed["result"])
        # Legacy completion may produce an outcome, but cannot retroactively
        # bind an unbound job to a trusted tracking identity.
        with pytest.raises(HTTPException) as forged:
            await submit_with(agentJobId=unbound["id"])
        assert forged.value.status_code == 409
        assert pg.value("SELECT count(*) FROM public.play_runs") == "0"
        pg.psql("CREATE TABLE public.qa_agent_source_effects (event_id bigint PRIMARY KEY, run_id uuid NOT NULL)")
        def agent_consumer(_client, event):
            assert event["org_id"] == ORG and event["aggregate_id"] == tracking_id
            pg.psql("INSERT INTO public.qa_agent_source_effects VALUES "
                    f"({int(event['id'])},'{tracking_id}') ON CONFLICT DO NOTHING")
        domain_events.reset_domain_event_handlers_for_tests()
        domain_events.register_domain_event_handler(domain_events.EVENT_EXECUTION_OUTCOME_FINALIZED,
                                                     "qa_agent_source_consumer", agent_consumer)
        try:
            relay = domain_events.DomainEventRelay(_PsqlRpcClient(pg), worker_id="qa-agent-source")
            assert relay.run_once().delivered == 1
            assert relay.run_once().claimed == 0
        finally:
            domain_events.reset_domain_event_handlers_for_tests()
        assert pg.value("SELECT count(*) FROM public.qa_agent_source_effects") == "1"
        baseline.update({table: int(pg.value(f"SELECT count(*) FROM public.{table}")) for table in
                         ("workflow_runs", "domain_event_outbox", "audit_logs", "audit_events",
                          "notifications", "intelligence_outcome_events")})
    with pytest.raises(HTTPException) as unconfirmed:
        await goals.handoff_cross_source_opportunity(
            goals.GovernedOpportunityHandoffRequest(**handoff_args),
            member, "synthetic", settings)
    assert unconfirmed.value.status_code == 409
    assert pg.value("SELECT count(*) FROM public.play_runs") == "0"
    assert count_after_agent("workflow_runs") == "0"

    # Complete and persist the original recommendation before the user submits
    # the Play. A model observation produced after the confirmed submission
    # would not prove which decision actually preceded this business action.
    unobserved_decision = original_decision
    cost_only = None
    if unobserved_decision is not None:
        from tests.master_qa.core_nexus_receipt_proof import confirm_original_offline_recommendation

        cost_only = await confirm_original_offline_recommendation(
            unobserved_decision, ORG, monkeypatch, pg, attest=False,
        )
        original_decision = await confirm_original_offline_recommendation(
            unobserved_decision, ORG, monkeypatch, pg,
        )
        observed_call_id = original_decision._observation.model_call_id
        observed_row, = client.table("model_calls").select("*").eq("id", observed_call_id).execute().data
        assert observed_row["nexus_decision_id"] == unobserved_decision.decision_id
        assert pg.value("SELECT count(*) FROM public.play_runs") == "0"
        assert count_after_agent("workflow_runs") == "0"
        assert pg.value("SELECT count(*) FROM public.core_governed_decision_links") == "0"

    web_evidence = os.environ.get("GRAVITRE_JOINED_WEB_EVIDENCE") if approve_write and agent_handoff else None
    if reserved:
        from app.services import offline_play_submission as offline
        from app.services.governed_opportunity_handoff import submit_confirmed_opportunity
        from app.services.workflow_approval_scope import scope_from_run_parameters

        submission = offline.OfflinePlaySubmission(
            uuid4(), UUID(reserved_env), uuid4(), UUID(workflow_id), ORG, member[0]["user_id"], member[2],
        )

        def assess_current(*, user, org_id, environment_name, settings):
            return preview(goals.CrossSourceOpportunityRequest(crmRunId=crm_id, analyticsRunId=analytics_id),
                           _user=user, org_id=org_id, environment_name=environment_name, settings=settings)

        async def submit(scope=submission, confirmed=True):
            return await submit_confirmed_opportunity(
                opportunity_id=opportunity_id, confirmed_submission=confirmed, agent_job_id=None,
                member=member, environment_name="synthetic", settings=settings, assess_current=assess_current,
                offline_submission=scope,
            )

        with pytest.raises(HTTPException) as denied:
            await submit(confirmed=False)
        assert denied.value.status_code == 409
        with monkeypatch.context() as disabled:
            disabled.setattr(settings, "app_env", "production")
            with pytest.raises(HTTPException) as denied:
                await submit()
        assert denied.value.status_code == 409
        with monkeypatch.context() as disabled:
            disabled.setattr(settings, "disable_connectors", False)
            with pytest.raises(HTTPException) as denied:
                await submit()
        assert denied.value.status_code == 409
        from dataclasses import replace
        with pytest.raises(HTTPException) as denied:
            await submit(replace(submission, role="member"))
        assert denied.value.status_code == 409
        with pytest.raises(HTTPException) as denied:
            await submit(replace(submission, environment_id=uuid4()))
        assert denied.value.status_code == 409
        assert pg.value("SELECT count(*) FROM public.play_runs") == "0"
        if decision == "reject_reserved_without_policy":
            monkeypatch.setattr("app.services.org_approval_rules.required_approvals_for_definition", lambda *_: 0)
            with pytest.raises(HTTPException) as denied:
                await submit()
            assert denied.value.status_code == 409
            with pytest.raises(HTTPException) as denied:
                await submit()
            assert denied.value.status_code == 409
            assert pg.value("SELECT count(*) FROM public.workflow_runs") == "0"
            assert pg.value("SELECT count(*) FROM public.run_approvals") == "0"
            assert pg.value("SELECT status FROM public.play_runs") == "pending"
            return

        if decision == "approve_reserved_voice":
            from tests.master_qa.offline_voice_play_acceptance import drive_finalized_offer
            from app.services.pipecat_voice.offline_play_offer import PENDING

            message = await drive_finalized_offer(
                monkeypatch, settings=settings, submission=submission, member=member,
                opportunity_id=opportunity_id, assess_current=assess_current,
            )
            assert message == PENDING
            assert pg.value("SELECT count(*) FROM public.workflow_runs") == "1"
            assert pg.value("SELECT count(*) FROM public.run_approvals") == "0"
            assert pg.value("SELECT count(*) FROM public.play_runs") == "1"
        if voice_joined:
            import jwt

            from app.config import Settings
            from app.services.governed_opportunity_handoff import OpportunityReadback
            from app.services.org_membership import list_member_org_ids
            from app.services.pipecat_voice.offline_play_offer import OfflineVoicePlayOffer
            from tests.e2e.joined_billing_gate import ScopedBillingClient
            from tests.e2e.pcm_governed_core_socket import (
                PLAY_READBACK, PlayPcmIntake, exercise_pcm_socket,
            )

            if voice_lineage:
                from tests.master_qa.core_nexus_receipt_proof import confirm_original_offline_recommendation

                assert voice_choice.environment_id == reserved_env
                assert count_after_agent("workflow_runs") == "0"
                assert pg.value("SELECT count(*) FROM public.run_approvals") == "0"
                voice_choice = await confirm_original_offline_recommendation(
                    voice_choice, ORG, monkeypatch, pg, recommendation_id=opportunity_id,
                )
                observed_voice_call = voice_choice._observation.model_call_id
                assert voice_choice._observation.recommendation_id == opportunity_id
                assert pg.value("SELECT count(*) FROM public.play_runs") == "0"

            actor = submission.actor_id
            billing = ScopedBillingClient(pg, actor, ORG)
            with billing.connect() as db:
                db.execute("ALTER TABLE qa_billing_members ADD COLUMN role text")
                db.execute("UPDATE qa_billing_members SET role=%s WHERE user_id=%s AND org_id=%s",
                           (member[2], actor, ORG))
            voice_settings = Settings(
                app_env="test", supabase_url="http://127.0.0.1:65531",
                supabase_anon_key="fixture", supabase_service_role_key="fixture",
                supabase_jwt_secret=uuid4().hex + uuid4().hex,
            )
            token = jwt.encode(
                {"sub": actor, "aud": voice_settings.jwt_audience, "iss": voice_settings.jwt_issuer,
                 "exp": int(time.time()) + 300},
                voice_settings.supabase_jwt_secret, algorithm="HS256",
            )

            def member_now():
                if ORG not in list_member_org_ids(billing, actor):
                    return None
                with billing.connect() as db:
                    rows = db.execute("SELECT role FROM qa_billing_members WHERE user_id=%s AND org_id=%s",
                                      (actor, ORG)).fetchall()
                if len(rows) != 1 or not rows[0]["role"]:
                    return None
                return {"user_id": actor}, ORG, rows[0]["role"]

            def build_offer(session):
                assert member_now() == member
                submission.check_scope(client, settings=settings, environment_name="synthetic",
                                       org_id=ORG, actor_id=actor, workflow_id=workflow_id)
                scope = OpportunityReadback.from_assessment(assess_current(
                    user=member[0], org_id=ORG, environment_name="synthetic", settings=settings,
                ), opportunity_id)
                if voice_lineage:
                    # The exact reviewed opportunity came from this original
                    # observed server choice before the signed session began.
                    assert scope.opportunity_id == voice_choice._observation.recommendation_id
                    assert pg.value("SELECT count(*) FROM public.play_runs") == "0"
                return OfflineVoicePlayOffer(
                    settings=settings, session=session, submission=submission,
                    environment_name="synthetic", reviewed_opportunity=scope, readback=PLAY_READBACK,
                    expected_reply_id=1, resolve_member=member_now, assess_current=assess_current,
                )

            def count(table):
                assert table in {"run_approvals", "play_runs"}
                return int(pg.value(f"SELECT count(*) FROM public.{table}"))

            def started_steps():
                return int(pg.value("SELECT count(*) FROM public.workflow_steps WHERE status <> 'pending'"))

            result, voice_auth = await asyncio.to_thread(
                exercise_pcm_socket, settings=voice_settings, org=ORG, actor=actor,
                conversation=str(submission.conversation_id), old_state={}, current_state={},
                approved_revision=None, invoke_core=None, write_count=started_steps,
                access_token=token, membership_client=billing,
                browser=not voice_lineage and os.getenv("GRAVITRE_JOINED_PCM_PLAY_CHROMIUM") == "1",
                play=PlayPcmIntake(build_offer, member_now, lambda: count("play_runs"),
                                   lambda: count("run_approvals")),
            )
            assert not result and voice_auth["acceptedSessions"] == 1
            assert pg.value("SELECT count(*) FROM public.workflow_runs") == "1"
            assert pg.value("SELECT count(*) FROM public.run_approvals") == "0"
            assert pg.value("SELECT status FROM public.workflow_runs") == "pending_approval"
            assert pg.value("SELECT status FROM public.workflow_steps") == "pending"
            assert pg.value("SELECT environment_id FROM public.workflow_runs") == reserved_env
            assert pg.value("SELECT count(*) FROM public.play_runs") == "1"
            if voice_lineage:
                from app.services.planner_decision_handoff import register_consented_step_decision
                from tests.master_qa.core_nexus_receipt_proof import seed_exact_consent

                stored_run = repository.get_run_with_steps(client, ORG, run_id, "synthetic")
                step, = stored_run["steps"]
                target = dict(run_id=run_id, step_row_id=step["id"], action_key="hubspot.contacts.create")
                assert register_consented_step_decision(
                    client, replace(voice_choice, environment_id=str(uuid4())), **target,
                ) == "unobserved"
                assert pg.value("SELECT count(*) FROM public.nexus_step_consent_pins") == "0"
                scoped_state_query = "SELECT jsonb_agg(to_jsonb(s) ORDER BY strategy_key)::text FROM public.nexus_scoped_llm_state s"
                scoped_state = pg.value(scoped_state_query)
                assert scoped_state
                grant, voice_expiry = seed_exact_consent(pg, voice_choice, target)
                assert register_consented_step_decision(client, voice_choice, **target) == "pinned"
                reopened = PgRepositoryClient(pg)
                assert register_consented_step_decision(reopened, voice_choice, **target) == "duplicate"
                import psycopg

                with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as readback:
                    row, = readback.execute("""
                        SELECT h.run_id::text, h.step_row_id::text, h.environment_id::text,
                               h.decision_id::text, h.observed_model_call_id::text,
                               h.observed_recommendation_id, p.grant_id::text
                        FROM public.core_planner_step_handoffs h
                        JOIN public.nexus_step_consent_pins p USING (step_row_id)
                    """).fetchall()
                    assert row == (run_id, str(step["id"]), reserved_env, voice_choice.decision_id,
                                   observed_voice_call, opportunity_id, grant)
                assert count_after_agent("domain_event_outbox") == "0"
                assert pg.value("SELECT count(*) FROM public.run_approvals") == "0"
                assert pg.value("SELECT count(*) FROM public.write_invoke_idempotency") == "0"
                assert pg.value("SELECT count(*) FROM public.core_governed_decision_links") == "0"
                assert pg.value("SELECT status FROM public.workflow_steps") == "pending"
                assert pg.value(scoped_state_query) == scoped_state
                assert settings.nexus_durable_core_handoff_enabled is settings.domain_adaptive_learning_enabled is False
                lineage_evidence = os.getenv("GRAVITRE_JOINED_VOICE_LINEAGE_EVIDENCE")
                if lineage_evidence and not voice_consume:
                    Path(lineage_evidence).write_text(json.dumps({
                        "schema": "gravitre.voice-preapproval-lineage.v1",
                        "sourceSha": os.environ["GRAVITRE_JOINED_SOURCE_SHA"],
                        "entry": "signed_pcm_websocket", "providerMode": "synthetic",
                        "runId": run_id, "stepId": str(step["id"]), "environmentId": reserved_env,
                        "decisionId": voice_choice.decision_id, "modelCallId": observed_voice_call,
                        "originalOfferMatched": True, "preapprovalConsentPinned": True,
                        "freshClientReplay": "duplicate", "approvalVotes": 0, "writeReceipts": 0,
                        "plannerStateChanged": False, "productionLearningEnabled": False,
                    }, sort_keys=True) + "\n", encoding="utf-8")
                if not voice_consume:
                    return
            output = None if voice_consume else os.getenv("GRAVITRE_PLAY_PCM_EVIDENCE")
            from fastapi import FastAPI
            from httpx import ASGITransport, AsyncClient
            from app.auth import dependencies as voice_auth_deps
            from app.config import get_settings as voice_outcome_settings
            from app.routers import business_outcomes as voice_outcomes

            front_api = FastAPI()
            front_api.include_router(voice_outcomes.router)
            front_api.include_router(workflows.router)
            front_api.dependency_overrides.update({
                voice_auth_deps.get_current_user: lambda: member[0],
                voice_auth_deps.get_org_context: lambda: ORG,
                voice_auth_deps.get_environment_context: lambda: "synthetic",
                voice_outcome_settings: lambda: settings,
            })
            with monkeypatch.context() as voice_projection:
                voice_projection.setattr(voice_outcomes, "get_supabase_client", lambda _: client)
                async with AsyncClient(transport=ASGITransport(app=front_api), base_url="http://fixture.invalid") as front:
                    outcome_path = f"/api/business-outcomes/{run_id}"
                    response = await front.get(outcome_path)
                    assert response.status_code == 200, response.text
                    dto = response.json()["businessOutcome"]
                    assert dto["id"] == dto["runId"] == run_id
                    assert dto["status"] == dto["sections"]["approval"]["status"] == "pending_approval"
                    assert (dto["sections"].get("verification") or {}).get("verified") is not True
                    voice_projection.setitem(front_api.dependency_overrides,
                                             voice_auth_deps.get_environment_context, lambda: "other")
                    assert (await front.get(outcome_path)).status_code == 404
                    voice_projection.setitem(front_api.dependency_overrides,
                                             voice_auth_deps.get_environment_context, lambda: "synthetic")
                    voice_projection.setitem(front_api.dependency_overrides, voice_auth_deps.get_org_context,
                                             lambda: "99999999-9999-9999-9999-999999999999")
                    assert (await front.get(outcome_path)).status_code == 404

            if output:
                Path(output).write_text(json.dumps({
                    "schema": "gravitre.voice-play-pending.v1",
                    "sourceSha": os.environ["GRAVITRE_JOINED_SOURCE_SHA"],
                    "voiceIngress": "chromium_pcm" if os.getenv("GRAVITRE_JOINED_PCM_PLAY_CHROMIUM") == "1"
                                    else "pcm_websocket",
                    "providerMode": "synthetic",
                    "voiceAuth": voice_auth,
                    "status": "pending_approval", "approvalVotes": 0, "pendingSteps": 1,
                    "pendingRuns": 1, "playReservations": 1, "businessOutcome": "NOT_MEASURED",
                    "exactEnvironmentConfirmed": True, "pendingOutcome": dto,
                }, sort_keys=True) + "\n", encoding="utf-8")
        first = await submit()
        result = first["canonicalPlayResult"]
        assert first["approvalGrantedByIntelligence"] is False
        assert first["businessOutcome"] == "NOT_MEASURED"
        assert result["status"] == "awaiting_approval"
        assert result["playRunId"] == str(submission.play_run_id)
        original, = result["workflowRuns"]
        assert original["runId"] == run_id
        if not voice_joined:
            client.table("play_runs").update({"workflow_run_ids": []}).eq("id", result["playRunId"]).execute()
        again = await submit()
        assert again["canonicalPlayResult"]["workflowRuns"] == [original]
        run = repository.get_run_with_steps(client, ORG, run_id, "synthetic")
        params = run["parameters"]
        assert run["environment_id"] == reserved_env
        assert len(run["steps"]) == 1 and params[offline.READY_KEY] is True
        assert params[offline.FENCE_KEY] == submission.marker() and scope_from_run_parameters(params)
        with pytest.raises(HTTPException) as denied:
            await submit(replace(submission, conversation_id=uuid4()))
        assert denied.value.status_code == 409
        if not voice_joined:
            persisted_scope = params["approval_scope"]
            repository.merge_run_parameters(client, run_id, {"approval_scope": {
                **persisted_scope, "definition_digest": "wrong-fixture-digest",
            }})
            with pytest.raises(HTTPException) as denied:
                await submit()
            assert denied.value.status_code == 409
            repository.merge_run_parameters(client, run_id, {"approval_scope": persisted_scope, offline.READY_KEY: False})
            with pytest.raises(HTTPException) as denied:
                await submit()
            assert denied.value.status_code == 409
            monkeypatch.setattr(workflows, "get_run_with_steps", repository.get_run_with_steps)
            monkeypatch.setattr(workflows, "get_user_role", lambda *_: "admin")
            monkeypatch.setattr(workflows, "has_capability", lambda *_: True)
            with pytest.raises(HTTPException) as denied:
                await workflows.approve_run(UUID(run_id), workflows.ApproveRejectRequest(), member[0],
                                            ORG, "synthetic", settings)
            assert denied.value.status_code == 409
            assert pg.value("SELECT count(*) FROM public.workflow_runs") == "1"
            assert pg.value("SELECT count(*) FROM public.run_approvals") == "0"
            assert count_after_agent("domain_event_outbox") == "0"
            return
    if voice_joined:
        handoff = first  # Reconcile the reservation made by Voice; never start a second HTTP Play.
    elif web_evidence:
        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient
        from app.auth import dependencies as auth
        from app.config import get_settings
        from app.routers import business_outcomes

        # Exercise the same HTTP routes used by Front, with fixture identities
        # and disposable transport. No dev auth bypass in the application.
        web = FastAPI()
        for router in (goals.router, workflows.router, business_outcomes.router):
            web.include_router(router)
        web.dependency_overrides.update({
            auth.require_org_member: lambda: member,
            auth.get_current_user: lambda: {"user_id": "44444444-4444-4444-8444-444444444444"},
            auth.get_org_context: lambda: ORG,
            auth.get_environment_context: lambda: "synthetic",
            get_settings: lambda: settings,
        })
        monkeypatch.setattr(business_outcomes, "get_supabase_client", lambda _: client)

        async def request_web(method, path, **kwargs):
            async with AsyncClient(transport=ASGITransport(app=web), base_url="http://fixture.invalid") as http:
                return await http.request(method, path, **kwargs)

        ingress = "/api/goals/diagnostics/opportunities/handoff"
        denied = await request_web("POST", ingress, json=handoff_args)
        assert denied.status_code == 409, denied.text
        started = await request_web("POST", ingress, json={**handoff_args, "confirmSubmitToPlay": True})
        assert started.status_code == 200, started.text
        handoff = started.json()
    else:
        handoff = await goals.handoff_cross_source_opportunity(
            goals.GovernedOpportunityHandoffRequest(
                **handoff_args, confirmSubmitToPlay=True),
            member, "synthetic", settings)
    assert handoff["approvalGrantedByIntelligence"] is False
    assert handoff["businessOutcome"] == "NOT_MEASURED"
    assert handoff["workflowId"] == workflow_id
    response = handoff["canonicalPlayResult"]
    assert play_parameters["play"]["opportunity_id"] == opportunity_id
    assert play_parameters["play"]["source_run_ids"] == {
        "crm": crm_id, "analytics": analytics_id,
    }
    persisted = client.table("play_runs").select("*").eq(
        "id", response["playRunId"]).eq("org_id", ORG).execute().data
    assert len(persisted) == 1
    assert persisted[0]["workflow_run_ids"] == [run_id]
    if agent_handoff:
        assert persisted[0]["metadata"]["agent_lineage"] == agent_lineage
        assert play_parameters["play"]["agent_lineage"] == agent_lineage
        assert run_id != agent_lineage["agent_run_id"]
    assert persisted[0]["metadata"]["opportunity_id"] == opportunity_id
    assert persisted[0]["metadata"]["source_run_ids"] == {
        "crm": crm_id, "analytics": analytics_id,
    }
    assert response["workflowRuns"][0]["runId"] == run_id
    assert response["status"] == "awaiting_approval"
    assert pg.value(f"SELECT status FROM public.workflow_runs WHERE id='{run_id}'") == "pending_approval"
    assert count_after_agent("domain_event_outbox") == "0"

    assert pg.value(f"SELECT count(*) FROM public.workflow_steps WHERE run_id='{run_id}'") == "1"
    monkeypatch.setattr(workflows, "get_supabase_client", lambda _: client)
    monkeypatch.setattr(workflows, "get_plan_for_org", lambda *_: {"features": {"approvals": True}})
    monkeypatch.setattr(workflows, "require_feature", lambda *_: None)
    monkeypatch.setattr(workflows, "get_user_role", lambda *_: "admin")
    monkeypatch.setattr(workflows, "has_capability", lambda *_: True)
    # Approval store, counts and run reader now use unpatched repository.
    monkeypatch.setattr(workflows, "get_run_with_steps", repository.get_run_with_steps)
    monkeypatch.setattr(workflows, "insert_run_approval", repository.insert_run_approval)
    monkeypatch.setattr(workflows, "get_approval_counts", repository.get_approval_counts)
    monkeypatch.setattr("app.services.approval_record_service.finalize_contract_approval",
                        lambda *a, **kw: None)
    monkeypatch.setattr("app.services.transparency_service.record_human_override",
                        lambda *a, **kw: None)
    monkeypatch.setattr(workflows, "try_mark_run_running", repository.try_mark_run_running)
    for name in ("emit_execute_approval_recorded", "emit_execute_approved", "emit_execute_started"):
        monkeypatch.setattr(workflows, name, lambda *a, **kw: None)

    # Existing step rows were created at approval time; the real handler
    # must perform the pending -> running -> completed step transition.
    # Production repository step reader and writers remain unpatched.
    monkeypatch.setattr(execute, "emit_execute_step_completed", lambda *a, **kw: None)
    monkeypatch.setattr(execute, "write_audit_event", lambda *a, **kw: None)
    monkeypatch.setattr(execute, "resolve_active_branch", lambda *_: None)
    monkeypatch.setattr(execute, "should_skip_for_branch", lambda *a, **kw: False)
    monkeypatch.setattr(execute, "_add_run_execution_time", lambda *a, **kw: None)
    # An independent receiver persists the vendor observation outside the
    # application PostgreSQL transaction and outside the process's mock state.
    import urllib.request
    from tests.db.test_autonomous_independent_write_pg import IndependentFixture
    receiver = IndependentFixture(
        tmp_path / "joined-agent-provider.sqlite3", b"<h1>isolated</h1>",
        capability="joined-agent-cap",
    )
    request.addfinalizer(receiver.close)
    readback = Mock()

    def observed_contact(context, action, params):
        assert action == "hubspot.contacts.get"
        assert context.org_id == ORG and context.run_id == run_id
        assert params["connector_id"] == "local-conn"
        contact_id = params.get("contact_id") or params.get("id")
        get_request = urllib.request.Request(
            f"{receiver.origin}/records/{contact_id}",
            headers={"X-QA-Capability": "joined-agent-cap"},
        )
        with urllib.request.urlopen(get_request, timeout=5) as response:
            body = json.load(response)
        readback(contact_id)
        return NormalizedResult(success=True, action=action, data=body)

    def observed_vendor(context, params):
        assert context.client is client
        assert context.org_id == ORG and str(context.run_id) == run_id
        assert context.environment_name == "synthetic"
        assert context.step_id
        assert context.preflight_result.ok
        action = "hubspot.contacts.create" if approve_write else "hubspot.contacts.search"
        assert context.preflight_result.action_key == action
        assert context.preflight_result.resource["connection_id"] == "local-conn"
        if approve_write:
            assert params["properties"]["email"] == "fixture@example.invalid"
            assert "play" not in params
            assert pg.value(
                "SELECT count(*) FROM public.write_invoke_idempotency "
                "WHERE status='in_progress' AND invoke_action='hubspot.contacts.create' "
                "AND connector_id='local-conn' AND recovery_context_bound_at IS NOT NULL"
            ) == "1"
        else:
            assert str(params["portal_id"]) == "99887"
        request = urllib.request.Request(
            receiver.origin + "/write",
            data=json.dumps({"cap": "joined-agent-cap"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            assert response.status == 204
        if decision == "cancel_during_finalize":
            # Provider observation exists, but cancellation commits before the
            # step executor's late completion callback. Do not undo the read.
            from app.services.execution_outcome import finalize_execution_outcome
            finalize_execution_outcome(client, org_id=ORG, run_id=run_id,
                status="cancelled", source="api",
                actor_id="44444444-4444-4444-8444-444444444444")
        return NormalizedResult(
            success=True, action=action,
            data={"id": "1"} if approve_write else {"results": [{"id": "synthetic-contact-1"}]},
        )
    vendor = Mock(side_effect=observed_vendor)
    resource = ResourceResolution(
        status="resolved", connector_id="hubspot", connection_id="local-conn",
        resource_type="portal", resource_id="99887", display_name="99887",
        confidence=0.98, resolution_reason="linked_config", candidate_count=1)
    def resolve_fixture_executor(action, _context):
        assert action == ("hubspot.contacts.create" if approve_write else "hubspot.contacts.search")
        return vendor

    # The SQL adapter owns workflow rows, run approval, and terminal evidence.
    # Other service lookups get synthetic inputs at their own data boundaries.
    monkeypatch.setattr("app.services.read_preflight.resolve_resource", lambda **_: resource)
    if approve_write:
        monkeypatch.setattr("app.services.write_preflight.resolve_resource", lambda **_: resource)
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", observed_contact)
    monkeypatch.setattr("app.services.hipaa_service.get_hipaa_status", lambda *_: {"hipaaReady": False})
    monkeypatch.setattr("app.services.agent_tool_permissions.list_agent_tool_permissions",
                        lambda *a, **kw: [{"connector_type": "hubspot",
                                           "scopes": ["hubspot:read", "hubspot:write"] if approve_write
                                           else ["hubspot:read"], "expires_at": None}])
    monkeypatch.setattr(tool_service, "write_audit_event", lambda *a, **kw: None)
    monkeypatch.setattr(tool_service, "_resolve_tool_executor", resolve_fixture_executor)
    if decision == "approve":
        from app.services.canvas_write_gate import CANVAS_WRITE_AUTHORITY_BLOCKED

        # Check the actual handler against the same still-pending SQL run.
        write_step = StepContext(
            settings=settings, org_id=ORG, user_id="33333333-3333-4333-8333-333333333333",
            run_id=run_id, environment_name="synthetic", step_id="unapproved-write",
            step_type="invoke_tool", step_index=0, config={"action": "hubspot.contacts.create"},
            parameters={}, step_outputs={}, client=client, is_dry_run=False,
        )
        with pytest.raises(PermissionError, match=CANVAS_WRITE_AUTHORITY_BLOCKED):
            handlers.InvokeToolHandler().execute(write_step)
        assert vendor.call_count == 0 and receiver.writes == 0
    # No synthetic stand-in for the executor: route calls real implementation.
    monkeypatch.setattr(workflows, "execute_workflow_steps", execute.execute_workflow_steps)
    if original_decision is not None:
        from dataclasses import replace
        from uuid import uuid4
        from app.services.planner_decision_handoff import register_consented_step_decision
        from tests.master_qa.core_nexus_receipt_proof import (
            confirm_original_offline_recommendation, reject_wrong_stored_model_observation, seed_exact_consent,
        )

        run = repository.get_run_with_steps(client, ORG, run_id, "synthetic")
        target, = run["steps"]
        kwargs = dict(run_id=run_id, step_row_id=target["id"], action_key="hubspot.contacts.create")
        assert unobserved_decision is not None and cost_only is not None
        assert register_consented_step_decision(client, unobserved_decision, **kwargs) == "unobserved"
        assert register_consented_step_decision(client, cost_only, **kwargs) == "unobserved"
        assert original_decision._observation.model_call_id == observed_call_id
        assert run["status"] == "pending_approval"
        assert repository.get_approval_counts(client, run_id) == (0, False)
        assert vendor.call_count == receiver.writes == 0
        wrong_call = replace(original_decision, _observation=replace(
            original_decision._observation, model_call_id=str(uuid4()),
        ))
        assert register_consented_step_decision(client, wrong_call, **kwargs) == "unobserved"
        stale = replace(original_decision, environment_id=str(uuid4()))
        assert register_consented_step_decision(client, stale, **kwargs) == "unobserved"
        assert register_consented_step_decision(
            client, original_decision, **(kwargs | {"action_key": "hubspot.contacts.get"})
        ) == "unobserved"
        reject_wrong_stored_model_observation(pg, original_decision, **kwargs)
        grant_id, expires_at = seed_exact_consent(pg, original_decision, kwargs)
        assert register_consented_step_decision(client, original_decision, **kwargs) == "pinned"
        assert register_consented_step_decision(client, original_decision, **kwargs) == "duplicate"
        assert register_consented_step_decision(
            client, original_decision, **(kwargs | {"step_row_id": str(uuid4())}),
        ) == "conflict"
        different = replace(original_decision, decision_id=str(uuid4()))
        assert register_consented_step_decision(client, different, **kwargs) == "unobserved"
        verified_conflict = await confirm_original_offline_recommendation(different, ORG, monkeypatch, pg)
        assert register_consented_step_decision(client, verified_conflict, **kwargs) == "conflict"
        assert pg.value("SELECT grant_id::text FROM public.nexus_step_consent_pins") == grant_id
        assert pg.value("SELECT observed_model_call_id FROM public.core_planner_step_handoffs") == (
            original_decision._observation.model_call_id
        )
        assert pg.value(
            "SELECT has_function_privilege('service_role',"
            "'public.register_nexus_consented_handoff(uuid,uuid,text,uuid,uuid,text,uuid,text,text,text,text)',"
            "'EXECUTE')::text"
        ) == "false"
        assert pg.value("SELECT count(*) FROM public.core_governed_decision_links") == "0"
    monkeypatch.setattr(workflows, "_step_to_out", lambda x: x)
    assert count_after_agent("domain_event_outbox") == "0"
    cancelled_before_dispatch = decision in {"cancel_before_dispatch", "cancel_write_before_dispatch"}

    def assert_persisted_write_approval(writer):
        from app.services.canvas_write_gate import block_canvas_write_step, load_run_for_write_gate
        from app.services.workflow_approval_scope import (
            block_invoke_by_approval_scope, scope_from_run_parameters,
        )

        run = load_run_for_write_gate(writer, ORG, run_id)
        assert run["status"] == "running" and run["approval_status"] == "approved"
        assert repository.get_approval_counts(writer, run_id) == (1, False)
        scope = scope_from_run_parameters(run["parameters"])
        assert scope and scope["allowed_invoke_actions"] == ["hubspot.contacts.create"]
        step = definition["steps"][0]
        assert block_canvas_write_step(
            step_type=step["type"], config=step["config"], run_row=run,
        ) is None
        assert block_invoke_by_approval_scope(
            invoke_action=step["config"]["action"], run_row=run,
            run_parameters=run["parameters"], definition=run["definition_snapshot"],
            invoke_params={**step["config"]["params"], "connector_id": step["config"]["connector_id"]},
        ) is None

    if cancelled_before_dispatch:
        from app.services.agent_interrupt_service import request_interrupt

        def cancel_then_execute(*args, **kwargs):
            assert pg.value(f"SELECT status FROM public.workflow_runs WHERE id='{run_id}'") == "running"
            writer = PgRepositoryClient(pg)
            if cancel_write_before_dispatch:
                assert_persisted_write_approval(writer)
            interrupt = request_interrupt(
                writer, org_id=ORG, target_type="workflow_run", target_id=run_id,
                signal="cancel", actor_id="44444444-4444-4444-8444-444444444444", source="api",
            )
            assert interrupt["status"] == "pending" and interrupt["applied_eagerly"]
            return execute.execute_workflow_steps(*args, **kwargs)

        monkeypatch.setattr(workflows, "execute_workflow_steps", cancel_then_execute)
    if revoked_before_dispatch:
        from app.services.canvas_write_gate import (
            CANVAS_WRITE_AUTHORITY_BLOCKED, load_run_for_write_gate,
        )

        def revoke_then_execute(*args, **kwargs):
            writer = PgRepositoryClient(pg)
            assert_persisted_write_approval(writer)
            # Apply the same durable status transition used by the existing
            # revocation QA cases, between approval and the real dispatcher.
            repository.update_run(writer, run_id, status="running", approval_status="revoked")
            assert load_run_for_write_gate(PgRepositoryClient(pg), ORG, run_id)["approval_status"] == "revoked"
            return execute.execute_workflow_steps(*args, **kwargs)

        monkeypatch.setattr(workflows, "execute_workflow_steps", revoke_then_execute)
    if decision in {"reject", "forbidden_approver", "foreign_tenant"}:
        actor = {"user_id": "44444444-4444-4444-8444-444444444444"}
        if decision == "reject":
            monkeypatch.setattr(workflows, "emit_execute_rejected", lambda *a, **kw: None)
            rejected = await workflows.reject_run(UUID(run_id), workflows.ApproveRejectRequest(),
                actor, ORG, "synthetic", settings)
            assert rejected["status"] == "cancelled" and rejected["approval_status"] == "rejected"
            assert repository.get_approval_counts(client, run_id) == (0, True)
            assert pg.value(f"SELECT status FROM public.workflow_runs WHERE id='{run_id}'") == "cancelled"
            assert pg.value(f"SELECT status FROM public.runs WHERE id='{run_id}'") == "cancelled"
            assert count_after_agent("domain_event_outbox") == "1"
            assert pg.value(f"SELECT parameters->>'outcome_finalized' FROM public.workflow_runs WHERE id='{run_id}'") == "true"
        else:
            if decision == "forbidden_approver":
                monkeypatch.setattr(workflows, "has_capability", lambda *_: False)
            tenant = "99999999-9999-4999-8999-999999999999" if decision == "foreign_tenant" else ORG
            with pytest.raises(HTTPException) as denied:
                await workflows.approve_run(UUID(run_id), workflows.ApproveRejectRequest(),
                    actor, tenant, "synthetic", settings)
            assert denied.value.status_code == (404 if decision == "foreign_tenant" else 403)
            assert repository.get_approval_counts(client, run_id) == (0, False)
            assert pg.value(f"SELECT status FROM public.workflow_runs WHERE id='{run_id}'") == "pending_approval"
            assert count_after_agent("domain_event_outbox") == "0"
        assert vendor.call_count == 0 and receiver.writes == 0
        assert pg.value(f"SELECT status FROM public.workflow_steps WHERE run_id='{run_id}'") == "pending"
        for table in ("audit_logs", "audit_events", "notifications", "intelligence_outcome_events"):
            assert count_after_agent(table) == ("1" if decision == "reject" else "0")
        with pytest.raises(HTTPException):
            await workflows.approve_run(UUID(run_id), workflows.ApproveRejectRequest(),
                actor, tenant if decision == "foreign_tenant" else ORG, "synthetic", settings)
        assert receiver.writes == 0
        return
    if decision == "terminal_persistence_failure":
        from app.services import execution_outcome
        def unavailable(*_args, **_kwargs):
            raise RuntimeError("synthetic terminal store outage")
        monkeypatch.setattr(execution_outcome, "_persist_run", unavailable)
        with pytest.raises(RuntimeError, match="terminal persistence failed"):
            await workflows.approve_run(UUID(run_id), workflows.ApproveRejectRequest(),
                {"user_id": "44444444-4444-4444-8444-444444444444"}, ORG, "synthetic", settings)
        assert pg.value(f"SELECT status FROM public.workflow_runs WHERE id='{run_id}'") == "running"
        assert pg.value(f"SELECT status FROM public.runs WHERE id='{run_id}'") == "running"
        assert count_after_agent("domain_event_outbox") == "0"
        assert vendor.call_count == 1 and receiver.writes == 1
        for table in ("audit_logs", "audit_events", "notifications", "intelligence_outcome_events"):
            assert count_after_agent(table) == "0"
        with pytest.raises(HTTPException):
            await workflows.approve_run(UUID(run_id), workflows.ApproveRejectRequest(),
                {"user_id": "44444444-4444-4444-8444-444444444444"}, ORG, "synthetic", settings)
        assert receiver.writes == 1
        return
    if revoked_before_dispatch:
        terminal, step_status, expected_provider_calls = "failed", "failed", 0
    elif cancelled_before_dispatch:
        terminal, step_status, expected_provider_calls = "cancelled", "pending", 0
    else:
        terminal = "cancelled" if decision == "cancel_during_finalize" else "completed"
        step_status, expected_provider_calls = "completed", 1
    if voice_joined:
        assert reviewer_id != member[0]["user_id"]
        with billing.connect() as db:
            db.execute("INSERT INTO qa_billing_members (user_id, org_id, role) VALUES (%s,%s,'admin')",
                       (reviewer_id, ORG))

        def check_reviewer_role(_client, tenant, user_id):
            with billing.connect() as db:
                rows = db.execute("SELECT role FROM qa_billing_members WHERE org_id=%s AND user_id=%s",
                                  (tenant, user_id)).fetchall()
            return rows[0]["role"] if len(rows) == 1 else None

        monkeypatch.setattr(workflows, "get_user_role", check_reviewer_role)
        monkeypatch.setattr(workflows, "has_capability",
                            lambda _client, _org, role, capability: role == "admin" and capability == "approve_writes")
        with monkeypatch.context() as review:
            review.setitem(front_api.dependency_overrides, voice_auth_deps.get_current_user,
                           lambda: {"user_id": reviewer_id})
            async with AsyncClient(transport=ASGITransport(app=front_api), base_url="http://fixture.invalid") as front:
                approval_path = f"/api/workflows/runs/{run_id}/approve"
                with monkeypatch.context() as wrong_scope:
                    wrong_scope.setitem(front_api.dependency_overrides, voice_auth_deps.get_environment_context,
                                        lambda: "other")
                    assert (await front.post(approval_path, json={})).status_code == 404
                with monkeypatch.context() as non_member:
                    non_member.setitem(front_api.dependency_overrides, voice_auth_deps.get_current_user,
                                       lambda: {"user_id": "77777777-7777-4777-8777-777777777777"})
                    assert (await front.post(approval_path, json={})).status_code == 403
                replacement_env = str(uuid4())
                client.table("environments").update({"is_active": False}).eq("id", reserved_env).execute()
                client.table("environments").insert({
                    "id": replacement_env, "org_id": ORG, "name": "synthetic", "is_active": True,
                }).execute()
                try:
                    assert (await front.post(approval_path, json={})).status_code == 409
                    assert repository.get_approval_counts(client, run_id) == (0, False)
                finally:
                    client.table("environments").update({"is_active": False}).eq("id", replacement_env).execute()
                    client.table("environments").update({"is_active": True}).eq("id", reserved_env).execute()
                assert repository.get_approval_counts(client, run_id) == (0, False)
                assert receiver.writes == 0
                approved_http = await front.post(approval_path, json={"comment": "Independent fixture review"})
                assert approved_http.status_code == 200, approved_http.text
                approved = approved_http.json()
        assert pg.value("SELECT approver_id::text FROM public.run_approvals") == reviewer_id
    elif web_evidence:
        outcome_url = f"/api/business-outcomes/{run_id}"
        waiting = await request_web("GET", outcome_url)
        assert waiting.status_code == 200, waiting.text
        pending_dto = waiting.json()["businessOutcome"]
        assert receiver.writes == 0
        assert pending_dto["id"] == run_id and pending_dto["status"] != "completed"
        assert (pending_dto["sections"].get("verification") or {}).get("verified") is not True
        approved_http = await request_web("POST", f"/api/workflows/runs/{run_id}/approve",
                                          json={"comment": "approved in QA"})
        assert approved_http.status_code == 200, approved_http.text
        approved = approved_http.json()
    else:
        approved = await workflows.approve_run(
            UUID(run_id), workflows.ApproveRejectRequest(comment="approved in QA"),
            {"user_id": "44444444-4444-4444-8444-444444444444"}, ORG, "synthetic", settings)
    assert approved["status"] == terminal, pg.value(
        f"SELECT concat_ws(' | ', error_code, error_message, logs) FROM public.workflow_steps WHERE run_id='{run_id}'"
    )
    assert approved["approval_status"] == ("revoked" if revoked_before_dispatch else "approved")
    assert repository.get_approval_counts(PgRepositoryClient(pg), run_id) == (1, False)
    steps = repository.get_run_with_steps(PgRepositoryClient(pg), ORG, run_id, "synthetic")["steps"]
    assert steps[0]["status"] == step_status
    if revoked_before_dispatch:
        assert steps[0]["error_code"] == CANVAS_WRITE_AUTHORITY_BLOCKED
    elif cancelled_before_dispatch:
        assert pg.value(
            "SELECT count(*) FROM public.agent_execution_interrupts "
            f"WHERE target_id='{run_id}' AND status='acknowledged' AND acknowledged_at IS NOT NULL"
        ) == "1"
    elif approve_write:
        snapshot = steps[0]["output_snapshot"]
        assert snapshot["outcome_verified"] is True
        assert snapshot["verification"]["resource_id"] == "1"
        assert snapshot["verification"]["read_action"] == "hubspot.contacts.get"
        assert readback.call_count >= 1
        assert pg.value(
            "SELECT count(*) FROM public.write_invoke_idempotency "
            f"WHERE org_id='{ORG}' AND status='completed' "
            "AND invoke_action='hubspot.contacts.create' AND result #>> '{data,id}'='1'"
        ) == "1"
    else:
        assert steps[0]["output_snapshot"]
        observed = verified_sales_observations(compiled, completed_steps=steps)
        assert observed["status"] == "DIAGNOSTIC_READS_OBSERVED"
        assert observed["verified_actions"][0]["action"] == "hubspot.contacts.search"
        assert observed["business_outcome"] == "NOT_MEASURED"
    assert pg.value(f"SELECT status FROM public.runs WHERE id='{run_id}'") == terminal
    assert pg.value(f"SELECT status FROM public.run_steps WHERE run_id='{run_id}'") == step_status
    assert vendor.call_count == receiver.writes == expected_provider_calls
    assert pg.value(f"SELECT status FROM public.workflow_runs WHERE id='{run_id}'") == terminal
    assert pg.value(f"SELECT parameters->>'outcome_finalized' FROM public.workflow_runs WHERE id='{run_id}'") == "true"
    audit_count = 1 + 2 * cancelled_before_dispatch + revoked_before_dispatch
    for table in ("audit_logs", "audit_events"):
        assert count_after_agent(table) == str(audit_count)
    for table in ("notifications", "intelligence_outcome_events"):
        assert count_after_agent(table) == "1"
    if cancelled_before_dispatch:
        assert pg.value(
            "SELECT action FROM public.audit_events "
            "WHERE action LIKE 'agent.interrupt.%' ORDER BY action"
        ).splitlines() == ["agent.interrupt.acknowledged", "agent.interrupt.requested"]
    if revoked_before_dispatch:
        assert pg.value(
            "SELECT action FROM public.audit_events WHERE action IN "
            "('workflow.execute.failed','workflow.execute.step_failed') ORDER BY action"
        ).splitlines() == ["workflow.execute.failed", "workflow.execute.step_failed"]
    # ECO-001 independent readback: the returned HTTP-equivalent result and
    # in-memory step objects cannot substitute for durable terminal evidence.
    # Reopen the canonical repository reader after approval/execution.
    persisted = repository.get_run_with_steps(
        PgRepositoryClient(pg), ORG, run_id, "synthetic"
    )
    assert persisted["status"] == terminal
    assert persisted["approval_status"] == ("revoked" if revoked_before_dispatch else "approved")
    assert persisted["steps"][0]["status"] == step_status
    assert bool(persisted["steps"][0]["output_snapshot"]) == bool(expected_provider_calls)
    assert pg.value(
        f"SELECT count(*) FROM public.run_steps "
        f"WHERE run_id='{run_id}' AND status='completed'"
    ) == str(expected_provider_calls)
    assert pg.value(
        f"SELECT count(*) FROM public.domain_event_outbox "
        f"WHERE aggregate_id='{run_id}'"
    ) == "1"
    assert count_after_agent("domain_event_outbox") == "1"
    with pytest.raises(HTTPException) as replay:
        await workflows.approve_run(
            UUID(run_id), workflows.ApproveRejectRequest(),
            {"user_id": reviewer_id}, ORG, "synthetic", settings)
    assert replay.value.status_code == 400
    assert vendor.call_count == receiver.writes == expected_provider_calls

    if voice_joined:
        from tests.master_qa.nexus_joined_evidence_schema import (
            install_nexus_joined_evidence_schema, prove_direct_voice_outcome_cannot_learn,
        )

        terminal_row = repository.get_run_with_steps(PgRepositoryClient(pg), ORG, run_id, "synthetic")
        assert terminal_row["environment_id"] == reserved_env
        step = terminal_row["steps"][0]["output_snapshot"]
        assert step["outcome_verified"] is True and readback.call_count >= 1
        independently_observed = observed_contact(
            SimpleNamespace(org_id=ORG, run_id=run_id), "hubspot.contacts.get",
            {"connector_id": "local-conn", "id": step["verification"]["resource_id"]},
        )
        assert independently_observed.success and receiver.writes == 1
        if not voice_consume:
            for migration in ("20261203003900_nexus_exact_scope_state_reader.sql",
                              "20261203005517_nexus_durable_core_handoff.sql"):
                pg.psql((MIGRATIONS / migration).read_text())
            install_nexus_joined_evidence_schema(pg)
            prove_direct_voice_outcome_cannot_learn(pg, org_id=ORG, environment_id=reserved_env, run_id=run_id)

        with monkeypatch.context() as final_projection:
            final_projection.setattr(voice_outcomes, "get_supabase_client", lambda _: client)
            async with AsyncClient(transport=ASGITransport(app=front_api), base_url="http://fixture.invalid") as front:
                final_http = await front.get(f"/api/business-outcomes/{run_id}")
                assert final_http.status_code == 200, final_http.text
                final_dto = final_http.json()["businessOutcome"]
        assert final_dto["id"] == dto["id"] == run_id and final_dto["status"] == "completed"
        assert final_dto["sections"]["verification"]["verified"] is True

    pg.psql("CREATE TABLE public.qa_p27_joined_effects ("
            "event_id bigint PRIMARY KEY, org_id uuid NOT NULL, run_id uuid NOT NULL, "
            "status text NOT NULL, verified_write boolean NOT NULL)")
    def consumer(_client, event):
        # Verify the durable chain again at delivery, including on replay.
        # This is a test observer, not another production outcome authority.
        # Do not trust the approval route response or its in-memory snapshots.
        from app.operators.agent_run_binding import resolve_completed_agent_play_lineage
        from app.services.workflow_approval_scope import scope_from_run_parameters

        assert event["org_id"] == ORG and event["aggregate_id"] == run_id
        assert event["payload"]["run_id"] == run_id
        reader = PgRepositoryClient(pg)
        durable = repository.get_run_with_steps(reader, event["org_id"],
                                                event["aggregate_id"], "synthetic")
        assert durable is not None
        assert durable["status"] == event["payload"]["status"] == terminal
        assert durable["parameters"]["outcome_finalized"] is True
        foreign = "99999999-9999-4999-8999-999999999999"
        assert repository.get_run_with_steps(reader, foreign, run_id, "synthetic") is None
        assert repository.get_run_with_steps(reader, ORG, run_id, "other") is None
        play = reader.table("play_runs").select("*").eq(
            "org_id", ORG).eq("id", response["playRunId"]).execute().data
        assert len(play) == 1 and play[0]["workflow_run_ids"] == [run_id]
        assert play[0]["created_by"] == member[0]["user_id"]
        metadata = play[0]["metadata"]
        play_context = durable["parameters"]["play"]
        for key in ("opportunity_id", "source_run_ids"):
            assert metadata[key] == play_context[key]
        if agent_handoff:
            lineage = metadata["agent_lineage"]
            assert lineage == play_context["agent_lineage"]
            assert lineage["agent_run_id"] != run_id
            assert lineage == resolve_completed_agent_play_lineage(
                reader, org_id=ORG, actor_id=play[0]["created_by"],
                environment="synthetic", job_id=lineage["agent_job_id"],
                opportunity_id=metadata["opportunity_id"],
                source_run_ids=metadata["source_run_ids"],
                play_key=play[0]["play_key"], installation_id=play[0]["installation_id"],
                workflow_id=workflow_id,
            )
            assert lineage["authority"] == "advisory_only"
        approvals = reader.table("run_approvals").select("*").eq(
            "org_id", ORG).eq("run_id", run_id).execute().data
        assert len(approvals) == 1
        assert approvals[0]["status"] == "approved"
        assert approvals[0]["approver_id"] == reviewer_id
        assert len(durable["steps"]) == len(durable["definition_snapshot"]["steps"]) == 1
        observed_step = durable["steps"][0]
        assert observed_step["status"] == step_status
        verified_write = False
        if approve_write:
            assert durable["approval_status"] == "approved"
            scope = scope_from_run_parameters(durable["parameters"])
            assert scope and scope["allowed_invoke_actions"] == ["hubspot.contacts.create"]
            observation = observed_step["output_snapshot"]
            assert observation["outcome_verified"] is True
            verification = observation["verification"]
            assert verification["read_action"] == "hubspot.contacts.get"
            assert verification["resource_id"] == "1"
            # Query the separately persisted receiver again at consumption,
            # not just the execution handler's verification flag.
            get_request = urllib.request.Request(
                receiver.origin + "/records/" + verification["resource_id"],
                headers={"X-QA-Capability": "joined-agent-cap"},
            )
            with urllib.request.urlopen(get_request, timeout=5) as reply:
                assert reply.status == 200
                assert isinstance(json.load(reply), dict)
            assert pg.value(
                "SELECT count(*) FROM public.write_invoke_idempotency "
                f"WHERE org_id='{ORG}' AND status='completed' "
                "AND invoke_action='hubspot.contacts.create' AND result #>> '{data,id}'='1'"
            ) == "1"
            verified_write = True
        elif governed_write:
            assert durable["status"] != "completed"
            assert not (observed_step.get("output_snapshot") or {}).get("outcome_verified")
            assert receiver.writes == 0
        assert receiver.writes == expected_provider_calls
        pg.psql("INSERT INTO public.qa_p27_joined_effects "
                "(event_id,org_id,run_id,status,verified_write) "
                f"VALUES ({int(event['id'])},'{ORG}','{run_id}','{terminal}',"
                f"{str(verified_write).lower()}) ON CONFLICT (event_id) DO NOTHING")
    if (approve_write and agent_handoff) or voice_consume:
        from tests.master_qa.core_nexus_receipt_proof import prove_core_receipt_to_scoped_planner

        # New independent read, not the provider dispatch response or an in-memory proof flag.
        observed = observed_contact(SimpleNamespace(org_id=ORG, run_id=run_id), "hubspot.contacts.get",
                                    {"connector_id": "local-conn", "id": "1"})
        await prove_core_receipt_to_scoped_planner(
            pg, monkeypatch, org=ORG, run_id=run_id, captured=captured_write, observed_contact=observed.data,
            original=voice_choice if voice_consume else original_decision,
            grant_id=grant if voice_consume else grant_id, grant_expiry=voice_expiry if voice_consume else expires_at,
            source_origin=receiver.origin, source_capability="joined-agent-cap",
        )
        assert receiver.writes == 1
        if web_evidence:
            result = await request_web("GET", outcome_url)
            assert result.status_code == 200, result.text
            completed_dto = result.json()["businessOutcome"]
            assert completed_dto["id"] == pending_dto["id"] == run_id
            assert completed_dto["status"] == "completed"
            with monkeypatch.context() as scope:
                scope.setitem(web.dependency_overrides, auth.get_environment_context, lambda: "other")
                assert (await request_web("GET", outcome_url)).status_code == 404
            with monkeypatch.context() as scope:
                scope.setitem(web.dependency_overrides, auth.get_org_context,
                              lambda: "99999999-9999-4999-8999-999999999999")
                assert (await request_web("GET", outcome_url)).status_code == 404
            # These exact API DTOs become the input to the production Front
            # renderer. No hand-built trusted object at the Core/Front seam.
            Path(web_evidence).write_text(json.dumps({
                "pending": pending_dto, "completed": completed_dto,
                "source_sha": os.environ["GRAVITRE_JOINED_SOURCE_SHA"],
                "planner_attribution": {
                    "model_call_observed_before_play": True,
                    "step_pinned_before_human_approval": True,
                    "independent_measurement_admitted": True,
                    "entry": "confirmed_opportunity_http",
                    "provider_mode": "synthetic",
                },
            }, sort_keys=True))
        # The specialized proof used the original terminal row on its first
        # claim. Replay afterward for the generic, pre-existing QA consumer.
        pg.psql(
            "UPDATE public.domain_event_outbox SET status='pending', available_at=now(), "
            "delivered_at=NULL, delivered_handlers='{}'::text[] "
            f"WHERE aggregate_id='{run_id}' AND status='delivered'"
        )

    domain_events.reset_domain_event_handlers_for_tests()
    domain_events.register_domain_event_handler(
        domain_events.EVENT_EXECUTION_OUTCOME_FINALIZED, "qa_p27_joined_consumer", consumer)
    try:
        relay = domain_events.DomainEventRelay(
            _PsqlRpcClient(pg), worker_id="qa-p27-joined-worker")
        first, repeated = relay.run_once(), relay.run_once()
        assert first.delivered == 1 and repeated.claimed == 0
        # Simulate an already-delivered event being replayed after transport
        # reconciliation. The business consumer must still persist ONE effect
        # by the immutable event ID, even if handler bookkeeping were lost.
        pg.psql(
            "UPDATE public.domain_event_outbox SET "
            "status='pending', available_at=now(), delivered_at=NULL, "
            "delivered_handlers='{}'::text[] "
            f"WHERE aggregate_id='{run_id}'")
        replayed = relay.run_once()
    finally:
        domain_events.reset_domain_event_handlers_for_tests()
    assert replayed.delivered == 1
    assert vendor.call_count == receiver.writes == expected_provider_calls
    if revoked_before_dispatch:
        current = repository.get_run_with_steps(PgRepositoryClient(pg), ORG, run_id, "synthetic")
        assert (current["status"], current["approval_status"]) == ("failed", "revoked")
    assert pg.value("SELECT count(*) FROM public.qa_p27_joined_effects") == "1"
    assert pg.value("SELECT status FROM public.qa_p27_joined_effects") == terminal
    assert pg.value("SELECT verified_write::text FROM public.qa_p27_joined_effects") == (
        "true" if approve_write else "false"
    )
    assert pg.value(
        f"SELECT count(*) FROM public.domain_event_outbox "
        f"WHERE aggregate_id='{run_id}' AND status='delivered'") == "1"
    if voice_consume:
        assert settings.nexus_durable_core_handoff_enabled is settings.domain_adaptive_learning_enabled is False
        output = os.getenv("GRAVITRE_JOINED_MEASURED_VOICE_EVIDENCE")
        if output:
            Path(output).write_text(json.dumps({
                "schema": "gravitre.voice-measured-lineage.v1",
                "sourceSha": os.environ["GRAVITRE_JOINED_SOURCE_SHA"],
                "entry": "signed_pcm_websocket", "providerMode": "synthetic",
                "runId": run_id, "decisionId": voice_choice.decision_id,
                "freshLineageProcesses": True, "separateApprovalVotes": 1,
                "externalFixtureEffects": 1, "independentReadback": True,
                "independentFixtureMeasurementAdmitted": True, "outboxDeliveryDeduplicated": True,
                "productionLearningEnabled": False,
            }, sort_keys=True) + "\n", encoding="utf-8")
    if voice_joined and not voice_consume:
        final_output = os.getenv("GRAVITRE_VOICE_PLAY_FINAL_EVIDENCE")
        if final_output:
            Path(final_output).write_text(json.dumps({
                "schema": "gravitre.voice-play-verified.v1",
                "sourceSha": os.environ["GRAVITRE_JOINED_SOURCE_SHA"], "providerMode": "synthetic",
                "pending": dto, "completed": final_dto, "separateApprovalVotes": 1,
                "independentReadback": True, "externalFixtureEffects": 1,
                "nexusAdmission": "rejected_no_governed_measurement", "outboxDeliveryDeduplicated": True,
            }, sort_keys=True) + "\n", encoding="utf-8")
    if approve_write and agent_handoff:
        from tests.master_qa.core_nexus_receipt_proof import (
            prove_observed_handoff_claim_order, prove_provider_retention_at_eligibility,
        )

        completed_run = repository.get_run_with_steps(client, ORG, run_id, "synthetic")

        def pending_write():
            row = repository.create_execute_run(
                client=client, org_id=ORG, workflow_id=workflow_id,
                triggered_by=member[0]["user_id"], definition_snapshot=definition, parameters={},
                run_hash=completed_run["run_hash"], status="pending_approval",
                approval_status="pending_approval", required_approvals=1, approver_roles=["admin"],
                environment_name="synthetic", workflow_version_id=completed_run["workflow_version_id"],
            )
            source_step, = completed_run["steps"]
            step = repository.create_step(
                client, row["id"], ORG, source_step["step_id"], 0, "Claim contention", "invoke_tool",
            )
            return dict(run_id=row["id"], step_row_id=step["id"], action_key="hubspot.contacts.create")

        for rollback_first in (False, True):
            claim_decision = await confirm_original_offline_recommendation(
                replace(original_decision, decision_id=str(uuid4())), ORG, monkeypatch, pg,
            )
            prove_observed_handoff_claim_order(
                pg, claim_decision, pending_write(), pending_write(), grant_id, rollback_first=rollback_first,
            )
        assert vendor.call_count == receiver.writes == 1
        print("NEXUS_PROVIDER_CLAIM_CONTENTION=commit_and_rollback_verified")
        prove_provider_retention_at_eligibility(pg, original_decision, run_id, expires_at)
        print("NEXUS_PROVIDER_RETENTION_ELIGIBILITY=commit_and_rollback_verified")
