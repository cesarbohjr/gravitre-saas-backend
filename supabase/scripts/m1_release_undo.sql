-- Undo SQL for the 56-migration release. NOT A MIGRATION. Nothing runs this file automatically.
-- Plan: docs/delivery/m1-migration-apply-sheet.md, "Whole-release plan".
--
-- Use it only with the previous web and backend versions live, with the owner's approval, and one
-- section at a time: run only the section for the change that breaks the previous app.
-- It changes behaviour only. It deletes no rows, tables or columns, and keeps migration history.
-- Each section is one transaction. Undoing a section removes that protection until it is restored.
-- Before releasing the new app again, restore every section used here: the new app relies on them.

-- == 1. Members can edit objectives directly again (20261207051000, 20261214140000)
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE public.goals DISABLE TRIGGER reject_direct_canonical_goal_mutation;
ALTER TABLE public.goal_plans DISABLE TRIGGER reject_direct_canonical_plan_mutation;
ALTER TABLE public.goals DISABLE TRIGGER guard_objective_continuation_consent;
COMMIT;

-- == 2. Schedule admission (20261216010000)
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE public.workflow_runs DISABLE TRIGGER enforce_scheduled_workflow_admission;
COMMIT;

-- == 3. Usage pool (20261216020000)
-- Organization totals stop updating. Rebuild them from operator_autonomous_usage_daily before
-- enabling the trigger again.
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE public.operator_autonomous_usage_daily DISABLE TRIGGER track_organization_autonomous_usage;
COMMIT;

-- == 4. Run environment binding (20261206202000, 20261215223000, 20261217080000)
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE public.workflow_runs DISABLE TRIGGER bind_workflow_run_environment_at_insert;
ALTER TABLE public.workflow_runs DISABLE TRIGGER guard_opportunity_handoff_environment_at_update;
ALTER TABLE public.workflow_runs DISABLE TRIGGER fence_in_run_target_objective_insert;
COMMIT;

-- == 5. Memory cache generation (20261130180000)
-- The new app must not serve cached memory written while this is off: clear that cache first.
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE public.agent_memories DISABLE TRIGGER agent_memory_cache_generation;
COMMIT;

-- == 6. Unique indexes with no rollback in their own file
-- 20261212090000 and 20261218110000 carry theirs. 20261214140000 also adds a CHECK.
BEGIN;
SET LOCAL lock_timeout = '5s';
DROP INDEX IF EXISTS public.play_runs_objective_start_key_uidx;
DROP INDEX IF EXISTS public.goals_one_active_continuation_uidx;
DROP INDEX IF EXISTS public.goal_plans_one_revision_successor;
ALTER TABLE public.goals DROP CONSTRAINT IF EXISTS goals_active_continuation_has_scope;
COMMIT;

-- == 7. Previous write-claim functions (20261128150000). Bodies are the ones on main at 20261105090000.
BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE OR REPLACE FUNCTION public.claim_write_invoke_idempotency(p_org_id uuid, p_key text, p_invoke_action text, p_logical_action_id text, p_lease_seconds integer DEFAULT 300) RETURNS jsonb
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public'
    AS $$
DECLARE
  v_now timestamptz := now();
  v_lease timestamptz := v_now + make_interval(secs => GREATEST(p_lease_seconds, 30));
  v_row public.write_invoke_idempotency%ROWTYPE;
  v_token uuid := gen_random_uuid();
