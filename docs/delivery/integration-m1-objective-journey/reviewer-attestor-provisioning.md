# Runbook: provisioning the Nexus goal-reviewer attestor (human or managed only)

**Status:** none of these steps is approved for any managed environment. The reviewer stays off (`not_configured`) in the hosted M1 profile. Each step is a managed change for its owner and needs explicit human approval. Agents must not run steps 1–5 against a managed database.

## What the reviewer needs before it can be enabled

1. **The role.** `gravitre_model_attestor` exists with exactly its migration grants: `USAGE` on schema `public` and `EXECUTE` on `public.attest_nexus_moderated_model_call(uuid,uuid,uuid,uuid,text,text,text,text)`. It must be `NOLOGIN`, with no `BYPASSRLS` and no table grants.
2. **Authenticator membership.** Run `GRANT gravitre_model_attestor TO authenticator;`. Without it, PostgREST cannot assume the role. The reviewer's install probe then refuses with `attestor_role_not_assumable` and the reviewer stays off.
3. **The attestor key.** A JWT whose `role` claim is exactly `gravitre_model_attestor`, signed with the project's JWT secret, stored as the secret `NEXUS_ATTESTOR_SUPABASE_KEY`. It must never be the service-role or anon key.
4. **The policy version.** Set `NEXUS_GOAL_REVIEW_POLICY_VERSION` to the scoped-learner policy version.
5. **The scoped-learner state migration.** `read_nexus_scoped_llm_state` has no migration on `development` yet. It must exist, and be reviewed, before multi-option reviews can run.
6. **The switch.** Set `NEXUS_GOAL_REVIEWER_ENABLED=true`. Do this last, then restart the service.

## Required read-only audit (record it with the managed-grant approval)

The install probe checks for privileges broader than one table, and only at startup. It does not prove least privilege. A human runs this audit, read-only, against the target database. Run it after provisioning, and again after **any** grant change to the role. Restart the service afterwards, because the probe runs only at install.

```sql
-- Role attributes: expect rolcanlogin = f, rolbypassrls = f, rolsuper = f
SELECT rolname, rolcanlogin, rolinherit, rolbypassrls, rolsuper
FROM pg_roles WHERE rolname = 'gravitre_model_attestor';

-- Membership: expect authenticator to be a member; expect the role itself to be a member of nothing
SELECT pg_has_role('authenticator', 'gravitre_model_attestor', 'MEMBER') AS authenticator_member;
SELECT r.rolname AS member_of
FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid JOIN pg_roles u ON u.oid = m.member
WHERE u.rolname = 'gravitre_model_attestor';

-- Schema usage: expect exactly public
SELECT nspname FROM pg_namespace
WHERE has_schema_privilege('gravitre_model_attestor', oid, 'USAGE')
  AND nspname NOT LIKE 'pg_%' AND nspname <> 'information_schema';

-- Functions it may execute BEYOND the PUBLIC baseline: expect exactly attest_nexus_moderated_model_call
SELECT p.oid::regprocedure
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND has_function_privilege('gravitre_model_attestor', p.oid, 'EXECUTE')
  AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
                  WHERE a.grantee = 0 AND a.privilege_type = 'EXECUTE');

-- Table grants: expect none
SELECT table_schema, table_name, privilege_type
FROM information_schema.role_table_grants WHERE grantee = 'gravitre_model_attestor';

-- PUBLIC baseline: record this count and list (see below)
SELECT count(*) AS public_executable_functions
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
              WHERE a.grantee = 0 AND a.privilege_type = 'EXECUTE');
```

### The PUBLIC baseline

Like every role, `gravitre_model_attestor` inherits `EXECUTE` on every function in `public` that is executable by `PUBLIC`. That is PostgreSQL's default for functions created without an explicit `REVOKE ... FROM PUBLIC`.

On the disposable stack, 2026-12-13, with the full migration ledger, that baseline was **153 functions**. So "its grants equal the migration's exactly, and nothing else" holds only **beyond the PUBLIC baseline**. The audit must state that baseline: record the count, and keep the list with the approval. Whether any of those functions should have `PUBLIC` revoked is a separate review; this runbook does not decide it.

Grants on the disposable stack, from the same audit:
- schema usage: `public` only;
- function `EXECUTE` beyond `PUBLIC`: `attest_nexus_moderated_model_call` only;
- table grants: none;
- `NOLOGIN`, no `BYPASSRLS`;
- authenticator membership: granted on the disposable DB only, for the D07 wiring check.

## After enabling

Confirm the service log shows the reviewer installed. There must be no `nexus_goal_reviewer_not_installed reason=...` line.

If the log does show that line, the reason names the failed check:
- `missing_attestor_role`
- `attestor_role_not_least_privilege`
- `attestor_credential_unverifiable`
- `attestor_role_not_assumable`
- `no_policy_version`

The probe's message match is exact (`permission denied for table organizations`). A database with non-English `lc_messages` leaves the reviewer off by design.
