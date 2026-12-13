# Nexus N4: governed coordination, dispatch-path audit (2026-12-13)

**Scope:** the six real dispatch surfaces (chat, voice, agent/operator, Play, workflow, scheduled workflow) against six N4 requirements:
- **R1:** current authority is revalidated at dispatch.
- **R2:** cancel or revoke stops pending writes.
- **R3:** ambiguous commits are not blindly retried.
- **R4:** idempotency.
- **R5:** a verified provider outcome.
- **R6:** replay never implies approval.

**Method:** an independent read-only mapping pass, then Nexus verification. **Only gap 1 has been proven by Nexus with a real-PostgreSQL test.** Gaps 2–9 come from the mapping pass, are cited to code, and are not yet proven.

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

## Status

N4 is **NOT CERTIFIED**. Gaps 1–4 are blocking for N4. Gaps 5–9 are to be confirmed and then fixed or explicitly accepted by the owner. The fixes belong to Core. Nexus re-reviews each one and turns every gap into a failing-first test.
