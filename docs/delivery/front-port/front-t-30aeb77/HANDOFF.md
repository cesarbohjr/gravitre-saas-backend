# Front handoff: front-t-30aeb77 (one scoped batch)

| | |
|---|---|
| **Base** | `90350498ca67ddfd44004f1da50c04bdbc461b93`, tree `c6eb563a5d67de3c63e765a9ba46d6f77393537b`. This is the head of `front-s-9035049`. |
| **Head** | `30aeb77c33ad164e682391e6348bb8008a8d333d`, tree `9f28eb07b6bacf76cb0dcb8e6253abb6620e1859`. |
| **Front branch** | `front/q-5b8828b`, local only, 10 commits ahead of the base. `apps/mobile` is untracked and stays out. |
| **Status** | Nothing pushed, deployed, signed, distributed or signed in to. No live provider, managed migration, customer data or production learning was used. Front is not certified, and M1, M2, M3 and release are not claimed. `fee2a2b` stays pinned. `105ae08cd` and draft PR #634 are treated as proposals. |
| **Joined review** | `95d2e7d` (tree `d6b38b39…`) is unreachable from Front. Joined status is **unverified**. Algo's `79ce705` captures are **not available**, so the consumer check used the untouched `2691874d8` captures. |

## Not replayed

- the accepted DEC-016 fix;
- the Push fix;
- the duplicate Push timing fix (`5d5172a6f`, `0a7b34bf6`, `7682d38a5`).

This batch shares **0 files** with those three commits.

## Four independently reviewable parts

| Part | Patches | Commits | What it is | Applies alone on the base | Applies without S (`1432900c1`) |
|---|---|---|---|---|---|
| **A. M1 harness** | 0001 | `319f61ad7` | One Goal, workspace, environment UUID, run and receipt across every stage; source provenance; WebSocket refusal; UTC/Vancouver kept separate | yes (3 files) | no: it edits S's harness |
| **B. Desktop QA isolation** | 0002–0004 | `70196e370`, `8d47a688e`, `7ed0eb314` | Test flake fix; restore only a session made for this build's profile; release-feed contract tests; Windows/macOS runbook | yes (5 files) | yes |
| **C. Capability map** | 0006 | `26560bced` | FRONT-002: owners, "nothing certified", T-batch evidence | yes (1 file) | no: S created the map |
| **D. QA evidence** | 0005, 0007–0010 | `9e3e478b2`, `424599351`, `5efd2dece`, `610565912`, `30aeb77c3` | MSP and federation route cases; FRONT-001 comparisons; screenshot baselines and engine projects; T4 verification, paired performance check and QA matrices | yes (61 files) | yes. Baselines were rendered with S's `28d470bed`. |

Evidence for the independence columns: `evidence/t5-parts-independence.txt`. Each part was applied alone, and every file it touches equals the head's copy.

**Dependency order for a full replay:** `front-s-9035049` (if not already applied), then 0001 → 0010 in order. Inside a part, keep the patch order. Between parts there is no ordering requirement on the base.

Full SHAs, in order:
```
319f61ad7c9a8faff8e2639c2cd5e9719331cb4b  A
70196e370019b622be53e42f9d375d5106270db7  B
8d47a688ef24d89b27a9e73304823b3b1ac14814  B
7ed0eb3144a225cd93126def2ceffe7b380960c4  B
9e3e478b28db1614799e21d45a693f20749b753b  D
26560bcedfd5afca44d4cf0d89bb99efca6a18cd  C
4245993518df13ea4da5d9617235d3b5e18b5341  D
5efd2dece9ade9a5af6d8432783217e1def97e27  D
61056591202c7eb167593dd894ed4899ddd02694  D
30aeb77c33ad164e682391e6348bb8008a8d333d  D
```

### Package contents (`code/`)

- **Bundle:** `gravitre-front-9035049-to-30aeb77.bundle` (ref `front/t-30aeb77`, sha256 `118dc995…93e4b6`).
- **Patches and diff:** 10 patches and `combined.diff`.
- **Hashes:** `files.sha256` (70 pre- and post-images) and `SHA256SUMS`.
- **`verify.sh`:**
  - **Allowed paths:** `apps/web/`, `apps/desktop/`, `e2e/front-journey/`, `playwright.front-journey.config.ts`, the five named `docs/delivery/FRONT_*.md` records, and `docs/delivery/front-001-contrast/` and `front-t4-evidence/`.
  - **Base-only run** (on a clone holding only the base): all checks OK (`evidence/t5-verify-base-only.txt`):
    - checksums;
    - base and tree;
    - bundle prerequisite, head and tree;
    - 10 commits in order;
    - paths;
    - 70 pre-images;
    - patch tree;
    - 70 post-images.

