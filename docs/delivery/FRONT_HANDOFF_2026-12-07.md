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

---

## Addendum B: increment after 0ab25f2be (source SHA `bf72660968a1f63b425503b9af9a8aec0307c563`)

Branch: `claude/pensive-edison-wq49yx`. Commits: `73ddd5e9f` (dock focus), `1f4e3bd67` (approval receipts), `bf7266096` (settings, billing and Trust & Safety AA fixes).

### B1. Changed files (sha256 prefix, git blob prefix at HEAD)

| File | sha256 | blob |
| --- | --- | --- |
| `apps/web/__tests__/gravitre/ai-helper-mobile-offset.test.ts` | 7fa34824096505ac | 84bbe43e8a57 |
| `apps/web/__tests__/gravitre/approval-local-review.test.tsx` | c790526f3b36ae9a | 4b011d57cef7 |
| `apps/web/__tests__/lib/approval-receipt.test.ts` | fec1699027087716 | 873a6c0982a4 |
| `apps/web/app/(app)/approvals/page.tsx` | d7297d69cd4c7224 | 4284759303b7 |
| `apps/web/components/gravitre/app-shell.tsx` | a1ea6da5f5ea79fb | 7c7087c50efd |
| `apps/web/components/settings/organization-settings.tsx` | 5939cc8b770fb3dd | 60b2fe6683f1 |
| `apps/web/components/settings/settings-kit.css` | aff26c3c9124f87c | c79c24c2f4a9 |
| `apps/web/components/trust-safety/trust-safety-approvals.tsx` | b5908cf65eabd233 | d05f3a1b1556 |
| `apps/web/components/trust-safety/trust-safety-audit.tsx` | c69853076edecab8 | 1b5384a17c7c |
| `apps/web/components/trust-safety/trust-safety-roles.tsx` | a5b480c89e11a708 | ca81a0ac4e1c |
| `apps/web/lib/approvals/approval-receipt.ts` | 37e2edd63793a72b | 5d58c1811b3a |

No backend, migration or Voice files changed.

### B2. What changed

- **A5 closed (dock overlap).** The scrolling `<main>` reserves scroll padding for the Ask Gravitre launcher and the mobile action docks, so keyboard focus scrolls clear of them. A Tab sweep at 390 px went from 67% coverage (approvals "Filter by risk") to none. The only residual is "View history" at 820 px: 9% covered, at the end of the content.
- **Approval receipts follow Core.** `lib/approvals/approval-receipt.ts` writes the toast only from Core's response (`success`, `message`, `status` / `run.status`). A recorded vote that still needs another approver says so. An "already decided" 409 shows as a neutral notice, "Someone already decided this. Your decision was not applied.", where it used to be a success toast. This change is used on both the Approvals page and the Trust & Safety approvals view.
- **WCAG AA fixes:**
  - The settings group labels and hints had 3.11:1 contrast; they are now 4.9:1.
  - The workspace logo file input now has an accessible name.
  - Audit rows use their visible text as their name (WCAG 2.5.3).
  - The role matrix scroll region is now focusable and named.

### B3. Verification at `bf7266096`

- `tsc --noEmit`: PASS.
- Vitest (`__tests__/gravitre`, `__tests__/settings`, `__tests__/lib`): 220 files and 1520 tests, all PASS.
- **axe (WCAG 2.2 AA, shot harness, not production).** Evidence is in `docs/delivery/evidence/front-2026-12-07b/`, with before results in `journeys-before-*.json`.

| Screen | 1440 before → after | 390 before → after |
| --- | --- | --- |
| billing-states | 3 → 0 | 0 → 0 |
| settings (general) | 1 → 0 | 1 → 0 |
| settings-audit | 6 → 0 | 0 → 0 |
| settings-roles | 0 → 0 | 1 → 0 |
| settings-security, settings-environments, notifications | 0 | 0 |
| connector-detail, marketplace, approvals, connectors | only A1 (brand green) | only A1 |

- **Console errors:** only harness noise remains. That means the Vercel analytics script blocked by the dev CSP, plus tunnel failures for external logo images. The billing shot also logs one React warning, "Encountered a script tag while rendering". It comes from the harness-only inline bootstrap script in `app/e2e/shots/layout.tsx:149`, not from product code.

### B4. Integration with Algo's candidate (`experiment/voice-chromium-core-joined-20261204`)

- A local merge of this branch into the candidate gives merge `a23781adb`. There is **one conflict**, in the imports of the runs page. The resolution is the union of both import lists, adding `runHeadlineFallback` after the candidate's imports. The resolved file is sha256 `a30da3bfed46511439ba0327ae6d44027367c901e8d82a338f267c26d3dd5fbb`, blob `3071ef5176e9a1da17ec6489e3a02126664c2bf6`.
- On the merged tree, tsc and test failures are **identical to the candidate alone**: 2 tsc errors in `hooks/use-voice-duplex-session.ts` (`onActiveChange`, `onStarted`) and 4 failing Voice tests (voice-audio-output, voice-overlap-duck, voice-pcm-diagnostics). They are pre-existing, Voice-owned, and not touched by Front.
- **batchId:** no repair is needed, and none is duplicated. Core returns `batchId`, and the client never reads the batch ID (items are keyed by `itemKey`), so mixed versions stay compatible in any rollout order.
- **Ask for Algo:** the candidate's `runApprovalReceipt` (`lib/runs/run-outcome-display.ts`) and Front's `approvalReceipt` overlap. After the merge, please keep one, so approval copy has a single source.

