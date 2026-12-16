"""Isolated migration checks; no hosted database or provider calls."""
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg
ORG = "11111111-1111-4111-8111-111111111111"
ENV = "22222222-2222-4222-8222-222222222222"
REPLACEMENT = "33333333-3333-4333-8333-333333333333"
SCHEMA = """
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE service_role;
CREATE TABLE public.environments (
    id uuid PRIMARY KEY, org_id uuid, name text, is_active boolean
);
CREATE TABLE public.workflow_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, environment text,
    environment_id uuid, triggered_by uuid, parameters jsonb,
    status text, approval_status text, required_approvals integer
);
"""


def insert(marker, scope=ENV, status="pending_approval", approval="pending_approval", count=1):
    return f"""
    INSERT INTO public.workflow_runs
      (org_id, environment, environment_id, parameters, status, approval_status, required_approvals)
    VALUES ('{ORG}', 'synthetic', '{scope}', '{{"{marker}": "{scope}"}}',
            '{status}', '{approval}', {count})
    RETURNING id;
    """


def test_workspace_and_approval_fences_preserve_existing_objective_behavior():
    baseline = (MIGRATIONS / "20261206202000_bind_workflow_run_environment_at_insert.sql").read_text()
    migration = (MIGRATIONS / "20261215223000_guard_opportunity_handoff_environment.sql").read_text()
    with pg_cluster(SCHEMA, baseline, migration) as pg:
        pg.psql(f"INSERT INTO public.environments VALUES ('{ENV}', '{ORG}', 'synthetic', true)")
        def rejected(sql):
            result = pg.psql(sql, check=False)
            assert result.returncode != 0
            assert "opportunity workflow" in result.stderr
        marker = "_core_opportunity_environment"
        run = pg.value(insert(marker))
        assert pg.value(f"SELECT environment_id FROM public.workflow_runs WHERE id='{run}'") == ENV
        rejected(insert(marker, scope=REPLACEMENT))
        rejected(insert(marker, status="running", approval="approved"))
        rejected(insert(marker, count=0))
        rejected(f"UPDATE public.workflow_runs SET parameters='{{}}' WHERE id='{run}'")
        rejected(f"UPDATE public.workflow_runs SET environment_id='{REPLACEMENT}' WHERE id='{run}'")
        objective = pg.value(insert("_core_objective_environment"))
        assert objective
        assert pg.psql(insert("_core_objective_environment", scope=REPLACEMENT), check=False).returncode != 0
        ordinary = pg.value(insert("ordinary", status="running", approval="approved", count=0))
        rejected(f"""UPDATE public.workflow_runs SET parameters='{{"{marker}":"{ENV}"}}' WHERE id='{ordinary}'""")
        permitted = pg.value(insert(marker))
        pg.psql(f"UPDATE public.workflow_runs SET status='running', approval_status='approved' WHERE id='{permitted}'")
        pg.psql(f"UPDATE public.environments SET is_active=false WHERE id='{ENV}'")
        pg.psql(f"INSERT INTO public.environments VALUES ('{REPLACEMENT}', '{ORG}', 'synthetic', true)")
        rejected(f"UPDATE public.workflow_runs SET status='running', approval_status='approved' WHERE id='{run}'")
        assert pg.value(f"SELECT status FROM public.workflow_runs WHERE id='{run}'") == "pending_approval"
