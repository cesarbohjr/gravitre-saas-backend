# Front handoff: front-s-9035049 (only the work Algo asked for)

**Base:** `1432900c19fb314f96f75859db007981bc853b4e`, the previous Front head.

**Head:** `90350498ca67ddfd44004f1da50c04bdbc461b93`, tree `c6eb563a5d67de3c63e765a9ba46d6f77393537b`.

**Status:** Front is not certified, and M1, M2 and M3 are not claimed. Nothing was pushed, deployed, signed or distributed. `fee2a2b` stays pinned.

## What isn't replayed

Algo verified these are already integrated in the private joined review `95d2e7d`:
- the DEC-016 empty-stream fix (`5d5172a6f`);
- the Push hold fix (`0a7b34bf6`);
- the Push test timing change (`7682d38a5`).

**They are not recommitted here.** The four commits below sit on top of `1432900c1` only because that's where Front's tree is. Each touches only files those three commits don't, so they also apply where those fixes are already integrated. See "Applies without the integrated commits" below.

Native mobile isn't reopened, and `apps/mobile` isn't in this package.

## Commits, in replay order

| # | Commit | Subject | Depends on |
|---|---|---|---|
| 1 | `fa4fb61c8…` | M1 harness: a Voice result must name this run's Goal and receipt | `c96316b04` (the harness it extends) |
| 2 | `b94cff3f3…` | Desktop: a package whose build profile doesn't match it won't start | `31ecfd596` (QA profile) |
| 3 | `28d470bed…` | Accessibility: axe WCAG 2.2 checks on fixture pages, and the contrast failures they found | — |
| 4 | `90350498c…` | FRONT-002: capability-to-experience map for web and desktop | — (documentation) |

Full SHAs:
```
fa4fb61c8ef7b716dc95496dbe7f868ef8dcfadc
b94cff3f367a8194a5e61588043ecdf53359ea4c
28d470bedd3912ab0a242a93bb6fffb1d2913b2e
90350498ca67ddfd44004f1da50c04bdbc461b93
```
The package is in `code/`: a git bundle (`refs/front-delivery/front-s-9035049`), 4 patches, `combined.diff`, pre/post-image hashes and `verify.sh`. `verify.sh` allows only `apps/web/`, `apps/desktop/`, `e2e/front-journey/` and `docs/delivery/FRONT_002_CAPABILITY_MAP.md` to change. It passed on a clone that holds only the base commit (`evidence/s6-verify-base-only.txt`): checksums, bundle prerequisite, head, tree, 4 commits in order, 17 pre-images, patch tree and 17 post-images all OK.

## 1. M1 harness: Goal and receipt binding

**Gap Algo found:** a Voice result for the right run and workspace still verified when it named the wrong Goal or receipt.

**Fix:** each answer kind (task state, execute response, result readout) is now read for the Goal and receipt it states, from the same places as its run ID. A stage is refused when any of these is true:
- a stated Goal isn't the originating Goal;
- a stated receipt isn't one the **same stage's** Goal response records for this run, so a receipt claimed before measurement fails;
- an answer at any stage names no Goal;
- an answer after attestation or after replay names no receipt.

The missing field is named in the report.

**Field names:** these are the ones Core's Goal response already uses (`objectiveId`/`goalId`, `receiptId`, in camel or snake case). Front adds no Core field. `M1-CAPTURE-FIELDS.md` lists every field the harness reads, and what Algo's current Pipecat capture lacks.

**Red/green**
- Red: on the previous harness, 6 of the 7 new cases fail; the positive control passes (`s1-red.txt`).
- Green: 32 passed and 1 skipped, together with `m1-consumer-view.test` (`s1-green.txt`). The skip is the `M1_JOINED_FIXTURE` test.

## 2. Desktop QA package: no production fallback at startup

**Gap Algo found:** a QA package built without `VITE_GRAVITRE_PROFILE` read its profile as production.

**Fix 1: the QA config always builds the QA profile.** `tauri.qa.conf.json` now runs `pnpm build:qa` (`vite build --mode qa`), and `vite.config.ts` sets `VITE_GRAVITRE_PROFILE=qa` in that mode.
- The QA bundle contains `{VITE_GRAVITRE_PROFILE:"qa"}`; the production bundle has no profile, which means production (`s2-bundle-profile.txt`).
- The QA origins are still required.

**Fix 2: `StartupGate` checks the package at startup.** It reads the packaged identifier with Tauri `getIdentifier` (allowed by `core:default`) and renders the app only when the identifier matches the build profile. Otherwise it shows "This build can't start" with the reason, and nothing else renders: no store, no deep links, no requests. Cases that block:
- a QA package with production settings;
- a production package with QA settings;
- an unknown identifier;
- an identity that can't be read;
- a profile error.

**Red/green**
- Red: 7 of 7 gate tests fail on the previous source (`s2-red.txt`), and the config test fails on the previous config (`s2-red-config.txt`).
- Green: vitest 88/88, node tests 7/7, `tsc -b` clean, and vite builds pass in both modes (`s2-green.txt`).

**Unsigned Linux .deb at `b94cff3f3`** (an identity check, not distribution; QA origins are placeholders):

| Artifact | SHA-256 | Package / binary |
|---|---|---|
| `Gravitre_0.4.1_amd64.deb` | `ba3d150321f41b562db3e3fa8541d30e87fb9508d44711fb44433aa4f50d81b3` | `gravitre`, `/usr/bin/gravitre-desktop` |
| `Gravitre-QA_0.4.1_amd64.deb` | `fe2dc414888267a0fb8e2301f04bd14c6f5ea54d313df3a930fd9fcda5675e5c` | `gravitre-qa`, `/usr/bin/gravitre-desktop-qa` |

