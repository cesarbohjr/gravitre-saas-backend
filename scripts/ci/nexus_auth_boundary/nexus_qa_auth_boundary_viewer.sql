-- Replacement tested on the disposable Auth service; not a managed migration.
-- The fixture row is installed through a private DB connection, not the API.
-- The Auth Admin API supplies the reserved UUID on INSERT. Email alone never grants access.
CREATE SCHEMA rehearsal_fixture;
REVOKE ALL ON SCHEMA rehearsal_fixture FROM PUBLIC;
CREATE TABLE rehearsal_fixture.viewer_reservation (
  user_id uuid PRIMARY KEY,
  email text UNIQUE NOT NULL CHECK (email = lower(email)),
  org_id uuid NOT NULL REFERENCES public.organizations,
  expires_at timestamptz NOT NULL
);
REVOKE ALL ON rehearsal_fixture.viewer_reservation FROM PUBLIC;
INSERT INTO rehearsal_fixture.viewer_reservation VALUES (
  '70327d4f-17f0-4ccf-a4d4-b0ba8ca6122e', 'reserved-reviewer@example.test',
  '00000000-0000-0000-0000-00000000002a', clock_timestamp() + interval '10 minutes'
);

-- Keep the original onboarding implementation intact for other accounts in this test.
ALTER FUNCTION public.handle_new_user() RENAME TO fixture_legacy_onboarding;
CREATE FUNCTION public.handle_new_user() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
DECLARE
  reservation rehearsal_fixture.viewer_reservation%ROWTYPE;
BEGIN
  SELECT * INTO reservation FROM rehearsal_fixture.viewer_reservation AS r
  WHERE r.email = lower(coalesce(NEW.email, '')) OR r.user_id = NEW.id
  LIMIT 1;
  IF NOT FOUND THEN
    RETURN NEW;  -- The legacy trigger handles unrelated signups.
  END IF;
  IF NEW.id IS DISTINCT FROM reservation.user_id
     OR lower(coalesce(NEW.email, '')) IS DISTINCT FROM reservation.email
     OR clock_timestamp() >= reservation.expires_at
     OR NOT EXISTS (
       SELECT 1 FROM public.organizations AS o
       WHERE o.id = reservation.org_id AND o.slug = 'qa-fixture'
         AND o.settings @> '{"synthetic_nexus_fixture":true}'::jsonb
     ) THEN
    RAISE EXCEPTION 'QA reviewer provisioning refused';
  END IF;
  INSERT INTO public.organization_members (org_id, user_id, role)
    VALUES (reservation.org_id, NEW.id, 'viewer');
  INSERT INTO public.users (org_id, auth_user_id, email, full_name, role, status)
    VALUES (reservation.org_id, NEW.id, NEW.email, 'Synthetic reviewer', 'viewer', 'active');
  RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION public.handle_new_user() FROM PUBLIC;
DROP TRIGGER on_auth_user_created ON auth.users;
CREATE TRIGGER a_fixture_reviewer AFTER INSERT ON auth.users
FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();
CREATE TRIGGER z_fixture_ordinary AFTER INSERT ON auth.users
FOR EACH ROW EXECUTE FUNCTION public.fixture_legacy_onboarding();
UPDATE public.organizations SET settings = '{"synthetic_nexus_fixture":true}'
WHERE id = '00000000-0000-0000-0000-00000000002a' AND slug = 'qa-fixture';
