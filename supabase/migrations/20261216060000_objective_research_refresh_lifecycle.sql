-- Append-only refresh of an unconfirmed draft. The existing successor index
-- arbitrates confirmation/refresh races; no contract or execution authority changes.
CREATE OR REPLACE FUNCTION public.append_objective_research_refresh(
 p_org uuid, p_env uuid, p_env_name text, p_actor uuid, p_objective uuid,
 p_expected uuid, p_expected_metrics jsonb, p_mode text, p_day date, p_research jsonb
) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path=''
AS $$
DECLARE
 goal public.goals%ROWTYPE;
 plan public.goal_plans%ROWTYPE;
 contract jsonb;
 prior jsonb;
 grant_state jsonb;
 refresh_state jsonb;
 research jsonb;
 new_revision uuid;
 stamp timestamptz := clock_timestamp();
BEGIN
 IF p_env_name IS NULL OR p_env_name NOT IN ('synthetic','staging')
    OR p_mode IS NULL OR p_mode NOT IN ('manual','enable_daily','stop_daily','scheduled')
    OR p_day IS DISTINCT FROM (stamp AT TIME ZONE 'UTC')::date THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.organization_members
  WHERE org_id=p_org AND user_id=p_actor AND role IN ('owner','admin') FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.environments
  WHERE id=p_env AND org_id=p_org AND name=p_env_name AND is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT * INTO goal FROM public.goals WHERE id=p_objective AND org_id=p_org AND category='objective' FOR UPDATE;
 IF NOT FOUND OR goal.status IS DISTINCT FROM 'draft'
    OR goal.success_metrics IS DISTINCT FROM p_expected_metrics
    OR goal.success_metrics ?| array['promotion','continuation']
 THEN RETURN NULL; END IF;
 contract := goal.success_metrics->'contract';
 IF contract->>'environmentId' IS DISTINCT FROM p_env::text
    OR contract->'targetConfirmationRequired' IS DISTINCT FROM 'true'::jsonb
    OR contract ? 'targetConfirmation'
    OR contract->>'metricKey' IS DISTINCT FROM 'won_revenue'
    OR contract->>'definitionSource' IS DISTINCT FROM 'platform'
    OR contract#>>'{target,value}' IS NOT NULL OR contract#>>'{target,requested}' IS NOT NULL
    OR coalesce(contract#>>'{target,relative}','') NOT IN ('','false')
 THEN RETURN NULL; END IF;
 SELECT * INTO plan FROM public.goal_plans WHERE goal_id=p_objective AND org_id=p_org
 ORDER BY CASE WHEN estimated_impact->>'revision' ~ '^[1-9][0-9]{0,8}$'
               THEN (estimated_impact->>'revision')::integer ELSE 0 END DESC, created_at DESC,id DESC LIMIT 1;
 IF NOT FOUND OR plan.id IS DISTINCT FROM p_expected
    OR plan.estimated_impact->>'environmentId' IS DISTINCT FROM p_env::text
    OR coalesce(plan.estimated_impact->>'revision','') !~ '^[1-9][0-9]{0,8}$'
    OR plan.estimated_impact ?| array['targetConfirmation','capabilityInputBinding','bindingParentId','bindingDispatchable']
 THEN RETURN NULL; END IF;
 prior := coalesce(plan.estimated_impact->'researchRefresh','{}'::jsonb);
 grant_state := prior->'grant';
 IF p_mode <> 'stop_daily' THEN
    IF contract#>>'{target,window,kind}' IS DISTINCT FROM 'dated'
       OR contract#>>'{target,window,timezone}' IS DISTINCT FROM 'UTC'
       OR coalesce(contract#>>'{target,window,start}','') !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
       OR (contract#>>'{target,window,start}')::date < p_day
       OR jsonb_typeof(p_research) IS DISTINCT FROM 'object'
       OR p_research->'executionAuthorized' IS DISTINCT FROM 'false'::jsonb
       OR p_research->'requiresConfirmation' IS DISTINCT FROM 'true'::jsonb
       OR coalesce(p_research->>'status','') NOT IN ('proposal','unknown')
    THEN RETURN NULL; END IF;
    IF p_research->>'status'='proposal' THEN
       IF p_research->>'environmentId' IS DISTINCT FROM p_env::text
          OR p_research->>'metricKey' IS DISTINCT FROM contract->>'metricKey'
          OR p_research->>'sourceSystem' IS DISTINCT FROM contract->>'sourceSystem'
          OR p_research->>'measurementRecipe' IS DISTINCT FROM contract->>'verificationRecipe'
          OR coalesce(p_research->>'evidenceFingerprint','') !~ '^[a-f0-9]{64}$'
          OR p_research#>>'{baseline,endExclusive}' IS DISTINCT FROM p_day::text
          OR p_research#>>'{target,start}' IS DISTINCT FROM contract#>>'{target,window,start}'
          OR p_research->'notAForecast' IS DISTINCT FROM 'true'::jsonb
       THEN RETURN NULL; END IF;
       research := p_research;
    ELSE
       -- Unknown results never retain a stale target or fingerprint.
       research := jsonb_build_object('status','unknown','reason','fresh_comparable_source_evidence_unavailable',
                                      'requiresConfirmation',true,'executionAuthorized',false);
    END IF;
 ELSE
    IF p_research IS NOT NULL THEN RETURN NULL; END IF;
    research := plan.estimated_impact->'targetResearch';
 END IF;
 IF p_mode='scheduled' THEN
    IF jsonb_typeof(grant_state) IS DISTINCT FROM 'object'
       OR grant_state->>'actorId' IS DISTINCT FROM p_actor::text
       OR grant_state->>'orgId' IS DISTINCT FROM p_org::text
       OR grant_state->>'environmentId' IS DISTINCT FROM p_env::text
       OR grant_state->>'environmentName' IS DISTINCT FROM p_env_name
       OR grant_state->>'objectiveId' IS DISTINCT FROM p_objective::text
       OR grant_state->'readOnly' IS DISTINCT FROM 'true'::jsonb
       OR grant_state->>'issuedAt' IS NULL OR grant_state->>'expiresAt' IS NULL
       OR (grant_state->>'issuedAt')::timestamptz > stamp
       OR (grant_state->>'expiresAt')::timestamptz <= stamp
       OR (grant_state->>'expiresAt')::timestamptz > (grant_state->>'issuedAt')::timestamptz + interval '168 hours'
       OR prior->>'lastCheckedDay' IS NULL OR (prior->>'lastCheckedDay')::date >= p_day
    THEN RETURN NULL; END IF;
 ELSIF p_mode='enable_daily' THEN
    grant_state := jsonb_build_object('actorId',p_actor,'orgId',p_org,'environmentId',p_env,
       'environmentName',p_env_name,'objectiveId',p_objective,'readOnly',true,'issuedAt',stamp,'expiresAt',stamp+interval '168 hours');
 ELSIF p_mode='stop_daily' THEN
    IF grant_state IS NULL OR grant_state='null'::jsonb THEN
       RETURN jsonb_build_object('status','unchanged','objectiveId',p_objective,'revisionId',plan.id,
                                  'targetResearch',plan.estimated_impact->'targetResearch','executionAuthorized',false);
    END IF;
    grant_state := NULL;
 ELSIF p_mode='manual' AND prior->>'lastCheckedDay'=p_day::text
       AND research IS NOT DISTINCT FROM plan.estimated_impact->'targetResearch' THEN
    RETURN jsonb_build_object('status','unchanged','objectiveId',p_objective,'revisionId',plan.id,
                                  'targetResearch',plan.estimated_impact->'targetResearch','executionAuthorized',false);
 END IF;
 refresh_state := jsonb_build_object('actorId',p_actor,'mode',p_mode,'changedDay',p_day,
     'lastCheckedDay',CASE WHEN p_mode='stop_daily' THEN prior->'lastCheckedDay' ELSE to_jsonb(p_day) END,
     'grant',grant_state,'executionAuthorized',false);
 INSERT INTO public.goal_plans(org_id,goal_id,proposed_steps,required_connectors,required_agents,approval_gates,estimated_impact)
 VALUES(p_org,p_objective,plan.proposed_steps,plan.required_connectors,plan.required_agents,plan.approval_gates,
     plan.estimated_impact || jsonb_build_object('revision',(plan.estimated_impact->>'revision')::integer+1,
       'predecessorId',p_expected,'reason','research_refresh_'||p_mode,'planned_at',stamp,
       'targetResearch',research,'researchRefresh',refresh_state))
 RETURNING id INTO new_revision;
 INSERT INTO public.audit_events(org_id,actor_id,action,resource_type,resource_id,metadata)
 VALUES(p_org,p_actor,'goal.research_refresh','goal',p_objective,
   jsonb_build_object('revisionId',new_revision,'parentRevisionId',p_expected,'environmentId',p_env,'mode',p_mode,
                      'evidenceStatus',research->>'status','executionAuthorized',false));
 RETURN jsonb_build_object('status',CASE WHEN p_mode='stop_daily' THEN 'stopped' ELSE 'refreshed' END,
                           'objectiveId',p_objective,'revisionId',new_revision,'targetResearch',research,
                           'grantExpiresAt',grant_state->'expiresAt','executionAuthorized',false);
EXCEPTION WHEN unique_violation THEN
 RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION public.append_objective_research_refresh(uuid,uuid,text,uuid,uuid,uuid,jsonb,text,date,jsonb)
 FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.append_objective_research_refresh(uuid,uuid,text,uuid,uuid,uuid,jsonb,text,date,jsonb)
 TO service_role;
