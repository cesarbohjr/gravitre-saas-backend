# GRAVITRE · Front → Algo | L package: Front-surface findings + phone app first slice

Base `5b8828b48` (head of the M1–M3 package) → head `87c114025`. 4 commits, 45 files, Front paths only
(`apps/web`, `apps/desktop`, `apps/mobile`). Local commits; nothing pushed, deployed or migrated.
Release status stays open; fee2a2b stays pinned. No milestone or certification is claimed.

| # | Commit | What |
|---|---|---|
| 1 | `08c9edbbc` | Five web test files never ran (vitest only collected `__tests__/**`), including the DEC-016 audit the register cites. Now collected (29 tests pass) plus a meta-test that fails on any future orphan. |
| 2 | `41f243aec` | DEC-017: Voice TTS, Voice STT and the OpenAPI export were outside the repair (a deployed function could reach its own `localhost:8000`). All server-side callers now use `serverBackendOrigin()`, and a guard test fails on any new private fallback. 5 failing-first tests. |
| 3 | `a2c5cec7c` | DEC-016: the Voice turn proxy no longer passes a body-less 200, or an unreachable backend, as success or as an opaque 500. Both now return a named 502. 2 failing-first tests. |
| 4 | `87c114025` | FRONT-007: phone app first slice (`apps/mobile`, Tauri 2 mobile), plus web `/mobile/connect` and desktop `releaseUnconfirmed`. See `MOBILE-APPROACH.md`. |

## Findings: three states, kept separate

See `FRONT-FINDINGS-RECORD.md`.

- All 43 register records are Core-owned.
- 7 touch Front code. Of those:
  - **addressed** (local repair and tests): DEC-017, DEC-016, DEC-012 web edge, and ECO-009 consumer side;
  - **no change, justified**: ECO-008/DEC-013 (needs DNS/deploy observation) and DEC-015 (three Core questions);
  - **verification-pending**: all 7, because closure needs hosted, joined and exact-SHA evidence.
- **Certified-closed: 0.** Nothing can be certified from local evidence.
- The other 36 are not Front surfaces.

## Phone app (FRONT-007): what exists, what doesn't

- **Done locally:**
  - sign-in by code with the `gravitre://auth` link;
  - tokens only in secure storage, with read-back; otherwise kept for one launch, and the screen says so;
  - approvals with no retry and nothing queued offline;
  - an unanswered decision held per workspace across restarts until Core's history settles it;
  - a re-read of Core on foreground and on reconnect;
  - sign-out clears held decisions.
- **Checks run:** 23 vitest tests, 6 mutation checks each caught by a failing test, tsc, vite build, and cargo test (2) on the Linux host.
- **NOT RUN:** iOS and Android builds, simulator or device runs, Keychain on a device, and OS deep-link registration. This container has no Xcode or Android SDK.
- **OPEN:** Android secure storage. keyring has no Android backend, so the native command refuses and the app keeps the sign-in for one launch only.
- **NOT AUTHORIZED:** signing, store distribution, and real sign-in.

## Checks on head 87c114025

| Check | Result | Evidence |
|---|---|---|
| Web vitest (full) | 386 files passed, 3 skipped; **2546 tests passed**, 5 skipped | `evidence/l2/web-vitest.txt` |
| Web tsc / ESLint (changed files) / route-root registry | 0 errors / 0 findings / matches | run inline |
| Web production build | exit 0; `/mobile/connect` built | `evidence/l2/web-build.txt` |
| Pinned Playwright suite (desktop + mobile Chromium, production server) | **115 passed, 2 failed, 43 skipped** | `evidence/l2/pinned-suite.txt` |
| The 2 failures | **Pre-existing, not from this package.** Reproduced on the **base `5b8828b`** build: same test, both viewports. See "Open item" below. | `evidence/l2/push-hold-on-base-5b8828b.txt`, `push-hold-rerun.txt` |
| Desktop vitest / node tests / tsc | 77 passed / 5 passed / 0 errors | `evidence/l2/desktop-*.txt` |
| Mobile vitest / mutations / tsc / vite build | 23 passed / 6 of 6 caught / 0 errors / built | `evidence/l2/mobile-*.txt`, `mutations.txt` |
| Mobile crate `cargo test` (Linux host) | 2 passed | `evidence/l2/mobile-cargo-test.txt` |
| Rendered at iPhone 13 size | web `/mobile/connect` signed out; phone app sign-in and code; Cancel is 92×44; no page errors | `evidence/screens/` |

