-- A prepared Objective revision is not an approval or dispatch permit.
CREATE OR REPLACE FUNCTION public.confirm_objective_capability_binding(
 p_org uuid, p_actor uuid, p_env uuid, p_env_name text, p_objective uuid,
 p_expected uuid, p_connector uuid, p_selection text, p_binding jsonb
) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path=''
AS $$
DECLARE
 goal public.goals%ROWTYPE;
 plan public.goal_plans%ROWTYPE;
 connector public.connectors%ROWTYPE;
 binding jsonb;
 root text;
 revision_id uuid;
BEGIN
 IF p_selection IS NULL OR p_selection !~ '^[a-f0-9]{64}$' THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.organization_members
  WHERE org_id=p_org AND user_id=p_actor AND role IN ('owner','admin') FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.environments
  WHERE id=p_env AND org_id=p_org AND name=p_env_name AND is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT * INTO goal FROM public.goals WHERE id=p_objective AND org_id=p_org AND category='objective' FOR UPDATE;
 IF NOT FOUND OR goal.success_metrics#>>'{contract,environmentId}' IS DISTINCT FROM p_env::text
 THEN RETURN NULL; END IF;
 root := goal.success_metrics#>>'{promotion,revisionId}';
 SELECT * INTO plan FROM public.goal_plans
  WHERE goal_id=p_objective AND org_id=p_org AND estimated_impact->>'environmentId'=p_env::text
    AND (estimated_impact->>'promotionRootId') IS NOT DISTINCT FROM root
    AND estimated_impact->>'revision' ~ '^[1-9][0-9]{0,8}$'
  ORDER BY (estimated_impact->>'revision')::integer DESC, created_at DESC, id DESC LIMIT 1;
 IF NOT FOUND THEN RETURN NULL; END IF;
 IF plan.id<>p_expected THEN
   IF plan.estimated_impact->>'bindingParentId' IS DISTINCT FROM p_expected::text
      OR plan.estimated_impact->>'bindingSelection' IS DISTINCT FROM p_selection
   THEN RETURN NULL; END IF;
   binding := plan.estimated_impact->'capabilityInputBinding';
 ELSE
   IF p_binding IS NULL THEN RETURN NULL; END IF;
   binding := p_binding;
 END IF;

 SELECT * INTO connector FROM public.connectors WHERE id=p_connector AND org_id=p_org
    AND environment=p_env_name AND deleted_at IS NULL
    AND coalesce(vendor,type)='freshservice'
    AND status IN ('active','connected','healthy','syncing') FOR SHARE;
 IF NOT FOUND OR jsonb_typeof(binding) IS DISTINCT FROM 'object'
    OR connector.config->>'auth_provider' IS DISTINCT FROM 'managed'
    OR binding->>'connector_id' IS DISTINCT FROM p_connector::text
    OR (binding->>'connector_revision')::timestamptz IS DISTINCT FROM connector.updated_at
    OR binding#>>'{scope,org_id}' IS DISTINCT FROM p_org::text
    OR binding#>>'{scope,environment_id}' IS DISTINCT FROM p_env::text
    OR binding#>>'{scope,environment_name}' IS DISTINCT FROM p_env_name
    OR binding#>>'{scope,objective_id}' IS DISTINCT FROM p_objective::text
    OR binding#>>'{scope,revision_id}' IS DISTINCT FROM p_expected::text
    OR binding#>>'{scope,actor_id}' IS DISTINCT FROM p_actor::text
    OR binding->>'provider_workspace_id' IS DISTINCT FROM connector.config->>'freshservice_workspace_id'
    OR binding->>'provider_client_id' IS DISTINCT FROM connector.config->>'freshservice_client_id'
    OR binding->>'action' IS DISTINCT FROM 'freshservice.tickets.update_status'
    OR coalesce(binding->>'due_by','') !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]+)?Z$'
    OR coalesce(binding->>'target_status','') NOT IN ('2','3','4','5')
    OR coalesce(binding->>'record_id','') !~ '^[1-9][0-9]{0,18}$'
    OR coalesce(binding->>'observed_status','') !~ '^[1-9][0-9]{0,18}$'
    OR NOT EXISTS (SELECT 1 FROM jsonb_array_elements(plan.proposed_steps) step
      WHERE step->>'playKey'=binding#>>'{scope,play_key}' AND EXISTS (
       SELECT 1 FROM jsonb_each_text(coalesce(step->'capabilityActions','{}')) a
       WHERE a.value=binding->>'action' AND step->'capabilityVendors'->>a.key='freshservice'))
 THEN RETURN NULL; END IF;
 IF plan.id<>p_expected THEN RETURN jsonb_build_object('status','replayed','revisionId',plan.id); END IF;

 -- Persist only typed metadata, even if a caller accidentally supplied extras.
 binding := jsonb_build_object(
    'version',1,'action',binding->>'action','connector_id',p_connector,
    'connector_revision',connector.updated_at,'provider_workspace_id',binding->'provider_workspace_id',
    'provider_client_id',binding->'provider_client_id','record_id',binding->'record_id',
    'observed_status',binding->'observed_status','target_status',binding->'target_status',
    'due_by',binding->>'due_by',
    'scope',jsonb_build_object('org_id',p_org,'actor_id',p_actor,'environment_id',p_env,
       'environment_name',p_env_name,'objective_id',p_objective,'revision_id',p_expected,
       'play_key',binding#>>'{scope,play_key}'));
 INSERT INTO public.goal_plans(org_id,goal_id,proposed_steps,required_connectors,required_agents,approval_gates,estimated_impact)
 VALUES (p_org,p_objective,plan.proposed_steps,plan.required_connectors,plan.required_agents,plan.approval_gates,
    plan.estimated_impact || jsonb_build_object('revision',(plan.estimated_impact->>'revision')::integer+1,
      'planned_at',clock_timestamp(),'reason','confirmed_capability_input','bindingParentId',p_expected,
      'bindingSelection',p_selection,'capabilityInputBinding',binding,'bindingDispatchable',false))
 RETURNING id INTO revision_id;
 INSERT INTO public.audit_events(org_id,actor_id,action,resource_type,resource_id,metadata)
 VALUES (p_org,p_actor,'goal.inputs_confirmed','goal',p_objective,
         jsonb_build_object('revisionId',revision_id,'parentRevisionId',p_expected,'environmentId',p_env));
 RETURN jsonb_build_object('status','prepared','revisionId',revision_id);
END;
$$;
REVOKE ALL ON FUNCTION public.confirm_objective_capability_binding(uuid,uuid,uuid,text,uuid,uuid,uuid,text,jsonb)
 FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.confirm_objective_capability_binding(uuid,uuid,uuid,text,uuid,uuid,uuid,text,jsonb)
 TO service_role;
