-- Bind the write ledger identity at committed dispatch. This is dispatch
-- lineage only; independent effect verification and measurement occur later.
CREATE FUNCTION public.seal_core_governed_decision_receipt()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE
  link public.core_governed_decision_links%ROWTYPE;
BEGIN
  SELECT * INTO link FROM public.core_governed_decision_links
    WHERE org_id=NEW.org_id AND write_key=NEW.idempotency_key FOR UPDATE;
  IF NOT FOUND THEN RETURN NEW; END IF;

  IF NEW.authority_run_id IS DISTINCT FROM link.run_id
     OR NEW.invoke_action IS DISTINCT FROM link.action_key OR link.receipt_id IS NOT NULL THEN
    RAISE EXCEPTION 'staged dispatch identity mismatch' USING ERRCODE='23514';
  END IF;
  PERFORM 1 FROM public.workflow_runs r
    JOIN public.workflow_steps s ON s.id=link.step_row_id AND s.run_id=r.id AND s.org_id=r.org_id
    JOIN public.environments e ON e.id=r.environment_id AND e.org_id=r.org_id
    WHERE r.id=link.run_id AND r.org_id=link.org_id AND r.environment_id=link.environment_id
      AND e.name=link.environment AND e.is_active IS TRUE AND r.environment=link.environment
      AND r.workflow_id=link.workflow_id AND r.workflow_version_id=link.workflow_version_id
      AND r.run_hash=link.run_hash AND r.status='running' AND r.approval_status='approved'
      AND s.step_id=link.step_key AND s.step_type='invoke_tool' AND s.status='running'
    FOR SHARE OF r,s,e;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'staged dispatch scope is no longer current' USING ERRCODE='23514';
  END IF;
  UPDATE public.core_governed_decision_links SET receipt_id=NEW.id,
    dispatched_generation=NEW.dispatch_claim_generation
    WHERE org_id=link.org_id AND write_key=link.write_key;
  RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION public.seal_core_governed_decision_receipt()
  FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER seal_core_governed_decision_receipt
  AFTER UPDATE OF dispatch_claim_generation ON public.write_invoke_idempotency
  FOR EACH ROW WHEN (NEW.dispatch_committed_at IS NOT NULL
    AND NEW.dispatch_claim_generation=NEW.claim_generation
    AND NEW.dispatch_claim_generation IS DISTINCT FROM OLD.dispatch_claim_generation)
  EXECUTE FUNCTION public.seal_core_governed_decision_receipt();
