-- Disposable installed-Play harness only. The existing revision election
-- table is loaded by the test. No plan projection or privileged staging row.
-- The signed service owns HMAC verification. Re-read its configured scope
-- here instead of accepting an execution mode or a Goal from the event.
CREATE FUNCTION intent_fixture.admit_ticket() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE
    cfg jsonb;
    binding jsonb;
    steps jsonb;
    step jsonb;
    g uuid;
    w uuid;
    rev uuid;
    signer uuid;
    installed text;
BEGIN
    SELECT webhook_config INTO STRICT cfg FROM public.workflow_defs
      WHERE org_id=NEW.org_id AND id=NEW.aggregate_id::uuid AND status='active' FOR SHARE;
    binding := cfg->'sla_rescue';
    signer := (cfg->>'configured_by')::uuid;
    g := (binding->>'objective_id')::uuid;
    w := (binding->>'environment_id')::uuid;
    rev := (binding->>'revision_id')::uuid;
    IF cfg->'enabled' IS DISTINCT FROM 'true'::jsonb OR signer IS NULL
       OR NEW.payload->>'actor' IS DISTINCT FROM signer::text
       OR NEW.payload#>>'{event,workflow_id}' IS DISTINCT FROM NEW.aggregate_id
       OR NEW.aggregate_type <> 'workflow' OR NEW.schema_version <> 1
       OR NEW.payload->>'play_run_id' IS NULL THEN
        RAISE SQLSTATE 'P7611';
    END IF;
    -- This test admits only a unique initial revision. A second plan, a
    -- prepared start or an unresolved prior reservation needs reconciliation.
    PERFORM 1 FROM public.goals WHERE org_id=NEW.org_id AND id=g AND status='active'
       AND category='objective' AND success_metrics#>>'{contract,environmentId}'=w::text
       FOR UPDATE;
    IF NOT FOUND THEN RAISE SQLSTATE 'P7612'; END IF;
    SELECT proposed_steps INTO STRICT steps FROM public.goal_plans
      WHERE org_id=NEW.org_id AND goal_id=g AND id=rev
        AND estimated_impact->>'environmentId'=w::text
        AND (estimated_impact->'bindingDispatchable') IS DISTINCT FROM 'false'::jsonb
        AND estimated_impact->>'revision'='1' AND NOT (estimated_impact ? 'targetConfirmation')
      FOR SHARE;
    IF EXISTS (SELECT FROM public.goal_plans WHERE org_id=NEW.org_id AND goal_id=g AND id<>rev)
       OR EXISTS (SELECT FROM public.play_runs WHERE org_id=NEW.org_id AND metadata->>'objective_id'=g::text)
       OR EXISTS (SELECT FROM public.domain_event_outbox o WHERE o.org_id=NEW.org_id
           AND o.event_type=NEW.event_type AND o.event_id<>NEW.event_id
           AND o.payload->>'play_run_id'=NEW.payload->>'play_run_id') THEN
        RAISE SQLSTATE 'P7613';
    END IF;
    SELECT s INTO STRICT step FROM jsonb_array_elements(steps) s
       WHERE s->>'playKey'='sla-rescue';
    IF step->>'status' IS DISTINCT FROM 'ready' OR
       (step->'approvals' @> '[{"approval":"always","capability":"support.ticket.update"}]'::jsonb) IS NOT TRUE
       THEN RAISE SQLSTATE 'P7614'; END IF;
    SELECT i.play_version INTO STRICT installed FROM public.play_installations i
      JOIN public.organization_members m ON m.org_id=i.org_id AND m.user_id=signer
      JOIN public.environments e ON e.org_id=i.org_id AND e.id=w AND e.name=i.environment_name
      JOIN public.connectors c ON c.org_id=i.org_id AND c.id=(binding->>'connector_id')::uuid
          AND c.environment=e.name AND c.status='active' AND c.deleted_at IS NULL
      JOIN public.workflow_active_versions v ON v.org_id=i.org_id AND v.environment=e.name
          AND v.workflow_id=NEW.aggregate_id::uuid AND v.active_version_id=(binding->>'version_id')::uuid
      WHERE i.org_id=NEW.org_id AND i.id=(binding->>'installation_id')::uuid AND i.play_key='sla-rescue'
        AND (i.goal_id IS NULL OR i.goal_id=g) AND i.status='active' AND i.operating_mode='ACT WITH APPROVAL'
        AND e.is_active AND e.name=binding->>'environment' AND m.role IN ('owner','admin') FOR SHARE;
    -- Bulk and single both collide on this revision. Never adopt a
    -- pre-existing intent. Exact outbox ON CONFLICT retries do not fire AFTER.
    INSERT INTO intent_fixture.execution
        (org,workspace,goal,revision,actor,key_digest,request_digest,mode,selected)
      VALUES (NEW.org_id,w,g,rev,signer,NEW.idempotency_key,NEW.payload->>'claim_digest','ticket',
        jsonb_build_object('id',NEW.payload->>'play_run_id','event',NEW.event_id,
          'workflow',NEW.aggregate_id,'install',binding->>'installation_id',
          'version',installed,'workflow_version',binding->>'version_id',
          'connector',binding->>'connector_id','play',step->>'playKey','index',0,
          'config_digest',NEW.payload->>'config_digest'));
    RETURN NEW;
END;
$$;
CREATE TRIGGER elect_ticket AFTER INSERT ON public.domain_event_outbox
FOR EACH ROW WHEN (NEW.event_type='objective.sla_rescue_requested')
EXECUTE FUNCTION intent_fixture.admit_ticket();

-- Serialize direct starts with the same Goal lock. Only the original
-- claimed step can resume. No decision or approval is granted by this guard.
CREATE FUNCTION intent_fixture.check_ticket_play() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE
    m jsonb := NEW.metadata->'objective_execution';
    g uuid := (NEW.metadata->>'objective_id')::uuid;
    elected intent_fixture.execution%ROWTYPE;
    digest text;
BEGIN
    PERFORM 1 FROM public.goals WHERE org_id=NEW.org_id AND id=g FOR UPDATE;
    SELECT * INTO elected FROM intent_fixture.execution
      WHERE org=NEW.org_id AND goal=g AND mode='ticket';
    IF NOT FOUND THEN
        IF NEW.trigger_type='webhook' THEN RAISE SQLSTATE 'P7615'; END IF;
        RETURN NEW;
    END IF;
    -- The v1 marker is flat, with ASCII field names and UUID/digest values.
    SELECT encode(sha256(convert_to('{' || string_agg(to_jsonb(key)::text || ':' || value::text,
           ',' ORDER BY key COLLATE "C") || '}', 'UTF8')),'hex') INTO digest FROM jsonb_each(m);
    IF (NEW.trigger_type='webhook' AND NEW.created_by=elected.actor
        AND NEW.id::text=elected.selected->>'id' AND NEW.play_key=elected.selected->>'play'
        AND NEW.installation_id::text=elected.selected->>'install'
        AND NEW.play_version=elected.selected->>'version' AND digest=elected.request_digest
        AND m->>'revision'=elected.revision::text AND m->>'environment_id'=elected.workspace::text
        AND m->'index'=elected.selected->'index'
        AND NEW.metadata->>'plan_revision_id'=elected.revision::text) IS NOT TRUE THEN
        RAISE SQLSTATE 'P7616';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER check_ticket BEFORE INSERT ON public.play_runs
FOR EACH ROW WHEN (NEW.metadata ? 'objective_id')
EXECUTE FUNCTION intent_fixture.check_ticket_play();
