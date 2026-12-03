-- Core audit-only partial Play outcomes. No scheduler, backfill, or learner.
-- Environment -> run -> step lock order follows environment deletion and its run FK.
CREATE FUNCTION public.append_core_partial_play_outcome(
    p_org_id uuid, p_environment_id uuid, p_run_id uuid, p_step_id uuid,
    p_outcome_id uuid, p_action text, p_entity_type text, p_entity_id text
) RETURNS uuid
LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE
    env public.environments%ROWTYPE;
    r public.workflow_runs%ROWTYPE;
    s public.workflow_steps%ROWTYPE;
    play jsonb;
    proof jsonb;
    prior public.intelligence_outcome_events%ROWTYPE;
    n_existing bigint;
    written uuid;
    occurred timestamptz;
BEGIN
    IF p_outcome_id IS NULL OR nullif(btrim(p_action), '') IS NULL
       OR nullif(btrim(p_entity_type), '') IS NULL OR nullif(btrim(p_entity_id), '') IS NULL THEN
        RETURN NULL;
    END IF;
    -- Lock the scoped row even if inactive: a committed outcome can be read
    -- back after deactivation, but inactive state never authorizes an INSERT.
    SELECT e.* INTO env FROM public.environments e
      WHERE e.id=p_environment_id AND e.org_id=p_org_id
        AND e.name COLLATE "C" IN ('dev','qa','test','staging','sandbox','synthetic')
      FOR SHARE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    SELECT w.* INTO r FROM public.workflow_runs w
      WHERE w.id=p_run_id AND w.org_id=p_org_id AND w.environment_id=env.id
        AND w.environment COLLATE "C"=env.name COLLATE "C" AND w.status='partial_success'
        AND w.run_type='execute' AND w.approval_status='approved'
        AND w.workflow_id IS NOT NULL AND w.workflow_version_id IS NOT NULL AND nullif(w.run_hash,'') IS NOT NULL
        AND w.parameters->>'core_partial_play_recording_mode'='verified-step-v1'
      FOR SHARE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    play := r.parameters->'play';
    IF play->>'execution_authority' IS DISTINCT FROM 'canonical_workflow_runtime'
       OR nullif(btrim(play->>'key'),'') IS NULL THEN RETURN NULL; END IF;

    SELECT w.* INTO s FROM public.workflow_steps w
      WHERE w.id=p_step_id AND w.run_id=r.id AND w.org_id=r.org_id
        AND w.step_type='invoke_tool' AND w.status='completed'
      FOR UPDATE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    proof := s.output_snapshot->'verification';
    IF s.output_snapshot->'success' IS DISTINCT FROM 'true'::jsonb
       OR s.output_snapshot->'outcome_verified' IS DISTINCT FROM 'true'::jsonb
       OR s.output_snapshot->'already_existed'='true'::jsonb
       OR coalesce(s.output_snapshot->>'outcome_effect','') NOT IN ('created','updated','deleted')
       OR proof->'verified' IS DISTINCT FROM 'true'::jsonb
       OR s.output_snapshot->>'invoke_action' IS DISTINCT FROM p_action
       OR proof->>'action' IS DISTINCT FROM p_action
       OR proof->>'resource_id' IS DISTINCT FROM p_entity_id
       OR nullif(btrim(proof->>'verified_at'),'') IS NULL
       OR nullif(btrim(proof->>'read_action'),'') IS NULL
       OR proof->>'read_action'=p_action
       OR split_part(proof->>'read_action','.',1) IS DISTINCT FROM split_part(p_action,'.',1)
       OR coalesce(
            nullif(btrim(s.output_snapshot->>'entity_id'),''),
            nullif(btrim(s.output_snapshot->>'list_id'),''),
            nullif(btrim(s.output_snapshot->>'contact_id'),''),
            nullif(btrim(s.output_snapshot->>'id'),''),
            nullif(btrim(s.output_snapshot#>>'{data,list_id}'),''),
            nullif(btrim(s.output_snapshot#>>'{data,contact_id}'),''),
            nullif(btrim(s.output_snapshot#>>'{data,id}'),'')
          ) IS DISTINCT FROM p_entity_id THEN
        RETURN NULL;
    END IF;

    -- Serialize by the exact persisted step even if a service caller supplies
    -- a different stable ID. Old dev-candidate rows can be read but not rewritten.
    SELECT count(*) INTO n_existing FROM (
      SELECT 1 FROM public.intelligence_outcome_events o
      WHERE o.org_id=r.org_id AND o.outcome_event='play_business_result'
        AND o.workflow_run_id::text=r.id::text
        AND o.metadata->>'core_workflow_step_row_id'=s.id::text
      LIMIT 2
    ) existing;
    IF n_existing > 1 THEN RETURN NULL; END IF;
    IF n_existing = 1 THEN
        SELECT o.* INTO prior FROM public.intelligence_outcome_events o
          WHERE o.org_id=r.org_id AND o.outcome_event='play_business_result'
            AND o.workflow_run_id::text=r.id::text
            AND o.metadata->>'core_workflow_step_row_id'=s.id::text;
        IF prior.id=p_outcome_id AND prior.workflow_id::text=r.workflow_id::text
           AND prior.entity_type=p_entity_type AND prior.entity_id=p_entity_id
           AND prior.measurement_status='actioned'
           AND prior.metadata->>'core_run_environment_id'=env.id::text
           AND prior.metadata->>'core_run_environment'=env.name
           AND prior.metadata->>'verification_state'='ACTIONED' AND prior.metadata->'verified'='false'::jsonb
           AND prior.metadata->'action_tools'=jsonb_build_array(p_action)
           AND prior.metadata->'source_record_candidates'='[]'::jsonb
           AND NOT (prior.metadata ? 'nexus_core_receipt_id') THEN
            RETURN prior.id;
        END IF;
        RETURN NULL;
    END IF;
    IF env.is_active IS DISTINCT FROM true THEN RETURN NULL; END IF;

    occurred := coalesce(s.completed_at,r.completed_at);
    IF occurred IS NULL THEN RETURN NULL; END IF;
    INSERT INTO public.intelligence_outcome_events(
        id,org_id,outcome_event,entity_type,entity_id,workflow_id,workflow_run_id,measurement_status,metadata
    ) VALUES (
        p_outcome_id,r.org_id,'play_business_result',p_entity_type,p_entity_id,
        r.workflow_id,r.id,'actioned',jsonb_build_object(
            'contract','play_business_result/v1','play_key',play->>'key',
            'play_version',coalesce(play->>'version','1'),'play_instance_id',r.id,
            'objective_id',play->'objective_id','outcome_type','action_execution',
            'attribution_type','none','verification_state','ACTIONED','verified',false,
            'core_workflow_step_row_id',s.id,'core_run_environment',env.name,
            'core_run_environment_id',env.id,'execution_terminal_status','partial_success',
            'provider_acceptance_is_business_verification',false,'write_verified',true,
            'action_tools',jsonb_build_array(p_action),'source_records','[]'::jsonb,
            'evidence_ids','[]'::jsonb,'source_record_candidates','[]'::jsonb,
            'source_record_keys',jsonb_build_array(lower(split_part(p_action,'.',1)||'|'||p_entity_type||'|'||p_entity_id)),
            'occurred_at',occurred,'recorded_at',statement_timestamp())
    ) ON CONFLICT (id) DO NOTHING RETURNING id INTO written;
    RETURN written;
END;
$$;

REVOKE ALL ON FUNCTION public.append_core_partial_play_outcome(uuid,uuid,uuid,uuid,uuid,text,text,text)
  FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.append_core_partial_play_outcome(uuid,uuid,uuid,uuid,uuid,text,text,text)
  TO service_role;
