-- Disposable PostgreSQL only. No product migration, real credential or application role.
CREATE ROLE fixture_engine NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE fixture_issuer LOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE fixture_refresh LOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE fixture_consumer LOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE fixture_legacy LOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE fixture_runtime LOGIN NOINHERIT NOBYPASSRLS;
CREATE SCHEMA proof;
REVOKE ALL ON SCHEMA proof FROM PUBLIC;
GRANT USAGE ON SCHEMA proof TO fixture_engine, fixture_issuer, fixture_refresh, fixture_consumer, fixture_legacy;
CREATE SEQUENCE proof.serial;
GRANT USAGE ON SEQUENCE proof.serial TO fixture_engine;

-- Slot is an opaque reference to a fixture-only encrypted credential, never a token.
CREATE TABLE proof.fixture_installation (
    connector text PRIMARY KEY, org text NOT NULL, workspace text NOT NULL,
    revision int NOT NULL, generation bigint NOT NULL, portal int NOT NULL,
    app int NOT NULL, install text NOT NULL, granted text[] NOT NULL,
    slot int NOT NULL CHECK (slot IN (1,2)), enabled boolean NOT NULL,
    lock_only boolean CHECK (lock_only IS NULL)
);
CREATE TYPE proof.seal AS (
    org text, workspace text, connector text, revision int, actor text, goal text,
    plan text, deal text, action text, field_name text, field_digest text
);
-- Narrow fixture snapshot of the trusted saved plan and the actor's current membership.
CREATE TABLE proof.intent (
    id uuid PRIMARY KEY, scope proof.seal NOT NULL, member_role text NOT NULL,
    active boolean NOT NULL, portal int NOT NULL, app int NOT NULL, install text NOT NULL,
    epoch bigint NOT NULL, lock_only boolean CHECK (lock_only IS NULL)
);
CREATE TABLE proof.observation (
    nonce uuid PRIMARY KEY DEFAULT gen_random_uuid(), intent_id uuid NOT NULL,
    scope proof.seal NOT NULL, epoch bigint NOT NULL, generation bigint NOT NULL,
    issued timestamptz NOT NULL, expires timestamptz,
    consumed_by uuid, consumed_at timestamptz,
    CHECK (expires IS NULL OR (expires > issued AND expires <= issued + interval '30 seconds'))
);
CREATE UNIQUE INDEX one_use_per_intent ON proof.observation(intent_id) WHERE consumed_by IS NOT NULL;
CREATE UNIQUE INDEX one_use_per_key ON proof.observation(consumed_by) WHERE consumed_by IS NOT NULL;

-- The trigger is mandatory for old writers too. Only the CAS owner can preserve active status.
CREATE FUNCTION proof.advance() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF TG_TABLE_NAME = 'intent' THEN
        NEW.epoch := nextval('proof.serial');
    ELSE
        NEW.generation := nextval('proof.serial');
        IF session_user NOT IN ('fixture_refresh','postgres') THEN NEW.enabled := false; END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER always_reissue BEFORE INSERT OR UPDATE ON proof.fixture_installation
FOR EACH ROW EXECUTE FUNCTION proof.advance();
CREATE TRIGGER scope_changed BEFORE INSERT OR UPDATE ON proof.intent
FOR EACH ROW EXECUTE FUNCTION proof.advance();

-- One existing credential row. Compare under lock before publishing a refresh.
CREATE FUNCTION proof.rotate(p_org text, p_workspace text, p_connector text, prior bigint, replacement int)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE result bigint;
BEGIN
    UPDATE proof.fixture_installation SET slot=replacement
    WHERE connector=p_connector AND org=p_org AND workspace=p_workspace AND enabled
      AND generation=prior AND slot<>replacement RETURNING generation INTO result;
    RETURN result;
END $$;

-- Lock order for all phases: installation, canonical intent, observation.
CREATE FUNCTION proof.check_grant(
    phase text, target uuid, supplied proof.seal, expected_generation bigint,
    challenge uuid, scopes text[], lifetime_ms int, remaining_ms int, replay_key uuid
) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    c proof.fixture_installation;
    p proof.intent;
    g proof.observation;
    received timestamptz := clock_timestamp();
    checked timestamptz;
    deadline timestamptz;
    result uuid;
