-- A9 for creates (Core ruling, #638 7686358689): the record a governed create made is recorded once, as
-- receipt provenance, under the claim generation that completed the receipt, after a verified sealed
-- read-back on the write's connector. original_args stays immutable. REVIEW ONLY: not applied to any
-- managed database without the owner's approval.
--
-- Preflight:
--   SELECT column_name FROM information_schema.columns
--    WHERE table_name = 'write_invoke_idempotency' AND column_name LIKE 'verified_record%';
--
-- Rollback:
--   DROP TRIGGER IF EXISTS guard_verified_record_write_once ON public.write_invoke_idempotency;
--   DROP FUNCTION IF EXISTS public.guard_verified_record_write_once();
--   DROP FUNCTION IF EXISTS public.record_verified_create(uuid, text, bigint, text);
--   ALTER TABLE public.write_invoke_idempotency
--     DROP COLUMN IF EXISTS verified_record_id, DROP COLUMN IF EXISTS verified_record_generation,
--     DROP COLUMN IF EXISTS verified_record_at;

ALTER TABLE public.write_invoke_idempotency
  ADD COLUMN IF NOT EXISTS verified_record_id text,
  ADD COLUMN IF NOT EXISTS verified_record_generation bigint,
  ADD COLUMN IF NOT EXISTS verified_record_at timestamptz;

-- Written once: a recorded record id never changes or disappears.
CREATE OR REPLACE FUNCTION public.guard_verified_record_write_once()
RETURNS trigger LANGUAGE plpgsql SET search_path = public AS $$
BEGIN
  IF OLD.verified_record_id IS NOT NULL AND (
       NEW.verified_record_id IS DISTINCT FROM OLD.verified_record_id
    OR NEW.verified_record_generation IS DISTINCT FROM OLD.verified_record_generation
    OR NEW.verified_record_at IS DISTINCT FROM OLD.verified_record_at) THEN
    RAISE EXCEPTION 'verified_record_is_write_once' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.guard_verified_record_write_once() FROM PUBLIC, anon, authenticated;
DROP TRIGGER IF EXISTS guard_verified_record_write_once ON public.write_invoke_idempotency;
CREATE TRIGGER guard_verified_record_write_once
  BEFORE UPDATE OF verified_record_id, verified_record_generation, verified_record_at
  ON public.write_invoke_idempotency FOR EACH ROW
  EXECUTE FUNCTION public.guard_verified_record_write_once();

-- Records the verified record id only on a completed receipt whose dispatch was committed in the
-- generation that completed it, for that generation, and only once. The same id again is a no-op.
CREATE OR REPLACE FUNCTION public.record_verified_create(
  p_org_id uuid, p_key text, p_claim_generation bigint, p_record_id text
)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
  v_row public.write_invoke_idempotency%ROWTYPE;
BEGIN
  IF p_record_id IS NULL OR p_record_id !~ '^[1-9][0-9]{0,18}$' THEN
    RETURN jsonb_build_object('outcome', 'rejected', 'reason', 'invalid_record_id');
  END IF;
  SELECT * INTO v_row FROM public.write_invoke_idempotency
   WHERE org_id = p_org_id AND idempotency_key = p_key FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('outcome', 'rejected', 'reason', 'no_receipt');
  END IF;
  IF v_row.verified_record_id IS NOT NULL THEN
    IF v_row.verified_record_id = p_record_id AND v_row.verified_record_generation = p_claim_generation THEN
      RETURN jsonb_build_object('outcome', 'recorded', 'already', true);
    END IF;
    RETURN jsonb_build_object('outcome', 'rejected', 'reason', 'already_recorded');
  END IF;
  IF v_row.status <> 'completed' OR v_row.dispatch_committed_at IS NULL
     OR v_row.dispatch_claim_generation IS DISTINCT FROM v_row.claim_generation
     OR v_row.claim_generation IS DISTINCT FROM p_claim_generation THEN
    RETURN jsonb_build_object('outcome', 'rejected', 'reason', 'not_the_completing_generation');
  END IF;
  UPDATE public.write_invoke_idempotency
     SET verified_record_id = p_record_id, verified_record_generation = p_claim_generation,
         verified_record_at = clock_timestamp(), updated_at = clock_timestamp()
   WHERE id = v_row.id;
  RETURN jsonb_build_object('outcome', 'recorded', 'already', false);
END;
$$;
REVOKE ALL ON FUNCTION public.record_verified_create(uuid, text, bigint, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_verified_create(uuid, text, bigint, text) TO service_role;