The QA build log shows `Running beforeBuildCommand 'pnpm build:qa'` (`s2-tauri.txt`).

## 3. Accessibility: axe checks and the failures they found

**New spec:** `e2e/front-journey/accessibility-axe.spec.ts` runs axe-core with the WCAG 2.0, 2.1 and 2.2 A and AA rules.
- It covers 16 fixture pages across SMB, MSP and enterprise personas, on desktop and phone.
- It fails on any serious or critical violation.
- **No dependency is added.** axe-core 4.11.4 is the copy `eslint-plugin-jsx-a11y` already pins through `eslint-config-next`.

**Red:** on the previous build, 6 contrast failures (3 pages × 2 projects; `s3-axe-explore.txt`, details in `s3-axe-dump.txt`).

The same red run also had 2 failures on the assistant page. Those were the spec's own assumption that every page has an h1, not a product fault: with the float flag on, the assistant opens as a window over the current page, and its heading is an h2 by design. The spec now waits for that heading.

**Fixes**, using existing tokens:

| Element | Before | After |
|---|---|---|
| Amber status pills (Play results pending, activity attention, workflow task/approval) | `#e2a33a` on its tint, 2.01:1 | `--g-approval-bright`, 5.42:1 |
| Run detail "None recorded" | 2.94:1 | `muted-foreground`, 5.46:1 |
| Enterprise Command center small text (updated time, weights, axis, foot note) | `--gs-faint`, 3.43:1 | `--gs-muted`, 5.38:1 |

**Green:** see "Exact-build verification".

axe finds only part of WCAG. WebKit, Firefox, screen readers and human review are **NOT RUN**.

## 4. FRONT-002 capability map

`docs/delivery/FRONT_002_CAPABILITY_MAP.md` maps 16 capabilities to:
- routes on web and desktop;
- role gates;
- UI states and claims;
- evidence, by kind.

Its status labels are Implemented, Partial, Gated and Unsupported. Nothing is certified. Role claims that weren't verified in source are marked as such.

## Exact-build verification at head

The web build and runs below were made at `447166649`, the head before the capability map's source line was amended. `90350498c` differs from it only in two lines of `docs/delivery/FRONT_002_CAPABILITY_MAP.md`; its `apps/web`, `e2e` and `apps/desktop` trees are identical, so these results hold for the head.

| Check | Result | Evidence |
|---|---|---|
| `next build` (fixture env, traces on) | exit 0 in 167 s; compile 103 s, TypeScript 56 s; 427/427 pages; BUILD_ID `vt5ZNkZrdq6KhVwGQgnNH`; server `.nft.json` traces present | `s5-build.txt` |
| Pinned Playwright suite against `next start` of that build | 149 passed, 0 failed, 43 skipped (250 s); no `[WebServer]` lines, so no dev server was used. Includes the 32 new axe cases, all green | `s5-pinned-suite.txt`, `s5-next-start.txt` |
| HTTP smoke of that build | `/`, `/login`, `/desktop/connect`, `/download`, hero SVG: 200; `/plays`, `/goals`, `/workflows`, `/schedules`, `/approvals` logged out: 307; Voice turn with no backend: 502 "Voice service unavailable" | `s5-smoke.txt` |
| Web vitest | 2527 passed, 5 skipped | `s5-web-vitest.txt` |
| Web `tsc` | exit 0 | `s5-web-tsc.txt` |
| Web ESLint | 0 errors, 204 warnings (none new; the 2 in `workflow-card.tsx` predate this batch) | `s5-web-eslint.txt` |
| Desktop vitest, node tests, `tsc -b`, vite both modes | 88/88, 7/7, clean, pass (at `b94cff3f3`; desktop tree unchanged at head) | `s2-green.txt` |

**One suite run is invalid and isn't counted.** A server left over from exploration still held port 3003 on the earlier build, so the new `next start` failed with EADDRINUSE and the suite ran against the old build. Its logs are kept in `evidence/INVALID-stale-server/`. The old server was stopped and the suite rerun on a fresh server; that rerun is the result above.

This is a local Chromium pass. It doesn't close the joined web build timeout, which is Algo's.

## Applies without the integrated commits

Checked on a simulated Algo tree: `5b8828b48` + `c96316b04` + `31ecfd596` + `1432900c1`, **without** `5d5172a6f`, `7682d38a5` and `0a7b34bf6` (`s4-independence.txt`).
- All four commits apply. (The check ran with `447166649`; `90350498c` changes only the same new documentation file.)
- They share 0 files with the three integrated commits.
- The resulting contents of the files they touch equal the head's.

So Algo can cherry-pick these four onto a tree where those fixes arrived by another route, with no conflicts and nothing replayed.

## Not closed by this package

| Item | Owner | What's needed |
|---|---|---|
| Joined same-run Goal/Voice capture with the fields in `M1-CAPTURE-FIELDS.md` | Algo / Core | Goal, receipt and capture context on the Voice answer, for one run, at all three stages |
| Joined web build timeout | Algo | Front's local `next build` at this head took 167 s (compile 103 s, TypeScript 56 s). Front's local Chromium pass doesn't close the joined build. |
| Durable Push reconciliation | Core (Codex) | A per-attempt record |
| DEC-015 WebSocket contract | Core / Algo | An approved contract |
| Hosted roles, human usability, WebKit/Firefox/screen readers | Release owner / QA | Authorization, accounts, engines |
| Signed Windows/macOS, real devices, updater key, real QA origins | Release owner | Certificates, notarization, devices |
