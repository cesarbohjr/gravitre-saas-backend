# Gravitre Front delivery: Gen 2 Goals and Plays, workspace isolation, uncertain execution, desktop and link safety

For Algo, through the founder. This folder is the complete set of Front changes not yet in Algo's candidate. It doesn't depend on any private link or on this session's files.

- **Base (prerequisite):** `4ae2a4bb5251e008ec1c9f7adde7123740fea192`, the canonical source.
- **Head:** `6934f6a494d8769a3d7eb7d0059716c1fe00f271`, tree `95689c116467318a1e29713176f1a8e09f94d783`.
- **Scope:** 13 commits, 82 files, all under `apps/web` and `apps/desktop`. No Core, backend, migration, CI or deployment files.
- **Not done:** nothing was pushed, deployed, migrated or signed.
- **Date:** 2026-12-08.

## Replay

Option 1, the bundle:

```
git fetch gravitre-front-4ae2a4bb-to-6934f6a49.bundle front/gen2-port:refs/front-delivery/bundle
```

Option 2, the patches, on any tree that matches `4ae2a4bb`:

```
git am patches/*.patch
```

To check everything at once, run `./verify.sh /path/to/clone`. It checks:
- `SHA256SUMS`;
- the bundle's prerequisites, head and tree;
- the patch series' tree on a temporary worktree;
- every changed file's post-image against `files.sha256`.

**Verified here.** On a clean clone at `4ae2a4bb`, the bundle and `git am` of the 13 patches each produce tree `95689c11…`, identical to the head.

**Not verified:** Algo's candidate `fee2a2b` and the Core review `4262e4e67`. Neither commit is reachable from this session; GitHub returns "No commit found" for both. Algo needs to run the replay on `fee2a2b`. A conflict there would most likely be in `apps/web/lib/api.ts`, `lib/fetcher.ts` or `app/(app)/plays/page.tsx`.

## Files

| File | Bytes | sha256 |
|---|---|---|
| `gravitre-front-4ae2a4bb-to-6934f6a49.bundle` | 143124 | `0f38c7a0f16195e491fde522a94d7adc8963e281b0500f09a4fb41c4159ee757` |
| `patches/0001-fix-web-restore-the-two-failing-Front-checks-on-the-.patch` | 2729 | `58611110b8c56b396e9d206ddd9674614b15a04d1dcdcd0868401ba021d9369e` |
| `patches/0002-feat-goals-CR-1-CR-3-CR-7-client-contracts-and-a-led.patch` | 27978 | `21fe9ea5301242d3d74a333827b1be25e07851dcf7ab0d6b22dc9340b488e301` |
| `patches/0003-feat-goals-Goal-detail-on-Core-s-linked-records-for-.patch` | 71085 | `5e2835a87d88558c435ef37f4873909e73b695c26daaafa21e053f4ac71ee816` |
| `patches/0004-feat-goals-Gen-2-Goals-overview-on-CR-1-CR-3-scoped-.patch` | 100281 | `0a420d69abc9442f71d309fdee715fad913b1fc391bfb6cd0b42b985169b024d` |
| `patches/0005-fix-goals-signed-incomplete-totals-and-unsuccessful-.patch` | 26761 | `db3f8412e6d36a72296951877a91eb27eb47d598044094518bdbb31b9e068dd6` |
| `patches/0006-fix-goals-overview-never-counts-an-incomplete-total-.patch` | 8320 | `3ef4721e9322d368f596c6a3b85415445b2410a7a9d75c585b967c36237806b2` |
| `patches/0007-feat-plays-Gen-2-My-plays-on-the-candidate-Plays-pag.patch` | 48917 | `e717a22344b6dd8868c85ec1fae135aca5374f5bcb5ea7051250cdf301a70eb6` |
| `patches/0008-feat-plays-Top-recommendations-on-the-candidate-Play.patch` | 78092 | `aab84dc67d4a78807abf852649d8d4c66fa45fbe85146879c91e92535d9aa8d4` |
| `patches/0009-Front-bind-remaining-Plays-evidence-and-goal-reads-a.patch` | 33913 | `6c7f829d04f800cf1feb94cb9e1377e272949e76cc84e4f0fc3cfc4e4a5987d9` |
| `patches/0010-Front-never-present-an-uncertain-write-as-a-confirme.patch` | 39434 | `bf420d5dcda6f4481cc9bb4be233e1849e9291911627dbad6df4fe0111f771c6` |
| `patches/0011-Front-drop-and-remount-workspace-data-on-any-org-or-.patch` | 17373 | `ad1bc087981567c876dffa32f2250b0e90f404acb6dd376606338ca50f29369f` |
| `patches/0012-Desktop-safe-links-offline-decisions-unconfirmed-app.patch` | 38606 | `55b44b8ef914e2b7410175bc5b80f42638f7f681a73fb8658d710333982c425e` |
| `patches/0013-Front-native-link-gate-narrower-desktop-capabilities.patch` | 19675 | `64dde900605afbbc4b29940957498ec4cea45fdaae179a72bfb844f609957fc7` |
| `files.sha256` | 12346 | `6a901364b478bc63cdc1cdbecfb6c61cbfe7640d0326123057c5ed6fd2d2806a` |
| `ordered-commits.txt` | 2088 | `96e379476844053283c84f38c49af6732060172e37e32288c84b2f7467aefe7c` |
| `verify.sh` | 1851 | `98e9083d7917ce9becc7c2d2b60b140fd8801b0ace426eaa694fc8a556629c24` |

