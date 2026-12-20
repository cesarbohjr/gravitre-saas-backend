-- Disposable installed-Play test only. Loaded after install_guards().
-- The fixture binds the tenant literal to its synthetic tenant at setup.
CREATE ROLE qa_ingress NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT;
CREATE ROLE qa_gate NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT;
CREATE ROLE qa_relay NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT;
GRANT USAGE ON SCHEMA intent_fixture TO qa_ingress, qa_gate, qa_relay;

-- FOR UPDATE/SHARE requires UPDATE on at least one column. No authority
-- relation is mutated by either function. Neither caller gets table access.
GRANT SELECT(id,org_id,status,webhook_config), UPDATE(id) ON public.workflow_defs TO qa_gate;
GRANT SELECT(id,org_id,category,status,success_metrics), UPDATE(id) ON public.goals TO qa_gate;
GRANT SELECT(id,org_id,goal_id,proposed_steps,estimated_impact), UPDATE(id) ON public.goal_plans TO qa_gate;
GRANT SELECT(id,org_id,play_key,play_version,goal_id,environment_name,status,operating_mode), UPDATE(id)
    ON public.play_installations TO qa_gate;
GRANT SELECT(org_id,user_id,role), UPDATE(user_id) ON public.organization_members TO qa_gate;
GRANT SELECT(id,org_id,name,is_active), UPDATE(id) ON public.environments TO qa_gate;
GRANT SELECT(id,org_id,vendor,environment,status,deleted_at), UPDATE(id) ON public.connectors TO qa_gate;
GRANT SELECT(org_id,workflow_id,environment,active_version_id), UPDATE(workflow_id)
    ON public.workflow_active_versions TO qa_gate;
GRANT SELECT(id,org_id,workflow_id,environment,definition), UPDATE(id) ON public.workflow_versions TO qa_gate;
GRANT SELECT(connector,account,ticket,state), UPDATE(ticket) ON public.fixture_source TO qa_gate;
GRANT SELECT(org_id,metadata) ON public.play_runs TO qa_gate;
GRANT SELECT, INSERT ON intent_fixture.execution, public.webhook_event_receipts TO qa_gate;
ALTER TABLE intent_fixture.execution ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.webhook_event_receipts ENABLE ROW LEVEL SECURITY;
CREATE POLICY qa_election ON intent_fixture.execution TO qa_gate
    USING (org = {tenant} AND mode='ticket') WITH CHECK (org = {tenant} AND mode='ticket');
CREATE POLICY qa_receipt ON public.webhook_event_receipts TO qa_gate
    USING (org_id = {tenant} AND provider='webhook') WITH CHECK (org_id = {tenant} AND provider='webhook');
GRANT SELECT, INSERT(org_id,event_type,aggregate_type,aggregate_id,idempotency_key,payload),
    UPDATE(status,lease_owner,lease_expires_at,attempts,available_at,last_error,delivered_handlers,delivered_at)
    ON public.domain_event_outbox TO qa_gate;
CREATE POLICY qa_queue ON public.domain_event_outbox TO qa_gate
    USING (org_id = {tenant} AND event_type='objective.sla_rescue_requested')
    WITH CHECK (org_id = {tenant} AND event_type='objective.sla_rescue_requested'
                AND aggregate_type='workflow' AND schema_version=1);

-- Only the signed server supplies a validated TicketTrigger and immutable
-- claim. The existing AFTER trigger elects the revision inside this INSERT.
CREATE FUNCTION intent_fixture.admit(p_org uuid, p_body jsonb, p_key text, p_expected jsonb)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
    ev jsonb := p_body->'event';
    wf uuid := (ev->>'workflow_id')::uuid;
    receipt text := (ev->>'event_id') || ':' || wf::text;
    cfg jsonb;
    scope jsonb;
    g uuid;
    rev uuid;
    matched uuid;
    admission_time timestamptz;
    prior public.domain_event_outbox%ROWTYPE;
