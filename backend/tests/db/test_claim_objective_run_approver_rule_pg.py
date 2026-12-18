"""Review-only 20261213170000: the Objective claim counts approvals under the owner's approver rule.

Owner ruling (#638 7681355679), same rule as app/services/run_approver_rules.py:
* a configured list is enforced as written, and an owner satisfies 'admin';
* with no list configured (the safe-default snapshot, recorded ``_approver_roles_source = safe_default``),
  any approve-capable member counts;
* the requester never counts, whatever their role.
Synthetic, disposable cluster only; the migration is applied nowhere else.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from psycopg.types.json import Jsonb

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_objective_atomic_claim_pg import (
    ATOMIC_CLAIM,
    ORG,
    PENDING,
    REQUESTER,
    REVIEWER,
    RUN,
    SCHEMA,
    _claim,
    _connect,
    _seed,
    _state,
)

pytestmark = requires_pg

RULE = (MIGRATIONS / "20261218140000_claim_objective_run_approver_rule.sql").read_text()


def _prepare(db, *, reviewer_role: str, roles, source: str | None, approvers=(REVIEWER,)):
    _seed(db, roles=roles, approvers=approvers)
    db.execute("UPDATE organization_members SET role=%s WHERE user_id=%s", (reviewer_role, REVIEWER))
    db.execute("UPDATE organization_members SET role='owner' WHERE user_id=%s", (REQUESTER,))
    parameters = {"_core_objective_environment": "env"}
    if source:
        parameters["_approver_roles_source"] = source
    db.execute("UPDATE workflow_runs SET parameters=%s WHERE id=%s", (Jsonb(parameters), RUN))


@pytest.mark.parametrize("reviewer_role,roles,source,capable,claimed", [
    ("owner", ("admin",), "policy", ["admin", "owner"], True),               # owner satisfies admin
    ("owner", ("member",), "policy", ["owner", "member"], False),            # a list without admin refuses
    ("member", ("admin", "owner"), "safe_default", ["admin", "owner", "member"], True),  # no list configured
    ("member", ("admin", "owner"), "policy", ["admin", "owner", "member"], False),  # same roles, configured
    ("member", ("admin", "owner"), None, ["admin", "owner", "member"], False),      # unknown source: enforced
    ("member", ("admin",), "safe_default", ["admin", "owner", "member"], False),    # not the safe default
    ("member", ("admin", "owner"), "safe_default", ["admin", "owner"], False),      # still needs approve_writes
])
def test_the_claim_applies_the_owner_ruling(reviewer_role, roles, source, capable, claimed):
    with pg_cluster(SCHEMA, ATOMIC_CLAIM, RULE) as pg, _connect(pg) as db:
        _prepare(db, reviewer_role=reviewer_role, roles=roles, source=source)
        result = _claim(db, capable=capable)
        assert result["claimed"] is claimed, result
        assert _state(db) == (("running", "approved") if claimed else PENDING)


def test_an_owner_who_requested_the_run_never_counts():
    with pg_cluster(SCHEMA, ATOMIC_CLAIM, RULE) as pg, _connect(pg) as db:
        _prepare(db, reviewer_role="admin", roles=("admin", "owner"), source="safe_default",
                 approvers=(REQUESTER,))
        assert _claim(db)["reason"] == "approvals_not_eligible"
        assert _state(db) == PENDING


def test_before_the_migration_an_owner_against_an_admin_list_stays_pending():
    # Fails closed until applied: the application accepts the approval, the old claim does not count it.
    with pg_cluster(SCHEMA, ATOMIC_CLAIM) as pg, _connect(pg) as db:
        _prepare(db, reviewer_role="owner", roles=("admin",), source="policy")
        assert _claim(db)["reason"] == "approvals_not_eligible"
        assert _state(db) == PENDING


class _PsycopgClient:
    """Only what ``claim_objective_run`` reads: the org's settings row and the RPC itself."""

    def __init__(self, db):
        self.db = db

    def table(self, name):
        assert name == "organizations", name
        db = self.db

        class _Q:
            def select(self, _cols):
                return self

            def eq(self, _col, value):
                self.org = value
                return self

            def limit(self, _n):
                return self

            def execute(self):
                rows = db.execute("SELECT settings FROM organizations WHERE id=%s", (self.org,)).fetchall()
                return SimpleNamespace(data=[{"settings": r[0]} for r in rows])
        return _Q()

    def rpc(self, name, params):
        assert name == "claim_objective_run", name
        db = self.db

        class _R:
            def execute(self):
                row = db.execute("SELECT public.claim_objective_run(%s,%s,%s,%s)", (
                    params["p_org_id"], params["p_run_id"], params["p_capable_roles"],
                    Jsonb(params["p_role_settings"]))).fetchone()
                return SimpleNamespace(data=row[0])
        return _R()


def _python_claim(db, monkeypatch):
    # Drives production's own argument building (Nexus F1, #638 7682413993), not a hand-made list.
    from app.services import objective_review_eligibility as eligibility
    from app.workflows import repository

    monkeypatch.setattr(repository, "mirror_legacy_run_to_contract", lambda *_a, **_k: None)
    roles, parameters = db.execute("SELECT approver_roles, parameters FROM workflow_runs WHERE id=%s",
                                   (RUN,)).fetchone()
    run = {"id": RUN, "org_id": ORG, "approver_roles": list(roles or []), "parameters": parameters}
    return eligibility.claim_objective_run(_PsycopgClient(db), ORG, run)


@pytest.mark.parametrize("reviewer_role,roles,source,claimed", [
    ("owner", ("admin",), "policy", True),                     # owner satisfies admin
    ("member", ("admin", "owner"), "safe_default", True),      # no list configured: any capable role
    ("owner", ("member",), "policy", False),                   # a list without admin refuses the owner
    ("member", ("admin", "owner"), "policy", False),           # configured list enforced
    ("viewer", ("admin", "owner"), "safe_default", False),     # viewer lacks approve_writes by default
])
def test_the_real_python_claim_counts_what_the_ruling_allows(reviewer_role, roles, source, claimed, monkeypatch):
    with pg_cluster(SCHEMA, ATOMIC_CLAIM, RULE) as pg, _connect(pg) as db:
        _prepare(db, reviewer_role=reviewer_role, roles=roles, source=source)
        result = _python_claim(db, monkeypatch)
        assert result["claimed"] is claimed, result
        assert _state(db) == (("running", "approved") if claimed else PENDING)


def test_the_real_python_claim_honours_a_custom_capable_role(monkeypatch):
    settings = {"role_permissions": {"roles": [
        {"key": "admin"}, {"key": "member", "capabilities": []}, {"key": "viewer", "capabilities": []},
        {"key": "approver", "name": "Approver", "capabilities": ["approve_writes"]}]}}
    with pg_cluster(SCHEMA, ATOMIC_CLAIM, RULE) as pg, _connect(pg) as db:
        _prepare(db, reviewer_role="approver", roles=("admin", "owner"), source="safe_default")
        db.execute("UPDATE organizations SET settings=%s WHERE id=%s", (Jsonb(settings), ORG))
        assert _python_claim(db, monkeypatch)["claimed"] is True
        # The same settings with the capability withdrawn: the approval no longer counts.
        settings["role_permissions"]["roles"][3]["capabilities"] = []
        db.execute("UPDATE workflow_runs SET status='pending_approval', approval_status='pending_approval'")
        db.execute("UPDATE organizations SET settings=%s WHERE id=%s", (Jsonb(settings), ORG))
        assert _python_claim(db, monkeypatch)["reason"] == "approvals_not_eligible"
