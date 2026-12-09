-- The service validates user role before calling this RPC. Browser roles must
-- not write the approval tables directly via PostgREST.
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.approval_batches, public.approval_batch_items
  FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.access_scoped_graph_approval_batch(
 p_org_id uuid, p_run_id uuid, p_environment_name text, p_environment_id uuid,
 p_batch_id uuid, p_checkpoint jsonb, p_mode text, p_actor_id uuid,
 p_decisions jsonb, p_expected_items jsonb
) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
DECLARE v_run public.workflow_runs%ROWTYPE;
DECLARE v_batch public.approval_batches%ROWTYPE;
DECLARE v_item public.approval_batch_items%ROWTYPE;
DECLARE v_entry jsonb;
DECLARE v_items jsonb;
DECLARE v_approved jsonb;
DECLARE v_marker jsonb;
DECLARE v_existing jsonb;
DECLARE v_now timestamptz := clock_timestamp();
BEGIN
 IF p_mode IS NULL OR p_mode NOT IN ('read','save','claim','begin')
    OR p_actor_id IS NULL OR jsonb_typeof(p_checkpoint) IS DISTINCT FROM 'object'
    OR p_checkpoint->'approval_context'->>'batch_id' IS DISTINCT FROM p_batch_id::text
 THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.environments WHERE id=p_environment_id AND org_id=p_org_id
   AND name=p_environment_name AND is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT * INTO v_run FROM public.workflow_runs WHERE id=p_run_id AND org_id=p_org_id
   AND environment=p_environment_name AND environment_id=p_environment_id AND status='awaiting_approval'
   AND parameters->'_graph_execution'=p_checkpoint FOR UPDATE;
 IF NOT FOUND OR public.graph_recovery_lease_active(p_run_id) THEN RETURN NULL; END IF;
 SELECT * INTO v_batch FROM public.approval_batches WHERE id=p_batch_id AND org_id=p_org_id
   AND run_id=p_run_id AND node_id=p_checkpoint->>'paused_at_node' FOR UPDATE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.approval_batch_items WHERE org_id=p_org_id AND batch_id=p_batch_id
   ORDER BY id FOR UPDATE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 IF p_mode='save' THEN
   IF jsonb_typeof(p_decisions) IS DISTINCT FROM 'array' THEN RETURN NULL; END IF;
   IF jsonb_array_length(p_decisions) NOT BETWEEN 1 AND 100
     OR EXISTS(SELECT 1 FROM jsonb_array_elements(p_decisions) e
         WHERE jsonb_typeof(e) IS DISTINCT FROM 'object'
            OR coalesce(length(e->>'item_key'),0)=0
            OR coalesce(e->>'decision','') NOT IN ('approved','rejected'))
     OR EXISTS(SELECT 1 FROM jsonb_array_elements(p_decisions) e GROUP BY e->>'item_key' HAVING count(*)>1)
   THEN RETURN NULL; END IF;
   -- Validate the entire submission before the first mutation. A decided row
   -- is immutable. Compatible replay is accepted without changing its actor/time.
   FOR v_entry IN SELECT * FROM jsonb_array_elements(p_decisions) LOOP
     SELECT * INTO v_item FROM public.approval_batch_items WHERE batch_id=p_batch_id
       AND org_id=p_org_id AND item_key=v_entry->>'item_key';
     IF NOT FOUND
       OR (nullif(v_entry->>'route_to_node_id','') IS NOT NULL
           AND v_item.route_to_node_id IS DISTINCT FROM v_entry->>'route_to_node_id')
       OR (v_item.status<>'pending' AND (v_item.status IS DISTINCT FROM v_entry->>'decision'
          OR v_item.decided_by IS DISTINCT FROM p_actor_id
          OR v_item.reject_comment IS DISTINCT FROM nullif(v_entry->>'comment','')))
     THEN RETURN NULL; END IF;
   END LOOP;
   UPDATE public.approval_batch_items i SET status=e->>'decision',
      reject_comment=nullif(e->>'comment',''), decided_at=v_now, decided_by=p_actor_id, updated_at=v_now
     FROM jsonb_array_elements(p_decisions) e
     WHERE i.batch_id=p_batch_id AND i.org_id=p_org_id AND i.item_key=e->>'item_key' AND i.status='pending';
   UPDATE public.approval_batches SET status = CASE WHEN EXISTS (
      SELECT 1 FROM public.approval_batch_items WHERE batch_id=p_batch_id AND org_id=p_org_id AND status='pending'
   ) THEN 'partial' ELSE 'resolved' END, updated_at=v_now
   WHERE id=p_batch_id RETURNING * INTO v_batch;
 END IF;
 SELECT jsonb_agg(to_jsonb(i) ORDER BY i.created_at,i.id) INTO v_items
  FROM public.approval_batch_items i WHERE i.batch_id=p_batch_id AND i.org_id=p_org_id;
 IF p_mode IN ('claim','begin') THEN
   IF v_batch.status<>'resolved' OR v_items IS DISTINCT FROM p_expected_items
       OR EXISTS(SELECT 1 FROM public.approval_batch_items WHERE batch_id=p_batch_id
            AND org_id=p_org_id AND (status NOT IN ('approved','rejected') OR decided_at IS NULL OR decided_by IS NULL))
   THEN RETURN NULL; END IF;
   v_marker := jsonb_build_object('version', 1, 'phase', 'pending', 'batch_id',p_batch_id,
                      'environment_id',p_environment_id,'actor_id',p_actor_id);
   v_existing := v_run.parameters->'_workflow_batch_continuation';
   IF p_mode='claim' THEN
      IF v_existing->>'batch_id'=p_batch_id::text THEN
        IF v_existing IS DISTINCT FROM v_marker THEN RETURN NULL; END IF;
      ELSE
        -- Keep the original checkpoint and item records; the marker stores identifiers only.
        UPDATE public.workflow_runs SET parameters=parameters ||
               jsonb_build_object('_workflow_batch_continuation',v_marker)
         WHERE id=p_run_id AND org_id=p_org_id;
      END IF;
      RETURN to_jsonb(v_batch) || jsonb_build_object('items',v_items);
   END IF;
   IF v_existing IS DISTINCT FROM v_marker THEN RETURN NULL; END IF;
   IF EXISTS (SELECT 1 FROM jsonb_array_elements(v_items) AS item WHERE item->>'status'='rejected')
      AND EXISTS (SELECT 1 FROM jsonb_array_elements(v_items) AS item WHERE item->>'status'='approved') THEN
      SELECT jsonb_agg(jsonb_build_object('itemKey', item->>'item_key', 'label', item->>'label',
                 'sourceNodeId', item->>'source_node_id', 'payload', item->'payload'))
        INTO v_approved FROM jsonb_array_elements(v_items) AS item WHERE item->>'status'='approved';
   END IF;
   -- Keep a minimal cursor at the approval-to-executor boundary. This is
   -- NOT an in-flight journal or a certificate that no effect happened.
   -- Do not copy the graph, arguments, outputs, or reviewer comments here.
   UPDATE public.workflow_runs SET status='running', error_message=NULL,
     parameters=parameters || '{"paused_at_node":null,"approval_context":null}'::jsonb
       || jsonb_build_object('_graph_execution',jsonb_strip_nulls(jsonb_build_object(
          'version',1,'pause_reason','batch_begin_unconfirmed',
          'paused_at_node',p_checkpoint->>'paused_at_node',
          'batch_index',p_checkpoint->'batch_index','step_index',p_checkpoint->'step_index',
          'approval_context',jsonb_build_object('batch_id',p_batch_id))))
       || jsonb_build_object('_workflow_batch_continuation',v_marker || '{"phase":"dispatch_started"}'::jsonb)
       || CASE WHEN v_approved IS NULL THEN '{}'::jsonb
               ELSE jsonb_build_object('batch_approved_items', v_approved) END
   WHERE id=p_run_id AND org_id=p_org_id;
 END IF;
 RETURN to_jsonb(v_batch) || jsonb_build_object('items',v_items);
END;
$$;
REVOKE ALL ON FUNCTION public.access_scoped_graph_approval_batch(uuid,uuid,text,uuid,uuid,jsonb,text,uuid,jsonb,jsonb)
 FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.access_scoped_graph_approval_batch(uuid,uuid,text,uuid,uuid,jsonb,text,uuid,jsonb,jsonb)
 TO service_role;
