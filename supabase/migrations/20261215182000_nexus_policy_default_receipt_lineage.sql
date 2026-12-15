-- Additive scoped advisory provenance. This change does not enable a reviewer or alter approval.
BEGIN;
-- Disposable qualification draft only. No connection to a managed database.
CREATE TABLE public.nexus_policy_default_observations (
    step_row_id uuid PRIMARY KEY REFERENCES public.workflow_steps(id) ON DELETE CASCADE,
    model_call_id uuid NOT NULL UNIQUE REFERENCES public.model_calls(id) ON DELETE CASCADE,
    org_id uuid NOT NULL,
    environment_id uuid NOT NULL,
    objective_id uuid NOT NULL,
    revision_id uuid NOT NULL,
    play_run_id uuid NOT NULL REFERENCES public.play_runs(id) ON DELETE CASCADE,
    run_id uuid NOT NULL REFERENCES public.workflow_runs(id) ON DELETE CASCADE,
    workflow_version_id uuid NOT NULL,
    run_hash text NOT NULL,
    step_key text NOT NULL,
    action_key text NOT NULL,
    recommendation_id uuid NOT NULL,
    selection_basis text NOT NULL DEFAULT 'policy_default' CHECK (selection_basis='policy_default')
);
ALTER TABLE public.nexus_policy_default_observations ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.nexus_policy_default_observations
    FROM PUBLIC, anon, authenticated, service_role, gravitre_model_attestor;

