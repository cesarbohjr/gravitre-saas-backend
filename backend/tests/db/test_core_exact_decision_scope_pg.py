"""Build one settled receipt, then exercise only its server-side lineage reader."""
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg


SCHEMA = """
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE service_role;
CREATE SCHEMA auth;
CREATE FUNCTION auth.role() RETURNS text LANGUAGE sql STABLE AS
  $$ SELECT current_setting('request.jwt.claim.role', true) $$;
CREATE TABLE public.environments (
  id uuid PRIMARY KEY, org_id uuid NOT NULL, name text NOT NULL, is_active boolean NOT NULL
);
CREATE TABLE public.workflow_runs (
  id uuid PRIMARY KEY, org_id uuid NOT NULL, environment text NOT NULL,
  environment_id uuid REFERENCES public.environments(id) ON DELETE SET NULL,
  workflow_id uuid NOT NULL, workflow_version_id uuid NOT NULL,
  run_hash text NOT NULL, status text NOT NULL, run_type text NOT NULL
);
CREATE TABLE public.workflow_steps (
  id uuid PRIMARY KEY, org_id uuid NOT NULL, run_id uuid NOT NULL,
  step_id text NOT NULL, step_type text NOT NULL, status text NOT NULL
);
CREATE TABLE public.write_invoke_idempotency (
  id uuid PRIMARY KEY, org_id uuid NOT NULL, authority_run_id uuid NOT NULL,
  idempotency_key text NOT NULL, invoke_action text NOT NULL,
  claim_generation bigint NOT NULL, dispatch_claim_generation bigint,
  dispatch_committed_at timestamptz, status text NOT NULL, result jsonb
);
"""

SEED = """
INSERT INTO public.environments VALUES
 ('00000000-0000-0000-0000-000000000002','00000000-0000-0000-0000-000000000001','qa',true),
 ('00000000-0000-0000-0000-000000000003','00000000-0000-0000-0000-000000000001','spare',true);
INSERT INTO public.workflow_runs VALUES (
 '00000000-0000-0000-0000-000000000004','00000000-0000-0000-0000-000000000001','qa',NULL,
 '00000000-0000-0000-0000-000000000005','00000000-0000-0000-0000-000000000006',
 'must-match','completed','execute'
);
INSERT INTO public.workflow_steps VALUES (
 '00000000-0000-0000-0000-000000000007','00000000-0000-0000-0000-000000000001',
 '00000000-0000-0000-0000-000000000004','write-1','invoke_tool','completed'
);
INSERT INTO public.write_invoke_idempotency VALUES (
 '00000000-0000-0000-0000-000000000008','00000000-0000-0000-0000-000000000001',
 '00000000-0000-0000-0000-000000000004','key','crm.contacts.create',1,1,now(),'completed','{"success":true}'
);
INSERT INTO public.core_governed_decision_links (
 org_id,environment_id,environment,run_id,step_row_id,workflow_id,workflow_version_id,run_hash,
 step_key,write_key,action_key,decision_id,consumer,policy_version,segment_key,selected_key,
 receipt_id,dispatched_generation
) VALUES (
 '00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000002','qa',
 '00000000-0000-0000-0000-000000000004','00000000-0000-0000-0000-000000000007',
 '00000000-0000-0000-0000-000000000005','00000000-0000-0000-0000-000000000006','must-match',
 'write-1','key','crm.contacts.create','00000000-0000-0000-0000-000000000009',
 'model-selector','v1','sales','llm:fast','00000000-0000-0000-0000-000000000008',1
);
CREATE FUNCTION public.test_read(env uuid, tenant uuid DEFAULT '00000000-0000-0000-0000-000000000001')
RETURNS jsonb LANGUAGE sql AS $$
 SELECT public.read_core_governed_decision_exact(tenant,env,'qa','model-selector','v1','sales',
    'llm:fast','00000000-0000-0000-0000-000000000008')
$$;
"""

