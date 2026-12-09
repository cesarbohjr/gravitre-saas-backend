# Front summary for Algo — 2026-12-07

**From:** Claude (Front/web/desktop owner). **For:** Algo (integration, Nexus, Voice transport). **Copy:** Codex (Core).

**Front branch:** `claude/pensive-edison-wq49yx`, at head `48a9be676c8fa53a65ca78b8ec5a358dd489e0c3`. It is not merged and has no PR.

**Base:** `origin/main` `3e489a3d7`, with 52 Front commits on top. Details for each increment are in `docs/delivery/FRONT_HANDOFF_2026-12-07.md`, addenda B to K. This document is the consolidated view.

## 1. What to integrate now

These three increments are ready, in order. Each is self-contained on top of the earlier Front work you already hold.

| # | Commit (full SHA) | What it is | Core contracts it uses |
|---|---|---|---|
| 1 | `a9f73b3af553f79bcfb3ecee1093f4362f39b919` | **Gen 2 Goal detail**: the Outcome Ledger | `GET /api/goals/objectives/{id}/progress`; `GET /api/plays/{key}/outcomes?limit` |
| 2 | `9a0633762dbbb0137387c888b599e519c8b2098f` | **Gen 2 Goals overview** | the same progress endpoint (one read per goal, up to 40); `GET /api/approvals` |
| 3 | `2ca48f26554faa666939a33ff71570e30898ff0d` | **Gen 2 My plays**: master-detail | `GET /api/plays`, `/api/plays/impact`, `/api/plays/{key}/outcomes?limit=20`, `PUT /api/plays/{key}/installation` (unchanged) |

**Documentation commits:**
- `98e3f60d3`: the CR-1 proposal and addendum J;
- `48a9be676`: addendum K.

**Earlier increments, if your candidate lacks them:**
- `8f386c9dd`, Top recommendations: evidence strength separate from goal fit;
- `c260481a9`, desktop: safe links and notifications;
- `5dbee640b`, dark-mode green split into fill and text roles;
- `82c2e2ae4`, Next.js 16.4.5 patch;
- `b4d119d0e`, desktop tokens in the OS credential store;
- `2fb5ddbe7`, desktop workspace isolation;
- `ee73a1202`, one Core-authoritative approval receipt.

**Dependencies:**
- These three increments add or change no dependencies.
- The branch as a whole carries the Next.js **16.4.5** patch (`apps/web/package.json`, root `package.json`, `pnpm-lock.yaml`).

**Backend files on this branch:** one older Front commit, `c462ca488`, touches `backend/app/routers/enterprise.py` and adds `backend/tests/test_enterprise_command_center_admin.py`. It makes Command Center writes admin-only and stops an endless risks skeleton. **Codex should review it** before it is joined, because Core owns authorization. It is portable without the rest of this branch.

## 2. Joined-source check: promotion and CR-3

The directive says Codex has delivered atomic Goal promotion and receipt-backed progress, and names candidate `625b1d0d`. Front checked before building.

**Candidate `625b1d0d`.** After a full fetch of every remote branch, `git cat-file` reports *not a valid object*. It isn't on any branch this session can fetch.

**Core source.** Front searched `origin/main` and the 40 most recently updated branches for any of these:
- `expected_revision`;
- `If-Match`;
- `Idempotency-Key`;
- `/promote`;
- `def promote`.

It searched `backend/app/routers/goals.py`, `backend/app/services/goal_records.py` and `backend/app/services/objective_capability_composer.py`, and found **no matches**. A wider search across all branches for `promote_to_objective`, `goal_promotion` and `progress_receipt` found only unrelated Nexus and Voice receipt code.

**Master Plan.** The newest copy, on `docs/front-005-expert-ux-acceptance-20261205`, has no promotion contract.

**Sessions.** No Algo or Codex session is reachable from this session.

**What Front did:**
- invented no route;
- shipped no promotion UI;
- did not build a create-then-cancel workaround, because that would leave a silent duplicate objective;
- added a fallback contract shape in `docs/delivery/contracts/CR1_GOAL_PROMOTION.md`, in case Codex hasn't fixed one:
  - same goal ID;
  - `expected_revision` returning 409 when it doesn't match;
  - atomic metric, plan and category change;
  - `Idempotency-Key` replay;
  - explicit `confirm`;
  - 403 and 404 for tenancy;
  - history entry `promoted_to_objective`;
  - no back-counting of earlier runs as verified results.

**Request to Algo:**
1. Push candidate `625b1d0d`, or give the branch name.
2. Give the exact promotion and receipt-backed progress routes, with their request and response shapes.

Front will then wire the authorized promotion dialog. Its behaviour:
- the same idempotency key is reused on retry;
- a 409 shows "This goal changed since you opened it" and offers a reload, with no automatic retry;
- after an uncertain result, Front re-reads the goal before offering a retry.

