-- A run that never started is not charged for (founder decision, 2026-12-28).
--
-- close_unstarted_run closes a run whose server stopped before its first step, and in the same transaction takes back
-- its usage and extra-cost entries, once. It decides from the database alone:
--   reversed         it never started; one negative entry in each table where it had been charged
--   nothing_charged  it never started and no charge had been saved
--   refund_due       it never started, but a person must settle its charge: the money may have been collected already
--                    (refund the original payment), or a later run may have cost extra because of this one
--   held             something shows work without a started step, or it was charged more than once: a person decides
--   started          a step began, so the charge stands and the caller decides what happens to the run
--   changed          the run is no longer as the caller read it, or it was set running too recently to call it stopped
-- Asked again, it answers "already" and changes nothing. After the first four answers no step of the run can begin and
-- no late charge for it is accepted, so "never started" stays true.
--
-- Expand-only. Existing charge rows are never edited or removed: a reversal is its own row, and totals add up.
-- Preflight: 20260531000000, 20260531000100, 20261016032048 and 20261128150000 are applied.
-- Apply before turning on STALE_RUN_RECOVERY_ENABLED; without it the whole stale-run sweep fails, because it reads
-- running_since. A run still queued when the sweep's limit passes is closed and reversed, not resumed.
-- Runs that are running when this is applied count as set running at that moment, so they get the full wait again.
-- Not reversible once used: keep the table, since it is the record of what was taken back. To stop using it, turn the
-- recovery off, then drop the three refuse_* triggers. The note_* triggers only record and can stay.