## A. M1 harness (`319f61ad7`)

**What changed:**
- **Every stage:**
  - one run, Goal, workspace and environment;
  - `scope.environment` must be Core's environment UUID;
  - a Voice body's `environmentId` must match the stage.
- **Captures:**
  - a captureId reused inside a stage is refused;
  - so is a request captured twice;
  - stages must be in time order.
- **Replay receipt:** the after-replay Voice receipt must equal the after-attestation one.
- **Provenance:** every capture needs `context.requestId` and `context.recordedBy` recorded at source, plus `context.transport`.
- **Clock:** a fixture declares `timeZone` (`UTC` or `America/Vancouver`), and every `capturedAt` must be on that clock, so the two runs can't be merged.
- **WebSocket refusal:** when Voice is a WebSocket, the wrong-workspace refusal must be the socket's real answer. The source is `pipecat_voice.py`:
  - an error frame with `error_class` `forbidden` or `auth`;
  - close code `1008`;
  - nothing after it;
  - no HTTP status.
- **Missing fields:** each message names the field and its producer.
- **`m1OutcomeProof`:** reports the outcome pattern separately from capture validity.

**Tests:**
- **Red:** `evidence/t1-red.txt`, 12 failed of 34.
- **Green:** `t1-green.txt`, 50 passed and 1 skipped across 3 files, with `tsc` 0. The new cases include "false pass 4", with 12 cases: wrong Goal, wrong receipt, mismatched environment, reused capture, missing stage, no request ID, HTTP status on a WebSocket, wrong close code, and the clock mix-up.

**Consumer check on the untouched `2691874d8` captures** (`t1-consumer-check-2691874d8.txt`):
- The outcome is proven from the Goal bodies: **unknown → 1 credit → +0 on replay**.
- **No stage verifies.** Missing fields and their producers are in `M1-CAPTURE-FIELDS.md`.
- Front added no fields and marks nothing green.

## B. Desktop QA isolation (`70196e370`, `8d47a688e`, `7ed0eb314`)

### `70196e370`: test flake fix
A pre-existing flake, about 0.7%: the random storage UUID could contain "acc". The test now checks the stored session's fields instead of a substring. 40/40 repeat runs pass.

### `8d47a688e`: profile check before any restore
`restoreSession(profile = BUILD_PROFILE)` checks the stored session against the build's profile **before** reading tokens:
- **QA:** the session's API origin must equal the profile's.
- **Production:** the session must pass the production allowlist.
- **Profile error** (missing or mismatched): returns null and touches nothing.
- **Session made for the other profile:** its metadata and keychain entry are removed, and it isn't restored.

**Existing safeguards:** StartupGate already blocks sign-in, release metadata and requests until the profile agrees with the native identity. This commit closes the one path left: a stored session from the other profile.

**Tests (`qa-isolation.test.tsx`, 13):**
- zero `fetch` and zero native calls when the profile is missing or mismatched;
- correct QA and production profiles keep separate origins, `gravitre-qa://` vs `gravitre://` callbacks, and keychain services.

**Unchanged:** the microphone entitlement and the deep-link, approval and offline tests.

**Results:**
- **Red:** 5 failed (`t2-red.txt`).
- **Green:** vitest 101/101, `tsc -b` 0, node 11/11 and cargo `secrets` 3/3 (`t2-green.txt`, `t2-cargo-secrets.txt`, `t4-desktop.txt`).

### `7ed0eb314`: release feed and runbook

**Release-feed contract tests:**
- the feed has every field the app reads;
- `package.json`, `tauri.conf.json` and `Cargo.toml` versions agree;
- the app is not older than `minimumSupported`;
- no in-app updater is configured.

**Updater and version-feed gap:** the published feed is 0.3.0 and the app is 0.4.1. It's recorded as a release step, not fixed here.

**Runbook (`docs/delivery/FRONT_006_DESKTOP_RUNBOOK.md`):** exact Windows and macOS build, install, update, rollback and uninstall steps.

**Open:** real-device, signing and notarization results.

## C. FRONT-002 capability map (`26560bced`)

- **Owner rows:** every one of the 16 capability sections has one.
- **Certification line:** says nothing is certified.
- **Source line:** says the joined review is unreachable.
- **Evidence:** cites the T-batch tests.
- **Coverage, each mapped to routes, roles and gates, visible states, evidence and owner:**
  - Chat, Voice and Agents;
  - Plays and Nexus;
  - connectors and approvals;
  - outcomes, reporting, billing and entitlements;
  - MSP isolation and enterprise federation;
  - desktop and responsive web.

## D. QA evidence

