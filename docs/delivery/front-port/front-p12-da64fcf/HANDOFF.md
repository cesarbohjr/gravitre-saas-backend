# Front handoff: an unconfirmed push stays held until Core settles it (from P11 head 50c6be011)

Release status: **open**. This package claims none of M1, M2 or M3. `fee2a2b` is unchanged.

| | Commit | Tree |
|---|---|---|
| Base: P11 head | 50c6be0115afe77d37c8da2b1aa0e126f8159d61 | d1f3fd13df574a982dca2d3e2a981119cf4ccebd |
| 1 (head) | da64fcfb801d78d0882c2e4cfbb94e7a02485caa "Assignment push: an unconfirmed push stays held until Core settles it" | c5f41c524bb2c7199eaa891ce6c9f14758e73775 |

- **One commit, six files**, all in `apps/web` and `e2e/front-journey`. Pre- and post-image hashes are in `files.sha256`.
- **Verify:** `./verify.sh /path/to/clone-with-50c6be011`. It changes no branch. If your base differs, `./check-preimages.sh /path/to/checkout` reports file by file.
- **Order:** P7 → P8 → P9–P10 (`front-p9-p10-1f11e5b-6c81146`) → P11 (`50c6be011`) → this package.

## Why

Algo's review of P11 asked for this: Core has a generic duplicate-write guard but no assignment-level guarantee that a second push returns the first one's result, so an uncertain push must stay held until Core reconciles it, not become retryable after a reload. In P11 the hold lived only in page memory.

Reading Core's `push_job_deliverable` while fixing that also showed a **flaw in P11**: Core answers **409** when it records a push as `outcome_uncertain` ("may have gone through… check before pushing again"), and the Front classifies 409 as `existing`, not `uncertain`. P11 would have shown "Nothing was pushed" for a push that may have been delivered.

## What changed

| # | Behaviour | Proof |
|---|---|---|
| J2a | The hold is written **before** the push is sent, per user, workspace and assignment (`lib/assignments/push-hold.ts`, browser storage). A reload, a crash mid-flight, a sign-out and sign-in, or another tab still finds it. | Unit: reload after no answer, reload mid-flight, another tab. Rendered: reload after a 504 on desktop + phone. |
| J2b | Released only by Core: a confirmed push; a refusal; a request that never left the browser; or Core's job record showing a delivery (`pushed_at`) newer than the one it had when the held push was sent. Nothing expires it, and the Front never releases it itself. | Unit and rendered: released when Core records a delivery, with "Last pushed to HubSpot on …"; control: kept when Core's record is unchanged. |
| J2c | Core's own `push_status: "outcome_uncertain"` holds Push on load, even with nothing remembered in this browser (another device or person). | Unit. |
| J2d | A 409 is read against Core's job record before it is called a refusal. `outcome_uncertain` holds Push; a block (not approved, rejected, not ready) says "Nothing was pushed" with Core's reason; an unreadable record holds. | Unit (3 cases) and rendered (uncertain + block control) on desktop + phone. |

The comparison uses only values Core wrote (`pushed_at` before and after), never the browser's clock.

## Results by provenance (all mocked fixtures)

| Check | Result |
|---|---|
| Before-fix runs (P11's page, new tests) | Unit: 8 of 10 fail, the 2 controls pass. Rendered: 6 of 8 fail on the right assertion (no notice after reload, Push not held, notice not focused after the 409); the 2 block controls pass. `evidence/negative-controls/`. |
| Web Vitest, full suite | 373 files: **2,459 passed, 5 skipped** |
| Web `tsc --noEmit` / ESLint (changed files) | exit 0 / no warnings in `apps/web` (the e2e spec is outside ESLint's base path) |
| Production build | `next build` exit 0 |
| Full pinned front-journey suite (PW 1.61.1, CfT 149.0.7827.55, `next start` of the head) | **99 passed, 0 failed, 43 skipped by design** (P11's 91 plus 8 push-hold cases) |

- **Screens:** `evidence/rendered/screens/`.
- **Not rerun:** desktop (no desktop change), Rust.

## For Core (routed to Algo; no Core file changed)

1. **No way out of `outcome_uncertain`.** Core only leaves it on a later successful push, which the Front now never sends. A held push therefore stays held until Core gains a reconcile step: someone confirms in the destination, and Core records `sent` or `not_delivered` with who confirmed it. Until then the Front has nothing honest to release it with.
2. **Core doesn't block a second push itself.** `delivery_block_reason` doesn't look at `push_status`, so another client, or this one with cleared storage, can push again after `outcome_uncertain`.
3. **The same 409 means two things.** "Blocked" and "outcome uncertain" share 409; the Front tells them apart only by re-reading the job. A distinct status or an error code in the body would remove that read.
4. **A push that never reached Core leaves no record.** If the request is lost before Core sees it, the browser hold is the only trace. Clearing site data removes it.

## Still open

- The four Core items above.
- **Joined M1:** needs Codex's `cf743f2` replay package and the sanitized Goal-to-SLA trace.
- **AH, ID and SD:** not run. **FRONT-007:** postlaunch.