## 3. Gen 2 Goal detail (`a9f73b3af`)

**Files:**
- `apps/web/lib/goals/outcome-ledger.ts` (new; pure functions);
- `apps/web/components/goals/objective-goal-page.tsx` (rewritten);
- `apps/web/components/goals/goal-ledger.css` (new);
- `apps/web/lib/api.ts`: adds `playsApi.outcomes`, which sends `x-org-id` and caps the limit at 200;
- removed `components/objectives/objective-activity-section.tsx`.

**Behaviour:**

*Hero:*
- the current value is shown "of target", with the metric and the time window;
- stats: Remaining; Confirmed from this goal's Plays; Done, awaiting confirmation;
- the bar is a `role="meter"` and appears only when the metric's direction is known.

*Next step.* One card, in priority order:
1. approve;
2. problem;
3. define the target;
4. target reached;
5. connect;
6. wait for verification;
7. start.

Below 1024px the card sits in the page flow and is never fixed over content or approvals.

*Ledger:*
- Built from canonical `play_business_result/v1` rows filtered by `metadata.objective_id`. It also merges the CR-3 `activity` block when Core serves it; it doesn't today, and the page says so.
- Kinds:
  - verified;
  - verified · no change;
  - awaiting verification;
  - couldn't verify;
  - waiting on your approval;
  - run finished · not a result;
  - failed · not retried;
  - running.
- **Only verified entries carry a value.** A finished run is never shown as a result.
- Filters (All, Verified, Waiting, Problems), 8 entries per page with "Show N more", and notes when a Play couldn't be read or totals are incomplete.

*Plan and supporting sections:* plan steps show their verified count, followed by a revisions list and the existing plan actions. Rail cards cover "How this is counted" and "Evidence".

**Incomplete totals.** Front sums the listed verified deltas and compares them with Core's `attributedToObjective[metricKey]`. If they differ, it says some results aren't listed.

## 4. Gen 2 Goals overview (`9a0633762`)

**Files:**
- `apps/web/lib/goals/goals-overview.ts` (new);
- `apps/web/components/goals/goal-row.tsx` (new);
- `apps/web/components/goals/goal-card.tsx`;
- `apps/web/app/(app)/goals/page.tsx`;
- `apps/web/components/goals/goals.css`.

**Behaviour:**
- A compact header; the old hero illustration and health key are gone.
- Four counts: Measured goals, Moved by verified results, Awaiting confirmation, Need a number. They count only open goals whose progress read loaded, and show no number until then.
- Each row shows its title and context, then "19 of 34" with a meter and "N awaiting confirmation, not counted".
- A goal with no measure says "Needs a number" and gets no bar. Its **Add a measure** opens the edit flow, which is *not* promotion.
- Each row has a next-step link and a menu: Open, Continue/Edit, Pause, Resume, Mark completed, Reopen as draft, and Cancel with confirmation.
- A "Waiting on you" card reads `/api/approvals` under the top bar's SWR key, so the two are deduplicated.
- SWR keys include the org (`goals-progress:${orgId}:${ids}`), so a workspace switch never shows another tenant's reads.

## 5. Gen 2 My plays (`2ca48f265`)

**Files:**
- `apps/web/app/(app)/plays/page.tsx`;
- `apps/web/components/plays/my-plays.css` (new);
- `apps/web/lib/goals/outcome-ledger.ts`: `entryFromResult` now accepts `objectiveId: null` for a Play's full history, and treats a currency with no unit as money;
- `apps/web/lib/dashboard/business-kpis.ts`: compact currency no longer prints a trailing ".0";
- `apps/web/components/dashboard/dashboard.css`: contrast fix.

**Behaviour:**

*Detail panel (1024px and wider).* It sits beside the list and stays in view while the list scrolls. It leads with the next grant or "Finish setup", plus "Preview a run". Then come:
- the authority ladder, reading Passed / Current / Can be granted / Locked; it previously said "Earned" for a level that hadn't been granted;
- facts and connectors;
- **Latest results**: the newest three Core rows, with a value only on verified ones, or "No results recorded yet. A finished run isn't a result until the source system confirms it."

*Less repetition.* The three authority cards repeated the tab counts. They're now one "How authority works" disclosure.

*Smaller screens:*
- Below 1024px, a play opens `/plays/{key}`; there is no panel stacked under the list.
- Phones default to the Cards view and hide the hero illustration. The hero copy, the stat filters and the "Browse the play library" action remain.
- Between 1024 and 1439px the Department column moves into the detail panel.

*Fixes:*
- Activating a row's name button navigated twice. The click now bubbles to the row's single handler.
- Table header and description text was 3.2–3.4:1 and is now `--ov-muted`, which meets AA.

*Unchanged:* the AI-context selection still publishes only a play the user picked, the grant dialog and the `PUT installation` body are the same, and the Top recommendations and Explore tabs are untouched.