`SHA256SUMS` covers every file in this folder except itself.

## Ordered commits

| # | Commit | Tree | What it does |
|---|---|---|---|
| 1 | `6d127ae04` | `aaa647ec` | Restores the two Front checks that failed on the common source. |
| 2 | `018dff4d5` | `106d3524` | Client contracts for Core's goal, measurement and linked-record reads (CR-1, CR-3, CR-7), and a ledger built only on Core's linked records. |
| 3 | `435365902` | `ef8ff6cb` | Gen 2 Goal detail for Core-measured goals. |
| 4 | `1e3784889` | `a4efa769` | Gen 2 Goals overview, scoped to the active workspace. |
| 5 | `01082023c` | `27540dd3` | Ledger repair: an incomplete signed total is never shown as a lower bound, and a zero is never inferred from an unsuccessful result. |
| 6 | `a99f524e0` | `cb3a68d1` | The overview never counts an incomplete total as moved. |
| 7 | `784edf75b` | `69ea35ce` | Gen 2 My plays, scoped, with a verified-results history. |
| 8 | `f9b1a8ad3` | `53a092b9` | Top recommendations tab, advisory only, with a label audit. |
| 9 | `33dc02802` | `d48eef02` | Scopes the remaining Plays, evidence and goal reads and writes. |
| 10 | `de7f401a1` | `6cb3771b` | Uncertain-execution repair. |
| 11 | `bb7618c96` | `e7499c78` | App-wide workspace and environment boundary. |
| 12 | `8e63d8b3a` | `894b543a` | Desktop: safe links, offline decisions, unconfirmed-approval recovery, update policy. |
| 13 | `6934f6a49` | `95689c11` | Native (Rust) link gate, narrower desktop capabilities, safe links in answers, and web handling of workspace-tagged links. |

## What this delivers

### Product rules held throughout

- **Goals:** they stay the customer-facing destination. Objectives aren't linked from the product.
- **Top recommendations:** advisory only. They never start, set up or approve anything.
- **Labels:** each one names its real basis, one of "Goal plan", "Evidence in your systems" or "Library suggestion". There is no engine-branded confidence, no invented impact estimate and no personalization claim. Where Core gives no estimate, the text says "No impact estimate. It doesn't claim this play will cause a change."
- **Progress:**
  - Verified business progress is shown only where Core verified an outcome.
  - A confirmed action is shown as an action, not as progress.
  - An incomplete total is shown as incomplete.

### App-wide workspace and environment isolation (commits 9 and 11)

- **Scoped reads.** Every customer-data read added or touched in the Gen 2 work is keyed by the workspace identity and sent with its scope:
  - Goals, Plays and Top recommendations;
  - evidence recommendations and their handoff readback;
  - Home play results;
  - connector usage;
  - objective progress;
  - the assignment goal list.