CREATE TABLE public.run_charge_reversals (
  run_id uuid PRIMARY KEY,
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  outcome text NOT NULL CHECK (outcome IN ('reversed', 'nothing_charged', 'refund_due', 'held')),
  reason text NOT NULL,
  usage_id uuid,
  usage_quantity int NOT NULL DEFAULT 0,
  overage_quantity int NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_run_charge_reversals_open ON public.run_charge_reversals (org_id, created_at)
  WHERE outcome IN ('refund_due', 'held');
ALTER TABLE public.run_charge_reversals ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.run_charge_reversals FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT ON public.run_charge_reversals TO service_role;

-- When a run was last set running. Approval changes nothing else that says when, so an old run approved a moment ago
-- would look abandoned.
ALTER TABLE public.workflow_runs ADD COLUMN running_since timestamptz;
-- A retry deletes the steps it runs again, which could leave a run that did begin with no sign of it.
ALTER TABLE public.workflow_runs ADD COLUMN started_step_removed boolean NOT NULL DEFAULT false;
UPDATE public.workflow_runs SET running_since = now() WHERE status = 'running';

CREATE FUNCTION public.note_run_set_running() RETURNS trigger
LANGUAGE plpgsql SET search_path = ''
AS $$
BEGIN
  NEW.running_since := pg_catalog.clock_timestamp();
  RETURN NEW;
END;
$$;
CREATE TRIGGER note_run_created_running BEFORE INSERT ON public.workflow_runs
  FOR EACH ROW WHEN (NEW.status = 'running') EXECUTE FUNCTION public.note_run_set_running();
CREATE TRIGGER note_run_set_running BEFORE UPDATE OF status ON public.workflow_runs
  FOR EACH ROW WHEN (NEW.status = 'running' AND OLD.status IS DISTINCT FROM 'running')
  EXECUTE FUNCTION public.note_run_set_running();

CREATE FUNCTION public.note_started_step_removed() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
  UPDATE public.workflow_runs SET started_step_removed = true WHERE id = OLD.run_id AND NOT started_step_removed;
  RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION public.note_started_step_removed() FROM PUBLIC, anon, authenticated;
CREATE TRIGGER note_started_step_removed AFTER DELETE ON public.workflow_steps
  FOR EACH ROW WHEN (OLD.status <> 'pending' OR OLD.started_at IS NOT NULL)
  EXECUTE FUNCTION public.note_started_step_removed();

CREATE FUNCTION public.close_unstarted_run(
  p_org_id uuid, p_run_id uuid, p_from_status text, p_message text, p_idle_before timestamptz)
RETURNS text
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
DECLARE
  v_run public.workflow_runs%ROWTYPE;
  v_charge public.usage_tracking%ROWTYPE;
  v_charges int;
  v_overage int := 0;
  v_outcome text;
  v_reason text;
BEGIN
  IF p_org_id IS NULL OR p_run_id IS NULL OR nullif(p_message, '') IS NULL OR p_idle_before IS NULL
     OR p_from_status IS NULL OR p_from_status NOT IN ('pending_approval', 'running') THEN
    RAISE EXCEPTION 'Invalid run closing arguments' USING ERRCODE = '22023';
  END IF;
  -- The two triggers below take the same lock, so a first step or a late charge is either seen here or refused there.
  PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('run_start:' || p_run_id::text, 0));
  IF EXISTS (SELECT 1 FROM public.run_charge_reversals WHERE run_id = p_run_id) THEN
    RETURN 'already';
  END IF;
  SELECT * INTO v_run FROM public.workflow_runs WHERE id = p_run_id AND org_id = p_org_id FOR UPDATE;
  IF NOT FOUND OR v_run.status IS DISTINCT FROM p_from_status
     OR (v_run.status = 'running' AND coalesce(v_run.running_since, now()) >= p_idle_before) THEN
    RETURN 'changed';
  END IF;
  IF EXISTS (SELECT 1 FROM public.workflow_steps
             WHERE run_id = p_run_id AND (status <> 'pending' OR started_at IS NOT NULL)) THEN
    RETURN 'started';
  END IF;

  SELECT count(*) INTO v_charges FROM public.usage_tracking
    WHERE org_id = p_org_id AND metric_type = 'workflow_runs' AND source = 'workflow_run'
      AND source_id = p_run_id::text;
  IF coalesce(v_run.parameters, '{}'::jsonb) ? '_graph_execution' THEN
    v_outcome := 'held'; v_reason := 'saved progress but no started step';
  ELSIF v_run.started_step_removed OR v_run.completed_at IS NOT NULL THEN
    v_outcome := 'held'; v_reason := 'it had begun before, and its steps were removed to run again';
  ELSIF EXISTS (SELECT 1 FROM public.write_invoke_idempotency WHERE authority_run_id = p_run_id) THEN
    v_outcome := 'held'; v_reason := 'write receipt but no started step';
  ELSIF v_charges > 1 THEN
    v_outcome := 'held'; v_reason := 'charged more than once';
  ELSIF v_charges = 0 THEN
    v_outcome := 'nothing_charged'; v_reason := 'never started';
  ELSE
    SELECT * INTO v_charge FROM public.usage_tracking
      WHERE org_id = p_org_id AND metric_type = 'workflow_runs' AND source = 'workflow_run'
        AND source_id = p_run_id::text;
    -- The lock every writer of this month's total takes.
    PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
      p_org_id::text || ':' || v_charge.metric_type || ':' || v_charge.environment || ':' || v_charge.period_start::text, 0));
    -- Only this run's own extra-cost entry is taken back, never another run's.
    SELECT quantity INTO v_overage FROM public.overage_usage
      WHERE org_id = p_org_id AND idempotency_key = v_charge.idempotency_key || ':overage';
    v_overage := coalesce(v_overage, 0);
    IF v_charge.stripe_reported_at IS NOT NULL THEN
      v_outcome := 'refund_due'; v_reason := 'never started; charge already reported to Stripe';
    ELSIF v_charge.period_end < (now() AT TIME ZONE 'UTC')::date THEN
      v_outcome := 'refund_due'; v_reason := 'never started; its billing period has ended and may have been paid';
    ELSIF v_overage = 0 AND EXISTS (
      SELECT 1 FROM public.overage_usage o
        WHERE o.org_id = p_org_id AND o.environment = v_charge.environment AND o.metric_type = v_charge.metric_type
          AND o.period_start = v_charge.period_start AND o.period_end = v_charge.period_end
          AND o.quantity > 0 AND o.created_at >= v_charge.created_at - interval '1 minute'  -- Saved in turn, but stamped when each began.
          AND NOT EXISTS (SELECT 1 FROM public.overage_usage t
                          WHERE t.org_id = p_org_id AND t.idempotency_key = o.idempotency_key || ':reversal')) THEN
      -- Whether that later run went over because of this one can't be read back: the allowance isn't saved with a charge.
      v_outcome := 'refund_due'; v_reason := 'never started; a later run may have cost extra because of it';
    ELSE
      v_outcome := 'reversed'; v_reason := 'never started';
      INSERT INTO public.usage_tracking
        (org_id, environment, metric_type, quantity, period_start, period_end, source, source_id, idempotency_key)
      VALUES (p_org_id, v_charge.environment, v_charge.metric_type, -v_charge.quantity, v_charge.period_start,
              v_charge.period_end, 'workflow_run_reversal', p_run_id::text, v_charge.idempotency_key || ':reversal');
      IF v_overage > 0 THEN
        INSERT INTO public.overage_usage
          (org_id, environment, metric_type, quantity, period_start, period_end, idempotency_key)
        VALUES (p_org_id, v_charge.environment, v_charge.metric_type, -v_overage, v_charge.period_start,
                v_charge.period_end, v_charge.idempotency_key || ':overage:reversal');
      END IF;
    END IF;
  END IF;

  UPDATE public.workflow_runs
    SET status = CASE WHEN v_outcome = 'held' THEN 'flagged_for_review' ELSE 'failed' END,
        completed_at = now(),
        error_message = CASE WHEN v_outcome = 'held' THEN
          'The server stopped, and Gravitre can''t tell whether this run had begun. Check what it changed before starting it again.'
          ELSE p_message END
    WHERE id = p_run_id AND org_id = p_org_id;
  INSERT INTO public.run_charge_reversals
    (run_id, org_id, outcome, reason, usage_id, usage_quantity, overage_quantity)
  VALUES (p_run_id, p_org_id, v_outcome, v_reason, v_charge.id,
          CASE WHEN v_outcome = 'reversed' THEN v_charge.quantity ELSE 0 END,
          CASE WHEN v_outcome = 'reversed' THEN v_overage ELSE 0 END);
  RETURN v_outcome;
