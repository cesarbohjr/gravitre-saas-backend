"""Review-only 20261213170000: the Objective claim counts approvals under the owner's approver rule.

Owner ruling (#638 7681355679), same rule as app/services/run_approver_rules.py:
* a configured list is enforced as written, and an owner satisfies 'admin';
* with no list configured (the safe-default snapshot, recorded ``_approver_roles_source = safe_default``),
  any approve-capable member counts;
* the requester never counts, whatever their role.
Synthetic, disposable cluster only; the migration is applied nowhere else.
"""
from __future__ import annotations

import pytest
from psycopg.types.json import Jsonb

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_objective_atomic_claim_pg import (
    ATOMIC_CLAIM,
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

RULE = (MIGRATIONS / "20261213170000_claim_objective_run_approver_rule.sql").read_text()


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