### B5. For Codex review (via Algo)

- `backend/app/routers/enterprise.py` (c462ca4, admin gating) is a Core authorization change made earlier on this branch with the owner's OK. It needs Core-owner review before merge.
- CR-1 to CR-8 are unchanged from §9.

### B6. Still NOT RUN

Hosted authenticated acceptance on gravitre.app; the Plays production acceptance workflow; signed Windows/macOS desktop packaging and physical install. The blockers are the same as §8.

### B7. Next Front task

A1 is still waiting on a design or founder decision on the brand green. Front's next tasks:
1. The Tauri companion's session-recovery and deep-link code paths, which can be tested without signing.
2. The wizard → `/objectives/new` rewire.

---

## Addendum C: integration with Algo's candidate, the shared approval receipt, and the desktop session (Front head `ee73a1202`)

### C1. Candidate

- `2bbac56` is **not on GitHub**: `GET /commits/2bbac56` returns "No commit found", and no remote branch contains it. I integrated against the newest pushed candidate instead, `experiment/voice-chromium-core-joined-20261204` at `d97b33a49`. **Algo: please push `2bbac56`** and I will re-run this merge on it.
- The integration merge commit is `f27b06bf89300120af4f36d16c7725ee7d15909c`, made locally and **not pushed**, because Front pushes only to its own branch.
  - Delivered as `docs/delivery/patches/front-integration-f27b06bf8.bundle` (sha256 `594402c48c994f8fc67fb50240abcba83ab7f08e7767235ea4cbe224bf798692`, 7 KB). It contains only the merge commit and needs `d97b33a49` and `origin/claude/pensive-edison-wq49yx@ee73a1202`.
  - Apply: `git fetch <bundle> front-integration-f27b06bf8:front-integration && git checkout front-integration`.

### C2. Conflicts and how they were resolved

| File | Resolution | sha256 / blob at `f27b06bf8` |
| --- | --- | --- |
| `apps/web/app/(app)/runs/[id]/page.tsx` | Union of the two import lists, the same as the previous resolution. | a30da3bfed465114 / 3071ef5176e9 |
| `apps/web/lib/runs/run-outcome-display.ts` | `runApprovalReceipt` is now `export { decisionReceipt as runApprovalReceipt } from "@/lib/approvals/approval-receipt"`. Same wording; your `run-approval-receipt.test.ts` passes unchanged. | 0c904b8c79ec7a65 / 788dcc25a028 |
| `apps/desktop/src/lib/api.ts` | **Your design kept**: `DesktopSessionChangedError`, the scope check on `approve(id, stillCurrent)`, and session identity. One fix added (below). | 0ba82fe667293aa8 / 30198aa48433 |
| `apps/desktop/src/store.tsx` | **Your design kept**: the generation scheme and the approval window. I added the same scope check to the assignments, activity and totals loaders (only approvals had it). Approval toasts use the shared desktop receipt (`lib/receipt.ts`). | e25b632bf681dca3 / 9e62f4bd39a8 |
| `apps/desktop/tests/approval-window.test.mjs` | One assertion changed; see the fix below. **Needs your review.** | 68781840ea5f42fc / edb9384e95a0 |
| `apps/desktop/src/__tests__/session-recovery.test.ts`, `vite.config.ts`, `package.json` | Front's Vitest tests are adapted to your `approve(id, stillCurrent)`. `pnpm test` runs both Vitest (`src/**`) and `node --test tests/*.test.mjs`. | (see bundle) |

**The fix (desktop refresh).** On the candidate, a token refresh that finishes after the same sign-in switched workspace throws the new tokens away.
- Supabase refresh tokens are single-use, so the stored refresh token is already spent at that point. The next refresh fails and signs the person out.
- After Supabase's reuse window, reusing a spent token can also revoke the whole session family.
- The merge now does this:
  - **Same sign-in** (same refresh token) **switched workspace:** keep the rotated tokens on the current session, and still refuse the stale caller with `DesktopSessionChangedError`.
  - **Different sign-in:** discard the tokens, as before.
  - **A 401 from an old session:** does not sign out its replacement.
- Your test "an old in-flight refresh cannot restore a previous workspace or send an approval" still asserts that the old workspace is not restored and that no approval is sent. It now also expects the rotated tokens to be kept.

### C3. Verification on the merged tree (`f27b06bf8`)

- **Web `tsc`:** only the 2 Voice errors that the candidate already has (`hooks/use-voice-duplex-session.ts` `onActiveChange`, `onStarted`).
- **Web Vitest:** 2121 passed, 4 failed. The failures are the same Voice tests that fail on the candidate alone (voice-audio-output ×2, voice-overlap-duck, voice-pcm-diagnostics).
- **Desktop:** Vitest 16/16, node:test 5/5, and `vite build` all pass. `cargo check` passes on Front's branch with the keyring change.

### C4. One Core-authoritative approval receipt (Front `ee73a1202`)

- `lib/approvals/approval-receipt.ts`:
  - `decisionReceipt(decision, status)` uses the run page's wording verbatim.
  - `approvalReceipt(result)` builds on it: a Core failure is shown as a failure; a vote that still needs another approver is titled **"Approval recorded"**, not "Approved"; and when Core reports no status, nothing is claimed beyond "Approval submitted".
- The run page, Approvals and Trust & Safety now share it. The desktop app has the same rules in `apps/desktop/src/lib/receipt.ts`; it can't import the web toast module.

