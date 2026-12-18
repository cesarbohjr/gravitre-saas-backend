# M1 migration apply sheet (owner-approved, NOT applied)

**Who this is for:** the person who applies managed-database migrations through the repo's migration governance runbook.

**What it is:** one place for the five migrations the owner approved for production on 2026-12-13. For each one it gives the source, the app code it depends on, the order, the read-only pre-checks, the post-apply checks and the rollback. The runbook still governs. Where this sheet and a migration's own header disagree, the owner decision on #638 wins; the one known case is called out under M4.

**What it is not:** permission to apply anything early. No agent applies these. Each one may be applied only when **its paired app code is merged to `main` and deployed to production**, or where this sheet says that order does not matter. **None of these migration files is on `main` today**, and only one of the five is on `development`.

**Status: NOT APPLIED to any managed database (as of 2026-12-13).**

## Summary

| # | Migration | Approval (#638) | Source branch / commit | Needs app code in production? | Order |
|---|---|---|---|---|---|
| M1 | `20261213130000_workflow_steps_service_role_writes.sql` | 7669386639 | Core `claude/magical-lovelace-b9p1wg` (on the accepted GOV-Q1 line, ACCEPT 7671746493) | Apply together with the Core GOV-Q1 fix (A and B), as its header says | With M2 |
| M2 | `20261213140000_agent_execution_interrupts_service_role_writes.sql` | 7669386639 | Core `claude/magical-lovelace-b9p1wg` | Same as M1 | With M1 |
| M3 | `20261213140100_nexus_n5_fair_outbox_claim.sql` | 7675606483 | Nexus `claude/fervent-euler-u99jdn` | No: same function signature | Any time after its file reaches `main` |
| M4 | `20261213150000_run_write_dispatch_authority_fence.sql` | 7678893728 | Core `claude/magical-lovelace-b9p1wg` (`5f02c1b67` and later) | **Yes:** the app that calls the new signature | Apply → reload schema → deploy app |
| M5 | `20261213160000_workflow_runs_schedule_window_unique.sql` | 7679640131 | Core `claude/magical-lovelace-b9p1wg` (`3b5a33579`) | No: the app may deploy before or after | Quiet window |

On `development` (2026-12-18) M4 is carried as `20261218090000_run_write_dispatch_authority_fence.sql` and M5 as `20261218110000_workflow_runs_schedule_window_unique.sql`, SQL unchanged; neither has been applied to a managed database.

**Never edit a migration that has already been applied.** If a file must change before it is applied, it goes back through review and owner approval.

---

## M1 + M2: client write revokes (GOV-Q1)

**Why:** an org member's own session could insert or update `workflow_steps` rows, or insert a pause/cancel row in `agent_execution_interrupts`, through the REST API. That bypassed the backend's checks. Only the backend (service_role) writes these tables, and members keep read access.

**Pre-checks (read-only):**
```sql
select policyname, cmd, qual, with_check from pg_policies
 where schemaname = 'public' and tablename in ('workflow_steps', 'agent_execution_interrupts');
select table_name, grantee, privilege_type from information_schema.role_table_grants
 where table_schema = 'public' and table_name in ('workflow_steps', 'agent_execution_interrupts')
   and grantee in ('anon', 'authenticated', 'service_role') order by 1, 2, 3;
```
Record the output. It is the baseline for the post-checks and for a rollback.

**Post-apply checks:**
- `workflow_steps`: only SELECT for anon/authenticated; service_role unchanged.
- `agent_execution_interrupts`: only SELECT for authenticated, nothing for anon. `pg_policies` shows `agent_execution_interrupts_org_scope_read` (FOR SELECT) only.
- In the product: start and approve one workflow run. Its step rows are created and settled.
- An admin pause and resume of one run through `/api/agent-interrupts` succeeds.
- An org member's direct REST insert into either table is refused.

**Rollback:** as written in each file's header. M1 restores INSERT, UPDATE and DELETE on `workflow_steps` only. It must **not** grant anything on `workflow_runs`, whose client writes were removed on purpose by `20261013010000`. M2 recreates the FOR ALL policy and grants on `agent_execution_interrupts` only.

---

## M3: tenant-fair outbox claim (Nexus N5)

**Why:** one tenant's backlog could starve other tenants' events. The claim now takes each tenant's oldest due events round-robin. Signature, lease, retry and dead-letter steps are the same.

**Measured (local, preregistered):** starvation removed; steady state 0.87× throughput and 1.17× P99; 0 missing and 0 duplicates (`docs/delivery/nexus-n5-claim-benchmark-20261213.md`).

