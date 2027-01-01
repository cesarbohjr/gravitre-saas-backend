"""Unattended continuation reaches the canonical pending-approval run once, and only on valid consent."""
import asyncio
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.routers import goals, plays, workflows
from app.services import objective_capability_composer as composer
from app.services import objective_continuation as continuation
from app.workflows import repository
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import (
    ACTOR,
    DDL,
    ENV,
    GOAL,
    INSTALL,
    ORG,
    OTHER,
    PLAN,
    VERSION,
    WF,
    Query,
    registration_dependencies,
)

SECOND = "00000000-0000-0000-0000-00000000005e"
MEMBERS = "CREATE TABLE organization_members(org_id uuid, user_id uuid, role text);"


def _patch_execute_path(monkeypatch, client, audits):
    definition = {"name": "Synthetic", "steps": [
        # An unattended start needs an evidence read that stops the run when it finds nothing.
        {"id": "read", "name": "Read", "type": "invoke_tool",
         "config": {"action": "hubspot.deals.list", "require_records": True}},
        {"id": "write", "name": "Write", "type": "invoke_tool", "config": {"action": "hubspot.deals.update"}},
    ]}
    active = lambda *_: {"id": VERSION, "definition": definition}
    for module, replacements in (
        (goals, {"shared_service_client": lambda *_: client}),
        # Continuation re-applies the Play start preflight on the installed Play before any start.
        (composer, {"org_context": lambda *_a, **_k: {"playInstallations": {
                        "sla-rescue": {"id": INSTALL, "operating_mode": "ACT WITH APPROVAL"}}},
                    "execution_requests": lambda *_: [{"playKey": "sla-rescue", "installationId": INSTALL,
                                                           "state": "runnable", "capabilityVendors": {}}]}),
        (plays, {"get_supabase_client": lambda *_: client,
                 "_load_installation": lambda *_a, **_k: {"operating_mode": "ACT WITH APPROVAL"},
                 "connected_vendors": lambda *_: set(),
                 "resolve_play_readiness": lambda *_a, **_k: SimpleNamespace(act_with_approval_ready=True),
                 "_observed_signals": lambda *_: set(), "list_play_workflow_bindings": lambda *_: [{"workflowId": WF}],
                 "get_workflow_def": lambda *_: {"id": WF}, "resolve_policy": lambda *_: (1, ["admin"]),
                 "write_audit_event": lambda *_a, **_k: None}),
        (workflows, {"get_supabase_client": lambda *_: client, "get_plan_for_org": lambda *_: {},
                     "get_workflow_def": lambda *_: {"id": WF},
                     "stored_play_binding": lambda *_a, **_k: {"key": "sla-rescue", "version": "1"},
                     "get_active_workflow_version": active, "validate_definition": lambda d: d,
                     "validate_execute_steps": lambda *_: None,
                     "enrich_vertical_workflow_parameters": lambda _o, _w, p, *_a, **_k: p,
                     "resolve_policy": lambda *_: (1, ["admin"]), "get_user_role": lambda *_: "admin",
                     "check_concurrency": lambda *_a, **_k: None, "require_feature": lambda *_: None,
                     "evaluate_policy": lambda *_: SimpleNamespace(allowed=True, required_approvals=1,
                                                                  approver_roles=["admin"], approval_floor_applied=False),
                     **dict.fromkeys(["_record_workflow_run_usage", "emit_execute_created",
                                      "emit_execute_pending_approval"], lambda *_a, **_k: None)}),
        (repository, {"get_active_workflow_version": active, "mirror_legacy_run_to_contract": lambda *_: None}),
    ):
        for name, value in replacements.items():
            monkeypatch.setattr(module, name, value)
    for path, fn in {
        "app.workflows.definition_resolver.resolve_executable_definition": lambda _c, _o, _w, v, _e: v,
        "app.services.vertical_workflow_helper.enrich_vertical_workflow_parameters": lambda *_a, **_k: {},
        "app.services.work_loop_links.resolve_run_links": lambda *_a, **_k: (None, None),
        "app.services.org_approval_rules.required_approvals_for_definition": lambda *_, **_k: 1,
        "app.services.workflow_approval_scope.persist_run_approval_scope": lambda *_: None,
        "app.services.approval_record_service.sync_workflow_pending_approval": lambda *_a, **_k: None,
        "app.services.notification_emitter.emit_notification": lambda *_a, **_k: None,
        "app.workflows.audit.write_audit_event": lambda _c, org, actor, action, rtype, rid, meta=None: audits.append(
            (org, actor, action, rtype, str(rid), meta)),
    }.items():
        monkeypatch.setattr(path, fn)


@requires_pg
@pytest.mark.parametrize("change", ["none", "member_removed", "now_viewer", "workspace_changed",
                                    "consent_other_workspace", "no_consent", "draft", "manual_by_other"])