BEGIN
    IF (p_org = {tenant} AND ev->>'event_id' IN ('threshold-1','threshold-2')
        AND ev->>'ticket_id' IN ('42','43') AND (ev->>'sla_minutes_remaining')::int BETWEEN 0 AND 60
        AND ev = jsonb_build_object('workflow_id',wf,'event_id',ev->>'event_id',
                  'ticket_id',ev->>'ticket_id','sla_minutes_remaining',(ev->>'sla_minutes_remaining')::int)
        AND p_body = jsonb_build_object('event',ev,'actor',p_expected->>'actor',
            'config_digest',p_expected->>'config_digest','claim_digest',p_expected->>'claim_digest',
            'play_run_id',(p_expected->>'run')::uuid)
        AND p_key=encode(sha256(convert_to('[' || to_jsonb(p_org)::text || ',' || to_jsonb(wf)::text
            || ',' || to_jsonb(ev->>'event_id')::text || ']', 'UTF8')),'hex')) IS NOT TRUE
        THEN RAISE SQLSTATE 'P7620'; END IF;

    SELECT webhook_config INTO STRICT cfg FROM public.workflow_defs
      WHERE org_id=p_org AND id=wf AND status='active' FOR SHARE;
    scope := cfg->'sla_rescue';
    g := (scope->>'objective_id')::uuid;
    rev := (scope->>'revision_id')::uuid;
    IF (cfg->>'configured_by'=p_body->>'actor' AND cfg->'enabled'='true'::jsonb
        AND scope=p_expected->'scope'
        AND encode(sha256(convert_to(cfg::text,'UTF8')),'hex')=p_expected->>'config_sql')
        IS NOT TRUE THEN RAISE SQLSTATE 'P7621'; END IF;

    SELECT id INTO STRICT matched FROM public.goals WHERE org_id=p_org AND id=g
      AND status='active' AND category='objective'
      AND success_metrics#>>'{contract,environmentId}'=scope->>'environment_id' FOR UPDATE;
    SELECT id INTO STRICT matched FROM public.goal_plans WHERE org_id=p_org AND id=rev AND goal_id=g
      AND estimated_impact->>'environmentId'=scope->>'environment_id'
      AND estimated_impact->>'revision'='1' AND NOT (estimated_impact ? 'targetConfirmation')
      AND (estimated_impact->'bindingDispatchable') IS DISTINCT FROM 'false'::jsonb
      AND encode(sha256(convert_to(proposed_steps::text,'UTF8')),'hex')=p_expected->>'steps' FOR SHARE;
    IF EXISTS (SELECT 1 FROM public.goal_plans WHERE org_id=p_org AND goal_id=g AND id<>rev)
       OR EXISTS (SELECT 1 FROM public.play_runs WHERE org_id=p_org AND metadata->>'objective_id'=g::text)
       THEN RAISE SQLSTATE 'P7622'; END IF;

    SELECT i.id INTO STRICT matched FROM public.play_installations i
      JOIN public.organization_members m ON m.org_id=i.org_id AND m.user_id=(cfg->>'configured_by')::uuid
      JOIN public.environments e ON e.org_id=i.org_id AND e.id=(scope->>'environment_id')::uuid
         AND e.name=i.environment_name AND e.is_active
      JOIN public.connectors c ON c.org_id=i.org_id AND c.id=(scope->>'connector_id')::uuid
         AND c.environment=e.name AND c.status='active' AND c.deleted_at IS NULL
         AND c.vendor=p_expected->>'vendor'
      JOIN public.fixture_source s ON s.connector=c.id AND s.ticket=ev->>'ticket_id'
         AND s.account=p_expected->>'account' AND s.state='open'
      JOIN public.workflow_active_versions v ON v.org_id=i.org_id AND v.environment=e.name
         AND v.workflow_id=wf AND v.active_version_id=(scope->>'version_id')::uuid
      JOIN public.workflow_versions r ON r.org_id=i.org_id AND r.id=v.active_version_id
         AND r.workflow_id=wf AND r.environment=e.name
         AND encode(sha256(convert_to(r.definition::text,'UTF8')),'hex')=p_expected->>'definition'
      WHERE i.org_id=p_org AND i.id=(scope->>'installation_id')::uuid AND i.play_key='sla-rescue'
        AND i.play_version=p_expected->>'version' AND (i.goal_id IS NULL OR i.goal_id=g)
        AND i.status='active' AND i.operating_mode='ACT WITH APPROVAL'
        AND e.name=scope->>'environment' AND m.role IN ('owner','admin') FOR SHARE;

    SELECT * INTO prior FROM public.domain_event_outbox WHERE org_id=p_org
        AND event_type='objective.sla_rescue_requested' AND idempotency_key=p_key FOR UPDATE;
    IF FOUND THEN
        IF prior.payload=p_body AND prior.aggregate_id=wf::text AND prior.status='pending'
           AND EXISTS (SELECT 1 FROM public.webhook_event_receipts WHERE org_id=p_org
               AND provider='webhook' AND event_id=receipt AND received_at=prior.created_at)
           AND EXISTS (SELECT 1 FROM intent_fixture.execution WHERE org=p_org AND goal=g
               AND workspace=(scope->>'environment_id')::uuid AND revision=rev
               AND actor=(cfg->>'configured_by')::uuid AND key_digest=p_key
               AND selected->>'event'=prior.event_id::text AND request_digest=p_body->>'claim_digest')
           THEN RETURN prior.event_id; END IF;
        RAISE SQLSTATE 'P7623';
    END IF;
    IF EXISTS (SELECT 1 FROM public.webhook_event_receipts WHERE org_id=p_org
               AND provider='webhook' AND event_id=receipt)
       THEN RAISE SQLSTATE 'P7624'; END IF;
    INSERT INTO public.domain_event_outbox(org_id,event_type,aggregate_type,aggregate_id,idempotency_key,payload)
      VALUES (p_org,'objective.sla_rescue_requested','workflow',wf::text,p_key,p_body)
      RETURNING event_id,created_at INTO matched,admission_time;
    INSERT INTO public.webhook_event_receipts(org_id,provider,event_id,received_at)
      VALUES(p_org,'webhook',receipt,admission_time);
    RETURN matched;
