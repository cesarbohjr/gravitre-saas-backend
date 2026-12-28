-- A run that is rejected or cancelled before it starts is not charged for either (founder decision, 2026-12-28).
--
-- The run's charge is taken back in the same transaction that ends it, so neither can be saved without the other. That
-- covers a run cancelled or rejected as a whole, whichever way, and one stopped by an approval step inside it, when a
-- person says no or nobody answers in time, if nothing but approval steps had run. It is the same rule, record and
-- refusals as 20261229120000: once per run; a run that began keeps its charge; one nobody can be sure about is held;
-- one whose money may have been collected is marked refund_due. The run keeps its status, its approval decision and
-- its audit entries. What the AI used to plan or research has its own meter, assistant usage, and is not touched here.
--
-- Not covered: a run that was approved and then failed before its first step without its server stopping.
--
-- Expand-only. Preflight: 20261229120000 is applied. Only runs that end from now on are settled.
-- Not to be undone by dropping the table. To stop it: DROP TRIGGER settle_ended_run ON public.workflow_runs, and
-- DROP TRIGGER refuse_extra_cost_of_closed_run ON public.overage_usage.

-- Who settled a refund_due or held charge by hand, and when. Until then the recovery sweep keeps reporting it.
ALTER TABLE public.run_charge_reversals ADD COLUMN settled_at timestamptz, ADD COLUMN settled_by uuid;
GRANT UPDATE (settled_at, settled_by) ON public.run_charge_reversals TO service_role;

-- An approval step's saved decision. Saving it is not work: nothing ran and nothing was sent. The engine always saves it
-- with an empty input. A step with no saved input at all is a real one, whatever its output looks like.
CREATE FUNCTION public.is_gate_decision(p_input jsonb, p_output jsonb) RETURNS boolean
LANGUAGE sql IMMUTABLE SET search_path = ''
AS $$ SELECT coalesce(p_input = '{}'::jsonb AND jsonb_typeof(p_output) = 'object'
  AND p_output ? 'approval_context' AND p_output->>'decision' IN ('approved', 'rejected', 'expired'), false) $$;

-- Whether a step of this run did anything. Pausing or waiting for approval also saves the run's progress, which shows
-- work only if a node other than an approval or a pass-through has left a result there.
CREATE FUNCTION public.run_step_began(p_run_id uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = ''
AS $$ SELECT EXISTS (SELECT 1 FROM public.workflow_steps WHERE run_id = p_run_id AND (status <> 'pending' OR started_at IS NOT NULL)
                     AND NOT public.is_gate_decision(input_snapshot, output_snapshot)) $$;
CREATE FUNCTION public.run_progress_shows_work(p_parameters jsonb) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE SET search_path = ''
AS $$
DECLARE
  v_saved jsonb := p_parameters->'_graph_execution';
BEGIN
  IF v_saved IS NULL OR v_saved = 'null'::jsonb THEN
    RETURN false;
  ELSIF jsonb_typeof(v_saved->'node_outputs') IS DISTINCT FROM 'object' THEN
    RETURN true;  -- Not a shape we know, so not something to be sure about.
  END IF;
  RETURN EXISTS (SELECT 1 FROM pg_catalog.jsonb_each(v_saved->'node_outputs') o
                 WHERE NOT coalesce(o.value @> '{"passthrough": true}' OR public.is_gate_decision('{}', o.value)
                                    OR (o.value ? 'approval_context' AND o.value @> '{"awaiting_approval": true}'), false));
END;
$$;
REVOKE ALL ON FUNCTION public.is_gate_decision(jsonb, jsonb), public.run_step_began(uuid), public.run_progress_shows_work(jsonb)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.is_gate_decision(jsonb, jsonb), public.run_step_began(uuid), public.run_progress_shows_work(jsonb)
  TO service_role;

-- What close_unstarted_run decided and recorded, on its own so a cancelled run is settled by the same code. The caller
-- has checked that no step began, and holds the run's row and its run_start lock.
CREATE FUNCTION public.settle_unstarted_run(p_org_id uuid, p_run_id uuid, p_has_progress boolean, p_began_before boolean)
RETURNS text
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
DECLARE
  v_charge public.usage_tracking%ROWTYPE;
  v_charges int;
  v_overage int := 0;
  v_outcome text;
  v_reason text;
BEGIN
  SELECT count(*) INTO v_charges FROM public.usage_tracking
    WHERE org_id = p_org_id AND metric_type = 'workflow_runs' AND source = 'workflow_run'
      AND source_id = p_run_id::text;
  IF p_has_progress THEN
    v_outcome := 'held'; v_reason := 'saved progress but no started step';
  ELSIF p_began_before THEN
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

  INSERT INTO public.run_charge_reversals
    (run_id, org_id, outcome, reason, usage_id, usage_quantity, overage_quantity)
  VALUES (p_run_id, p_org_id, v_outcome, v_reason, v_charge.id,
          CASE WHEN v_outcome = 'reversed' THEN v_charge.quantity ELSE 0 END,
          CASE WHEN v_outcome = 'reversed' THEN v_overage ELSE 0 END);
  RETURN v_outcome;
END;
$$;
REVOKE ALL ON FUNCTION public.settle_unstarted_run(uuid, uuid, boolean, boolean) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.settle_unstarted_run(uuid, uuid, boolean, boolean) TO service_role;

CREATE OR REPLACE FUNCTION public.close_unstarted_run(
  p_org_id uuid, p_run_id uuid, p_from_status text, p_message text, p_idle_before timestamptz)
RETURNS text
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
DECLARE
  v_run public.workflow_runs%ROWTYPE;
  v_outcome text;
BEGIN
  IF p_org_id IS NULL OR p_run_id IS NULL OR nullif(p_message, '') IS NULL OR p_idle_before IS NULL
     OR p_from_status IS NULL OR p_from_status NOT IN ('pending_approval', 'running') THEN
    RAISE EXCEPTION 'Invalid run closing arguments' USING ERRCODE = '22023';
  END IF;
  -- Always the run's row first, then its start: a cancellation holds the row already. A first step or a late charge
  -- takes the same start lock, so it is either seen here or refused there.
  SELECT * INTO v_run FROM public.workflow_runs WHERE id = p_run_id AND org_id = p_org_id FOR NO KEY UPDATE;
  PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('run_start:' || p_run_id::text, 0));
  IF EXISTS (SELECT 1 FROM public.run_charge_reversals WHERE run_id = p_run_id) THEN
    RETURN 'already';
  END IF;
  IF v_run.id IS NULL OR v_run.status IS DISTINCT FROM p_from_status
     OR (v_run.status = 'running' AND coalesce(v_run.running_since, now()) >= p_idle_before) THEN
    RETURN 'changed';
  END IF;
  IF EXISTS (SELECT 1 FROM public.workflow_steps
             WHERE run_id = p_run_id AND (status <> 'pending' OR started_at IS NOT NULL)) THEN
    RETURN 'started';
  END IF;

  v_outcome := public.settle_unstarted_run(p_org_id, p_run_id, public.run_progress_shows_work(v_run.parameters),
                                           v_run.started_step_removed OR v_run.completed_at IS NOT NULL);
  UPDATE public.workflow_runs
    SET status = CASE WHEN v_outcome = 'held' THEN 'flagged_for_review' ELSE 'failed' END,
        completed_at = now(),
        error_message = CASE WHEN v_outcome = 'held' THEN
          'The server stopped, and Gravitre can''t tell whether this run had begun. Check what it changed before starting it again.'
          ELSE p_message END
    WHERE id = p_run_id AND org_id = p_org_id;
  RETURN v_outcome;
