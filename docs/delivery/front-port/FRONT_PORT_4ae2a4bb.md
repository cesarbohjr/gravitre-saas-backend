# Front port of Gen 2 onto common source `4ae2a4bb`

**Owner:** Claude (Front, web and desktop). **Integrator:** Algo.
**Authority:** founder authorizations of 2026-12-07 and 2026-12-08 — owner-scoped, non-production development only.
Since 2026-12-08, **no protected or shared pushes**: increments after increment 1 are local commits plus portable artifacts in this folder. Nothing after `1fcfb2542` has been pushed. Algo takes the bundles from this working copy (or asks the founder to relay them).
**Not in scope, not done:** protected merges, production deployments, managed migrations, live provider execution, production learning activation, production-connected infrastructure changes.

This file is the single handoff for the port. Each increment adds a section below, with exact SHAs, hashes, dependencies and evidence.

## Baseline

| Item | Value |
|---|---|
| Common source commit | `4ae2a4bb5251e008ec1c9f7adde7123740fea192` |
| Common source tree | `e03b62973c1fe4c7eba03bb92cb695b8eb256c86` |
| Replay ZIP checked | sha256 `d48cb0ffcdbd47f6e9458a4501bfd4e4c8d506652cd3e4f69c19f6bf50bfb2d0` (833,690 bytes) |
| Owner contracts file checked | sha256 `3e347229ed086280bfa9cfcb4bac8bd261abd59ca46a04c0de53dadcbf2e00be` (8,688 bytes) |

The candidate is not on GitHub, so Front delivers its port as **git bundles** that need `4ae2a4bb` as their only prerequisite. No candidate or production-connected ref is pushed anywhere. This folder carries docs, bundles and evidence only.

### Apply a bundle

```bash
# In a clone that has 4ae2a4bb5251e008ec1c9f7adde7123740fea192
git bundle verify front-gen2-port-step3.bundle
git fetch front-gen2-port-step3.bundle front/gen2-port:refs/heads/front/gen2-port
git rev-parse front/gen2-port front/gen2-port^{tree}
# expect 1e37848898872cf68ef099a700eff5582f441823 / a4efa769fbb7fc2d29c76484450d83e4e18f7149
```

Each bundle contains the whole port so far (from `4ae2a4bb`). A later bundle supersedes an earlier one.

## Increment 1 — Goal detail (port steps 1–2)

**Bundle:** `docs/delivery/front-port/front-gen2-port-step2.bundle`
sha256 `d2dbe520b75d9105ea09901c53696a1ba0a888b56b3ec649d11241943799e96e`, 32,497 bytes. Verified by fetching it into the replay at `4ae2a4bb`: head and tree match the values below.

| Commit | Subject |
|---|---|
| `6d127ae04f3e95c644be829bf375ad3d2b6cc425` | fix(web): restore the two failing Front checks on the common source |
| `018dff4d55f86efe2eec637c8dedb8f94c7bf5db` | feat(goals): CR-1/CR-3/CR-7 client contracts and a ledger built on Core's linked records |
| `435365902988fd819d9c48b0a4e69ca8fd0578a9` | feat(goals): Goal detail on Core's linked records for Core-measured goals |

Head `435365902988fd819d9c48b0a4e69ca8fd0578a9`, tree `ef8ff6cb3a5c8f5b69b4dd239fe318e01e0cc467`.
Post-port file hashes: `docs/delivery/front-port/step2-files.sha256` (14 files, all under `apps/web`).

### Dependencies

- Core routes as they are in `4ae2a4bb`. No Core, backend, migration or CI file is changed.
  - `GET /api/goals/objectives/{id}/progress` with CR-3 `attributionStatus` and `linkedRecords`.
  - `POST /api/goals/objectives/{id}/execute` with optional `Idempotency-Key` and CR-7 step states.
  - `POST /api/goals/objectives/{id}/replan`.
  - `POST /api/goals/objectives/resolve|promote/{goal_id}` are typed in `lib/api.ts`; their UI is increment 2.
- Existing candidate Front: `useApprovalWorkspace` / `useActiveWorkspaceScope`, `apiFetch` workspace guard, `/runs/[id]`, `/approvals?id=`. Next 16.4.5 unchanged.

