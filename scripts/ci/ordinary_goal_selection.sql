-- Disposable development qualification only. No grants or definer privileges.
-- The ordinary reservation itself is the election. All prior writers which
-- omit the new column are bulk. Do not install the column without the fence.
BEGIN;
ALTER TABLE public.play_runs ADD COLUMN selected_goal_revision uuid;
CREATE UNIQUE INDEX ordinary_goal_start_key ON public.play_runs (
    org_id,created_by,(metadata->>'objective_id'),
    (metadata#>>'{objective_execution,environment_id}'),
    (metadata#>>'{objective_execution,key_digest}')
) WHERE selected_goal_revision IS NOT NULL
    OR (metadata#>>'{objective_execution,index}'='0' AND metadata#>>'{objective_execution,version}'='1');

CREATE FUNCTION public.guard_ordinary_goal_start() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
DECLARE
    m jsonb := NEW.metadata->'objective_execution';
    g text := NEW.metadata->>'objective_id';
    r text := m->>'revision';
    w text := m->>'environment_id';
    chosen boolean := NEW.selected_goal_revision IS NOT NULL;
BEGIN
    IF g IS NULL AND NOT chosen THEN RETURN NEW; END IF;
    IF chosen IS DISTINCT FROM coalesce(m->>'mode'='single',false)
       OR current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE check_violation USING MESSAGE='Goal selection conflict';
    END IF;
    -- Separate statement after the wait observes the other committed insert.
    PERFORM 1 FROM public.goals WHERE id::text=g AND org_id=NEW.org_id FOR UPDATE;
    IF chosen THEN
        IF NOT FOUND OR NEW.selected_goal_revision::text IS DISTINCT FROM r
           OR NEW.metadata->>'plan_revision_id' IS DISTINCT FROM r
           OR NEW.metadata->>'decision_id' IS NULL OR m ? 'intervention_slot'
           OR NEW.trigger_type IS DISTINCT FROM 'manual'
           OR NEW.operating_mode IS DISTINCT FROM 'ACT WITH APPROVAL' THEN
            RAISE check_violation USING MESSAGE='Goal selection conflict';
        END IF;
        PERFORM 1 FROM public.goals o
          JOIN public.goal_plans p ON p.org_id=o.org_id AND p.goal_id=o.id
          JOIN public.environments e ON e.org_id=o.org_id AND e.id::text=w AND e.is_active
          JOIN public.organization_members a ON a.org_id=o.org_id AND a.user_id=NEW.created_by
          JOIN public.play_installations i ON i.org_id=o.org_id AND i.goal_id=o.id
          WHERE o.org_id=NEW.org_id AND o.id::text=g AND o.status IN ('active','draft')
            AND o.success_metrics#>>'{contract,environmentId}'=w
            AND o.success_metrics->>'continuation' IS NULL AND o.success_metrics->>'promotion' IS NULL
            AND o.success_metrics#>>'{contract,targetConfirmation}' IS NULL
            AND a.role IN ('owner','admin','member')
            AND p.id::text=r AND p.estimated_impact->>'environmentId'=w
            AND NOT EXISTS (SELECT FROM public.goal_plans q WHERE q.goal_id=o.id AND q.org_id=o.org_id
                AND q.id<>p.id AND (q.estimated_impact->>'revision')::int >= (p.estimated_impact->>'revision')::int)
            AND i.id=NEW.installation_id AND i.play_key=NEW.play_key AND i.status='active'
            AND i.environment_name=e.name AND i.play_version=NEW.play_version AND i.operating_mode=NEW.operating_mode
            AND EXISTS (SELECT FROM jsonb_array_elements(p.proposed_steps) s
                WHERE s->>'playKey'=i.play_key AND s->>'status'='ready'
                AND s->>'measurementEligibility'='receipt_required' AND s->>'movesPrimary'='true')
          FOR SHARE OF p,e,a,i;
        IF NOT FOUND THEN RAISE check_violation USING MESSAGE='Goal selection conflict'; END IF;
    END IF;
    IF EXISTS (SELECT FROM public.play_runs prior_run
        WHERE prior_run.org_id=NEW.org_id AND prior_run.metadata->>'objective_id'=g
          AND (chosen OR prior_run.selected_goal_revision IS NOT NULL)
          AND (r IS NULL OR prior_run.metadata#>>'{objective_execution,revision}' IS NULL
               OR prior_run.metadata#>>'{objective_execution,revision}'=r)) THEN
        RAISE check_violation USING MESSAGE='Goal selection conflict';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ordinary_goal_start BEFORE INSERT ON public.play_runs
FOR EACH ROW EXECUTE FUNCTION public.guard_ordinary_goal_start();
COMMIT;