END;
$$;
REVOKE ALL ON FUNCTION public.close_unstarted_run(uuid, uuid, text, text, timestamptz) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.close_unstarted_run(uuid, uuid, text, text, timestamptz) TO service_role;

CREATE FUNCTION public.settle_ended_run() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
  -- A failed run is settled here only if an approval step stopped it.
  IF NEW.status = 'failed' AND NOT EXISTS (
    SELECT 1 FROM public.workflow_steps WHERE run_id = NEW.id AND public.is_gate_decision(input_snapshot, output_snapshot)
      AND output_snapshot->>'decision' IN ('rejected', 'expired')) THEN
    RETURN NULL;
  END IF;
  PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('run_start:' || NEW.id::text, 0));
  IF EXISTS (SELECT 1 FROM public.run_charge_reversals WHERE run_id = NEW.id) OR public.run_step_began(NEW.id) THEN
    RETURN NULL;
  END IF;
  -- As it was before: ending it sets completed_at itself.
  PERFORM public.settle_unstarted_run(NEW.org_id, NEW.id, public.run_progress_shows_work(OLD.parameters),
                                      OLD.started_step_removed OR OLD.completed_at IS NOT NULL);
  RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION public.settle_ended_run() FROM PUBLIC, anon, authenticated;
CREATE TRIGGER settle_ended_run AFTER UPDATE OF status ON public.workflow_runs
  FOR EACH ROW WHEN (NEW.status IN ('cancelled', 'failed') AND OLD.status IS DISTINCT FROM NEW.status)
  EXECUTE FUNCTION public.settle_ended_run();

-- The same order as an ending run: its row, then its start. A new step waits for the row anyway, through its foreign
-- key; taken second, the two could each wait for the other.
CREATE OR REPLACE FUNCTION public.refuse_step_of_closed_run() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
  PERFORM 1 FROM public.workflow_runs WHERE id = NEW.run_id FOR KEY SHARE;
  PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('run_start:' || NEW.run_id::text, 0));
  IF EXISTS (SELECT 1 FROM public.run_charge_reversals WHERE run_id = NEW.run_id) THEN
    RAISE EXCEPTION 'This run was closed before it started' USING ERRCODE = '55000';
  END IF;
  RETURN NEW;
END;
$$;

-- With USAGE_ATOMIC_ENABLED off, a run's extra cost is saved after its usage, on its own. It is refused late too.
CREATE FUNCTION public.refuse_extra_cost_of_closed_run() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
DECLARE
  v_run text := substring(NEW.idempotency_key FROM ':workflow_run:([0-9a-f-]{36})');
BEGIN
  PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('run_start:' || v_run, 0));
  IF EXISTS (SELECT 1 FROM public.run_charge_reversals WHERE org_id = NEW.org_id AND run_id::text = v_run) THEN
    RAISE EXCEPTION 'This run was closed before it started' USING ERRCODE = '55000';
  END IF;
  RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.refuse_extra_cost_of_closed_run() FROM PUBLIC, anon, authenticated;
CREATE TRIGGER refuse_extra_cost_of_closed_run BEFORE INSERT ON public.overage_usage
  FOR EACH ROW WHEN (NEW.quantity > 0 AND NEW.idempotency_key ~ ':workflow_run:[0-9a-f-]{36}')
  EXECUTE FUNCTION public.refuse_extra_cost_of_closed_run();
