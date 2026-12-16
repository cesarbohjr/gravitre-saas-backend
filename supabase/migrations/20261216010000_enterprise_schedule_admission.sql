-- Schedule run admission is performed inside the existing run insert transaction.
-- No new execution path. A rejected insert has no run and the poller retains its window.
CREATE OR REPLACE FUNCTION public.enforce_scheduled_workflow_admission()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    cfg jsonb;
    cap numeric;
    scheduled public.workflow_schedules%ROWTYPE;
    fire_at timestamptz;
    window_key text;
    deps jsonb;
    dep text;
BEGIN
    IF NEW.trigger_type IS DISTINCT FROM 'schedule' THEN RETURN NEW; END IF;
    -- One lock covers all environments and workflow ids for this tenant. No
    -- process-local count can race the insertion of a second scheduled run.
    SELECT settings->'enterprise'->'workflowScheduling' INTO cfg
      FROM public.organizations WHERE id = NEW.org_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'scheduled organization unavailable'; END IF;
    SELECT * INTO scheduled FROM public.workflow_schedules
      WHERE id=NEW.schedule_id AND org_id=NEW.org_id AND environment=NEW.environment
        AND workflow_id=NEW.workflow_id FOR UPDATE;
    IF NOT FOUND OR NOT scheduled.enabled OR scheduled.next_run_at IS NULL THEN
        RAISE EXCEPTION 'schedule is disabled or unavailable';
    END IF;
    IF scheduled.created_by IS NOT NULL AND NEW.triggered_by IS DISTINCT FROM scheduled.created_by THEN
        RAISE EXCEPTION 'schedule actor changed';
    END IF;
    window_key := NEW.parameters->>'schedule_window';
    IF window_key IS NULL OR split_part(window_key, ':', 1) IS DISTINCT FROM NEW.schedule_id::text THEN
        RAISE EXCEPTION 'schedule window identity missing';
    END IF;
    fire_at := substring(window_key from length(NEW.schedule_id::text)+2)::timestamptz;
    IF fire_at IS DISTINCT FROM scheduled.next_run_at OR fire_at > now() THEN
        RAISE EXCEPTION 'schedule window changed or not due';
    END IF;
    -- Historical receipts (including those created before deterministic IDs)
    -- are also authoritative; timestamp comparison tolerates ISO offsets.
    IF EXISTS (SELECT 1 FROM public.workflow_runs r
      WHERE r.org_id=NEW.org_id AND r.schedule_id=NEW.schedule_id AND r.environment=NEW.environment
        AND r.trigger_type='schedule' AND r.parameters->>'schedule_window' IN (window_key,replace(window_key,'+00:00','Z'))) THEN
        RAISE unique_violation USING MESSAGE='schedule window already accepted';
    END IF;
    IF cfg IS NULL THEN RETURN NEW; END IF;
    IF jsonb_typeof(cfg) <> 'object' THEN RAISE EXCEPTION 'invalid workflow scheduling policy'; END IF;
    -- Optional explicit same-window dependencies. Completion is workflow
    -- completion, not a claim of independently verified business outcome.
    IF cfg->'sameWindowDependencies' IS NOT NULL THEN
        IF jsonb_typeof(cfg->'sameWindowDependencies') <> 'object' THEN
            RAISE EXCEPTION 'invalid schedule dependency policy';
        END IF;
        deps := cfg->'sameWindowDependencies'->(NEW.schedule_id::text);
        IF deps IS NOT NULL THEN
            IF jsonb_typeof(deps) <> 'array' OR jsonb_array_length(deps)>50 THEN
                RAISE EXCEPTION 'invalid schedule dependency list';
            END IF;
            FOR dep IN SELECT jsonb_array_elements_text(deps) LOOP
                IF dep IS NULL OR dep=NEW.schedule_id::text OR NOT EXISTS (
                    SELECT 1 FROM public.workflow_schedules d WHERE d.id::text=dep
                    AND d.org_id=NEW.org_id AND d.environment=NEW.environment
                ) THEN RAISE EXCEPTION 'invalid schedule dependency scope'; END IF;
                IF NOT EXISTS (SELECT 1 FROM public.workflow_runs r WHERE r.org_id=NEW.org_id
                    AND r.environment=NEW.environment AND r.schedule_id::text=dep AND r.trigger_type='schedule'
                    AND r.run_type='execute' AND r.status='completed'
                    AND r.parameters->>'schedule_window'=dep||':'||substring(window_key from length(NEW.schedule_id::text)+2)) THEN
                    RAISE EXCEPTION 'schedule dependency incomplete';
                END IF;
            END LOOP;
        END IF;
    END IF;
    IF cfg->'maxActiveScheduledRuns' IS NULL THEN RETURN NEW; END IF;
    IF jsonb_typeof(cfg->'maxActiveScheduledRuns') <> 'number' THEN
        RAISE EXCEPTION 'invalid scheduled capacity';
    END IF;
    cap := (cfg->>'maxActiveScheduledRuns')::numeric;
    IF cap < 0 OR cap <> trunc(cap) OR cap > 2147483647 THEN RAISE EXCEPTION 'invalid scheduled capacity'; END IF;
    IF (SELECT count(*) FROM public.workflow_runs r WHERE r.org_id=NEW.org_id
        AND r.trigger_type='schedule' AND r.run_type='execute'
        AND r.status IN ('running','verifying','pending_approval','awaiting_approval','paused')) >= cap THEN
        RAISE EXCEPTION 'scheduled capacity exhausted' USING ERRCODE='P0001';
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS enforce_scheduled_workflow_admission ON public.workflow_runs;
CREATE TRIGGER enforce_scheduled_workflow_admission BEFORE INSERT ON public.workflow_runs
FOR EACH ROW WHEN (NEW.trigger_type = 'schedule') EXECUTE FUNCTION public.enforce_scheduled_workflow_admission();
REVOKE ALL ON FUNCTION public.enforce_scheduled_workflow_admission() FROM PUBLIC;

-- Service-side preflight: configured tenants must not silently bypass database
-- admission if the migration is absent or the trigger has been disabled.
CREATE OR REPLACE FUNCTION public.enterprise_schedule_admission_ready()
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=public,pg_temp AS $$
 SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_trigger t
 WHERE t.tgrelid='public.workflow_runs'::regclass AND t.tgname='enforce_scheduled_workflow_admission'
 AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal);
$$;
REVOKE ALL ON FUNCTION public.enterprise_schedule_admission_ready() FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.enterprise_schedule_admission_ready() TO service_role;
