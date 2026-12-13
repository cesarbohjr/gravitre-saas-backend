# Nexus N4: governed coordination, dispatch-path audit (2026-12-13)

**Scope:** the six real dispatch surfaces (chat, voice, agent/operator, Play, workflow, scheduled workflow) against six N4 requirements:
- **R1:** current authority is revalidated at dispatch.
- **R2:** cancel or revoke stops pending writes.
- **R3:** ambiguous commits are not blindly retried.
- **R4:** idempotency.
- **R5:** a verified provider outcome.
- **R6:** replay never implies approval.

**Method:** an independent read-only mapping pass, then Nexus verification. **Gap 1 is proven with a real-PostgreSQL test.** Gaps 2–9 were then verified independently at Core head `4ae81ab8f` (see "Verification of gaps 2–9" below): six are confirmed, two are partial, none are refuted.

## Shared spine

Every surface except one ends in `tool_service.invoke_tool`:
- Plays go through the canonical workflow engine.
- Scheduled workflows go through `_execute_workflow_with_context`.
- Voice reuses the chat claim path.

The exception is the prospecting Play's Smartlead enrol, which posts directly through `proxy_request` (`plays/prospecting_authorized_writes.py:64`).

What the spine already proves, with tests:
- **R1 (runs):** approval is re-read at dispatch, then re-checked under a row lock in `commit_run_write_dispatch`. Test: `test_real_worker_revoked_after_prepared_approval_read_never_dispatches`.
- **Approval scope and digest:** `test_digest_mismatch_blocks`, `test_tampered_definition_after_approval_is_still_refused`.
- **R4 (runs):** run and step claims. Test: `test_race_loser_does_not_run_the_step`.
- **R3:** runtime reconcile. Tests: `test_write_timeout_is_not_retried_and_reports_uncertain`, `test_restart_reconciles_the_killed_claims_receipt_once`.
- **R5:** per-step verification. Tests: `test_run_status_is_bounded_by_per_step_proof`, `test_one_proven_step_cannot_vouch_for_another`.
- **Chat and voice:** each has negative tests for R1–R6, including late cancel, an approval on the old recipient, and a worker restart mid-write.

## Gaps, ranked

1. **PROVEN. A late cancel is not fenced at dispatch commit.**
   - Cancelling sets `workflow_runs.status='cancelled'` and leaves `approval_status`.
   - `commit_run_write_dispatch` (`20261128150000`, lines 208-211) checks only `approval_status`.
   - So a cancel committed after the worker's last approval read still sends the write.
   - Test: `backend/tests/db/test_nexus_n4_cancel_fence_pg.py`, strict xfail. It uses the real worker, RPCs and an independent receiver, and today `receiver.writes == 1`.
   - **Fix (Core):** the commit fence also refuses a run whose status is not dispatchable. This is a new migration and needs owner approval for production.
2. **Approver or trigger member revoked after approval.** Nothing at dispatch re-checks membership or role. Only `approval_status` is checked.
3. **Policy tightened after approval.** Required approvals and approve rights are resolved only at run creation (`workflows.py:2393`, `:2455`).
4. **The prospecting Smartlead path is a duplicate dispatcher.** It has no interrupt check, no commit fence, no provider idempotency key and no read-back (`prospecting_authorized_writes.py:63-72`). This conflicts with the N4 "no duplicate dispatcher" rule.
5. **Schedule-window idempotency is check-then-act.** `schedule_run_exists_for_window` is followed by a create, and no unique constraint was found. Writes still need per-run approval.
6. **Writes without a run have no provider idempotency by default** (`write_invoke_idempotency_enabled=False`): chat policy writes and react policy writes. Unverified end to end.
7. **Write authority runs in shadow mode by default** (`write_authority_mode="shadow"`). A caller that forgets to declare authority is logged and allowed.
8. **No regression guard for outbox replay.** No current handler writes to a provider, but no test locks that in.
9. **A disconnected connector at dispatch** for workflows and Plays is unverified. It fails only when credentials are fetched.

Other notes:
- Workflow approvals have no expiry.
- An unverified write step is stored as COMPLETED. Only the run rollup is downgraded.
- Whether CI runs every `tests/db/*_pg.py` file cited here is unverified.

## Verification of gaps 2–9 (Core head `4ae81ab8f`, 2026-12-13)

Method: an independent read-only verifier, with Nexus spot-checks of gaps 2 and 7.
- The gap 2/3/7/9 probes drive the real path from worker to handler to `invoke_tool`, with the ledger RPCs simulated. The RPC side of the evidence comes from reading the SQL.
- The gap 5 probe runs on real PostgreSQL 16.
- The probes demonstrate today's behaviour, so they are kept as Nexus evidence rather than committed as passing tests. Each fix lands with a failing-first test.

