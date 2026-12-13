# Nexus goal reviewer — switch-on runbook

Status: **reviewer not landed, not switched on.** Repository work for the five
switch-on prerequisites is on `claude/fervent-euler-u99jdn`. The managed steps
below still need a person and explicit approval. Nothing here may run against
production without that approval (AGENTS.md, migration governance runbook).

## Prerequisites and state (2026-12-13)

| # | Prerequisite | Repository | Managed databases |
|---|---|---|---|
| 1 | Attestor role, function permissions only | Role and grants: `20261210004000_observed_pending_step_registration.sql`. Mapping: `scripts/nexus/provision_attestor_role.sql`. | **Absent** in production (`smyeexlrqdpymwjmgzqu`) and acceptance (`aadnwmjzrmbvadszroqt`). |
| 2 | Key for the attestor role | Not in the repository by design. | Not issued. |
| 3 | Policy version | `NEXUS_GOAL_REVIEW_POLICY_VERSION` setting exists. | Not set. |
| 4 | Learning-state migration | **Added:** `20261213090000_nexus_scoped_llm_state.sql`. | Not applied. |
| 5 | Condition-1 permission audit | **Added:** `scripts/nexus/audit_attestor_grants.sql`. | **Run read-only 2026-12-13: FAIL.** The role and function are missing. |

### Why steps 1, 4 and 5 can't finish today

- Production's highest applied migration is `20261026210019`. The repository has 21 later migrations from every lane, including the attestor migration.
- Acceptance's highest is `20261118032946`.
- So the attestor role can't be created in isolation. It depends on a cross-lane production migration rollout under the migration governance runbook.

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
