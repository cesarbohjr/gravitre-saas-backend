# Front handoff: make the governed outcome legible (FRONT-004/005/006)

Owner: Front (Claude). For: Algo, the only integration authority. Core files are unchanged.
Everything was done locally with no provider. Nothing was pushed, deployed, migrated, signed or distributed, and no hosted acceptance ran. This package is the delivery. A local path or a private artifact URL is not proof.

## Identity

| | Commit | Tree |
|---|---|---|
| Base (batch `gravitre-joined-batch-032591ae.zip`, parity already verified) | `032591ae920196a77c26b2561c646636d051c00e` | `568b7f5b2c99c5961e2e4b7a5ec5659a00624384` |
| Head, `front/governed-outcome-032591ae` | `b829c13178730db70b928c758ed9e88e5e610dfa` | `1933c0733e3b8f1e08dba3673175ee2789edf3ab` |

- The pin on `fee2a2b` is untouched.
- 7 commits (listed in `ordered-commits.txt`) change 22 files: +1271 / −53.
- Every changed path is under `apps/web/`, `apps/desktop/`, `e2e/front-journey/` or `playwright.front-journey.config.ts`.
- `files.sha256` holds the pre- and post-image SHA-256 of each changed file. A `-` means the file did not exist before.
- To check and apply: `./verify.sh <clone containing 032591ae>`. It checks the SHA256SUMS, the base tree, the bundle prerequisite, the head, the tree, the commit order, the path scope and the pre- and post-images. It also runs `git am` in a temporary worktree and confirms the tree is identical. It changes no branch.

## Commits

| # | Commit | What changes | Contract it follows |
|---|---|---|---|
| 1 | `95f905833` | Only workspace admins see Dismiss on connector recommendations. A 403 shows a truthful message, re-reads the role and puts the card back. Nothing is retried. | Core `require_admin` |
| 2 | `42eff6a7d` | A late 402 "plan required" is attributed to the org/environment the request was **sent** with. A 402 from another workspace (switched in the same tab, another tab, or an environment switch) no longer opens the current workspace's upgrade prompt. | Request headers `x-org-id` / `x-environment` |
| 3 | `75dfc4693` | Record snapshot, Scan audit data and Dismiss in the enterprise command center show only for an admin of the **selected** workspace, as confirmed by the server: `/api/auth/me` `role` for the matching `org_id`, or `platformAdmin`. A role in another org no longer counts. A 403 keeps read access, removes the controls after the role is re-read, and is not retried. | `backend/app/auth/dependencies.py:371` `require_admin` |
| 4 | `b9cde03aa` | A rejected approval (`approval_status: "rejected"`, run `cancelled`) shows as **Declined** in the Goal ledger, with the copy "Nothing more runs. A declined decision is never retried." | CR-3 `objective_execution_scope`, `workflows.py:3027/3206` |
| 5 | `02b02d758` | Toasts sit above the mobile bottom nav, so refusal messages are readable on phones. | Gen 2 accessibility |
| 6 | `abe44471c` | Rendered Playwright journey on isolated fixtures (below). | — |
| 7 | `b829c1317` | Desktop test: signing out cancels the pending approval POST, clears the stored session and ignores a late poll. | Desktop session |

Unchanged on purpose:
- The ledger never shows SLA or Goal progress for a completed run or a verified ticket action until a `core_measurement_attested` event exists. A verified run reads "Action confirmed in the source system. The goal's number moves only when Core measures the outcome."
- Measured zero, unknown (`verifiedOutcomes: null`) and signed incomplete totals each render differently.
- Replay keeps one original run, and uncertain writes are never retried automatically.
- No Front measurement logic, confidence, impact or personalization was added. Recommendations remain advisory.

## Tests, all on the head tree (`apps/web` is byte-identical at `abe44471c` and `b829c1317`)

| Check | Result | Log |
|---|---|---|
| Web Vitest | 360 files passed, 3 skipped. **2,344 tests passed, 4 skipped, 0 failed.** EXIT 0 | `evidence/tests/web-vitest-head.log` |
| Web `tsc --noEmit` | 0 errors, EXIT 0 | `evidence/tests/web-tsc.log` |
| ESLint on changed web files | clean, EXIT 0 | `evidence/tests/web-eslint-changed.log` |
| Desktop `tsc` | EXIT 0 | `evidence/tests/desktop-tsc.log` |
| Desktop Vitest | 44 passed, EXIT 0 | `evidence/tests/desktop-vitest.log` |
| Desktop `node --test` | 5 passed, EXIT 0 | `evidence/tests/desktop-node-test.log` |
| Tauri Rust `cargo test --lib links` (deep links / wrong workspace) | 4 passed, EXIT 0 | `evidence/tests/desktop-rust-links.log` |
| Rendered journey (Chromium desktop 1280×800 + Pixel 7) | **14/14 passed** | `evidence/rendered/playwright-run.txt`, `junit.xml` |

New unit tests and how many fail on the old 032591ae code:

| Test file | Tests | Fail on old code |
|---|---|---|
| `billing-late-402-scope` | 5 | 4 |
| `use-org-admin-selected-workspace` | 5 | 5 |
| `goal-ledger-core-shapes` (labelled LOCAL FIXTURE) | 8 | 3 |
| `enterprise-command-center-admin` | 4 | — |
| `connector-recommendations-dismiss` | 4 | — |

