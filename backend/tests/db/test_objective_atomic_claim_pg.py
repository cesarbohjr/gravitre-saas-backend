"""public.claim_objective_run on disposable PostgreSQL: eligibility, revision and claim are one transaction.

Synthetic only. The schema is the minimum the function reads, with the
real foreign key from goal_plans to goals. The migration is applied to a
throwaway cluster only; it is source-only for every managed environment.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace
from uuid import UUID

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg

ORG, OTHER_ORG, RUN, GOAL, PLAN, NEWER, REQUESTER, REVIEWER, SECOND, VIEWER = (
    str(UUID(int=i)) for i in range(301, 311))
ATOMIC_CLAIM = (MIGRATIONS / "20261211090000_objective_atomic_reviewer_claim.sql").read_text()
SCHEMA = """
CREATE ROLE service_role; CREATE ROLE anon; CREATE ROLE authenticated;
CREATE TABLE organizations(id uuid PRIMARY KEY, settings jsonb NOT NULL DEFAULT '{}');
CREATE TABLE organization_members(org_id uuid REFERENCES organizations(id), user_id uuid, role text,
    PRIMARY KEY (org_id, user_id));
CREATE TABLE goals(id uuid PRIMARY KEY, org_id uuid, category text, success_metrics jsonb, status text);
CREATE TABLE goal_plans(id uuid PRIMARY KEY, org_id uuid, goal_id uuid REFERENCES goals(id) ON DELETE CASCADE,
    estimated_impact jsonb NOT NULL DEFAULT '{}', proposed_steps jsonb, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE workflow_runs(id uuid PRIMARY KEY, org_id uuid, status text, approval_status text,
    triggered_by uuid, required_approvals int, approver_roles text[], parameters jsonb, definition_snapshot jsonb);
CREATE TABLE run_approvals(id uuid PRIMARY KEY DEFAULT gen_random_uuid(), run_id uuid REFERENCES workflow_runs(id),
    org_id uuid, approver_id uuid, status text, UNIQUE(run_id, approver_id));
"""
CAPABLE = ["admin", "owner"]


def _connect(pg):
    return psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True)


def _seed(db, *, prepared=True, required=1, approvers=(REVIEWER,), roles=("admin", "owner")):
    db.execute("INSERT INTO organizations VALUES (%s, '{}'), (%s, '{}')", (ORG, OTHER_ORG))
    for user, role in ((REQUESTER, "admin"), (REVIEWER, "admin"), (SECOND, "admin"), (VIEWER, "viewer")):
        db.execute("INSERT INTO organization_members VALUES (%s,%s,%s)", (ORG, user, role))
    db.execute("INSERT INTO goals VALUES (%s,%s,'objective',%s,'active')",
               (GOAL, ORG, Jsonb({"contract": {"environmentId": "env"}})))
    db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,created_at) VALUES (%s,%s,%s,%s,'2026-12-10')",
               (PLAN, ORG, GOAL, Jsonb({"revision": 1})))
    definition = {"steps": []}
    if prepared:
        definition["_core_objective_binding"] = {"version": 1, "scope": {
            "org_id": ORG, "objective_id": GOAL, "revision_id": PLAN}}
    db.execute("INSERT INTO workflow_runs VALUES (%s,%s,'pending_approval','pending_approval',%s,%s,%s,%s,%s)",
               (RUN, ORG, REQUESTER, required, list(roles), Jsonb({"_core_objective_environment": "env"}),
                Jsonb(definition)))
    for user in approvers:
        db.execute("INSERT INTO run_approvals(run_id,org_id,approver_id,status) VALUES (%s,%s,%s,'approved')",
                   (RUN, ORG, user))


def _claim(db, *, capable=CAPABLE, settings=None):
    return db.execute("SELECT public.claim_objective_run(%s,%s,%s,%s)",
                      (ORG, RUN, capable, Jsonb(settings or {}))).fetchone()[0]


def _state(db):
    return db.execute("SELECT status, approval_status FROM workflow_runs WHERE id=%s", (RUN,)).fetchone()


PENDING = ("pending_approval", "pending_approval")


def test_eligible_reviewer_claims_once():
    with pg_cluster(SCHEMA, ATOMIC_CLAIM) as pg, _connect(pg) as db:
        _seed(db)
        assert _claim(db) == {"claimed": True, "reason": None, "eligible": 1, "required": 1}
        assert _state(db) == ("running", "approved")
        # The claim is single-use: a replay finds nothing pending.
        assert _claim(db) == {"claimed": False, "reason": "not_pending"}


@pytest.mark.parametrize("case, expected", [
    ("requester_only", "approvals_not_eligible"),
    ("role_not_selected", "approvals_not_eligible"),
    ("not_capable", "approvals_not_eligible"),
    ("withdrawn", "approvals_not_eligible"),
    ("demoted", "approvals_not_eligible"),
    ("other_workspace_member", "approvals_not_eligible"),
    ("stale_revision", "objective_revision_changed"),
    ("objective_removed", "objective_revision_changed"),
    ("role_permissions_changed", "role_permissions_changed"),
    ("not_objective_run", "not_objective_run"),
])
def test_refusals_leave_the_run_pending(case, expected):
    with pg_cluster(SCHEMA, ATOMIC_CLAIM) as pg, _connect(pg) as db:
        kwargs = {}
        if case == "requester_only":
            kwargs["approvers"] = (REQUESTER,)
        elif case == "role_not_selected":
            kwargs["roles"] = ("owner",)
        _seed(db, **kwargs)
        capable, settings = CAPABLE, None
        if case == "not_capable":
            capable = ["owner"]
        elif case == "withdrawn":
            db.execute("DELETE FROM organization_members WHERE user_id=%s", (REVIEWER,))
        elif case == "demoted":
            db.execute("UPDATE organization_members SET role='viewer' WHERE user_id=%s", (REVIEWER,))
        elif case == "other_workspace_member":
            db.execute("DELETE FROM organization_members WHERE user_id=%s", (REVIEWER,))
            db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (OTHER_ORG, REVIEWER))
        elif case == "stale_revision":
            db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,created_at) "
                       "VALUES (%s,%s,%s,%s,'2026-12-11')", (NEWER, ORG, GOAL, Jsonb({"revision": 2})))
        elif case == "objective_removed":
            db.execute("DELETE FROM goals WHERE id=%s", (GOAL,))
        elif case == "role_permissions_changed":
            db.execute("UPDATE organizations SET settings=%s WHERE id=%s",
                       (Jsonb({"role_permissions": {"roles": []}}), ORG))
        elif case == "not_objective_run":
            db.execute("UPDATE workflow_runs SET parameters='{}' WHERE id=%s", (RUN,))
        assert _claim(db, capable=capable, settings=settings)["reason"] == expected
        assert _state(db) == PENDING


def test_unprepared_objective_run_needs_no_revision():
    with pg_cluster(SCHEMA, ATOMIC_CLAIM) as pg, _connect(pg) as db:
        _seed(db, prepared=False)
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,created_at) "
                   "VALUES (%s,%s,%s,%s,'2026-12-11')", (NEWER, ORG, GOAL, Jsonb({"revision": 2})))
        assert _claim(db)["claimed"] is True


def _claim_in_thread(pg):
    result = {}

    def run():
        with _connect(pg) as conn:
            result["value"] = _claim(conn)
    thread = threading.Thread(target=run)
    thread.start()
    return thread, result


def _wait_until_blocked(db, thread):
    # The claim is blocked on a row lock held by the other transaction.
    for _ in range(200):
        waiting = db.execute("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type='Lock' "
                             "AND query LIKE '%%claim_objective_run%%'").fetchone()[0]
        if waiting:
            return
        thread.join(0.025)
    raise AssertionError("claim never waited on the withdrawal's lock")


@pytest.mark.parametrize("change", ["withdrawal", "demotion", "new_revision"])
def test_change_committed_while_claim_waits_is_honoured(change):
    """The change starts first; the claim waits for it and then refuses."""
    with pg_cluster(SCHEMA, ATOMIC_CLAIM) as pg, _connect(pg) as db, _connect(pg) as other:
        _seed(db)
        other.autocommit = False
        if change == "withdrawal":
            other.execute("DELETE FROM organization_members WHERE user_id=%s", (REVIEWER,))
        elif change == "demotion":
            other.execute("UPDATE organization_members SET role='viewer' WHERE user_id=%s", (REVIEWER,))
        else:
            other.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,created_at) "
                          "VALUES (%s,%s,%s,%s,'2026-12-11')", (NEWER, ORG, GOAL, Jsonb({"revision": 2})))
        thread, result = _claim_in_thread(pg)
        _wait_until_blocked(db, thread)
        other.commit()
        thread.join(10)
        expected = "objective_revision_changed" if change == "new_revision" else "approvals_not_eligible"
        assert result["value"]["claimed"] is False and result["value"]["reason"] == expected
        assert _state(db) == PENDING


@pytest.mark.parametrize("change", ["withdrawal", "demotion", "new_revision", "role_permissions"])
def test_change_after_claim_waits_for_claim_commit(change):
    """The claim starts first; the change cannot slip in before the claim commits."""
    with pg_cluster(SCHEMA, ATOMIC_CLAIM) as pg, _connect(pg) as db, _connect(pg) as claimer:
        _seed(db)
        claimer.autocommit = False
        assert _claim(claimer)["claimed"] is True
        db.execute("SET lock_timeout = '300ms'")
        statement = {
            "withdrawal": ("DELETE FROM organization_members WHERE user_id=%s", (REVIEWER,)),
            "demotion": ("UPDATE organization_members SET role='viewer' WHERE user_id=%s", (REVIEWER,)),
            "new_revision": ("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact) VALUES (%s,%s,%s,'{}')",
                             (NEWER, ORG, GOAL)),
            "role_permissions": ("UPDATE organizations SET settings='{\"x\":1}' WHERE id=%s", (ORG,)),
        }[change]
        with pytest.raises(psycopg.errors.LockNotAvailable):
            db.execute(*statement)
        claimer.commit()
        db.execute("SET lock_timeout = 0")
        db.execute(*statement)
        assert _state(db) == ("running", "approved")


def test_only_service_role_may_claim():
    with pg_cluster(SCHEMA, ATOMIC_CLAIM) as pg, _connect(pg) as db:
        _seed(db)
        for role in ("authenticated", "anon"):
            db.execute(f"SET ROLE {role}")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                _claim(db)
            db.execute("RESET ROLE")
        assert _state(db) == PENDING


def test_route_helper_fails_closed_without_the_function():
    from app.services.objective_review_eligibility import claim_hold_detail, claim_objective_run

    def missing(*_a, **_k):
        raise RuntimeError("function public.claim_objective_run does not exist")
    empty = SimpleNamespace(execute=lambda: SimpleNamespace(data=[]))
    table = lambda _t: SimpleNamespace(select=lambda *_: empty)  # noqa: E731
    run = {"id": RUN, "approver_roles": ["admin"]}
    outcome = claim_objective_run(SimpleNamespace(table=table, rpc=missing), ORG, run)
    assert outcome == {"claimed": False, "reason": "objective_atomic_claim_unavailable"}
    assert claim_hold_detail(outcome["reason"])["code"] == "objective_atomic_claim_unavailable"
