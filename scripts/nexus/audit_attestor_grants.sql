-- Condition 1: read-only catalog audit of gravitre_model_attestor.
-- Expected: every row ok = true. Re-run after any grant change, then restart the
-- backend so the reviewer's install-time credential check runs again.
-- Read only: SELECTs on pg_catalog. Safe to run in a READ ONLY transaction.
WITH r AS (SELECT oid FROM pg_roles WHERE rolname = 'gravitre_model_attestor'),
attrs AS (
  SELECT 'role_attributes' AS check_name,
         coalesce(bool_and(NOT rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolcreaterole
                           AND NOT rolcreatedb AND NOT rolreplication AND NOT rolbypassrls), false) AS ok,
         coalesce(string_agg(format('login=%s inherit=%s super=%s createrole=%s createdb=%s replication=%s bypassrls=%s',
           rolcanlogin, rolinherit, rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls), ''), 'role missing') AS detail
  FROM pg_roles WHERE rolname = 'gravitre_model_attestor'
),
-- Members that can use the role (SET or INHERIT) must be exactly authenticator.
-- PostgreSQL 16+ gives a non-superuser CREATEROLE creator an automatic
-- ADMIN-only grant (inherit=false, set=false): it can administer membership but
-- cannot use the role's privileges. Such grants are allowed and listed.
members AS (
  SELECT 'members_exactly_authenticator',
         coalesce(array_agg(m.rolname ORDER BY m.rolname)
                  FILTER (WHERE a.set_option OR a.inherit_option) = ARRAY['authenticator']::name[], false),
         coalesce(string_agg(format('%s(admin=%s,inherit=%s,set=%s)', m.rolname, a.admin_option,
                  a.inherit_option, a.set_option), ',' ORDER BY m.rolname), 'none')
  FROM pg_auth_members a JOIN pg_roles m ON m.oid = a.member, r WHERE a.roleid = r.oid
),
member_of AS (
  SELECT 'member_of_nothing', count(*) = 0, coalesce(string_agg(g.rolname, ','), 'none')
  FROM pg_auth_members a JOIN pg_roles g ON g.oid = a.roleid, r WHERE a.member = r.oid
),
schemas AS (
  SELECT 'schema_privileges_exactly_public_usage',
         coalesce(array_agg(format('%s:%s', n.nspname, x.privilege_type) ORDER BY 1) = ARRAY['public:USAGE'], false),
         coalesce(string_agg(format('%s:%s', n.nspname, x.privilege_type), ','), 'none')
  FROM pg_namespace n, aclexplode(n.nspacl) x, r WHERE x.grantee = r.oid
),
functions AS (
  SELECT 'function_execute_exactly_attest',
         coalesce(array_agg(n.nspname || '.' || p.proname || '(' || oidvectortypes(p.proargtypes) || ')' ORDER BY 1)
           = ARRAY['public.attest_nexus_moderated_model_call(uuid, uuid, uuid, uuid, text, text, text, text)'], false),
         coalesce(string_agg(n.nspname || '.' || p.proname || '(' || oidvectortypes(p.proargtypes) || ')', '; '), 'none')
  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace, aclexplode(p.proacl) x, r
  WHERE x.grantee = r.oid AND x.privilege_type = 'EXECUTE'
),
other_function_privs AS (
  SELECT 'no_other_function_privileges', count(*) = 0,
         coalesce(string_agg(format('%s:%s', p.oid::regprocedure, x.privilege_type), '; '), 'none')
  FROM pg_proc p, aclexplode(p.proacl) x, r WHERE x.grantee = r.oid AND x.privilege_type <> 'EXECUTE'
),
relations AS (
  SELECT 'no_table_view_sequence_privileges', count(*) = 0,
         coalesce(string_agg(format('%s:%s', c.oid::regclass, x.privilege_type), ','), 'none')
  FROM pg_class c, aclexplode(c.relacl) x, r WHERE x.grantee = r.oid
),
columns AS (
  SELECT 'no_column_privileges', count(*) = 0,
         coalesce(string_agg(format('%s.%s:%s', a.attrelid::regclass, a.attname, x.privilege_type), ','), 'none')
  FROM pg_attribute a, aclexplode(a.attacl) x, r WHERE x.grantee = r.oid
),
defaults AS (
  SELECT 'no_default_privileges', count(*) = 0, coalesce(string_agg(d.defaclobjtype::text, ','), 'none')
  FROM pg_default_acl d, aclexplode(d.defaclacl) x, r WHERE x.grantee = r.oid OR d.defaclrole = r.oid
),
owned AS (
  SELECT 'owns_nothing',
         (SELECT count(*) FROM pg_class c, r WHERE c.relowner = r.oid)
         + (SELECT count(*) FROM pg_proc p, r WHERE p.proowner = r.oid)
         + (SELECT count(*) FROM pg_namespace n, r WHERE n.nspowner = r.oid) = 0,
         'relations, functions, schemas'
),
definer AS (
  SELECT 'attest_function_definer_pinned', coalesce(bool_and(p.prosecdef AND p.proconfig = ARRAY['search_path=""']), false),
         coalesce(string_agg(format('secdef=%s config=%s', p.prosecdef, p.proconfig), ''), 'function missing')
  FROM pg_proc p WHERE p.oid = to_regprocedure('public.attest_nexus_moderated_model_call(uuid,uuid,uuid,uuid,text,text,text,text)')
)
SELECT * FROM attrs UNION ALL SELECT * FROM members UNION ALL SELECT * FROM member_of
UNION ALL SELECT * FROM schemas UNION ALL SELECT * FROM functions UNION ALL SELECT * FROM other_function_privs
UNION ALL SELECT * FROM relations UNION ALL SELECT * FROM columns UNION ALL SELECT * FROM defaults
UNION ALL SELECT * FROM owned UNION ALL SELECT * FROM definer;
