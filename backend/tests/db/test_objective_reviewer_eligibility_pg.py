"""Objective run approval: scoped reviewer selection and point-of-use eligibility.

Synthetic only. A real Objective run row is opened with the registered
repository writer (``create_execute_run`` with the Objective environment), then
approved through the registered ``POST /api/workflows/runs/{id}/approve``
handler over a disposable PostgreSQL. Only the step engine is replaced, by a
recorder: reaching it means the run was claimed for dispatch, which is not an
outcome and is never counted as one here. The recorder models the substituted
engine's terminal persistence so the HTTP route reads the actual durable row.
"""
from types import SimpleNamespace
from uuid import UUID

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.routers import workflows
from app.workflows import repository
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, Query, ACTOR, ENV, GOAL, ORG, PLAN, WF

REVIEWER, SECOND, MEMBER, OUTSIDER, NEWER = (str(UUID(int=i)) for i in range(101, 106))
SCHEMA = """
CREATE TABLE organizations(id uuid PRIMARY KEY, settings jsonb);
CREATE TABLE organization_members(org_id uuid, user_id uuid, role text);
CREATE TABLE run_approvals(run_id uuid, org_id uuid, approver_id uuid, status text, comment text,
    UNIQUE(run_id, approver_id));
"""
ATOMIC_CLAIM = (MIGRATIONS / "20261211090000_objective_atomic_reviewer_claim.sql").read_text()
WRITE = {"id": "write-1", "name": "Write", "type": "invoke_tool",
         "config": {"action": "freshservice.tickets.update_status"}}


def _rpc(db):
    """The registered service-role RPC, executed on the disposable database."""
    def call(name, args):
        assert name == "claim_objective_run"
        row = db.execute("SELECT public.claim_objective_run(%s,%s,%s,%s)",
                         (args["p_org_id"], args["p_run_id"], args["p_capable_roles"], Jsonb(args["p_role_settings"])))
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=row.fetchone()[0]))
    return call


def _persist_substituted_execution_status(db, org_id, run_id, status, *, approval_status="approved"):
    """Fixture boundary only: the substituted engine must persist its terminal state.

    Leave the independently recorded approval untouched, including revocation.
    The actual approval route reads this scoped database row, not the tuple.
    """
    assert status in {"completed", "failed"}
    persisted = db.execute(
        "UPDATE workflow_runs SET status=%s WHERE id=%s AND org_id=%s "
        "AND status='running' AND approval_status=%s RETURNING status, approval_status",
        (status, run_id, org_id, approval_status),
    ).fetchone()
    assert persisted == (status, approval_status)
    return status


def _capability(_client, _org, role, capability):
    # Synthetic matrix: members may approve writes in general, so only the
    # run's approver-role snapshot can exclude them.
    return capability == "approve_writes" and role in {"owner", "admin", "member"}


