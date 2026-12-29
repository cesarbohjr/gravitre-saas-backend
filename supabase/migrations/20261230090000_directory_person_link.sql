-- Who a company directory's entry stands for, once the directory renames them (M3-05).
--
-- A directory entry is matched to the person who signed up by email. When the directory changes that email the match is
-- lost, and turning the person off later removes nobody. The rename now saves which sign-in the old email belonged to.
-- users.auth_user_id can't hold it: that is unique, and the profile the person signed up with already has it.
--
-- Apply before the backend that writes it. Expand-only: older code ignores it. To undo: restore the function below from
-- 20261013040000, then drop the column.
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS directory_auth_user_id uuid REFERENCES auth.users(id) ON DELETE SET NULL;
COMMENT ON COLUMN public.users.directory_auth_user_id IS
  'On a company directory entry: the sign-in it stood for when the directory changed its email.';
-- Deleting a sign-in looks for entries that name it.
CREATE INDEX IF NOT EXISTS idx_users_directory_auth_user_id ON public.users (directory_auth_user_id)
  WHERE directory_auth_user_id IS NOT NULL;

-- An admin of the workspace edits these rows directly. The link decides whose access a later removal ends, so it is ours
-- to write. The only change to this function is directory_auth_user_id in the first list.
CREATE OR REPLACE FUNCTION public.users_member_write_contract()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  cols text[];
  bad text[];
  is_admin boolean;
  is_self boolean;
BEGIN
  IF current_user NOT IN ('anon', 'authenticated') THEN
    RETURN COALESCE(NEW, OLD);
  END IF;
  IF TG_OP = 'DELETE' THEN
    IF public.caller_org_role(OLD.org_id) NOT IN ('owner', 'admin') THEN
      RAISE EXCEPTION 'Only an org owner or admin can remove team members' USING ERRCODE = '42501';
    END IF;
    RETURN OLD;
  END IF;
  cols := array_remove(public.changed_columns(to_jsonb(OLD), to_jsonb(NEW)), 'updated_at');
  IF cardinality(cols) = 0 THEN
    RETURN NEW;
  END IF;
  bad := ARRAY(
    SELECT c FROM unnest(cols) c
     WHERE c IN ('id', 'org_id', 'auth_user_id', 'directory_auth_user_id', 'email', 'external_id', 'provisioned_via', 'created_at')
  );
  IF cardinality(bad) > 0 THEN
    RAISE EXCEPTION 'These user fields are managed by Gravitre: %', array_to_string(bad, ', ') USING ERRCODE = '42501';
  END IF;
  is_admin := public.caller_org_role(NEW.org_id) IN ('owner', 'admin');
  is_self := OLD.auth_user_id IS NOT NULL AND OLD.auth_user_id = auth.uid();
  IF is_admin THEN
    RETURN NEW;
  END IF;
  IF NOT is_self THEN
    RAISE EXCEPTION 'Only an org owner or admin can edit another team member' USING ERRCODE = '42501';
  END IF;
  bad := ARRAY(
    SELECT c FROM unnest(cols) c WHERE c NOT IN ('full_name', 'avatar_url', 'job_title', 'department')
  );
  IF cardinality(bad) > 0 THEN
    RAISE EXCEPTION 'Only an org owner or admin can change: %', array_to_string(bad, ', ') USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END;
$$;