### C5. batchId: source-level contract

`apps/web/__tests__/lib/approval-batch-contract.test.ts` reads Core's `normalize_batch_for_api` and the `ApprovalBatchItemDecision` aliases next to `types/api.ts`. It checks that:
- the batch field names match exactly, and Core sends `batchId`, not `id`;
- the item field names match exactly;
- the decide request uses the aliases Core accepts;
- no web code reads `batch.id`.

No repair is needed, and none was duplicated.

### C6. Desktop (Front commits `2fb5ddbe7` and `b4d119d0e`)

- Feeds, refresh and approvals now stay in the workspace they were started in. These were reconciled with the candidate as described in C2.
- **Session tokens are moved into the OS credential store** (keyring 3.6):
  - macOS Keychain, Windows Credential Manager, or Linux Secret Service.
  - Three Tauri commands, with a fixed list of allowed secret names.
  - localStorage now holds only non-secret metadata. Tokens left there by an older build are migrated on first launch and then removed.
  - With no credential store, tokens are kept in memory only, and Settings says the person will sign in again next launch.
  - This change applies cleanly on top of `f27b06bf8`: it touches `session.ts`, `App.tsx`, `Settings.tsx` and the Rust side, none of which the candidate changed.
- **Recommended, not done** (release infrastructure): add `pnpm test` to `.github/workflows/desktop-tauri.yml` before `tauri-action`.
- **Still NOT RUN:** signed macOS/Windows builds, notarization, the updater (`createUpdaterArtifacts: false`), and installs on real devices. These need signing credentials and real devices.

---

## Addendum D: objective journey (CR-1 and CR-7, Front side) and the brand proposal (head `1b4c5575e`)

- `41c3c2b1a`:
  - **CR-1, Front side:** a new goal in the wizard can be sent to `/objectives/new`, prefilled with the statement and target. Nothing is saved until the person previews and saves there. Existing legacy goals keep the wizard: turning them into objectives still needs Core's promote endpoint (**CR-1 Core part, open**).
  - **CR-7, Front side:** every start attempt sends an `Idempotency-Key`. If the outcome is unknown (network failure, timeout or 5xx), the page says it couldn't confirm, links to the runs list, and a retry reuses the same key. A 4xx response ends the attempt. Duplicate protection depends on Core honouring the header (**CR-7 Core part, open**). The page claims nothing about duplicates.
  - **CR-3:** still blocked on Core (`GET /objectives/{id}/runs|approvals|outcomes`). The page does not invent runs or outcomes.
- `4efba2ffb` and `1b4c5575e`: the brand green AA proposal, `docs/delivery/proposals/BRAND_GREEN_AA_PROPOSAL.md`. **Not applied.**
- **Checks at `41c3c2b1a`:** `tsc` passes; Vitest 330 files and 2057 tests pass; axe shows 0 violations on `/objectives/new` (prefilled) and the objective page at 1440 and 390 px.

| File | sha256 | blob |
| --- | --- | --- |
| `apps/web/__tests__/gravitre/goals-marketplace-journeys.test.tsx` | 1658f8d3db154a2e | e3957ff7827b |
| `apps/web/__tests__/gravitre/objective-plan-actions.test.tsx` | 5b182444a0ba8b53 | f818fae752eb |
| `apps/web/__tests__/lib/objective-brief.test.ts` | 3f54266516189f5f | 60accb2f40bf |
| `apps/web/app/(app)/objectives/new/page.tsx` | 9e01af6c29abcce9 | 73d225fefed4 |
| `apps/web/components/gravitre/goal-workflow-wizard.tsx` | 6e62b67ebbff0d3d | c3d11aea05f7 |
| `apps/web/components/objectives/objective-plan-actions.tsx` | d2f22597138fbf8d | 5b6182df5348 |
| `apps/web/lib/api.ts` | d12a490b237ddcab | 52f99fbf2ba6 |
| `apps/web/lib/objectives/objective-brief.ts` | cf8ccfa5df4b4631 | c91c0e6e5220 |

---

## Addendum E: approved green applied, Core 403 tests, objective contract, a11y sweep, desktop recovery (head `0ad8cb114`)

- `4752d860b` **Light-mode green applied** (approved): light tokens `#0b8a5c` → `#087a51`. Dark mode is pinned to `#0b8a5c`. `brand-green-contrast.test.ts` holds every light green token to at least 4.5:1 on white and on `#f4f4f1`.
- `625ffb0fa` **Intentional Core 403s:**
  - `core-403-contract.test.ts` reads Core's own wording and proves that capability, admin, owner, "Not a member of this organization", SCIM tier and missing-org refusals cause no workspace recovery, no retry and no switch.
  - Only "Not a member of the *requested* organization" recovers, and only for GET/HEAD.
  - Approvals, the objective preview and save, and the desktop companion all show Core's own text.
- `f4c719b59` **Objective progress now renders the whole `objective_progress` payload:**
  - `planHistory` lists each revision with Core's `_save_plan` reason (`initial`, `scheduled`, `provider_unavailable`). An unknown reason reads "Reason not recorded".
  - `truthRule` is shown.
  - Each supporting metric shows its `attributedToObjective` amount.
  - `remaining` is direction-neutral; null stays "Unknown".
  - Non-active `goals_status_check` statuses are named. `completed` reads "Marked complete", never as a verified outcome.
  - The top bar's avatar initials are aria-hidden (WCAG 2.5.3).