BEGIN
  INSERT INTO public.write_invoke_idempotency (
    org_id,
    idempotency_key,
    invoke_action,
    logical_action_id,
    status,
    lease_expires_at,
    claim_token,
    claim_generation
  ) VALUES (
    p_org_id, p_key, p_invoke_action, p_logical_action_id, 'in_progress', v_lease, v_token, 1
  )
  ON CONFLICT (org_id, idempotency_key) DO NOTHING
  RETURNING * INTO v_row;

  IF FOUND THEN
    RETURN jsonb_build_object(
      'outcome', 'claimed',
      'status', 'in_progress',
      'claim_token', v_row.claim_token,
      'claim_generation', v_row.claim_generation
    );
  END IF;

  SELECT * INTO v_row
  FROM public.write_invoke_idempotency
  WHERE org_id = p_org_id AND idempotency_key = p_key
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN jsonb_build_object('outcome', 'error', 'reason', 'missing_after_conflict');
  END IF;

  IF v_row.status = 'completed' THEN
    RETURN jsonb_build_object(
      'outcome', 'replay',
      'status', 'completed',
      'result', v_row.result
    );
  END IF;

  IF v_row.status = 'uncertain' THEN
    RETURN jsonb_build_object(
      'outcome', 'blocked',
      'status', 'uncertain',
      'reason', 'reconciliation_required'
    );
  END IF;

  IF v_row.status = 'in_progress' AND v_row.lease_expires_at IS NOT NULL AND v_row.lease_expires_at > v_now THEN
    RETURN jsonb_build_object('outcome', 'blocked', 'status', 'in_progress');
  END IF;

  -- Expired in_progress: provider may have committed; never reclaim for re-invoke.
  IF v_row.status = 'in_progress'
     AND (v_row.lease_expires_at IS NULL OR v_row.lease_expires_at <= v_now) THEN
    UPDATE public.write_invoke_idempotency
    SET status = 'uncertain',
        lease_expires_at = NULL,
        claim_token = NULL,
        updated_at = v_now
    WHERE id = v_row.id;
    RETURN jsonb_build_object(
      'outcome', 'blocked',
      'status', 'uncertain',
      'reason', 'reconciliation_required'
    );
  END IF;

  IF v_row.status = 'failed' THEN
    v_token := gen_random_uuid();
    UPDATE public.write_invoke_idempotency
    SET status = 'in_progress',
        invoke_action = p_invoke_action,
        logical_action_id = p_logical_action_id,
        lease_expires_at = v_lease,
        claim_token = v_token,
        claim_generation = v_row.claim_generation + 1,
        updated_at = v_now
    WHERE id = v_row.id
    RETURNING * INTO v_row;
    RETURN jsonb_build_object(
      'outcome', 'claimed',
      'status', 'in_progress',
      'claim_token', v_row.claim_token,
      'claim_generation', v_row.claim_generation
    );
  END IF;

  RETURN jsonb_build_object('outcome', 'blocked', 'status', v_row.status);
END;
$$;

CREATE OR REPLACE FUNCTION public.claim_approved_autonomous_write(p_org_id uuid, p_run_id uuid, p_key text, p_invoke_action text, p_logical_action_id text, p_lease_seconds integer DEFAULT 300) RETURNS jsonb
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public'
    AS $$
DECLARE
  v_run record;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' THEN
    RETURN jsonb_build_object('outcome', 'blocked', 'reason', 'service_role_required');
  END IF;
  IF p_org_id IS NULL OR p_run_id IS NULL OR NULLIF(trim(p_key), '') IS NULL THEN
    RETURN jsonb_build_object('outcome', 'blocked', 'reason', 'invalid_scope');
  END IF;
  SELECT id, approval_status, required_approvals INTO v_run
  FROM public.workflow_runs
  WHERE id = p_run_id AND org_id = p_org_id
  FOR UPDATE;
  IF NOT FOUND
     OR lower(coalesce(v_run.approval_status, '')) <> 'approved'
     OR coalesce(v_run.required_approvals, 0) < 1 THEN
    RETURN jsonb_build_object('outcome', 'blocked', 'reason', 'approval_revoked_or_missing');
  END IF;
  RETURN public.claim_write_invoke_idempotency(
    p_org_id, p_key, p_invoke_action, p_logical_action_id, p_lease_seconds
  );
END;
$$;
COMMIT;

-- == 8. Previous delivery function (20261125060000)
BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE OR REPLACE FUNCTION public.prospect_record_delivery_atomic(p_org uuid, p_provider text, p_event_id text, p_lead text, p_event_type text, p_email text) RETURNS boolean
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public'
    AS $$
declare v_inserted uuid;
begin
 if auth.role()<>'service_role' then raise exception 'forbidden'; end if;
 if p_provider not in ('smartlead','instantly','quickmail','hunter','snov')
   or p_event_type not in ('sent','delivered','bounced','replied','unsubscribed','complained','failed')
   or nullif(trim(p_event_id),'') is null or nullif(trim(p_lead),'') is null then
   raise exception 'invalid delivery event';
 end if;
 if p_event_type in ('bounced','unsubscribed','complained') and
   (nullif(trim(p_email),'') is null or position('@' in p_email)=0) then
   raise exception 'suppression recipient required';
 end if;
 insert into public.prospect_outreach_events(org_id,provider,provider_event_id,provider_lead_id,event_type)
 values(p_org,p_provider,p_event_id,p_lead,p_event_type)
 on conflict(org_id,provider,provider_event_id) do nothing returning id into v_inserted;
 if v_inserted is null then return false; end if;
 if p_event_type in ('bounced','unsubscribed','complained') then
   insert into public.prospect_suppressions(org_id,normalized_email,reason)
   values(p_org,lower(trim(p_email)),p_event_type)
   on conflict(org_id,normalized_email) do update set reason=excluded.reason;
 end if;
 return true;
end $$;
COMMIT;

-- == Member write access to workflow_steps, approval_policies and agent_execution_interrupts:
-- use the rollback in each file's own header. For operator_autonomous_usage_daily (20261216020000),
-- restore only the grants saved before the release.