### What changed

1. **One Goal route.** `/goals/[id]` renders the verified Goal page when the goal's category is Core's canonical `objective`; every other goal keeps the existing detail. The canonical ID stays out of the UX: nothing links to `/objectives/...`, and there is no Objectives navigation.
2. **Isolation.** The Goal detail read and the objective progress read are keyed by `[user, org, environment, goal]` and pinned to that scope with `workspaceScope`. A switch refetches; nothing from workspace A renders in B (`keepPreviousData: false`).
3. **Ledger from `linkedRecords` only.** No `activity` field, no per-Play result reads, no sum heuristic. Rows keep Core's order. A finished run is labelled "Not a result". `linkedRecords.status !== "available"` shows "Couldn't read this goal's runs right now", never an empty ledger. Truncation (50 runs), truncated approvals and partial attribution each get a plain note.
4. **Measured zero, awaiting, unavailable.** The confirmed total is:
   - the value (`available`), including an explicit `0`;
   - "At least N" (`partial`);
   - "Unknown" (`unavailable`, older Core, or a metric Core didn't report).
   "Done, awaiting confirmation" is Core's `actionsAwaitingVerification` and never counts as progress.
5. **CR-7 start.** One `Idempotency-Key` per attempt, kept only when the outcome is unknown (network failure, abort, 408, 5xx), so the retry is the same attempt. A send the page refused (workspace changed) or a 4xx clears the key. No auto-retry. Every CR-7 state has its own label. `existing_execution` and `not_replayed` read as "Your earlier attempt already started this plan" and never as a new start. A plan-level `binding_awaits_approval_integration` step (no Play) reads "This plan … the confirmed inputs can't run yet". A viewer 403 is explained.
6. **Approval helper unchanged.** Approve links go to `/approvals?id=…`. The approval flow, colours and interactions are the existing ones.

### Evidence

| Check | Result |
|---|---|
| `tsc --noEmit` (apps/web) | PASS |
| ESLint on changed files | PASS (0 problems) |
| Focused tests `__tests__/goals/objective-goal-page.test.tsx` | 15/15 PASS (rendered: zero, unknown, partial, missing metric; ledger labels/links/notes; unavailable records; filters; A→B workspace switch; signed out; CR-7 per-step, replay, key reuse, refused send; route chooses Goal page and keeps legacy) |
| `__tests__/lib/outcome-ledger.test.ts` | 16/16 PASS |
| Full web suite (Vitest) | 342 files, 2,204 tests PASS, 3 files / 4 tests skipped (pre-existing) |
| Rendered check, `/e2e/shots/goal-detail` (fictional Northwind fixture) | axe WCAG 2.2 AA: **0 violations** at 1440 and 390 px, light and dark. No horizontal overflow. Screenshots and script in `docs/delivery/front-port/evidence/`. |

Console during the rendered check: only dev-harness messages (Vercel analytics script blocked by CSP in dev; the theme script tag warning). None comes from the Goal page.

One existing test needed a mock: `__tests__/gravitre/assignment-goal-details.test.tsx` renders `/goals/[id]`, which now reads the active workspace.

### NOT RUN (named blockers)

- **Backend pytest and integration smoke against this Core:** no Core file changed. Algo's CI runs them on integration.
- **Authenticated UI on gravitre.app:** NOT RUN. This is not deployed, by design: no production deployment is authorized.
- **Plays production acceptance / `/health` SHA / hero SVG checks:** NOT RUN. Nothing ships to production in this increment.

### Asks of Core (Codex), unchanged from the acceptance report

- A lifecycle route for canonical goals (pause, resume, complete, cancel). Until it exists, Front hides those actions for canonical goals.
- A run timestamp and `playKey` (or name) on linked runs. Rows have no time unless a verified result has one, and they can't name the Play.
- A cursor past 50 linked runs.
- Promotion of non-draft legacy goals.
- `32ecd079` (Play-outcomes limit after the Play filter): not in the candidate.
- DEC-012 generation fencing; MSP approval-to-readback.

## Increment 2 — Goals overview (port step 3)

**Current integrated candidate.** Bundle `docs/delivery/front-port/front-gen2-port-step3.bundle`, sha256 `c14d18a66725417b9ff7bb4c93c09cf4be7dc34d85d0b597ac0eb4e5865d1f7f`, 57,679 bytes. It supersedes the step 2 bundle and contains all four commits. Verified by fetching it into the replay at `4ae2a4bb`: head and tree match.

| Commit | Subject |
|---|---|
| `1e37848898872cf68ef099a700eff5582f441823` | feat(goals): Gen 2 Goals overview on CR-1/CR-3, scoped to the active workspace |

Head `1e37848898872cf68ef099a700eff5582f441823`, tree `a4efa769fbb7fc2d29c76484450d83e4e18f7149` (parent `435365902`).
Post-port file hashes: `docs/delivery/front-port/step3-files.sha256` (25 files, all under `apps/web`).

### Dependencies

- Core in `4ae2a4bb`: `POST /api/goals/objectives/resolve/{goal_id}` and `POST /api/goals/objectives/promote/{goal_id}` (CR-1), plus the CR-3 progress read.
- Existing Front: `useApprovalWorkspace` / `useActiveWorkspaceScope`, `useOrgAdmin`, the approvals model `normalizeApprovals`, `apiFetch` workspace guard, the existing Next `/api/goals` and `/api/goals/[id]` routes.

### What changed

1. **Isolation.** The goal list, per-goal progress and "Waiting on you" are keyed by `[name, user, workspace]` and read with `workspaceScope`. "Waiting on you" shares the approvals queue's own key, so there's one cache entry. Status writes (`PATCH /api/goals/{id}`) carry the scope; a switched workspace refuses the write before it is sent.
2. **Measured means Core's category.** A goal is measured only when `category === "objective"`, as Core decides.
3. **Counts add like with like.** "Moved by verified results" counts measured goals with a known, non-zero total. Unknown or unreadable totals are left out and named ("N not known yet, not counted"), never counted as zero. Before any progress is read the strip shows "–", not 0.
4. **No lifecycle on canonical goals.** Pause, resume, complete, cancel, reopen and edit are hidden for Core-measured goals, because Core has no lifecycle route for them and the tables refuse direct writes. "Open goal" stays. Ask to Codex is unchanged.
5. **CR-1 promotion, owners and admins on legacy drafts.**
   - `resolve` previews first; the person can change measure, target and window and preview again.
   - Only a preview that exactly matches the inputs can be confirmed. A relative target needs an absolute number.
   - `promote` sends `expectedUpdatedAt` from the reviewed goal (timezone-aware), `confirmed: true`, and the scope.
   - On 409 the dialog explains and offers "Reload goals". On 403, 404 or 422 it explains and does not retry.
   - On an unknown outcome (network, 408, 5xx) it calls `resolve` again: `resolved` means done; otherwise it says nothing changed. Core fingerprints the inputs, so a later retry is a replay, not a duplicate.
   - Non-draft legacy goals get no promise of promotion: their next step is "Open goal".
6. **Wording.** The "In motion" tab is now "Active" ("Plan approved. Progress counts only results your systems confirm"). A contract's relative target is no longer read as an absolute number.
7. **Rows.** Rows use Core's progress and next step (pending decision → `/approvals?id=…`). The board card uses the same scoped read. The candidate's list card, which read progress unscoped, is replaced by the row.

### Evidence

| Check | Result |
|---|---|
| `tsc --noEmit` | PASS |
| ESLint on changed files | PASS |
| `__tests__/goals/goal-promotion.test.tsx` | 14/14 PASS (preview parsing, match rule, timezone, eligibility, counts with unknown, row next step, promote happy path, re-preview, relative target, 409 reload, unknown → resolved, unknown → not promoted, 403 no retry) |
| `__tests__/gravitre/goals-redesign.test.tsx` | 15/15 PASS (updated for scoped keys; adds no-Objectives-route, no lifecycle on measured goals, unknown not counted, admin-only promotion) |
| Full web suite | 343 files, 2,222 tests PASS, 3 files / 4 tests skipped (pre-existing) |
| Rendered check, `/e2e/shots/goals` and the promotion dialog (fictional Northwind) | axe WCAG 2.2 AA: **0 violations** at 1440 and 390 px, light and dark, for the page and the open dialog. No horizontal overflow. No page errors. |

The first rendered run found one real contrast failure, which is now fixed: the new "Waiting on you" links were green on the dark card. It also flagged the dialog description, but that reading was taken mid open-animation; once the dialog settles it passes.

### Known and left alone

- The New goal wizard still says "In motion" after approval. That wording belongs to the wizard, which is outside this port; my earlier branch has the honest version, ready as a separate narrow patch if Algo wants it.
- The assignments page reads the goal list unscoped (`GOALS_REFRESH_KEY`). It's outside this increment and noted for a later pass.

### NOT RUN

Same named blockers as increment 1: authenticated gravitre.app UI and production acceptance (nothing deployed, not authorized); backend pytest and integration smoke (no Core file changed; Algo's CI).

## Ledger acceptance repair (port step 4)

Algo's acceptance of candidate `fee2a2b` found two ways the Gen 2 ledger misrepresented Core's evidence:

- It called an incomplete signed total a lower bound ("At least N").
- It could call an unsuccessful result "no change".

Both are fixed.

Core's `delta_value` is signed, so results that aren't measured or listed yet can raise or lower the total. A verified failure, and a run with no verified outcome, carry no measurement at all; they are not zero.

### Base, head and replay

`fee2a2b` is not reachable from this session. So commit A is delivered as a source-verified patch, with its pre-images given as explicit replay dependencies.

| | SHA |
|---|---|
| Integrated base (what Algo took) | `435365902988fd819d9c48b0a4e69ca8fd0578a9` |
| Port head before repair | `1e37848898872cf68ef099a700eff5582f441823` |
| Commit A — ledger repair | `01082023cb4062d91b57737f3143fb3282120fac` (tree `27540dd36b3eccf285a4665cb3b9520e3067ac89`) |
| Commit B — overview and harness follow-up | `a99f524e0996cc151f626ba835d1a589f2591128` (tree `cb3a68d11c31df9083355904148d93a1c1ee318f`) |

**Commit A** (`ledger-repair/0001-ledger-signed-incomplete-totals.patch`)
- Front-only, 5 files, `--full-index`.
- Replays onto `fee2a2b` if its five files match the pre-image hashes in `ledger-repair/files.sha256`. Those pre-images are identical at `435365902` and `1e3784889`.
- Verified: `git apply --check` is clean on a worktree at `435365902`, and every applied post-image matches commit A byte for byte.

**Commit B** (`ledger-repair/0002-overview-incomplete-not-moved.patch`)
- Applies to the Goals overview from increment 2, so it needs increment 2 (`1e3784889`) first.
- Apply it only if the candidate carries the increment-2 overview.

**Full chain:** `front-gen2-port-step4.bundle`, built from `4ae2a4bb..front/gen2-port`. Fetched into the clean replay, it reproduces head `a99f524e0` and tree `cb3a68d1`.

Artifact sha256:

| File | sha256 |
|---|---|
| `front-gen2-port-step4.bundle` (63,679 bytes) | `5509c43b1a3edb40a8441d056d6f5660e157e1682a2a08a005085f0a3fe76712` |
| `ledger-repair/0001-ledger-signed-incomplete-totals.patch` | `11499925920280ef47d1249ecf222a8c3fdc861ffe653066c53d17803023c70e` |
| `ledger-repair/0002-overview-incomplete-not-moved.patch` | `1db0352a206a8dc8a723e0c482b23bc44db8370bd7e632d3e53da81fc11d4be7` |

`ledger-repair/files.sha256` lists the pre- and post-image hash of all ten changed files.

### Exact wording changes

| Where | Before | After |
|---|---|---|
| Confirmed total, Core status `partial` or records truncated | `At least 3` | `3 · Incomplete` (also `-2 · Incomplete`) |
| Note under a partial total | Lower-bound wording | "The confirmed total is incomplete: some results aren't measured or listed yet. Measurements can be positive or negative, so the rest may raise or lower it." |
| Run with only failure outcomes: title | "no change" wording | "Verified as unsuccessful" |
| Run with only failure outcomes: badge | "no change" wording | "Unsuccessful" |
| Run with only failure outcomes: detail | "no change" wording | "The source system confirmed the action didn't succeed. It carries no measurement and isn't counted." |
| Effect label | Success / failure | "Verified success" / "Verified · unsuccessful" |
| Run with successes and failures | Successes only | Adds "N more verified as unsuccessful; those carry no measurement." |
| Finished run, `verifiedOutcomes: null` (proof unreadable) | Shared the generic finished state | Title "Run finished · evidence unavailable", badge "Evidence unavailable", detail "Gravitre couldn't read proof for this run. That isn't a result or a failure; it's unknown." |
| Finished run, `verifiedOutcomes: []` | — | Title "Run finished with no verified outcome", badge "No verified outcome" |
| Supporting results | — | "Confirmed from this goal: {value}" |
| Goals overview stat | `N not counted` | `N incomplete or unknown, not counted`. "Moved by verified results" now counts only complete, non-zero totals. |

**Unchanged:**
- A measured zero still reads `0`.
- A metric Core didn't attribute still reads "Unknown".
- Per-run values are never shown, because Core doesn't attribute per run.

### What is preserved

- The `linkedRecords` contract and its 50-run truncation note.
- Receipt-backed attribution only.
- Workspace and environment scope on every key, read and write.
- The CR-7 idempotency key policy.
- The approval and desktop safeguards.
- The Gen 2 design: the new badges reuse the neutral style.

No route, Core file or evidence store was added.

### Tests and checks

All in the port worktree at `a99f524e0`:

| Check | Result |
|---|---|
| `tsc --noEmit` | 0 errors |
| ESLint, changed files | clean |
| Vitest, full web suite | 343 files, 2,230 tests pass. 3 files / 4 tests are skipped; those skips were already there. |
| `outcome-ledger` unit tests | 19 pass |
| Goal detail and overview tests | 33 pass |
| Rendered `/e2e/shots/goal-detail` (fictional Northwind), 1440 and 390 px, light and dark | axe WCAG 2.2 AA: 0 violations. No horizontal overflow. No page errors. No text matching `at least`, `minimum` or `no change`. |

The required cases are covered by both unit and rendered tests:
- positive incomplete total (`3 · Incomplete`);
- negative incomplete total (`-2 · Incomplete`);
- a signed total crossing zero (`2 · Incomplete`, then `-1` after a refetch);
- verified zero (`0`);
- unknown or unavailable total ("Unknown");
- truncated linked records (`7 · Incomplete` plus the 50-run note);
- failed outcome without a delta ("Verified as unsuccessful", not counted);
- completed run without verified attribution: "No verified outcome" for `[]`, "Evidence unavailable" for `null`.

Evidence is in `evidence/ledger-repair/`: the four full-page screenshots, a hero crop showing "11 · Incomplete", and the check script.

### NOT RUN

- **Candidate `fee2a2b` itself:** not reachable here. Replay is proven against `435365902` by pre-image hashes and `git apply --check`.
- **Authenticated gravitre.app UI and production acceptance:** nothing deployed, and none is authorized.
- **Backend pytest and integration smoke:** no Core file changed; these run in Algo's CI.

## Increment 3 — My plays (port step 5)

This ports the Gen 2 My plays layout onto the candidate Plays page.

The candidate page read `/api/plays` and `/api/plays/impact` without a workspace, and granted authority with an unscoped `PUT /installation`. If the workspace changed while the grant dialog was open, that write could land in the wrong workspace. This increment closes that gap, using the scoping the Play page already uses. It adds no new route and touches no Core file.

### Base, head and replay

| | |
|---|---|
| Base | `a99f524e0996cc151f626ba835d1a589f2591128` (ledger repair) |
| Commit | `784edf75b42072fbed015c9b3166feaf76d204f9` |
| Tree | `69ea35ce594cd5f4185381e62a203ca09a69fece` |
| Patch | `my-plays/0001-my-plays-scoped.patch` (`--full-index`) |
| Patch sha256 | `5af913bb9067c6b4d4c5417df19c01a3a7f569ba50eb15d586432b6de23254af` |

**Pre-images.** The three files it modifies are unchanged since `4ae2a4bb`. Their hashes are in `my-plays/files.sha256`.

**Apply check.** `git apply --check` is clean on both `435365902` and `4ae2a4bb`.

**Replay dependency.** The patch imports `whenLabel` from increment 1's `lib/goals/outcome-ledger.ts`. `fee2a2b` already carries it. On a bare `4ae2a4bb` the patch applies but doesn't typecheck.

**Full chain.** `front-gen2-port-step5.bundle` (76,586 bytes) covers `4ae2a4bb..front/gen2-port`.
- sha256: `0251ac1a0005e77bc72babc9f1a5cf87813eb1e363140ee77728a1d35e02b135`
- Fetched into the clean replay, it reproduces head `784edf75b` and tree `69ea35ce`.

### What changed

**Scoped reads.** The Plays list, the impact counts and Play history all read with `workspaceScope`.
- Keys are `[url, identity.key]`, like the Play page.
- Play history shares the Play page's own outcomes cache entry.
- Nothing is read until a workspace is active.
- A new workspace remounts the board.

**Scoped grant.** `PUT /api/plays/{key}/installation` sends the active workspace.
- It stops if the workspace changed before the request or before handling the response.
- It succeeds only if `readScopedPlayInstallation` confirms the same org, environment and play, and the response shows the requested mode.
- Otherwise it shows an error, and no success toast.

**Detail panel**
- Stays in view on wide screens and leads with its action.
- The ladder reads Passed / Current / Can be granted. It never says "Earned" for a level that hasn't been granted.
- Below 1024 px a play opens its own page. Phones default to cards.

**Play history** replaces nothing on the Goal side. It lists the play's own latest Core Play outcomes.
- Labelled "Play history", with "This play's own results. A goal counts only what Gravitre attributes to it."
- Only `VERIFIED SUCCESS` with a finite delta shows a signed value.
- The other states carry no value:

| Core state | Label | Note |
|---|---|---|
| `VERIFIED FAILURE` | "Verified · unsuccessful" | "The source system confirmed it didn't succeed. It carries no measurement." |
| `ACTIONED` | "Awaiting verification" | — |
| `INCONCLUSIVE` | "Inconclusive" | "The measurement window closed without decisive evidence. Not counted." |
| Anything else | "Not verified" | — |

- Every entry links to the existing evidence page.

**Smaller fixes**
- One "How authority works" disclosure replaces the three level cards, which repeated the tab counts.
- Row activation fires once.
- Table header and description text use the muted token. The selected row was 4.14:1 in dark mode.
- Compact currency drops ".0" (`$184.0K` → `$184K`).

### Tests and checks

At `784edf75b`:

| Check | Result |
|---|---|
| `tsc` | 0 errors |
| ESLint | clean |
| Vitest, full web suite | 345 files, 2,248 tests pass. 3 files / 4 tests are skipped; those skips were already there. |
| New: `__tests__/plays/my-plays.test.tsx` | 14 tests |
| New: `__tests__/lib/play-history.test.ts` | 4 tests |
| Existing source checks in `plays-discovery-ux` | still pass |

The new rendered tests cover:
- nothing read without a workspace;
- every key carries the workspace;
- the grant sends the scope and confirms what was saved;
- a set-up from another workspace is refused;
- a save at the wrong mode is refused;
- nothing is sent after a workspace change;
- the layout;
- Play history labels and values.

**Rendered `/e2e/shots/plays`** (fictional Northwind), at 1440, 1100 and 390 px, light and dark:
- axe WCAG 2.2 AA: 0 violations, with the disclosure open.
- No horizontal overflow.
- No text matching `no change`, `goal result` or `Earned`.

The only console errors are Vercel analytics CSP refusals from the dev harness. The unchanged Goals shot shows the same errors.

Evidence is in `evidence/my-plays/`.

### Left alone

- `components/connectors/redesign/connector-usage.ts` still reads `/api/plays` without a workspace. It's outside this increment; noted for a later pass.
- The Play page's "Results" section is unchanged. It's already Play-scoped.

### NOT RUN

Same named blockers as before:
- Candidate `fee2a2b` itself: not reachable here.
- Authenticated gravitre.app UI and production acceptance: nothing deployed, not authorized.
- Backend pytest: no Core file changed.

## Increment 4 — Top recommendations and workspace isolation (port step 6)

Two Front-only commits on top of step 5 (`784edf75b`, My plays). No Core files, no new routes.

| Commit | SHA | Tree |
|---|---|---|
| Top recommendations | `f9b1a8ad33867147072d5bf03b8524f09c513123` | `53a092b9f2de94dbcfe5c3b0a5622ac0777706da` |
| Workspace isolation | `33dc0280206bcbc7447a01163180c618c8470099` | `d48eef02becf1361e548286dcea3d0f698cc9e21` |

### Artifacts

| File | sha256 |
|---|---|
| `top-recs-isolation/0001-top-recommendations-scoped.patch` | `88f7cd72…4ba2` |
| `top-recs-isolation/0002-workspace-isolation.patch` | `95e7a2a1…66d5` |
| `front-gen2-port-step6.bundle` (31,911 bytes, prerequisite `784edf75b`) | `6be42d98…2b51` |

Full hashes are in `top-recs-isolation/artifacts.sha256`. Per-file pre- and post-image hashes are in `top-recs-isolation/files.sha256`.

Verification:
- Both patches pass `git apply --check` and apply in order on a clean `784edf75b`. The result is tree `d48eef02…`, the same as the commit.
- The bundle was fetched into the clean replay (`gravitre-joined`) as `refs/verify/step6`. It resolves to `33dc02802` and tree `d48eef02…`.
- Replay order: increments 1 and 2 (`whenLabel`, `goals-overview`, `goal-promotion`), the ledger repair, increment 3 (the Plays page), then this step.

### Top recommendations

A second tab on the Plays page. `?tab=recommended` opens it; "My plays" stays the default. It reads the goal list, goal progress and evidence recommendations. Each read is keyed by the workspace identity and sent with its scope. It is advice only: it never starts, sets up or approves anything.

Label audit:

| Where | Before | Now |
|---|---|---|
| Basis | Internal engine name | "Goal plan and evidence", "Goal plan", "Evidence in your systems", "Library suggestion" |
| Authority | "Can act" | "Act granted", "Observe only", "Recommend only", "Not on" |
| Evidence reason | Engine-prefixed | "Evidence: {title}. Review before acting." |
| Impact | Engine estimate wording | "Estimated impact: N." or "No impact estimate.", then "It doesn't claim this play will cause a change." |
| Measure | "target N per {period}" | "target N, last 90 days" (from `PROMOTION_PERIODS`), plus "Verified so far: N" |
| Empty state | Link to `/goals/new` (no such route in the candidate) | "Open goals", linking to `/goals` |
| Evidence link | — | "See the evidence in Intelligence" |

No internal engine name appears in the UI.

### Workspace isolation closed in this step

Each of the following is now keyed by the workspace identity and sent with its scope:
- Intelligence evidence recommendations and their play catalog.
- Handoff readback, in both the evidence sheet and the overview drawer.
- Home play impact and plays.
- Connector usage of plays. It shares the Plays page's `["/api/plays", identity.key]` entry.
- The objective progress read on `/objectives/[objectiveId]`. It shares the Goal page's key.
- The assignment page's goal list.

Writes:
- `runEvidenceRecommendation` now requires a workspace scope.
- The evidence sheet and the overview drawer refuse to start a play once the workspace has changed, and send nothing. The messages are "Your workspace changed. Reopen this recommendation in the workspace it belongs to." and "Your workspace changed. Nothing was sent. Reopen this in the workspace it belongs to."
- A result that arrives after a switch is ignored.
- Goal wizard saves, plan generation and plan approval carry the workspace the wizard was opened in. With no workspace, they refuse with "Select a workspace before saving this goal."

Tests: `__tests__/workspace-isolation.test.tsx` covers scoped keys, the null key before a workspace is known, the refused stale start and the scoped start. The API test asserts the scope on the run.

### Results

| Check | Result |
|---|---|
| Vitest | 348 files, 2,280 tests pass, 4 skipped |
| tsc | 0 errors |
| ESLint | 0 errors; 4 existing unused-variable warnings in `lib/api.ts` |
| Rendered Top recommendations (`/e2e/shots/plays?tab=recommended`) | axe 0 violations, no overflow, no console errors, at 1440 and 390 px in light and dark |

Evidence: `evidence/top-recs-isolation/`. The screenshots use fictional fixture data.

### For Algo: still unscoped, app-wide

These are outside this step's surface, so I left them for an architectural decision:
- `external-datasets-section.tsx`: all reads are unscoped.
- Home approvals, metrics and agents reads are unscoped.
- Other Intelligence page keys are built from `orgId` only, without the environment.
- There is no global SWR cache reset on `WORKSPACE_SCOPE_CHANGED`. An environment switch or a cross-tab change doesn't reload the page, so an unscoped read can show the previous workspace's data. Proposed systemic fix: clear the SWR cache on that event.
- The overview drawer's default error, "The play was not started. Nothing was changed.", may be untrue after an unknown failure, for example a timeout after the server accepted the request. Not changed here.

## Complete Front delivery (port step 9)

`front-complete/` is the whole Front delivery from `4ae2a4bb`. It is also packed as `gravitre-front-delivery-8e63d8b3a.tar.gz` (sha256 `37e66fd80c70ea76850214efe38addae043873627e9126dbd536bd7ce2d4a7b9`).

| | |
|---|---|
| Head | `8e63d8b3a6176cd5befced8a489bec64de4470bc` |
| Tree | `894b543a8603b16dc158aecea674bb4dd1af4895` |
| Commits | 12 |
| Files | 75, all under `apps/web` and `apps/desktop` |

It adds three commits after step 6:
- **Uncertain-execution repair** (`de7f401a1`).
- **App-wide workspace boundary** (`bb7618c96`).
- **Desktop safe links, offline decisions and recovery** (`8e63d8b3a`).

`front-complete/MANIFEST.md` has:
- replay steps;
- every hash;
- the regression evidence;
- the remaining Core dependencies.

`front-complete/verify.sh` checks the whole replay. It passed on a clean `4ae2a4bb` clone.

## Link safety and workspace-tagged links (port step 10)

`front-complete/` now runs to a 13th commit, `6934f6a49`. It replaces the step 9 contents: the bundle is now `gravitre-front-4ae2a4bb-to-6934f6a49.bundle` and the series has 13 patches. The step 9 tarball is superseded by `gravitre-front-delivery-6934f6a49.tar.gz`.

| | |
|---|---|
| Head | `6934f6a494d8769a3d7eb7d0059716c1fe00f271` |
| Tree | `95689c116467318a1e29713176f1a8e09f94d783` |
| Commits | 13 |
| Files | 82, all under `apps/web` and `apps/desktop` |

The new commit adds:
- the Rust link gate on `open_web_deep_link`;
- removal of the page's unused `shell:allow-open` and `store:default` capabilities;
- answer links rendered only when they would open safely;
- the web notice for links tagged with another workspace or environment, which never switches on its own.

It adds no Goal measurement logic. `verify.sh` passed again on a clean `4ae2a4bb` clone.

## Reconciliation on the accepted common source 00f2f0e (port step 11)

`front-reconcile-00f2f0e/` is the remaining Front work on `00f2f0e00aae9228bfaae2d019d359a379e2891a`. Head `eae511046a83186aa3c314df85e768d9bacfa416`, tree `222044dee8680ffe4f3712b70cb956cec634da51`, 14 commits, 84 files under `apps/web` and `apps/desktop`. It is packed as `gravitre-front-reconcile-00f2f0e-eae511046.tar.gz` (sha256 `4b5ed465b02ab321c617a9fadf4757ae554dc6060e937a7de16c5f0055308a16`, 259,502 bytes).

- **Commits 1–10:** earlier commits 4–13, with identical patches.
- **Commits 11–14:** published-branch Front fixes that were missing from `00f2f0e`:
  - the wizard no longer claims a plan is running;
  - objective step names;
  - the Active risks card no longer loads forever;
  - label-in-name.
- **Ledger:** `RECONCILIATION_LEDGER.md` classifies every Front change.
- **Verification:** `verify.sh` passed against a clean `00f2f0e` replay.

## Next increments (in order)

5. **Old `/objectives/[objectiveId]` page:** redirect it to the Goal route, with Algo's or the founder's OK. Its cache key is still unscoped in the candidate.
