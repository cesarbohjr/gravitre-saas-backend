-- Test fixture only. Installed AFTER exact replay, in the disposable runner.
-- No product migration or route. This exercises exclusion, not caller authority.
CREATE SCHEMA intent_fixture;
CREATE TABLE intent_fixture.execution (
    org uuid NOT NULL, workspace uuid NOT NULL, goal uuid NOT NULL, revision uuid NOT NULL,
    actor uuid NOT NULL, key_digest text NOT NULL, request_digest text NOT NULL,
    mode text NOT NULL CHECK (mode IN ('bulk','single')),
    selected jsonb NOT NULL,
    PRIMARY KEY (org, workspace, goal, revision),
    UNIQUE (org, workspace, goal, actor, key_digest)
);

CREATE FUNCTION intent_fixture.elect() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    m jsonb := NEW.metadata->'objective_execution';
    g uuid;
    w uuid;
    rev uuid;
    chosen jsonb := '{}'::jsonb;
    kind text;
    accepted boolean;
BEGIN
    IF m IS NULL AND NOT (NEW.metadata ? 'objective_id') THEN
        RETURN NEW;
    END IF;
    IF current_setting('role') <> 'service_role'
       OR (m->'version') IS DISTINCT FROM '1'::jsonb
       OR jsonb_typeof(m->'index') IS DISTINCT FROM 'number'
       OR (m->>'index') !~ '^(0|[1-9][0-9]*)$'
       OR coalesce(m->>'request_digest','') !~ '^[0-9a-f]{64}$'
       OR coalesce(m->>'key_digest','') !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION SQLSTATE 'P7601' USING MESSAGE='Invalid execution intent';
    END IF;
    g := (NEW.metadata->>'objective_id')::uuid;
    w := (m->>'environment_id')::uuid;
    rev := (m->>'revision')::uuid;
    kind := CASE WHEN m ? 'mode' THEN m->>'mode' ELSE 'bulk' END;
    IF kind IS NULL OR kind NOT IN ('bulk','single')
       OR NEW.metadata->>'plan_revision_id' IS DISTINCT FROM rev::text THEN
        RAISE EXCEPTION SQLSTATE 'P7601' USING MESSAGE='Unrecognized mode or revision';
    END IF;
    IF kind = 'single' THEN
        chosen := jsonb_build_object('id',NEW.id,'index',m->'index','play',NEW.play_key,
            'install',NEW.installation_id,'version',NEW.play_version,'operating_mode',NEW.operating_mode,
            'trigger',NEW.trigger_type,'decision',NEW.metadata->>'decision_id');
        -- A row committed before the trigger was installed cannot be taken
        -- over by a new single request, even when it uses a different slot.
        IF EXISTS (SELECT 1 FROM public.play_runs r WHERE r.org_id=NEW.org_id
                   AND r.metadata->>'objective_id'=g::text
                   AND r.metadata#>>'{objective_execution,environment_id}'=w::text
                   AND r.metadata#>>'{objective_execution,revision}'=rev::text
                   AND r.metadata#>>'{objective_execution,mode}' IS DISTINCT FROM 'single') THEN
            RAISE EXCEPTION SQLSTATE 'P7601' USING MESSAGE='Existing bulk reservation';
        END IF;
    END IF;

    -- The primary key, not a snapshot read, serializes concurrent elections.
    -- Bulk siblings share actor, key and canonical vector digest. Single also
    -- binds the original step. A failed insert rolls back its election.
    INSERT INTO intent_fixture.execution AS e
        (org,workspace,goal,revision,actor,key_digest,request_digest,mode,selected)
    VALUES (NEW.org_id,w,g,rev,NEW.created_by,m->>'key_digest',m->>'request_digest',kind,chosen)
    ON CONFLICT (org,workspace,goal,revision) DO UPDATE SET mode=e.mode
        WHERE (e.actor,e.key_digest,e.request_digest,e.mode,e.selected)
            = (excluded.actor,excluded.key_digest,excluded.request_digest,excluded.mode,excluded.selected)
    RETURNING true INTO accepted;
    IF accepted IS DISTINCT FROM true THEN
        RAISE EXCEPTION SQLSTATE 'P7601' USING MESSAGE='Conflicting execution intent';
    END IF;
    RETURN NEW;
END;
$;
CREATE TRIGGER admit_objective_fixture BEFORE INSERT ON public.play_runs
FOR EACH ROW EXECUTE FUNCTION intent_fixture.elect();