**Pre-check (read-only):** note the backlog shape before applying.
```sql
select status, count(*) from public.domain_event_outbox group by status;
```

**Post-apply checks:**
- The relay still claims and completes events.
- No row stays `processing` for longer than one lease.
- Re-run the status count above and compare.

**Rollback:** re-run `claim_domain_events` from `20261013020000_domain_event_claim_handled_types.sql`.

**Not part of the approval:** the file's header recommends a separate `CREATE INDEX CONCURRENTLY idx_domain_event_outbox_org_due`. That index is **not** covered by approval 7675606483. Treat it as a separate item that needs its own owner decision before anyone creates it.

---

## M4: run write dispatch authority fence (Nexus N4 gaps 1–3)

**Why:** `commit_run_write_dispatch` is the one point where a prepared run write may reach a provider, and it checked only approval status. Under the same run lock it now also refuses:
- a run that is no longer running;
- a run whose trigger is no longer a member;
- too few approvals from current members whose role holds `approve_writes`;
- a stored approval count below the org's current policy.

Every refusal is `denied`, not `uncertain`.

**Owner decision (7678893728):** the run starter must be a current member; `approve_writes` is not required for the starter. `approver_roles` is not enforced by this fence yet. It will be enforced at approval time first, as a separate later change, and then added to the fence.

**Depends on:** the app change that calls the new signature (Core `5f02c1b67` or later on the accepted line) being merged to `main`. The old six-argument signature stays as a stub that always refuses with `approval_revoked_or_missing`. The current app already treats that as a clean refusal.

**Order. This differs from the file's header, and the owner-approved order wins:**
1. Apply the migration.
2. Reload the PostgREST schema cache: `NOTIFY pgrst, 'reload schema';`
3. Deploy the app that calls the new signature.

Reloading before the deploy means the new app never calls a function PostgREST does not know yet. Between steps 1 and 3, the old app hits the stub and refuses run writes cleanly. **Keep that window short.** Scheduled and approved runs that try to write in that window are refused rather than sent.

**Post-apply checks (owner-required):**
- An approved run still dispatches its write.
- A cancelled run is refused as `denied`, not `uncertain`.
- No write is left `uncertain` because a function was missing.

**Rollback.** The migration file has **no rollback section**, so the steps below are Nexus's proposal. Core must confirm them on #638 before M4 is applied.
1. Redeploy the previous app. Until step 2, that app's calls to the six-argument function hit the stub and are refused cleanly.
2. Restore the six-argument `commit_run_write_dispatch` body from `20261128150000` with `CREATE OR REPLACE` (same signature, same grants), then reload the schema.
3. Only after the previous app is live, optionally drop the nine-argument function. Never drop it while an app that calls it is deployed.

The stub is dropped only by a later, separately approved migration.

---

## M5: one scheduled run per schedule window (Nexus N4 gap 5)

**Why:** two dispatchers, such as two workers or a retry that overlaps a slow first attempt, can both create a run for the same schedule window. A partial unique index makes the second insert fail. The app treats that as its existing idempotent skip.

**Pre-check (read-only). Required: stop if any row comes back.**
```sql
select org_id, schedule_id, parameters->>'schedule_window' as window_key, count(*)
  from public.workflow_runs
 where trigger_type = 'schedule' and schedule_id is not null and parameters ? 'schedule_window'
 group by 1, 2, 3 having count(*) > 1;
```
If any row comes back, **stop** and post the rows (identifiers only) to #638. Do not delete run history. The migration also refuses to continue in that case.

**Apply in a quiet window.** `CREATE UNIQUE INDEX` holds a SHARE lock on `workflow_runs` while it builds, so inserts wait until it finishes.

**Post-apply check:** a second dispatch of the same schedule window returns the idempotent skip and creates no second run.

**Rollback:** `DROP INDEX IF EXISTS public.workflow_runs_schedule_window_uidx;`

---

## Suggested sequence

Each step runs only once its own dependency is met.

1. **M3**, once its file is on `main`. It has no app dependency and the simplest rollback.
2. **M5**, in a quiet window, after the duplicate check is empty.
3. **M1 + M2**, together with the GOV-Q1 app fix in production.
4. **M4**, last. It is the only one with a deploy-ordered window: apply → reload schema → deploy.

After each step, record on #638: who applied it, when, which environment, and the pre-check and post-check results. Use identifiers only, never customer data.

## Not covered here
- **Gap 6** (`write_authority_mode` to enforce) is a config change, not a migration. It is approved only if a 7-day Railway log count is 0 (7679640131). It needs a person with ops access.
- **Gap 7** (`write_invoke_idempotency_enabled`) stays off. Only a measurement log was approved.
