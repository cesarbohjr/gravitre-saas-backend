# S1 intake: isolated candidate (Platform Integration)

Assignment: #638 comments 7669178408 and 7674349715. Base: development `8c9628d0805d7087ffafdf2e920358798d114c8c`.
Passing product pin: `99dca63dbf594f40d17a91750e012bacbd44e89b` (hosted run 49074123281, both signed-in cases passed).
Nothing was pushed to a shared ref, nothing was deployed, and no live provider was called.

## Inventory

Only seven application files differ between development and the pin, all in `backend/app/services`. Every hunk is
one of the S1 changes named in the assignment. Development's own commits on these files (44cff6193, 171c42e04,
a850ae50d) already match the pin outside these hunks, so nothing on development is lost.

| Area | Files | Pin commits |
|---|---|---|
| Original-source measurement | `approved_measurement_source.py` (new), `objective_outcome_receipts.py`, `play_outcome_measurement.py`, `managed_service_desk_tools.py`, `tool_types.py` | 829154c29, 31b226e31, 99dca63db |
| Restart (source bound on the fenced receipt before dispatch) | `tool_service.py` | 99dca63db |
| Frozen SLA approval binding | `objective_single_write.py` (+ `tests/services/test_objective_single_write.py`) | 99dca63db |

## Candidate

Three commits on the base, each applied hunk by hunk (`git diff 8c9628d08 99dca63db -- <files> | git apply`), never by
copying whole files or merging the old branch:

