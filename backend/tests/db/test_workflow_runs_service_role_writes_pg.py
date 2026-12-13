"""GOV-Q1 F1(c) proposal: client sessions cannot write run state, the backend still can."""
import psycopg
import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

MIGRATION = MIGRATIONS / "20261213130000_workflow_runs_service_role_writes.sql"
SCHEMA = """
CREATE ROLE service_role; CREATE ROLE anon; CREATE ROLE authenticated;
CREATE TABLE public.workflow_runs(id uuid PRIMARY KEY, org_id uuid, status text, parameters jsonb, definition_snapshot jsonb);
CREATE TABLE public.workflow_steps(id uuid PRIMARY KEY, run_id uuid, org_id uuid, output jsonb);
-- Supabase's default privileges: every API role gets every table privilege.
GRANT ALL ON public.workflow_runs, public.workflow_steps TO anon, authenticated, service_role;
INSERT INTO public.workflow_runs VALUES ('00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-0000000000aa','awaiting_approval','{}','{}');
INSERT INTO public.workflow_steps VALUES ('00000000-0000-0000-0000-000000000002','00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-0000000000aa','{}');
"""
WRITES = [
    "UPDATE public.workflow_runs SET parameters='{\"_graph_execution\":{\"batch_index\":2}}'",
    "UPDATE public.workflow_runs SET status='paused'",
    "UPDATE public.workflow_runs SET definition_snapshot='{}'",
    "INSERT INTO public.workflow_runs(id,org_id,status) VALUES (gen_random_uuid(),'00000000-0000-0000-0000-0000000000aa','paused')",
    "DELETE FROM public.workflow_runs",
    "UPDATE public.workflow_steps SET output='{\"forged\":true}'",
    "INSERT INTO public.workflow_steps(id) VALUES (gen_random_uuid())",
]


@requires_pg
@pytest.mark.parametrize("apply_migration", [True, False])
def test_client_roles_cannot_write_runs_or_steps(apply_migration):
    scripts = (SCHEMA, MIGRATION.read_text()) if apply_migration else (SCHEMA,)
    with pg_cluster(*scripts) as pg, psycopg.connect(
        host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True
    ) as db:
        for role in ("authenticated", "anon"):
            db.execute(f"SET ROLE {role}")
            assert db.execute("SELECT count(*) FROM public.workflow_runs").fetchone() == (1,)
            for statement in WRITES:
                if apply_migration:
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        db.execute(statement)
                else:  # control: without the migration the same writes succeed
                    with db.transaction():
                        db.execute(statement)
                        raise psycopg.Rollback()
            db.execute("RESET ROLE")
        db.execute("SET ROLE service_role")
        db.execute("UPDATE public.workflow_runs SET status='running'")
        db.execute("UPDATE public.workflow_steps SET output='{\"ok\":true}'")
        db.execute("RESET ROLE")
        assert db.execute("SELECT status FROM public.workflow_runs").fetchone() == ("running",)
