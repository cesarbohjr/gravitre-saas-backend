-- Disposable full-ledger test only. The operation always rolls back the
-- workflow insert, so a partial pending workflow can never be published.
CREATE ROLE qa_insert NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS;
CREATE ROLE qa_caller NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS;
CREATE ROLE qa_sla_harness LOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB;
GRANT qa_caller TO qa_sla_harness WITH INHERIT FALSE, SET TRUE;
CREATE SCHEMA qa_step AUTHORIZATION qa_insert;
REVOKE ALL ON SCHEMA qa_step FROM PUBLIC,anon,authenticated,service_role;
GRANT USAGE ON SCHEMA qa_step TO qa_caller;
GRANT USAGE ON SCHEMA public TO qa_insert;

-- Only the captured signed ticket is subject to this test. Intake and other
-- workflow inserts are untouched. Authorize by effective role, not a setting.
CREATE FUNCTION qa_step.enforce() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
    IF current_user <> 'qa_insert' THEN
        RAISE SQLSTATE 'P7670' USING MESSAGE='Scoped ticket operation required';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER aaa_qa_ticket BEFORE INSERT ON public.workflow_runs
FOR EACH ROW WHEN (NEW.org_id={org} AND
    (NEW.id={run} OR NEW.parameters#>>'{play,run_id}'={play}
     OR (NEW.workflow_id={workflow} AND NEW.parameters ? '_core_ticket_creation')))
EXECUTE FUNCTION qa_step.enforce();

-- UPDATE on one column is required for row locking. The procedure does
-- not perform any UPDATE. Existing roles receive no additional privilege.
GRANT SELECT(id,org_id,status,event_id,event_type,aggregate_id,payload,lease_owner,
    lease_expires_at,attempts,created_at), UPDATE(id) ON public.domain_event_outbox TO qa_insert;
GRANT SELECT(org_id,provider,event_id,received_at), UPDATE(received_at)
    ON public.webhook_event_receipts TO qa_insert;
GRANT SELECT(id,org_id,status,play_key,play_version,created_by,installation_id,metadata,
    trigger_type,workflow_run_ids), UPDATE(id) ON public.play_runs TO qa_insert;
GRANT SELECT(id,org_id,status,play_key,play_version,operating_mode,environment_name),
    UPDATE(id) ON public.play_installations TO qa_insert;
GRANT SELECT(org_id,user_id,role), UPDATE(user_id) ON public.organization_members TO qa_insert;
CREATE POLICY qa_member ON public.organization_members TO qa_insert
    USING (org_id={org} AND user_id={actor}::uuid);
GRANT SELECT(id,org_id,name,is_active), UPDATE(id) ON public.environments TO qa_insert;
GRANT INSERT(id,org_id,workflow_id,workflow_version_id,environment,environment_id,run_type,status,
    approval_status,triggered_by,trigger_type,parameters,definition_snapshot,run_hash,required_approvals,
    approver_roles), SELECT(id,org_id,status,parameters) ON public.workflow_runs TO qa_insert;
CREATE POLICY qa_event ON public.domain_event_outbox TO qa_insert
    USING (org_id={org} AND event_type='objective.sla_rescue_requested');
CREATE POLICY qa_receipt ON public.webhook_event_receipts TO qa_insert
    USING (org_id={org} AND provider='webhook');
CREATE POLICY qa_play ON public.play_runs TO qa_insert USING (org_id={org} AND id={play}::uuid);
CREATE POLICY qa_install ON public.play_installations TO qa_insert USING (org_id={org} AND id={install}::uuid);
CREATE POLICY qa_env ON public.environments TO qa_insert USING (org_id={org} AND id={env}::uuid);
CREATE POLICY qa_workflow ON public.workflow_runs TO qa_insert USING (org_id={org} AND id={run}::uuid)
    WITH CHECK (org_id={org} AND id={run}::uuid AND status='pending_approval');

-- The two digests are fixture pins derived from the authenticated preflight,
-- never a caller-supplied indication of authority. No generic JSON writer.
SET LOCAL ROLE qa_insert;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
CREATE FUNCTION qa_step.trial(p_event uuid,p_owner text,p_generation int,p_snapshot jsonb)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
    w public.workflow_runs%ROWTYPE;
    stamped timestamptz;
    until_time timestamptz;
    inserted uuid;