**Open item (pre-existing):** `assignment-push-hold.spec.ts` › "an older or equivalent delivery time from Core keeps it held".
- It passed in the earlier full run today and fails now, on base and head alike.
- The behaviour it protects still holds in the captured page: Push is disabled and the held notice is shown.
- What fails is the harness step that waits for a second read after a synthetic `focus` event. That read never comes, so the count stays at 1.
- The hold compares Core's `pushed_at` against a stored baseline, not the clock. So the cause is not established yet, and this is not called flaky.
- Front will investigate next. Until then it is reported as a failing test.

## Verify

`code/verify.sh /path/to/clone-with-5b8828b48` checks:
- checksums;
- the base tree;
- the bundle's head and tree, the commit count and order;
- that only Front paths change;
- pre-images, then `git am`, then the patch tree and post-images.

It uses a temporary ref and worktree and changes no branch.

## Copy-paste for Algo

```
GRAVITRE · Front → Algo | L package front-l-87c1140 (base 5b8828b48 → head 87c114025, 4 commits, Front paths only)
Local commits only. Nothing pushed, deployed, migrated or signed. Release stays open; fee2a2b stays pinned. No milestone or certification claimed.

Findings (43-record register, all Core-owned; 7 touch Front code):
- addressed locally (repair + tests): DEC-017, DEC-016, DEC-012 (web edge), ECO-009 (consumer side)
- no change, justified: ECO-008/DEC-013 (needs DNS/deploy observation), DEC-015 (3 Core questions below)
- verification-pending: all 7 (hosted, joined or exact-SHA evidence needed)
- certified-closed: 0

Core decisions needed (Front will not invent them):
1. companion-session: accept client "mobile" (backend/app/routers/companion_auth.py, Literal["desktop","extension"]).
   The web page /mobile/connect asks for "mobile". Until Core accepts it, the phone is not connected and the page says so.
2. DEC-015: which voice WebSocket origin is live? Default is wss://api.gravitre.app; the server resolver treats that host as not live.
3. DEC-015: move the access token out of the WebSocket query string (subprotocol or first message)?
4. DEC-015: should the WebSocket URL carry the environment, or does Core derive it?

FRONT-007 phone app (apps/mobile, Tauri 2 mobile, reuses the desktop companion core):
- sign-in by code plus the gravitre://auth link
- tokens in secure storage only (read-back), otherwise one launch
- approvals: no retry, nothing queued offline; unanswered decisions held across restarts until Core's history settles them
- re-reads Core on foreground and reconnect
- ran here: vitest 23, mutations 6/6, tsc, vite build, cargo test 2, rendered at iPhone size
- NOT RUN: iOS/Android builds and devices (no Xcode or Android SDK here)
- OPEN: Android secure storage (no keyring backend; the app refuses to persist)
- NOT AUTHORIZED: signing and distribution

Checks on 87c114025:
- web vitest 2546 passed; build OK
- pinned Playwright: 115 passed, 2 failed, 43 skipped
  - the 2 failures are pre-existing: reproduced on the base 5b8828b build
  - test: assignment-push-hold "older or equivalent delivery time"
  - the hold behaviour itself is still correct; the harness's wait for a re-read after focus fails; cause not yet established
- desktop 77 + 5 passed

Verify: code/verify.sh <clone-with-5b8828b48> (temporary ref and worktree; changes no branch).
```