-- The existing moderator principal vouches for the approved default and canonical
-- UUID. Neither a raw completion nor service-role access can publish attribution.
CREATE FUNCTION public.attest_nexus_policy_default(
    p_org uuid,p_env uuid,p_goal uuid,p_rev uuid,p_play uuid,p_run uuid,p_step uuid,
    p_action text,p_call uuid,p_model text,p_provider text,p_rec uuid
) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
BEGIN
    IF p_rec IS NULL OR p_rec='00000000-0000-0000-0000-000000000000'::uuid
       OR nullif(btrim(p_action),'') IS NULL OR p_action<>btrim(p_action) THEN
        RETURN false;
    END IF;
    INSERT INTO public.nexus_policy_default_observations
      (step_row_id,model_call_id,org_id,environment_id,objective_id,revision_id,play_run_id,
       run_id,workflow_version_id,run_hash,step_key,action_key,recommendation_id)
    SELECT s.id,c.id,r.org_id,r.environment_id,p_goal,p_rev,pr.id,r.id,
           r.workflow_version_id,r.run_hash,s.step_id,p_action,p_rec
      FROM public.workflow_runs r
      JOIN public.workflow_steps s ON s.run_id=r.id AND s.org_id=r.org_id AND s.id=p_step
      JOIN public.environments e ON e.id=r.environment_id AND e.org_id=r.org_id AND e.is_active IS TRUE
      JOIN public.play_runs pr ON pr.id=p_play AND pr.org_id=r.org_id
      JOIN public.goal_plans g ON g.id=p_rev AND g.goal_id=p_goal AND g.org_id=r.org_id
      JOIN public.model_calls c ON c.id=p_call AND c.org_id=r.org_id
     WHERE r.id=p_run AND r.org_id=p_org AND r.environment_id=p_env AND r.run_type='execute'
       AND r.status='pending_approval' AND r.approval_status='pending_approval'
       AND r.workflow_version_id IS NOT NULL AND r.run_hash<>''
       AND s.step_type='invoke_tool' AND s.status='pending'
       AND r.parameters#>>'{play,run_id}'=pr.id::text
       AND r.parameters#>>'{play,key}'=pr.play_key
       AND r.parameters#>>'{play,objective_id}'=p_goal::text
       AND pr.metadata->>'objective_id'=p_goal::text
       AND pr.metadata#>'{objective_execution,version}'='1'::jsonb
       AND pr.metadata#>>'{objective_execution,environment_id}'=p_env::text
       AND pr.metadata#>>'{objective_execution,revision}'=p_rev::text
       AND g.estimated_impact->>'environmentId'=p_env::text
       AND c.task_type='decision_reasoning' AND c.cache_hit IS FALSE AND c.used_fallback IS FALSE
       AND c.model_name COLLATE "C"=p_model AND c.provider COLLATE "C"=p_provider
       AND (SELECT count(*) FROM jsonb_array_elements(
             CASE WHEN jsonb_typeof(r.definition_snapshot->'steps')='array'
                  THEN r.definition_snapshot->'steps' ELSE '[]'::jsonb END) AS x(step)
             WHERE x.step->>'id'=s.step_id OR 
                (x.step->>'type'='invoke_tool' AND x.step#>>'{config,action}'=p_action))=1
       AND EXISTS (SELECT 1 FROM jsonb_array_elements(
             CASE WHEN jsonb_typeof(r.definition_snapshot->'steps')='array'
                  THEN r.definition_snapshot->'steps' ELSE '[]'::jsonb END) AS x(step)
              WHERE x.step->>'id'=s.step_id AND x.step->>'type'='invoke_tool'
                AND x.step#>>'{config,action}'=p_action)
       AND (SELECT count(*) FROM jsonb_array_elements(
             CASE WHEN jsonb_typeof(g.proposed_steps)='array'
                  THEN g.proposed_steps ELSE '[]'::jsonb END) AS x(step)
             WHERE x.step->>'playKey'=pr.play_key)=1
       AND EXISTS (SELECT 1 FROM jsonb_array_elements(
             CASE WHEN jsonb_typeof(g.proposed_steps)='array'
                  THEN g.proposed_steps ELSE '[]'::jsonb END) AS x(step)
              WHERE x.step->>'playKey'=pr.play_key AND x.step->>'status'='ready')
     FOR SHARE OF r,s,pr,g,c,e
     ON CONFLICT DO NOTHING;
    RETURN FOUND;
END
$$;
REVOKE ALL ON FUNCTION public.attest_nexus_policy_default(uuid,uuid,uuid,uuid,uuid,uuid,uuid,text,uuid,text,text,uuid)
   FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.attest_nexus_policy_default(uuid,uuid,uuid,uuid,uuid,uuid,uuid,text,uuid,text,text,uuid)
   TO gravitre_model_attestor;


-- Sandbox-only candidate. Install atomically with the policy-default writer.
-- Existing learned rows retain their meaning. The claim carries no customer content.
LOCK TABLE public.nexus_model_call_attestations, public.nexus_policy_default_observations
  IN SHARE ROW EXCLUSIVE MODE;
CREATE TABLE public.nexus_model_call_custody (
  model_call_id uuid PRIMARY KEY REFERENCES public.model_calls(id) ON DELETE CASCADE,
  basis text NOT NULL CHECK (basis IN ('learned_model', 'policy_default'))
);
ALTER TABLE public.nexus_model_call_custody ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.nexus_model_call_custody FROM PUBLIC, anon, authenticated, service_role, gravitre_model_attestor;
INSERT INTO public.nexus_model_call_custody (model_call_id,basis)
 SELECT model_call_id,'learned_model' FROM public.nexus_model_call_attestations
 UNION ALL
 SELECT model_call_id,'policy_default' FROM public.nexus_policy_default_observations;

CREATE FUNCTION public.pin_nexus_model_call_custody() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE kind text;
BEGIN
  IF TG_TABLE_SCHEMA IS DISTINCT FROM 'public' THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='unexpected Nexus observation table';
  END IF;
  kind := CASE TG_TABLE_NAME
    WHEN 'nexus_model_call_attestations' THEN 'learned_model'
    WHEN 'nexus_policy_default_observations' THEN 'policy_default'
    ELSE NULL END;
  IF kind IS NULL THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='unexpected Nexus observation table';
  END IF;
  -- AFTER INSERT: replays that did not insert a row never consume a claim.
  -- The unique key serializes both writers even in different transactions.
  INSERT INTO public.nexus_model_call_custody VALUES (NEW.model_call_id,kind)
   ON CONFLICT DO NOTHING;
  IF NOT FOUND THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Nexus model call already assigned';
  END IF;
  RETURN NULL;
END
$$;
REVOKE ALL ON FUNCTION public.pin_nexus_model_call_custody()
  FROM PUBLIC, anon, authenticated, service_role, gravitre_model_attestor;
CREATE TRIGGER claim_nexus_learned_model_call AFTER INSERT ON public.nexus_model_call_attestations
  FOR EACH ROW EXECUTE FUNCTION public.pin_nexus_model_call_custody();
CREATE TRIGGER claim_nexus_policy_default_model_call AFTER INSERT ON public.nexus_policy_default_observations
  FOR EACH ROW EXECUTE FUNCTION public.pin_nexus_model_call_custody();


-- Draft: narrow readback for the default-only advisory path. Not a credit or approval.
CREATE FUNCTION public.policy_default_recommendation_for_receipt(
  p_org uuid,p_run uuid,p_receipt uuid
) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
  SELECT CASE WHEN count(*)=1 THEN (array_agg(o.recommendation_id))[1] ELSE NULL END
   FROM public.nexus_policy_default_observations o
   JOIN public.nexus_model_call_custody c ON c.model_call_id=o.model_call_id AND c.basis='policy_default'
   JOIN public.workflow_runs r ON r.id=o.run_id AND r.org_id=o.org_id
   JOIN public.workflow_steps s
     ON s.run_id=r.id AND s.org_id=r.org_id
   JOIN public.play_runs pr
     ON pr.id=o.play_run_id AND pr.org_id=r.org_id
   JOIN public.write_invoke_idempotency w
     ON w.authority_run_id=r.id AND w.org_id=r.org_id
  WHERE r.id=p_run AND r.org_id=p_org
    AND r.environment_id=o.environment_id AND r.run_type='execute' AND r.approval_status='approved'
    AND r.workflow_version_id=o.workflow_version_id AND r.run_hash=o.run_hash
    AND s.id=o.step_row_id AND s.step_id=o.step_key AND s.step_type='invoke_tool'
    AND r.parameters#>>'{play,objective_id}'=o.objective_id::text
    AND r.parameters#>>'{play,run_id}'=pr.id::text
    AND pr.metadata->>'objective_id'=o.objective_id::text
    AND pr.metadata#>'{objective_execution,version}'='1'::jsonb
    AND pr.metadata#>>'{objective_execution,environment_id}'=r.environment_id::text
    AND pr.metadata#>>'{objective_execution,revision}'=o.revision_id::text
    AND (SELECT count(*) FROM jsonb_array_elements(
           CASE WHEN jsonb_typeof(pr.workflow_run_ids)='array' THEN pr.workflow_run_ids
                ELSE '[]'::jsonb END) AS x(id) WHERE x.id=to_jsonb(r.id::text))=1
    AND (SELECT count(*) FROM jsonb_array_elements(
           CASE WHEN jsonb_typeof(r.definition_snapshot->'steps')='array'
                THEN r.definition_snapshot->'steps' ELSE '[]'::jsonb END) AS x(step)
          WHERE x.step->>'id'=s.step_id OR
             (x.step->>'type'='invoke_tool' AND x.step#>>'{config,action}'=o.action_key))=1
    AND EXISTS (SELECT 1 FROM jsonb_array_elements(
           CASE WHEN jsonb_typeof(r.definition_snapshot->'steps')='array'
                THEN r.definition_snapshot->'steps' ELSE '[]'::jsonb END) AS x(step)
          WHERE x.step->>'id'=s.step_id AND x.step->>'type'='invoke_tool'
            AND x.step#>>'{config,action}'=o.action_key)
    AND o.selection_basis='policy_default'
    AND NOT EXISTS (SELECT 1 FROM public.core_planner_step_handoffs h
       WHERE h.org_id=r.org_id AND h.run_id=r.id AND h.action_key=o.action_key)
    AND w.id=p_receipt AND w.invoke_action=o.action_key AND w.status='completed'
    AND w.dispatch_committed_at IS NOT NULL AND w.claim_generation>0
    AND w.dispatch_claim_generation=w.claim_generation
    AND (SELECT count(*) FROM public.write_invoke_idempotency c
          WHERE c.org_id=w.org_id AND c.authority_run_id=r.id AND c.invoke_action=w.invoke_action
            AND c.status='completed' AND c.dispatch_committed_at IS NOT NULL
            AND c.claim_generation>0 AND c.dispatch_claim_generation=c.claim_generation)=1
    AND auth.role()='service_role'
$$;
REVOKE ALL ON FUNCTION public.policy_default_recommendation_for_receipt(uuid,uuid,uuid)
  FROM PUBLIC, anon, authenticated, gravitre_model_attestor;
GRANT EXECUTE ON FUNCTION public.policy_default_recommendation_for_receipt(uuid,uuid,uuid)
  TO service_role;


COMMIT;
