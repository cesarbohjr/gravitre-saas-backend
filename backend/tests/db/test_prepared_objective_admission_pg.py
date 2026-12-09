"""Provider-free admission through the real Goal, Play and workflow routers."""
from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID

import pytest

from tests.db.pg_harness import requires_pg
from tests.master_qa.canonical_pg_repository import PgRepositoryClient, canonical_pg_cluster
from tests.services.test_objective_approval_binding import ACTOR, CONN, ENV, GOAL, OLD, PLAN


@pytest.mark.asyncio
@requires_pg
@pytest.mark.parametrize("stale", [False, True])
async def test_confirmed_objective_persists_one_sealed_pending_run(monkeypatch, stale):
    from app.marketplace.marketplace3.msp_service_desk import build_msp_service_desk_outcome_pack_config
    from app.routers import goals, plays, workflows
    from app.services import objective_capability_binding as binding, objective_capability_composer as composer
    from app.services.workflow_approval_scope import definition_digest_matches
    from app.workflows import repository

    from tests.db.test_domain_event_outbox_pg import ORG

    workflow_id = str(UUID(int=40))
    version_id = str(UUID(int=41))
    member = ({"user_id": ACTOR}, ORG, "admin")
    settings = SimpleNamespace(
        app_env="test", core_trusted_play_delivery_enabled=True, disable_connectors=True,
        domain_adaptive_learning_enabled=False, outcome_learning_handler_enabled=False,
        nexus_durable_core_handoff_enabled=False, core_partial_play_step_outcomes_enabled=False,
        supabase_url="http://127.0.0.1:12345", policy_allowed_envs="", policy_max_steps=0,
        policy_max_runtime_seconds=0,
    )
    plan = deepcopy(PLAN)
    scope = {**plan["estimated_impact"]["capabilityInputBinding"]["scope"],
             "org_id": ORG, "environment_name": "synthetic", "play_key": "sla-rescue"}
    plan.update(org_id=ORG, proposed_steps=[{"playKey": "sla-rescue"}])
    plan["estimated_impact"]["capabilityInputBinding"]["scope"] = scope
    objective = {"success_metrics": {"contract": {"environmentId": ENV}}, "plan": plan}
    template = next(item for item in build_msp_service_desk_outcome_pack_config()["plays"]
                    if item["key"] == "sla-rescue")
    definition = {"schema_version": "2025.1", "name": "SLA Rescue", "steps": template["workflow_steps"]}

    with canonical_pg_cluster() as pg:
        pg.psql(f"""
            CREATE TABLE public.environments (id uuid PRIMARY KEY, org_id uuid, name text, is_active boolean);
            ALTER TABLE public.workflow_runs ADD COLUMN IF NOT EXISTS environment_id uuid;
            INSERT INTO public.environments (id, org_id, name, is_active)
              VALUES ('{ENV}', '{ORG}', 'synthetic', true)
              ON CONFLICT (id) DO UPDATE SET is_active=true;
            CREATE TABLE public.goals (id uuid PRIMARY KEY, org_id uuid, status text);
            INSERT INTO public.goals VALUES ('{GOAL}', '{ORG}', 'planned');
            INSERT INTO public.workflows (id, org_id, name)
              VALUES ('{workflow_id}', '{ORG}', 'SLA Rescue');
        """)
        client = PgRepositoryClient(pg)

        # Upstream discovery and external projections are deterministic.
        # Play claim, workflow insert, step inserts and replay are real SQL.
        for target, funcs in (
            (goals, {"shared_service_client": lambda *_: client}),
            (composer, {
                "load_objective": lambda *_: objective,
                "org_context": lambda *_a, **_k: {"playInstallations": {}},
                "execution_requests": lambda *_: [{
                    "playKey": "sla-rescue", "installationId": OLD,
                    "state": "runnable", "capabilityVendors": {},
                }],
            }),
            (binding, {
                "load_objective": lambda *_: objective,
                "_scope_for_freshservice": lambda *_: binding._ConnectorScope(
                    "2026-12-08T00:00:00+00:00" if stale else "2026-12-07T00:00:00+00:00", 7, 9),
            }),
            (plays, {
                "get_supabase_client": lambda *_: client,
                "_load_installation": lambda *_a, **_k: {"id": OLD, "operating_mode": "ACT WITH APPROVAL"},
                "connected_vendors": lambda *_: {"freshservice"},
                "resolve_play_readiness": lambda *_a, **_k: SimpleNamespace(act_with_approval_ready=True),
                "_observed_signals": lambda *_: set(),
                "list_play_workflow_bindings": lambda *_: [{"workflowId": workflow_id}],
                "get_workflow_def": lambda *_: {"id": workflow_id},
                "resolve_policy": lambda *_: (1, ["admin"]),
                "write_audit_event": lambda *_a, **_k: None,
            }),
            (workflows, {
                "get_supabase_client": lambda *_: client,
                "get_plan_for_org": lambda *_: {"features": {"approvals": True}},
                "get_workflow_def": lambda *_: {"id": workflow_id},
                "play_binding_for_workflow": lambda *_a, **_k: {"key": "sla-rescue", "version": "1"},
                "validate_execute_steps": lambda *_: None,
                "enrich_vertical_workflow_parameters": lambda _o, _w, params, _wf, **_k: params,
                "resolve_policy": lambda *_: (1, ["admin"]),
                "get_user_role": lambda *_: "admin",
                "check_concurrency": lambda *_a, **_k: None,
                "evaluate_policy": lambda *_: SimpleNamespace(
                    allowed=True, required_approvals=1, approver_roles=["admin"], approval_floor_applied=False),
                "require_feature": lambda *_: None,
                "_record_workflow_run_usage": lambda *_: None,
                "emit_execute_created": lambda *_: None,
                "emit_execute_pending_approval": lambda *_: None,
            }),
        ):
            for name, replacement in funcs.items():
                monkeypatch.setattr(target, name, replacement)
        active = lambda *_: {"id": version_id, "definition": definition}
        monkeypatch.setattr(workflows, "get_active_workflow_version", active)
        monkeypatch.setattr(repository, "get_active_workflow_version", active)
        monkeypatch.setattr("app.workflows.definition_resolver.resolve_executable_definition",
                            lambda _c, _o, _w, value, _e: value)
        monkeypatch.setattr("app.services.vertical_workflow_helper.enrich_vertical_workflow_parameters", lambda *_a, **_k: {})
        monkeypatch.setattr("app.services.work_loop_links.resolve_run_links", lambda *_a, **_k: (None, None))
        monkeypatch.setattr("app.services.org_approval_rules.required_approvals_for_definition", lambda *_: 1)
        monkeypatch.setattr("app.services.approval_record_service.sync_workflow_pending_approval", lambda *_a, **_k: None)
        monkeypatch.setattr("app.services.notification_emitter.emit_notification", lambda *_a, **_k: None)

        result = await goals.execute_objective(GOAL, member, "synthetic", settings, idempotency_key="sla-admission")
        if stale:
            assert not result["started"]
            assert "scope changed" in result["steps"][0]["reason"]
            assert pg.value("SELECT count(*) FROM public.play_runs") == "0"
            assert pg.value("SELECT count(*) FROM public.workflow_runs") == "0"
            return

        assert result["started"] == ["sla-rescue"], result
        assert pg.value("SELECT status FROM public.goals") == "active"
        run = client.table("workflow_runs").select("*").eq("org_id", ORG).execute().data[0]
        assert run["status"] == "pending_approval"
        assert run["environment_id"] == ENV
        assert run["parameters"]["play"]["objective_id"] == GOAL
        assert definition_digest_matches(run["parameters"]["approval_scope"], run["definition_snapshot"])
        marker = run["definition_snapshot"]["_core_objective_binding"]
        assert marker["arguments"] == {"connector_id": CONN, "ticket_id": 42, "status": 4}
        replay = await goals.execute_objective(GOAL, member, "synthetic", settings, idempotency_key="sla-admission")
        assert replay["steps"][0]["state"] == "existing_execution"
        assert replay["steps"][0]["playRunId"] == result["steps"][0]["playRunId"]
        assert pg.value("SELECT count(*) FROM public.workflow_runs") == "1"
        assert pg.value("SELECT count(*) FROM public.play_runs") == "1"
