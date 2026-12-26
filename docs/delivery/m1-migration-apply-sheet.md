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

---

## Whole-release plan: all 56 pending migrations (draft, 2026-12-26 UTC)

**Status: DRAFT. Nothing is applied, and this plan approves nothing.** `development` holds 56 migrations that `main` does not. The owner approved four of them for production on 2026-12-13: M1, M2, M4 and M5 above. The other 52 have no production approval. M3 is approved, but its file is not on `development`, so it is not part of this release.

This section replaces the "Suggested sequence" above for a release of `development`. That sequence was written for five separate changes.

**Not yet known:** which migrations each managed database has recorded, and whether existing rows pass the checks below. No managed database was read to write this plan. Compare the target's migration history with the list first. Stop if it does not end at `20261105090000`, or if any of the 56 is already recorded.

### Order

1. **Pin** one release commit, and name the apply person and the rollback person.
2. **Rehearse** on a disposable copy that has the target's real schema and realistic rows. The existing proof is a replay on an empty database. It covers the same 56 files (unchanged since `e03579a4`), but it cannot find a duplicate row, a slow index build or a lock wait.
3. **Back up** the target, and confirm a restore point immediately before applying.
4. **Run the pre-checks.** Any failure stops the release.
5. **Pause** scheduled dispatch and background workers, and pick a quiet window. Use a short lock timeout, so a blocked statement fails instead of holding up traffic.
6. **Apply all 56 in filename order** from the pinned commit. Do not reorder them: later files replace functions that earlier files create. Stop at the first error and do not skip a file.
7. **Reload** the API schema cache: `NOTIFY pgrst, 'reload schema';`
8. **Check today's app** against the new schema: sign in, start and approve one run, one scheduled run, one approval, one goal edit.
9. **Merge to `main`.** This deploys the web app and the backend automatically, so the database must be ready first. The new app calls functions that only these files create.
10. **Run the post-checks**, then resume the workers and schedules.

Merging first would deploy an app whose database functions do not exist. That is why the "merged to `main` first" rule at the top of this sheet cannot apply to a whole release. The owner's approval must say so.

### Effect on the app that is live today

From reading the SQL and the `main` source. Step 2 must prove it.

| Change | Effect between applying and deploying |
| --- | --- |
| New functions, tables and columns (most of the 56) | None: today's app does not use them |
| `20261128150000`, `20261218090000` write dispatch | Today's app calls the two claim functions, whose signatures stay the same. It never calls `commit_run_write_dispatch`, so the M4 refusal window does not affect it. A write key can no longer be reused for a different action or run |
| `20261125060000` prospect delivery | Same signature. A delivery event is refused unless its lead maps to a contact of the same organization |
| `20261206202000`, `20261215223000` run environment | Every new run is bound to its active environment by name. If no active environment matches, the run is still created with no environment ID |
| `20261216010000` schedule admission | A scheduled run is refused unless its schedule is enabled, due and unchanged. Today's app then skips that window, so watch the first scheduled runs |
| `20261216020000` usage pool | Usage can no longer go down. Limits apply only where an organization has set them |
| `20261207051000`, `20261214140000` goal guards | Members can still edit ordinary goals directly. Direct edits of objectives, their plans or stored consent are refused |
| `20261213130000`, `20261218100000`, `20261218130000` write lockdowns | Members lose direct writes to three tables. No app on `main` writes them directly |
| `20261210000000`, `20261217080000` wider allowed values | None: existing values stay valid |

### Pre-checks (read-only)

Every query except the first must return no rows. If one does, record identifiers only, and stop. Do not delete history to make a check pass.