PROOF = """
DO $$
DECLARE
  original constant uuid := '00000000-0000-0000-0000-000000000002';
  other constant uuid := '00000000-0000-0000-0000-000000000003';
  replacement constant uuid := '00000000-0000-0000-0000-000000000010';
  foreign_org constant uuid := '00000000-0000-0000-0000-000000000011';
  fn constant text := 'public.read_core_governed_decision_exact(uuid,uuid,text,text,text,text,text,uuid)';
BEGIN
  PERFORM set_config('request.jwt.claim.role','service_role',true);
  IF public.test_read(original) IS NOT NULL THEN RAISE EXCEPTION 'Unbound run returned a receipt'; END IF;
  UPDATE public.workflow_runs SET environment_id=other;
  IF public.test_read(original) IS NOT NULL THEN RAISE EXCEPTION 'Mismatched run pin returned a receipt'; END IF;
  UPDATE public.workflow_runs SET environment_id=original;
  IF public.test_read(original)->>'run_id' IS DISTINCT FROM '00000000-0000-0000-0000-000000000004'
   THEN RAISE EXCEPTION 'Exact immutable run pin lost its lineage'; END IF;
  IF public.test_read(original,foreign_org) IS NOT NULL THEN RAISE EXCEPTION 'Other tenant read lineage'; END IF;
  UPDATE public.workflow_runs SET status='partial_success';
  IF public.test_read(original) IS NOT NULL THEN RAISE EXCEPTION 'Partial run returned completed lineage'; END IF;
  UPDATE public.workflow_runs SET status='completed';
  UPDATE public.write_invoke_idempotency SET claim_generation=2;
  IF public.test_read(original) IS NOT NULL THEN RAISE EXCEPTION 'Stale claim generation returned a receipt'; END IF;
  UPDATE public.write_invoke_idempotency SET claim_generation=1;
  UPDATE public.environments SET is_active=false WHERE id=original;
  IF public.test_read(original) IS NOT NULL THEN RAISE EXCEPTION 'Deactivated environment returned a receipt'; END IF;
  DELETE FROM public.environments WHERE id=original;
  INSERT INTO public.environments VALUES (replacement,'00000000-0000-0000-0000-000000000001','qa',true);
  IF public.test_read(replacement) IS NOT NULL THEN RAISE EXCEPTION 'Replacement inherited the original receipt'; END IF;
  UPDATE public.core_governed_decision_links SET environment_id=replacement;
  IF public.test_read(replacement) IS NOT NULL THEN RAISE EXCEPTION 'Replacement had no run pin'; END IF;

  UPDATE public.core_governed_decision_links SET environment_id=NULL;
  IF public.test_read(NULL)->>'step_key' IS DISTINCT FROM 'write-1'
   THEN RAISE EXCEPTION 'Existing name-only lineage contract changed'; END IF;
  IF public.test_read(replacement) IS NOT NULL
   THEN RAISE EXCEPTION 'Name-only lineage leaked into the exact reader'; END IF;
  IF has_function_privilege('anon',fn,'EXECUTE')
     OR has_function_privilege('authenticated',fn,'EXECUTE')
     OR NOT has_function_privilege('service_role',fn,'EXECUTE')
   THEN RAISE EXCEPTION 'Existing service-only grants changed'; END IF;
  PERFORM set_config('request.jwt.claim.role','authenticated',true);
  IF public.test_read(NULL) IS NOT NULL THEN RAISE EXCEPTION 'Reader ignored auth role'; END IF;
END $$;
"""


@requires_pg
def test_exact_decision_reader_requires_the_active_run_pin():
    with pg_cluster(
        SCHEMA,
        (MIGRATIONS / "20261203003051_core_governed_decision_link.sql").read_text(),
        (MIGRATIONS / "20261203005517_nexus_durable_core_handoff.sql").read_text(),
        SEED,
        (MIGRATIONS / "20261205003800_core_pin_exact_decision_read_to_run.sql").read_text(),
    ) as pg:
        pg.psql(PROOF)
