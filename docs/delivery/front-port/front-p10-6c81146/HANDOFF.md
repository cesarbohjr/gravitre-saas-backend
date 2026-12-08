# Front handoff: every web decision keeps Core's answer (from 61015430f)

Release status: **open**. This package claims none of M1, M2 or M3. `fee2a2b` is unchanged.

| | Commit | Tree |
|---|---|---|
| Base: P9 head | 61015430f1c09f3f936393d9fcc159c8bc70bcb8 | 32599ed8664dcbc069ba4fb763b8427cd3a21a17 |
| 1 | 27a40ac58f45e143872c14d5adc44036b84dee74 "Assignments: decisions keep Core's answer and their workspace" | c09da8631abbe443ccb5a40111bdba219d933420 |
| 2 | 13f40e145aed266ad864b5683e0432c694f71449 "Home: the quick Approve reports Core's answer" | 679a6ddb929e03c0f5841bdbb809ce35cc274613 |
| 3 (head) | 6c81146f10cc74ce2779c24dd9952babb5048841 "Approvals: a failed refresh after Core's answer isn't an unconfirmed decision" | f6fdb9141fa928d5f3287453d93775a98955c9e6 |

- **Three commits, twelve files**, all in `apps/web` and `e2e/front-journey`. Pre- and post-image hashes are in `files.sha256`.
- **Verify:** `./verify.sh /path/to/clone-with-61015430f`. It changes no branch.
- **Order:** P7 → P8 → P9 → this package.

## Gaps found and closed

After P9, two more places sent approval decisions outside the shared rule.

| # | Gap | Fix | Proof |
|---|---|---|---|
| G1 | Assignment approve and reject threw a plain error, so a refusal (403) couldn't be told apart from no answer. Requests weren't pinned to a workspace. | `lib/demo-assignments.ts` throws `ApiError` with Core's status and takes the workspace scope | `assignment-decision-errors.test.ts`: 3 fail before, 4 pass after |
| G2 | The assignment review dialog showed the raw error after a timeout, and Approve and Reject stayed available | The dialog shows the shared notice with focus and disables both. The page keeps the notice after the dialog closes. "Approved" or "Rejected" appears only after Core answered. | `assignment-approval-unconfirmed.spec.ts`: fails before; 4 of 4 on desktop + phone after |
| G3 | Home's quick Approve always said "Approved. The agent is continuing.", wasn't pinned to a workspace, showed late answers after a switch, and said to try again on a timeout | Pinned to the workspace; reports Core's receipt (card kept when Core says it still needs approval); late answers dropped; the shared rule | `ai-native-approve.test.tsx`: 5 fail before, 6 pass after |
| G4 | **A flaw in P9's own code:** on the Approvals page and the Trust & Safety queue, a failed refresh *after* Core accepted the decision was treated as no answer | Core's answer stands; the queue refreshes again by itself | The new Trust & Safety case fails before, passes after. The same change on the Approvals page has no test of its own. |

**Also found while fixing G2:**
- If anything failed after Core answered, the decision was taken as unconfirmed. Sending the decision is now separate from showing its result, on the assignment page and on Home.
- Two existing assignment tests changed to match the new contract:
  - The decision is now sent with the workspace scope.
  - A refusal now carries a status. A bare error now means no answer.

Assignment receipts come from the job status Core returns (`queued` or `running`, `completed`, `paused`, `cancelled`, `failed`). None of them claims a verified result.

## Results by provenance (all mocked fixtures)

| Check | Result |
|---|---|
| Before-fix runs | `evidence/negative-controls/` (unit, rendered, refresh case) |
| Web Vitest (trust-safety, lib, gravitre, goals, runs, assistant, home, assignments, workspace isolation) | 259 files: **1,848 passed, 5 skipped** |
| Web `tsc --noEmit` / ESLint (changed files) | exit 0 / exit 0 |
| Production build | `next build` exit 0 |
| Full pinned front-journey suite (PW 1.61.1, CfT 149.0.7827.55, `next start` of the head) | **85 passed, 0 failed, 43 skipped by design** (P9's 81 plus 4 assignment cases) |

- **Screens:** `evidence/rendered/screens/`.
- **Not rerun:** desktop (no desktop change: 72 of 72), Rust.
- **Commit-level checks:** checks ran at the head only.

## Still open

- **The assignment detail read isn't workspace-keyed.** `GET /api/agent-jobs/{id}` uses the cache key `agent-job-{id}`. Decisions are now pinned, but the read is not. This is the next Front item.
- **Joined M1:** needs Codex's `cf743f2` replay package and the sanitized Goal-to-SLA trace. They are not in Claude's session.
- **AH, ID and SD:** not run. `M2-M3-ACCEPTANCE.md` now lists every web decision surface.
- **FRONT-007:** postlaunch.
