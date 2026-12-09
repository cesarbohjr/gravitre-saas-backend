-- Bind new approval-gated execute runs to the active registry row in the
-- insert transaction. No backfill or update of old runs. Keep FK deletion
-- behavior: a deleted pin cannot prove evidence in a same-name environment.
CREATE FUNCTION public.pin_new_governed_run_environment()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE
  v_id uuid;
BEGIN
  SELECT e.id INTO STRICT v_id FROM public.environments e
    WHERE e.org_id=NEW.org_id AND e.name COLLATE "C"=NEW.environment COLLATE "C"
      AND e.is_active IS TRUE FOR SHARE;
  IF NEW.environment_id IS NOT NULL AND NEW.environment_id<>v_id THEN
    RAISE EXCEPTION 'governed run environment mismatch' USING ERRCODE='23514', DETAIL='GRAVITRE_GOVERNED_RUN_ENVIRONMENT_UNAVAILABLE';
  END IF;
  NEW.environment_id := v_id;
  RETURN NEW;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
  RAISE EXCEPTION 'governed run requires one active environment' USING ERRCODE='23514', DETAIL='GRAVITRE_GOVERNED_RUN_ENVIRONMENT_UNAVAILABLE';
END
$$;

REVOKE ALL ON FUNCTION public.pin_new_governed_run_environment() FROM PUBLIC, anon, authenticated, service_role;
CREATE TRIGGER pin_new_governed_run_environment
  BEFORE INSERT ON public.workflow_runs FOR EACH ROW
  WHEN (NEW.run_type='execute' AND (NEW.status='pending_approval' OR NEW.required_approvals>0))
  EXECUTE FUNCTION public.pin_new_governed_run_environment();

CREATE FUNCTION public.keep_governed_run_environment_pin()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
BEGIN
  -- Permit only the existing FK's clear after deletion, never a replacement
  -- or upgrade of an old NULL pin. This trigger does not grant any table access.
  IF NEW.environment_id IS NULL AND OLD.environment_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM public.environments e WHERE e.id=OLD.environment_id
  ) THEN RETURN NEW; END IF;
  RAISE EXCEPTION 'governed run environment pin is immutable' USING ERRCODE='23514';
END
$$;
REVOKE ALL ON FUNCTION public.keep_governed_run_environment_pin() FROM PUBLIC, anon, authenticated, service_role;
CREATE TRIGGER keep_governed_run_environment_pin
  BEFORE UPDATE OF environment_id ON public.workflow_runs FOR EACH ROW
  WHEN (OLD.environment_id IS DISTINCT FROM NEW.environment_id)
  EXECUTE FUNCTION public.keep_governed_run_environment_pin();

-- Existing tenant RLS permits ledger writes. Metadata flags are not an
-- authority: provenance can only be stamped on the original canonical INSERT.
-- Existing rows default false; never bless historical rows during migration.
ALTER TABLE public.intelligence_outcome_events
  ADD COLUMN core_measurement_attested boolean NOT NULL DEFAULT false;

CREATE FUNCTION public.fence_core_measurement_provenance()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE
  v_actioned text;
BEGIN
  IF TG_OP <> 'INSERT' THEN
    IF TG_OP='UPDATE' AND OLD.core_measurement_attested THEN
      RAISE EXCEPTION 'durable source measurement is append-only' USING ERRCODE='23514';
    END IF;
    IF auth.role() IS DISTINCT FROM 'service_role'
      AND (OLD.core_measurement_attested OR EXISTS (
        SELECT 1 FROM public.nexus_trusted_play_outcome_links x WHERE x.actioned_id=OLD.id
      )) THEN
      RAISE EXCEPTION 'durable source provenance requires service authority' USING ERRCODE='42501';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    NEW.core_measurement_attested := false;
    RETURN NEW;
  END IF;

  v_actioned := NEW.metadata->>'verified_from_actioned_outcome_id';
  NEW.core_measurement_attested := coalesce(
    auth.role()='service_role'
    AND NEW.outcome_event='play_business_result'
    AND NEW.measurement_status='recorded'
    AND NEW.metadata->>'measurement_engine'='outcome_pack_recipe/v1'
    AND NEW.metadata->'source_of_record_verified'='true'::jsonb
    AND EXISTS (
      SELECT 1 FROM public.nexus_trusted_play_outcome_links x
      JOIN public.intelligence_outcome_events a ON a.id=x.actioned_id AND a.org_id=NEW.org_id
      WHERE x.actioned_id=CASE WHEN v_actioned ~ '^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$'
        THEN v_actioned::uuid END
    ),false);
  RETURN NEW;
END
$$;

REVOKE ALL ON FUNCTION public.fence_core_measurement_provenance() FROM PUBLIC, anon, authenticated, service_role;
CREATE TRIGGER fence_core_measurement_provenance
  BEFORE INSERT OR UPDATE OR DELETE ON public.intelligence_outcome_events
  FOR EACH ROW EXECUTE FUNCTION public.fence_core_measurement_provenance();

