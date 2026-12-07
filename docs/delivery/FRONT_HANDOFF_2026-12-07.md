# Front handoff — 2026-12-07

Author: Claude (Front owner, FRONT-001–006). Route to Codex (Core) via Algo.
Supersedes the 2026-12-06 handoff. That file stays as history, and its CR-4 is corrected below.

- **Branch:** `claude/pensive-edison-wq49yx` (no PR, no merge, no deploy)
- **Source SHA for every result below:** `0ab25f2be00a899192f68cfb62eea9de30d9c83c`
- **Base:** `origin/main` @ `3e489a3d7`

## 1. Batch approval contract (`batchId`), the requested pre-check

**Verdict: no repair is needed, and none was made.** The Front source already matches Core.

| Check | Result |
| --- | --- |
| Core response | `normalize_batch_for_api` returns `batchId` (`backend/app/workflows/approval_batch_service.py:183`), pinned by `backend/tests/workflows/test_approval_batch.py:102`. |
| Front type | `ApprovalBatchView.batchId: string` (`apps/web/types/api.ts:2634`) has been on `main` since `73cb4ea28` (2026-11-05, #605). |
| Front callers (all of them) | `lib/api.ts` (`getApprovalBatch`, `decideApprovalBatch`), `app/(app)/runs/[id]/page.tsx` (the only consumer), `components/runs/approval-batch-panel.tsx`. There are no Next.js proxy routes and no voice or approvals-page callers. |
| Reads of `batch.id` or `batch.batchId` | **None.** The client keys items by `itemKey`, scopes by run URL, and reads only `batch.items`, `status` and the decide response's `status`. |
| Decide response | `{batch, summary, run_id?, status?, steps?}`. The client reads `status` only, and handles it as optional. This matches Core. |
| Other branches | `experiment/voice-chromium-core-joined-20261204` also uses `batchId` and matches by `runId` (`graphApprovalMode`). No branch on origin contains an `id`→`batchId` change. The "local correction" in the audit is not in any pushed source I can see, so it may be uncommitted in another workspace. |

**Mixed-version compatibility:** because the client never reads the batch identifier, a Core that sends `id`, `batchId` or both works with every Front version. Rollout order doesn't matter for Front. **Request to Codex:** keep `batchId`, and do not add `id` back as an alias.

## 2. File reservations (Front)

Changed in this increment, or reserved for the next:
`apps/web/app/(app)/objectives/**`, `apps/web/components/objectives/**`, `apps/web/lib/objectives/**`, the `objectivesApi` section of `apps/web/lib/api.ts`, `apps/web/lib/fetcher.ts` (membership recovery), `apps/web/app/(app)/goals/page.tsx`, `apps/web/components/goals/goal-card.tsx`, `apps/web/app/(app)/runs/[id]/page.tsx`, `apps/web/lib/runs/run-outcome-display.ts`, `apps/web/components/gravitre/{top-bar,workspace-switcher}.tsx` (labels only), and `apps/web/app/e2e/shots/objective*`.

**Integration conflict:** `experiment/voice-chromium-core-joined-20261204` conflicts with this branch in one place, the import list in `app/(app)/runs/[id]/page.tsx` (both sides add names). The resolution keeps both sides. `lib/runs/run-outcome-display.ts` auto-merges. I checked with `git merge-tree`.

`ci/isolated-next-security-dc9ba2f` is a Next.js security hotfix built on the older production baseline (`0f9198cce`). That baseline does **not** contain `/objectives/*` or the batch approval panel. Hosted acceptance of these features therefore needs a deploy from a `main`-based SHA, not that line.

## 3. Commits since `main`

| SHA | Change |
| --- | --- |
| c462ca4 | Command Center writes are admin-only, and the risks panel no longer spins forever. |
| 8cddf40 | Search and Ask Gravitre controls fixed for label-in-name. |
| 55e9b9d | The wizard says "Plan approved. Nothing has run yet." |
| fd171fe | Goals read the objective contract target. Milestones accept `playKey`/`name`. |
| 569dfcd | Objective page: confirmed results vs results awaiting confirmation, step readiness, loading state. |
| f93b98a | Approved goals are labelled "Active", not "In motion". |
| 0d1235c | Run detail: heading reflects the run state, honest step list, contrast fix. |
| 93a9b0f | 2026-12-06 handoff. |
| **98f7d1b** | **`apiFetch` no longer replays a write in a different workspace after a membership 403** (security fix; see §5). |
| **da4c723** | **Objective journey, stages 1–7, on existing Core endpoints** (see §4). |
| f885705 | Capture routes and Core-shaped fixtures for the objective screens. |
| **0ab25f2** | Dialog focus returns to its trigger. Switcher names start with the visible text. Layout and copy fixes. |

## 4. Objective-to-solution journey: what a user can do now

All of it runs on Core endpoints that already existed. **No backend change was made.**

| Stage | Surface | Core contract |
| --- | --- | --- |
| 1. State an objective | `/objectives/new` (linked from Goals as "Plan around a number") | `POST /api/goals/objectives/plan` (read-only) |
| 2. Evidence and missing information | Verified starting point (or "Unknown" with Core's reason), target, gap, how a result counts, missing or uncertain items, unavailable providers | `contract.baseline`, `contract.gap`, `contract.definition`, `feasibility.constraints`, `context.unavailableProviders` |
| 3. Recommendations and uncertainty | Other readings of the objective (re-plans with `metricKey`). Steps ranked: those that move the main number first, then by readiness. Approvals summarised for each step. A clarifying question when `status=needs_metric`. | `contract.alternatives`, `plan.steps[]` |
| 4. Feasibility | Verdict (`achievable_plan`/`partial`/`blocked`) with Core's summary and the "target, not a promise" explanation | `feasibility` |
| 5. Proposed plan, saved | "Save objective" (definition confirmed → active) or "Save as draft". Saving runs nothing and saves exactly the previewed request. | `POST /api/goals/objectives` |
| 6. Approve consequential actions | "Start ready steps" behind a confirmation dialog. Writes still pause in the Decision queue (linked). | `POST /objectives/{id}/execute` |
| 7. Follow execution | Per step: "Started, waiting for your approval", "Run started", "Did not start" (with Core's reason), "Not installed", "Not allowed to act". A started run is never shown as done. A second start is blocked. | execute `steps[].state/runStatus/reason` |
| 8–9. Verified results and progress | The existing objective page: verified value, results confirmed for this objective vs results awaiting confirmation, remaining | `GET /objectives/{id}/progress` |
| Recovery | "Re-check plan" says whether the plan changed | `POST /objectives/{id}/replan` |

**Workspace safety:**
- Every objective request pins `x-org-id` to the workspace it was made in. Core gives the header precedence over the `org_id` query (`get_org_context`).
- Save, start and re-check are refused, with nothing sent, if another tab switched workspace.
- A preview that arrives after a newer one is dropped.
- Objective progress is keyed and fetched per workspace (A→B→A).

## 5. Security fix in shared Front code (98f7d1b)

`apiFetch` recovered from "Not a member of the requested organization" by switching the selected workspace and **replaying the same request**. That included POST/PUT/PATCH/DELETE: create, approve, execute. A permission change in workspace A could therefore cause a write in workspace B. It now still repairs the selection but only replays GET/HEAD, and writes surface the original 403. Test: `__tests__/lib/org-membership-write-no-replay.test.ts` fails without the fix.

## 6. Tests and checks at `0ab25f2be`

| Check | Result |
| --- | --- |
| `tsc --noEmit` (whole web app) | PASS |
| Vitest, full web suite | **328 files, 2038 tests: PASS** |
| `next build` (production) | PASS (exit 0). The first attempt exited 1 only on Next.js's security-upgrade notice after all 426 pages had generated, and the retry passed. No upgrade was run; that belongs to `ci/isolated-next-security-*`. |
| ESLint, changed files | 0 errors. Warnings were already in `lib/api.ts` and the run page. |
| New focused tests | `objective-brief` (5), `objective-new-page` (7), `objective-plan-actions` (5), `org-membership-write-no-replay` (2), plus additions to `goals-redesign`. I ran mutation checks: the stale-preview, workspace-switch and write-replay tests each fail when their guard is removed. |
| Backend pytest | Not re-run in this increment (no backend change). |

Regression coverage from the brief:
- **Covered:** workspace A→B→A (keyed progress, refused writes); stale async responses (preview ordering); permission change (membership 403 with no cross-workspace replay); duplicate approvals and starts (lock, plus start blocked after success); unknown evidence (unknown baseline and gap stay "Unknown"); interrupted runs ("Did not start" with reason; the run detail heading reflects state); responsive (390 px and 1440 px captures).
- **Not covered:** expired sessions (no new code path); desktop session recovery (see §8).

## 7. Rendered evidence and accessibility

Evidence is in `docs/delivery/evidence/front-2026-12-07/`. It comes from the local shot harness (fixtures in Core's shapes, fake session), **not production**.

| Screen | axe WCAG 2.2 AA | Keyboard / focus |
| --- | --- | --- |
| `/objectives/new` after preview, 1440 and 390 | 0 violations | The form is fully operable by keyboard. |
| Objective page, 1440 and 390 | 0 violations | |
| Start-steps confirmation | 0 violations | Focus opens on **Cancel** (safe default). Escape closes, and focus returns to "Start ready steps" (fixed in 0ab25f2; it was lost to `<body>`). |

Accessibility findings still open:
- **A1:** the brand green `#0b8a5c` fails AA with white text (4.37:1). This is a design or founder decision; the proposal is `#087a51`, at 5.37:1 on white.
- **A4:** 54 uses of faded muted text need checking one by one.
- **A5:** the Ask Gravitre dock still covers content at the bottom of the page. It is visible in `objective-started-390.png`.

## 8. Not run (honest)

- **Authenticated hosted acceptance (gravitre.app):** NOT RUN. There is no isolated hosted environment or authorized session here, and production may predate these routes (§2).
- **Plays production acceptance workflow:** NOT RUN. It needs a `workflow_dispatch` with the production secrets.
- **Signed Windows/macOS desktop packaging and physical install:** NOT RUN. There are no signing credentials and no Windows or macOS host. Manifest-only evidence is not offered as a substitute.
- **Voice surfaces, billing/MSP, connector onboarding:** not changed in this increment.

## 9. Contract requests for Codex (typed), updated

- **CR-1 (P0), still open:** goals created in the wizard never become objectives, so `/objectives/{id}/*` returns 404 for them. The new `/objectives/new` flow sidesteps this for new objectives, but the wizard and existing goals still need either `category="objective"` plus a `contract`, or a promote endpoint.
- **CR-2, still open (hardening):** `execute_objective` passes `(user, org, "member")` instead of depending on `require_org_member`.
- **CR-3, still open:** `GET /objectives/{id}/runs | approvals | outcomes`. Without these, stage 7 cannot link to a run (there is no Play run GET), so Front links to the Play and to the Decision queue.
- **CR-4, corrected:** the preview already returns the contract, the clarifying question, feasibility and the capability ledger. The remaining gap: `GET /objectives/{id}/progress` should also return `feasibility`, `plan.unlocks` and each step's `approvals`, so a saved objective can show them without re-planning.
- **CR-5 / CR-6:** unchanged (a single status type; per-user evidence checks).
- **CR-7 (new): an idempotency key on execute.** `POST /objectives/{id}/execute` creates new Play runs on every call. Front blocks a repeat within the page, but a reload, a second tab or a network retry can start duplicate runs. Request: accept an `Idempotency-Key` header, return the original result for a repeat key, and reject a second execute while runs from the first are still pending.
- **CR-8 (new, info):** `execute` returns `reason` as `HTTPException.detail`, which may be a string or an object. Please document it as a `{code, message}` object.

## 10. Next Front task

1. The Ask Gravitre dock overlap (A5), so the bottom of every page stays reachable.
2. The approval queue and Trust & Safety journeys: the same pass on rendered screens, keyboard use and honest status.
3. Rewire the wizard's approval step to `/objectives/new`, or to `promote` once CR-1 lands.
