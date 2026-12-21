-- Disposable only, after the full migration replay and rotation overlay.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='4s';
DO $$ BEGIN
 IF session_user <> 'supabase_admin' OR inet_client_addr() IS NOT NULL
    OR current_database()<>'postgres' OR current_setting('server_version_num')::int/10000 <> 17
    OR (SELECT count(*) FROM supabase_migrations.schema_migrations) <> 369
    OR EXISTS (SELECT FROM public.connectors WHERE type='hubspot')
 THEN RAISE SQLSTATE 'P7700'; END IF;
END $$;
CREATE ROLE qa_hs_publish LOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE qa_hs_read LOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE qa_hs_guard NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE SCHEMA qa_hs;
REVOKE ALL ON SCHEMA qa_hs FROM PUBLIC,anon,authenticated,service_role;
GRANT USAGE ON SCHEMA qa_hs TO qa_hs_publish,qa_hs_read,qa_hs_guard;
CREATE TABLE qa_hs.marker(
 selection text PRIMARY KEY CHECK(selection ~ '^[0-9a-f]{64}$'),
 org uuid NOT NULL, actor uuid NOT NULL, env uuid NOT NULL, goal uuid NOT NULL, parent uuid NOT NULL,
 connector uuid NOT NULL, revision timestamptz NOT NULL, link uuid NOT NULL, slot uuid NOT NULL,
 generation uuid NOT NULL, observed text NOT NULL, field_digest text NOT NULL,
 portal text NOT NULL CHECK(portal='23501'), record text NOT NULL CHECK(record='9001000'),
 issued timestamptz NOT NULL DEFAULT clock_timestamp(), expires timestamptz NOT NULL,
 used uuid UNIQUE, CHECK(expires>issued AND expires<=issued+interval '30 seconds')
);
ALTER TABLE qa_hs.marker ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON qa_hs.marker FROM PUBLIC,anon,authenticated,service_role;
GRANT INSERT(selection,org,actor,env,goal,parent,connector,revision,link,slot,generation,observed,
             field_digest,portal,record,expires) ON qa_hs.marker TO qa_hs_publish;
GRANT SELECT ON qa_hs.marker TO qa_hs_read,qa_hs_guard;
GRANT UPDATE(used) ON qa_hs.marker TO qa_hs_guard;
CREATE POLICY issue ON qa_hs.marker FOR INSERT TO qa_hs_publish WITH CHECK (used IS NULL);
CREATE POLICY inspect ON qa_hs.marker FOR SELECT TO qa_hs_read,qa_hs_guard USING(true);
CREATE POLICY spend ON qa_hs.marker FOR UPDATE TO qa_hs_guard USING(used IS NULL) WITH CHECK (used IS NOT NULL);
-- This trigger cannot act as the application, inspect credentials, or mint authority.
GRANT CREATE ON SCHEMA qa_hs TO qa_hs_guard;
SET LOCAL ROLE qa_hs_guard;
CREATE FUNCTION qa_hs.consume() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
 info jsonb := NEW.estimated_impact;
 b jsonb := info->'capabilityInputBinding';
 proof jsonb := info->'qaSnapshot';
 until_at timestamptz;