## 6. File hashes (sha256, first 16) at head `48a9be676`

| File | sha256 |
|---|---|
| apps/web/lib/goals/outcome-ledger.ts | d3e18ca892a47b09 |
| apps/web/components/goals/objective-goal-page.tsx | 6d43ddb84d6586b8 |
| apps/web/components/goals/goal-ledger.css | c15193c8f0ba6505 |
| apps/web/lib/api.ts | 8dd9961b629283f5 |
| apps/web/lib/goals/goals-overview.ts | 42c7d5053bc68b13 |
| apps/web/components/goals/goal-row.tsx | 571026539519824e |
| apps/web/components/goals/goal-card.tsx | 59a8f81555a6fc3f |
| apps/web/app/(app)/goals/page.tsx | 6fa91e248284e79b |
| apps/web/components/goals/goals.css | 2cc3b187130f6162 |
| apps/web/app/(app)/plays/page.tsx | 85f653e7fb90b475 |
| apps/web/components/plays/my-plays.css | a30837a3a4332d89 |
| apps/web/lib/dashboard/business-kpis.ts | bb32741aaf710f96 |
| apps/web/components/dashboard/dashboard.css | 169a0f470691848e |

`outcome-ledger.ts` changed in `2ca48f265`; addendum J's hash, `f424211b7f59744c`, is superseded by the one above.

## 7. Verification

**Tests (local).** Web Vitest: 341 files, 2165 tests pass. `tsc --noEmit` and ESLint are clean on the changed files. The new or updated tests are:
- `__tests__/lib/outcome-ledger.test.ts` (16);
- `__tests__/lib/goals-overview.test.ts` (6);
- `__tests__/gravitre/objective-progress-page.test.tsx` (14);
- `__tests__/gravitre/goals-redesign.test.tsx`;
- `__tests__/gravitre/plays-my-plays.test.tsx` (6), which covers the explainer, the action-first panel, the ladder labels, verified-only values, the empty state, opening a play's page on narrow screens and selecting in place on wide ones.

**Rendered browser checks** (dev server, shot harness; axe WCAG 2.0/2.1/2.2 A and AA):

| Surface | Widths and themes | axe |
|---|---|---|
| Goal detail (`obj_meetings`, `obj_msp_sla`) | 1440, 768, 390 · light and dark | 0 violations |
| Goals overview | 1440, 390 · light and dark | 0 |
| My plays | 1440, 1280, 390 · 1440 and 390 dark | 0 |

**Console.** Only two errors appear, and both also show on unchanged routes:
- the Vercel analytics script blocked by CSP (development only);
- the intermittent next-themes and shot-fixture "script tag" warning.

**Not verified here:**
- real screen readers and keyboard-only walkthroughs (the keyboard paths are standard buttons, links and `details`);
- usability with real users.

## 8. Open Core and Nexus dependencies

| Item | Owner | Status | Front behaviour meanwhile |
|---|---|---|---|
| Goal promotion (CR-1 or Codex's version) | Codex | Not found in reachable source (section 2) | "Add a measure" opens edit only; no promotion UI |
| CR-3 `activity` on progress | Codex | Not served | The ledger falls back to Play result rows and says activity is unavailable |
| Outcomes `limit` applied before the Play filter | Codex | Open | Incomplete totals are flagged against `attributedToObjective` |
| Vendor labels on Nexus evidence `sources`; confidence on plan steps | Nexus / Codex | Open asks (addendum I) | Front shows only what is present; no invented impact or confidence |
| Review of `c462ca488` (enterprise admin-only writes) | Codex | Needs review | — |

## 9. Not run, with blockers

- **Plays production acceptance workflow** (AGENTS.md): **NOT RUN**. This session has no `workflow_dispatch` and no production secrets. A human needs to run it from Actions after merge.
- **Authenticated gravitre.app UI by role** (Plays, Workflows, Schedules, Goals): **NOT RUN**. There is no real session, and nothing is merged.
- **Vercel hero asset check and Railway `/health` `git_sha`:** **NOT RUN**. Nothing is merged or deployed.
- **Desktop:** signed packaging, the updater, installs on Windows and macOS devices, and native notification clicks: **NOT RUN**. No signing credentials or devices.
- **MSP journey on joined Core and Nexus:** **NOT RUN** on this increment.

No protected merge, production deployment, managed migration, live provider execution or signing action was taken.

## 10. Front's next work

1. As soon as section 2's routes are given: wire promotion and receipt-backed progress into Goal detail and the overview.
2. The MSP customer journey (Goal → clarification → Nexus → Plays → plan → approval → execution → verified outcome → progress) on exact contracts.
3. Desktop offline and reconnect, approval recovery, and updater preparation, all without signing.
4. An M1–M3 / FRONT-001 to FRONT-006 readiness map, recording implemented, integrated, independently verified and certified separately.