- **The boundary.** `WorkspaceBoundary` sits below `AuthProvider` in `components/app-providers.tsx`. It wraps every provider and page that holds workspace data. When the selected org or environment changes, in this tab or another, it:
  - clears every SWR entry, which also makes SWR discard answers to requests that started before the switch;
  - remounts the subtree before paint, so no component state, provider state (notifications, entitlements, AI workspace) or late response from the old workspace can render in the new one;
  - revalidates, so remounted views fetch again for the new workspace;
  - for a change made in another tab, also drops this tab's in-memory org and environment copies, so request headers follow it.
- **Other surfaces.** The boundary covers every surface on the audit list: Home approvals, metrics, agents and results; Intelligence investigation and evidence; external datasets; connectors and usage; goals and assignments; plays and workflows; approvals and execution drawers. Most of those reads are still unscoped, but they go out for the workspace selected at send time. The boundary drops everything cached under the old workspace on every change.
- **AI conversation storage.** The thread id and its cached messages are stored per workspace. Unscoped ids from before are dropped.
- **Writes.**
  - Scoped writes are refused before sending if the workspace changed.
  - The goal wizard saves to the workspace it was opened in.
  - Core remains the only authority on what a request may do.

### Uncertain-execution repair (commit 10)

`lib/write-outcome.ts` classifies every write that didn't return a success:

| What the Front knows | How it's detected | What the person is told |
|---|---|---|
| Not sent | The scope check failed before transmission (`WorkspaceChangedError`, `sent: false`) | "Nothing was sent, because your workspace or environment changed." |
| Confirmed refusal | Core answered with a 4xx other than 408 or 409 | "Gravitre refused this request, so no play was started. Reason: …" |
| Existing request | Core answered 409 | "A play request for this recommendation already exists. Check its status below instead of sending another." |
| Uncertain | Timeout, lost connection, 5xx, or an answer withheld after a workspace switch (`sent: true`) | "We couldn't confirm whether the play started. Don't send it again: check its status below or in Plays first." |
| Confirmed result | Core answered 200 | Core's own receipt |

- **Where it applies:**
  - starting a play from the evidence sheet and from the overview drawer;
  - approval rules, role permissions and approver changes;
  - goal promotion;
  - the Intelligence analysis run.
- **"Not started" or "Nothing was changed" only after a refusal.** That wording now appears only when the request was never sent or Core refused it.
- **After an uncertain or existing answer:**
  - the request button is held;
  - the recommendation's recorded handoffs are re-read, and "Check status" or "Open in Plays" is offered;
  - the existing handoff readback is the execution identity the person reconciles against.
- **Settings:** a save with an unknown result re-reads the setting instead of restoring the old value, and offers no "Try again".
- **No automatic retries.** Nothing retries a write automatically, and a test asserts exactly one request.

### Desktop (commit 12)

- **Safe links.** Every link goes through `src/lib/links.ts` before it reaches the OS:
  - paths open on the session's web app, tagged with `ws` and `env`;
  - absolute links must be https (http only for localhost) and carry no username or password;
  - `javascript:`, `file:`, `data:`, `gravitre:` and other schemes are refused with a message;
  - in-app anchors can never navigate the app window.
- **Offline.** An approval or rejection made while offline is not sent, and the person is told so. Feeds still refresh when the connection returns.
- **Approval recovery.** An approval or rejection Core didn't confirm is kept per workspace (`src/lib/recovery.ts`) and settled only from Core's decision history. A request that still shows as waiting is mentioned once and kept, because Core may still be processing the earlier request. Nothing retries.
- **Workspace-safe notifications.** A native notification is dropped if the workspace changed or the person signed out while the permission prompt was open. When the person has more than one workspace, notifications name the workspace.
- **Updater preparation.** `src/lib/update.ts` validates the release file and decides between "current", "available" and "required", and it drops an unsafe release-notes link. It never downloads or installs anything. No signing keys, signing or distribution were touched.
- **Credentials.** OS credential storage is unchanged.

### Link safety and workspace-tagged links (commit 13)

- **Native gate.** `open_web_deep_link` in `src-tauri/src/links.rs` repeats the TypeScript rules in Rust, so a caller that skips the page's gate still can't open anything else:
  - a path opens on the web app; an unsafe `GRAVITRE_APP_BASE` falls back to `https://gravitre.app`;
  - absolute links must be https (http only for localhost or 127.0.0.1);
  - usernames, passwords, backslashes, control characters, whitespace and bad ports are refused.