BEGIN
    IF NOT (supplied IS NOT NULL)
       OR supplied.action IS DISTINCT FROM 'hubspot.deals.update'
       OR supplied.field_name IS DISTINCT FROM 'hs_next_step'
       OR supplied.field_digest !~ '^[0-9a-f]{64}$'
    THEN RETURN NULL; END IF;
    SELECT * INTO c FROM proof.fixture_installation
      WHERE connector=supplied.connector AND org=supplied.org AND workspace=supplied.workspace
        AND revision=supplied.revision AND enabled AND generation=expected_generation FOR SHARE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    SELECT * INTO p FROM proof.intent WHERE id=target AND active
        AND portal=c.portal AND app=c.app AND install=c.install
        AND member_role IN ('owner','admin') AND scope=supplied FOR UPDATE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    IF phase='begin' THEN
        INSERT INTO proof.observation(intent_id,scope,epoch,generation,issued)
          VALUES(target,supplied,p.epoch,c.generation,clock_timestamp()) RETURNING nonce INTO result;
        RETURN result;
    END IF;
    SELECT * INTO g FROM proof.observation WHERE nonce=challenge AND intent_id=target
        AND scope=supplied AND epoch=p.epoch AND generation=c.generation FOR UPDATE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    checked := clock_timestamp();
    IF checked < received OR received < g.issued THEN RETURN NULL; END IF;
    IF phase='publish' THEN
        IF g.expires IS NOT NULL OR scopes IS DISTINCT FROM c.granted
          OR NOT (scopes @> ARRAY['crm.objects.deals.read','crm.objects.deals.write'])
          OR lifetime_ms IS NULL OR lifetime_ms<=0 OR remaining_ms IS NULL
          OR remaining_ms<=0 OR remaining_ms>lifetime_ms THEN RETURN NULL; END IF;
        deadline := least(g.issued + interval '30 seconds',
                          g.issued + lifetime_ms * interval '1 millisecond',
                          received + remaining_ms * interval '1 millisecond');
        IF deadline<=checked THEN RETURN NULL; END IF;
        UPDATE proof.observation SET expires=deadline WHERE nonce=challenge;
        RETURN challenge;
    END IF;
    IF phase IS DISTINCT FROM 'consume' OR replay_key IS NULL OR g.expires IS NULL
       OR g.expires<=checked THEN RETURN NULL; END IF;
    IF g.consumed_by IS NOT NULL THEN
        IF g.consumed_by=replay_key THEN RETURN challenge; END IF;
        RETURN NULL;
    END IF;
    IF EXISTS (SELECT 1 FROM proof.observation WHERE consumed_by=replay_key
               OR (intent_id=target AND consumed_by IS NOT NULL)) THEN RETURN NULL; END IF;
    UPDATE proof.observation SET consumed_by=replay_key, consumed_at=checked WHERE nonce=challenge;
    RETURN challenge;
END $$;

CREATE FUNCTION proof.start_check(uuid,proof.seal,bigint) RETURNS uuid
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT proof.check_grant('begin',$1,$2,$3,NULL,NULL,NULL,NULL,NULL)
$$;
CREATE FUNCTION proof.publish(uuid,proof.seal,bigint,uuid,text[],int,int) RETURNS uuid
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT proof.check_grant('publish',$1,$2,$3,$4,$5,$6,$7,NULL)
$$;
CREATE FUNCTION proof.consume(uuid,proof.seal,bigint,uuid,uuid) RETURNS uuid
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT proof.check_grant('consume',$1,$2,$3,$4,NULL,NULL,NULL,$5)
$$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA proof FROM PUBLIC;
GRANT CREATE ON SCHEMA proof TO fixture_engine;
ALTER FUNCTION proof.check_grant OWNER TO fixture_engine;
ALTER FUNCTION proof.advance OWNER TO fixture_engine;
ALTER FUNCTION proof.start_check OWNER TO fixture_engine;
ALTER FUNCTION proof.publish OWNER TO fixture_engine;
ALTER FUNCTION proof.consume OWNER TO fixture_engine;
ALTER FUNCTION proof.rotate OWNER TO fixture_engine;
REVOKE CREATE ON SCHEMA proof FROM fixture_engine;
GRANT EXECUTE ON FUNCTION proof.start_check, proof.publish TO fixture_issuer;
GRANT EXECUTE ON FUNCTION proof.consume TO fixture_consumer;
GRANT EXECUTE ON FUNCTION proof.rotate TO fixture_refresh;

ALTER TABLE proof.fixture_installation ENABLE ROW LEVEL SECURITY;
ALTER TABLE proof.intent ENABLE ROW LEVEL SECURITY;
ALTER TABLE proof.observation ENABLE ROW LEVEL SECURITY;
ALTER TABLE proof.fixture_installation FORCE ROW LEVEL SECURITY;
ALTER TABLE proof.intent FORCE ROW LEVEL SECURITY;
ALTER TABLE proof.observation FORCE ROW LEVEL SECURITY;
CREATE POLICY engine_inst ON proof.fixture_installation TO fixture_engine USING (true) WITH CHECK (true);
CREATE POLICY engine_scope ON proof.intent TO fixture_engine USING (true) WITH CHECK (true);
CREATE POLICY engine_observed ON proof.observation TO fixture_engine USING (true) WITH CHECK (true);
GRANT SELECT, UPDATE(slot) ON proof.fixture_installation TO fixture_engine;
GRANT SELECT, UPDATE(lock_only) ON proof.intent TO fixture_engine;
GRANT SELECT, INSERT, UPDATE(expires,consumed_by,consumed_at) ON proof.observation TO fixture_engine;

-- The reviewed probe requires FOR SHARE. No issuer DML policy allows a row change.
CREATE POLICY observe_read ON proof.fixture_installation FOR SELECT TO fixture_issuer
    USING (org='org-a' AND workspace='test' AND enabled);
CREATE POLICY observe_lock ON proof.fixture_installation FOR UPDATE TO fixture_issuer
    USING (org='org-a' AND workspace='test' AND enabled) WITH CHECK (false);
GRANT SELECT, UPDATE(lock_only) ON proof.fixture_installation TO fixture_issuer;
-- Stand-in for the old slot replacement, with no generation argument or access to proof records.
CREATE POLICY legacy_read ON proof.fixture_installation FOR SELECT TO fixture_legacy USING (true);
CREATE POLICY legacy_update ON proof.fixture_installation FOR UPDATE TO fixture_legacy
    USING (true) WITH CHECK (true);
GRANT SELECT(connector), UPDATE(slot) ON proof.fixture_installation TO fixture_legacy;
