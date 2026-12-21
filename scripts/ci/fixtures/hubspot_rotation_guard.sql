-- CI overlay only, after the complete local migration replay. No role or API grants.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL search_path=pg_catalog,public;
DO $$ BEGIN
  IF current_database() <> 'postgres' OR current_setting('server_version_num')::int/10000 <> 17
     OR (SELECT count(*) FROM supabase_migrations.schema_migrations) <> 369
     OR EXISTS (SELECT FROM public.connectors WHERE type='hubspot' OR vendor='hubspot')
  THEN RAISE EXCEPTION 'not an empty disposable replay'; END IF;
END $$;
ALTER TABLE public.connectors ADD COLUMN hs_link uuid, ADD COLUMN hs_failure uuid;
ALTER TABLE public.connector_secrets ADD COLUMN hs_generation uuid, ADD COLUMN hs_link uuid,
    ADD COLUMN hs_compare uuid;
CREATE FUNCTION public.fixture_hs_link() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
    IF NEW.hs_failure IS NOT NULL THEN
        IF TG_OP <> 'UPDATE' OR NEW.status <> 'error' OR NOT EXISTS (
            SELECT FROM public.connector_secrets WHERE connector_id=OLD.id AND org_id=OLD.org_id
             AND key_name='oauth_tokens' AND hs_generation=NEW.hs_failure AND hs_link=OLD.hs_link FOR SHARE
        ) THEN RETURN NULL; END IF;
        NEW.hs_failure := NULL;
    END IF;
    IF NEW.type='hubspot' AND coalesce(NEW.vendor,NEW.type)='hubspot'
       AND NEW.config->>'auth_provider' IS DISTINCT FROM 'managed'
       AND NEW.deleted_at IS NULL THEN
        IF NEW.status='pending_auth' THEN
            NEW.hs_link := gen_random_uuid();
        ELSIF TG_OP='UPDATE' AND NEW.status IN ('active','healthy','connected','syncing')
           AND NEW.org_id=OLD.org_id AND NEW.environment=OLD.environment
           AND OLD.type=NEW.type AND OLD.vendor IS NOT DISTINCT FROM NEW.vendor
           AND OLD.deleted_at IS NULL THEN
            NEW.hs_link := OLD.hs_link;
        ELSE NEW.hs_link := NULL;
        END IF;
    ELSE NEW.hs_link := NULL;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER fixture_hs_link BEFORE INSERT OR UPDATE OF status,deleted_at,org_id,environment,type,vendor,hs_link,hs_failure
    ON public.connectors FOR EACH ROW EXECUTE FUNCTION public.fixture_hs_link();

CREATE FUNCTION public.fixture_hs_replace() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE c public.connectors;
BEGIN
    IF TG_OP='UPDATE' AND (OLD.hs_generation IS NOT NULL OR OLD.key_name='oauth_tokens')
       AND (NEW.id,NEW.org_id,NEW.connector_id,NEW.key_name)
           IS DISTINCT FROM (OLD.id,OLD.org_id,OLD.connector_id,OLD.key_name)
       AND (OLD.hs_generation IS NOT NULL OR EXISTS (SELECT FROM public.connectors
             WHERE id=OLD.connector_id AND type='hubspot' AND config->>'auth_provider' IS DISTINCT FROM 'managed'))
    THEN RAISE SQLSTATE 'P7410'; END IF;
    IF NEW.key_name <> 'oauth_tokens' THEN RETURN NEW; END IF;
    SELECT * INTO c FROM public.connectors WHERE id=NEW.connector_id AND type='hubspot'
      AND config->>'auth_provider' IS DISTINCT FROM 'managed' FOR SHARE;
    IF NOT FOUND THEN
        IF TG_OP='UPDATE' AND OLD.hs_generation IS NOT NULL THEN RAISE SQLSTATE 'P7410'; END IF;
        RETURN NEW;
    END IF;
    IF c.org_id IS DISTINCT FROM NEW.org_id OR c.deleted_at IS NOT NULL
       OR coalesce(c.vendor,c.type)<>'hubspot' OR c.hs_link IS NULL OR NEW.hs_link IS DISTINCT FROM c.hs_link
    THEN RAISE SQLSTATE 'P7410'; END IF;
    IF TG_OP='INSERT' THEN
        IF c.status<>'pending_auth' OR NEW.hs_compare IS NOT NULL THEN RAISE SQLSTATE 'P7410'; END IF;
    ELSE
        IF OLD.hs_generation IS NULL OR NEW.hs_compare IS DISTINCT FROM OLD.hs_generation
           OR c.status NOT IN ('active','healthy','connected','syncing','pending_auth')
           OR (c.status <> 'pending_auth' AND OLD.hs_link IS DISTINCT FROM c.hs_link)
        THEN RAISE SQLSTATE 'P7410'; END IF;
    END IF;
    NEW.hs_generation := gen_random_uuid();
    NEW.hs_compare := NULL;
    RETURN NEW;
END $$;
CREATE TRIGGER fixture_hs_replace BEFORE INSERT OR UPDATE ON public.connector_secrets
    FOR EACH ROW EXECUTE FUNCTION public.fixture_hs_replace();
REVOKE ALL ON FUNCTION public.fixture_hs_replace(),public.fixture_hs_link() FROM PUBLIC,anon,authenticated,service_role;
NOTIFY pgrst, 'reload schema';
COMMIT;
