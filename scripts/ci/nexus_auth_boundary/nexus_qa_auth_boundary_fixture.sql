-- Disposable CI fixture only; never apply to an installed project.
CREATE TABLE public.organizations (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text, slug text, status text, settings jsonb);
CREATE TABLE public.organization_members (org_id uuid REFERENCES public.organizations,user_id uuid REFERENCES auth.users,role text,PRIMARY KEY(org_id,user_id));
CREATE TABLE public.users (org_id uuid REFERENCES public.organizations,auth_user_id uuid UNIQUE REFERENCES auth.users,email text,full_name text,role text,status text,updated_at timestamptz);
CREATE TABLE public.org_billing (org_id uuid PRIMARY KEY REFERENCES public.organizations,plan_code text,billing_status text,current_period_end timestamptz,cancel_at_period_end boolean);
CREATE TABLE public.environments (org_id uuid REFERENCES public.organizations,name text,is_active boolean);

CREATE OR REPLACE FUNCTION public.handle_new_user()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
DECLARE
  v_org_id uuid;
  v_org_name text;
  v_slug text;
  v_email text;
  v_full_name text;
  v_trial_end timestamptz;
BEGIN
  IF EXISTS (
    SELECT 1 FROM public.organization_members om WHERE om.user_id = NEW.id
  ) THEN
    RETURN NEW;
  END IF;

  v_email := COALESCE(NEW.email, '');
  v_full_name := COALESCE(
    NEW.raw_user_meta_data->>'full_name',
    NEW.raw_user_meta_data->>'name',
    split_part(v_email, '@', 1),
    'User'
  );
  -- Only a server-authorized acceptance provisioning may select this path.
  -- The browser's editable user metadata never controls membership.
  IF NEW.raw_app_meta_data ? 'gravitre_qa_reviewer' THEN
    IF NEW.raw_app_meta_data->'gravitre_qa_reviewer' IS DISTINCT FROM 'true'::jsonb
       OR lower(v_email) <> 'legacy-reviewer@example.test'
       OR NOT EXISTS (SELECT 1 FROM public.organizations o WHERE o.id = '00000000-0000-0000-0000-00000000002a'::uuid)
    THEN
      RAISE EXCEPTION 'QA reviewer provisioning refused';
    END IF;
    INSERT INTO public.organization_members (org_id, user_id, role)
      VALUES ('00000000-0000-0000-0000-00000000002a'::uuid, NEW.id, 'viewer');
    INSERT INTO public.users (org_id, auth_user_id, email, full_name, role, status)
      VALUES ('00000000-0000-0000-0000-00000000002a'::uuid, NEW.id, v_email, v_full_name, 'viewer', 'active');
    RETURN NEW;
  END IF;

  v_org_name := COALESCE(
    NULLIF(trim(NEW.raw_user_meta_data->>'company_name'), ''),
    v_full_name || '''s Workspace',
    'My Workspace'
  );
  v_slug := lower(regexp_replace(v_org_name, '[^a-zA-Z0-9]+', '-', 'g'));
  v_slug := trim(both '-' from v_slug);
  IF v_slug = '' OR v_slug IS NULL THEN
    v_slug := 'workspace';
  END IF;
  v_slug := v_slug || '-' || substr(replace(NEW.id::text, '-', ''), 1, 8);
  v_trial_end := now() + interval '7 days';

  INSERT INTO public.organizations (name, slug, status, settings)
  VALUES (
    v_org_name,
    v_slug,
    'active',
    jsonb_build_object(
      'onboarding', jsonb_build_object(
        'seeded', false,
        'checklist_dismissed', false,
        'completed_steps', '[]'::jsonb
      ),
      'billing', jsonb_build_object(
        'trial_started_at', now(),
        'trial_ends_at', v_trial_end
      )
    )
  )
  RETURNING id INTO v_org_id;

  INSERT INTO public.organization_members (org_id, user_id, role)
  VALUES (v_org_id, NEW.id, 'owner');

  INSERT INTO public.users (org_id, auth_user_id, email, full_name, role, status)
  VALUES (v_org_id, NEW.id, v_email, v_full_name, 'owner', 'active')
  ON CONFLICT (auth_user_id) DO UPDATE SET
    org_id = EXCLUDED.org_id,
    email = EXCLUDED.email,
    full_name = COALESCE(public.users.full_name, EXCLUDED.full_name),
    role = 'owner',
    updated_at = now();

  INSERT INTO public.org_billing (
    org_id,
    plan_code,
    billing_status,
    current_period_end,
    cancel_at_period_end
  ) VALUES (
    v_org_id,
    'node',
    'trialing',
    v_trial_end,
    false
  )
  ON CONFLICT (org_id) DO UPDATE SET
    plan_code = COALESCE(public.org_billing.plan_code, 'node'),
    billing_status = CASE
      WHEN public.org_billing.billing_status IN ('active', 'trialing') THEN public.org_billing.billing_status
      ELSE 'trialing'
    END,
    current_period_end = COALESCE(public.org_billing.current_period_end, EXCLUDED.current_period_end),
    cancel_at_period_end = COALESCE(public.org_billing.cancel_at_period_end, false);

  INSERT INTO public.environments (org_id, name, is_active)
  VALUES (v_org_id, 'production', true)
  ON CONFLICT DO NOTHING;

  RETURN NEW;
END;
$function$;



CREATE TRIGGER on_auth_user_created AFTER INSERT ON auth.users FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();
INSERT INTO public.organizations(id,name,slug,status) VALUES ('00000000-0000-0000-0000-00000000002a','Synthetic fixture','qa-fixture','active');
