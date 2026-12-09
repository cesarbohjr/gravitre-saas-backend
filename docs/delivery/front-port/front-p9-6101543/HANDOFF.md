# Front handoff: no second approval decision after an unconfirmed answer, on every surface (from 1f11e5b42)

Release status: **open**. This package claims none of M1, M2 or M3. `fee2a2b` is unchanged.

| | Commit | Tree |
|---|---|---|
| Base: P8 head | 1f11e5b427e8d0c63a5e1ca1d8dd523dcc0bf3be | 88b388ec880b79be23b30d7226e6ef989b3efbe9 |
| 1 | 999875209e17dc6dd44793f5b12fa9c4c6bb9405 "Trust & Safety: no second decision after an unconfirmed answer" | 353630e3f11a115e089a0feaeb5c688f2cdf8c89 |
| 2 (head) | 61015430f1c09f3f936393d9fcc159c8bc70bcb8 "Runs: no second approval decision after an unconfirmed answer" | 32599ed8664dcbc069ba4fb763b8427cd3a21a17 |

- **Two commits, six files**, all in `apps/web` and `e2e/front-journey`. Pre- and post-image hashes are in `files.sha256`.
- **Verify:** `./verify.sh /path/to/clone-with-1f11e5b42`. It changes no branch.
- **Order:** P7 (`d6ddf0bb5`), then P8 (`1f11e5b42`), then this package.

## Requirements closed

P6 (`97c0ef811`) added the M1 rule to the Approvals page: when a decision gets no answer from Core, nothing is retried and no second decision is offered. The same person could still decide again from two other surfaces.

| # | Requirement | Where | Proof |
|---|---|---|---|
| R1 | One shared rule for unconfirmed decisions | `lib/approvals/unconfirmed-decisions.ts`; the Approvals page now uses it, with no change in behaviour | P6's rendered approval spec still passes (in the full suite) |
| R2 | Trust & Safety queue: no second Approve or Reject after an unconfirmed answer | `components/trust-safety/trust-safety-approvals.tsx` | `trust-safety-unconfirmed-decision.test.tsx`: 4 fail before the fix, 5 pass after |
| R2b | The Approve in a new-request toast, created before the decision, sends nothing | The rule reads live state, not a copy held by an older render | The same file: 1 fails with state-only reads, passes with the fix |
| R3 | Run page execute approval held | `app/(app)/runs/[id]/page.tsx` | `run-approval-unconfirmed.spec.ts`: fails before the fix, passes on desktop + phone |
| R4 | Run page in-graph approval (single and batch) held | The same page; the batch panel is disabled too | The same spec: single and batch fail before the fix, pass after |
| R5 | Checks, package | This package | See below |

**On every surface:**
- **No answer from Core** (timeout, lost connection, a 5xx, or an answer withheld after a workspace switch):
  - The page says, in place: "Gravitre didn't get an answer about your decision, so it may or may not have gone through. Reload to see what was recorded before deciding again." It uses `role="status"` and receives focus.
  - Approve, Reject and the batch controls are disabled.
  - No error or success toast is shown, and nothing is retried.
- **A refusal Core answered** (for example a 403) stays a refusal, and the controls stay available.
- **Not changed:** Core's records, the approved design, Goal and Play destinations, approval authority, and the desktop app (it already had this rule).

## Results by provenance (all mocked fixtures)

| Check | Result |
|---|---|
| Trust & Safety unit test before the fix | 4 fail, 1 pass, the refusal control (`evidence/negative-controls/trust-safety-unit-before-fix.txt`) |
| Toast-action case with state-only reads | 1 fails (`evidence/negative-controls/stale-toast-action-before-ref.txt`) |
| Rendered run-page spec before the fix | Execute, single and batch fail for the right reason: one decision call, no notice. The control passes (`evidence/negative-controls/run-page-rendered-before-fix.txt`). The first batch attempt failed on a test locator, which was then fixed; both runs are recorded. |
| Rendered run-page spec after the fix (dev server) | 8 of 8: desktop and phone, 4 cases each |
| Web Vitest (trust-safety, lib, gravitre, goals, runs, assistant, workspace isolation) | 249 files: **1,806 passed, 5 skipped** |
| Web `tsc --noEmit` / ESLint (changed files) | exit 0 / exit 0 |
| Production build | `next build` exit 0 |
| Full pinned front-journey suite (PW 1.61.1, CfT 149.0.7827.55, `next start` of the head) | **81 passed, 0 failed, 43 skipped by design** (P8's 73 plus 8 run-page cases) |

- **Screens:** `evidence/rendered/screens/`.
- **Not rerun:** desktop (no desktop change since P6: 72 of 72), Rust.

## Still open

- **Joined M1:** needs Codex's `cf743f2` replay package and the sanitized Goal-to-SLA trace. They are not in Claude's session.
- **AH, ID and SD:** not run. `M2-M3-ACCEPTANCE.md` updates the Approvals row to cover all three surfaces.
- **FRONT-007:** postlaunch.