- `a3b65820d` **Fresh-CSS accessibility sweep.** The dev server had been serving stale CSS, so earlier rendered checks may have measured the old green. After a clean restart, axe (WCAG 2.2 AA) at 1440 and 390 px across 50+ shot routes found and fixed:
  - agent detail active tab (4.37:1);
  - light-only kit literals (Trust & Safety, Intelligence overview fills, agent overlay button);
  - the builder edge, which was a role-less path with `aria-label` and no keyboard access, plus its handles at 20px (now 24px);
  - an unlabelled Department select;
  - the metrics scroll region and icon-only buttons at 390 px;
  - the warning pill (4.44:1).
- `0ad8cb114` **Desktop recovery:**
  - A dropped connection, 408 or 5xx during approve or reject now reads "couldn't confirm this decision; check Approvals before deciding again". It is never reported as a failure or a success.
  - Reject handles 409 as neutral.
  - Load errors say "Can't reach Gravitre right now…" instead of "Failed to fetch". Core's refusal text is kept.

**Checks at `0ad8cb114`:**
- web: `tsc` passes; Vitest 332 files and 2081 tests pass;
- desktop: `tsc` passes, 18 Vitest tests pass, `vite build` passes;
- axe: 0 violations on every shot route swept, at both widths.

**Open with Core (unchanged):**
- CR-1: promote a legacy goal.
- CR-3: objective runs, approvals and outcomes.
- CR-7: honour `Idempotency-Key` on `/objectives/{id}/execute`.
- Open finding: dark-mode text green at 4.36:1.

**NOT RUN:**
- hosted gravitre.app acceptance;
- Plays production acceptance: this diff touches the Workflows builder and the Plays, Workflows and Schedules styling, so AGENTS.md acceptance is required after merge;
- signed packaging, the updater, and device installs.

| File | sha256 | blob |
| --- | --- | --- |
| `apps/web/app/globals.css` | 7b3056266a60b5b0 | 004cdca8c9cd |
| `apps/web/__tests__/lib/brand-green-contrast.test.ts` | d49df70f7571c84e | 67527304d94b |
| `apps/web/__tests__/lib/core-403-contract.test.ts` | 43b4d019bf0743e4 | dfbee02fbfe8 |
| `apps/web/app/(app)/objectives/[objectiveId]/page.tsx` | e2cc5483df0d59a9 | 43bd5c725ff6 |
| `apps/web/components/gravitre/top-bar.tsx` | 45412e3427371cac | 5d7e9c0bf5fe |
| `apps/web/app/(app)/workflows/[id]/builder/page.tsx` | 0b183d2ceb612014 | 56568641d3c2 |
| `apps/web/components/workflows/builder-node-chrome.tsx` | c748465357374ebd | 38f79d0acd8e |
| `apps/web/app/(app)/metrics/page.tsx` | 7d8979623f69d3d5 | 23b6503a1ecb |
| `apps/web/app/(app)/agents/new/page.tsx` | 12c6b79834995381 | 97a1e9721a03 |
| `apps/web/app/(app)/agents/[id]/page.tsx` | 1ae5bc1faa115354 | b52eebfcbb61 |
| `apps/web/app/(app)/trust-safety/gv-trust.css` | 0f3b159976b8cf8f | 16265b56c479 |
| `apps/web/components/intelligence/overview/overview.css` | 599aa1f5412be35a | bdcd1b5a2e1f |
| `apps/web/components/agents/overlays/overlays.css` | 88e7e79f24b4284c | 3f288a3df252 |
| `apps/web/components/gravitre/business-outcome/business-outcome-view.tsx` | f1484d1df1ca98be | eaf3b54c09de |
| `apps/desktop/src/lib/receipt.ts` | ef4cf6ee417979aa | 081d95f5d5ac |
| `apps/desktop/src/store.tsx` | da61d80128f24d2e | e54954b7287f |
| `apps/desktop/src/views/Approvals.tsx` | 2020ed25c34774e9 | 171e620b5f54 |


---

## Addendum F: CR-3 Front side, Next.js security patch, dark-green proposal (head after `e2b567129`)

**Core baseline check.** A `git fetch` today found no branch carrying CR-1, CR-3 or CR-7. The Front integration therefore targets the typed contracts in `FRONT_HANDOFF_2026-12-06.md` and fails closed. **Algo:** please push Codex's CR patches, or name their SHAs.

- `e2b567129` **CR-3, Front side:**
  - The objective page reads `runs`, `approvals` and `outcomes`.
  - 404/405/501 mean the route is not served yet: the page points to Activity and Approvals and invents nothing. A 403 or 5xx surfaces as an error.
  - A finished run is never shown as the objective moving, and only verified outcomes show a value.
  - Requests are keyed by workspace.
  - If Core's shapes differ from the request, `normalizeRuns` and `normalizeOutcomes` are the single adapter to change.
