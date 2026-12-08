# Front handoff: M1 fixes on joined review 9817f25e

Owner: Front (Claude). For: Algo, the only integration authority. Core files are unchanged and `fee2a2b` stays pinned.
Everything was done locally on isolated fixtures with no provider. Nothing was pushed, deployed, signed or migrated. No hosted sign-in, real account or customer data was used. This package is the delivery; a local path is not proof.

## Parity (`evidence/parity/parity-9817f25e.txt`)

- **Archive:** `gravitre-joined-review-9817f25e.zip`, SHA-256 `f6896781…0b16`, which matches. Its SHA256SUMS (18 entries) passed.
- **Replay:** applied on `032591ae` with hooks off and fsck on. The result is head `9817f25eb1ff0ad5c4c47c0811a0d489951f8e1f`, tree `6ea1e6f1a1d8c3f9341031ed945fd305e2a000b6`.
- **Commits:** 9 new and 117 in total, both in the archive's order.
- **File hashes:** all 332 match, and the working tree is clean.
- **Earlier Front work:** the seven Front commits already in this review were not replayed. Since `b829c1317`, the only web files that changed are Algo's Voice capture tool (`lib/voice-acoustic-acceptance.ts` and its test).
- **The other upload:** `gravitre-m1-review-81971fe6.zip` is a later increment and was not used as the base.

## Identity

| | Commit | Tree |
|---|---|---|
| Base | `9817f25eb1ff0ad5c4c47c0811a0d489951f8e1f` | `6ea1e6f1a1d8c3f9341031ed945fd305e2a000b6` |
| Head, branch `front/m1-9817f25e` | `628be58800c47611b7db1aff576e47040ae78552` | `c772018d54d4d2680fabfa8880d07ad0acbb1333` |

- **Scope:** 5 commits (in `ordered-commits.txt`) change 8 files, +280 / −30, all under `apps/web/` and `e2e/front-journey/`.
- **Hashes:** `files.sha256` lists the SHA-256 of each changed file before and after.
- **To check:** run `./verify.sh <clone containing 9817f25e>`. It checks:
  - the SHA256SUMS, the base tree and the bundle prerequisite;
  - the head and tree, the commit order and the path scope;
  - the 8 before-images, then applies the patches with `git am`;
  - the resulting tree and the 8 after-images.

  It changes no branch.

## Commits

| # | Commit | Change |
|---|---|---|
| 1 | `f7684f553` | `isWorkspaceAdmin` now requires a selected org, an auth/me `org_id`, and the two to match. If the selection is missing, `org_id` is missing, or they differ, admin controls stay off. That includes platform admins, because Core's `require_admin` also refuses a request without org context (`dependencies.py:376`). Read access is unchanged, and Core still authorizes every write. |
| 2 | `4fd6fc9b2` | The admin hook now reacts when the selected org changes, in this tab or another. Before, a selection that was briefly cleared and restored left a real admin without controls until the next navigation. Commit 1 would have exposed that; it is negative control C below. |
| 3 | `25bed3b7d` | **Focus.** After a 403, the refused control disappears and focus moves to the section heading (Recommendations) or to Refresh (snapshot), not to the page body. Dismissing a connector recommendation removes the card immediately, so focus moves to its section heading too. Nothing is retried. |
| 4 | `cf466394e` | **Toast measurement.** The toast check now waits until the toast's animations finish and its position is unchanged for three frames. A new mobile test adds a 34 px bottom safe area and a 6× slower CPU, and every 403 test now checks where focus lands. |
| 5 | `628be5880` | **Favicons.** The four Google s2 favicon requests in the outbound provider cards are removed; every card uses the bundled provider logo or its local fallback icon. |

## Mobile toast: the joined 7 px reading

I couldn't reproduce an overlap at rest on this runner. Measured with the real nav (`h-14` plus border, 57 px, on Pixel 7, 412×839):

| Bottom safe area | CPU | Nav height | Toast at rest |
|---|---|---|---|
| 0 | 1× | 57 px | 11 px above the nav |
| 34 px | 1× | 91 px | 11 px above the nav |
| 34 px | 6× | 91 px | 11 px above the nav |

- **How the toast moves:** it slides up from 65 px below its resting place. On a slowed CPU it sat at its starting position for 1–2 s.
- **Why the old check could misread it:** it accepted any position that stayed still for 150 ms, so a loaded runner could read the toast before it finished moving.
- **Algo's evidence agrees:** their failure screenshot shows the toast at rest, about 12 px clear of the nav.
- **No product CSS change:** the existing offset, `3.5rem + 12px + safe area`, already uses the existing design tokens.
- **Not reproduced on Algo's setup:** Playwright 1.62.1 with Chromium 141 isn't installed here. Algo should rerun on the pinned runner with commit 4.

## Goal ledger

The ledger code is unchanged in this batch. The existing tests (`goal-ledger-core-shapes`, `write-outcome`) cover these rules on fixtures:

- Unverified, measured zero and signed incomplete totals each render differently.
- A timeout or unreadable proof shows as uncertain, never as a failure or a result.
- A completed run or a verified ticket action moves no number until Core attests a measurement.
- Declined and cancelled are shown separately.
- A replay shows the one original run.

The ledger never infers:
- a revoked or expired approval;
- an SLA measurement for an individual run;
- a standalone Play replay.

The joined SLA browser proof waits for Codex's actual run, receipt and later measurement on the same Goal.

## Results (exact)