def test_continuation_runs_once_on_valid_consent(monkeypatch, change):
    with pg_cluster(DDL, MEMBERS, *registration_dependencies(),
                    (MIGRATIONS / "20261210004000_observed_pending_step_registration.sql").read_text(),
                    (MIGRATIONS / "20261206202000_bind_workflow_run_environment_at_insert.sql").read_text()) as pg, \
            psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
        db.execute("INSERT INTO organization_members VALUES (%s,%s,%s)",
                   (ORG, ACTOR, "viewer" if change == "now_viewer" else "member"))
        if change == "member_removed":
            db.execute("DELETE FROM organization_members")
        consent = continuation.consent_record(ACTOR, OTHER if change == "consent_other_workspace" else ENV)
        metrics = {"contract": {"environmentId": ENV}, **({} if change == "no_consent" else {"continuation": consent})}
        db.execute("INSERT INTO goals VALUES (%s,%s,%s,%s,%s)",
                   (GOAL, ORG, composer.GOAL_CATEGORY, Jsonb(metrics), "draft" if change == "draft" else "active"))
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,%s)",
                   (PLAN, ORG, GOAL, Jsonb({"environmentId": ENV}), Jsonb([{"playKey": "sla-rescue"}])))
        if change == "workspace_changed":
            db.execute("UPDATE environments SET is_active=false")
            db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (OTHER, ORG))

        def unexpected_rpc(name, *_a, **_k):
            raise AssertionError(f"Unexpected RPC: {name}")
        client = SimpleNamespace(table=lambda t: Query(db, t, lambda: None), rpc=unexpected_rpc)
        # Continuation is opt-in per deployment: the event flag, and a second one for the schedule.
        settings = SimpleNamespace(policy_allowed_envs="", policy_max_steps=0, policy_max_runtime_seconds=0,
                                   objective_initial_continuation_enabled=True,
                                   objective_scheduled_continuation_enabled=True)
        audits = []
        _patch_execute_path(monkeypatch, client, audits)

        if change == "manual_by_other":
            # Another member presses Execute first; the revision slot is shared.
            db.execute("INSERT INTO organization_members VALUES (%s,%s,'member')", (ORG, SECOND))
            manual = asyncio.run(goals.execute_objective(
                GOAL, member=({"user_id": SECOND}, ORG, "member"), environment_name="synthetic",
                settings=settings, idempotency_key=None, reviewer=None, body=None))
            assert manual["started"] == ["sla-rescue"], manual
        first = asyncio.run(continuation.continue_objective(client, settings, ORG, GOAL, trigger="event"))
        second = asyncio.run(continuation.continue_due_objectives(client, settings, ORG))
        runs = db.execute("SELECT status, approval_status, environment_id::text, triggered_by::text, "
                          "parameters->'play'->>'plan_revision_id', parameters->'play'->>'decision_id' FROM workflow_runs").fetchall()
        recorded = [a for a in audits if a[2] == continuation.AUDIT_ACTION]
        if change == "manual_by_other":
            assert first["outcome"] == "already_continued", first
            assert second == {"scanned": 1, "started": 0}
            assert len(runs) == 1 and runs[0][3] == SECOND
            assert db.execute("SELECT count(*), min(created_by::text) FROM play_runs").fetchone() == (1, SECOND)
        elif change == "none":
            assert first["outcome"] == "started", first
            assert first["started"] == ["sla-rescue"] and first["revisionId"] == PLAN
            # The second continuation (schedule) finds the revision's execution and starts nothing.
            assert second == {"scanned": 1, "started": 0}
            from app.services.objective_decision_lineage import plan_decision_id
            decision = plan_decision_id(org_id=ORG, objective_id=GOAL, revision_id=PLAN, step_key="sla-rescue")
            assert runs == [("pending_approval", "pending_approval", ENV, ACTOR, PLAN, decision)]
            assert db.execute("SELECT count(*), min(created_by::text) FROM play_runs").fetchone() == (1, ACTOR)
            assert [(a[1], a[3], a[4], a[5]["trigger"], a[5]["outcome"]) for a in recorded] == [
                (ACTOR, "goal", GOAL, "event", "started"), (ACTOR, "goal", GOAL, "schedule", "already_continued")]
        else:
            assert runs == []
            assert db.execute("SELECT count(*) FROM play_runs").fetchone() == (0,)
            expected = {"member_removed": "consent_invalid", "now_viewer": "consent_invalid",
                        "workspace_changed": "consent_invalid", "consent_other_workspace": "no_consent",
                        "no_consent": "no_consent", "draft": "objective_not_active"}[change]
            assert first["outcome"] == expected, first
            if expected == "no_consent":
                assert recorded == [] and second == {"scanned": 0, "started": 0}
            else:
                assert {a[5]["outcome"] for a in recorded} == {expected}
