# Front handoff — 2026-12-06

Owner: Claude (Front). Route: Codex (Core) via Algo.
Branch: `claude/pensive-edison-wq49yx`. No PR opened.

## What shipped on the branch

| Commit | Change | Proof |
| --- | --- | --- |
| c462ca4 | Command Center scan, dismiss and health-snapshot writes now require org admin. The Active risks panel stops showing a skeleton forever when health fails to load. | `backend/tests/test_enterprise_command_center_admin.py`, `apps/web/__tests__/settings/enterprise-command-center.test.tsx` |
| 8cddf40 | The search and Ask Gravitre controls pass axe label-in-name: their accessible name now starts with the visible text. | `__tests__/gravitre/ai-helper.test.ts`, axe run on the shot harness |
| 55e9b9d | The goal wizard says "Plan approved. Nothing has run yet." instead of claiming the goal is in motion, and links to the goal and the builder. | `__tests__/gravitre/goals-redesign.test.tsx` |
| fd171fe | Goals read the objective contract target `{value}`. Progress milestones accept `playKey`/`name` plan steps. | `__tests__/api/goal-progress-milestones.test.ts` |
| 569dfcd | Objective progress page: a loading state, the rolling window named ("last 30 days"), confirmed results shown apart from results awaiting confirmation, a readiness label per step, and an empty plan state. Goal cards link to it only after the endpoint answers. | `__tests__/gravitre/objective-progress-page.test.tsx` (all 5 fail on the old page) |
| f93b98a | Approved goals are labelled "Active", not "In motion". The how-it-works copy no longer claims "every run moves the number". | `goals-redesign.test.tsx` |
| 0d1235c | Run detail: the heading reflects the run state when no result was recorded, the internal "TRACE" copy is gone, "Completed work" is renamed "Step results", and the faded muted text (2.94:1) is fixed. | `__tests__/lib/run-outcome-display.test.ts` |

Status vocabulary the UI now uses, from weakest to strongest claim:
**Proposed** (a plan step) → **Approved, not started** → **Done, awaiting confirmation** (actioned, not re-read) → **Confirmed / Verified** (re-read in the source system).
Nothing above "Approved" is shown without a backend field behind it.

## Contract requests for Codex (typed)

### CR-1 — Goals created in the wizard never become objectives (P0 for the journey)
- Today, `POST /api/goals` from the wizard saves `category != "objective"` and no `contract`. `load_objective` filters `category == "objective"`, so `/objectives/{id}/progress`, `/replan` and `/execute` return 404 for every wizard goal.
- Request: either (a) `POST /api/goals` accepts `{objective: true, contract: {target:{value, period}, metricKey}}` and stores `category="objective"`, or (b) a new `POST /api/goals/{id}/promote-to-objective` returns the same shape as `POST /api/goals/objectives`.
- Front will then call `/objectives/{id}/execute` only from an explicit user action. The wizard keeps saying "Nothing has run yet" until a play run exists.

### CR-2 — The objective execute route hard-codes the role (hardening)
- `backend/app/routers/goals.py` `execute_objective` builds `member=(user, org, "member")` rather than depending on `require_org_member`. `get_org_context` already limits the request to the user's own orgs, and `run_play` ignores the role today, so I found no exploit. Any future role gate in `run_play` would be bypassed, though.
- Request: depend on `require_org_member` and pass the real role through.

### CR-3 — Read endpoints scoped to an objective
- Request: `GET /api/goals/objectives/{id}/runs` → `[{playRunId, playKey, status, startedAt, finishedAt}]`, `GET /api/goals/objectives/{id}/approvals` → the pending decisions for this objective's runs, and `GET /api/goals/objectives/{id}/outcomes` → `[{outcomeId, playRunId, verificationStatus, confidence, value, verifiedAt, sourceUrl}]`.
- Why: stages 6 to 9 (approvals, execution progress, verified outcomes, measured progress) cannot be shown for each objective without them. Front won't join org-wide lists on the client.

### CR-4 — Expose clarification, feasibility and the capability ledger
- `objective_capability_composer` already computes the contract, any clarifying question, feasibility constraints and capability unlocks. None of it reaches an HTTP response the UI can read for an existing objective.
- Request: include `{clarification?: {question, options[]}, feasibility: {constraints[], confidence}, ledger: {available[], missing[], unlocks[]}}` in `GET /objectives/{id}/progress`, or add a separate `GET /objectives/{id}/plan`.

### CR-5 — One status type for actions, runs and outcomes
- Today `ActionStatus`, `RunStatus`, `LifecycleCustomerStage` and `verification.confidence` overlap. Request a single shared enum (for example `proposed | approved | running | provider_acknowledged | awaiting_verification | verified | failed | cancelled`), returned alongside the existing fields so nothing breaks.

### CR-6 — Evidence discovery runs on the service-role client
- Evidence discovery for objectives reads through the service-role client, scoped only by org. Request that per-user checks run before evidence is returned, so a member cannot see evidence from systems they have no access to.

### Note — the active objective in chat is computed but never saved
- The chat kernel computes `active_objective` but never persists it, so the UI cannot show "working on objective X". Request it on the conversation record. Low priority.

## Accessibility findings (WCAG 2.2 AA)

| # | Finding | Severity | Status |
| --- | --- | --- | --- |
| A1 | **The brand green `#0b8a5c` fails AA.** White text on it measures 4.37:1. Green text on the `#f4f4f1` canvas measures 3.97:1, and 4.37:1 on white. It is used for primary buttons, links and active states on every page. | High | **Needs a design or founder decision.** Proposal: darken the text and fill token to about `#087a51` (5.37:1 on white, 4.87:1 on the canvas) and keep `#0b8a5c` for decorative fills only. I have not applied it, because it changes the brand. |
| A2 | The search button and the Ask Gravitre control failed label-in-name. | Medium | Fixed in 8cddf40 |
| A3 | Run detail "None recorded" text measured 2.94:1. | Medium | Fixed in 0d1235c |
| A4 | 54 other uses of `text-muted-foreground/30–70` across `app/` and `components/`. Any that carry text will fail contrast. | Medium | Open. Each needs checking, because some are decorative icons. |
| A5 | The Ask Gravitre dock covers page content at the bottom right on narrow and medium widths. | Medium | Open. It needs reserved space at the bottom of the page. |
| A6 | The Vercel Analytics script is blocked by CSP in dev (`va.vercel-scripts`). | Low | Dev only. No production evidence. |

## Not run (honest)

- **Authenticated UI on gravitre.app**: NOT RUN. This container has no production session. All screenshots come from the local `/e2e/shots` fixture harness.
- **Plays production acceptance workflow**: NOT RUN. It needs a `workflow_dispatch` and the production secrets.
- **Desktop (Tauri) signed and installed acceptance**: NOT RUN. This Linux container cannot sign or install a macOS or Windows build, and the brief says manifest-only evidence does not count.
- **Voice UX**: not started in this pass.
- The goal detail, play detail and play evidence shots return 404 because the harness has no fixtures for them.
