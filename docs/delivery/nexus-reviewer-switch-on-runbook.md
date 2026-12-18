# Nexus goal reviewer — switch-on runbook

Status: **reviewer not landed, not switched on.** Acceptance prerequisites 1, 4 and 5 are done; production is held. Repository work for the five
switch-on prerequisites is on `claude/fervent-euler-u99jdn`. The managed steps
below still need a person and explicit approval. Nothing here may run against
production without that approval (AGENTS.md, migration governance runbook).

## Prerequisites and state (2026-12-13, after owner approval "I approve all")

| # | Prerequisite | Acceptance (`aadnwmjzrmbvadszroqt`) | Production (`smyeexlrqdpymwjmgzqu`) |
|---|---|---|---|
| 1 | Attestor role, function permissions only | **Done.** Created by `20261210004000`; mapped to `authenticator` by `scripts/nexus/provision_attestor_role.sql`. | **Held** (see below). |
| 2 | Key for the attestor role | Not issued: needs the project's JWT signing secret, which a person must hold. | Not issued. |
| 3 | Policy version | Not set: backend configuration. | Not set. |
| 4 | Learning-state migration | **Applied** (`20261213090000`); empty, as designed. | Held. |
| 5 | Condition-1 permission audit | **PASS: 11/11.** | **FAIL:** role absent (audit run read-only). |

### What was applied to acceptance

All of these were applied in repository order through the managed-database tool, each as its own transaction, and recorded as `repo_<version>_<name>`. Checksums are from `origin/development`.

- 20 of the 21 development migrations after `20261026210019`.
  - `20261105090000` and `20261118030000` were already present out of band. Both are idempotent and were re-applied for an exact repository state.
- `20261213090000_nexus_scoped_llm_state` from `claude/fervent-euler-u99jdn`. It isn't on development yet.
- The role mapping, recorded as `nexus_provision_attestor_role_mapping`.
- Preflight for `20261212090000` (duplicate ACTIONED receipts): no rows.
- Header comments were shortened in `20261212090000`, `20261212100000` and `20261212110000`. The SQL is unchanged.

**Skipped:** `20261210000000_mobile_conversation_surface`. Acceptance's baseline predates `20261026200000_conversation_surface`: it has no `conversations.surface` column, so the migration's unguarded `DROP CONSTRAINT` can't apply. This is pre-existing drift outside Nexus and wasn't recreated. Acceptance's baseline should be reconciled under the migration-history recovery workflow.

### PostgreSQL 16+ creator grant

On acceptance (PostgreSQL 17.6), `postgres` isn't a superuser. When it created the role, it automatically received an ADMIN-only membership (`inherit=false`, `set=false`): it can administer the role's membership but cannot use its privileges. The audit now separates members that can use the role (they must be exactly `authenticator`) from admin-only grants, which are listed and allowed.

### Why production is held

- Production runs `main`. `main` has only 2 migrations beyond production's applied state (`20261102095000`, `20261105090000`).
- The attestor migration, the learning state and the reviewer code are on development only.
- Applying development-only schema to production would put it ahead of the deployed code, and would gain nothing for switch-on until the reviewer ships on `main`.
- The repository's release constraints also require a reviewed exact-SQL/checksum/backup plan for any production migration.
- Production should follow the normal release: merge to `main`, then apply that release's migrations with the backup plan, then steps 2–8 below.

## Steps, in order (each one needs a person)

1. **Roll out migrations** through `20261213090000` on acceptance first, then production, following the migration governance runbook.
2. **Audit before mapping:** run `scripts/nexus/audit_attestor_grants.sql` in a `READ ONLY` transaction.
   - Expected result: every row is `ok = true` except `members_exactly_authenticator`.
3. **Map the role:** run `scripts/nexus/provision_attestor_role.sql`.
   - It refuses to run if the role is missing or its attributes have been widened.
   - It grants only `gravitre_model_attestor TO authenticator`.
4. **Audit again (condition 1):** all 11 rows must be `ok = true`, meaning:
   - USAGE on `public`, plus EXECUTE on `public.attest_nexus_moderated_model_call(uuid, uuid, uuid, uuid, text, text, text, text)`;
   - nothing else: no table, column, default or ownership privileges, and no other role membership;
   - the definer function's `search_path` is still pinned to `''`.
5. **Issue the key:** a person holding the project's JWT signing secret mints a JWT with `role = gravitre_model_attestor` and a bounded `exp`.
   - Store it only as the backend secret `NEXUS_ATTESTOR_SUPABASE_KEY`.
   - Never put it in chat, an issue or the repository.
   - The reviewer's install check refuses the service-role key, the anon key, any other role, and a role that can read `organizations`.
6. **Set the policy version:** `NEXUS_GOAL_REVIEW_POLICY_VERSION` on the backend.
   - Its value must match the `policy_version` on the scoped learner rows.
7. **Switch on:** `NEXUS_GOAL_REVIEWER_ENABLED=true`, only after the reviewer has landed (Integration owns the implementation).
   - Restart the backend so the install-time credential check runs.
8. **Condition 2:** after any later grant change, repeat step 4 and restart.

## Learning state with no writer

`20261213090000` adds only the read contract.

- With no rows, the reader returns the policy baseline and no `PlannerDecision` is issued. The reviewer skips with `no_scoped_decision`, so switching on is safe but makes no learned changes yet.
- The writer belongs with the durable Nexus credit record (design notes N1–N6), which hasn't been built.

## Evidence (disposable clusters only)

- `backend/tests/db/test_nexus_scoped_llm_state_pg.py`: 16 passed, including the reader end-to-end through a disposable PostgREST.
  - Mutation controls each fail the matching test:
    - drop the service-role claim guard;
    - drop the environment-name binding;
    - widen EXECUTE to `authenticated`.
- `backend/tests/db/test_nexus_attestor_provisioning_pg.py`:
  - the migration alone maps no member;
  - after provisioning, every check passes, and re-running provisioning changes nothing;
  - `authenticator` can switch to the role, does not inherit its privileges, and cannot call the attest function itself;
  - each of 10 widenings is reported by exactly one check (this reproduces Probe C);
  - provisioning refuses a widened role.
- Together with the neighbouring Nexus DB suites: 34 passed.
