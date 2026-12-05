"""Disposable only: exercise the governed insert and redacted evidence join."""
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_core_exact_decision_scope_pg import SCHEMA, SEED

SETUP = """
ALTER TABLE public.workflow_runs ADD COLUMN required_approvals integer NOT NULL DEFAULT 0,
  ADD COLUMN approval_status text, ADD COLUMN parameters jsonb;
UPDATE public.workflow_runs SET required_approvals=1, approval_status='approved',
  environment_id='00000000-0000-0000-0000-000000000002',
  parameters='{"play":{"objective_id":"objective-1"}}';
INSERT INTO public.intelligence_outcome_events
  (id,org_id,outcome_event,entity_type,entity_id,workflow_run_id,workflow_id,measurement_status,metadata,created_at)
VALUES (
 '00000000-0000-0000-0000-000000000021','00000000-0000-0000-0000-000000000001',
 'play_business_result','contact','record-1','00000000-0000-0000-0000-000000000004','00000000-0000-0000-0000-000000000005',
 'actioned','{"verification_state":"ACTIONED","write_verified":true,
 "nexus_core_receipt_id":"00000000-0000-0000-0000-000000000008",
 "nexus_environment_id":"00000000-0000-0000-0000-000000000002","objective_id":"objective-1",
 "action_tools":["crm.contacts.create"],"play_key":"crm-play","play_version":"1",
 "source_record_candidates":[{"system":"crm","record_type":"contact","record_id":"record-1","pack_id":"crm-pack","recipe_key":"readback"}]}',
 now()-interval '10 seconds');
UPDATE public.write_invoke_idempotency
  SET result='{"success":true,"data":{"id":"record-1"}}',dispatch_committed_at=now()-interval '20 seconds';
INSERT INTO public.nexus_trusted_play_outcome_links VALUES
 ('00000000-0000-0000-0000-000000000008','00000000-0000-0000-0000-000000000021');
CREATE FUNCTION public.fixture_effect(effect_id uuid,outcome_state text, offset_s int)
RETURNS void LANGUAGE sql AS $$
  INSERT INTO public.intelligence_outcome_events
    (id,org_id,outcome_event,entity_type,entity_id,workflow_run_id,workflow_id,measurement_status,
     before_value,after_value,measured_at,metadata)
  VALUES (effect_id,'00000000-0000-0000-0000-000000000001','play_business_result','contact','record-1',
     '00000000-0000-0000-0000-000000000004','00000000-0000-0000-0000-000000000005','recorded',
     0,1,now()+offset_s*interval '1 second',
     '{"verified":true,"source_of_record_verified":true,"provider_acceptance_is_business_verification":false,
     "measurement_engine":"outcome_pack_recipe/v1","outcome_type":"business_metric","objective_id":"objective-1",
     "play_key":"crm-play","play_version":"1","verification_method":"independent_read","metric_key":"contacts",
     "pack_id":"crm-pack","recipe_key":"readback","source_records":[{"system":"crm","record_type":"contact","record_id":"record-1"}],
     "claim_key":"contacts|crm|contact|record-1","decision_key":"00000000-0000-0000-0000-000000000021|contacts|crm|contact|record-1",
     "verified_from_actioned_outcome_id":"00000000-0000-0000-0000-000000000021"}'::jsonb ||
     jsonb_build_object('verification_state',outcome_state,'counted_in_total',outcome_state='VERIFIED SUCCESS'))
$$;
SELECT public.fixture_effect('00000000-0000-0000-0000-000000000022','VERIFIED SUCCESS',0);
"""