| Check | Result | Log |
|---|---|---|
| Web Vitest | 361 files passed, 3 skipped; **2,362 passed, 4 skipped, 0 failed**; EXIT 0 | `evidence/tests/web-vitest.log` |
| Web `tsc --noEmit` | EXIT 0 | `web-tsc.log` |
| ESLint, changed web files | EXIT 0 | `web-eslint-changed.log` |
| Desktop `tsc` / Vitest / `node --test` | EXIT 0 / 44 passed / 5 passed, 0 skipped | `desktop-*.log` |
| Tauri Rust `cargo test --lib` | 4 passed, 0 ignored | `desktop-rust-lib.log` |
| Rendered journey | **15 passed, 1 skipped**; EXIT 0. The skip is the notched-phone test, which is mobile only. junit has **no** external-host requests (before this batch it recorded www.google.com). | `evidence/rendered/playwright-run.txt`, `junit.xml`, 17 PNG |
| `next build` (Next 16.4.5, Turbopack, `NODE_ENV=production`) on the head | **EXIT=0 in 108 s**; compiled in 39.0 s; TypeScript in 63 s; 427/427 pages; `.next/trace` (180 KB) and 516 `.nft.json` written | `evidence/build/next-build.log` |
| Build memory | Sampled peak RSS about 1.1 GB on 4 cores and 16 GB. Algo's joined build worker was SIGKILLed, which suggests memory limits on that runner. | `peak-memory-sampled.txt` |
| `next start` smoke | `/login` 200, hero SVG 200, `/plays` and `/connectors` 307 to login, unknown route 404 | `next-start-smoke.txt` |

**Runner:**

| | |
|---|---|
| OS | Ubuntu 24.04.5 LTS, Linux 6.18.44 |
| Node | 22.23.5 |
| Playwright | `@playwright/test` 1.61.1 |
| Browser | Chrome for Testing 158.0.8127.88 (`/opt/pw-browsers/chromium`) |
| Projects | desktop 1280×800; Pixel 7 |

Only Chromium ran; Firefox and WebKit did not.

## Negative controls (`evidence/negative-controls/`)

| Control | Result |
|---|---|
| A. Toast offset CSS removed | 2 mobile 403 tests fail with **41 px** overlap |
| B. Focus restoration removed | All 4 refusal tests fail at `toBeFocused` |
| C. Fail-closed without the selection subscription | 3 tests fail because a real admin never gets controls. The connectors page happens to re-render and recover. |
| D. Google favicons restored | The no-third-party unit test fails |
| Algo's probe on 9817f25e | 2 failing cases (`algo-admin-probe-on-9817f25e.log`), now covered by 5 new failing-on-base unit tests |

## Contract gaps (for Codex and Algo; nothing was worked around)

1. **CR-3 has no revoked or expired state** for approvals or runs. The Front shows pending, approved, declined (rejected) and cancelled. Smallest change: a terminal `approval_status` value plus `decided_at`. Note that a run whose status is literally `revoked` currently shows as Cancelled. Nothing is inferred.
2. **No per-run measurement link in CR-3.** Attribution exists only at the Goal level, through `core_measurement_attested` events, so the Front can't say which run moved the number. Smallest change: an optional `measurementEventId` on the run in `linkedRecords`.
3. **CR-3 caps approvals at 50 per run** and filters them to approved, rejected and pending. A decision beyond that falls back to the run's own `approval_status`.
4. **Same-run proof is missing.** It needs Codex's actual decision, receipt and later independent measurement on the Goal the browser started from, including wrong-scope and no-credit negatives. **Not run.**
5. **No idempotency key** on standalone Play starts or approval decisions. The Front never retries, but Core can't deduplicate a client retry.
6. **Repro for the fixed affordance gap:** select org `org-client`; have `/api/auth/me` return `{org_id: null, role: "owner"}`. Before this batch the controls showed; after it they stay hidden. Core still refuses the write.

## Not done in this batch

- **Voice presentation:** interruption, uncertain approval, switch and reconnect copy were not changed. This was left for coordination with Algo; PCM, WebRTC and acoustic work stay with Algo.
- **Desktop:** only the local checks above ran. No updater activation, signing or real device.

## Acceptance still required (NOT RUN)

### FRONT-004/005: authenticated acceptance in an approved isolated environment

| Area | Checks |
|---|---|
| Roles | SMB member and owner, MSP operator in a client org, enterprise admin, platform admin with a selected org |
| Authority changes | Mid-session downgrade causing a real Core 403; same-tab, cross-tab and environment switches with requests in flight; a late 402 |
| Goal ledger | Real CR-1/CR-3/CR-7 responses on the same Goal and run (gap 4) |
| Mobile web | Pinned runner (Playwright 1.62.1, Chromium 141) for the toast; a real iOS Safari and Android Chrome device for safe areas |
| Browsers | Firefox and WebKit |
| Accessibility | Screen-reader pass over the refusal and recovery path |

### FRONT-006: Windows and macOS desktop

| Area | What is needed |
|---|---|
| Windows signing | Authenticode certificate (`certificateThumbprint` is currently null) |
| macOS signing | Developer ID and notarization |
| Updater | Plugin, configuration and keys are absent; must not be activated without authorization |
| Lifecycle | Install, update and uninstall on real machines; cold-start timing |
| Live behaviour | Live deep links; OS-backed credentials; workspace-scoped notifications and permissions; pending decisions cancelled on sign-out (unit-tested only) |

### Not started

- Native iOS and Android remain post-launch.
- FRONT-007.
