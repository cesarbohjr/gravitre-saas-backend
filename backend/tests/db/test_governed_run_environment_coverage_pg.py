from tests.db.pg_harness import REPO_ROOT, pg_cluster, requires_pg
from tests.db.test_core_exact_decision_scope_pg import SCHEMA

COVERAGE_FIXTURE = """
ALTER TABLE public.workflow_runs ADD COLUMN required_approvals integer NOT NULL DEFAULT 0,
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();
INSERT INTO public.environments VALUES
 ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000001','production',true),
 ('00000000-0000-0000-0000-000000000012','00000000-0000-0000-0000-000000000002','production',false),
 ('00000000-0000-0000-0000-000000000013','00000000-0000-0000-0000-000000000003','default',true);
INSERT INTO public.workflow_runs
  (id,org_id,environment,workflow_id,workflow_version_id,run_hash,status,run_type,required_approvals)
SELECT gen_random_uuid(), org, 'production', gen_random_uuid(), gen_random_uuid(), 'hash', 'completed', 'execute', 1
FROM unnest(ARRAY[
 '00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000002',
 '00000000-0000-0000-0000-000000000003','00000000-0000-0000-0000-000000000004'
]::uuid[]) org;
INSERT INTO public.workflow_runs
  (id,org_id,environment,workflow_id,workflow_version_id,run_hash,status,run_type,required_approvals,created_at)
VALUES (gen_random_uuid(),gen_random_uuid(),'staging',gen_random_uuid(),gen_random_uuid(),
 'hash','completed','execute',1,now()-interval '100 days');
"""


@requires_pg
def test_readonly_coverage_classifies_legacy_and_missing_without_leaking_ids():
    query = (REPO_ROOT / "scripts/acceptance/check-governed-run-environment-coverage.sql").read_text()
    with pg_cluster(SCHEMA, COVERAGE_FIXTURE) as pg:
        assert pg.value(query).splitlines() == [
            "active_legacy_default_but_production_missing|1|1",
            "exact_active|1|1",
            "exact_inactive|1|1",
            "missing_exact_environment|1|1",
        ]
        assert pg.value("SELECT count(*) FROM public.workflow_runs") == "5"
        assert pg.value("SELECT count(*) FROM public.environments") == "3"
