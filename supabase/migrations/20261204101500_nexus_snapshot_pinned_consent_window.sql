-- Consent is tied to both the grant ID and the window that existed at the decision.
-- Do not backfill historical pins from current (potentially changed) consent.
ALTER TABLE public.nexus_step_consent_pins
  ADD COLUMN grant_start_at timestamptz,
  ADD COLUMN grant_end_at timestamptz,
  ADD CONSTRAINT nexus_step_consent_pin_window CHECK (
    (grant_start_at IS NULL AND grant_end_at IS NULL)
    OR (grant_start_at IS NOT NULL AND grant_end_at IS NOT NULL
      AND isfinite(grant_start_at) AND isfinite(grant_end_at)
      AND grant_start_at<=pinned_at AND pinned_at<grant_end_at)
  );

CREATE OR REPLACE FUNCTION public.register_nexus_consented_handoff(
  p_org_id uuid,p_environment_id uuid,p_environment text,p_run_id uuid,p_step_row_id uuid,
  p_action_key text,p_decision_id uuid,p_consumer text,p_policy_version text,p_segment_key text,p_selected_key text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE
  registration text;
  granted uuid[] := ARRAY[]::uuid[];
  grant_row record;
  pin_time timestamptz;
  grant_start timestamptz;
  grant_end timestamptz;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' THEN RETURN 'rejected'; END IF;

  -- The canonical registration owns the pending run lock and validates
  -- the immutable step and exact environment. No second authority.
  registration := public.register_core_planner_handoff(p_org_id,p_environment_id,p_environment,p_run_id,
    p_step_row_id,p_action_key,p_decision_id,p_consumer,p_policy_version,p_segment_key,p_selected_key);
  IF registration='duplicate' THEN
    -- Never retrofit a previously unconsented decision or substitute a later grant.
    IF EXISTS (SELECT 1 FROM public.nexus_step_consent_pins x WHERE x.step_row_id=p_step_row_id
                AND x.grant_start_at IS NOT NULL AND x.grant_end_at IS NOT NULL) THEN
      RETURN 'duplicate';
    END IF;
    RETURN 'unconsented';
  END IF;
  IF registration IS DISTINCT FROM 'registered' THEN RETURN registration; END IF;

  pin_time := clock_timestamp();
  FOR grant_row IN
    SELECT c.grant_id,c.granted_at,c.expires_at FROM public.nexus_exact_learning_consent c
    WHERE c.org_id=p_org_id AND c.environment_id=p_environment_id AND c.consumer=p_consumer
      AND c.policy_version=p_policy_version AND c.segment_key=p_segment_key
      AND c.granted_at<=pin_time AND c.expires_at>pin_time AND c.revoked_at IS NULL
    ORDER BY c.grant_id LIMIT 2 FOR SHARE
  LOOP
    granted := array_append(granted,grant_row.grant_id);
    grant_start := grant_row.granted_at;
    grant_end := grant_row.expires_at;
  END LOOP;
  IF cardinality(granted)<>1 THEN RETURN 'unconsented'; END IF;

  INSERT INTO public.nexus_step_consent_pins (step_row_id,grant_id,pinned_at,grant_start_at,grant_end_at)
    VALUES (p_step_row_id,granted[1],pin_time,grant_start,grant_end);
  RETURN 'pinned';
END
$$;

CREATE OR REPLACE FUNCTION public.lock_nexus_learning_eligibility_with_pin(
  p_org_id uuid,p_environment_id uuid,p_environment text,p_receipt_id uuid
) RETURNS timestamptz LANGUAGE plpgsql SET search_path='' AS $$
DECLARE
  dispatch_time timestamptz;
  pin public.nexus_step_consent_pins%ROWTYPE;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' OR p_environment_id IS NULL THEN RETURN NULL; END IF;
  SELECT r.dispatch_committed_at INTO dispatch_time FROM public.write_invoke_idempotency r
    WHERE r.id=p_receipt_id AND r.org_id=p_org_id FOR SHARE;
  IF NOT FOUND OR dispatch_time IS NULL THEN RETURN NULL; END IF;
  PERFORM 1 FROM public.environments WHERE id=p_environment_id AND org_id=p_org_id
    AND name COLLATE "C"=p_environment AND is_active IS TRUE FOR SHARE;
  IF NOT FOUND THEN RETURN NULL; END IF;
  SELECT x.* INTO pin FROM public.nexus_step_consent_pins x
    JOIN public.core_governed_decision_links l ON l.step_row_id=x.step_row_id
    JOIN public.core_planner_step_handoffs h ON h.step_row_id=x.step_row_id
      AND h.decision_id=l.decision_id AND h.org_id=l.org_id AND h.environment_id=l.environment_id
      AND h.run_id=l.run_id AND h.consumer=l.consumer AND h.policy_version=l.policy_version
      AND h.segment_key=l.segment_key AND h.selected_key=l.selected_key
    WHERE l.receipt_id=p_receipt_id AND l.org_id=p_org_id AND l.environment_id=p_environment_id
      AND l.environment COLLATE "C"=p_environment FOR SHARE OF x,l,h;
  IF NOT FOUND OR pin.pinned_at>dispatch_time OR pin.grant_start_at IS NULL OR pin.grant_end_at IS NULL
    THEN RETURN NULL; END IF;

  -- A refreshed/new grant cannot substitute for the exact pinned version.
  PERFORM 1 FROM public.nexus_exact_learning_consent c
    WHERE c.grant_id=pin.grant_id AND c.granted_at=pin.grant_start_at AND c.expires_at=pin.grant_end_at
    FOR SHARE;
  IF NOT FOUND THEN RETURN NULL; END IF;
  RETURN public.lock_nexus_learning_eligibility_against_grant(
    p_org_id,p_environment_id,p_environment,p_receipt_id,pin.grant_id);
END
$$;
