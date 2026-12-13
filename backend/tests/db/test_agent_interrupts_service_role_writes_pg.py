"""GOV-Q1 #5 proposal: org members cannot write interrupt rows; they keep their read scope.

Without the migration, a member's own session can insert a pending pause row for
their org through PostgREST (the control case below).
"""
import psycopg
import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

MIGRATION = MIGRATIONS / "20261213140000_agent_execution_interrupts_service_role_writes.sql"
ORG, OTHER, MEMBER = (
    "00000000-0000-0000-0000-0000000000aa",
    "00000000-0000-0000-0000-0000000000bb",
    "00000000-0000-0000-0000-0000000000c1",
)
SCHEMA = f"""
CREATE ROLE service_role BYPASSRLS; CREATE ROLE anon; CREATE ROLE authenticated;
CREATE SCHEMA auth;
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE
  AS $$ SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
GRANT USAGE ON SCHEMA auth TO anon, authenticated, service_role;
CREATE TABLE public.organization_members(org_id uuid, user_id uuid, role text);
CREATE TABLE public.agent_execution_interrupts(
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, target_type text NOT NULL,
  target_id uuid NOT NULL, signal text NOT NULL, status text NOT NULL DEFAULT 'pending',
  source text, requested_by uuid, metadata jsonb DEFAULT '{{}}', created_at timestamptz DEFAULT now(),
  acknowledged_at timestamptz);
-- Supabase's default privileges: every API role gets every table privilege.
GRANT ALL ON public.organization_members, public.agent_execution_interrupts TO anon, authenticated, service_role;
INSERT INTO public.organization_members VALUES ('{ORG}', '{MEMBER}', 'member');
INSERT INTO public.agent_execution_interrupts(org_id, target_type, target_id, signal, status)
  VALUES ('{ORG}', 'workflow_run', gen_random_uuid(), 'pause', 'acknowledged'),
         ('{OTHER}', 'workflow_run', gen_random_uuid(), 'pause', 'acknowledged');
"""
# The policy as 20260805210000 creates it (the table predates RLS on it).
POLICY = (MIGRATIONS / "20260805210000_enable_rls_intelligence_public_tables.sql").read_text().split(
    "ALTER TABLE public.intelligence_outcome_events")[0]
WRITES = [
    (f"INSERT INTO public.agent_execution_interrupts(org_id, target_type, target_id, signal) "
     f"VALUES ('{ORG}', 'workflow_run', gen_random_uuid(), 'pause')"),
    "UPDATE public.agent_execution_interrupts SET status = 'pending'",
    "DELETE FROM public.agent_execution_interrupts",
]


@requires_pg
@pytest.mark.parametrize("apply_migration", [True, False])
def test_members_cannot_write_interrupts(apply_migration):
    scripts = (SCHEMA, POLICY, MIGRATION.read_text()) if apply_migration else (SCHEMA, POLICY)
    with pg_cluster(*scripts) as pg, psycopg.connect(
        host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True
    ) as db:
        db.execute(f"SET request.jwt.claim.sub = '{MEMBER}'")
        db.execute("SET ROLE authenticated")
        # Read scope is unchanged: the member sees only their own org's rows.
        assert db.execute("SELECT count(*) FROM public.agent_execution_interrupts").fetchone() == (1,)
        for statement in WRITES:
            if apply_migration:
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    db.execute(statement)
            else:  # control: without the migration the member's writes succeed
                with db.transaction():
                    cur = db.execute(statement)
                    assert cur.rowcount == 1
                    raise psycopg.Rollback()
        db.execute("RESET ROLE")
        write_policies = db.execute(
            "SELECT count(*) FROM pg_policies WHERE schemaname = 'public' "
            "AND tablename = 'agent_execution_interrupts' AND cmd <> 'SELECT'").fetchone()[0]
        # No member write policy is left to reopen writes if a grant ever comes back.
        assert (write_policies == 0) is apply_migration
        if apply_migration:
            db.execute("SET ROLE anon")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                db.execute("SELECT count(*) FROM public.agent_execution_interrupts")
            db.execute("RESET ROLE")
        db.execute("SET ROLE service_role")
        db.execute(WRITES[0])
        db.execute("RESET ROLE")
        assert db.execute(
            "SELECT count(*) FROM public.agent_execution_interrupts WHERE status = 'pending'").fetchone() == (1,)
