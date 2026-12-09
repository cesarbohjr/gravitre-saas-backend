-- Same run/approver and original active environment at the provider boundary.
-- Only the existing recovery lease can authorize a recovery attempt.
CREATE OR REPLACE FUNCTION public.scoped_batch_graph_effect_allowed(
 p_org_id uuid,p_run_id uuid,p_environment_name text,p_environment_id uuid,p_actor_id uuid,p_lease uuid
) RETURNS boolean
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = ''
AS $$
 SELECT EXISTS(
  SELECT 1 FROM public.workflow_runs r JOIN public.environments e
    ON e.id=r.environment_id AND e.org_id=r.org_id AND e.name=r.environment
  WHERE r.id=p_run_id AND r.org_id=p_org_id AND r.environment=p_environment_name
    AND r.environment_id=p_environment_id AND e.is_active IS TRUE
    AND r.parameters->'_workflow_batch_continuation'->'version'='1'::jsonb
    AND r.parameters->'_workflow_batch_continuation'->>'phase'='dispatch_started'
    AND r.parameters->'_workflow_batch_continuation'->>'actor_id'=p_actor_id::text
    AND r.parameters->'_workflow_batch_continuation'->>'environment_id'=p_environment_id::text
    AND CASE WHEN p_lease IS NULL THEN r.status='running'
                  AND NOT (r.parameters->'_workflow_batch_continuation' ? 'recovery_generation')
                  AND NOT public.graph_recovery_lease_active(p_run_id)
             ELSE r.status IN ('paused','running') AND public.assert_graph_recovery_lease(p_run_id,p_lease) END
 );
$$;
REVOKE ALL ON FUNCTION public.scoped_batch_graph_effect_allowed(uuid,uuid,text,uuid,uuid,uuid)
 FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.scoped_batch_graph_effect_allowed(uuid,uuid,text,uuid,uuid,uuid)
 TO service_role;

-- Commit readback only against the still-applicable original running step.
CREATE OR REPLACE FUNCTION public.persist_scoped_batch_graph_readback(
 p_org_id uuid,p_run_id uuid,p_environment_name text,p_environment_id uuid,p_actor_id uuid,p_lease uuid,
 p_step_id uuid,p_step_input jsonb,p_reconciled_status text,p_proof jsonb
) RETURNS boolean
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
BEGIN
 IF p_lease IS NULL OR p_reconciled_status IS DISTINCT FROM 'applied'
    OR p_proof->'outcome_verified' IS DISTINCT FROM 'true'::jsonb
    OR p_proof->'verification'->'verified' IS DISTINCT FROM 'true'::jsonb
    OR coalesce(p_proof->'verification'->>'method','') NOT IN ('entity_get+field_assert','provider_authoritative_get')
    OR nullif(p_proof->>'resource_id','') IS NULL
    OR p_proof->'verification'->>'resource_id' IS DISTINCT FROM p_proof->>'resource_id'
    THEN RETURN false; END IF;
 PERFORM 1 FROM public.environments WHERE id=p_environment_id AND org_id=p_org_id
    AND name=p_environment_name AND is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN false; END IF;
 PERFORM 1 FROM public.workflow_runs WHERE id=p_run_id AND org_id=p_org_id
    AND status='paused' AND environment_id=p_environment_id FOR UPDATE;
 IF NOT FOUND OR NOT public.scoped_batch_graph_effect_allowed(
    p_org_id,p_run_id,p_environment_name,p_environment_id,p_actor_id,p_lease) THEN RETURN false; END IF;

 UPDATE public.workflow_steps s
 SET status='completed', output_snapshot=p_proof, error_code=NULL, error_message=NULL,
     completed_at=clock_timestamp()
 WHERE s.id=p_step_id AND s.run_id=p_run_id AND s.org_id=p_org_id AND s.status='running'
   AND coalesce(s.input_snapshot,'null'::jsonb)=coalesce(p_step_input,'null'::jsonb);
 RETURN FOUND;
END;
$$;
REVOKE ALL ON FUNCTION public.persist_scoped_batch_graph_readback(uuid,uuid,text,uuid,uuid,uuid,uuid,jsonb,text,jsonb)
 FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.persist_scoped_batch_graph_readback(uuid,uuid,text,uuid,uuid,uuid,uuid,jsonb,text,jsonb)
 TO service_role;

-- Executor checkpoint CAS, staged until callers carry the same exact batch
-- and generation to every effect and receipt boundary.
CREATE OR REPLACE FUNCTION public.persist_scoped_batch_graph_checkpoint(
 p_org_id uuid,p_run_id uuid,p_environment_name text,p_environment_id uuid,p_actor_id uuid,
 p_lease uuid,p_batch_id uuid,p_generation bigint,p_expected jsonb,p_checkpoint jsonb
) RETURNS boolean
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
DECLARE marker jsonb;
BEGIN
 IF p_batch_id IS NULL OR p_generation IS NULL OR p_generation<0
    OR jsonb_typeof(p_checkpoint) IS DISTINCT FROM 'object'
    OR p_checkpoint->>'pause_reason' IS DISTINCT FROM 'executor_in_flight'
    OR nullif(p_checkpoint->>'paused_at_node','') IS NULL
 THEN RETURN false; END IF;

 PERFORM 1 FROM public.environments
  WHERE id=p_environment_id AND org_id=p_org_id AND name=p_environment_name AND is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN false; END IF;
 SELECT parameters->'_workflow_batch_continuation' INTO marker FROM public.workflow_runs
  WHERE id=p_run_id AND org_id=p_org_id AND environment=p_environment_name
    AND environment_id=p_environment_id AND status='running'
    AND parameters->'_graph_execution' IS NOT DISTINCT FROM p_expected FOR UPDATE;
 IF NOT FOUND OR marker->>'batch_id' IS DISTINCT FROM p_batch_id::text
    OR coalesce(marker->'recovery_generation','0'::jsonb) IS DISTINCT FROM to_jsonb(p_generation)
 THEN RETURN false; END IF;
 IF p_lease IS NOT NULL THEN
   PERFORM 1 FROM public.workflow_recovery_leases
    WHERE run_id=p_run_id AND org_id=p_org_id AND token=p_lease AND lease_expires_at>clock_timestamp() FOR SHARE;
   IF NOT FOUND THEN RETURN false; END IF;
 END IF;
 IF NOT public.scoped_batch_graph_effect_allowed(
    p_org_id,p_run_id,p_environment_name,p_environment_id,p_actor_id,p_lease
 ) THEN RETURN false; END IF;

 UPDATE public.workflow_runs SET parameters=parameters ||
    jsonb_build_object('_graph_execution',p_checkpoint,'paused_at_node',p_checkpoint->>'paused_at_node')
  WHERE id=p_run_id AND org_id=p_org_id;
 RETURN FOUND;
END;
$$;
REVOKE ALL ON FUNCTION public.persist_scoped_batch_graph_checkpoint(uuid,uuid,text,uuid,uuid,uuid,uuid,bigint,jsonb,jsonb)
 FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.persist_scoped_batch_graph_checkpoint(uuid,uuid,text,uuid,uuid,uuid,uuid,bigint,jsonb,jsonb)
 TO service_role;