- **CR-1, not built:** the shapes for canonical resolution, legacy preview and promote were never agreed. Front keeps sending new goals to `/objectives/new`, legacy goals stay in the wizard, and nothing creates an objective silently. Front needs the typed request and response for preview versus promote.
- **CR-7:** unchanged. `Idempotency-Key` is still sent and the unknown-outcome copy is still shown. Retries stay manual until Core returns the original run or the attempt's disposition. Front needs that response shape, for example `{replayed: true, playRunIds}` or `409 {attemptKey, playRunIds}`.
- `5116ade97`: the account button is named by sr-only text (Label in Name, which still failed in dark mode).
- **Next.js security (not merged):**
  - Dev server version is `next@16.4.2`. The npm advisory database lists 7 moderate advisories for `>=16.0.0 <=16.4.4`: GHSA-mfr8-8qww-v76h, GHSA-vc7v-qv4w-wrv8, GHSA-7qx7-33qx-rqx2, GHSA-f3mh-rxg3-f5g2, GHSA-pc58-hwjq-p385, GHSA-rhh4-g77r-r9qj and GHSA-vvgp-ww4w-46vf.
  - The prepared hotfix `dc9ba2f77` pins `16.4.5`, the smallest patched release. It was cherry-picked cleanly onto `cfc4e074f` as `818419efc` (branch `front/next-security-16.4.5`, local only).
  - Checks on that tree: frozen-lockfile install; `tsc` passes; Vitest 332 files and 2081 tests pass; `next build` passes (427 pages).
  - `pnpm audit --prod`: Next advisories 7 → 0. The 12 other findings (sharp, nanoid, postcss and others) already exist on the baseline and are unchanged.
  - Bundle: `docs/delivery/patches/front-next-security-16.4.5.bundle` (sha256 `3b7c0e93…`). Patch: `front-next-security-16.4.5.patch` (sha256 `b9798e5c…`).
  - **Deployment implication for Algo:** this changes the deployed web lockfile, so it needs a Vercel rebuild. No Preview or production deploy has been triggered.
- **Dark-mode green:** see `docs/delivery/proposals/DARK_GREEN_AA_PROPOSAL.md`, with patch and bundle `front-dark-green-aa.*` (sha256 `bb85679b…` and `26e99b89…`). **Not applied**, because it changes dark-mode appearance and needs brand approval.

**Checks at `e2b567129`:**
- web: `tsc` passes; Vitest 334 files and 2091 tests pass;
- axe: 0 violations on the objective journey (entry, detail, confirm) at 1440 and 390 px in light, and on the objective page at 390 px in dark.

**NOT RUN:** hosted gravitre.app acceptance, Plays production acceptance, signed desktop packaging, the updater, and device installs.

| File | sha256 | blob |
| --- | --- | --- |
| `apps/web/lib/objectives/objective-activity.ts` | f04cce38367b9e88 | 1aaa5d924580 |
| `apps/web/components/objectives/objective-activity-section.tsx` | 4a8257ca1fd80187 | 21fc20d8f22f |
| `apps/web/lib/api.ts` | fc1b803f09ada862 | 1435f008341e |
| `apps/web/app/(app)/objectives/[objectiveId]/page.tsx` | 20a16102a33abdb8 | 28a9b88ed0cd |
| `apps/web/lib/e2e-shot-fixtures.ts` | c60ec9e12636c19d | e9af8d3bccdf |
| `apps/web/components/gravitre/top-bar.tsx` | 27dd305991eb5a37 | 58ae6e457a1d |


---

## Addendum G: objective-to-solution journey, CR-3 single contract, Next 16.4.5 integrated (head `6d7bc4acd`)

**Commits on `claude/pensive-edison-wq49yx`, all pushed:**
- `82c2e2ae4`: **Next.js 16.4.5**, a `cherry-pick -x` of Algo's `dc9ba2f77`.
  - It is the same dependency change, not a second one: `next`, `@next/bundle-analyzer` and `eslint-config-next` at 16.4.5, with the web and both root lockfiles.
  - Installed with `pnpm install --frozen-lockfile`; the lockfile was not regenerated.
- `4d55bdafe`: **objective-to-solution journey.** On `/objectives/new`:
  - **Clarify** (`needs_metric`): the person picks the number from Core's own metric catalog. Nothing is guessed, and nothing is saved.
  - **What Gravitre will measure**: watched metrics, evidence so far, the source system, and a note that web research never counts.
  - **How Gravitre would do it**: Core's Plays, ranked, each with what it does, the metrics it moves, connections, provider choices (including alternatives that are not connected), approvals, the measurement window, and install state with a set-up link.
  - **Before anything runs**: mirrors Core's `execution_requests` rule: a step starts only if it is installed and in an acting mode. Each step is grouped as would start, needs setting up, observing only, or blocked.
  - **Truth fix:** Core's step status `ready` now reads "Connections ready", not "Ready to run". It only means capabilities are connected; install state is shown separately.
  - **Metric wording:** canonical labels and abbreviations (SLA, MTTA); snake_case keys inside Core's reasons are rendered as words.
- `6d7bc4acd`: **CR-3 single contract**, and the **CR-7 replay display**.
  - Front reads the `activity` block of `GET /objectives/{id}/progress` and no longer calls the three routes Core never served.
  - A missing or partial block falls back to the Activity and Approvals links. It is never shown as empty.
  - `replayed: true` on execute reads "Your earlier attempt already started these steps. Nothing new was started."

**For Codex, via Algo:** `docs/delivery/contracts/CR3_OBJECTIVE_ACTIVITY.md` has the proposed CR-3, CR-7 and CR-1 shapes.
- The Core change CR-3 needs: `run_play` must write `objective_id` into play run metadata, and `objective_progress` must return `activity`.
- CR-1: a preview endpoint and an idempotent promote endpoint, per `goal_id`.
- No Core, authorization, Nexus or Voice code was touched.

