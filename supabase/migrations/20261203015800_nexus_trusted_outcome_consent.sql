-- Dark candidate: the canonical Play ledger remains the outcome store.
-- No trigger, enqueue, backfill, scheduling, or planner-state write.
CREATE TABLE public.nexus_trusted_play_outcome_links (
  receipt_id uuid PRIMARY KEY REFERENCES public.write_invoke_idempotency(id) ON DELETE CASCADE,
  actioned_id uuid NOT NULL UNIQUE REFERENCES public.intelligence_outcome_events(id) ON DELETE CASCADE
);
ALTER TABLE public.nexus_trusted_play_outcome_links ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.nexus_trusted_play_outcome_links FROM PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.record_nexus_trusted_play_action(
  p_org_id uuid, p_environment_id uuid, p_environment text, p_receipt_id uuid,
  p_action text, p_candidates jsonb
) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE
  r public.write_invoke_idempotency%ROWTYPE;
  l public.core_governed_decision_links%ROWTYPE;
  play jsonb;
  observed jsonb;
  source_id text;
  system_key text;
  record_type text;
  actioned_id uuid;
  t timestamptz;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' OR p_environment_id IS NULL THEN RETURN NULL; END IF;
  -- Serialize retries on the durable receipt, not run or entity aliases.
  SELECT * INTO r FROM public.write_invoke_idempotency WHERE id=p_receipt_id AND org_id=p_org_id FOR UPDATE;
  IF NOT FOUND OR r.invoke_action IS DISTINCT FROM p_action THEN RETURN NULL; END IF;
  PERFORM 1 FROM public.environments WHERE id=p_environment_id AND org_id=p_org_id
    AND name COLLATE "C"=p_environment AND is_active IS TRUE FOR SHARE;
  IF NOT FOUND THEN RETURN NULL; END IF;
  SELECT * INTO l FROM public.core_governed_decision_links WHERE receipt_id=r.id AND org_id=p_org_id
    AND environment_id=p_environment_id AND environment COLLATE "C"=p_environment FOR SHARE;
  IF NOT FOUND OR public.read_core_governed_decision_exact(p_org_id,p_environment_id,p_environment,
      l.consumer,l.policy_version,l.segment_key,l.selected_key,r.id) IS NULL THEN RETURN NULL; END IF;
  SELECT parameters->'play' INTO play FROM public.workflow_runs
    WHERE id=l.run_id AND org_id=p_org_id FOR SHARE;
  SELECT output_snapshot INTO observed FROM public.workflow_steps
    WHERE id=l.step_row_id AND run_id=l.run_id AND org_id=p_org_id FOR SHARE;
  source_id := r.result #>> '{data,id}';
  system_key := split_part(r.invoke_action,'.',1);
  IF nullif(btrim(source_id),'') IS NULL OR nullif(system_key,'') IS NULL
    OR observed->'outcome_verified' IS DISTINCT FROM 'true'::jsonb
    OR observed #>> '{verification,resource_id}' IS DISTINCT FROM source_id
    OR nullif(btrim(observed #>> '{verification,read_action}'),'') IS NULL
    OR observed #>> '{verification,read_action}' = r.invoke_action
    OR nullif(btrim(play->>'key'),'') IS NULL
    OR nullif(btrim(play->>'version'),'') IS NULL
    OR jsonb_typeof(p_candidates) IS DISTINCT FROM 'array'
    THEN RETURN NULL;
  END IF;
  IF jsonb_array_length(p_candidates) NOT BETWEEN 1 AND 32 THEN RETURN NULL; END IF;
  record_type := p_candidates #>> '{0,record_type}';
  IF nullif(btrim(record_type),'') IS NULL OR EXISTS (
      SELECT 1 FROM jsonb_array_elements(p_candidates) AS c
      WHERE c->>'system' IS DISTINCT FROM system_key OR c->>'record_id' IS DISTINCT FROM source_id
        OR c->>'record_type' IS DISTINCT FROM record_type
        OR nullif(btrim(c->>'recipe_key'),'') IS NULL OR nullif(btrim(c->>'pack_id'),'') IS NULL
  ) THEN RETURN NULL; END IF;
  SELECT x.actioned_id INTO actioned_id FROM public.nexus_trusted_play_outcome_links x WHERE x.receipt_id=r.id;
  IF FOUND THEN RETURN actioned_id; END IF;

  actioned_id := gen_random_uuid();
  t := clock_timestamp();
  INSERT INTO public.intelligence_outcome_events
    (id,org_id,outcome_event,entity_type,entity_id,workflow_id,workflow_run_id,measurement_status,metadata,created_at)
  VALUES (actioned_id,p_org_id,'play_business_result',record_type,source_id,l.workflow_id,l.run_id,
    'actioned',jsonb_build_object(
      'contract','play_business_result/v1','play_key',play->>'key','play_version',play->>'version',
      'play_instance_id',l.run_id,'objective_id',play->'objective_id','outcome_type','action_execution',
      'verification_state','ACTIONED','verified',false,'write_verified',true,
      'provider_acceptance_is_business_verification',false,'attribution_type','none',
      'action_tools',jsonb_build_array(r.invoke_action),'source_records','[]'::jsonb,
      'source_record_candidates',p_candidates,'source_record_keys',
      jsonb_build_array(lower(system_key || '|' || record_type || '|' || source_id)),
      'nexus_core_receipt_id',r.id,'nexus_environment_id',p_environment_id,'occurred_at',t,'recorded_at',t),t);
  INSERT INTO public.nexus_trusted_play_outcome_links VALUES(r.id,actioned_id);
  RETURN actioned_id;
END
$$;
REVOKE ALL ON FUNCTION public.record_nexus_trusted_play_action(uuid,uuid,text,uuid,text,jsonb)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_nexus_trusted_play_action(uuid,uuid,text,uuid,text,jsonb) TO service_role;

-- Explicit, versioned opt-in scoped to this use. An administrative authority
-- must populate it; there is no runtime grant endpoint or migration seed.
CREATE TABLE public.nexus_exact_learning_consent (
  grant_id uuid PRIMARY KEY,
  org_id uuid NOT NULL,
  environment_id uuid NOT NULL REFERENCES public.environments(id) ON DELETE CASCADE,
  consumer text COLLATE "C" NOT NULL CHECK (consumer='model-selector'),
  policy_version text COLLATE "C" NOT NULL CHECK (policy_version<>'' AND policy_version=btrim(policy_version)),
  segment_key text COLLATE "C" NOT NULL CHECK (segment_key<>'' AND segment_key=btrim(segment_key)),
  granted_at timestamptz NOT NULL,
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  CHECK (isfinite(granted_at) AND isfinite(expires_at) AND expires_at > granted_at),
  CHECK (revoked_at IS NULL OR (isfinite(revoked_at) AND revoked_at >= granted_at))
);
ALTER TABLE public.nexus_exact_learning_consent ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.nexus_exact_learning_consent FROM PUBLIC, anon, authenticated, service_role;
CREATE INDEX nexus_exact_learning_consent_scope_idx ON public.nexus_exact_learning_consent
  (environment_id,org_id,consumer,policy_version,segment_key,granted_at);

-- Private guard for a future owner-executed publisher. It must run inside
-- the same transaction as that publisher's mutation. This is not a lease.
CREATE FUNCTION public.lock_nexus_learning_eligibility(
  p_org_id uuid,p_environment_id uuid,p_environment text,p_receipt_id uuid,p_grant_id uuid
) RETURNS timestamptz LANGUAGE plpgsql SET search_path='' AS $$
DECLARE
  r public.write_invoke_idempotency%ROWTYPE;
  e public.nexus_pending_verified_receipt_evidence%ROWTYPE;
  g public.nexus_exact_learning_consent%ROWTYPE;
  measured_at timestamptz;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' OR p_environment_id IS NULL THEN RETURN NULL; END IF;
  SELECT * INTO r FROM public.write_invoke_idempotency WHERE id=p_receipt_id AND org_id=p_org_id FOR SHARE;
  IF NOT FOUND THEN RETURN NULL; END IF;
  PERFORM 1 FROM public.environments WHERE id=p_environment_id AND org_id=p_org_id
    AND name COLLATE "C"=p_environment AND is_active IS TRUE FOR SHARE;
  IF NOT FOUND THEN RETURN NULL; END IF;
  SELECT * INTO e FROM public.nexus_pending_verified_receipt_evidence
    WHERE receipt_id=r.id AND org_id=p_org_id AND environment_id=p_environment_id FOR SHARE;
  IF NOT FOUND OR NOT EXISTS (
    SELECT 1 FROM public.nexus_trusted_play_outcome_links x WHERE x.receipt_id=r.id AND x.actioned_id=e.actioned_id
  ) THEN RETURN NULL; END IF;
  -- Revalidate the live Core/measurement join; a historical admission alone
  -- does not authorize learning after lineage, environment, or evidence changes.
  IF public.admit_nexus_verified_receipt_evidence(p_org_id,p_environment_id,p_environment,
    e.consumer,e.policy_version,e.segment_key,e.selected_key,r.id,e.measured_id) IS DISTINCT FROM 'duplicate'
    THEN RETURN NULL;
  END IF;
  SELECT * INTO g FROM public.nexus_exact_learning_consent WHERE grant_id=p_grant_id
    AND org_id=p_org_id AND environment_id=p_environment_id AND consumer=e.consumer
    AND policy_version=e.policy_version AND segment_key=e.segment_key FOR SHARE;
  IF NOT FOUND THEN RETURN NULL; END IF;
  SELECT m.measured_at INTO measured_at FROM public.intelligence_outcome_events m
    WHERE m.id=e.measured_id AND m.org_id=p_org_id FOR SHARE;
  IF NOT FOUND OR g.revoked_at IS NOT NULL OR measured_at IS NULL
    OR g.granted_at > r.dispatch_committed_at OR measured_at < g.granted_at
    OR measured_at > clock_timestamp() OR measured_at >= g.expires_at
    OR g.expires_at <= clock_timestamp() THEN RETURN NULL;
  END IF;
  -- Fail closed if a second grant could cover dispatch; retries may not
  -- substitute another consent version after revocation or renewal.
  PERFORM 1 FROM public.nexus_exact_learning_consent WHERE grant_id<>p_grant_id
    AND org_id=p_org_id AND environment_id=p_environment_id AND consumer=e.consumer
    AND policy_version=e.policy_version AND segment_key=e.segment_key
    AND granted_at<=r.dispatch_committed_at AND expires_at>r.dispatch_committed_at
    AND (revoked_at IS NULL OR revoked_at>=r.dispatch_committed_at)
    FOR SHARE;
  IF FOUND OR g.expires_at<=clock_timestamp() THEN RETURN NULL; END IF;
  RETURN g.expires_at;
END
$$;
REVOKE ALL ON FUNCTION public.lock_nexus_learning_eligibility(uuid,uuid,text,uuid,uuid)
  FROM PUBLIC, anon, authenticated, service_role;