- **Narrower capabilities.** The page no longer holds `shell:allow-open` or `store:default`; it never used either. Links reach the OS only through the gated Rust command.
- **Links in answers.** An answer's Markdown link renders as a link only if it would open safely. Otherwise only its label is shown.
- **Web handling of desktop links.** A link carrying `ws` and `env`:
  - matching the current workspace: the tags are removed from the address and nothing else changes;
  - for another workspace the person belongs to: a notice says so and offers "Switch to {workspace}";
  - for a workspace they aren't a member of: the notice says so, and that nothing from it is shown;
  - for a different environment only: the notice names it.
  Nothing switches on its own, and the notice adds no authority of its own. Core still decides what the person may see.

## Regression evidence

The table below was run on head `8e63d8b3a`; the step 10 runs on head `6934f6a49` follow it. Full output is in `evidence/test-results.txt`.

| Check | Result |
|---|---|
| Web typecheck | 0 errors |
| Web ESLint on every changed file | 0 errors; 4 existing unused-variable warnings in `lib/api.ts` |
| Web Vitest | 350 files, 2,301 tests pass, 4 skipped |
| Focused regressions: cross-workspace, cross-environment, cross-tab, stale response, uncertain execution, idempotent 409 | 6 files, 43 tests pass |
| Desktop typecheck | 0 errors |
| Desktop Vitest | 5 files, 41 tests pass |
| Desktop node tests | 5 pass |
| Rendered axe (Playwright with axe-core) on My plays, Top recommendations, Goal detail and Goals overview, at 1440, 1100 (My plays) and 390 px, light and dark | 0 violations, no horizontal overflow |

About the rendered checks:
- Screenshots and results are in `evidence/rendered/`. They use fictional fixture data.
- Two kinds of console noise come from the development server, not from this change:
  - Vercel analytics CSP errors;
  - in dark mode, a React warning about the theme provider's inline script.

**Step 10, on head `6934f6a49`:**

| Check | Result |
|---|---|
| Web typecheck | 0 errors |
| Web ESLint, whole app | 0 errors (warnings only, all existing) |
| Web ESLint, changed files | 0 problems |
| Web Vitest | 351 files, 2,306 tests pass, 4 skipped (adds 5 link-notice tests) |
| Desktop typecheck | 0 errors |
| Desktop Vitest | 6 files, 43 tests pass (adds 2 answer-link tests) |
| Desktop node tests | 5 pass |
| Rust `cargo test --lib links` | 4 pass |

**Not run:**
- Authenticated UI on gravitre.app or a preview, with real roles.
- Plays production acceptance (no production secrets or `workflow_dispatch`).
- The desktop app as a built Tauri binary on real Windows or macOS devices.
- Signed packaging (not authorized).
- A rendered (Playwright and axe) check of the new link notice. Its behaviour is covered by unit tests only.

None of these is claimed as passing.

## Remaining Core dependencies

1. **Idempotency on play starts.** `POST /api/intelligence/overview/evidence-recommendations/{id}/play-runs` and `POST /api/plays/{key}/runs` take no idempotency key. On 409 they return no existing handoff or run id. The Front can say "already exists" but can't link to the exact run. Requested: accept a client key, and return the existing `handoffId` and `playRunId` with a replay flag.
2. **Approval decisions.** Same request: an idempotency key and a replay flag, and history rows that name who decided. The desktop settles unconfirmed decisions only from history.
3. **The joined MSP journey and Goal lifecycle.** The positive MSP journey (confirmed Goal → sealed run → dispatch → readback → receipt → SLA measurement) and Goal lifecycle and activity events are needed before the Front can present them. The Goals screens currently show only what CR-1, CR-3 and CR-7 return.
4. **Billing status.** `GET /api/billing/status` is cached by the Front per user. If billing is per org, the Front should key it per org. That is a Front change, pending Core's answer on scope.

## Open Front items (not in this delivery)

- **Explore tab.** Plays has My plays and Top recommendations. Explore doesn't exist in the candidate; the library is at `/marketplace`. Adding it needs a design decision.
- **Old objectives route.** Redirecting `/objectives/[objectiveId]` to the Goal route needs Algo's or the founder's OK.
