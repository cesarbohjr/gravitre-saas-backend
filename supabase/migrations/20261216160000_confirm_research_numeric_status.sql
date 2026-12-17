-- One atomic target confirmation, not a continuation or write approval.
-- Application re-verifies the exact evidence before invoking this service-only RPC.
CREATE OR REPLACE FUNCTION public.confirm_objective_research_target(
 p_org uuid, p_env uuid, p_env_name text, p_actor uuid, p_objective uuid,
 p_expected uuid, p_fingerprint text, p_expected_metrics jsonb, p_contract jsonb, p_plan jsonb
) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path=''
AS $$
DECLARE
 goal public.goals%ROWTYPE;
 plan public.goal_plans%ROWTYPE;
 contract jsonb;
 research jsonb;
 receipt jsonb;
 new_target jsonb;
 new_revision uuid;
 impact jsonb;
BEGIN
 IF p_env_name IS NULL OR p_env_name NOT IN ('synthetic','staging')
    OR p_fingerprint IS NULL OR p_fingerprint !~ '^[a-f0-9]{64}$' THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.organization_members
  WHERE org_id=p_org AND user_id=p_actor AND role IN ('owner','admin') FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.environments
  WHERE id=p_env AND org_id=p_org AND name=p_env_name AND is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT * INTO goal FROM public.goals WHERE id=p_objective AND org_id=p_org AND category='objective' FOR UPDATE;
 IF NOT FOUND OR goal.status NOT IN ('draft','active')
    OR goal.success_metrics IS DISTINCT FROM p_expected_metrics
    OR goal.success_metrics ? 'promotion' OR goal.success_metrics ? 'continuation'
    OR goal.success_metrics#>>'{contract,environmentId}' IS DISTINCT FROM p_env::text
 THEN RETURN NULL; END IF;
 contract := goal.success_metrics->'contract';
 SELECT * INTO plan FROM public.goal_plans
  WHERE goal_id=p_objective AND org_id=p_org
  ORDER BY CASE WHEN estimated_impact->>'revision' ~ '^[1-9][0-9]{0,8}$'
                THEN (estimated_impact->>'revision')::integer ELSE 0 END DESC,
           created_at DESC, id DESC LIMIT 1;
 IF NOT FOUND OR plan.estimated_impact->>'environmentId' IS DISTINCT FROM p_env::text
    OR coalesce(plan.estimated_impact->>'revision','') !~ '^[1-9][0-9]{0,8}$'
    OR plan.estimated_impact ?| array['capabilityInputBinding','bindingParentId','bindingDispatchable']
 THEN RETURN NULL; END IF;
 IF plan.id IS DISTINCT FROM p_expected THEN
    receipt := contract->'targetConfirmation';
    IF receipt IS NULL OR receipt IS DISTINCT FROM plan.estimated_impact->'targetConfirmation'
       OR receipt->>'actorId' IS DISTINCT FROM p_actor::text
       OR receipt->>'parentRevisionId' IS DISTINCT FROM p_expected::text
       OR receipt->>'revisionId' IS DISTINCT FROM plan.id::text
       OR receipt->>'environmentId' IS DISTINCT FROM p_env::text
       OR receipt->>'evidenceFingerprint' IS DISTINCT FROM p_fingerprint
       OR receipt->'target' IS DISTINCT FROM contract->'target'
       OR receipt->'executionAuthorized' IS DISTINCT FROM 'false'::jsonb
    THEN RETURN NULL; END IF;
    RETURN jsonb_build_object('status','replayed','objectiveId',p_objective,'revisionId',plan.id,
                               'targetConfirmation',receipt,'executionAuthorized',false);
 END IF;
 IF goal.status IS DISTINCT FROM 'draft' THEN RETURN NULL; END IF;
 research := plan.estimated_impact->'targetResearch';
 IF jsonb_typeof(p_contract) IS DISTINCT FROM 'object' OR jsonb_typeof(p_plan) IS DISTINCT FROM 'object'
    OR contract->>'metricKey' IS DISTINCT FROM 'won_revenue'
    OR contract->>'unit' IS DISTINCT FROM 'currency'
    OR contract->>'direction' IS DISTINCT FROM 'increase'
    OR contract->>'definitionSource' IS DISTINCT FROM 'platform'
    OR coalesce(contract->'constraints','{}'::jsonb) IS DISTINCT FROM '{}'::jsonb
    OR contract#>>'{target,value}' IS NOT NULL OR contract#>>'{target,requested}' IS NOT NULL
    OR coalesce(contract#>>'{target,relative}','') NOT IN ('','false')
    OR research->>'status' IS DISTINCT FROM 'proposal'
    OR research->>'evidenceFingerprint' IS DISTINCT FROM p_fingerprint
    OR research->>'environmentId' IS DISTINCT FROM p_env::text
    OR research->>'metricKey' IS DISTINCT FROM contract->>'metricKey'
    OR research->>'sourceSystem' IS DISTINCT FROM contract->>'sourceSystem'
    OR research->>'measurementRecipe' IS DISTINCT FROM contract->>'verificationRecipe'
    OR research->'requiresConfirmation' IS DISTINCT FROM 'true'::jsonb
    OR research->'executionAuthorized' IS DISTINCT FROM 'false'::jsonb
    OR research->'notAForecast' IS DISTINCT FROM 'true'::jsonb
    OR research#>>'{target,start}' IS DISTINCT FROM contract#>>'{target,window,start}'
    OR coalesce(research->>'currency','') !~ '^[A-Z]{3}$'
    OR (contract#>>'{target,currency}' IS NOT NULL AND contract#>>'{target,currency}' IS DISTINCT FROM research->>'currency')
    OR coalesce(research#>>'{target,value}','') !~ '^[0-9]+([.][0-9]+)?([eE][+-]?[0-9]{1,3})?$'
 THEN RETURN NULL; END IF;
 IF (research#>>'{target,value}')::numeric <= 0
    OR (research#>>'{target,value}')::numeric > 20000000000000000
    OR (contract#>>'{target,window,start}')::date < (clock_timestamp() AT TIME ZONE 'UTC')::date
    OR (research#>>'{target,endExclusive}')::date IS DISTINCT FROM (contract#>>'{target,window,end}')::date + 1
 THEN RETURN NULL; END IF;
 new_target := (contract->'target') || jsonb_build_object(
    'value',(research#>>'{target,value}')::numeric, 'requested',(research#>>'{target,value}')::numeric,
    'currency',research->>'currency', 'numericStatus','specified');
 IF p_contract->'target' IS DISTINCT FROM new_target
    OR p_contract->'definitionConfirmed' IS DISTINCT FROM 'true'::jsonb
    OR p_contract->>'confirmedBy' IS DISTINCT FROM p_actor::text
    OR p_contract ? 'targetConfirmationRequired' OR p_contract ? 'targetConfirmation'
    OR (p_contract - array['target','gap','definitionConfirmed','confirmedBy']) IS DISTINCT FROM
       (contract - array['target','gap','definitionConfirmed','confirmedBy','targetConfirmationRequired'])
    OR jsonb_typeof(p_plan->'proposed_steps') IS DISTINCT FROM 'array'
    OR jsonb_typeof(p_plan->'required_connectors') IS DISTINCT FROM 'array'
    OR jsonb_typeof(p_plan->'approval_gates') IS DISTINCT FROM 'array'
    OR jsonb_typeof(p_plan->'estimated_impact') IS DISTINCT FROM 'object'
 THEN RETURN NULL; END IF;
 new_revision := gen_random_uuid();
 receipt := jsonb_build_object('actorId',p_actor,'environmentId',p_env,'parentRevisionId',p_expected,
   'revisionId',new_revision,'evidenceFingerprint',p_fingerprint,'target',new_target,
   'confirmedAt',clock_timestamp(),'executionAuthorized',false);
 impact := ((p_plan->'estimated_impact') - array['targetResearch','targetConfirmation','bindingParentId',
   'bindingSelection','capabilityInputBinding','bindingDispatchable','promotionRootId','predecessorId'])
   || jsonb_build_object('revision',(plan.estimated_impact->>'revision')::integer+1,
       'reason','confirmed_research_target','predecessorId',p_expected,'environmentId',p_env,
       'targetConfirmation',receipt,'planned_at',clock_timestamp());
 INSERT INTO public.goal_plans(id,org_id,goal_id,proposed_steps,required_connectors,approval_gates,estimated_impact)
 VALUES(new_revision,p_org,p_objective,p_plan->'proposed_steps',
        ARRAY(SELECT jsonb_array_elements_text(p_plan->'required_connectors')),
        p_plan->'approval_gates',impact);
 UPDATE public.goals SET success_metrics=jsonb_set(goal.success_metrics,'{contract}',
   p_contract || jsonb_build_object('targetConfirmation',receipt)),updated_at=clock_timestamp()
 WHERE id=p_objective AND org_id=p_org;
 INSERT INTO public.audit_events(org_id,actor_id,action,resource_type,resource_id,metadata)
 VALUES(p_org,p_actor,'goal.research_target_confirmed','goal',p_objective,
   jsonb_build_object('revisionId',new_revision,'parentRevisionId',p_expected,'environmentId',p_env,
                      'evidenceFingerprint',p_fingerprint));
 RETURN jsonb_build_object('status','confirmed','objectiveId',p_objective,'revisionId',new_revision,
                           'targetConfirmation',receipt,'executionAuthorized',false);
EXCEPTION WHEN unique_violation THEN
 -- The existing shared successor index arbitrates with replans and input confirmations.
 -- Roll back the whole subtransaction; never update the goal without its revision.
 RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION public.confirm_objective_research_target(uuid,uuid,text,uuid,uuid,uuid,text,jsonb,jsonb,jsonb)
 FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.confirm_objective_research_target(uuid,uuid,text,uuid,uuid,uuid,text,jsonb,jsonb,jsonb)
 TO service_role;
