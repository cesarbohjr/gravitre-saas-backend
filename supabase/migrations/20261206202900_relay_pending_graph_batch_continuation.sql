-- Reuse the existing outbox to recover the gap before a covered graph dispatch.
-- The event stores identifiers only. The server reloads decisions and checkpoint.
CREATE OR REPLACE FUNCTION public.emit_pending_graph_batch_continuation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
DECLARE v_marker jsonb := NEW.parameters->'_workflow_batch_continuation';
BEGIN
    IF NEW.status IS DISTINCT FROM 'awaiting_approval'
       OR v_marker->'version' IS DISTINCT FROM '1'::jsonb
       OR v_marker->>'phase' IS DISTINCT FROM 'pending'
       OR v_marker IS NOT DISTINCT FROM OLD.parameters->'_workflow_batch_continuation'
       OR v_marker->>'environment_id' IS DISTINCT FROM NEW.environment_id::text
       OR v_marker->>'batch_id' IS DISTINCT FROM NEW.parameters->'_graph_execution'->'approval_context'->>'batch_id'
       OR nullif(v_marker->>'batch_id','') IS NULL THEN RETURN NULL; END IF;
    INSERT INTO public.domain_event_outbox
        (org_id,event_type,aggregate_type,aggregate_id,idempotency_key,payload)
    VALUES (NEW.org_id,'workflow.graph_batch_continuation_pending','workflow_run',NEW.id::text,
            NEW.org_id::text || ':' || NEW.id::text || ':' || (v_marker->>'batch_id'),
            jsonb_build_object('batch_id',v_marker->>'batch_id','environment_id',NEW.environment_id))
    ON CONFLICT ON CONSTRAINT domain_event_outbox_idempotency DO NOTHING;
    RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION public.emit_pending_graph_batch_continuation() FROM PUBLIC, anon, authenticated;
DROP TRIGGER IF EXISTS workflow_runs_emit_pending_batch_continuation ON public.workflow_runs;
CREATE TRIGGER workflow_runs_emit_pending_batch_continuation
  AFTER UPDATE OF parameters ON public.workflow_runs
  FOR EACH ROW EXECUTE FUNCTION public.emit_pending_graph_batch_continuation();
