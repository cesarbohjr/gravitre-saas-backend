-- A separate explicit continuation opt-in on an already confirmed research target.
-- No new goal, plan revision, action approval, or provider write. Service role only.
CREATE OR REPLACE FUNCTION public.enable_confirmed_objective_continuation(
 p_org uuid, p_env uuid, p_env_name text, p_actor uuid, p_objective uuid,
 p_expected uuid, p_fingerprint text, p_expected_metrics jsonb
) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path=''
AS $$
DECLARE
 goal public.goals%ROWTYPE;
 plan public.goal_plans%ROWTYPE;
 contract jsonb;
 receipt jsonb;
 consent jsonb;
 target_end date;
BEGIN
 IF p_env_name IS NULL OR p_env_name NOT IN ('synthetic','staging')
    OR p_fingerprint IS NULL OR p_fingerprint !~ '^[a-f0-9]{64}$'
    OR jsonb_typeof(p_expected_metrics) IS DISTINCT FROM 'object'
 THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.organization_members
  WHERE org_id=p_org AND user_id=p_actor AND role IN ('owner','admin') FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.environments
  WHERE id=p_env AND org_id=p_org AND name=p_env_name AND is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT * INTO goal FROM public.goals WHERE id=p_objective AND org_id=p_org AND category='objective' FOR UPDATE;
 IF NOT FOUND OR goal.status NOT IN ('draft','active')
    OR goal.success_metrics ? 'promotion'
    OR goal.success_metrics#>>'{contract,environmentId}' IS DISTINCT FROM p_env::text
 THEN RETURN NULL; END IF;
 contract := goal.success_metrics->'contract';
 receipt := contract->'targetConfirmation';
 SELECT * INTO plan FROM public.goal_plans
  WHERE goal_id=p_objective AND org_id=p_org
  ORDER BY CASE WHEN estimated_impact->>'revision' ~ '^[1-9][0-9]{0,8}$'
                THEN (estimated_impact->>'revision')::integer ELSE 0 END DESC,
           created_at DESC, id DESC LIMIT 1 FOR SHARE;
 IF NOT FOUND OR plan.id IS DISTINCT FROM p_expected
    OR coalesce(plan.estimated_impact->>'revision','') !~ '^[1-9][0-9]{0,8}$'
    OR plan.estimated_impact->>'environmentId' IS DISTINCT FROM p_env::text
    OR plan.estimated_impact ?| array['capabilityInputBinding','bindingParentId','bindingDispatchable','targetResearch']
    OR contract ? 'targetConfirmationRequired'
    OR contract->>'metricKey' IS DISTINCT FROM 'won_revenue'
    OR contract->>'unit' IS DISTINCT FROM 'currency'
    OR contract->>'direction' IS DISTINCT FROM 'increase'
    OR contract->>'definitionSource' IS DISTINCT FROM 'platform'
    OR contract->'definitionConfirmed' IS DISTINCT FROM 'true'::jsonb
    OR contract->>'confirmedBy' IS DISTINCT FROM p_actor::text
    OR jsonb_typeof(receipt) IS DISTINCT FROM 'object'
    OR receipt IS DISTINCT FROM plan.estimated_impact->'targetConfirmation'
    OR receipt->>'actorId' IS DISTINCT FROM p_actor::text
    OR receipt->>'revisionId' IS DISTINCT FROM p_expected::text
    OR receipt->>'environmentId' IS DISTINCT FROM p_env::text
    OR receipt->>'evidenceFingerprint' IS DISTINCT FROM p_fingerprint
    OR receipt->'target' IS DISTINCT FROM contract->'target'
    OR receipt->'executionAuthorized' IS DISTINCT FROM 'false'::jsonb
    OR jsonb_typeof(contract#>'{target,value}') IS DISTINCT FROM 'number'
    OR coalesce(contract#>>'{target,currency}','') !~ '^[A-Z]{3}$'
    OR contract#>>'{target,window,kind}' IS DISTINCT FROM 'dated'
    OR contract#>>'{target,window,timezone}' IS DISTINCT FROM 'UTC'
    OR coalesce(contract#>>'{target,window,end}','') !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
 THEN RETURN NULL; END IF;
 consent := goal.success_metrics->'continuation';
 IF consent IS NOT NULL THEN
    -- The racing initial request may have read the same metrics before consent.
    -- Allow only the identical receipt; never replace another actor/revision.
    IF goal.status IS DISTINCT FROM 'active'
       OR (goal.success_metrics IS DISTINCT FROM p_expected_metrics
           AND (goal.success_metrics - 'continuation') IS DISTINCT FROM p_expected_metrics)
       OR consent->>'mode' IS DISTINCT FROM 'unattended_with_approval'
       OR consent->>'actorId' IS DISTINCT FROM p_actor::text
       OR consent->>'environmentId' IS DISTINCT FROM p_env::text
       OR consent->>'definitionConfirmedBy' IS DISTINCT FROM 'member'
       OR consent->>'revisionId' IS DISTINCT FROM p_expected::text
       OR consent->>'targetEvidenceFingerprint' IS DISTINCT FROM p_fingerprint
       OR consent->'executionAuthorized' IS DISTINCT FROM 'false'::jsonb
    THEN RETURN NULL; END IF;
    RETURN jsonb_build_object('status','replayed','objectiveId',p_objective,'revisionId',p_expected,
                              'continuation',consent,'executionAuthorized',false);
 END IF;
 target_end := (contract#>>'{target,window,end}')::date;
 IF goal.status IS DISTINCT FROM 'draft'
    OR goal.success_metrics IS DISTINCT FROM p_expected_metrics
    OR (contract#>>'{target,value}')::numeric <= 0
    OR target_end < (clock_timestamp() AT TIME ZONE 'UTC')::date
 THEN RETURN NULL; END IF;
 -- The pre-existing active-continuation unique index arbitrates concurrent
 -- opt-ins/creates. Also refuse any already active matching objective.
 IF EXISTS (SELECT 1 FROM public.goals other WHERE other.org_id=p_org
    AND other.id<>p_objective AND other.category='objective' AND other.status='active'
    AND other.success_metrics#>>'{contract,environmentId}'=p_env::text
    AND other.success_metrics#>>'{contract,metricKey}'=contract->>'metricKey'
    AND (other.success_metrics#>>'{contract,target,period}') IS NOT DISTINCT FROM (contract#>>'{target,period}'))
 THEN RETURN NULL; END IF;
 consent := jsonb_build_object('mode','unattended_with_approval','actorId',p_actor,'environmentId',p_env,
    'definitionConfirmedBy','member','consentedAt',clock_timestamp(),'revisionId',p_expected,
    'targetEvidenceFingerprint',p_fingerprint,'executionAuthorized',false);
 UPDATE public.goals SET success_metrics=goal.success_metrics || jsonb_build_object('continuation',consent),
    status='active',updated_at=clock_timestamp()
 WHERE id=p_objective AND org_id=p_org;
 INSERT INTO public.audit_events(org_id,actor_id,action,resource_type,resource_id,metadata)
 VALUES(p_org,p_actor,'objective.continuation_consented','goal',p_objective,
    jsonb_build_object('environmentId',p_env,'revisionId',p_expected,'targetEvidenceFingerprint',p_fingerprint,
                       'executionAuthorized',false));
 RETURN jsonb_build_object('status','consented','objectiveId',p_objective,'revisionId',p_expected,
                          'continuation',consent,'executionAuthorized',false);
EXCEPTION WHEN unique_violation OR invalid_datetime_format OR datetime_field_overflow THEN
 -- Atomic rollback on the existing scope race; malformed dates fail closed.
 RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION public.enable_confirmed_objective_continuation(uuid,uuid,text,uuid,uuid,uuid,text,jsonb)
 FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.enable_confirmed_objective_continuation(uuid,uuid,text,uuid,uuid,uuid,text,jsonb)
 TO service_role;
