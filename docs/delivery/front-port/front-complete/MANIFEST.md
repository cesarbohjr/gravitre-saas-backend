# Gravitre Front delivery: Gen 2 Goals and Plays, workspace isolation, uncertain execution, desktop

For Algo, through the founder. This folder is the complete set of Front changes not yet in Algo's candidate. It doesn't depend on any private link or on this session's files.

- **Base (prerequisite):** `4ae2a4bb5251e008ec1c9f7adde7123740fea192`, the canonical source.
- **Head:** `8e63d8b3a6176cd5befced8a489bec64de4470bc`, tree `894b543a8603b16dc158aecea674bb4dd1af4895`.
- **Scope:** 12 commits, 75 files, all under `apps/web` and `apps/desktop`. No Core, backend, migration, CI or deployment files.
- **Not done:** nothing was pushed, deployed, migrated or signed.
- **Date:** 2026-12-08.

## Replay

Option 1, the bundle:

```
git fetch gravitre-front-4ae2a4bb-to-8e63d8b3a.bundle front/gen2-port:refs/front-delivery/bundle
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

**Verified here.** On a clean clone at `4ae2a4bb`, the bundle and `git am` of the 12 patches each produce tree `894b543a…`, identical to the head.

**Not verified:** Algo's candidate `fee2a2b` and the Core review `4262e4e67`. Neither commit is reachable from this session; GitHub returns "No commit found" for both. Algo needs to run the replay on `fee2a2b`. A conflict there would most likely be in `apps/web/lib/api.ts`, `lib/fetcher.ts` or `app/(app)/plays/page.tsx`.

## Files

| File | Bytes | sha256 |
|---|---|---|
| `gravitre-front-4ae2a4bb-to-8e63d8b3a.bundle` | 135406 | `f4900834cfba2cb6c209a5d9214b900c61c426f9ed0ab0c20f9fc6cf454b2eb2` |
| `patches/0001-fix-web-restore-the-two-failing-Front-checks-on-the-.patch` | 2729 | `4e5ade21300d5873c7609236218fa4e37b1c158541b0e51934488f9fb22c2f7d` |
| `patches/0002-feat-goals-CR-1-CR-3-CR-7-client-contracts-and-a-led.patch` | 27978 | `0c55593e09463d66545b58a062600fc7f7a90867ea41e62dba3ea664df32430b` |
| `patches/0003-feat-goals-Goal-detail-on-Core-s-linked-records-for-.patch` | 71085 | `26f1ec423ec58b1080c93d2a2b0f0bc3c30c7a2c1c01b7b8c73b6b4c093aca5e` |
| `patches/0004-feat-goals-Gen-2-Goals-overview-on-CR-1-CR-3-scoped-.patch` | 100281 | `a0f3aafce0f6bc2f85b210192f785312d23ab388dbd78974ce63d4bd8f2ee2c8` |
| `patches/0005-fix-goals-signed-incomplete-totals-and-unsuccessful-.patch` | 26761 | `df97a6093144e946387bac80a81a997bfbba1bf9f0965486778d823e600a4d66` |
| `patches/0006-fix-goals-overview-never-counts-an-incomplete-total-.patch` | 8320 | `b92078ff7467de60a913bf3a2120316def576e77b0e160864c4d2cb96024f14b` |
| `patches/0007-feat-plays-Gen-2-My-plays-on-the-candidate-Plays-pag.patch` | 48917 | `8c9dc5bdeec1d0e4e80e0d33819831e35affc647367f05fda149ca2b29aea180` |
| `patches/0008-feat-plays-Top-recommendations-on-the-candidate-Play.patch` | 78092 | `c8690e17ffe15c103fd03fa8f9742be687de3ef05b9c1fa271f0fb188992e8f6` |
| `patches/0009-Front-bind-remaining-Plays-evidence-and-goal-reads-a.patch` | 33913 | `9f64b8dfe450aadad3eb71cbf41a68e4c8d1da89549363a4e9d06d5556fb13b0` |
| `patches/0010-Front-never-present-an-uncertain-write-as-a-confirme.patch` | 39434 | `bd933462b2dc1f2a0c1383eb90f016b0c65c2d3c5558357aef12fc8708f3c3eb` |
| `patches/0011-Front-drop-and-remount-workspace-data-on-any-org-or-.patch` | 17373 | `0a37110c623743a6e4562cbbc8a140b419a6ef853ee02a7762d87bc6771b5a64` |
| `patches/0012-Desktop-safe-links-offline-decisions-unconfirmed-app.patch` | 38606 | `fbb5eeeb848125907329248cb8bae9c420b5e96472579f3eb28fc0c4ab3b4fbe` |
| `files.sha256` | 11186 | `28b3db9ed2a6cc85091ae7862d66025540d27c543f7984157529ac63b3b9675b` |
| `ordered-commits.txt` | 1927 | `ecc0a2ab2d68de6aff73fe1159df83edd0955b5e17bb0facc618c9851b8b0fcc` |
| `verify.sh` | 1851 | `3d2c15c64b643034559df93e8b776e97cbe9474fcb59546bee4a30d8ef7e6f4e` |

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

## Regression evidence

All runs were on head `8e63d8b3a`. Full output is in `evidence/test-results.txt`.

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

**Not run:**
- Authenticated UI on gravitre.app or a preview, with real roles.
- Plays production acceptance (no production secrets or `workflow_dispatch`).
- The desktop app as a built Tauri binary on real Windows or macOS devices.
- Signed packaging (not authorized).

None of these is claimed as passing.

## Remaining Core dependencies

1. **Idempotency on play starts.** `POST /api/intelligence/overview/evidence-recommendations/{id}/play-runs` and `POST /api/plays/{key}/runs` take no idempotency key. On 409 they return no existing handoff or run id. The Front can say "already exists" but can't link to the exact run. Requested: accept a client key, and return the existing `handoffId` and `playRunId` with a replay flag.
2. **Approval decisions.** Same request: an idempotency key and a replay flag, and history rows that name who decided. The desktop settles unconfirmed decisions only from history.
3. **The joined MSP journey and Goal lifecycle.** The positive MSP journey (confirmed Goal → sealed run → dispatch → readback → receipt → SLA measurement) and Goal lifecycle and activity events are needed before the Front can present them. The Goals screens currently show only what CR-1, CR-3 and CR-7 return.
4. **Billing status.** `GET /api/billing/status` is cached by the Front per user. If billing is per org, the Front should key it per org. That is a Front change, pending Core's answer on scope.

## Open Front items (not in this delivery)

- **Explore tab.** Plays has My plays and Top recommendations. Explore doesn't exist in the candidate; the library is at `/marketplace`. Adding it needs a design decision.
- **Web handling of desktop links.** The web app doesn't act on `ws` / `env` yet. The next step is to show "This link is for another workspace" instead of the current workspace's 404.
- **Rust link gate.** `open_web_deep_link` should repeat the link rules in Rust. All callers currently go through the TypeScript gate.
- **Old objectives route.** Redirecting `/objectives/[objectiveId]` to the Goal route needs Algo's or the founder's OK.