```sql
-- 1. History must end at 20261105090000
select version from supabase_migrations.schema_migrations order by version desc limit 5;

-- 2. 20261207050000: duplicate objective start keys
select org_id, created_by, metadata->>'objective_id',
       metadata->'objective_execution'->>'environment_id',
       metadata->'objective_execution'->>'key_digest', count(*)
  from public.play_runs
 where metadata->'objective_execution'->'version' = '1'::jsonb
   and metadata->'objective_execution'->'index' = '0'::jsonb
 group by 1, 2, 3, 4, 5 having count(*) > 1;

-- 3. 20261212090000: duplicate receipts
select org_id, metadata->'governed_receipt'->>'receiptId', metadata->'governed_receipt'->>'action', count(*)
  from public.intelligence_outcome_events
 where metadata->>'verification_state' = 'ACTIONED'
   and metadata->'governed_receipt'->>'receiptId' is not null
 group by 1, 2, 3 having count(*) > 1;

-- 4. 20261214140000: duplicate active continuing objectives
select org_id, success_metrics->'contract'->>'environmentId', success_metrics->'contract'->>'metricKey',
       success_metrics->'contract'->'target'->>'period', count(*)
  from public.goals
 where category = 'objective' and status = 'active'
   and success_metrics->'continuation'->>'mode' = 'unattended_with_approval'
 group by 1, 2, 3, 4 having count(*) > 1;

-- 5. 20261214140000: continuing objectives without a complete scope
select id from public.goals
 where category = 'objective' and status = 'active'
   and success_metrics->'continuation'->>'mode' = 'unattended_with_approval'
   and (nullif(btrim(success_metrics->'contract'->>'environmentId'), '') is null
     or nullif(btrim(success_metrics->'contract'->>'metricKey'), '') is null
     or nullif(btrim(success_metrics->'contract'->'target'->>'period'), '') is null
     or (success_metrics->'continuation'->>'environmentId')
        is distinct from (success_metrics->'contract'->>'environmentId'));

-- 6. 20261216030000: forked plan revisions
select org_id, goal_id, coalesce(estimated_impact->>'bindingParentId', estimated_impact->>'predecessorId'), count(*)
  from public.goal_plans
 where coalesce(estimated_impact->>'bindingParentId', estimated_impact->>'predecessorId') is not null
 group by 1, 2, 3 having count(*) > 1;

-- 7. 20261217080000: approval statuses outside the new list
select distinct status from public.approvals
 where status not in ('pending', 'approved', 'rejected', 'superseded');

-- 8. 20261218110000: two runs for one schedule window
select org_id, schedule_id, parameters->>'schedule_window', count(*)
  from public.workflow_runs
 where trigger_type = 'schedule' and schedule_id is not null and parameters ? 'schedule_window'
 group by 1, 2, 3 having count(*) > 1;

-- 9. 20261210004000 creates this role, and it must not exist yet
select rolname from pg_roles where rolname = 'gravitre_model_attestor';

-- 10. 20261210000000 drops this constraint by name: a row here means it is missing
select 'conversations_surface_check is missing' where not exists (
  select 1 from pg_constraint where conname = 'conversations_surface_check'
     and conrelid = 'public.conversations'::regclass);
```

Also save the policies and grants of `workflow_steps`, `approval_policies` and `agent_execution_interrupts`, and the row counts of the tables that get an index: `workflow_runs`, `play_runs`, `goals`, `goal_plans`, `intelligence_outcome_events`, `write_invoke_idempotency` and `agent_jobs`. Those index builds block writes to the table until they finish.

### Rollback

1. **Before the merge:** keep today's app running. If a file fails, fix the cause and get a new review. The files already applied can stay if step 8 passes. If it does not, restore the backup.
2. **After the merge:** redeploy the previous web and backend versions first, and **leave the new schema in place**. Today's app should run on it, and step 2 must prove that. Dropping new tables would destroy consent, receipt and approval records.
3. **If one change breaks the old app,** undo only that change. The index and lockdown files that carry a rollback in their header use it. For a trigger, disable that trigger. For a replaced function, restore its previous body. Each undo needs its SQL written and rehearsed before the release: **this is not done yet.**
4. **Restore the backup** only if data is damaged. Everything written after the restore point is lost, so this is the owner's decision.

### Open before this can be approved

- Read the target's migration history and run the pre-checks (needs approval to read a managed database).
- Rehearse the upgrade, the old app on the new schema, and the undo SQL.
- Owner approval of the 52 migrations not yet approved, and of applying before the merge.
- Move this plan's order into the release checklist with P27-01 and DEC-017.

