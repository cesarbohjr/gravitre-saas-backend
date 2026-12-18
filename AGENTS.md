# Gravitre — agent instructions

## Founder release sequencing directive — 2026-12-17 (mandatory)

Engineering work and qualification occur on `development` before controlled promotion to `main`. Complete M1/M2/M3 engineering and internal acceptance using deterministic offline tests, isolated CI, security/tenant negatives and same-build integration evidence. After required preproduction gates pass and an explicitly authorized merge/deployment, run live external-provider connector acceptance in production using controlled test identities and disposable records. Investigate failures promptly, fix on `development`, requalify, promote through `main`, deploy and retest. No direct production hotfix, production deployment or merge is authorized by this instruction.

The 19-input Confluence/HubSpot/Zendesk/Notion dedicated provider-sandbox qualification is **deferred live-provider acceptance**, not a prerequisite for current M1 *engineering* completion. Preserve its four exact cases, account identity checks, GET-only boundaries, strict no-skip evidence and original acceptance criteria. Do not report this gate PASS or M1 fully certified before the required production-stage evidence exists. Distinguish `ENGINEERING_QUALIFIED` from `PRODUCTION_ACCEPTED` in checklists, CI summaries and notifications. The founder's existing fourteen final live QA cases remain required; track provider deletion semantics as an additional distinct case only after confirming it is not already covered (do not assume a fifteenth test).

Do not request or provision the 19 provider secrets/fixture IDs during current engineering execution, or let that external-account dependency stall unrelated Core, Nexus, Voice, Front or backend engineering gates. Keep offline connector contract and security tests mandatory before promotion. Any changes to CI reporting must preserve full inventory and negative-case evidence and must not silently turn a missing live-provider proof into a green *full certification* status. All agents must announce meaningful milestone/gate closures with exact SHA, evidence and remaining blockers.

Repository layout: Next.js app in `apps/web`, FastAPI backend in `backend`, production at https://gravitre.app.

Engineering standards and audit evidence rules live in `docs/ENGINEERING_STANDARDS.md` and `.cursor/rules/`.

## FOUNDER DIRECTIVE — DEVELOPMENT ONLY (NO EXCEPTIONS)

`development` is Gravitre's sole working and engineering integration branch. This mandatory directive applies to every chat, coding agent, automated agent, and engineering lane (Core, Nexus, Voice, Front and Integration), for all engineering work including fixes, features, tests, qualification, documentation, consolidation and future milestones. It supersedes all earlier working-branch guidance.

- Start every session by fetching and verifying the latest remote `development` HEAD. Reconcile with concurrent work before editing or publishing. All engineering commits must land directly on the existing `development` branch using non-force, fast-forward updates.
- **Never create any new local or remote branches, subset branches, feature/fix branches, agent branches, checkpoint or qualification branches, or branch-based parallel worktrees. Never create a pull request, including a draft PR. No exceptions for tooling defaults, testing, isolation, handoffs, or session restarts.**
- Existing historical branches and PRs are evidence sources for reconciliation, not alternative working destinations. Preserve their history and unique engineering; do not delete branches without explicit founder authorization. Use pinned `development` commits, trees, checks, and durable repository evidence for recoverable checkpoints and qualification.
- Keep all lanes wired into the shared architecture, with changes and tests integrated on `development`. Preserve concurrent changes, run applicable acceptance/regression gates, and never weaken them or claim certification without matching evidence.
- If direct integration is blocked by access, repository policy, concurrent changes or tooling that insists on a branch/PR, stop and report the blocker. Do not bypass the directive by creating another branch or PR, force-pushing, rewriting history, or overwriting another agent's work.
- `main` is not a working branch. This directive does not authorize production releases, deployments, production database migrations, branch deletion, or changes to existing security and acceptance requirements.


### Founder gate-closure rule — no partial passes (2026-12-17)

A milestone or engineering gate is **PASS** only when every required acceptance invariant, negative, exact-build artifact, independent review and required approval is satisfied. Any missing item means the gate is **OPEN / NOT PASSED**, even if individual CI jobs pass; never present `PARTIAL`, `TESTED` or `IMPLEMENTED` as a completed gate. Preserve granular progress internally for continuity, but do not stop at an evidence memo when a fixable engineering requirement remains: inspect the source, implement the missing behavior, run affected tests, and complete the proof before moving to unrelated work, subject to genuine external/permission blockers. Never fabricate attestation or override explicit `*_certified=false` fields. Notify the founder only on genuine completed gates, with evidence and remaining dependencies.

