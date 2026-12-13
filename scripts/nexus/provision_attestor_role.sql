-- Nexus attestor role mapping. Separately authorized; not part of the migration chain.
--
-- Precondition: 20261210004000_observed_pending_step_registration.sql is applied
-- (it creates gravitre_model_attestor NOLOGIN NOINHERIT with USAGE on public and
-- EXECUTE on attest_nexus_moderated_model_call only, and deliberately maps no member).
--
-- This script lets PostgREST's authenticator switch into the role when it sees a JWT
-- whose role claim is gravitre_model_attestor. It grants no object privileges.
-- Run audit_attestor_grants.sql before and after; every row must read ok = true.
-- Apply to a managed project only with explicit human approval.

BEGIN;
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gravitre_model_attestor') THEN
    RAISE EXCEPTION 'gravitre_model_attestor missing: apply 20261210004000 first';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticator') THEN
    RAISE EXCEPTION 'authenticator role missing: not a PostgREST database';
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gravitre_model_attestor'
             AND (rolcanlogin OR rolinherit OR rolsuper OR rolcreaterole OR rolcreatedb
                  OR rolreplication OR rolbypassrls)) THEN
    RAISE EXCEPTION 'gravitre_model_attestor attributes widened: stop and audit';
  END IF;
END
$$;
GRANT gravitre_model_attestor TO authenticator;
COMMIT;