@requires_pg
@pytest.mark.parametrize("case", [
    "eligible", "requester", "role_not_selected", "outsider", "withdrawn", "demoted",
    "prepared_current", "prepared_stale", "claim_unavailable",
])
def test_objective_approval_requires_eligible_distinct_reviewer(case, monkeypatch):
    with pg_cluster(DDL, SCHEMA, ATOMIC_CLAIM) as pg, psycopg.connect(
            host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        db.execute("INSERT INTO organizations VALUES (%s, NULL)", (ORG,))
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
        for user, role in ((ACTOR, "admin"), (REVIEWER, "admin"), (SECOND, "admin"), (MEMBER, "member")):
            db.execute("INSERT INTO organization_members VALUES (%s,%s,%s)", (ORG, user, role))
        # The outsider is an admin of a different workspace only.
        db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ENV, OUTSIDER))
        db.execute("INSERT INTO goals VALUES (%s,%s,'objective',%s,'active')",
                   (GOAL, ORG, Jsonb({"contract": {"environmentId": ENV}})))
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps,created_at) "
                   "VALUES (%s,%s,%s,%s,'[]','2026-12-10')", (PLAN, ORG, GOAL, Jsonb({"revision": 1, "environmentId": ENV})))

        client = SimpleNamespace(table=lambda t: Query(db, t, lambda: None), rpc=_rpc(db))
        noop = lambda *_a, **_k: None
        for name in ("emit_execute_approval_recorded", "emit_execute_approved", "emit_execute_started",
                     "emit_execute_rejected", "require_feature"):
            monkeypatch.setattr(workflows, name, noop)
        monkeypatch.setattr(workflows, "get_supabase_client", lambda _: client)
        monkeypatch.setattr(workflows, "get_plan_for_org", lambda *_: {})
        monkeypatch.setattr(workflows, "has_capability", _capability)
        monkeypatch.setattr(repository, "mirror_legacy_run_to_contract", noop)
        monkeypatch.setattr("app.services.approval_record_service.finalize_contract_approval", noop)
        monkeypatch.setattr("app.services.transparency_service.record_human_override", noop)
        dispatched = []

        def step_engine(_settings, org, actor, run_id, *_rest):
            assert db.execute("SELECT status, approval_status FROM workflow_runs WHERE id=%s",
                              (run_id,)).fetchone() == ("running", "approved")
            dispatched.append((org, actor, run_id))
            return _persist_substituted_execution_status(db, org, run_id, "completed"), [], [], False
        monkeypatch.setattr(workflows, "execute_workflow_steps", step_engine)

        definition = {"name": "Synthetic", "steps": [WRITE]}
        if case.startswith("prepared"):
            definition["_core_objective_binding"] = {"version": 1, "scope": {
                "org_id": ORG, "environment_id": ENV, "objective_id": GOAL, "revision_id": PLAN}}
        required = 2 if case in ("withdrawn", "demoted") else 1
        run = repository.create_execute_run(
            client, ORG, WF, ACTOR, definition, {"_core_objective_environment": ENV}, "hash",
            "pending_approval", "pending_approval", required, ["admin", "owner"],
            environment_name="synthetic", objective_environment_id=ENV,
        )
        run_id = str(run["id"])
        repository.create_step(client, run_id, ORG, WRITE["id"], 0, WRITE["name"], WRITE["type"])  # As every start does.

        app = FastAPI()
        app.include_router(workflows.router)
        current = {"user_id": REVIEWER}
        app.dependency_overrides.update({
            workflows.get_current_user: lambda: dict(current),
            workflows.get_org_context: lambda: ORG,
            workflows.get_environment_context: lambda: "synthetic",
            workflows.get_settings: lambda: SimpleNamespace(disable_execute=False, disable_connectors=False),
        })
        http = TestClient(app)

        def approve(user):
            current["user_id"] = user
            return http.post(f"/api/workflows/runs/{run_id}/approve", json={})

        def state():
            return db.execute("SELECT status, approval_status FROM workflow_runs WHERE id=%s", (run_id,)).fetchone()

        def approvals():
            return {r[0] for r in db.execute("SELECT approver_id::text FROM run_approvals WHERE run_id=%s", (run_id,))}

        pending = ("pending_approval", "pending_approval")
        if case in ("eligible", "prepared_current"):
            response = approve(REVIEWER)
            assert response.status_code == 200, response.text
            assert response.json()["status"] == "completed" and response.json()["approvals_received"] == 1
            assert response.json()["approval_status"] == "approved"
            assert dispatched == [(ORG, REVIEWER, run_id)] and state() == ("completed", "approved")
            return

        if case in ("requester", "role_not_selected"):
            user, reason = (ACTOR, "requester") if case == "requester" else (MEMBER, "role_not_selected")
            response = approve(user)
            assert response.status_code == 403, response.text
            assert response.json()["detail"]["code"] == "objective_reviewer_ineligible"
            assert response.json()["detail"]["reason"] == reason
            assert approvals() == set() and state() == pending and not dispatched
            # A distinct, selected reviewer can still decide the same run.
            assert approve(REVIEWER).status_code == 200 and dispatched == [(ORG, REVIEWER, run_id)]
            return

        if case == "outsider":
            # Membership elsewhere does not authorize this workspace's run.
            response = approve(OUTSIDER)
            assert response.status_code in (403, 500), response.text
            assert approvals() == set() and state() == pending and not dispatched
            return

        if case in ("withdrawn", "demoted"):
            first = approve(REVIEWER)
            assert first.status_code == 200 and first.json()["approvals_received"] == 1, first.text
            if case == "withdrawn":
                db.execute("DELETE FROM organization_members WHERE org_id=%s AND user_id=%s", (ORG, REVIEWER))
            else:
                db.execute("UPDATE organization_members SET role='member' WHERE org_id=%s AND user_id=%s", (ORG, REVIEWER))
            second = approve(SECOND)
            assert second.status_code == 200, second.text
            # Two approvals are recorded, but only one reviewer is still eligible.
            assert approvals() == {REVIEWER, SECOND}
            assert second.json()["status"] == "pending_approval" and second.json()["approvals_received"] == 1
            assert state() == pending and not dispatched
            return

        if case == "claim_unavailable":
            # Without the atomic database claim the route does not fall back to
            # an unchecked claim: the approval is recorded and the run stays pending.
            def unavailable(*_a, **_k):
                raise RuntimeError("function public.claim_objective_run does not exist")
            client.rpc = unavailable
            response = approve(REVIEWER)
            assert response.status_code == 200, response.text
            assert response.json()["status"] == "pending_approval"
            assert response.json()["reason"]["code"] == "objective_atomic_claim_unavailable"
            assert approvals() == {REVIEWER} and state() == pending and not dispatched
            return

        assert case == "prepared_stale"
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps,created_at) "
                   "VALUES (%s,%s,%s,%s,'[]','2026-12-11')", (NEWER, ORG, GOAL, Jsonb({"revision": 2, "environmentId": ENV})))
        response = approve(REVIEWER)
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "pending_approval"
        assert response.json()["reason"]["code"] == "objective_revision_changed"
        assert state() == pending and not dispatched


