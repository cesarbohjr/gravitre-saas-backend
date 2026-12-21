-- After the two baseline observations in the throwaway database only.
BEGIN;
SET LOCAL lock_timeout='3s';
DO $$ BEGIN
 IF current_database()<>'postgres' OR current_setting('server_version_num')::int/10000 <> 17
    OR inet_client_addr() IS NOT NULL OR (SELECT count(*) FROM supabase_migrations.schema_migrations)<>369
    OR to_regprocedure('public.fixture_hs_link()') IS NULL THEN RAISE SQLSTATE 'P7710'; END IF;
END $$;

-- Runs after fixture_hs_link when both triggers fire. A change away and
-- back never reinstates an old installation. Ordinary config edits do not
-- create an installation. Only the pending transition creates a fresh link.
CREATE FUNCTION public.qa_hs_mode_change() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 IF OLD.type='hubspot' AND OLD.hs_link IS NOT NULL AND
    (NEW.config->'auth_provider' IS DISTINCT FROM OLD.config->'auth_provider'
     OR NEW.config->'auth_type' IS DISTINCT FROM OLD.config->'auth_type'
     OR (OLD.status<>'pending_auth' AND (
           NEW.config->'oauth_provider' IS DISTINCT FROM OLD.config->'oauth_provider'
        OR NEW.config->'oauth_environment' IS DISTINCT FROM OLD.config->'oauth_environment'
        OR NEW.config->'hub_id' IS DISTINCT FROM OLD.config->'hub_id')))
    AND (NEW.status='pending_auth' AND NEW.hs_link IS DISTINCT FROM OLD.hs_link
             AND NEW.config->>'auth_type'='oauth' AND NOT (NEW.config ? 'auth_provider')) IS NOT TRUE
 THEN NEW.hs_link := NULL;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER qa_mode_change BEFORE UPDATE OF config ON public.connectors
 FOR EACH ROW EXECUTE FUNCTION public.qa_hs_mode_change();

-- A legacy DELETE identifies the connector, not the installation. It may
-- clear a retired slot, never a live or newly published pending one. Avoid
-- waiting for a connector lock while holding the secret row lock.
CREATE FUNCTION public.qa_hs_retired_only() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE c public.connectors;
BEGIN
 IF OLD.key_name IS DISTINCT FROM 'oauth_tokens' OR OLD.hs_generation IS NULL THEN RETURN OLD; END IF;
 SELECT * INTO c FROM public.connectors WHERE id=OLD.connector_id AND org_id=OLD.org_id FOR SHARE NOWAIT;
 IF NOT FOUND THEN RETURN NULL; END IF;
 IF (c.deleted_at IS NOT NULL OR c.status='disconnected') AND c.hs_link IS NULL THEN RETURN OLD; END IF;
 IF c.status='pending_auth' AND c.hs_link IS NOT NULL AND c.hs_link IS DISTINCT FROM OLD.hs_link
 THEN RETURN OLD; END IF;
 RETURN NULL;
END $$;
CREATE TRIGGER qa_retired_only BEFORE DELETE ON public.connector_secrets
 FOR EACH ROW EXECUTE FUNCTION public.qa_hs_retired_only();
REVOKE ALL ON FUNCTION public.qa_hs_mode_change(),public.qa_hs_retired_only()
 FROM PUBLIC,anon,authenticated,service_role;
COMMIT;
