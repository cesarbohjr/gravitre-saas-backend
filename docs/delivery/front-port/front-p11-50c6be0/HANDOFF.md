# Front handoff: the assignment page reads and writes in its own workspace (from 6c81146f1)

Release status: **open**. This package claims none of M1, M2 or M3. `fee2a2b` is unchanged.

| | Commit | Tree |
|---|---|---|
| Base: P10 head | 6c81146f10cc74ce2779c24dd9952babb5048841 | f6fdb9141fa928d5f3287453d93775a98955c9e6 |
| 1 (head) | 50c6be0115afe77d37c8da2b1aa0e126f8159d61 "Assignment page: workspace-pinned read, held push, honest edit errors" | d1f3fd13df574a982dca2d3e2a981119cf4ccebd |

- **One commit, seven files**, all in `apps/web` and `e2e/front-journey`. Pre- and post-image hashes are in `files.sha256`.
- **Verify:** `./verify.sh /path/to/clone-with-6c81146f1`. It changes no branch.
- **Order:** P7 → P8 → P9 → P10 → this package.

## Gaps found and closed

P10 left the assignment read open. Reading the page again found two more writes outside the rule.

| # | Gap | Fix | Proof |
|---|---|---|---|
| H1 | The read `GET /api/agent-jobs/{id}` wasn't pinned to a workspace, and its cache key `agent-job-{id}` was shared across workspaces | Sent with the workspace scope; cache key `["agent-job", id, workspace]` | Unit: request and key carry the workspace |
| H2 | Any failed read fell back to a local demo assignment. A 403 or 404 from Core was shown as a plausible assignment, and a timeout as "not found" | Fallback removed. 403 shows "No access", 404 shows "Assignment not found", no answer shows "Couldn't load this assignment" with Retry. A failed refresh still keeps the last assignment Core returned, with the existing notice. | Unit (5 cases incl. the keep-cache control) and rendered 403 on desktop + phone |
| H3 | Push writes to an external destination. On a timeout it said "Push failed" and offered Push again; a Core answer of `ok: false` was called a failure too. It wasn't pinned. | Pinned. No answer, or `ok: false`, holds Push with a focused `role=status` notice: "may or may not have been delivered. Check {destination} before pushing again." Nothing is retried. A refusal says "Nothing was pushed" with Core's reason, and Push stays available. | Unit (4 cases) and rendered on desktop + phone, with a refusal control |
| H4 | The deliverable edit wasn't pinned | Pinned; refuses to send after a workspace switch. Errors use the shared save wording: a refusal says nothing was changed, no answer says it can't confirm whether it was saved. The editor stays open with the draft. | Unit (4 cases) |

`ok: false` is treated as unconfirmed, not failed, because Core's answer says the destination didn't confirm; it doesn't say nothing was delivered.

**Changed existing test:** `assignment-goal-details.test.tsx` "does not report a successful push when the destination returns ok:false" now expects the held state rather than a "Push failed" toast, and the scope argument.

## Results by provenance (all mocked fixtures)

| Check | Result |
|---|---|
| Before-fix runs | `evidence/negative-controls/`. Unit: 15 of 18 fail before (the 3 that pass are edit-wording cases the previous save path already handled). Rendered: 6 of 6 fail before, including the refusal control, whose old copy was "Push failed". |
| Web Vitest, full suite | 372 files: **2,444 passed, 5 skipped** |
| Web Vitest, targeted (lib, assignment pages) | 136 files: 986 passed |
| Web `tsc --noEmit` / ESLint (changed files) | exit 0 / exit 0, no warnings |
| Production build | `next build` exit 0 |
| Full pinned front-journey suite (PW 1.61.1, CfT 149.0.7827.55, `next start` of the head) | **91 passed, 0 failed, 43 skipped by design** (P10's 85 plus 6 read/push cases) |

- **Screens:** `evidence/rendered/screens/`.
- **Not rerun:** desktop (no desktop change), Rust.
- The P10 handoff gave 1,848 for a selected set of Vitest folders; 2,444 is the whole web suite.

## Still open

- **Push idempotency is Core's.** The Front won't push twice after an unconfirmed push, but a reload clears the hold. Whether Core dedupes a second push for the same deliverable is a Core contract question for Algo.
- **`getLocalAssignment`** is still exported from `lib/demo-assignments.ts` with no callers. It's left in place so this package removes behaviour only, not API.
- **Joined M1:** needs Codex's `cf743f2` replay package and the sanitized Goal-to-SLA trace. They are not in Claude's session.
- **AH, ID and SD:** not run.
- **FRONT-007:** postlaunch.