@requires_pg
def test_non_objective_run_keeps_existing_approval_behaviour(monkeypatch):
    """The generic approval path is unchanged: the requester may still approve a non-Objective run."""
    with pg_cluster(DDL, SCHEMA, ATOMIC_CLAIM) as pg, psycopg.connect(
            host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        db.execute("INSERT INTO organizations VALUES (%s, NULL)", (ORG,))
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
        db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ORG, ACTOR))
        client = SimpleNamespace(table=lambda t: Query(db, t, lambda: None), rpc=_rpc(db))
        noop = lambda *_a, **_k: None
        for name in ("emit_execute_approval_recorded", "emit_execute_approved", "emit_execute_started", "require_feature"):
            monkeypatch.setattr(workflows, name, noop)
        monkeypatch.setattr(workflows, "get_supabase_client", lambda _: client)
        monkeypatch.setattr(workflows, "get_plan_for_org", lambda *_: {})
        monkeypatch.setattr(workflows, "has_capability", _capability)
        monkeypatch.setattr(repository, "mirror_legacy_run_to_contract", noop)
        monkeypatch.setattr("app.services.approval_record_service.finalize_contract_approval", noop)
        monkeypatch.setattr("app.services.transparency_service.record_human_override", noop)
        def step_engine(_settings, org, actor, run_id, *_rest):
            assert (org, actor) == (ORG, ACTOR)
            assert db.execute("SELECT status, approval_status FROM workflow_runs WHERE id=%s AND org_id=%s",
                              (run_id, ORG)).fetchone() == ("running", "approved")
            return _persist_substituted_execution_status(db, org, run_id, "completed"), [], [], False

        monkeypatch.setattr(workflows, "execute_workflow_steps", step_engine)
        run = repository.create_execute_run(
            client, ORG, WF, ACTOR, {"steps": [WRITE]}, {}, "hash", "pending_approval", "pending_approval",
            1, ["admin"], environment_name="synthetic")
        repository.create_step(client, str(run["id"]), ORG, WRITE["id"], 0, WRITE["name"], WRITE["type"])
        app = FastAPI()
        app.include_router(workflows.router)
        app.dependency_overrides.update({
            workflows.get_current_user: lambda: {"user_id": ACTOR},
            workflows.get_org_context: lambda: ORG,
            workflows.get_environment_context: lambda: "synthetic",
            workflows.get_settings: lambda: SimpleNamespace(disable_execute=False, disable_connectors=False),
        })
        response = TestClient(app).post(f"/api/workflows/runs/{run['id']}/approve", json={})
        assert response.status_code == 200 and response.json()["status"] == "completed", response.text
        assert response.json()["approval_status"] == "approved"
        assert db.execute("SELECT status, approval_status FROM workflow_runs WHERE id=%s AND org_id=%s",
                          (run["id"], ORG)).fetchone() == ("completed", "approved")
