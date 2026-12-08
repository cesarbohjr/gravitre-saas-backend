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

## Next increments (in order)

3. **My plays,** on the candidate Plays page and its scoped `PlayRunControl`. Latest results are labelled as Play history, never as goal results.
4. **Top recommendations:** a narrow port with a label audit.
5. **Desktop `links.ts`,** rebased onto the existing scoped credential and uncertain-approval recovery store.
6. **Old `/objectives/[objectiveId]` page:** redirect it to the Goal route, with Algo's or the founder's OK. Its cache key is still unscoped in the candidate.