BEGIN
 IF proof IS NULL THEN RETURN NEW; END IF;
 IF current_user<>'qa_hs_guard' OR TG_TABLE_SCHEMA<>'public' OR TG_TABLE_NAME<>'goal_plans'
    OR info->'bindingDispatchable' IS DISTINCT FROM 'false'::jsonb
    OR b->>'action' IS DISTINCT FROM 'hubspot.deals.update'
    OR b->>'read_action' IS DISTINCT FROM 'hubspot.deals.get'
    OR b#>>'{scope,play_key}' IS DISTINCT FROM 'pipeline-progression'
    OR b#>>'{scope,environment_name}' IS DISTINCT FROM 'staging'
    OR b#>>'{scope,org_id}' IS DISTINCT FROM NEW.org_id::text
    OR b#>>'{scope,objective_id}' IS DISTINCT FROM NEW.goal_id::text
    OR b#>>'{scope,revision_id}' IS DISTINCT FROM info->>'bindingParentId'
    OR jsonb_typeof(b#>'{arguments,properties,hs_next_step}') IS DISTINCT FROM 'string'
    OR b#>>'{arguments,properties,hs_next_step}' !~ '[^[:space:]]'
    OR b->'arguments' IS DISTINCT FROM jsonb_build_object('connector_id',b->>'connector_id',
       'deal_id',b->>'record_id','properties',jsonb_build_object('hs_next_step',b#>>'{arguments,properties,hs_next_step}'))
 THEN RAISE SQLSTATE 'P7701'; END IF;
 SELECT expires INTO until_at FROM qa_hs.marker WHERE selection=info->>'bindingSelection' AND used IS NULL FOR UPDATE;
 IF NOT FOUND OR until_at<=clock_timestamp() THEN RAISE SQLSTATE 'P7702'; END IF;
 UPDATE qa_hs.marker SET used=NEW.id WHERE selection=info->>'bindingSelection'
    AND used IS NULL AND expires>clock_timestamp() AND org=NEW.org_id AND goal=NEW.goal_id
    AND parent::text=info->>'bindingParentId' AND actor::text=b#>>'{scope,actor_id}'
    AND env::text=b#>>'{scope,environment_id}' AND connector::text=b->>'connector_id'
    AND revision=(b->>'connector_revision')::timestamptz AND observed=b->>'observed_digest'
    AND portal=proof->>'portal' AND record=b->>'record_id'
    AND link::text=proof->>'link' AND slot::text=proof->>'slot' AND generation::text=proof->>'generation'
    AND field_digest=encode(sha256(convert_to(b#>>'{arguments,properties,hs_next_step}','UTF8')),'hex');
 IF NOT FOUND THEN RAISE SQLSTATE 'P7703'; END IF;
 NEW.estimated_impact := info || jsonb_build_object('qaUntil',until_at);
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION qa_hs.consume() FROM PUBLIC,anon,authenticated,service_role;
RESET ROLE;
REVOKE CREATE ON SCHEMA qa_hs FROM qa_hs_guard;
CREATE TRIGGER qa_consume BEFORE INSERT ON public.goal_plans FOR EACH ROW
 EXECUTE FUNCTION qa_hs.consume();
-- Alter only this database's definition. Preserve INVOKER, signature, owner and ACL.
DO $do$
DECLARE
 fn regprocedure := 'public.confirm_objective_governed_write_binding(uuid,uuid,uuid,text,uuid,uuid,uuid,text,jsonb)'::regprocedure;
 src text := pg_get_functiondef(fn);
BEGIN
 IF (SELECT prosecdef FROM pg_proc WHERE oid=fn) OR position('revision_id uuid;' in src)=0 OR
    position('OR connector.config->>''auth_provider'' IS DISTINCT FROM ''managed''' in src)=0 OR
    position('IF plan.id<>p_expected THEN RETURN' in src)=0 OR position('plan.estimated_impact || jsonb_build_object' in src)=0
 THEN RAISE SQLSTATE 'P7704'; END IF;
 src := replace(src,'revision_id uuid;', 'revision_id uuid; snapshot jsonb;');
 src := replace(src,'OR connector.config->>''auth_provider'' IS DISTINCT FROM ''managed''','');
 src := replace(src,'IF plan.id<>p_expected THEN RETURN', $native$
 IF connector.config->>'auth_provider' IS DISTINCT FROM 'managed' THEN
    IF current_user<>'service_role' OR session_user<>'authenticator'
       OR connector.type IS DISTINCT FROM 'hubspot' OR connector.hs_link IS NULL
       OR connector.config->>'auth_type' IS DISTINCT FROM 'oauth'
       OR connector.config->>'oauth_provider' IS DISTINCT FROM 'hubspot'
       OR connector.config->>'oauth_environment' IS DISTINCT FROM p_env_name
       OR connector.config->>'auth_provider' IS NOT NULL
       OR binding->>'action' IS DISTINCT FROM 'hubspot.deals.update'
    THEN RETURN NULL; END IF;
    SELECT jsonb_build_object('link',s.hs_link,'slot',s.id,'generation',s.hs_generation,
                              'portal',connector.config->>'hub_id') INTO snapshot
    FROM public.connector_secrets s WHERE s.connector_id=p_connector AND s.org_id=p_org
     AND s.key_name='oauth_tokens' AND s.hs_link=connector.hs_link AND s.hs_generation IS NOT NULL FOR SHARE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    IF plan.id<>p_expected AND (plan.estimated_impact->'qaSnapshot' IS DISTINCT FROM snapshot
       OR (plan.estimated_impact->>'qaUntil')::timestamptz>clock_timestamp() IS NOT TRUE)
    THEN RETURN NULL; END IF;
 ELSIF plan.estimated_impact ? 'qaSnapshot' THEN RETURN NULL;
 END IF;
 IF plan.id<>p_expected THEN RETURN$native$);
 src := replace(src,'plan.estimated_impact || jsonb_build_object',
    '(plan.estimated_impact - ''qaUntil'' - ''qaSnapshot'') || (CASE WHEN snapshot IS NULL THEN ''{}''::jsonb ELSE jsonb_build_object(''qaSnapshot'',snapshot) END) || jsonb_build_object');
 EXECUTE src;
END $do$;
DO $$ BEGIN
 IF has_schema_privilege('service_role','qa_hs','USAGE') OR
    has_table_privilege('service_role','qa_hs.marker','INSERT,UPDATE,DELETE,SELECT') OR
    has_column_privilege('qa_hs_publish','qa_hs.marker','used','INSERT,UPDATE') OR
    has_table_privilege('qa_hs_guard','qa_hs.marker','INSERT') OR
    has_table_privilege('qa_hs_guard','public.connector_secrets','SELECT') OR
    EXISTS(SELECT FROM pg_roles WHERE rolname LIKE 'qa_hs_%' AND (rolsuper OR rolbypassrls))
 THEN RAISE SQLSTATE 'P7705'; END IF;
END $$;
COMMIT;
