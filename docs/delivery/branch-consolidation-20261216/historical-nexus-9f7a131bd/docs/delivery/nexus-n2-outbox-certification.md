# Nexus N2: durable outbox and replay, evidence map (2026-12-13)

Scope: the existing `domain_event_outbox` (`20261012024141`, `20261013020000`) and its relay `app/services/domain_events.py`. No new journal, broker or scheduler (N0 rule). Every proof runs on a real throwaway PostgreSQL 16 cluster with the migrations applied unchanged.

| N2 requirement | Proof (tests/db/…) | State |
|---|---|---|
| Actual SQL transactions | `test_domain_event_outbox_pg::test_event_commits_with_the_change_in_one_transaction` | PROVEN |
| Rollback | `::test_rolled_back_change_leaves_no_event` | PROVEN |
| Duplicate delivery / idempotency | `::test_same_transition_replayed_is_deduplicated`, `::test_relays_on_two_replicas_deliver_each_event_exactly_once` | PROVEN (at-least-once per handler, deduped per event) |
| Lease fencing | `::test_lease_expiry_lets_another_worker_reclaim_and_fences_the_old_one`, `::test_claim_skips_rows_locked_by_another_session` | PROVEN |
| Consumer offsets | per-handler `delivered_handlers`: `::test_fail_schedules_retry_keeps_progress_then_dead_letters`, `test_nexus_n2_outbox_certification_pg::test_restarted_relay_resumes_from_handler_offsets_without_rerunning` | PROVEN |
| Retention | `::test_stats_and_prune`, `n2::test_prune_never_removes_an_undelivered_event` | PROVEN (only delivered rows past retention are pruned) |
| Missed hints | `n2::test_events_written_while_no_relay_runs_are_delivered_on_start` | PROVEN (polling, so there is no notification to miss) |
| Reconnect / restart | `n2::test_crash_mid_lease_is_reclaimed_by_a_new_process`, `n2::test_restarted_relay_…` | PROVEN |
| Dead-letter | `::test_crashed_worker_on_final_attempt_is_dead_lettered`, `::test_fail_schedules_retry_…` | PROVEN |
| Tenant isolation (reads) | `::test_user_jwt_write_still_emits_but_cannot_read_outbox`, `::test_outbox_has_rls_enabled` | PROVEN |
| Tenant isolation (failure) | `n2::test_one_tenants_failing_event_does_not_block_another_tenant` | PROVEN |

Results at `HEAD`: existing file 26 passed; N2 file 5 passed.

## Not certified here
- **Fairness under a large single-tenant backlog.** The claim orders by `available_at, id`, so one tenant's burst delays others until it drains. That is N5 (budgets, backpressure, fairness), not N2.
- **Production evidence.** These are local-cluster proofs. Hosted proof needs the qualification lane, and N2 stays NOT CERTIFIED until it is proven on the exact head in the runtime (architecture rule).
- **N1 gaps still open:** the event row carries no `environment` and no correlation/causation id. Closing them needs a migration, a proposal for owner approval and never applied by Nexus.
- **Second outbox.** `20261016185052_stripe_meter_outbox.sql` is a separate, billing-specific outbox. It is recorded in the N0 inventory; merging it is not proposed.

## N3 (routing bounds), added the same day
`backend/tests/services/test_nexus_n3_routing_bounds.py`, 3 passed:
- with every provider hanging, a turn costs one timeout, not the sum (providers run in parallel);
- a slow provider never delays the turn beyond the bound;
- the same turn gives byte-identical routing and evidence.

The existing coverage in `test_phase2_intelligence_coordination.py` proves that failures are visible and isolated, that evidence is fenced and bounded, and that capability policy is enforced per org. Still open for N3: the causal graph is correlational only (`causation_established: false`), and routing has not been proven at the exact head in the hosted runtime.

## N5 (fairness), added the same day
- Finding, proven on real PostgreSQL: with today's claim, a tenant writing 5 events after another tenant's burst of 300 gets **0 events** in the first batch of 50 (`test_nexus_n5_fair_claim_proposal_pg::test_current_claim_starves_a_small_tenant_behind_a_burst`).
- Proposal (not applied): `supabase/migrations/20261213140100_nexus_n5_fair_outbox_claim.sql (review only, not applied)`. It is a round-robin claim across tenants, with order unchanged within a tenant. On a throwaway cluster:
  - all 5 of the small tenant's events land in the first batch;
  - exactly-once holds under 6 concurrent claimers, across 3 repeated runs;
  - the type filter is preserved.
- The first draft failed the concurrency test: claimers collided and drained only 85 of 305 events in a round. That was fixed by locking during the per-tenant scan.
- Still open: lock cost with many tenants (to measure in N7), and budgets/backpressure for the other N5 items.
