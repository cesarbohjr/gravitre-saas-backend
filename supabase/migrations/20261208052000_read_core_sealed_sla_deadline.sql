-- No provider permission: read only the scope of the original connector for
-- the explicitly elected disposable recorder. Do not return credentials,
-- provider arguments, or any evidence that can itself prove a measurement.
CREATE OR REPLACE FUNCTION public.read_core_offline_measurement_source(
  p_org uuid,p_actioned uuid,p_pack text,p_recipe text,p_read text,p_record text
) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
  SELECT jsonb_build_object(
    'orgId',r.org_id,'environmentId',l.environment_id,'environment',l.environment,
    'runId',l.run_id,'receiptId',r.id,'connectorId',c.id,'recordId',a.entity_id,
    'readAction',p_read,'writeAction',r.invoke_action,'connectorRevision',c.updated_at
  ) || CASE WHEN w.definition_snapshot ? '_core_objective_binding' THEN
    jsonb_build_object('objectiveDeadline', jsonb_build_object(
      'dueBy',seal->>'dueBy','providerWorkspaceId',seal->>'providerWorkspaceId',
      'providerClientId',seal->>'providerClientId'))
    ELSE '{}'::jsonb END
  FROM public.intelligence_outcome_events a
  JOIN public.nexus_trusted_play_outcome_links x ON x.actioned_id=a.id
  JOIN public.write_invoke_idempotency r ON r.id=x.receipt_id AND r.org_id=a.org_id
  JOIN public.core_governed_decision_links l ON l.receipt_id=r.id AND l.org_id=r.org_id
  JOIN public.workflow_runs w ON w.id=l.run_id AND w.org_id=l.org_id AND w.environment_id=l.environment_id
  CROSS JOIN LATERAL (SELECT w.definition_snapshot->'_core_objective_binding' AS seal) b
  JOIN public.workflow_steps s ON s.id=l.step_row_id AND s.org_id=l.org_id AND s.run_id=l.run_id
  JOIN public.connectors c ON c.id::text=r.connector_id AND c.org_id=r.org_id
    AND c.environment COLLATE "C"=l.environment AND c.deleted_at IS NULL AND c.status='active'
    AND c.type COLLATE "C"=split_part(r.invoke_action,'.',1)
  WHERE auth.role()='service_role' AND p_org=a.org_id AND p_actioned=a.id
    AND (NOT coalesce(w.definition_snapshot ? '_core_objective_binding',false) OR (
      p_recipe='freshservice-ticket-resolution'
      AND seal->>'action'=r.invoke_action AND seal #>> '{arguments,connector_id}'=c.id::text
      AND seal #>> '{arguments,ticket_id}'=a.entity_id
      AND (seal->>'connectorRevision')::timestamptz=c.updated_at
      AND seal #>> '{scope,org_id}'=r.org_id::text
      AND seal #>> '{scope,environment_id}'=l.environment_id::text
      AND seal #>> '{scope,environment_name}'=l.environment
      AND seal #>> '{scope,objective_id}'=w.parameters #>> '{play,objective_id}'
    ))
    AND l.environment COLLATE "C"='synthetic'
    AND (public.read_core_offline_play_delivery(p_org,l.run_id)->'receipts') ? r.id::text
    AND r.recovery_context_bound_at IS NOT NULL AND c.updated_at<=r.recovery_context_bound_at
    AND r.recovery_context_bound_at<=r.dispatch_committed_at
    AND a.workflow_run_id=l.run_id::text AND a.workflow_id=l.workflow_id::text
    AND a.outcome_event='play_business_result' AND a.measurement_status='actioned'
    AND a.metadata->>'verification_state'='ACTIONED' AND a.metadata->'write_verified'='true'::jsonb
    AND a.metadata->>'nexus_core_receipt_id'=r.id::text AND a.metadata->>'nexus_environment_id'=l.environment_id::text
    AND a.entity_id COLLATE "C"=p_record AND a.entity_id=r.result #>> '{data,id}'
    AND s.output_snapshot #>> '{verification,resource_id}'=a.entity_id
    AND s.output_snapshot #>> '{verification,read_action}'=p_read
    AND p_read<>r.invoke_action AND split_part(p_read,'.',1)=c.type
    AND a.metadata->'source_record_candidates' @> jsonb_build_array(jsonb_build_object(
      'pack_id',p_pack,'recipe_key',p_recipe,'system',c.type,'record_type',a.entity_type,'record_id',a.entity_id
    ))
$$;