VERIFY = """
DO $$
DECLARE
  org constant uuid := '00000000-0000-0000-0000-000000000001';
  env constant uuid := '00000000-0000-0000-0000-000000000002';
  other constant uuid := '00000000-0000-0000-0000-000000000003';
  run constant uuid := '00000000-0000-0000-0000-000000000004';
  proof constant uuid := '00000000-0000-0000-0000-000000000024';
  ids jsonb;
  details text;
BEGIN
  PERFORM set_config('request.jwt.claim.role','service_role',true);
  IF public.read_core_durable_outcome(org,env,'qa',run) <> '[]'::jsonb THEN
    RAISE EXCEPTION 'historical measurement or dispatch promoted'; END IF;
  PERFORM set_config('request.jwt.claim.role','authenticated',true);
  PERFORM public.fixture_effect('00000000-0000-0000-0000-000000000023','VERIFIED SUCCESS',0);
  BEGIN
    UPDATE public.intelligence_outcome_events SET core_measurement_attested=true
      WHERE id='00000000-0000-0000-0000-000000000023';
  END;
  IF EXISTS(SELECT 1 FROM public.intelligence_outcome_events WHERE core_measurement_attested)
    THEN RAISE EXCEPTION 'client metadata promoted a measurement'; END IF;
  BEGIN
    UPDATE public.intelligence_outcome_events SET entity_id='bad'
     WHERE id='00000000-0000-0000-0000-000000000021';
    RAISE EXCEPTION 'owned source row accepted client change';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;
  IF has_function_privilege('authenticated','public.read_core_durable_outcome(uuid,uuid,text,uuid)','EXECUTE')
    THEN RAISE EXCEPTION 'RPC is not service only'; END IF;

  PERFORM set_config('request.jwt.claim.role','service_role',true);
  PERFORM public.fixture_effect(proof,'VERIFIED FAILURE',0);
  PERFORM public.fixture_effect('00000000-0000-0000-0000-000000000025','VERIFIED SUCCESS',3600);
  ids := public.read_core_durable_outcome(org,env,'qa',run);
  IF jsonb_array_length(ids)<>1 OR ids->0->>'outcomeId' IS DISTINCT FROM proof::text
     OR ids->0->>'result' IS DISTINCT FROM 'failure'
     OR ids->0->>'receiptId' IS DISTINCT FROM '00000000-0000-0000-0000-000000000008'
     OR (SELECT count(*) FROM jsonb_object_keys(ids->0))<>4 THEN
    RAISE EXCEPTION 'redacted independent effect absent or overbroad: %',ids; END IF;
  IF public.read_core_durable_outcome(org,other,'qa',run)<>'[]'::jsonb
     OR public.read_core_durable_outcome(other,env,'qa',run)<>'[]'::jsonb
     OR public.read_core_durable_outcome(org,NULL,'qa',run)<>'[]'::jsonb THEN
    RAISE EXCEPTION 'scope allowed wrong or absent identity'; END IF;
  UPDATE public.environments SET is_active=false WHERE id=env;
  IF public.read_core_durable_outcome(org,env,'qa',run)<>'[]'::jsonb THEN
    RAISE EXCEPTION 'inactive environment yielded evidence'; END IF;
  UPDATE public.environments SET is_active=true WHERE id=env;
  BEGIN
    UPDATE public.intelligence_outcome_events SET after_value=42 WHERE id=proof;
    RAISE EXCEPTION 'attested measurement mutable';
  EXCEPTION WHEN check_violation THEN NULL;
  END;

  -- New governed insertion takes the registry pin; name supplied by Core is
  -- not an alias for any same-name environment after that transaction.
  INSERT INTO public.workflow_runs
    (id,org_id,environment,workflow_id,workflow_version_id,run_hash,status,run_type,required_approvals)
  SELECT other,org_id,environment,workflow_id,workflow_version_id,'new','pending_approval','execute',1
    FROM public.workflow_runs WHERE id=run;
  IF (SELECT environment_id FROM public.workflow_runs WHERE id=other) IS DISTINCT FROM env
    THEN RAISE EXCEPTION 'new run was not pinned'; END IF;
  BEGIN
    UPDATE public.workflow_runs SET environment_id=other WHERE id=run;
    RAISE EXCEPTION 'run environment can be rebound';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
  BEGIN
    INSERT INTO public.workflow_runs
      (id,org_id,environment,environment_id,workflow_id,workflow_version_id,run_hash,status,run_type,required_approvals)
    SELECT gen_random_uuid(),org_id,environment,other,workflow_id,workflow_version_id,'bad','pending_approval','execute',1
      FROM public.workflow_runs WHERE id=run;
    RAISE EXCEPTION 'mismatched creation pin accepted';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
  DELETE FROM public.environments WHERE id=env;
  IF EXISTS(SELECT 1 FROM public.workflow_runs WHERE environment_id IS NOT NULL) THEN
    RAISE EXCEPTION 'existing FK deletion behavior regressed'; END IF;
  BEGIN
    INSERT INTO public.workflow_runs
      (id,org_id,environment,workflow_id,workflow_version_id,run_hash,status,run_type,required_approvals)
    SELECT gen_random_uuid(),org_id,environment,workflow_id,workflow_version_id,'missing','pending_approval','execute',1
      FROM public.workflow_runs WHERE id=run;
    RAISE EXCEPTION 'unregistered environment accepted';
  EXCEPTION WHEN check_violation THEN
    GET STACKED DIAGNOSTICS details = PG_EXCEPTION_DETAIL;
    IF details IS DISTINCT FROM 'GRAVITRE_GOVERNED_RUN_ENVIRONMENT_UNAVAILABLE'
      THEN RAISE EXCEPTION 'missing compatibility error detail'; END IF;
  END;
  INSERT INTO public.environments VALUES (gen_random_uuid(),org,'qa',true);
  IF public.read_core_durable_outcome(org,env,'qa',run)<>'[]'::jsonb THEN
    RAISE EXCEPTION 'replacement inherited old evidence'; END IF;
END $$;
"""

ROLLBACK = """
DROP FUNCTION public.read_core_durable_outcome(uuid,uuid,text,uuid);
DROP TRIGGER fence_core_measurement_provenance ON public.intelligence_outcome_events;
DROP FUNCTION public.fence_core_measurement_provenance();
ALTER TABLE public.intelligence_outcome_events DROP COLUMN core_measurement_attested;
DROP TRIGGER keep_governed_run_environment_pin ON public.workflow_runs;
DROP FUNCTION public.keep_governed_run_environment_pin();
DROP TRIGGER pin_new_governed_run_environment ON public.workflow_runs;
DROP FUNCTION public.pin_new_governed_run_environment();
"""


@requires_pg
def test_durable_effect_provenance_and_migration_round_trip():
    ownership = (MIGRATIONS / "20261203015800_nexus_trusted_outcome_consent.sql").read_text()
    scoped = (MIGRATIONS / "20261205005200_core_scoped_durable_outcome_read.sql").read_text()
    with pg_cluster(
        SCHEMA,
        (MIGRATIONS / "20260701170000_intelligence_outcome_events.sql").read_text(),
        (MIGRATIONS / "20261203003051_core_governed_decision_link.sql").read_text(),
        (MIGRATIONS / "20261203005517_nexus_durable_core_handoff.sql").read_text(),
        (MIGRATIONS / "20261205003800_core_pin_exact_decision_read_to_run.sql").read_text(),
        ownership.split("CREATE FUNCTION", 1)[0],
        SEED, SETUP, scoped,
    ) as pg:
        pg.psql(VERIFY)
        pg.psql(ROLLBACK)
        assert pg.value("SELECT count(*) FROM public.intelligence_outcome_events") == "5"
        pg.psql(scoped)
        assert pg.value("SELECT count(*) FROM public.intelligence_outcome_events WHERE core_measurement_attested") == "0"