BEGIN
    IF session_user <> 'qa_sla_harness' OR current_user <> 'qa_insert'
       OR EXISTS (SELECT 1 FROM unnest(ARRAY['domain_event_outbox','webhook_event_receipts',
           'play_runs','play_installations','organization_members','environments','workflow_runs']) AS t(n)
           WHERE NOT row_security_active(('public.'||n)::regclass))
       THEN RAISE SQLSTATE 'P7678'; END IF;
    IF encode(sha256(convert_to(p_snapshot::text,'UTF8')),'hex') IS DISTINCT FROM {snapshot_digest}
       THEN RAISE SQLSTATE 'P7671'; END IF;
    w := jsonb_populate_record(NULL::public.workflow_runs,p_snapshot);
    SELECT e.created_at,e.lease_expires_at INTO stamped,until_time
      FROM public.domain_event_outbox e
     WHERE e.org_id=w.org_id AND e.event_id=p_event AND e.status='processing'
       AND e.event_type='objective.sla_rescue_requested' AND e.aggregate_id=w.workflow_id::text
       AND e.lease_owner=p_owner AND e.attempts=p_generation
       AND encode(sha256(convert_to(e.payload::text,'UTF8')),'hex')={payload_digest}
       AND e.payload->>'play_run_id'={play} AND e.payload->>'actor'=w.triggered_by::text
     FOR UPDATE;
    IF NOT FOUND OR (until_time>clock_timestamp()) IS NOT TRUE THEN RAISE SQLSTATE 'P7672'; END IF;
    PERFORM 1 FROM public.webhook_event_receipts
      WHERE org_id=w.org_id AND provider='webhook' AND event_id={ingress}
        AND received_at=stamped FOR SHARE;
    IF NOT FOUND THEN RAISE SQLSTATE 'P7673'; END IF;
    PERFORM 1 FROM public.organization_members
      WHERE org_id=w.org_id AND user_id=w.triggered_by AND role IN ('admin','owner') FOR SHARE;
    IF NOT FOUND THEN RAISE SQLSTATE 'P7677'; END IF;
    PERFORM 1 FROM public.play_runs p JOIN public.play_installations i
        ON i.id=p.installation_id AND i.org_id=p.org_id
      WHERE p.org_id=w.org_id AND p.id={play}::uuid AND p.created_by=w.triggered_by
        AND p.play_key='sla-rescue' AND p.trigger_type='webhook' AND p.status='running'
        AND cardinality(p.workflow_run_ids)=0 AND p.metadata->>'ticket_workflow_run_id'=w.id::text
        AND p.metadata->>'objective_id'=w.parameters#>>'{play,objective_id}'
        AND p.metadata->>'plan_revision_id'=w.parameters#>>'{play,plan_revision_id}'
        AND p.metadata->>'decision_id'=w.parameters#>>'{play,decision_id}'
        AND p.metadata#>>'{objective_execution,environment_id}'=w.environment_id::text
        AND w.parameters#>>'{play,run_id}'=p.id::text
        AND i.status='active' AND i.operating_mode='ACT WITH APPROVAL'
        AND i.environment_name=w.environment AND i.play_version=p.play_version AND i.play_key=p.play_key
      FOR UPDATE OF p FOR SHARE OF i;
    IF NOT FOUND THEN RAISE SQLSTATE 'P7674'; END IF;
    IF (w.id={run} AND w.trigger_type='webhook' AND w.status='pending_approval'
        AND w.approval_status='pending_approval' AND w.required_approvals>0
        AND until_time>clock_timestamp()) IS NOT TRUE THEN RAISE SQLSTATE 'P7675'; END IF;
    INSERT INTO public.workflow_runs(id,org_id,workflow_id,workflow_version_id,environment,environment_id,
        run_type,status,approval_status,triggered_by,trigger_type,parameters,definition_snapshot,run_hash,
        required_approvals,approver_roles)
    VALUES (w.id,w.org_id,w.workflow_id,w.workflow_version_id,w.environment,w.environment_id,w.run_type,
        w.status,w.approval_status,w.triggered_by,w.trigger_type,w.parameters,w.definition_snapshot,w.run_hash,
        w.required_approvals,w.approver_roles)
    RETURNING id INTO inserted;
    IF inserted IS DISTINCT FROM w.id THEN RAISE SQLSTATE 'P7676'; END IF;
    PERFORM 1 FROM public.workflow_runs WHERE org_id=w.org_id AND id=w.id AND status='pending_approval'
       AND parameters=w.parameters;
    IF NOT FOUND OR until_time<=clock_timestamp() THEN RAISE SQLSTATE 'P7676'; END IF;
    RAISE SQLSTATE 'P7679' USING MESSAGE='Exact insert observed, force rollback before publication';
END $$;
RESET ROLE;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA qa_step FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION qa_step.trial(uuid,text,int,jsonb) TO qa_caller;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname IN ('qa_insert','qa_caller','qa_sla_harness')
               AND (rolsuper OR rolbypassrls OR rolinherit OR rolcreaterole OR rolcreatedb OR rolreplication
                    OR rolcanlogin IS DISTINCT FROM (rolname='qa_sla_harness')))
       OR EXISTS (SELECT 1 FROM pg_auth_members m
                  JOIN pg_roles r ON r.oid=m.member JOIN pg_roles g ON g.oid=m.roleid
                  WHERE (r.rolname IN ('qa_insert','qa_caller','qa_sla_harness')
                     OR g.rolname IN ('qa_insert','qa_caller','qa_sla_harness'))
                    AND NOT (r.rolname='qa_sla_harness' AND g.rolname='qa_caller' AND m.set_option
                         AND NOT m.admin_option AND NOT m.inherit_option))
       OR EXISTS (SELECT 1 FROM pg_proc p CROSS JOIN LATERAL
           aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
           WHERE p.pronamespace='qa_step'::regnamespace AND a.grantee<>p.proowner
           AND NOT (p.proname='trial' AND a.grantee='qa_caller'::regrole AND NOT a.is_grantable))
       THEN RAISE SQLSTATE 'P7680'; END IF;
END $$;