Journey negative controls:
- With the 032591ae role logic, 3 tests fail: `evidence/negative-controls/journey-on-032591ae-logic.txt`.
- Without the toast offset, 2 mobile tests fail because the toast overlaps the nav by 41px: `journey-without-toast-offset.txt`.

## Production build

- Command: `next build` (Next 16.4.5, `NODE_ENV=production`), with placeholder public env and no provider or Core reachable. Run on `abe44471c`, whose `apps/web` matches the head.
- Result: **EXIT=0 in 111 s.**
  - Compiled in 39.0 s.
  - TypeScript finished in 67 s.
  - 427/427 static pages generated.
  - Page optimization finalized.
- Trace collection: `.next/trace` (180 KB) was written, along with **516 `.nft.json`** output-file traces.
- Next 16 does not print a separate "Collecting build traces" line.
- Full log: `evidence/build/next-build.log`.

Smoke test under `next start`:

| Route | Status |
|---|---|
| `/login` | 200 |
| `/illustrations/hero-plays.svg` | 200 |
| `/plays` | 307 (redirects to login when logged out) |
| unknown route | 404 |
| `/e2e/shots/goals` | Renders the not-found fallback (`NEXT_HTTP_ERROR_FALLBACK;404`, no fixtures) but answers **HTTP 200** |

The `/e2e/shots/goals` status is an existing streaming behaviour of `notFound()` in that layout. This delivery did not cause it. It is reported as a nit (F-3).

## Rendered evidence (`evidence/rendered/`, desktop and mobile)

| Area | Screenshots |
|---|---|
| Goal ledger | `goal-ledger-unmeasured`, `goal-ledger-measured-zero`, `goal-ledger-signed-incomplete` |
| SMB connectors | `connectors-member-no-dismiss`, `connectors-owner-403-recovered` |
| Enterprise and MSP | `enterprise-admin-controls`, `enterprise-admin-403-read-only`, `enterprise-msp-client-denied` |

- The journey blocks every host other than localhost. One host was attempted: `www.google.com`, for the connector favicons (F-1). It is recorded as an `external-host-blocked` annotation in junit.
- **All data is isolated local fixtures in the existing CR-1/CR-3/CR-7 response shapes.** No invented route, field, receipt or successful result. This is not proof of the joined Codex journey.

## Core contract blockers (route to Algo, not worked around)

| ID | Blocker |
|---|---|
| C-1 | CR-3 has no **revoked** or **expired** approval/run state. The Front can show pending, approved and declined (rejected) truthfully. It cannot show "revoked" until Core emits it. |
| C-2 | CR-3 filters approvals to approved/rejected/pending and caps them at 50 per run. Other states and overflow are not visible, so the ledger says "Open the run to see the decision" rather than inferring one. |
| C-3 | There is no per-run link to a measurement. Attribution exists only through `core_measurement_attested` events at the Goal level, so the Front cannot say which run moved the number. |
| C-4 | Codex's joined receipt and measurement proof is not available. Goal → Play → approval → run → Goal ledger has been checked against the contract with local fixtures only. Algo verifies the joined journey. |
| C-5 | Goal lifecycle actions (pause, archive, close) have no Core route. The Front shows none. |
| C-6 | Standalone play starts and approval decisions have no idempotency key. Already reported. The Front never retries them, but Core cannot deduplicate a client retry. |

## Findings (not fixed here)

| ID | Finding |
|---|---|
| F-1 | `components/connectors/outbound-provider-cards.tsx` loads Google s2 favicons from a third party, which raises privacy and offline concerns. Bundled icons are suggested. |
| F-2 | The desktop docs mention a Tauri updater, but `tauri-plugin-updater` is not in `Cargo.toml` and `tauri.conf.json` has no updater config or public key. |
| F-3 | The production `/e2e/shots/*` route answers 200 with a not-found body instead of a 404 status. It is gated and serves no fixtures. |

## Still needs authenticated, isolated acceptance (NOT RUN)

- Real SMB, MSP and enterprise roles on gravitre.app or an isolated hosted environment, with admin and non-admin users, including a mid-session role change that produces a real Core 403.
- A real Core 402 arriving late across a workspace or environment switch.
- Plays production acceptance (`plays-production-acceptance.yml`). It needs a dispatch and production secrets.
- Firefox and WebKit. Only Chromium ran.
- The joined Codex receipt and measurement journey (C-4).

## Remaining gates

| Gate | What is open |
|---|---|
| FRONT-004 / FRONT-005 | Authenticated isolated acceptance above. Certification after Algo verifies the joined journey. |
| FRONT-006 (Tauri desktop) | Verified here locally: session and logout, wrong-workspace deep links, approvals and notifications through the store tests, and offline recovery. Still open: Windows Authenticode certificate (`certificateThumbprint` is null); macOS Developer ID and notarization (no identity); the updater (F-2, plugin and signing keys absent); install, update and uninstall on real Windows and macOS; cold-start timing; live deep links; real-device notifications and permissions. No signing was done, and native mobile was not started. |
| FRONT-007 | Not started (post-launch). |
| P27-01, ECO-008, DEC-013, DEC-019 | Core-owned in the Master Plan. Not touched. |

Not verified: the Executive Command Centre page needs a ChatGPT login and could not be read from here. This work follows the Master Plan at `7e9dd32c` and the prompt.
