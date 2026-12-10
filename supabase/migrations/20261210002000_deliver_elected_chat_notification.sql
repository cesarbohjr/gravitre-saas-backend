-- The service-only handler derives p_notice using the ordinary inbox delivery key.
CREATE FUNCTION public.deliver_elected_chat_notification(
    p_org uuid, p_run uuid, p_event uuid, p_owner text, p_generation integer, p_notice uuid
) RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE
    actor uuid;
    proof jsonb;
    entity uuid;
    kind text;
    deadline timestamptz;
    ack jsonb;
BEGIN
    SELECT c.user_id,w.parameters->'verified_output' INTO actor,proof
      FROM public.workflow_runs w JOIN public.conversations c ON c.org_id=w.org_id
       AND c.id::text=w.parameters->>'conversation_id' AND c.user_id::text=w.triggered_by::text
      JOIN public.organization_members m ON m.org_id=c.org_id AND m.user_id=c.user_id
      WHERE w.id=p_run AND w.org_id=p_org AND w.status='completed'
        AND w.parameters->>'outcome_actor_id'=c.user_id::text
        AND w.parameters#>'{verification,verified}'='true'::jsonb
      FOR UPDATE OF w FOR SHARE OF c,m;
    IF NOT FOUND OR jsonb_typeof(proof) IS DISTINCT FROM 'object' THEN RETURN false; END IF;

    SELECT lease_expires_at INTO deadline FROM public.domain_event_outbox
      WHERE event_id=p_event AND org_id=p_org AND aggregate_type='workflow_run'
        AND aggregate_id=p_run::text AND idempotency_key=p_run::text||':completed'
        AND event_type='execution.chat_notification_elected' AND payload->>'status'='completed'
        AND payload->>'actor_id'=actor::text AND status='processing'
        AND lease_owner=p_owner AND attempts=p_generation FOR UPDATE;
    IF NOT FOUND OR deadline IS NULL OR deadline<=clock_timestamp() THEN RETURN false; END IF;

    BEGIN
        entity := nullif(trim(proof->>'entity_id'),'')::uuid;
    EXCEPTION WHEN invalid_text_representation THEN entity := NULL;
    END;
    entity := coalesce(entity,p_run);
    kind := coalesce(nullif(proof->>'entity_type',''),'workflow_run');
    INSERT INTO public.notifications(id,org_id,user_id,type,title,body,entity_type,entity_id,url)
      VALUES(p_notice,p_org,actor,'run_completed','Run completed',
        left(coalesce(proof->>'summary','Run completed'),2000),kind,entity,proof->>'result_url')
      ON CONFLICT (id) DO NOTHING;
    PERFORM 1 FROM public.notifications WHERE id=p_notice AND org_id=p_org AND user_id=actor
      AND type='run_completed' AND entity_type=kind AND entity_id=entity FOR SHARE;
    IF NOT FOUND OR deadline<=clock_timestamp() THEN
        RAISE EXCEPTION 'notification identity or lease mismatch';
    END IF;
    ack := public.checkpoint_workflow_run_outcome(p_run,p_org,'completed',
        '{"notification_emitted":true}',false,true);
    IF ack#>>'{receipt,notification_emitted}' IS DISTINCT FROM 'true'
       OR ack->>'accepted' IS DISTINCT FROM 'true' THEN
        RAISE EXCEPTION 'notification checkpoint refused';
    END IF;
    RETURN true;
END
$$;
REVOKE ALL ON FUNCTION public.deliver_elected_chat_notification(uuid,uuid,uuid,text,integer,uuid) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.deliver_elected_chat_notification(uuid,uuid,uuid,text,integer,uuid) TO service_role;