## Founder directive — execution and continuity (mandatory)

This is the standing execution mandate for every Gravitre engineering session, regardless of agent, tool, milestone or lane. The development-only rule above has no exceptions. Do not reinterpret older Master Plan instructions, PR links, archived runner pins or tooling defaults as authorization to work on another branch.

### Resume from the repository, not the conversation

- Read this file, `docs/delivery/GRAVITRE_MASTER_PLAN.md`, `docs/delivery/M1_ACCEPTANCE_CHECKLIST.md`, `docs/delivery/branch-consolidation-20261216/README.md`, and `docs/delivery/branch-consolidation-20261216/approved-research-reconciliation.md` on current development; use their successors if explicitly superseded. Review the engineering command centre (GitHub issue #638), including checkpoint comment 7797426701 and newer evidence.
- Refresh development HEAD, exact commit/tree and applicable CI artifacts. Treat old checkpoints as historical evidence, never as current certification. Resume the earliest unresolved engineering blocker; do not redo completed work or rebuild the inventory unnecessarily.
- Use the existing branch reconciliation inventory workflow and its CSV/JSON artifacts; cross-reference the existing ledger and review descendant tips before ancestors. Recover genuinely missing functionality and regression coverage, accounting for application code, migrations, workspace/tenant boundaries, provider evidence, tests, financial/autonomous engineering and historical audit records. Neither ancestry nor identical final blobs alone proves behavior preservation. Do not blindly merge, close unresolved PRs, or delete any historical source ref. Historical PRs are evidence, not destinations.
- Temporary detached checkouts for testing are permitted; new branches, PRs or parallel branch-based implementations are forbidden. Publish bounded verified engineering directly to development with expected-head, non-force updates. If access or tooling prevents that, report the blocker instead of circumventing the rule.

### Remote integration record — mandatory (2026-12-17; amended 2026-12-18)

- **Founder amendment, 2026-12-18:** integration is recorded only in the existing ledger on `development` (`docs/delivery/branch-consolidation-20261216/README.md`, with the acceptance checklist and gap ledger updated in place). Do not post integration receipts, evidence reviews, handoffs or completion notices on issue #638. Earlier #638 comments remain historical evidence.

- A local commit, private checkout, historical PR, chat response, #638 update or successful isolated test is not evidence that engineering has landed. Before reporting any completed engineering batch as integrated, read back remote `development` and verify the exact commit is reachable or its intended implementation and tests are present on that head. Publish the implementation, tests and existing requirement/ledger updates directly to `development`, using the non-force expected-head procedure. Record the remote commit/tree read back after the push, changed paths, test scope and results, status per requirement and anything left NOT INTEGRATED in the ledger entry for that batch, committed to `development`.
- For recoverable work not yet on development, label it **NOT INTEGRATED** and preserve the exact source/patch, base SHA, affected requirement IDs and tests in an accessible existing repository evidence record; coordinate bounded reconciliation with the existing component owner. Do not create branches or PRs, delete historical refs, apply obsolete patches wholesale, or count inert archival as active engineering. If the patch is unavailable, explicitly report it as inaccessible; a comment describing a change is not a substitute for source.
- Before starting a subsequent gate or ending a session, reconcile every completed batch and any outstanding unpublished work against remote development. Do not claim gate closure before full acceptance; distinguish integrated source, verified test evidence and independent certification. If access or safety prevents publication, identify the outstanding paths and precise blocker through the existing handoff; do not silently leave work in a private checkout.

### Mandatory completed-work credit, checklist crosswalk, and no redundant testing

- Before starting any implementation, test, investigation or qualification, inspect the latest `development` evidence and the existing version-controlled delivery ledger. Cross-reference **all applicable** checklists and acceptance records, not just the immediate ticket: `docs/delivery/GRAVITRE_MASTER_PLAN.md`, `docs/delivery/M1_ACCEPTANCE_CHECKLIST.md`, `docs/delivery/master-qa-remediation-register.v2.json` (all 43 findings), Nexus/Decision Genome and historical-learning gates, Voice V0–V7, Front, integration, the original 43-finding remediation obligations, and eligible M2/M3 requirements. Use stable requirement IDs and link one engineering change to every requirement it advances.
- **Do not rerun a previously passing test merely because a new chat or agent starts.** Reuse its exact commit/tree, workflow run, artifact, test scope, environment and acceptance evidence when still applicable; record the existing PASS and move to the **next untested or unmet criterion**. Never repeat a completed investigation, regenerate a passing fixture, or re-run an unchanged test suite solely to manufacture a fresh green check.
- **Mandatory exception:** repeat only tests whose validity is materially affected by changed code, dependencies, configuration, test data, environment, acceptance contracts, expired evidence, a demonstrated regression, or an explicitly required exact-head/full-integration/release certification gate. Explain the invalidation or gate requirement and run the smallest sufficient affected scope before broader mandatory gates. A prior-build PASS remains historical evidence and cannot certify a different integrated commit; do not waive required same-build, security, provider, physical-device or independent-review gates to avoid reruns.
- For each completed engineering batch, update the **existing** source-of-truth registers/checklists and one durable cross-reference record on `development`: stable IDs, owning Core/Nexus/Voice/Front/Integration component, M1/M2/M3 milestone, implemented change and SHA/tree, existing passing tests and artifact links, exact closure criteria met, remaining unmet criteria, reviewer/approval status, blocker and next action. Distinguish `IMPLEMENTED`, `TESTED`, `INTEGRATED`, `REVIEWED`, `CERTIFIED`, `PARTIAL` and `BLOCKED` without implying one status proves another. Preserve prior results and never silently reset a completed task.
- A fix may satisfy multiple checklist items or 43-finding records: credit each supported item in the same change where feasible. Close an item only after **all of its own** acceptance conditions have evidence, including required negatives, independent readback, exact-build CI, reviewer, physical hardware or production evidence. Otherwise record partial progress and the specific missing proof. Do not mark all 43 open as unimplemented merely because they are not certified.
- Treat the crosswalk as a living index into the existing authoritative plans and registers, **not a competing plan**. Future agents must read it at session start, preserve completed milestones, avoid duplicating canonical architecture and resume the earliest real dependency. Where possible add CI consistency checks for missing/duplicate requirement IDs, stale or contradictory status, and unlinked affected work; automated checks may flag missing proof but must never auto-certify from a green workflow.
- This continuity requirement applies to every commit and engineering lane on `development`. No new branch or PR, no `main` or production changes, and no acceptance/security relaxation are authorized.

### Cross-agent interoperability contract — Codex, Claude, ChatGPT and all other agents

This section is **mandatory for every current, returning, and newly started agent**, regardless of model, vendor, session, prompt, IDE, or assigned lane. No agent may treat its own chat history, private task list, draft plan, or passing isolated tests as a competing project authority. The same `development` source tree, Core/Nexus contracts, and delivery records govern backend, frontend, Voice and integration.

**Before acting:** fetch current `development` HEAD; read this file and the Master Plan, applicable acceptance checklists, the 43-finding register, existing crosswalk/checkpoint, and the latest issue #638 evidence. Identify the *existing* component and owning track, upstream/downstream dependencies, prior passing tests, and all requirement IDs affected. If another agent has already implemented the function, integrate with it; do not create a second planner, decision authority, connector dispatcher, approval flow, outcome store, learner, frontend state authority or incompatible API.

**For every bounded change:** (1) state the requirement IDs and the specific unfinished acceptance conditions; (2) reuse the canonical architecture and typed contracts; (3) implement the smallest coherent cross-surface change on `development`; (4) run targeted new/invalidated tests and any required exact-head integrated gates, preserving unaffected PASS evidence; (5) reconcile all affected checklists/register entries with source path, SHA/tree, test/artifact, owner, status, and remaining conditions; (6) publish a durable handoff in the existing delivery records on `development` with the next executable action. A frontend feature is not complete if its backend contract, permissions, state and error handling are disconnected; a backend feature is not complete if required Front/Voice consumers and user-facing outcome states are missing.

**Completion rules:** record separately code implemented, tests passed, integrated behavior proven, independent review accepted, and release certified. Mark a requirement PASS/checked only when its *full* original closure criteria are evidenced; otherwise record PARTIAL/BLOCKED with an exact missing item. One commit may close multiple findings and milestones; credit every applicable item. Never erase or silently reset earlier proof. If a new source change invalidates a past test, document the precise reason and rerun the required scope. Green CI by itself never grants certification.

**Anti-drift rule:** do not start unrelated features, broad refactors, fresh branch inventories, new parallel designs, or duplicate implementation to avoid a hard blocker. Follow the architectural dependency graph and the next genuinely unfinished requirement. Independently eligible M2/M3 work may advance in parallel without claiming dependent M1 certification. If a dependency is blocked, name the blocker, owner, exact required action and next eligible work. If authorization or direct-`development` access is unavailable, stop that write and report it; never create a branch/PR or weaken security.

**Handoff contract:** each agent leaves a concise machine-readable or tabular checkpoint containing `development_sha`, `tree_sha`, `track`, `milestone`, `requirement_ids`, `changed_paths`, `evidence_urls`, `passed`, `failed`, `not_run`, `status_by_requirement`, `remaining_blockers`, `next_action`, and `owner`. Reuse the existing version-controlled ledger rather than spawning separate trackers. The next agent must consume this checkpoint before doing new work. The purpose is continuous completion, not repeated discovery.

### Mandatory founder notification on verified completion

Whenever **any** agent (Codex, Claude, ChatGPT, or another system) verifies that a Master Plan item, one of the 43 findings, an M1/M2/M3 criterion, a Core/Nexus/Voice/Front/Integration milestone, a significant qualification gate, or a product goal has newly met its full acceptance criteria, it **must notify the founder** in the same work session. Do not wait for a weekly summary or assume another agent will report it.

- First update the authoritative requirement/checklist and shared crosswalk with the exact `development` SHA/tree, requirement IDs, passing test and artifact links, independent review where required, and any residual restrictions. Never send a success notification based only on a green unrelated workflow or partially satisfied criterion.
- Then record a concise **COMPLETION NOTICE** in the existing ledger on `development` (not on issue #638), naming the completed requirement, business capability, milestone/track, exact evidence, what this unlocks next, and any remaining blockers. Provide the founder a direct link in the active conversation or an approved connected notification channel available to the agent. Do not falsely claim a push, email or alert was delivered unless its channel confirms delivery.
- Distinguish **engineering implemented**, **test passed**, **acceptance gate closed**, **independently certified**, and **release approved**. Notify about a significant verified intermediate achievement with its accurate label, but never call it fully completed unless every required gate passed.
- Each distinct completion is announced once. Track the requirement ID and completion evidence in the existing ledger to prevent duplicate notices from future agents; send a new notice only for a materially new milestone or changed acceptance result. If an earlier PASS is invalidated, issue a clearly labeled regression/reopen notice with the cause and next action.
- If the founder is not in an active conversation and no approved notification delivery channel is configured, record the notice durably in the existing ledger on `development` and mark direct delivery as pending; do not invent background agent capabilities. Never expose credentials, raw customer data or private Voice recordings in notices.

### M1 certification is the reusable foundation for M2/M3

- Complete the original literal objective "Increase sales next month" through the shared canonical Core/Nexus architecture: objective understanding, multi-step plan, governed approval before provider research, approved source research, explicit target confirmation, separate exact-write approval, execution, safe forced-interruption recovery, independent source readback, verified shortfall-driven adjustment, terminal verdict, scoped learning admission and later decision reuse. Prove no duplicate effects, receipts, credit or learning on replay.
- The outstanding settlement blocker recorded in the December 16 checkpoint was `missing_or_ambiguous_run` / `sql_competing_run`. Recheck current evidence first. If still unresolved, diagnose the competing workflow's actual ownership, claim, workspace, frozen revision and lifecycle; repair the existing settlement contract without weakening SQL refusal, approval or scope safeguards, globally suppressing eligible Plays, or creating a second scheduler.
- Require all applicable Master Plan and acceptance-checklist gates on one exact integrated development commit/tree: S1 Freshservice clean and restart/reinstall; S2 literal CRM objective; AUTO-1–6 composite; connector neutrality; Core/Nexus/Front/Chat/Voice parity via the same authority; mandated 300 ms p95 Voice interruption threshold; Decision Genome; NEXUS-LEARN-001 (including the required historical matched evaluations); original 43-finding remediation register; full code health/security; independent reviewer and owner acceptance. Never substitute prior-pin tests or isolated green jobs for current same-build end-to-end certification.
- No parallel intelligence, planning, scheduling, authorization, execution, measurement or learning implementation. Reuse and reconcile canonical contracts. Do not relax tests, security, rate limits or acceptance thresholds to obtain PASS. No production deployments, managed database changes or paid model calls without separate explicit founder authorization.

### Execute efficiently and preserve continuity

- Execute the next eligible engineering action rather than repeatedly returning plans or asking the founder to coordinate routine work. Reuse deterministic scripts, GitHub Actions and existing records to conserve AI usage. Continue through eligible blockers within the available session and authorized scope; escalate only genuine authorization, access, resource or infrastructure constraints.
- After each meaningful batch, record the exact development SHA/tree, implemented changes, recovered historical engineering, passing/failing/pending tests, run and artifact links, remaining blockers and next executable action in the existing version-controlled delivery records and engineering command centre. Preserve work so another agent can resume without reconstructing it.
- A new chat is not a new project, a new branch, or a new implementation. All future agents must follow this directive and the development-only rule above.

## Engineering continuity and M1 consolidation (mandatory)

- `development` is the authoritative engineering integration branch for Core, Nexus, Frontend, Voice, Integration, autonomous expansion and financial expansion. At the start of every new agent session, inspect its current HEAD, the controlling Master Plan and acceptance checklist, and the existing work/evidence before changing code.
- For M1 reconciliation, inventory all existing M1 branches and unique changes. Account for application code, migrations, security and workspace boundaries, tests, run artifacts, and financial/autonomous expansion. Preserve unique changes or record a verified superseding implementation before retiring a branch. Do not blindly merge divergent histories or delete regression tests by accident.
- Use logical Core, Nexus, Frontend, Voice, and Integration ownership lanes within the same codebase, not separate permanent branches. Reuse shared execution, approval, learning, monetary-evidence and workspace contracts instead of duplicating them.
- Do not claim M1 certified until Freshservice, CRM, the original sales goal, AUTO-1–6, code health, historical audit and independent reviewer sign-off are evidenced against the same pinned integrated commit. Record exact commit SHA, test results, outstanding blockers, and next actions in version-controlled delivery notes.
- Do not delete M1 branches until all unique work and audit evidence are preserved and the consolidated `development` implementation has passed required checks. Do not deploy to production or apply production migrations without separately required authorization.

## Cloud Agent — after Automate releases

Use this when a change ships (or is about to ship) **Plays**, **Workflows**, or **Schedules** under `apps/web/app/(app)/plays`, `workflows`, or `schedules`, or backend routes/services that feed those pages (`/api/plays`, workflow fleet list, schedules aggregation).

Do **not** treat merge + green CI as done until production acceptance below is **PASS** or honestly labeled **NOT RUN** with a named blocker.

### Required before calling the release complete

1. **Engineering gates (on the pinned `development` commit before any separately authorized release):** full CI — web lint/typecheck/build/tests, backend pytest, integration smoke. See `.github/workflows/ci.yml`.
2. **Deploy alignment**
   - Vercel production (`gravitre.app`): hero assets respond, e.g. `/illustrations/hero-plays.svg` → HTTP 200.
   - Railway: `GET https://gravitre-saas-backend-production.up.railway.app/health` → `git_sha` matches the merged `main` commit (see `.github/workflows/railway-backend-production.yml`).
   - Supabase: only if the diff includes migrations; follow the repo migration governance runbook — never apply prod migrations without explicit human approval.
3. **Plays production acceptance (when credentials exist)**
   - Contract: `docs/delivery/plays-production-acceptance.md`.
   - Workflow: **Plays production acceptance** (`.github/workflows/plays-production-acceptance.yml`) — `workflow_dispatch` on `main`, optional `backend_url` (default Railway prod).
   - Needs GitHub **production** environment secrets (`SUPABASE_*`) and a token the workflow mints via `scripts/mint_smoke_org_session.py`; proof script `scripts/verify-plays-production.py` writes `docs/delivery/plays-production-acceptance.json` (artifact upload).
   - Cloud Agent tokens often **cannot** dispatch this workflow; if blocked, record **NOT RUN — no workflow_dispatch / production secrets** and ask a human to run it from Actions.
4. **Authenticated UI on gravitre.app (roles)**
   - With a real session (admin + non-admin as appropriate): open **Plays**, **Workflows**, **Schedules** — hero + stat filters, views, detail panel, calendar/agenda, honest truncation copy, admin-only retry. No console errors on those routes.
   - Vercel **preview** URLs for this repo may be team SSO-gated; prefer **gravitre.app** after merge when cloud login is unavailable.
   - If manual UI testing is required and `computerUse` is unavailable, say so explicitly; do not upgrade **NOT RUN** to **PASS**.

### Evidence to cite in the delivery report

- CI run URL on the pinned integrated commit.
- Integrated commit SHA; separately authorized release SHA if applicable.
- `/health` `git_sha` and timestamp.
- HTTP checks for hero SVGs and auth redirect on `/plays` (307 → login when logged out is expected).
- Plays acceptance artifact or workflow run URL when step 3 ran.
- For UI claims: screenshot/video under `/opt/cursor/artifacts/` or audit-grade production proof from the acceptance script.
