-- Installed only on the signed CRM fixture's disposable database.
-- No client mode field. Only the test adapter stages a single reservation,
-- in the inserting transaction. Unmodified writers elect bulk on insert.
CREATE TABLE fixture_intent(
    org uuid, workspace uuid, goal uuid, revision uuid, actor uuid NOT NULL,
    key_hash text NOT NULL, vector text NOT NULL, selected uuid, writer xid8 NOT NULL,
    PRIMARY KEY(org,workspace,goal,revision),
    UNIQUE(org,workspace,goal,actor,key_hash)
);

CREATE FUNCTION fixture_admit() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    m jsonb := NEW.metadata->'objective_execution';
    g uuid := (NEW.metadata->>'objective_id')::uuid;
    w uuid := (m->>'environment_id')::uuid;
    r uuid := (m->>'revision')::uuid;
    won fixture_intent;
BEGIN
    IF m IS NULL AND g IS NULL THEN RETURN NEW; END IF;
    IF m IS NULL OR g IS NULL OR m ? 'mode' OR m ? 'intervention_slot'
       OR NEW.metadata->>'plan_revision_id' IS DISTINCT FROM r::text THEN
        RAISE EXCEPTION SQLSTATE 'P7601' USING MESSAGE='Invalid ordinary start';
    END IF;

    -- Serialize with the canonical Goal, recheck the unchanged fixture revision
    -- and installation, reject ambiguous state rather than inferring a winner.
    PERFORM 1 FROM goals o JOIN goal_plans p ON p.goal_id=o.id AND p.org_id=o.org_id
      JOIN environments e ON e.id=w AND e.org_id=o.org_id
      JOIN organization_members a ON a.org_id=o.org_id AND a.user_id=NEW.created_by
      JOIN play_installations i ON i.org_id=o.org_id AND i.goal_id=o.id
      WHERE o.id=g AND o.org_id=NEW.org_id AND o.status IN ('active','draft')
        AND o.success_metrics#>>'{contract,environmentId}'=w::text
        AND p.id=r AND p.estimated_impact->>'environmentId'=w::text
        AND NOT EXISTS (SELECT 1 FROM goal_plans other WHERE other.goal_id=g AND other.id<>r)
        AND a.role IN ('admin','owner') AND e.is_active AND i.environment_name=e.name
        AND i.id=NEW.installation_id AND i.play_key=NEW.play_key AND i.status='active'
        AND i.play_version=NEW.play_version AND i.operating_mode=NEW.operating_mode
        AND EXISTS (SELECT FROM jsonb_array_elements(p.proposed_steps) s WHERE s->>'playKey'=i.play_key)
      FOR UPDATE OF o FOR SHARE OF p,e,a,i;
    IF NOT FOUND THEN
        RAISE EXCEPTION SQLSTATE 'P7601' USING MESSAGE='Stale ordinary scope';
    END IF;

    INSERT INTO fixture_intent AS q VALUES
        (NEW.org_id,w,g,r,NEW.created_by,m->>'key_digest',m->>'request_digest',NULL,pg_current_xact_id())
      ON CONFLICT(org,workspace,goal,revision) DO UPDATE SET vector=q.vector
      WHERE (q.actor,q.key_hash,q.vector)=(excluded.actor,excluded.key_hash,excluded.vector)
        AND (q.selected IS NULL OR (q.selected=NEW.id AND q.writer=pg_current_xact_id()))
      RETURNING * INTO won;
    IF NOT FOUND THEN
        RAISE EXCEPTION SQLSTATE 'P7601' USING MESSAGE='Conflicting ordinary start';
    END IF;
    IF won.selected IS NOT NULL THEN
        -- A legacy first-slot read must reject the stored single marker even
        -- with an identical key. Nothing in the HTTP body can set this field.
        NEW.metadata := jsonb_set(NEW.metadata,'{objective_execution,mode}','"single"');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER fixture_ordinary BEFORE INSERT ON play_runs
    FOR EACH ROW EXECUTE FUNCTION fixture_admit();