END $$;

-- A different token for each claim even when the scheduler reuses a worker.
-- This is a one-event fixture, not a replacement for the shared queue RPCs.
CREATE FUNCTION intent_fixture.pick(p_event uuid, p_worker text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
    r public.domain_event_outbox%ROWTYPE;
BEGIN
    IF coalesce(length(p_worker),0) NOT BETWEEN 1 AND 200 THEN RAISE SQLSTATE 'P7630'; END IF;
    UPDATE public.domain_event_outbox o SET status='processing', attempts=o.attempts+1,
      lease_owner=p_worker || ':' || gen_random_uuid()::text,
      lease_expires_at=clock_timestamp()+interval '30 seconds'
      WHERE o.event_id=p_event AND o.attempts<o.max_attempts AND (
        (o.status='pending' AND o.available_at<=clock_timestamp())
        OR (o.status='processing' AND o.lease_expires_at<=clock_timestamp()))
        AND EXISTS (SELECT 1 FROM intent_fixture.execution x WHERE x.org=o.org_id
          AND x.selected->>'event'=o.event_id::text AND x.key_digest=o.idempotency_key)
        AND EXISTS (SELECT 1 FROM public.webhook_event_receipts h WHERE h.org_id=o.org_id
          AND h.provider='webhook' AND h.event_id=(o.payload#>>'{event,event_id}') || ':' || o.aggregate_id
          AND h.received_at=o.created_at)
      RETURNING * INTO r;
    IF FOUND THEN RETURN to_jsonb(r); END IF;
    RETURN NULL;
END $$;

CREATE FUNCTION intent_fixture.settle(p_event uuid, p_token text, p_op text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
    r public.domain_event_outbox%ROWTYPE;
BEGIN
    SELECT * INTO r FROM public.domain_event_outbox WHERE event_id=p_event FOR UPDATE;
    IF NOT FOUND OR r.status<>'processing' OR r.lease_owner IS DISTINCT FROM p_token
       OR r.lease_expires_at<=clock_timestamp() THEN RETURN false; END IF;
    IF p_op='check' THEN RETURN true; END IF;
    IF p_op='complete' THEN
        IF NOT EXISTS (SELECT 1 FROM public.play_runs p WHERE p.org_id=r.org_id
           AND p.id=(r.payload->>'play_run_id')::uuid AND cardinality(p.workflow_run_ids)=1
           AND p.metadata->>'ticket_workflow_run_id'=p.workflow_run_ids[1]::text)
           THEN RETURN false; END IF;
        UPDATE public.domain_event_outbox SET status='delivered', delivered_at=clock_timestamp(),
          lease_owner=NULL, lease_expires_at=NULL, last_error=NULL,
          delivered_handlers=ARRAY['sla_rescue.reserve_v1'] WHERE event_id=p_event;
    ELSIF p_op IN ('fail','release') THEN
        UPDATE public.domain_event_outbox SET status='pending', lease_owner=NULL, lease_expires_at=NULL,
          available_at=clock_timestamp()+interval '1 minute',
          attempts=attempts-CASE WHEN p_op='release' THEN 1 ELSE 0 END,
          last_error=CASE WHEN p_op='fail' THEN 'SLA Rescue admission not confirmed' END
          WHERE event_id=p_event;
    ELSE RAISE SQLSTATE 'P7631'; END IF;
    RETURN true;
END $$;
GRANT SELECT(id,workflow_run_ids) ON public.play_runs TO qa_gate;
ALTER FUNCTION intent_fixture.admit(uuid,jsonb,text,jsonb) OWNER TO qa_gate;
ALTER FUNCTION intent_fixture.pick(uuid,text) OWNER TO qa_gate;
ALTER FUNCTION intent_fixture.settle(uuid,text,text) OWNER TO qa_gate;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA intent_fixture FROM PUBLIC;
GRANT EXECUTE ON FUNCTION intent_fixture.admit(uuid,jsonb,text,jsonb) TO qa_ingress;
GRANT EXECUTE ON FUNCTION intent_fixture.pick(uuid,text), intent_fixture.settle(uuid,text,text) TO qa_relay;