### `9e3e478b2`: MSP and enterprise route cases
Rendered route cases for MSP clients (4) and enterprise federation (3), desktop and phone.

They cover:
- denied actions;
- cross-tab and same-tab workspace switches;
- a late list;
- a stale accept answer that is never announced in the new workspace;
- pending state shown truthfully;
- one call per refusal.

A page-side observer catches toasts that come and go before the final check. Removing the post-answer guard fails the switch case on both projects (`t3-fed-mutation.txt`). No product change was needed. The SMB journey is unchanged and green.

### `424599351`: FRONT-001 annotated comparisons
Before/after boards for the three 28d470bed contrast fixes, with axe measuring each:

| Fix | Before | After |
|---|---|---|
| Amber pills | 2.01 | 5.42 |
| Run detail "None recorded" | 2.94 | 5.45 |
| Enterprise small text | 3.43 | 5.38 |

**Design approval: PENDING**, separate.

### `5efd2dece` and `610565912`: screenshot baselines
16 reviewed baselines: a fixed clock (2026-12-09T12:00Z), seeded `Math.random` (20261209), fixed viewports, and `next start` renders. They reproduced exactly on a second run.

Firefox and WebKit projects are opt-in (`FJ_ENGINES=all`).

### `30aeb77c3`: T4 verification and QA matrices
`FRONT_T4_VERIFICATION.md`, the paired performance spec, and `FRONT_QA_MATRICES.md`.

## Build-backed results (details: `docs/delivery/FRONT_T4_VERIFICATION.md`)

**Build:** `next build` at `5efd2dece`, from a clean tree. BUILD_ID `bYwOdAocs2oqYEPF--C-A`; `.next/trace` was collected. Later commits change only tests and docs.

**Server and backend:** `next start` on port 3003. There is no backend; fixtures only.

| Engine | Passed | Failed | Skipped |
|---|---|---|---|
| Chromium (desktop + Pixel 7) | **179** | 0 | 51 |
| Firefox (desktop) | **62** | 8: visual baselines not established for this engine | 45 |
| WebKit (desktop) | **62** | 8: visual baselines not established for this engine | 45 |

- **Accessibility:** axe WCAG 2.2 A/AA had 0 serious or critical violations on all three engines.
- **Web unit, type and lint:** vitest 2541 passed / 5 skipped, `tsc` 0, eslint 0 errors.
- **Paired performance** (vs `90350498c`, 9 alternating pairs, cold contexts):
  - Timing differences are within noise.
  - JS is +19.4 KB on three pages, coming only from the fixture-harness shot registry, not from customer routes.
- **Not run:** human usability, VoiceOver/NVDA and hosted-by-role testing. The preregistered matrices with exact prerequisites are in `FRONT_QA_MATRICES.md`.

**A dev-server run doesn't count toward these results.** The route cases were iterated on the dev server and then rerun against `next start`.

## Skips

| What | Why |
|---|---|
| `perf-paired` and `front-001-contrast-comparisons` | On demand; run separately and recorded. |
| `responsive-cases` | Desktop Chromium only, by design. |
| Firefox/WebKit phone projects | Not defined. |
| Firefox/WebKit baselines | Not established. Playwright wrote unreviewed images, which were deleted. |
| Hosted, devices, signing | See "Owned elsewhere". |

## Rollback

| Part | How to roll back |
|---|---|
| **A** | `git revert 319f61ad7`. The harness goes back to the S rules; no runtime code depends on it. |
| **B** | `git revert 7ed0eb314 8d47a688e 70196e370`. Desktop goes back to the S behavior, which restores any stored session that passes the allowlist. Reverting removes no stored data. |
| **C** | `git revert 26560bced` (documentation only). |
| **D** | `git revert` any of `30aeb77c3 610565912 5efd2dece 424599351 9e3e478b2`. They are tests and docs only. Reverting `5efd2dece` also removes the Firefox/WebKit opt-in; revert it together with `610565912`. |
| **Whole batch** | Reset the integration branch to `90350498c`. |

There are no migrations, data changes or deploys to undo.

## Owned elsewhere: not closed here

| Item | Owner |
|---|---|
| Durable Push reconciliation (per-attempt record) | Core (Codex) |
| DEC-015 Voice WebSocket contract | Core / Algo |
| Joined Core evidence: same-run Goal and Voice capture with the `M1-CAPTURE-FIELDS.md` fields; joined acceptance | Algo / Core |
| E01–E24 source recovery | its existing owner |
| Deployed routing checks (`/health` `git_sha`, hero SVG, `/plays` 307) | Algo / release owner |
| Hosted roles, human usability, screen readers | Release owner / QA |
| Signed Windows/macOS, notarization, devices, updater key, feed publishing | Release owner |