**MSP Service Desk browser journey** (the unfamiliar objective):
- The fixtures were generated from Core's real `plan_objective` (MemoryStore, Freshservice connected; `apps/web/lib/e2e-shot-msp-service-desk.json`).
- Driven in Chromium at 1440 and 390 px:
  1. A vague statement, then clarify, choosing SLA compliance, then the plan.
  2. The MSP statement with target 95%: 8 Plays. 6 have connections ready and are not installed; 2 are blocked on Okta. The preview says "Nothing in this plan can start yet".
  3. The top Play opened with the keyboard.
  4. Save, landing on `/objectives/obj_msp_sla`. The page shows "Not yet verified", with the reason "Needs verified tickets resolved within SLA and tickets resolved", Remaining Unknown, and the activity fallback.
- axe: 0 violations at every stage at both widths. Console errors: none from the app.
- The Next dev "1 Issue" badge is the existing theme `<script>` warning, which affects the whole app in dev. Vercel's debug scripts are blocked by CSP in dev.

**Checks at `6d7bc4acd`:**
- `tsc` passes.
- Vitest: 336 files, 2104 tests pass.
- ESLint passes on the changed files.
- `next build` on 16.4.5 passes (427 pages).
- `pnpm audit --prod`: Next advisories 0. Other advisories: 19, none in `next`: browserslist, follow-redirects, js-yaml, nanoid, postcss, sharp, source-map-js, zod, @babel/core, @ai-sdk/provider-utils and baseline-browser-mapping. That is more than the 12 counted at `818419efc`, probably because the advisory database has been updated since. No dependency was changed for them; that needs separate triage by Algo.
- **Deployment implication:** unchanged from F. The web lockfile changed, so the deploy needs a Vercel rebuild. No Preview or production deploy has been triggered.

**NOT RUN:** hosted gravitre.app acceptance, Plays production acceptance, signed desktop packaging, the updater, and device installs.

| File | sha256 | blob |
| --- | --- | --- |
| `apps/web/lib/objectives/objective-solution.ts` | e02f573b24620fdc | 9139497b6830 |
| `apps/web/components/objectives/objective-solution.tsx` | f93c0a232bab574b | 0e0b372d5653 |
| `apps/web/components/objectives/objective-clarify.tsx` | a7030d09bcb4d1c0 | d3f1bd086c24 |
| `apps/web/lib/objectives/objective-activity.ts` | 7f212e29057f2371 | 2d9b33a1c530 |
| `apps/web/components/objectives/objective-activity-section.tsx` | 75a90be4f4d3830d | 2549d0997175 |
| `apps/web/components/objectives/objective-plan-actions.tsx` | f6e90cf557bec2c9 | 61df2f5d184a |
| `apps/web/lib/dashboard/business-kpis.ts` | 49abcf95dd6b3526 | d2584a4f690f |
| `apps/web/lib/api.ts` | 7b3c11a6643cbac6 | 1072be9d9ef0 |
| `apps/web/app/(app)/objectives/new/page.tsx` | 4d5bfc18a8d8cd4b | 6795a4415596 |
| `apps/web/app/(app)/objectives/[objectiveId]/page.tsx` | 68d0342b95996da5 | c3779c876d72 |
| `apps/web/app/e2e/shots/layout.tsx` | 1d63b43e8f29e4a9 | cfdac2c6ab0e |
| `apps/web/lib/e2e-shot-fixtures.ts` | bbdfc2f6aa16e0f3 | 656889abbd30 |
| `apps/web/lib/e2e-shot-msp-service-desk.json` | a02c208e9a873b92 | 6df916fa16bd |
| `docs/delivery/contracts/CR3_OBJECTIVE_ACTIVITY.md` | 84213640349a9c06 | caaf511511a9 |
| `apps/web/pnpm-lock.yaml` | 12fcf3bb87e1381c | 0ffd525a47b6 |
| `pnpm-lock.yaml` | 9455be86e33945df | 391dba941004 |


## Addendum H: Goals own objectives, Top recommendations, dark green integrated, desktop links (head `c260481a9`)

**Commits on `claude/pensive-edison-wq49yx`, oldest first:**

| SHA | What |
| --- | --- |
| `01a262623` | Goals own objectives: `/goals/new` creates them, `/goals/[id]` shows objective progress when `category == "objective"`, and `/objectives/*` redirect there. Plays gets tabs: Top recommendations, My plays, and Explore the library. |
| `e02ea2eac` | Top recommendations show their basis: goal plan, Nexus evidence, both, or library. One featured Play, then groups per goal; evidence strength, impact and measurement lines; details behind a disclosure. |
| `5dbee640b` | The approved dark-mode green correction, integrated from `front/dark-green-aa` (`2468d7c43`): kit fill and text roles. No new colour values; light mode unchanged. |
| `c260481a9` | Desktop: `gravitre://open` links, a switch confirmation for links to other workspaces, OS notification targets, workspace-tagged notices, and the missing-approval safety state. |

**Core and Nexus dependencies (asks, no new routes used):**
- **Top recommendations** reads only existing contracts:
  - objective progress (`plan[]`, `metricKey`, `target`, `period`, `current`);
  - `GET /api/intelligence/overview/evidence-recommendations` (`finding.evidence_strength`, `finding.record_count`, `sources`, `business_impact`, `causal_claim`, `approval_required`);
  - `/api/plays` readiness and installation.