### The 56 files, in order

1. `20261107235500_p27_graph_recovery_leases.sql`
2. `20261116160849_atomic_workflow_run_parameters.sql`
3. `20261116161807_atomic_outcome_and_monotonic_receipts.sql`
4. `20261116164627_atomic_run_projection_refresh.sql`
5. `20261117060000_guarded_historical_projection_reconciliation.sql`
6. `20261118030000_write_recovery_context.sql`
7. `20261118040000_write_recovery_due_queue.sql`
8. `20261118050000_write_recovery_leases.sql`
9. `20261125040000_agent_job_run_binding.sql`
10. `20261125050000_atomic_assignment_tracking_job.sql`
11. `20261125060000_prospect_delivery_tenant_ownership.sql`
12. `20261128150000_run_write_dispatch_commit.sql`
13. `20261130180000_dec011_memory_generation.sql`
14. `20261130190000_dec011_cache_erasure.sql`
15. `20261201010000_dec011_erasure_commit_hint.sql`
16. `20261206202000_bind_workflow_run_environment_at_insert.sql`
17. `20261207050000_objective_play_key_replay_fence.sql`
18. `20261207051000_promote_legacy_goal_in_place.sql`
19. `20261210000000_mobile_conversation_surface.sql`
20. `20261210001000_chat_notification_election.sql`
21. `20261210002000_deliver_elected_chat_notification.sql`
22. `20261210004000_observed_pending_step_registration.sql`
23. `20261210005000_stage_observed_core_handoff.sql`
24. `20261210006000_seal_staged_dispatch_receipt.sql`
25. `20261210007000_confirm_objective_ticket_deadline.sql`
26. `20261211090000_objective_atomic_reviewer_claim.sql`
27. `20261212090000_objective_actioned_receipt_unique.sql`
28. `20261212100000_atomic_workspace_creation.sql`
29. `20261212110000_objective_actioned_observed_recommendation.sql`
30. `20261213130000_workflow_steps_service_role_writes.sql` (approved 2026-12-13: M1)
31. `20261214040000_write_receipt_verified_create_record.sql`
32. `20261214140000_objective_continuation_unique_active.sql`
33. `20261215031000_nexus_exact_scope_state_reader.sql`
34. `20261215182000_nexus_policy_default_receipt_lineage.sql`
35. `20261215190000_write_recovery_scope_fence.sql`
36. `20261215200000_graph_recovery_owner_fence.sql`
37. `20261215223000_guard_opportunity_handoff_environment.sql`
38. `20261216010000_enterprise_schedule_admission.sql`
39. `20261216020000_enterprise_autonomous_resource_pool.sql`
40. `20261216030000_objective_revision_successor_fence.sql`
41. `20261216040000_strategic_opportunity_reviews.sql`
42. `20261216050000_confirm_objective_research_target.sql`
43. `20261216060000_objective_research_refresh_lifecycle.sql`
44. `20261216150000_enable_confirmed_objective_continuation.sql`
45. `20261216160000_confirm_research_numeric_status.sql`
46. `20261216170000_settle_objective_in_run_target.sql`
47. `20261217080000_reconcile_unstarted_objective_alternatives.sql`
48. `20261218090000_run_write_dispatch_authority_fence.sql` (approved 2026-12-13: M4)
49. `20261218100000_approval_policies_member_write_lockdown.sql`
50. `20261218110000_workflow_runs_schedule_window_unique.sql` (approved 2026-12-13: M5)
51. `20261218120000_confirm_objective_governed_write_binding.sql`
52. `20261218130000_agent_execution_interrupts_service_role_writes.sql` (approved 2026-12-13: M2)
53. `20261218140000_claim_objective_run_approver_rule.sql`
54. `20261220063000_require_consent_for_observed_receipt.sql`
55. `20261220090000_atomic_catalog_asset_publication.sql`
56. `20261222210000_workspace_private_outcome_consent.sql`
