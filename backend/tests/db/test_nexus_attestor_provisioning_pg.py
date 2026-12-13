"""Attestor role mapping and the condition-1 catalog audit, on a disposable cluster.

Applies the published attestor migration, then scripts/nexus/provision_attestor_role.sql,
and checks scripts/nexus/audit_attestor_grants.sql reports every row ok only for the
exact grant set: USAGE on public and EXECUTE on attest_nexus_moderated_model_call.
"""
from __future__ import annotations

import psycopg
import pytest

from tests.db.pg_harness import MIGRATIONS, REPO_ROOT, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, registration_dependencies

pytestmark = requires_pg

SCRIPTS = REPO_ROOT / "scripts" / "nexus"
PROVISION = (SCRIPTS / "provision_attestor_role.sql").read_text()
AUDIT = (SCRIPTS / "audit_attestor_grants.sql").read_text()
AUTHENTICATOR = "CREATE ROLE authenticator LOGIN NOINHERIT; GRANT anon, authenticated, service_role TO authenticator;"
HANDOFF = "public.register_nexus_observed_handoff(uuid,uuid,text,uuid,uuid,text,uuid,text,text,text,text,uuid,text,text,text)"


@pytest.fixture()
def db():
    scripts = (
        DDL, *registration_dependencies(),
        (MIGRATIONS / "20261210004000_observed_pending_step_registration.sql").read_text(),
        AUTHENTICATOR,
    )
    with pg_cluster(*scripts) as pg, psycopg.connect(
        host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True,
    ) as conn:
        yield conn


def audit(db) -> dict[str, tuple[bool, str]]:
    with db.transaction():
        db.execute("SET TRANSACTION READ ONLY")
        return {name: (ok, detail) for name, ok, detail in db.execute(AUDIT).fetchall()}


def failing(db) -> set[str]:
    return {name for name, (ok, _) in audit(db).items() if not ok}


def test_migration_alone_maps_no_member(db):
    assert failing(db) == {"members_exactly_authenticator"}


def test_provisioned_role_passes_every_check(db):
    db.execute(PROVISION)
    result = audit(db)
    assert len(result) == 11
    assert all(ok for ok, _ in result.values()), result
    assert result["function_execute_exactly_attest"][1] == (
        "public.attest_nexus_moderated_model_call(uuid, uuid, uuid, uuid, text, text, text, text)")
    # Idempotent re-run keeps the same grant set.
    db.execute(PROVISION)
    assert failing(db) == set()


def test_authenticator_can_assume_role_without_inheriting(db):
    db.execute(PROVISION)
    with db.transaction():
        db.execute("SET LOCAL ROLE authenticator")
        db.execute("SET LOCAL ROLE gravitre_model_attestor")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT 1 FROM organizations")
    with db.transaction():
        db.execute("SET LOCAL ROLE authenticator")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT public.attest_nexus_moderated_model_call(NULL,NULL,NULL,NULL,'m','p','r','a')")


@pytest.mark.parametrize("widen, check", [
    (f"GRANT EXECUTE ON FUNCTION {HANDOFF} TO gravitre_model_attestor", "function_execute_exactly_attest"),
    ("GRANT SELECT ON organizations TO gravitre_model_attestor", "no_table_view_sequence_privileges"),
    ("GRANT SELECT (id) ON organizations TO gravitre_model_attestor", "no_column_privileges"),
    ("CREATE SCHEMA extra; GRANT USAGE ON SCHEMA extra TO gravitre_model_attestor",
     "schema_privileges_exactly_public_usage"),
    ("GRANT service_role TO gravitre_model_attestor", "member_of_nothing"),
    ("GRANT gravitre_model_attestor TO anon", "members_exactly_authenticator"),
    ("CREATE ROLE creator; GRANT gravitre_model_attestor TO creator WITH ADMIN TRUE, INHERIT FALSE, SET TRUE",
     "members_exactly_authenticator"),
    ("ALTER ROLE gravitre_model_attestor INHERIT", "role_attributes"),
    ("ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO gravitre_model_attestor", "no_default_privileges"),
    ("CREATE TABLE owned_by_attestor(); ALTER TABLE owned_by_attestor OWNER TO gravitre_model_attestor",
     "owns_nothing"),
    ("ALTER FUNCTION public.attest_nexus_moderated_model_call(uuid,uuid,uuid,uuid,text,text,text,text)"
     " RESET search_path", "attest_function_definer_pinned"),
])
def test_each_widening_is_reported(db, widen, check):
    db.execute(PROVISION)
    db.execute(widen)
    assert failing(db) == {check}


def test_admin_only_creator_grant_is_listed_not_failed(db):
    # PostgreSQL 16+ gives a non-superuser CREATEROLE creator this grant automatically.
    db.execute(PROVISION)
    db.execute("CREATE ROLE creator; GRANT gravitre_model_attestor TO creator WITH ADMIN TRUE, INHERIT FALSE, SET FALSE")
    result = audit(db)
    assert all(ok for ok, _ in result.values()), result
    assert "creator(admin=t,inherit=f,set=f)" in result["members_exactly_authenticator"][1]
    can_set, can_use = db.execute(
        "SELECT pg_has_role('creator', 'gravitre_model_attestor', 'SET'),"
        " pg_has_role('creator', 'gravitre_model_attestor', 'USAGE')").fetchone()
    assert (can_set, can_use) == (False, False)


def test_provisioning_refuses_widened_role(db):
    db.execute("ALTER ROLE gravitre_model_attestor LOGIN")
    with pytest.raises(psycopg.errors.RaiseException, match="attributes widened"):
        db.execute(PROVISION)
    db.execute("ROLLBACK")  # the script's own transaction is left aborted, as psql would leave it
    assert db.execute("SELECT count(*) FROM pg_auth_members a JOIN pg_roles r ON r.oid = a.roleid"
                      " WHERE r.rolname = 'gravitre_model_attestor'").fetchone()[0] == 0