- **Ask, Nexus:** add a vendor label to each `sources[]` entry. `connector_id` is a connection id, so the Front shows only "in N connected systems".
- **Ask, Nexus:** a confidence or evidence-strength field on plan steps would let goal-plan rows show certainty. Today only evidence rows can.
- **CR-1:** goal promotion is still waiting for Codex's agreed contract. The Front does not create or promote goals beyond the existing objective create call.
- **CR-3 and CR-7:** unchanged since G.

**Rendered checks** (local dev against fixtures; Chromium; axe WCAG 2.2 AA):
- **Plays, Top recommendations:** 0 violations at 1440 light, 390 light and 1440 dark.
- **Dark sweep after the green integration:** 0 violations on home, goals, plays, marketplace, connectors, agents, approvals and assignments.
- **MSP journey** (Goal, then clarify, plan and save): 0 violations at all 4 stages at 1440 and 390. Save navigates to `/goals/obj_msp_sla`; the harness then redirects to login because it has no Supabase session, which is expected.
- **Console:** only the existing dev-only Vercel script CSP blocks.

**Automated checks at `c260481a9`:**
- Web: `tsc` passes. Vitest: 339 files, 2131 tests pass. ESLint passes on the changed files. `next build` passes (428 pages, at `01a262623`).
- Desktop: `tsc -b` and `vite build` pass. Vitest: 5 files, 26 tests pass.
- No dependency changes in this addendum.

**NOT RUN:**
- Plays production acceptance (no `workflow_dispatch` or production secrets).
- Authenticated gravitre.app UI.
- Vercel and Railway deploy checks (nothing is merged).
- Signed desktop packaging, the updater and device installs.
- Native notification click on real macOS or Windows. The target is opened on window focus within 2 minutes; this needs a device check.

| File | sha256 (first 16) |
| --- | --- |
| `apps/web/lib/plays/top-recommendations.ts` | 466dc43efbf7f3f8 |
| `apps/web/components/plays/top-recommendations.tsx` | 0cd24e2ed195a626 |
| `apps/web/components/plays/top-recommendations.css` | 2c772b49ecb74d8a |
| `apps/web/lib/intelligence-evidence-api.ts` | 0e6b6fc443418cf1 |
| `apps/web/components/workspace/workspace.css` | cf89aaa5dd5a8e4b |
| `apps/web/components/home/v3/home-v3.css` | dfcd90c7b19156b8 |
| `apps/desktop/src/lib/links.ts` | df4308e994a81c22 |
| `apps/desktop/src/store.tsx` | 0998b08b96200af0 |
| `apps/desktop/src/views/Approvals.tsx` | 50604fd01def3851 |
| `apps/desktop/src/Overlays.tsx` | 777580efc6b99fe9 |

**Design review:** https://claude.ai/artifact/Wakix1wjUL1diRZeXD7QM6 opens on a scored comparison of A and B. The recommendation is A, Outcome ledger, with B's master-detail for My plays and Explore at 1280px and wider. The major visual redesign waits for the founder's decision.

## Addendum I — Top recommendations: evidence strength vs goal fit

- Commit: `8f386c9dd` on `claude/pensive-edison-wq49yx` (not merged).
- Change: rows tag Nexus evidence as "Confirmed match" / "Possible match" (from `finding.evidence_strength`), separate from goal relevance; a set-up state every row in a group shares is said once in the group header; the featured card no longer repeats its summary, home goal, evidence line or set-up track inside its disclosure.
- Core/Nexus dependencies: none new. Existing contracts only (`/api/plays`, objective progress, `/api/intelligence/overview/evidence-recommendations`). Open asks unchanged: vendor labels on evidence `sources`; a confidence field on plan steps.
- Tests: web 339 files / 2134 tests pass; tsc and ESLint clean on changed files.
- Browser: `/e2e/shots/plays` axe 0 violations at 1440 light, 390, 1440 dark. Console: only the dev-only Vercel analytics CSP block (pre-existing).
- NOT RUN: Plays production acceptance, authenticated gravitre.app UI, deploy checks (no merge, no deploy).
- Portable: `lib/plays/top-recommendations.ts` helpers `sharedSetup`, `relevanceOf`, `strengthLabel` are pure and UI-agnostic.

| File | sha256 (first 16) |
|---|---|
| apps/web/lib/plays/top-recommendations.ts | af4dd68954c19b4e |
| apps/web/components/plays/top-recommendations.tsx | 6a34fc76b36a5fb9 |
| apps/web/components/plays/top-recommendations.css | a66645b823e11b29 |

## Addendum J — Gen 2 Goal detail and Goals overview

- Commits on `claude/pensive-edison-wq49yx` (not merged):
  - `a9f73b3af`: Goal detail, with the outcome ledger, verified progress and next step;
  - `9a0633762`: Goals overview.
- **Goal detail.** The hero separates verified from awaiting confirmation, and only verified entries carry a value. The ledger is built from canonical Core rows only: `play_business_result/v1` filtered by `metadata.objective_id`, plus the CR-3 activity block when Core serves it. It has filters, 8 entries per page and honest notes for unread Plays or incomplete totals. The plan section has per-step verified counts and a revisions list. The next-step card is in-flow on mobile and never fixed over content.
- **Goals overview.** Each row reads `GET /api/goals/objectives/{id}/progress` (up to 40, keyed by org) and shows "N of target" plus "N awaiting confirmation, not counted". Unmeasured goals say "Needs a number" and get no bar. The four counts come only from loaded reads. "Waiting on you" uses `/api/approvals` with the same SWR key as the top bar. "Add a measure" opens the edit flow and is **not** promotion.
- **Core dependencies (Codex):**
  - CR-1 promotion: proposal in `docs/delivery/contracts/CR1_GOAL_PROMOTION.md`. It requires the same ID, `expected_revision`, atomicity, idempotency and explicit confirmation. Front ships no promotion UI until Core serves it.
  - CR-3 activity: not served. The ledger degrades and says so.
  - `/api/plays/{key}/outcomes`: `limit` is applied before the Play filter, so a busy Play can hide older rows for a goal. Front flags incomplete totals by comparing with `attributedToObjective`.
