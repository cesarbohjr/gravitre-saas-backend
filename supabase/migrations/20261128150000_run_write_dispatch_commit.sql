-- Run-authorized writes: reservation is preparation, not dispatch permission.
-- Existing ledger and recovery identities remain authoritative. No data backfill
-- can infer dispatch truth for pre-existing rows.
ALTER TABLE public.write_invoke_idempotency
  ADD COLUMN IF NOT EXISTS authority_run_id uuid,
  ADD COLUMN IF NOT EXISTS dispatch_claim_generation bigint,
  ADD COLUMN IF NOT EXISTS dispatch_committed_at timestamptz;

-- Share one ledger claim implementation; the generic RPC cannot downgrade
-- a run-bound key into a generic dispatch, even after a pre-dispatch failure.
CREATE OR REPLACE FUNCTION public._claim_write_invoke_idempotency_bound(
  p_org_id uuid,
  p_key text,
  p_invoke_action text,
  p_logical_action_id text,
  p_lease_seconds int,
  p_authority_run_id uuid
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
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
    claim_generation,
    authority_run_id
  ) VALUES (
    p_org_id, p_key, p_invoke_action, p_logical_action_id, 'in_progress', v_lease, v_token, 1, p_authority_run_id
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

  IF v_row.authority_run_id IS NOT NULL
     AND v_row.authority_run_id IS DISTINCT FROM p_authority_run_id THEN
    RETURN jsonb_build_object('outcome','blocked','reason','claim_run_mismatch');
  END IF;
  IF v_row.invoke_action IS DISTINCT FROM p_invoke_action THEN
    RETURN jsonb_build_object('outcome','blocked','reason','claim_action_mismatch');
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
        authority_run_id = COALESCE(v_row.authority_run_id, p_authority_run_id),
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
REVOKE ALL ON FUNCTION public._claim_write_invoke_idempotency_bound(uuid,text,text,text,int,uuid)
  FROM PUBLIC,anon,authenticated,service_role;

CREATE OR REPLACE FUNCTION public.claim_write_invoke_idempotency(
  p_org_id uuid,p_key text,p_invoke_action text,p_logical_action_id text,
  p_lease_seconds int DEFAULT 300
) RETURNS jsonb LANGUAGE sql SECURITY DEFINER SET search_path=public AS $$
  SELECT public._claim_write_invoke_idempotency_bound(
    p_org_id,p_key,p_invoke_action,p_logical_action_id,p_lease_seconds,NULL::uuid);
$$;

-- Lock order is run -> ledger, identical to the original atomic reservation.
-- Revocation must update this same workflow_runs row; the final dispatch RPC
-- shares that serialization point. Do not hold a DB lock over provider I/O.
CREATE OR REPLACE FUNCTION public.claim_approved_autonomous_write(
  p_org_id uuid, p_run_id uuid, p_key text, p_invoke_action text,
  p_logical_action_id text, p_lease_seconds int DEFAULT 300
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE
  v_run record;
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
  RETURN public._claim_write_invoke_idempotency_bound(
    p_org_id,p_key,p_invoke_action,p_logical_action_id,p_lease_seconds,p_run_id);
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
