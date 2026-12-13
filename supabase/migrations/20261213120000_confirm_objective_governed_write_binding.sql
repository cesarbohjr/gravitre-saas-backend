-- D08 / C06: confirm any eligible governed write for an Objective revision.
-- Version 1 (confirm_objective_capability_binding) stays the typed Freshservice
-- ticket form. This function is the connector-neutral version 2: it checks the
-- same organization, administrator, environment, revision, connector and
-- plan-step authority, with the connector's system taken from the action key
-- instead of a fixed provider. The Python capability contract has already
-- validated the arguments against the catalog schema and re-read the record.
-- A prepared revision is not an approval or dispatch permit.
CREATE OR REPLACE FUNCTION public.confirm_objective_governed_write_binding(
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
 v_vendor text;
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
 IF jsonb_typeof(binding) IS DISTINCT FROM 'object'
    OR coalesce(binding->>'action','') !~ '^[a-z0-9_]+[.][A-Za-z0-9_.]+$'
 THEN RETURN NULL; END IF;
 v_vendor := split_part(binding->>'action','.',1);

 SELECT * INTO connector FROM public.connectors WHERE id=p_connector AND org_id=p_org
    AND environment=p_env_name AND deleted_at IS NULL
    AND coalesce(vendor,type)=v_vendor
    AND status IN ('active','connected','healthy','syncing') FOR SHARE;
 IF NOT FOUND
    OR connector.config->>'auth_provider' IS DISTINCT FROM 'managed'
    OR coalesce(binding->>'version','') IS DISTINCT FROM '2'
    OR binding->>'connector_id' IS DISTINCT FROM p_connector::text
    OR (binding->>'connector_revision')::timestamptz IS DISTINCT FROM connector.updated_at
    OR binding#>>'{scope,org_id}' IS DISTINCT FROM p_org::text
    OR binding#>>'{scope,environment_id}' IS DISTINCT FROM p_env::text
    OR binding#>>'{scope,environment_name}' IS DISTINCT FROM p_env_name
    OR binding#>>'{scope,objective_id}' IS DISTINCT FROM p_objective::text
    OR binding#>>'{scope,revision_id}' IS DISTINCT FROM p_expected::text
    OR binding#>>'{scope,actor_id}' IS DISTINCT FROM p_actor::text
    OR jsonb_typeof(binding->'arguments') IS DISTINCT FROM 'object'
    OR (binding->'arguments' ? 'connector_id' AND binding#>>'{arguments,connector_id}' IS DISTINCT FROM p_connector::text)
    OR octet_length((binding->'arguments')::text) > 16384
    OR (binding->'record_id' IS NOT NULL AND jsonb_typeof(binding->'record_id') <> 'null'
        AND (jsonb_typeof(binding->'record_id') <> 'string' OR length(binding->>'record_id') NOT BETWEEN 1 AND 256))
    OR ((binding->>'record_id') IS NULL) IS DISTINCT FROM ((binding->>'read_action') IS NULL)
    OR ((binding->>'record_id') IS NULL) IS DISTINCT FROM ((binding->>'observed_digest') IS NULL)
    OR ((binding->>'read_action') IS NOT NULL AND split_part(binding->>'read_action','.',1) IS DISTINCT FROM v_vendor)
    OR ((binding->>'observed_digest') IS NOT NULL AND binding->>'observed_digest' !~ '^[a-f0-9]{64}$')
    OR NOT EXISTS (SELECT 1 FROM jsonb_array_elements(plan.proposed_steps) step
      WHERE step->>'playKey'=binding#>>'{scope,play_key}' AND EXISTS (
       SELECT 1 FROM jsonb_each_text(coalesce(step->'capabilityActions','{}')) a
       WHERE a.value=binding->>'action' AND step->'capabilityVendors'->>a.key=v_vendor))
 THEN RETURN NULL; END IF;
 IF plan.id<>p_expected THEN RETURN jsonb_build_object('status','replayed','revisionId',plan.id); END IF;

 -- Persist only typed metadata, even if a caller accidentally supplied extras.
 binding := jsonb_build_object(
    'version',2,'action',binding->>'action','connector_id',p_connector,
    'connector_revision',connector.updated_at,'arguments',binding->'arguments',
    'record_id',binding->'record_id','read_action',binding->'read_action',
    'observed_digest',binding->'observed_digest',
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
         jsonb_build_object('revisionId',revision_id,'parentRevisionId',p_expected,'environmentId',p_env,
                            'bindingVersion',2,'action',binding->>'action'));
 RETURN jsonb_build_object('status','prepared','revisionId',revision_id);
END;
$$;
REVOKE ALL ON FUNCTION public.confirm_objective_governed_write_binding(uuid,uuid,uuid,text,uuid,uuid,uuid,text,jsonb)
 FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.confirm_objective_governed_write_binding(uuid,uuid,uuid,text,uuid,uuid,uuid,text,jsonb)
 TO service_role;