-- Read the canonical recorder-owned evidence join. This does not admit
-- learning or use learning consent as evidence, and cannot change any row.
-- Only opaque IDs, timestamps and an observed effect verdict leave SQL.
CREATE FUNCTION public.read_core_durable_outcome(
  p_org_id uuid,p_environment_id uuid,p_environment text,p_run_id uuid
) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_object(
    'outcomeId',q.outcome_id,'receiptId',q.receipt_id,
    'verifiedAt',q.measured_at,'result',q.observed_result
  ) ORDER BY q.measured_at DESC,q.outcome_id),'[]'::jsonb)
  FROM (
    SELECT m.id AS outcome_id,l.receipt_id,m.measured_at,
      CASE WHEN m.metadata->>'verification_state'='VERIFIED SUCCESS' THEN 'success' ELSE 'failure' END AS observed_result
    FROM public.workflow_runs w
    JOIN public.core_governed_decision_links l ON l.org_id=w.org_id AND l.run_id=w.id
      AND l.environment_id=w.environment_id
    JOIN public.write_invoke_idempotency r ON r.id=l.receipt_id AND r.org_id=w.org_id
    JOIN public.nexus_trusted_play_outcome_links x ON x.receipt_id=r.id
    JOIN public.intelligence_outcome_events a ON a.id=x.actioned_id AND a.org_id=w.org_id
       AND a.workflow_run_id=w.id::text AND a.workflow_id=w.workflow_id::text
    JOIN public.intelligence_outcome_events m ON m.org_id=a.org_id
       AND m.workflow_run_id=a.workflow_run_id AND m.workflow_id=a.workflow_id
       AND m.metadata->>'verified_from_actioned_outcome_id'=a.id::text
       AND m.id<>a.id AND m.entity_id=a.entity_id AND m.entity_type=a.entity_type
    CROSS JOIN LATERAL (
      SELECT split_part(r.invoke_action,'.',1) AS system_key,
        (m.metadata->>'metric_key') || '|' ||
          lower(split_part(r.invoke_action,'.',1) || '|' || a.entity_type || '|' || a.entity_id) AS claim_key
    ) k
    WHERE auth.role()='service_role' AND w.org_id=p_org_id AND w.id=p_run_id
      AND w.environment_id=p_environment_id AND w.environment COLLATE "C"=p_environment
      AND w.run_type='execute' AND w.approval_status='approved'
      AND public.read_core_governed_decision_exact(
        w.org_id,w.environment_id,w.environment,l.consumer,l.policy_version,l.segment_key,l.selected_key,r.id
      )->>'run_id'=w.id::text
      AND a.outcome_event='play_business_result' AND a.metadata->>'verification_state'='ACTIONED'
      AND a.metadata->'write_verified'='true'::jsonb
      AND a.metadata->>'nexus_core_receipt_id'=r.id::text
      AND a.metadata->>'nexus_environment_id'=w.environment_id::text
      AND a.metadata->'action_tools' @> jsonb_build_array(r.invoke_action)
      AND a.entity_id=r.result #>> '{data,id}' AND nullif(btrim(a.entity_id),'') IS NOT NULL
      AND nullif(btrim(a.entity_type),'') IS NOT NULL AND nullif(k.system_key,'') IS NOT NULL
      AND nullif(a.metadata->>'play_key','') IS NOT NULL AND nullif(a.metadata->>'play_version','') IS NOT NULL
      AND a.metadata->>'play_key'=m.metadata->>'play_key' AND a.metadata->>'play_version'=m.metadata->>'play_version'
      AND coalesce(w.parameters #> '{play,objective_id}','null'::jsonb)=a.metadata->'objective_id'
      AND a.metadata->'objective_id'=m.metadata->'objective_id'
      AND m.outcome_event='play_business_result' AND m.measurement_status='recorded'
      AND m.core_measurement_attested IS TRUE
      AND m.metadata->'verified'='true'::jsonb AND m.metadata->'source_of_record_verified'='true'::jsonb
      AND m.metadata->'provider_acceptance_is_business_verification'='false'::jsonb
      AND m.metadata->>'outcome_type'='business_metric' AND m.metadata->>'measurement_engine'='outcome_pack_recipe/v1'
      AND ((m.metadata->>'verification_state'='VERIFIED SUCCESS' AND m.metadata->'counted_in_total'='true'::jsonb)
        OR (m.metadata->>'verification_state'='VERIFIED FAILURE' AND m.metadata->'counted_in_total'='false'::jsonb))
      AND m.measured_at>=greatest(r.dispatch_committed_at,a.created_at)
      AND m.measured_at<=statement_timestamp() AND m.created_at>=a.created_at AND a.created_at IS NOT NULL
      AND m.before_value::text NOT IN ('NaN','Infinity','-Infinity')
      AND m.after_value::text NOT IN ('NaN','Infinity','-Infinity')
      AND nullif(btrim(m.metadata->>'verification_method'),'') IS NOT NULL
      AND nullif(btrim(m.metadata->>'metric_key'),'') IS NOT NULL
      AND jsonb_typeof(m.metadata->'recipe_key')='string' AND nullif(btrim(m.metadata->>'recipe_key'),'') IS NOT NULL
      AND jsonb_typeof(m.metadata->'pack_id')='string' AND nullif(btrim(m.metadata->>'pack_id'),'') IS NOT NULL
      AND a.metadata->'source_record_candidates' @> jsonb_build_array(jsonb_build_object(
        'system',k.system_key,'record_type',a.entity_type,'record_id',a.entity_id,
        'recipe_key',m.metadata->'recipe_key','pack_id',m.metadata->'pack_id'
      ))
      AND m.metadata->'source_records'=jsonb_build_array(jsonb_build_object(
        'system',k.system_key,'record_type',a.entity_type,'record_id',a.entity_id
      ))
      AND m.metadata->>'claim_key'=k.claim_key AND m.metadata->>'decision_key'=a.id::text || '|' || k.claim_key
    ORDER BY m.measured_at DESC,m.id LIMIT 20
  ) q
$$;
REVOKE ALL ON FUNCTION public.read_core_durable_outcome(uuid,uuid,text,uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.read_core_durable_outcome(uuid,uuid,text,uuid) TO service_role;
