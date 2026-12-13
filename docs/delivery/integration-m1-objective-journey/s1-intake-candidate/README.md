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

**Candidate `b929b3eb3`, tree `3e522cce11e8c1395ba4e8c0d4e34b63e1900d84`.** It is local only (no shared ref update).
The patches are in this folder; with author `Claude <noreply@anthropic.com>` and the fixed dates `2026-12-13T17:00:00Z`,
`git am` on the base reproduces the same tree. Checks: `backend/` and the harness are byte-identical to the pin; the
migration tree equals development's, as the isolated runner requires.

## First blocker: 21 development tests fail (owner: Core)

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

## Signed-in cases

**NOT RUN on the candidate's exact tree.** The test blocker comes first. The candidate's `backend/` and harness are
byte-identical to the pin, which passed both cases on the hosted runner (49074123281). That supports, but does not
replace, a run on this tree.

## Rollback

Nothing was pushed or applied. Discard the local worktree, or simply don't apply the patches.
