-- Full-replay disposable test only. No role, grant or policy change.
-- Close new ticket intake completely while old producers are still present.
-- Preserve existing leased work. This is NOT a single-choice implementation.
CREATE SCHEMA legacy_probe;
CREATE FUNCTION legacy_probe.no_new_ticket() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
    RAISE SQLSTATE 'P7650' USING MESSAGE='Ticket transaction required';
END $$;
CREATE TRIGGER no_split_ticket BEFORE INSERT ON public.domain_event_outbox
FOR EACH ROW WHEN (NEW.event_type='objective.sla_rescue_requested')
EXECUTE FUNCTION legacy_probe.no_new_ticket();

-- TG_ARGV optionally supplies one simulated *denial* for a frozen revision
-- (or the entire Goal if its revision is uncertain). It never authorizes.
CREATE FUNCTION legacy_probe.before_reservation() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE
    m jsonb := NEW.metadata->'objective_execution';
    delivery public.domain_event_outbox%ROWTYPE;
    fingerprint text;
    expected text := current_setting('legacy_probe.expected_lease', true);
BEGIN
    IF NOT (NEW.metadata ?| ARRAY[
        'objective_id','objective_execution','ticket_workflow_run_id','plan_revision_id']) THEN
        RETURN NEW;
    END IF;
    IF current_user<>'service_role' OR (m->'version') IS DISTINCT FROM '1'::jsonb
       OR NEW.metadata->>'objective_id' IS NULL OR m->>'environment_id' IS NULL
       OR m->>'revision' IS NULL OR NEW.metadata->>'plan_revision_id' IS DISTINCT FROM m->>'revision'
       OR m ? 'mode' THEN RAISE SQLSTATE 'P7651'; END IF;
    IF TG_NARGS=3 AND NEW.org_id=TG_ARGV[0]::uuid
       AND (NEW.metadata->>'objective_id')::uuid=TG_ARGV[1]::uuid
       AND (TG_ARGV[2]='unknown' OR m->>'revision'=TG_ARGV[2])
       THEN RAISE SQLSTATE 'P7652'; END IF;

    IF NEW.trigger_type<>'webhook' THEN
        -- A bare pre-fence outbox event has no independently recoverable
        -- Goal revision column. Never guess its siblings from a run ID.
        IF NEW.metadata ? 'ticket_workflow_run_id' OR EXISTS (
            SELECT 1 FROM public.domain_event_outbox
             WHERE org_id=NEW.org_id AND event_type='objective.sla_rescue_requested'
               AND status<>'delivered')
           THEN RAISE SQLSTATE 'P7653'; END IF;
        RETURN NEW;
    END IF;

    -- Expected token alone is not authority. The original signed admission,
    -- ingress time, current DB lease, session and reservation must all agree.
    SELECT o.* INTO STRICT delivery FROM public.domain_event_outbox o
      JOIN public.webhook_event_receipts h ON h.org_id=o.org_id AND h.provider='webhook'
       AND h.event_id=(o.payload#>>'{event,event_id}') || ':' || o.aggregate_id
       AND h.received_at=o.created_at
      WHERE o.event_type='objective.sla_rescue_requested' AND o.org_id=NEW.org_id
        AND o.payload->>'play_run_id'=NEW.id::text
      FOR UPDATE OF o FOR SHARE OF h;
    -- v1 flat marker with ASCII UUIDs / digests, identical to the signed
    -- TicketTrigger.admission claim_digest.
    SELECT encode(sha256(convert_to('{' || string_agg(to_jsonb(key)::text || ':' || value::text,
           ',' ORDER BY key COLLATE "C") || '}', 'UTF8')),'hex') INTO fingerprint FROM jsonb_each(m);
    IF (delivery.status='processing' AND delivery.lease_owner=expected
        AND split_part(expected,':',1)='legacy-fixture'
        AND split_part(expected,':',2)=pg_backend_pid()::text
        AND split_part(expected,':',3)<>'' AND delivery.schema_version=1
        AND delivery.aggregate_type='workflow' AND delivery.payload->>'actor'=NEW.created_by::text
        AND delivery.payload#>>'{event,workflow_id}'=delivery.aggregate_id
        AND delivery.payload->>'claim_digest'=fingerprint
        AND NEW.play_key='sla-rescue' AND NEW.status='running'
        AND NEW.operating_mode='ACT WITH APPROVAL' AND cardinality(NEW.workflow_run_ids)=0
        AND NEW.metadata->>'ticket_workflow_run_id' IS NOT NULL)
        IS NOT TRUE THEN RAISE SQLSTATE 'P7654'; END IF;
    PERFORM 1 FROM public.play_installations i WHERE i.org_id=NEW.org_id
        AND i.id=NEW.installation_id AND i.play_key=NEW.play_key AND i.play_version=NEW.play_version
        AND i.operating_mode=NEW.operating_mode AND i.status='active' FOR SHARE;
    IF NOT FOUND OR (delivery.lease_expires_at>clock_timestamp()) IS NOT TRUE
       THEN RAISE SQLSTATE 'P7655'; END IF;
    RETURN NEW;
END $$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA legacy_probe FROM PUBLIC;
CREATE TRIGGER require_reservation_fence BEFORE INSERT ON public.play_runs
FOR EACH ROW EXECUTE FUNCTION legacy_probe.before_reservation();