END;
$$;
REVOKE ALL ON FUNCTION public.close_unstarted_run(uuid, uuid, text, text, timestamptz) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.close_unstarted_run(uuid, uuid, text, text, timestamptz) TO service_role;

CREATE FUNCTION public.refuse_step_of_closed_run() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
  PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('run_start:' || NEW.run_id::text, 0));
  IF EXISTS (SELECT 1 FROM public.run_charge_reversals WHERE run_id = NEW.run_id) THEN
    RAISE EXCEPTION 'This run was closed before it started' USING ERRCODE = '55000';
  END IF;
  RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.refuse_step_of_closed_run() FROM PUBLIC, anon, authenticated;
CREATE TRIGGER refuse_new_step_of_closed_run BEFORE INSERT ON public.workflow_steps
  FOR EACH ROW EXECUTE FUNCTION public.refuse_step_of_closed_run();
CREATE TRIGGER refuse_start_of_closed_run BEFORE UPDATE OF status ON public.workflow_steps
  FOR EACH ROW WHEN (OLD.status = 'pending' AND NEW.status IS DISTINCT FROM 'pending')
  EXECUTE FUNCTION public.refuse_step_of_closed_run();

CREATE FUNCTION public.refuse_charge_of_closed_run() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
  PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('run_start:' || NEW.source_id, 0));
  IF EXISTS (SELECT 1 FROM public.run_charge_reversals
             WHERE org_id = NEW.org_id AND run_id::text = NEW.source_id) THEN
    RAISE EXCEPTION 'This run was closed before it started' USING ERRCODE = '55000';
  END IF;
  RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.refuse_charge_of_closed_run() FROM PUBLIC, anon, authenticated;
CREATE TRIGGER refuse_charge_of_closed_run BEFORE INSERT ON public.usage_tracking
  FOR EACH ROW WHEN (NEW.source = 'workflow_run' AND NEW.source_id IS NOT NULL)
  EXECUTE FUNCTION public.refuse_charge_of_closed_run();