| Gap | Verdict | Evidence | Severity | Smallest fix |
|---|---|---|---|---|
| 2 Member revoked after approval | **CONFIRMED** | `commit_run_write_dispatch` (`20261128150000`, ~186–211) checks only `approval_status` / `required_approvals`, and `require_approved_authority_run` (`canvas_write_gate.py`) does the same. `remove_member` revokes nothing. The probe dispatched with the approver and the trigger user both removed. Also: non-Objective runs do not re-check earlier approvers at the final approval. | High, blocking | The fence requires that `triggered_by` and every counted approver are current members with `approve_writes`, or member removal/demotion revokes open approvals. **Migration: owner approval for prod.** |
| 3 Policy tightened after approval | **CONFIRMED** | Policy is resolved only at creation (`routers/workflows.py` ~2390 `resolve_policy`, ~2455 `required_approvals_for_definition`). Approval uses the stored `required_approvals`, and `approver_roles` is not enforced for non-Objective runs. Dispatch re-resolves nothing. | High, blocking | The fence also requires the stored `required_approvals` to be at least the current policy. Same migration as gap 2. |
| 4 Smartlead duplicate dispatcher | **PARTIAL** | Now `plays/prospecting_authorized_writes.py:63-72`, plus a second copy at `plays/prospecting_smartlead_enrollment.py:58-65`. Both send a raw `proxy_request` with no interrupt check, fence, idempotency key or read-back. Neither has a caller, and `smartlead.leads.enroll` is hard-denied. | Medium, blocking under the "no duplicate dispatcher" rule (latent) | Delete both modules, or route them through `invoke_tool` with run authority. Code only. |
| 5 Schedule window | **PARTIAL** | Check-then-create (`workflow_schedule_service.py` ~68–82 / ~152–170) with no lock and no window index, and three concurrent callers. `idx_workflow_runs_active_unique` blocks a duplicate only while the first run is `pending_approval`/`running`. The real-PG probe accepted a duplicate window once the first run was cancelled, paused, `awaiting_approval`, verifying or completed. Writes still need per-run approval. | Low–Medium | Partial unique index on `(org_id, schedule_id, parameters->>'schedule_window') WHERE trigger_type='schedule'`. **Migration.** |
| 6 Idempotency default off | **CONFIRMED** | `config.py` ~818–824 defaults to False, and the recorded prod flags say `false` (live value not verified). Chat and ReAct policy writes, and human/compensation writes, have only the in-process retry guard. Nothing dedupes across requests. | Medium | Turn on `WRITE_INVOKE_IDEMPOTENCY_ENABLED` or change the default. **Default change: owner decision.** |
| 7 Shadow mode | **CONFIRMED** | `config.py` ~798–801. `write_authority.py` logs `write_authority_violation` and returns. The probe showed an undeclared write passes in shadow and raises in enforce. Only `generated_image_tool.py` forces enforce. Run and autonomous writes have their own guard regardless of the mode. | Medium | Switch to `enforce` after reviewing the shadow logs. **Default change: owner decision.** |
| 8 Outbox replay guard | **CONFIRMED** (no live hole) | The 4 registered handlers (`domain_event_relay_scheduler.py` ~99–108) use no provider path. No test pins the handler set. | Low | A test that pins the handler set and fails if a handler reaches a provider path. Test only. |
| 9 Disconnected connector at dispatch | **CONFIRMED** | No connector check before the commit. The credential fetch then raises `ToolConnectorNotConnectedError`, which is turned into `outcome_uncertain`, and the ledger row is finalized as uncertain. Nothing was sent, but the run is fenced as "may have been applied" and needs reconciliation. | Medium | Check the connector and credentials before `commit_run_write_dispatch`. Code only. |
| Note: unverified step stored as COMPLETED | **CONFIRMED** | Step statuses have no unverified state (`workflows/constants.py`), and only the run rollup is downgraded. | Low | A `completed_unverified` status. Possibly a migration. |
| Note: CI runs `tests/db/*_pg.py` | **PARTIAL** | The files do run, but `requires_pg` skips silently except for about 9 named files. The gap 1 test is on the Nexus branch only. | n/a | Add the gap 1 test to Core's branch with the fix, and put it on the must-not-skip list. |

Not verified: the live production values of the two flags, whether `idx_workflow_runs_active_unique` exists in production, and end-to-end runs against real PostgREST.

## Status

N4 is **NOT CERTIFIED**. Gaps 1, 2, 3 (High) and 4 (latent duplicate dispatcher) are blocking. Gaps 5, 8 and 9 are confirmed fixes for Core. Gaps 6 and 7 are default changes that need an owner decision. The fixes belong to Core. Nexus re-reviews each one and turns every gap into a failing-first test.