- **Tests:** web 340 files, 2157 tests pass. tsc and ESLint are clean on the changed files. New tests: `outcome-ledger.test.ts` (14), `goals-overview.test.ts` (6) and the updated `objective-progress-page` and `goals-redesign` tests.
- **Browser (shot harness, dev server):**
  - Goal detail `obj_meetings` and `obj_msp_sla`: axe 0 at 1440, 768 and 390, light and dark.
  - `/e2e/shots/goals`: axe 0 at 1440 and 390, light and dark.
  - Console shows only the dev-only Vercel analytics CSP block and the pre-existing next-themes script-tag warning, which also appears on unchanged routes.
- **Dependencies:** none added.
- **NOT RUN:**
  - Plays production acceptance;
  - authenticated gravitre.app UI;
  - Vercel and Railway deploy checks (no merge, no deploy).

| File | sha256 (first 16) |
|---|---|
| apps/web/lib/goals/outcome-ledger.ts | f424211b7f59744c |
| apps/web/components/goals/objective-goal-page.tsx | 6d43ddb84d6586b8 |
| apps/web/components/goals/goal-ledger.css | c15193c8f0ba6505 |
| apps/web/lib/api.ts | 8dd9961b629283f5 |
| apps/web/lib/goals/goals-overview.ts | 42c7d5053bc68b13 |
| apps/web/components/goals/goal-row.tsx | 571026539519824e |
| apps/web/components/goals/goal-card.tsx | 59a8f81555a6fc3f |
| apps/web/app/(app)/goals/page.tsx | 6fa91e248284e79b |
| apps/web/components/goals/goals.css | 2cc3b187130f6162 |

## Addendum K — My plays master-detail; joined-source check for promotion and CR-3

- Commit: `2ca48f265` on `claude/pensive-edison-wq49yx` (not merged). It builds on `9a0633762` (Goals overview) and `a9f73b3af` (Goal detail).
- **Joined-source check (2026-12-07).** Candidate `625b1d0d` is **not reachable** from this session: it is not on any of the repository's remote branches after a full fetch. Front searched `main` and the 40 most recent branches for Core goal promotion (`promote`, `expected_revision`, `Idempotency-Key` in `routers/goals.py`, `goal_records.py` and `objective_capability_composer.py`) and found no promotion route, revision guard or receipt-backed progress block. The canonical Master Plan (newest copy on `docs/front-005-expert-ux-acceptance-20261205`) has no promotion contract.
  - **Ask (Algo/Codex):** push the joined candidate, or give the branch and route names for promotion and receipt-backed progress.
  - Front will integrate those exact endpoints; the CR-1 proposal is only a fallback shape. No route was invented, and no promotion UI ships until then.
- **My plays changes:**
  - The detail panel is sticky at 1024px and wider. It leads with the next grant or "Finish setup" plus Preview a run, then shows the authority ladder (Passed / Current / Can be granted / Locked), facts, connectors, and the latest 3 Core results from `GET /api/plays/{key}/outcomes?limit=20`. Only verified rows carry a value.
  - "How authority works" is one disclosure, replacing three cards that repeated the tab counts.
  - Below 1024px a play opens `/plays/{key}`. Phones default to cards and hide the hero illustration; the stats and filters are unchanged.
  - Department moves to the detail between 1024 and 1439px.
- **Fixes:**
  - A table row opened twice when its name button was activated.
  - Table header and description contrast (3.2–3.4:1, now token `--ov-muted`).
  - A result with a currency but no `unit` printed as a bare number.
  - Compact currency printed "$184.0K".
- **Core dependencies:** none new. The outcomes limit ordering is still open (see addendum J).
- **Tests:** web 341 files, 2165 tests pass. New: `__tests__/gravitre/plays-my-plays.test.tsx` (6). tsc and ESLint are clean.
- **Browser** (`/e2e/shots/plays?tab=mine`): axe 0 at 1440, 1440 dark, 1280, 390 and 390 dark. Console shows only the dev-only Vercel analytics CSP block and the pre-existing next-themes script warning.
- **NOT RUN (AGENTS.md Automate release):**
  - Plays production acceptance workflow (no `workflow_dispatch` or production secrets);
  - authenticated gravitre.app Plays UI by role;
  - Vercel hero asset check and Railway `/health` SHA (nothing merged).

| File | sha256 (first 16) |
|---|---|
| apps/web/app/(app)/plays/page.tsx | 85f653e7fb90b475 |
| apps/web/components/plays/my-plays.css | a30837a3a4332d89 |
| apps/web/lib/goals/outcome-ledger.ts | d3e18ca892a47b09 |
| apps/web/lib/dashboard/business-kpis.ts | bb32741aaf710f96 |
| apps/web/components/dashboard/dashboard.css | 169a0f470691848e |