1. `689f383ab` original-source measurement and the restart binding (+ the Nango fixture's account-at-dispatch line);
2. `c62553568` frozen SLA identity for the single-write waiver, with its tests;
3. `b929b3eb3` the test-only qualification harness (`journey_m1b.py` and helpers), which the isolated runner archives
   from the candidate tree.

**Pre-repair candidate `b929b3eb3`, tree `3e522cce11e8c1395ba4e8c0d4e34b63e1900d84`.** It is local only (no shared ref update).
The patches are in this folder; with author `Claude <noreply@anthropic.com>` and the fixed dates `2026-12-13T17:00:00Z`,
`git am` on the base reproduces the same tree. Checks: `backend/` and the harness are byte-identical to the pin; the
migration tree equals development's, as the isolated runner requires.

## First blocker (resolved): 21 development tests failed (owner: Core)

The same targeted suite (134 test files that import the changed modules) was run on all three trees:

| Tree | Result |
|---|---|
| development `8c9628d08` | 2994 passed, 0 failed |
| pin `99dca63db` | 3150 passed, **21 failed** |
| candidate `b929b3eb3` | 3150 passed, **21 failed** (the same 21) |

Every failure comes from commit 1 (original-source measurement). Commit 2 alone on development passes (88 passed,
including the single-write tests). The pin's measurement change shipped without updating the tests it changes:

- **Test doubles** without the new `ToolContext.expected_measurement_source` field (`AttributeError` in
  `managed_service_desk_tools.py:225`): `test_managed_service_desk_tools.py`, `test_freshservice_write_binding.py`,
  `test_nango_freshservice_fixture.py`, `test_step_claim_restart_pg.py`.
- **Credit tests that expect the old fallback**: a credit with no approved source bound on the receipt, which the
  change now refuses (`approved measurement source unavailable`): the receipt, outcome, progress, play-route and
  goal-progress-consumer tests.

No branch on the remote carries updated versions of these tests. Writing them would be new, unreviewed changes,
which the assignment excludes, so the candidate stops here.

Failing tests:
- `tests/db/test_objective_freshservice_receipt_pg.py::test_freshservice_objective_receipt_then_independent_credit[committed]`
- `tests/db/test_objective_freshservice_receipt_pg.py::test_freshservice_objective_receipt_then_independent_credit[uncertain_then_reconciled]`
- `tests/db/test_objective_pending_per_measurement_pg.py::test_pending_is_per_action_and_per_required_measurement`
- `tests/db/test_objective_progress_assistant_read_pg.py::test_governed_goal_read_keeps_states_apart_and_matches_the_route`
- `tests/db/test_objective_receipt_outcome_pg.py::test_objective_credit_requires_same_run_durable_receipt[receipted]`
- `tests/db/test_objective_receipt_outcome_pg.py::test_receipt_reference_copied_to_another_run_earns_nothing`
- `tests/db/test_play_route_objective_credit_pg.py::test_play_entry_point_decides_objective_credit[goal_route]`
- `tests/db/test_step_claim_restart_pg.py::test_restart_reconciles_the_killed_claims_receipt_once`
- `tests/db/test_step_claim_restart_pg.py::test_incomplete_readback_cannot_settle_the_receipt`
- `tests/db/test_step_claim_restart_pg.py::test_generic_refusal_neither_reconciles_nor_dispatches`
- `tests/db/test_step_claim_restart_pg.py::test_settled_restart_readback_status_and_operations`
- `tests/e2e/test_nango_freshservice_fixture.py::test_fixture_drives_connect_webhook_binding_and_one_write`
- `tests/services/test_freshservice_write_binding.py::test_shared_executor_refuses_a_connection_moved_to_another_account`
- `tests/services/test_goal_progress_consumer_example.py::test_example_after_values[partial]`
- `tests/services/test_goal_progress_consumer_example.py::test_example_after_values[terminal_no_credit]`
- `tests/services/test_goal_progress_consumer_example.py::test_example_after_values[fully_credited]`
- `tests/services/test_goal_progress_consumer_example.py::test_assistant_carries_the_same_states_and_never_the_revision[partial]`
- `tests/services/test_goal_progress_consumer_example.py::test_assistant_carries_the_same_states_and_never_the_revision[terminal_no_credit]`
- `tests/services/test_goal_progress_consumer_example.py::test_assistant_carries_the_same_states_and_never_the_revision[fully_credited]`
- `tests/services/test_managed_service_desk_tools.py::test_freshservice_get_and_activities_use_documented_ticket_routes`
- `tests/services/test_managed_service_desk_tools.py::test_managed_service_desk_action_fails_when_connection_identity_missing`

## Resolution: Core's test-only repair

Core published a test-only repair in `2e8983cea` (`docs/delivery/integration-m1-objective-journey/s1-core-repair/0001-M1-S1-qualification-align-tests-with-the-original-so.patch`). It changes test doubles and test
expectations only, with no application code. I checked that no assertion was relaxed: the credit tests now bind the
approved source on the receipt rather than expecting the old fallback. Applied with `git am` on `b929b3eb3`:

**Final candidate `44125135e1c4ad2281e8603e34b025b1fac4e261`, tree `af6460b6d5f796a36fc52e8043ca62b4a0762b94`**
(matches Core's stated SHA/tree). Local only; no shared ref update.

Successor targeted suite on that tree (same 134 files, PostgREST required, 0 skipped for PG): **3186 passed, 0 failed.**

## Signed-in cases on the final candidate (PASS, local isolated runner)

Both cases ran on the exact candidate tree above, each on a freshly bootstrapped disposable stack from development
`8c9628d08` (migration ledger verified 333/333). No live provider, no credentials, no egress.

| Case | scenario_pass | Gates | Last checkpoint | Denied egress attempts |
|---|---|---|---|---|
| clean | true | 13/13 (A0–A7, A9, A8 replay ×3) | 9c | 0 |
| restart_reinstall (`INTERRUPT_CASE=kill`, `REINSTALL_CASE=1`) | true | 16/16 (adds A8 restart, install-retry, reinstall) | 9d | 0 |

Each `result.json` is kept private (off #638); aggregate results only are reported.

### Local adaptation (disclosed)

The runner is the registration's `scripts/ci/m1-isolated-registered.sh` (`cbe5a3101`) with only these changes,
because it ran in a cloud container rather than the hosted runner:

- hosted-runner guards removed;
- the in-script bootstrap is replaced by a separate local bootstrap of development `8c9628d08`
  (`scripts/ci/qualify-msp-first-client.sh` with only its hosted guards removed); the runner checks the bootstrap
  SHA, its "source … tree" line and "Bootstrap verified" line, and that the candidate and bootstrap migration trees
  are equal;
- its cleanup also deletes the isolated fixture user and firewall chain, which a hosted VM discards on its own.
  (The first restart_reinstall attempt stopped at `useradd` because the clean case had left that user; it was
  rerun from a fresh bootstrap after cleanup.)

The fixture-user isolation (iptables owner match), the evidence script and every gate are unchanged. This is local
evidence, not the hosted registered run; a hosted run on this tree would replace it.

## Rollback

Nothing was pushed to a shared ref or applied anywhere but disposable stacks. Discard the local worktree, or simply
don't apply the patches (0001–0003 here, then Core's repair patch).
