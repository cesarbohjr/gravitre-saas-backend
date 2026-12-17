-- One measurement successor after the approved original run and independent
-- source decision settle. No mutation of the approved revision or new dispatch.
CREATE OR REPLACE FUNCTION public.settle_objective_in_run_target(
 p_org uuid, p_env uuid, p_env_name text, p_objective uuid, p_expected uuid,
 p_expected_metrics jsonb, p_run uuid, p_gate_step uuid, p_audit uuid, p_result uuid
) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path=''
AS $$
DECLARE
 goal public.goals%ROWTYPE;
 plan public.goal_plans%ROWTYPE;
 run public.workflow_runs%ROWTYPE;
 step public.workflow_steps%ROWTYPE;
 result public.intelligence_outcome_events%ROWTYPE;
 old_contract jsonb;
 new_contract jsonb;
 receipt jsonb;
 audit_receipt jsonb;
 successor uuid;
 impact jsonb;
 actor uuid;
BEGIN
 IF p_env_name IS NULL OR p_env_name NOT IN ('staging','synthetic') THEN RETURN jsonb_build_object('status','deferred','reason','environment_not_qualified'); END IF;
 PERFORM 1 FROM public.environments WHERE id=p_env AND org_id=p_org
   AND name=p_env_name AND is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN jsonb_build_object('status','deferred','reason','environment_unavailable'); END IF;
 SELECT * INTO run FROM public.workflow_runs WHERE id=p_run AND org_id=p_org FOR SHARE;
 IF NOT FOUND OR run.status IS DISTINCT FROM 'completed' OR run.run_type IS DISTINCT FROM 'execute'
    OR run.approval_status IS DISTINCT FROM 'approved' OR run.environment IS DISTINCT FROM p_env_name
    OR run.environment_id IS DISTINCT FROM p_env
    OR run.parameters->>'_core_objective_environment' IS DISTINCT FROM p_env::text
    OR run.parameters#>>'{play,objective_id}' IS DISTINCT FROM p_objective::text
 THEN RETURN jsonb_build_object('status','deferred','reason','run_scope'); END IF;
 SELECT * INTO goal FROM public.goals WHERE id=p_objective AND org_id=p_org
   AND category='objective' FOR UPDATE;
 IF NOT FOUND OR goal.status IS DISTINCT FROM 'active'
    OR goal.success_metrics IS DISTINCT FROM p_expected_metrics
    OR goal.success_metrics ? 'promotion'
    OR goal.success_metrics#>>'{continuation,mode}' IS DISTINCT FROM 'unattended_with_approval'
    OR goal.success_metrics#>>'{continuation,environmentId}' IS DISTINCT FROM p_env::text
    OR goal.success_metrics#>>'{continuation,actorId}' IS DISTINCT FROM run.triggered_by::text
 THEN RETURN jsonb_build_object('status','deferred','reason','goal_cas_or_consent'); END IF;
 old_contract := goal.success_metrics->'contract';
 IF old_contract->>'environmentId' IS DISTINCT FROM p_env::text
    OR old_contract->>'metricKey' IS DISTINCT FROM 'won_revenue'
    OR old_contract->>'unit' IS DISTINCT FROM 'currency'
    OR old_contract->>'direction' IS DISTINCT FROM 'increase'
    OR old_contract->>'definitionSource' IS DISTINCT FROM 'platform'
    OR coalesce(old_contract->'constraints','{}'::jsonb) IS DISTINCT FROM '{}'::jsonb
    OR old_contract#>>'{target,value}' IS NOT NULL OR old_contract#>>'{target,requested}' IS NOT NULL
    OR coalesce(old_contract#>>'{target,relative}','') NOT IN ('','false')
    OR old_contract ? 'targetConfirmation' THEN RETURN jsonb_build_object('status','deferred','reason','contract_not_targetless'); END IF;
 SELECT * INTO plan FROM public.goal_plans WHERE org_id=p_org AND goal_id=p_objective
   ORDER BY CASE WHEN estimated_impact->>'revision' ~ '^[1-9][0-9]{0,8}$'
              THEN (estimated_impact->>'revision')::integer ELSE 0 END DESC,
            created_at DESC,id DESC LIMIT 1;
 IF NOT FOUND OR plan.id IS DISTINCT FROM p_expected
    OR plan.estimated_impact->>'environmentId' IS DISTINCT FROM p_env::text
    OR coalesce(plan.estimated_impact->>'revision','') !~ '^[1-9][0-9]{0,8}$'
    OR plan.estimated_impact ?| array['capabilityInputBinding','bindingParentId','bindingDispatchable']
 THEN RETURN jsonb_build_object('status','deferred','reason','plan_cas_or_binding'); END IF;
 -- No simultaneous continuation on the frozen revision. The normal claim
 -- machinery and goal row lock still arbitrate any new authorized execution.
 IF EXISTS (SELECT 1 FROM public.workflow_runs other
   WHERE other.org_id=p_org AND other.id<>p_run AND other.environment_id=p_env
     AND other.parameters#>>'{play,objective_id}'=p_objective::text
     AND other.status NOT IN ('completed','failed','cancelled','partial_success','verification_inconclusive'))
 THEN RETURN jsonb_build_object('status','deferred','reason','competing_run'); END IF;
 PERFORM 1 FROM public.play_runs play
   WHERE play.org_id=p_org AND play.id::text=run.parameters#>>'{play,run_id}'
     AND play.play_key=run.parameters#>>'{play,key}' AND play.created_by=run.triggered_by
     AND p_run=ANY(play.workflow_run_ids)
     AND play.metadata->>'objective_id'=p_objective::text
     AND play.metadata->>'execution_authority'='canonical_workflow_runtime'
     AND play.metadata#>>'{objective_execution,revision}'=p_expected::text
     AND play.metadata#>>'{objective_execution,environment_id}'=p_env::text FOR SHARE;
 IF NOT FOUND THEN RETURN jsonb_build_object('status','deferred','reason','play_lineage'); END IF;
 SELECT * INTO step FROM public.workflow_steps
   WHERE id=p_gate_step AND org_id=p_org AND run_id=p_run FOR SHARE;
 IF NOT FOUND OR step.status IS DISTINCT FROM 'completed' OR step.completed_at IS NULL
    OR step.output_snapshot->'approved' IS DISTINCT FROM 'true'::jsonb
    OR step.output_snapshot->>'decision' IS DISTINCT FROM 'approved' THEN RETURN jsonb_build_object('status','deferred','reason','gate_not_approved'); END IF;
 receipt := step.output_snapshot->'objective_target_confirmation';
 new_contract := receipt->'confirmedContract';
 IF receipt->>'runId' IS DISTINCT FROM p_run::text
    OR receipt->>'gateId' IS DISTINCT FROM step.step_id
    OR receipt->>'objectiveId' IS DISTINCT FROM p_objective::text
    OR receipt->>'parentRevisionId' IS DISTINCT FROM p_expected::text
    OR receipt->>'environmentId' IS DISTINCT FROM p_env::text
    OR receipt->'executionAuthorized' IS DISTINCT FROM 'false'::jsonb
    OR coalesce(receipt->>'evidenceFingerprint','') !~ '^[a-f0-9]{64}$'
    OR receipt->>'actorId' IS NULL OR receipt->>'confirmedAt' IS NULL
 THEN RETURN jsonb_build_object('status','deferred','reason','gate_receipt_identity'); END IF;
 IF jsonb_typeof(new_contract) IS DISTINCT FROM 'object'
    OR new_contract->'target' IS DISTINCT FROM receipt->'target'
    OR new_contract->'definitionConfirmed' IS DISTINCT FROM 'true'::jsonb
    OR new_contract->>'confirmedBy' IS DISTINCT FROM receipt->>'actorId'
    OR new_contract ?| array['targetConfirmationRequired','targetConfirmation']
 THEN RETURN jsonb_build_object('status','deferred','reason','confirmed_contract_shape'); END IF;
 IF (new_contract - array['target','gap','definitionConfirmed','confirmedBy']) IS DISTINCT FROM
       (old_contract - array['target','gap','definitionConfirmed','confirmedBy','targetConfirmationRequired'])
    OR ((new_contract->'target') - array['value','requested','currency','numericStatus']) IS DISTINCT FROM
       ((old_contract->'target') - array['value','requested','currency','numericStatus'])
 THEN RETURN jsonb_build_object('status','deferred','reason','confirmed_contract_changed'); END IF;
 IF new_contract#>>'{target,numericStatus}' IS DISTINCT FROM 'specified'
    OR new_contract#>'{target,value}' IS DISTINCT FROM new_contract#>'{target,requested}'
    OR jsonb_typeof(new_contract#>'{target,value}') IS DISTINCT FROM 'number'
    OR (new_contract#>>'{target,value}')::numeric <= 0
    OR (new_contract#>>'{target,value}')::numeric > 20000000000000000
    OR coalesce(new_contract#>>'{target,currency}','') !~ '^[A-Z]{3}$'
    OR (old_contract#>>'{target,currency}' IS NOT NULL AND old_contract#>>'{target,currency}'
         IS DISTINCT FROM new_contract#>>'{target,currency}')
    OR (receipt->>'confirmedAt')::timestamptz > step.completed_at
 THEN RETURN jsonb_build_object('status','deferred','reason','confirmed_contract_evidence'); END IF;
 actor := (receipt->>'actorId')::uuid;
 IF actor=run.triggered_by THEN RETURN jsonb_build_object('status','deferred','reason','self_confirmation'); END IF;
 SELECT metadata INTO audit_receipt FROM public.audit_events WHERE id=p_audit AND org_id=p_org
    AND actor_id=actor AND resource_type='workflow_run' AND resource_id=p_run
    AND action='objective.in_run_target_confirmed' FOR SHARE;
 IF NOT FOUND OR audit_receipt IS DISTINCT FROM (receipt-'confirmedContract') THEN RETURN jsonb_build_object('status','deferred','reason','audit_receipt'); END IF;
 -- The application joins the exact committed action receipt, approved run,
 -- historical plan and independent provider result. Repeat the durable result
 -- identity/scope checks here; no arbitrary client-supplied amount is accepted.
 SELECT * INTO result FROM public.intelligence_outcome_events WHERE id=p_result AND org_id=p_org FOR SHARE;
 IF NOT FOUND OR result.workflow_run_id IS DISTINCT FROM p_run::text
    OR result.outcome_event IS DISTINCT FROM 'play_business_result'
    OR result.metadata->>'objective_id' IS DISTINCT FROM p_objective::text
    OR result.metadata->>'metric_key' IS NULL
    OR result.metadata->>'recipe_key' IS DISTINCT FROM old_contract->>'verificationRecipe'
    OR ((result.metadata->>'metric_key'='won_revenue' OR result.metadata->>'currency' IS NOT NULL)
         AND result.metadata->>'currency' IS DISTINCT FROM new_contract#>>'{target,currency}')
    OR result.metadata->'source_of_record_verified' IS DISTINCT FROM 'true'::jsonb
    OR coalesce(result.metadata->>'verification_state','') NOT IN ('VERIFIED SUCCESS','VERIFIED FAILURE')
    OR result.measured_at IS NULL OR result.measured_at < step.completed_at
 THEN RETURN jsonb_build_object('status','deferred','reason','independent_result'); END IF;
 successor := gen_random_uuid();
 receipt := (receipt-'confirmedContract') || jsonb_build_object(
   'revisionId',successor,'originGateStepId',p_gate_step,'originVerifiedResultId',p_result);
 impact := (plan.estimated_impact - array['targetResearch','targetConfirmation','predecessorId',
   'verifiedProgress','datedVerdict','shortfallSignal','strategySelection'])
   || jsonb_build_object('revision',(plan.estimated_impact->>'revision')::integer+1,
        'reason','confirmed_in_run_research_target','predecessorId',p_expected,'targetConfirmation',receipt,
        'planned_at',clock_timestamp());
 INSERT INTO public.goal_plans(id,org_id,goal_id,proposed_steps,required_connectors,required_agents,approval_gates,estimated_impact)
 VALUES(successor,p_org,p_objective,plan.proposed_steps,plan.required_connectors,plan.required_agents,plan.approval_gates,impact);
 UPDATE public.goals SET success_metrics=jsonb_set(goal.success_metrics,'{contract}',
   new_contract || jsonb_build_object('targetConfirmation',receipt)),updated_at=clock_timestamp()
 WHERE id=p_objective AND org_id=p_org;
 INSERT INTO public.audit_events(org_id,actor_id,action,resource_type,resource_id,metadata)
 VALUES(p_org,actor,'goal.in_run_target_settled','goal',p_objective,
    jsonb_build_object('revisionId',successor,'parentRevisionId',p_expected,'environmentId',p_env,
                       'originRunId',p_run,'originVerifiedResultId',p_result,
                       'evidenceFingerprint',receipt->>'evidenceFingerprint'));
 RETURN jsonb_build_object('status','confirmed','objectiveId',p_objective,'parentRevisionId',p_expected,
                            'revisionId',successor,'executionAuthorized',false);
EXCEPTION WHEN unique_violation THEN
 RETURN jsonb_build_object('status','deferred','reason','successor_conflict');
 WHEN invalid_text_representation OR invalid_datetime_format OR datetime_field_overflow THEN
 RAISE WARNING 'Objective in-run target settlement refused malformed stored evidence';
 RETURN jsonb_build_object('status','deferred','reason','malformed_evidence');
END;
$$;
REVOKE ALL ON FUNCTION public.settle_objective_in_run_target(uuid,uuid,text,uuid,uuid,jsonb,uuid,uuid,uuid,uuid)
 FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.settle_objective_in_run_target(uuid,uuid,text,uuid,uuid,jsonb,uuid,uuid,uuid,uuid)
 TO service_role;
