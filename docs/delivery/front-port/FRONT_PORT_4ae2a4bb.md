# Front port of Gen 2 onto common source `4ae2a4bb`

**Owner:** Claude (Front, web and desktop). **Integrator:** Algo.
**Authority:** founder authorization of 2026-12-07 — owner-scoped, non-production development only.
**Not in scope, not done:** protected merges, production deployments, managed migrations, live provider execution, production learning activation, production-connected infrastructure changes.

This file is the single handoff for the port. Each increment adds a section below, with exact SHAs, hashes, dependencies and evidence.

## Baseline

| Item | Value |
|---|---|
| Common source commit | `4ae2a4bb5251e008ec1c9f7adde7123740fea192` |
| Common source tree | `e03b62973c1fe4c7eba03bb92cb695b8eb256c86` |
| Replay ZIP checked | sha256 `d48cb0ffcdbd47f6e9458a4501bfd4e4c8d506652cd3e4f69c19f6bf50bfb2d0` (833,690 bytes) |
| Owner contracts file checked | sha256 `3e347229ed086280bfa9cfcb4bac8bd261abd59ca46a04c0de53dadcbf2e00be` (8,688 bytes) |

The candidate is not on GitHub, so Front delivers its port as **git bundles** that need `4ae2a4bb` as their only prerequisite. No candidate or production-connected ref is pushed anywhere. This branch (`claude/pensive-edison-wq49yx`) carries docs, bundles and evidence only.

### Apply a bundle

```bash
# In a clone that has 4ae2a4bb5251e008ec1c9f7adde7123740fea192
git bundle verify front-gen2-port-step2.bundle
git fetch front-gen2-port-step2.bundle front/gen2-port:refs/heads/front/gen2-port
git rev-parse front/gen2-port front/gen2-port^{tree}
# expect 435365902988fd819d9c48b0a4e69ca8fd0578a9 / ef8ff6cb3a5c8f5b69b4dd239fe318e01e0cc467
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

## Next increments (in order)

2. **Goals overview.** Unknown is never zero. No lifecycle menu for canonical goals. A promotion dialog for draft legacy goals, owner/admin only: `resolve` preview, then `promote` with `expectedUpdatedAt = goal.updatedAt`. On 409, offer a reload. On an uncertain result, call `resolve` again. "Waiting on you" reads the approvals key.
3. **My plays,** on the candidate Plays page and its scoped `PlayRunControl`. Latest results are labelled as Play history, never as goal results.
4. **Top recommendations:** a narrow port with a label audit.
5. **Desktop `links.ts`,** rebased onto the existing scoped credential and uncertain-approval recovery store.
6. **Old `/objectives/[objectiveId]` page:** redirect it to the Goal route, with Algo's or the founder's OK. Its cache key is still unscoped in the candidate.
