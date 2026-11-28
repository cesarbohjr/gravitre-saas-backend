-- Run-authorized writes: reservation is preparation, not dispatch permission.
-- Existing ledger and recovery identities remain authoritative. No data backfill
-- can infer dispatch truth for pre-existing rows.
ALTER TABLE public.write_invoke_idempotency
  ADD COLUMN IF NOT EXISTS authority_run_id uuid,
  ADD COLUMN IF NOT EXISTS dispatch_claim_generation bigint,
  ADD COLUMN IF NOT EXISTS dispatch_committed_at timestamptz;

-- Lock order is run -> ledger, identical to the original atomic reservation.
-- Revocation must update this same workflow_runs row; the final dispatch RPC
-- shares that serialization point. Do not hold a DB lock over provider I/O.
CREATE OR REPLACE FUNCTION public.claim_approved_autonomous_write(
  p_org_id uuid, p_run_id uuid, p_key text, p_invoke_action text,
  p_logical_action_id text, p_lease_seconds int DEFAULT 300
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE
  v_run record;
  v_claim jsonb;
  v_row public.write_invoke_idempotency%ROWTYPE;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' THEN
    RETURN jsonb_build_object('outcome','blocked','reason','service_role_required');
  END IF;
  IF p_org_id IS NULL OR p_run_id IS NULL OR NULLIF(trim(p_key),'') IS NULL THEN
    RETURN jsonb_build_object('outcome','blocked','reason','invalid_scope');
  END IF;
  SELECT id,approval_status,required_approvals INTO v_run
  FROM public.workflow_runs WHERE id=p_run_id AND org_id=p_org_id FOR UPDATE;
  IF NOT FOUND OR lower(coalesce(v_run.approval_status,'')) <> 'approved'
      OR coalesce(v_run.required_approvals,0)<1 THEN
    RETURN jsonb_build_object('outcome','blocked','reason','approval_revoked_or_missing');
  END IF;
  SELECT * INTO v_row FROM public.write_invoke_idempotency
    WHERE org_id=p_org_id AND idempotency_key=p_key FOR UPDATE;
  IF FOUND AND v_row.authority_run_id IS NOT NULL
      AND v_row.authority_run_id IS DISTINCT FROM p_run_id THEN
    RETURN jsonb_build_object('outcome','blocked','reason','claim_run_mismatch');
  END IF;
  -- Existing completed/uncertain claims retain their previous conservative
  -- replay/recovery semantics; never infer a historical dispatch marker.
  v_claim := public.claim_write_invoke_idempotency(
    p_org_id,p_key,p_invoke_action,p_logical_action_id,p_lease_seconds);
  IF v_claim->>'outcome'='claimed' THEN
    UPDATE public.write_invoke_idempotency
      SET authority_run_id=p_run_id
      WHERE org_id=p_org_id AND idempotency_key=p_key
        AND status='in_progress'
        AND claim_token=(v_claim->>'claim_token')::uuid
        AND claim_generation=(v_claim->>'claim_generation')::bigint
        AND (authority_run_id IS NULL OR authority_run_id=p_run_id);
    IF NOT FOUND THEN
      RAISE EXCEPTION 'run_claim_binding_failed';
    END IF;
  END IF;
  RETURN v_claim;
END;
$$;

CREATE OR REPLACE FUNCTION public.commit_run_write_dispatch(
  p_org_id uuid,p_run_id uuid,p_key text,p_claim_token uuid,
  p_claim_generation bigint,p_invoke_action text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE
  v_run record;
  v_row public.write_invoke_idempotency%ROWTYPE;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' THEN
    RETURN jsonb_build_object('outcome','rejected','reason','service_role_required');
  END IF;
  IF p_org_id IS NULL OR p_run_id IS NULL OR p_claim_token IS NULL
     OR p_claim_generation IS NULL OR p_claim_generation < 1
     OR NULLIF(trim(p_key),'') IS NULL THEN
    RETURN jsonb_build_object('outcome','rejected','reason','invalid_scope');
  END IF;
  SELECT id,approval_status,required_approvals INTO v_run
    FROM public.workflow_runs WHERE id=p_run_id AND org_id=p_org_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('outcome','rejected','reason','run_missing');
  END IF;
  SELECT * INTO v_row FROM public.write_invoke_idempotency
    WHERE org_id=p_org_id AND idempotency_key=p_key FOR UPDATE;
  IF NOT FOUND OR v_row.status <> 'in_progress'
      OR v_row.authority_run_id IS DISTINCT FROM p_run_id
      OR v_row.claim_token IS DISTINCT FROM p_claim_token
      OR v_row.claim_generation IS DISTINCT FROM p_claim_generation
      OR v_row.invoke_action IS DISTINCT FROM p_invoke_action
      OR v_row.lease_expires_at IS NULL
      OR v_row.lease_expires_at <= clock_timestamp()
      OR v_row.recovery_context_bound_at IS NULL
      OR v_row.connector_id IS NULL OR v_row.original_args IS NULL THEN
    RETURN jsonb_build_object('outcome','rejected','reason','stale_or_unprepared_claim');
  END IF;
  IF v_row.dispatch_claim_generation IS NOT DISTINCT FROM p_claim_generation THEN
    -- Never grant permission twice, including a lost RPC acknowledgement.
    RETURN jsonb_build_object('outcome','rejected','reason','dispatch_already_committed');
  END IF;
  IF lower(coalesce(v_run.approval_status,'')) <> 'approved'
     OR coalesce(v_run.required_approvals,0)<1 THEN
    RETURN jsonb_build_object('outcome','denied','reason','approval_revoked_or_missing');
  END IF;
  UPDATE public.write_invoke_idempotency SET
    dispatch_claim_generation=p_claim_generation,
    dispatch_committed_at=clock_timestamp(),updated_at=clock_timestamp()
    WHERE id=v_row.id;
  RETURN jsonb_build_object('outcome','committed','claim_generation',p_claim_generation);
END;
$$;

REVOKE ALL ON FUNCTION public.commit_run_write_dispatch(uuid,uuid,text,uuid,bigint,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.commit_run_write_dispatch(uuid,uuid,text,uuid,bigint,text) TO service_role;

-- A readback showing absence does not prove a paused dispatch owner can
-- never resume. Without provider-specific terminal non-delivery evidence,
-- keep a committed generation fenced. This deliberately favors safety over
-- automatic retry. A positive verified outcome may still settle completed.
CREATE OR REPLACE FUNCTION public.guard_committed_write_failure()
RETURNS trigger LANGUAGE plpgsql SET search_path=public AS $$
BEGIN
  IF OLD.dispatch_claim_generation=OLD.claim_generation
     AND OLD.status IN ('in_progress','uncertain') AND NEW.status='failed' THEN
    RAISE EXCEPTION 'committed_dispatch_requires_reconciliation' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.guard_committed_write_failure() FROM PUBLIC,anon,authenticated;
DROP TRIGGER IF EXISTS guard_committed_write_failure ON public.write_invoke_idempotency;
CREATE TRIGGER guard_committed_write_failure BEFORE UPDATE OF status
 ON public.write_invoke_idempotency FOR EACH ROW
 EXECUTE FUNCTION public.guard_committed_write_failure();
