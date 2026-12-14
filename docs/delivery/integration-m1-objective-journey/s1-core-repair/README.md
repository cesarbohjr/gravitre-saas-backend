# S1 qualification repair (Core)

Base: Integration candidate `b929b3eb3`, tree `3e522cce11e8c1395ba4e8c0d4e34b63e1900d84`. To rebuild it, apply the three patches from `claude/sleepy-euler-bwxrqq@43005b31c` onto `8c9628d08`.

Repair: `0001-*.patch`, one commit that changes test files only (10 files under `backend/tests/`). Applied with `git am`, it gives tree **`af6460b6d5f796a36fc52e8043ca62b4a0762b94`**. The commit SHA depends on the committer date: Core's local SHA is `44125135e`.

## Disposition of the 21 failures

No product regressions. Each failure is a stale fixture or an expectation the original-source contract intentionally changes.

| Tests | Classification | Change |
|---|---|---|
| managed_service_desk_tools (2), freshservice_write_binding (1), e2e nango_freshservice_fixture (1) | Stale fixture | The `ToolContext` doubles gain `expected_measurement_source` |
| db/step_claim_restart_pg (4) | Stale fixture plus changed expectation | The re-verify stub returns the documented verified scope. The trace becomes stage → claim → reverify → bind → commit. The test also asserts the source is on the fenced and reconciled receipts. |
| db/objective_freshservice_receipt_pg (2) | Changed expectation (credit fallback) | The run is prepared and the source is bound on the receipt before dispatch. Credit is asserted only with that source. New case `committed_unprepared` gets no credit. |
| db/objective_pending_per_measurement_pg (1), db/objective_progress_assistant_read_pg (1), db/objective_receipt_outcome_pg[receipted] (1) | Stale fixture | Receipts carry the source that the dispatch records |
| db/objective_receipt_outcome_pg (copied reference) (1) | Changed expectation (credit fallback) | Credit only when the receipt has the source and the measured source matches it. New cases `receipt_without_source` (no read at all) and `observed_source_mismatch`. |
| db/play_route_objective_credit_pg[goal_route] (1) | Changed expectation (credit fallback) | An unprepared run has no source bound, so it stays pending with no credit. The manual route is unchanged. |
| services/goal_progress_consumer_example (6) | Stale fixture | Ledger rows carry `source` and `measurement_source`. Three cases added for source evidence. |

No case was deleted and no assertion was relaxed. The old credit fallback is not restored. Every positive credit assertion is kept on the path where the approved source is present. Where the source is missing or mismatched, the outcome is asserted fail-closed: no credit, still pending.

## Totals

- **Targeted suite:** 162 files, every `backend/tests/**/test_*.py` that references a changed module. This is a superset of Integration's 134 files and contains all 10 failing files.
  - Candidate: 3266 passed, 22 failed (the 21, plus the inherited `klm_invariants::test_outcome_bias_ignores_tool_success`).
  - Successor: 3302 passed, 1 failed (that inherited test).
- **Broader sweep** (`tests/services tests/workflows tests/routers`) on the successor: 12013 passed, 4 failed. The 4 are the known inherited failures on development.
- DB tests ran on private `pg_harness` unix-socket clusters.
- Ruff: no new findings in any changed file.

## Follow-up (docs, not in this patch)

`docs/delivery/goal-progress-read-contract.md:78` should state that the approved measurement source must be on the receipt and must match what was measured.

Nothing was pushed to a shared ref. No deployment, live provider or migration.
