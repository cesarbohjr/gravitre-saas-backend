-- Teammates' email addresses are no longer readable straight from the database.
--
-- Why: the owner's rule is that everyone in a workspace sees teammates' names, roles and titles, and an email address
-- goes only to its owner and to people who manage invitations. The backend applies that rule, but the row policies on
-- the tables below also let any signed-in member read them with their own sign-in token, emails included.
--
-- What: signed-in and anonymous callers keep the same rows and lose the columns that hold emails:
--   users         email and external_id (an identity provider often uses the email as the id)
--   audit_logs    actor and details
--   audit_events  metadata
--   connectors    config, webhook_url and api_key_encrypted (config can name the teammate who connected the account)
-- The lists below say what stays readable, so a column added later stays hidden until someone adds it here.
-- The backend (service role) is unaffected. The web app reads only the columns listed.
--
-- Two stored values that everyone may read also lose emails: a saved view's author name (organizations.settings), and
-- a person's display name when an identity provider sent the address as the name. "ana@example.com" becomes "ana".
-- A trigger keeps display names that way.
--
-- No row, policy or write grant changes. Safe to run again.
-- Order: deploy the web app from the same commit first. Older versions read users.email and connectors.config.
-- Rollback: GRANT SELECT ON public.users, public.audit_logs, public.audit_events, public.connectors TO anon, authenticated;
--   DROP TRIGGER users_name_is_not_an_address ON public.users; DROP FUNCTION public.users_name_is_not_an_address();
--   The rewritten names are not restored; each person's address is still in users.email.
-- NOT APPLIED to any managed database; apply only through the migration
-- governance runbook with owner approval.

DO $$
DECLARE
  item record;
  readable text;
BEGIN
  FOR item IN
    SELECT * FROM (VALUES
      ('users', ARRAY['id', 'org_id', 'auth_user_id', 'full_name', 'avatar_url', 'job_title', 'department', 'role',
                      'status', 'is_active', 'provisioned_via', 'created_at', 'updated_at']),
      ('audit_logs', ARRAY['id', 'org_id', 'action', 'actor_id', 'resource_type', 'resource_id', 'severity', 'created_at']),
      ('connectors', ARRAY['id', 'org_id', 'name', 'vendor', 'type', 'description', 'category', 'auth_type', 'status',
                           'environment', 'health', 'last_sync', 'last_sync_at', 'data_flow_rate', 'requests_today',
                           'latency', 'used_by_workflows', 'triggered_by_agents', 'records_synced', 'sync_frequency',
                           'docs_url', 'phi_capable', 'created_by', 'created_at', 'updated_at', 'deleted_at']),
      ('audit_events', ARRAY['id', 'org_id', 'action', 'actor_id', 'resource_type', 'resource_id', 'created_at'])
    ) AS t(name, columns)
  LOOP
    CONTINUE WHEN to_regclass('public.' || item.name) IS NULL;
    SELECT string_agg(quote_ident(c.column_name), ', ') INTO readable
      FROM information_schema.columns c
     WHERE c.table_schema = 'public' AND c.table_name = item.name AND c.column_name = ANY (item.columns);
    EXECUTE format('REVOKE SELECT ON public.%I FROM PUBLIC, anon, authenticated', item.name);
    EXECUTE format('GRANT SELECT (%s) ON public.%I TO anon, authenticated', readable, item.name);
  END LOOP;
END;
$$;

CREATE OR REPLACE FUNCTION public.users_name_is_not_an_address()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
  NEW.full_name := regexp_replace(NEW.full_name, '([^\s@<>()]+)@[^\s@<>()]+\.[^\s@<>()]+', '\1', 'g');
  RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.users_name_is_not_an_address() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS users_name_is_not_an_address ON public.users;
CREATE TRIGGER users_name_is_not_an_address
  BEFORE INSERT OR UPDATE OF full_name ON public.users
  FOR EACH ROW WHEN (NEW.full_name LIKE '%@%') EXECUTE FUNCTION public.users_name_is_not_an_address();
UPDATE public.users SET full_name = full_name WHERE full_name LIKE '%@%';

UPDATE public.organizations o
   SET settings = jsonb_set(o.settings, '{intelligenceReports,views}', (
         SELECT jsonb_agg(CASE WHEN v ->> 'savedByName' LIKE '%@%' THEN v || '{"savedByName": null}' ELSE v END ORDER BY n)
           FROM jsonb_array_elements(o.settings #> '{intelligenceReports,views}') WITH ORDINALITY AS t(v, n)))
 WHERE jsonb_path_exists(o.settings, '$.intelligenceReports.views[*].savedByName ? (@ like_regex "@")');
