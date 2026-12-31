# Gravitre Master Plan
**Canonical umbrella entry point — Voice · Core · Nexus · Front**
Status: BUILDING / NOT CERTIFIED. Owner-directed architecture and dependency-first engineering policy. Checkpoint: 2026-12-01 UTC. This index governs execution sequencing across the linked plans; it does not replace their detailed technical acceptance, existing owners, historical finding IDs or release safeguards.

## Start here — permanent engineering navigation and completion continuity

**One-click entry point:** [Development repository README](../../README.md) links the live Master Plan, mandatory [AGENTS.md](../../AGENTS.md) cross-agent contract, [M1 acceptance checklist](M1_ACCEPTANCE_CHECKLIST.md), [43-finding remediation register](master-qa-remediation-register.v2.json), [consolidated evidence ledger](branch-consolidation-20261216/README.md), [approved research reconciliation](branch-consolidation-20261216/approved-research-reconciliation.md), [Voice V7 physical acceptance](voice-v7-physical-run-kit.md), [development CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions?query=branch%3Adevelopment) and [engineering command centre #638](https://github.com/cesarbohjr/gravitre-saas-backend/issues/638).

**Mandatory for every agent, existing or new, regardless of vendor:** work exclusively on `development`, read the current authoritative records and previous completed-work evidence before acting, map each change to the canonical Core/Nexus/Voice/Front/Integration component and all applicable M1/M2/M3 and 43-finding requirements, update their existing acceptance records when criteria are satisfied, and leave a precise SHA/tree/test/remaining-blocker/next-action handoff. Preserve passing tests and do not rerun unchanged tests just because a session restarted; rerun materially invalidated scopes and all required exact-build integrated/security/certification gates. Do not create disconnected front/backend features or duplicate planning, execution, approval or learning authorities. Never mark a requirement certified from implementation alone, weaken a gate, or reset earlier evidence. See AGENTS.md for the full controlling policy.

## Resume protocol (for every new ChatGPT/Codex/engineering session)

Follow the mandatory founder directive in [AGENTS.md](../../AGENTS.md): **`development` is the sole engineering and integration branch; no new branches or PRs, no exceptions.** Read this file, the [M1 acceptance checklist](M1_ACCEPTANCE_CHECKLIST.md), the [consolidation ledger](branch-consolidation-20261216/README.md), and the current command centre issue #638. Refresh remote development HEAD/tree and exact-SHA Actions evidence. Historical PRs and branch tips are read-only reconciliation evidence, not engineering destinations. Reconcile concurrent changes, the historical register, and dependency eligibility; resume the earliest unmet prerequisite without repeating certified work. Never infer completion from a commit message or green unrelated workflow. Publish verified bounded changes directly to development using expected-head, non-force updates. Record exact commit/tree, test results, blockers, evidence links, owner and next action in the existing ledger and command centre. If direct integration is blocked, report it and preserve the recoverable record; do not create a parallel branch or PR. No production deployment, managed migration or paid model call is authorized by this plan.


## Founder-approved qualification order — 2026-12-17

1. **Development engineering:** finish M1/M2/M3 and remaining Core/Nexus/Voice/Front/integration work on `development`; require offline connector contracts, security and tenant negatives, full internal regression and exact integrated-build evidence. Parallelize independent engineering gates.
2. **Preproduction qualification and promotion:** close engineering acceptance with explicit evidence and approvals; only then, with separate owner authorization, merge into `main` and deploy. Do not equate engineering-qualified with production-certified.
3. **Production live QA:** execute the existing fourteen live acceptance tests after deployment. Retain the four real-provider Confluence/HubSpot/Zendesk/Notion deletion-state checks and their 19 dedicated credentials/fixture values as a deferred production-stage provider-acceptance obligation; determine whether these are already covered by the fourteen before adding a distinct fifteenth case. Preserve strict sandbox-account identity, read-only execution, no skips, and all original expectations.
4. **Failure loop:** isolate failures, implement fixes on `development`, run affected and required full gates, promote through `main` with approval, deploy and retest. No unauthorized production writes, live fixture provisioning, merges or releases.

**Current blocker classification:** missing live-provider sandbox values are `DEFERRED_PRODUCTION_ACCEPTANCE`, not an M1 engineering blocker. They remain unresolved and must never be recorded as passing. CI and checklists must report engineering evidence separately from full production acceptance. Do not spend current engineering time sourcing these credentials. Notify the founder whenever a significant requirement or gate closes, with exact evidence and remaining work.

## Product objective
Gravitre is a proprietary autonomous business operating intelligence platform. It understands underspecified objectives, discovers authorized systems and knowledge, diagnoses business opportunities, composes or selects Plays/Agents/workflows, executes governed actions, independently verifies results and learns. Voice, chat, workspace, canvas, API and schedules share one intelligence and execution authority. A workflow builder is optional advanced control, not a prerequisite to accomplishing objectives.

## Four engineering tracks
### Voice — Track A / PR #610
Proprietary human-like, natural full-duplex conversational and media runtime using Deepgram (Flux turn-aware recognition), ElevenLabs (streaming expressive synthesis; qualified baseline/candidates), Pipecat (pipeline orchestration), and Gravitre's proprietary media transport, turn identity, pacing, endpointing, interruption, recovery and speculative adoption. Match or exceed ChatGPT Voice, Claude Voice and Grok Voice on matched measurable behavioral scenarios; do not claim parity until real device/human and provider evidence. Shared CognitiveTurnKernel, objective/capability and governed execution owners; no separate voice brain. Preserve V0–V7 sequence and acoustic gates. See [Voice parity standard](voice-parity-standard.md) and [integrated plan](gravitre-master-qa-tranche27-implementation-plan.md). Track A owns voice-specific implementation; Track B consumes verified contracts.

### Core — Track B / PR #611
Existing shared intelligence, knowledge/context, canonical objective understanding, cross-department evidence, capability discovery, Agents/Plays/workflow builder and runtime, connector access, governance, durable receipts, UI/workspace, Computer Use, scheduling, proactive intelligence, forecasting, ML and verified learning. All scope and original acceptance obligations in [Autonomous business mandate](gravitre-autonomous-business-operating-intelligence-mandate.md), [Knowledge intelligence program](master-knowledge-intelligence-packs-program.md), [Platform cohesion](PLATFORM_COHESION.md), [Integrated implementation plan](gravitre-master-qa-tranche27-implementation-plan.md), [Remediation program](master-qa-remediation-program.md) and [43-finding register](master-qa-remediation-register.v2.json) are retained. Core owns semantic decisions and existing governed execution; never duplicate authority.


#### Verified Action Contract — one Core engine

**Scope approved 2026-12-19; implementation and qualification remain open.** Every supported action that changes external state follows the existing Core capability, approval, execution, receipt and recovery path, regardless of whether it starts in Goals, Chat, Voice, Canvas, an Agent, a Play, the API or a schedule. Connector declarations and adapters supply record identity, effect semantics, safe retry capability and authorized readback. Do not add a second executor, approval service, receipt store, outcome writer or provider-specific product controller.

- **Bind before acting.** Tie the approved operation, exact inputs and target to the tenant/workspace, provider account and environment, goal/run, action identity and capability version. Core rechecks current authority and scope before a write or retry. Existing approval, cancellation, revocation and rate-limit requirements still apply.
- **Resolve the effect before retrying.** If a timeout, crash or ambiguous response leaves the outcome uncertain, use Core's durable receipt and independently read the authorized source of record. Establish whether the expected effect occurred and whether the available evidence attributes it to this action; an API success response or matching record state alone is not attribution. Retry only when the existing policy and connector guarantees make it safe. Otherwise record the outcome as inconclusive for authorized review, without another write or Nexus learning credit. Keep verification of the action's effect distinct from measurement of the business objective.
- **Prove it on the shared runtime.** Reconcile existing behavior before adding code. Verify two connectors with different effect and evidence semantics on one pinned development build using synthetic data. Include approved success, rejection or revoked authority, wrong workspace/account, restart or replay without duplicates, timeout after an applied effect, and a coincident or ambiguous change that must not be attributed. Record each verdict, receipt and readback separately. Only independently verified, attributed and otherwise eligible business outcomes can earn Nexus credit, once.

This clarifies [AUTO-3 through AUTO-6](M1_ACCEPTANCE_CHECKLIST.md) and NEXUS-DG-001 in the existing milestones; it does not add a new M1 gate, move a requirement or certify a result. Keep deferred live-provider acceptance under the founder-approved release sequence above.


**Extensions to the same contract, not new engines or workflows.** The [delivery ledger](branch-consolidation-20261216/README.md) already records sealed-argument checks, a registered CRM preview matched to the sealed action, and durable recovery from interrupted execution. Reuse that evidence where applicable. It does not establish the following cross-connector behavior or UI:

- **Explain material changes after approval (first priority).** Reuse Core's preflight and approval binding to evaluate declared conditions that affect the approved effect, amount, target, authority or risk. When a material condition changes, withhold the write and show the reviewer what changed and the proposed replacement in the existing approval card. Unrelated changes do not trigger reapproval. If Core cannot establish whether a change matters, hold for review; never let the planner relax the seal.
- **Explain and recover partial work.** Extend existing step receipts and restart behavior to distinguish verified completed, not run and uncertain steps. Offer only a supported and currently authorized continuation or corrective action; require separate approval when policy requires it. Never replay verified writes, silently undo a valid effect, or portray an irreversible effect as reversible. Show this in the original result and receipt, not a separate recovery screen.
- **Preview high-impact changes in the existing approval card.** Reuse declared capabilities and Core's target resolution, authorization and preflight, using only reads already permitted at that phase. Show planned scope, exclusions and material unknowns; keep detail collapsed by default. Preview never writes or guarantees the eventual outcome. Recheck state and authority at execution. Do not extend pre-approval access or alter the registered unattended sequence.

Front and Voice show one plain-language state and next step from Core, with evidence available on demand. Nexus receives only verified eligible outcomes; Integration verifies consistency on the same synthetic build. Apply these refinements within existing requirements and preserve sequencing; do not expand the current M1 gate or start a new UI surface.


#### Per-goal action budget — bounded unattended execution

**Founder-approved scope; implementation and proof remain open.** Extend the Verified Action Contract through Core's existing policy, admission and receipt path. A goal owner with the required authority can bound an eligible action by allowed scope, amount or count, and time window. For example, up to 20 ticket updates for one client this week. The budget is a ceiling, not permission: tenant isolation, approval, rate limits, revocation and cancellation still apply. No new executor, approval authority, budget dashboard or parallel receipt system. Keep the existing M1 critical path and gates unchanged.

- **Core:** Account for the effect in the original goal, workspace, provider account, action scope and time window. Reserve capacity atomically before dispatch with the existing stable action identity. Concurrent workers share the cap; retry or replay cannot double count. A verified effect consumes the reservation once; release only after verified no-effect or confirmed non-dispatch. An uncertain effect keeps its original reservation, even across window rollover, until authoritative resolution; do not silently carry an uncertain retry into a new window. Missing or exhausted allowance must not grant additional authority. Keep any allowed advisory recommendation, and stop the write.
- **Front and Voice:** Show and speak Core's current allowance and stop reason on the existing goal or approval surface; reveal details only when useful. Do not infer capacity or promise a write from a local count. Any increase uses the existing authorized approval or policy path.
- **Nexus:** Plan within the authoritative remaining allowance and offer a recommendation when execution is unavailable. Never refill, bypass or reinterpret the limit. Budget consumption is not independently verified business success or learning credit.
- **Integration:** Verify on one pinned development build with synthetic data: at-limit races, retries and replay, uncertain effects across rollover, confirmed no-effect release, revoked or expired authority, second-tenant isolation, and consistent Front and Voice status. Preserve granular proof; no live-provider test, deployment or certification is authorized by this scope entry.


### Nexus — shared architecture / PR #632, with Core and Voice integration
Proprietary intelligent event-streaming/coordination runtime extending existing domain_event_outbox, DomainEventRelay, specialized durable obligations and receipt owners. Eight capabilities: semantic event intelligence, causal graph, adaptive priority, autonomous composition, governed execution, self-healing recovery, predictive allocation, outcome learning. PostgreSQL durable authority; Redis disposable acceleration; notifications optional hints; periodic reconciliation mandatory. No raw audio transport through Nexus, duplicate broker/dispatcher or AI-controlled security. N0–N7 incremental gates; compare against tuned Kafka and current infrastructure on matched guarantees, latency, throughput, CPU, network, cost, recovery and verified outcomes. Superiority is a measured objective, not a present claim. Full [Nexus architecture](gravitre-nexus-architecture.md) governs detailed coordination requirements. [Nexus PR #632](https://github.com/cesarbohjr/gravitre-saas-backend/pull/632) is the implementation and evidence lane for capability utilization, Decision Genome and verified learning. Core retains its governed runtime and shared semantic authorities. Voice retains interaction and media ownership. This Master Plan owns sequencing and gates.

#### NEXUS-LEARN-001 — Historical intelligence audit (required before capability activation; deferred from M1)

**Founder scope decision · December 25, 2026.** The historical per-capability audit (`NEXUS-LEARN-001`) is **DEFERRED from M1**, not passed. All 117 recorded grades remain unchanged. Complete the applicable audit and obtain separate approval before enabling or expanding any affected capability. This exception covers the historical audit only: it does not waive the in-scope synthetic SLA checks, Core/Nexus consent and revocation, tenant isolation, provenance, replay, rollback, or independent exact-build M1 sign-off. The earlier live witness and blinded comparison deferral is unchanged. Production learning stays off; no activation or deployment is authorized. See the [scope record](m1-gap-ledger.md#founder-scope-decision--deferred-historical-capability-audit).

Inventory every historical and current AI/ML model, algorithm, registry entry and intelligence or learning subsystem, including September 2026 work, disabled flags, dormant implementations and legacy fallbacks. Reconstruct intent from history, migrations, tests and deployed evidence. Reconcile the CognitiveTurnKernel, Intelligence Core, Living Intelligence Map, Intelligence Hub, Model Studio, orchestration and AI registries, intelligence router/model selector, outcome tracking, memory promotion and feedback/learning services against actual source paths, owners, versions, dependency/caller graphs, configuration, permissions and runtime evidence. Preserve functioning proprietary work. Record missing, partial, dormant, gated, broken, duplicated and retired capabilities explicitly. A registry entry or an isolated invocation does not prove functionality.

For every capability, record eligibility and activation or justified skip, actual decision influence via controlled ablation, outcome provenance, learning disposition, tenant boundaries and measured cost/latency. Produce a versioned, reviewable evidence manifest with exact source, model and dataset versions, owners and PASS/FAIL/BLOCKED/NOT APPLICABLE findings. Required FAIL/BLOCKED or unmapped capabilities block activation or expansion of the affected capabilities; the historical audit itself is not an M1 gate. Any scope exception or retirement requires recorded owner approval and evidence. Run representative multi-capability journeys, role and tenant negatives, failure/recovery and governance checks on one integrated Core/Voice/Nexus tree.

#### NEXUS-DG-001 — Decision Genome

**Founder scope decision · 2026-12-26 UTC.** The three-way model-only, Nexus and Genome quality comparison and the staged canary and promotion test move to post-production validation. Both are **NOT PASSED**. Production learning stays off, and no claim that Gravitre makes better decisions may be made until they pass. [Record](m1-gap-ledger.md#final-build-scope-and-r2-source-rule--2026-12-26-utc).

**Founder scope decision · December 24, 2026 (local) / December 25 UTC.** Move the independent live Nexus witness rehearsal (and its real reviewer account, access setup and checkpoint acknowledgments) to post-production validation; it no longer blocks the development M1 closeout. The blinded comparison that depends on that witness is **DEFERRED / NOT RUN** under this scope, not passed: no benefit, attribution or production-learning claim follows. Independent exact-build review of every remaining in-scope M1 requirement is still required. This deferral grants no deployment, customer-data, paid-test, live-provider, or production-learning authorization. Resume deferred work only on an explicitly authorized isolated path after production; preserve its original controls and thresholds. See the [closeout ledger](m1-gap-ledger.md#founder-scope-decision--deferred-live-nexus-witness).

**Founder decision • 2026-12-20 UTC.** When no eligible alternative exists, keep the current approach. Record a meaningful verified progress change once. Require a current member to review and confirm the proposed change before replacing the strategy. Execution and write approvals remain separate. An unchanged plan earns no improvement credit, even when the verified business outcome counts toward its target. [Engineering evidence and limits](branch-consolidation-20261216/README.md#member-review-after-a-verified-shortfall--3c489e45). The [matched signed comparison](branch-consolidation-20261216/README.md#signed-strategy-review-and-execution--36b74cae) verifies refusal of a superseded request after review. It leaves measured native decision benefit open. [CH-22 compatibility evidence](branch-consolidation-20261216/README.md#ch-22-signed-legacy-goal-review-and-rollback) verifies signed review and scheduled progress across a restored legacy revision. Keep inference active. [Independent review withheld M1 approval](branch-consolidation-20261216/README.md#independent-review-disposition-for-3c489e45).

Build one canonical decision-and-learning layer over the existing Intelligence Core and Nexus paths, not a competing router, brain, store or execution authority. Use selective invocation through versioned capability adapters with typed, provenance-bearing outputs. Represent uncertainty, freshness, evidence conflicts and unknowns explicitly. Reuse graph, memory, retrieval and model infrastructure. Use causal and counterfactual inference only when justified, and keep simulations distinct from observed business outcomes. Prefer reversible adapters and established infrastructure. Justify any replacement with a documented gap, paired evidence and owner review.

On one traceable, tenant-scoped chain, prove objective and context → eligible existing capability → attributed decision contribution → Core approval and execution where required → independent provider readback and separately verified business outcome → correction or eligible learning signal → versioned learner update → later decision reuse and measured improvement or safe correction. Each eligible capability must declare its integration and learning semantics. Trainable, stateful and frozen/deterministic components cannot be treated interchangeably. Frozen and deterministic components can inform the right learner or selection policy without implying their weights change. Do not learn from unverified API success, unconsented data or another tenant's private information. Preserve the existing Voice fast path and defer heavy simulation and learning off its synchronous path.

Require machine-readable adapter and learning coverage, pinned code/dependencies/models/datasets, reproducible chronological holdouts, deterministic replay where applicable, and staged offline, shadow and controlled canary evaluations with explicit promotion approval and rollback. Test contradictory and delayed outcomes, poison attempts, drift, revocation, replay, tenant isolation, idempotency, consent/deletion, provider failure and safe fallback. Preregister matched baselines and thresholds for decision quality, calibration, p50/p95/p99 latency, resource use and cost per verified outcome. Compare model-only, existing Nexus and Genome with matched inputs, permissions and budgets. Preserve quality, privacy, governance, recovery and Voice latency. Require independent review of exact-head evidence. No Nexus M1 PASS until all remaining in-scope Nexus requirements pass and receive independent exact-build sign-off; the deferred historical audit and live comparison remain unpassed and required for applicable activation decisions. Proprietary attribution and verified learning are design goals, not proof of uniqueness or patentability. The [Nexus engineering detail](https://github.com/cesarbohjr/gravitre-saas-backend/blob/0ed04872d8af00be229ee50c5a68cf23aac9d61e/docs/MASTER_PHASED_MODULE_PLAN.md#nexus-learn-001--proprietary-intelligence-utilization-and-verified-learning-proposed-not-yet-accepted) supports these gates without setting a separate plan.


##### Explain and prove why a later plan changed

**Founder-approved clarification of NEXUS-DG-001; implementation and qualification remain open.** Extend the existing Decision Genome decision record, rather than creating a second engine, learning store or plan history. When a saved recommendation changes, preserve the prior and later revision and record which material inputs differed: new or corrected evidence, an eligible independently verified outcome used by a versioned learner, a change in connector eligibility or policy, or a fallback. Name the contributing evidence or rule and distinguish observed input changes from a proven learning contribution. If the cause cannot be separated, record it as undetermined; never label a ranking change alone as improvement.

Use the existing tenant-scoped provenance and consent controls. Count an eligible outcome once against its originating decision; no additional credit on replay, for unverified outcomes or from another tenant. Revocation or insufficient evidence must return the appropriate safe fallback without continuing to use the revoked learning signal. Before any promotion, replay chronological held-out cases with learning on and off using the same authorized inputs, candidate actions, evaluation criteria and budgets. Require a measured improvement or a safer correction against the existing baseline, with guardrails and rollback evidence. Neither this scope nor a synthetic replay authorizes production learning.

Nexus recommends and records why; Core remains the sole authority for approval, execution and effect evidence. Front and Voice can explain the reason in the existing plan or outcome view without adding a new screen or claiming causation without evidence. Integration verifies the same journey, including replay, revocation, fallback and tenant isolation, on one pinned development build. Preserve existing M1 acceptance and independent review.


##### Competitive capability depth — shared Core/Nexus/Integration expansion

**Founder direction, 2026-12-30 local: qualify relevant incumbent-equivalent capabilities without duplicating existing engineering.** After M3 synthetic engineering closeout, use this crosswalk as part of the existing shared foundation and cross-domain expansion, not a separate milestone, parity claim or new M3 gate. Glean and Workato are capability reference points, not architectures to clone; target the actual jobs, sources and workflows a customer needs, with equivalent or better evidence quality, control, reliability, speed and usability. Audit the existing source, flags, caller paths and passing exact-build evidence before assigning work. Keep availability, implementation and qualification separate, and close only demonstrated missing capabilities or evidence; never infer a gap solely because a competitor advertises a feature.

| Shared capability / customer benefit | Existing Gravitre authority and expansion proof |
| --- | --- |
| **Nexus — current, searchable knowledge and contextual relevance**: fewer repeated searches, usable authorized context across tools | Reuse [knowledge sync](../integration/KNOWLEDGE_SYNC.md), [unified retrieval](../../backend/app/services/unified_retrieval_service.py), [hybrid knowledge retrieval](../../backend/app/knowledge_fabric/retrieval.py), [source lifecycle](../../backend/app/services/source_lifecycle.py) and [provider deletion/revocation protocol](provider-deletion-and-revocation-2026-10-12.md). Existing incremental HubSpot/Zendesk and scheduled/webhook sync, hybrid search, ranking, provenance and lifecycle controls are not new work. Reconcile applicable sources and entity/relationship paths; prove initial and incremental indexing, updates, deletion/revocation, field/item/agent/department permissions, freshness, source/record identity, relevance and evidence quality on varied, independently labeled queries. Check cold versus updated reuse and hybrid indexed/live reads only where authorized. Fix missing supported source coverage or actual retrieval/reconciliation defects, not an unrelated new index or graph. |
| **Core/Integration — connector capability and field mapping**: actions work across the customer's actual software without manual re-entry | Reuse [connector action wiring audit](connector-action-wiring-audit.md), [certification states](connector-certification-states.md), the existing action catalog, schema extraction and Verified Action Contract. Reconcile read/write action coverage, per-tenant eligibility, custom field/object schema discovery and mapping, input validation, pagination/triggers/rate limits, destination identity, safe fallback, and independently verified effect. Test relevant CRM, finance, support and operations scenarios as coverage permits; a catalog entry or successful sign-in alone is not action-ready. Extend only required adapters through shared contracts. |
| **Core/Integration — governed workflow lifecycle**: reusable automations can be changed safely | Reuse existing [workflow versioning](../phase-8/WORKFLOW_VERSIONING.md), [environment promotion](../phase-8/ENVIRONMENT_PROMOTION.md), [workflow builder persistence](../integration/WORKFLOW_BUILDER.md) and run/approval/receipt contracts. Trace actual version creation, active pointer, run snapshot, authorized activation/promotion, dependency and custom-field changes, step visibility, controlled rollback, event/schedule triggers, conditions/loops and safe partial recovery as applicable. Prove already-approved work cannot silently acquire changed inputs or permissions; ensure a version rollback does not undo or repeat an external effect. Verify error diagnostics, retry/backpressure, monitoring, and cross-surface clarity with existing QA. These are extensions of current mechanisms, not a second builder or runner. |

Use the existing remediation register and engineering ledger to record the exact source/version, demonstrated capability, proof reused, specific missing behavior or evidence and owner for each applicable criterion. Qualify through representative departmental expansion Goals/Plays and the existing end-to-end browser/Voice audit; department packs consume rather than duplicate these capabilities. The comprehensive business assessment still depends on qualified Nexus intelligence wiring. Use synthetic data and zero incremental testing cost, keep production learning off and preserve all separate post-deployment, owner approval and release gates. **Incumbent-parity acceptance benchmark (Founder direction, 2026-12-30 local).** Achieve and demonstrate at least equivalent customer-relevant capability depth to Glean's documented knowledge/search and context workflows and Workato's documented connector/action and governed workflow lifecycle within the above scoped capabilities. Treat parity as a mandatory expansion benchmark, presently OPEN / NOT PASSED, not an achieved claim. Before scoring, inventory the incumbent reference behavior, supported customer workflows, connector/action and field requirements, permissions, evidence freshness, relevance, versioning, recovery and usability; define matched fixtures, inputs, expected correct outputs, failure cases, quality and latency criteria. Evaluate Gravitre against those same criteria through the canonical Core/Nexus/Front/Voice/Integration runtime, including representative cross-department Plays. Record per-capability pass/fail and equivalent-or-better proof with exact-build artifacts and independent review; retain exceptions and gaps rather than averaging away failures. Use published incumbent documentation and reproducible synthetic reference behavior at zero incremental cost; label any unmeasured live comparative performance or production-only validation separately as NOT RUN/NOT PASSED. Declare scoped incumbent parity achieved only when every applicable benchmark criterion passes and is independently accepted; do not claim universal feature-for-feature parity, superiority or customer outcomes from docs alone. No requirement to replicate every unrelated incumbent connector or feature. This benchmark applies after M3 engineering certification, integrates into the existing expansion acceptance records and does not reopen M1/M2, add a separate M3 gate, or authorize paid tests, external access or deployment.

##### Cross-domain Nexus expansion — Customer Success, Operations and Marketing

**Founder-approved scope; implementation and qualification remain open.** Extend the existing NEXUS-DG-001 decision spine and Core Verified Action Contract. Start with Customer Success, use Operations as the second, meaningfully different proof, and add Marketing after reconciling its existing Lighthouse coverage and verifying acquisition attribution. Reconcile each against the canonical coverage inventory, original journeys, 43-finding register and current connectors before implementing. Credit existing proof by exact build and close only the genuine gaps. Preserve Finance, Sales and Service Desk scope. Do not change the M1 critical path, invent a new milestone assignment or retire any existing requirement; map increments to the controlling criteria when traced, with any unresolved mapping named in the existing ledger.

**One runtime contract.** Accept an objective, gather authorized facts, resolve a measurable baseline and time window, rank eligible alternatives plus a no-action option, and compose work through existing capability/Play definitions. A domain supplies a versioned metric definition (unit, cohort, denominator, window, source precedence, freshness and exclusions), entity mapping, allowed connector capabilities and independent outcome readback. Persist the definition and original baseline with the plan so a mutable target or source field cannot silently rewrite the score. Bind all inputs and evidence to the original workspace, connector account and record. Separate facts, projections, executed actions and measured outcomes. If evidence is insufficient, offer an advisory result or ask a specific question; do not invent a number or action. No per-domain planners, controllers, receipt writers, UI surfaces or learning stores.

| Domain and objective | Compare and act through Core | Independent outcome and required negatives |
| --- | --- | --- |
| **Customer Success:** Reduce preventable churn among accounts due for renewal in a dated cohort. | Join authorized product usage, support issues and contractual renewal dates. Compare outreach, escalation, an advisory-only option and no action. Offer an assigned follow-up or approved outreach only when the exact destination, account, action and policy are eligible. | Verify renewal or cancellation from the authoritative contract or billing source after the window; record pending and unknown separately. Show renewal rate as verified renewals / eligible cohort with counts. Reject duplicate accounts, stale usage, conflicting renewal dates and foreign-account evidence. A completed task or sent email is not retention, and a renewal does not prove intervention caused it. |
| **Operations:** Reduce late deliveries for a dated order cohort. | Use authorized order, stock and shipment events. Compare expediting, reallocating stock or rescheduling, including cost, dependencies and current capability availability. Bind the approved change to the exact order and quantities; keep advisory if the adapter or approval is unavailable. | Compare verified delivery timestamps to the original committed dates, with split shipments, cancellations and unknowns separately defined. Block foreign orders and stale stock, deduplicate repeated events, and show that moving a promised date cannot manufacture an on-time outcome. Verify safely after interruption without repeating an approved change. |
| **Marketing:** Increase sales-accepted pipeline without raising approved spend. | Use authorized spend, campaign metadata and CRM opportunities. Compare reallocating existing budget, an organic/partner motion and no change. No spend changes or external outreach unless specifically authorized through Core and within the applicable budget. | Measure unique Sales-accepted opportunities and attributed pipeline using a fixed attribution rule, plus verified spend as a guardrail. Distinguish pipeline from revenue and opt-ins/clicks from qualified demand. Cover duplicate opportunities, delayed sales acceptance, missing attribution, incompatible currencies/time windows and attempts to exceed budget. Do not infer lift from attribution alone. |

**Lane handoff**

- **Nexus:** Own objective interpretation, evidence selection, alternative ranking, target rationale and the reason a later plan changed. Apply dated cohort definitions and evidence eligibility; record the no-action alternative. Learn only from consented, independently verified and attributable outcomes, once per original decision; compare learning on/off using matched holdouts and never interpret a changed rank alone as better.
- **Core:** Own identity, policy, action budget where applicable, approval binding, execution, revocation, rate limiting, recovery and durable proof. Keep adapters thin. Support read-only evidence when permitted and require the existing Verified Action Contract before offering execution. Use separate verification for effect and business outcome.
- **Front:** Use existing Goals, approvals, and receipts/results on supported surfaces. Show what was observed, what is proposed, why it was ranked, and what still needs verification. Distinguish advice, approval, execution and measured outcome. No new department dashboard is required; keep underlying evidence available to authorized users.
- **Voice:** Use the same goal, eligibility, approval and result state. Convey concise reasons and uncertainty; do not promise or initiate unapproved writes. Keep expensive research, evaluation and learner updates off the live voice turn.
- **Integration:** Pin one development commit and tree, fixtures, effective settings and adapter versions. Prove Customer Success and Operations through the same signed-in route and shared runtime; use independently labeled synthetic data. Check eligible and advisory-only plans, approval/rejection, exact authorized action, restart/replay, independent outcome, one credited eligible result, a later saved plan with a documented reason, and tenant/connector isolation. Verify Front and Voice do not conflate recommendations, actions or results. Apply Marketing's spend and attribution negatives when its prerequisites are ready. Capture each invariant, retained receipt, artifact and independent review in existing records. Synthetic proof is not live customer performance; no deployment, live data access or production learning is authorized.


##### Flagship business assessment — Analyze my business (cross-domain Nexus and Core expansion)

**Founder direction · 2026-12-30 (local). OPEN / NOT PASSED — scope and acceptance criteria, not an implementation or certification claim.** Make the existing Intelligence overview's **Analyze my business** button a principal onboarding and pilot value proposition, and a flagship high-priority, comprehensive cross-domain expansion: after connecting authorized business tools, a user can request a deep, evidence-backed assessment of their own business, understand where it stands, and choose practical next objectives. Reuse the existing overview refresh, workflow forecasting, recommendations and durable overview sweep paths; qualify the existing control and close gaps rather than building a parallel dashboard, research engine, planner or learning store. The existing control is wired, but comprehensive assessment and accurate partial-failure reporting are not yet proved. Cross-reference the M3 usability audit for the existing journey; complete the broader assessment as the next integrated expansion after M3 without reopening M1/M2 or changing current pinned qualification.

**Founder sequencing decision · 2026-12-30 (local): Nexus wiring and synthetic capability qualification first.** Once M3 engineering closeout is complete, prioritize the existing NEXUS-LEARN-001 / NEXUS-DG-001 source-to-runtime and capability availability work as a hard prerequisite to qualifying the expanded business assessment. Reconcile the manifest and all relevant model/service callers to the actual canonical Nexus data and event paths; prove authorized retrieval → relevant capability invocation → attributed analysis/decision influence → Core governed action and verified result where applicable → eligible feedback/learning admission → subsequent use of that learning, or an explicitly justified and tested frozen/inference-only disposition. Prove source accuracy, tenant isolation, safe fallback, negative cases and reproducibility for each applicable component; use exact synthetic evidence and independent review. A registry entry, mock response, isolated model invocation, or report-generation test alone is insufficient. Do not launch the comprehensive assessment before its required capability dependencies are demonstrably wired, accurate and qualified in the integrated system. Existing basic Intelligence capabilities and M1/M2 certification are preserved; this is not a new gate for the running M3 candidate. Keep physical/live blind-review and promotion requirements in the approved post-production QA/activation path, production learning OFF, and all previously deferred/unqualified statuses honest. No additional spend, paid calls or production changes authorized. Then qualify the actual Analyze my business journey with multi-domain synthetic data and the verified shared intelligence pipeline rather than creating a special-purpose assessment backend.

- **Incremental intelligence foundation (Founder direction, 2026-12-30 local):** after applicable Nexus wiring qualification, reuse the canonical data/event paths and existing graph, memory, forecasting and derived-view infrastructure to maintain permission-scoped, versioned, source-linked business metrics, insights and summaries as authorized source records change. Deduplicate incremental updates, retain original metric definitions and provenance, track coverage/as-of time, and reconcile on missed events, connector lag, schema changes, deletion or revocation. Refresh stale or missing inputs through authorized read-only paths, parallelizing independent retrieval within existing limits. Never present stale cached values as current, reuse evidence beyond its entitlement, or activate blocked learning. Compare identical current-state questions and comprehensive assessments with cold versus warm/updated data, independently labeled facts, missed/duplicate/out-of-order updates, stale and conflicting records, revocation, reconnect and mixed department fixtures. Require equivalent evidence accuracy, provenance and isolation with measurably less repeated retrieval, model work and waiting; keep deeper long-running research durable and truthful about partial coverage. This is an extension of existing Nexus capability qualification, not a separate store, new M3 gate or permission to skip deep analysis.
- **Connect and assess:** surface authorized connected systems, usable data, coverage by function, freshness and missing or inaccessible data. Assess the company as a whole across Finance, Sales, Marketing, Operations, Customer Success, Engineering/IT and other eligible business areas; discover which evidence and capabilities are actually relevant rather than assuming a service-desk use case. Use existing Nexus graph, retrieval, forecasts, decision and memory infrastructure; combine permitted internal evidence and appropriate authorized external research, if available, with source links. No invented metrics, forced connector access, cross-tenant leakage or claim to have researched systems not connected.
- **Deep business health assessment and executive brief (format adaptable):** default to a current-state business health assessment: executive summary, evidence coverage, domain health and performance trends, cross-domain dependencies and discrepancies, key strengths and risks, opportunities, prioritized recommendations, and measurable next objectives. Use SWOT, scorecards, trend charts, narrative or other structures where they genuinely improve comprehension; no mandatory SWOT format or arbitrary universal health score. Drill down from each finding to source records and metric definitions, including relevant time windows and comparisons. Use existing eligible Nexus skills across contextual, temporal, relational, predictive, causal and adaptive intelligence, with corroboration, reconciliation of conflicting definitions, freshness and source quality checks. Assess every authorized available system for relevant data; record why irrelevant or inaccessible sources/capabilities were skipped, rather than activating everything blindly. For large workspaces use durable, resumable and permission-scoped research tasks with evidence completeness and stage progress; never trade accuracy or completeness for a cosmetic fast reply. Ground findings in observed data, dated evidence, relevant comparisons, gaps, uncertainty and material risks. Distinguish observed facts, inferred explanations, forecasts, external factors, and independently verified outcomes; do not imply causation or learning where unproven. Explain what each insight means commercially, why it matters, and where a user can inspect the evidence. Incomplete coverage means a useful partial assessment, never a fabricated all-clear or unsupported diagnosis.
- **Contextual and sentiment intelligence across business functions:** use every applicable, eligible existing intelligence capability and versioned model through the canonical Nexus registry and shared decision path, with documented relevance, source provenance, confidence, calibration and actual contribution; record justified skips, unavailable capabilities and fallback rather than claiming all models ran. Reconcile qualitative context with quantitative KPIs: for Customer Success/Service, detect customer-reported friction, sentiment and recurring complaints in authorized tickets, feedback and surveys, corroborate with resolution times, repeat contacts, satisfaction, renewal/churn and account history; for Marketing, compare campaign spend, delivery/bounce/spam complaints, consent/opt-outs, clicks, conversions, engagement and CRM-attributed pipeline with fixed denominators and windows; for Sales, assess pipeline quality, deal progression, forecast and conversion; for Finance, assess cash flow, receivables, expense and margin trends from authorized accounting data; for Operations and Engineering/IT, assess throughput, delivery, reliability, incident recurrence and bottlenecks; for HR, use permitted aggregate workforce/operational metrics and explicitly supplied organizational feedback where lawful and consented, never infer individual employee sentiment/emotion, protected traits, or make automated employment decisions. Distinguish customer sentiment from measured satisfaction and business outcomes, and account for sampling bias, channel mix, conflicting signals, latency, seasonality and missing data. Identify cross-functional dependencies and possible explanations only when evidence supports them; preserve the distinction between observed correlation, grounded inference and demonstrated causal effect. Test independently labeled synthetic cases with a negative customer-feedback trend despite stable headline KPIs, conflicting campaign engagement and conversion/spam signals, and mixed business evidence across domains; verify that the briefing appropriately prioritizes genuine problems, flags uncertainty, avoids unsupported demographic or departmental assumptions and recommends proportionate next steps. Apply existing per-capability activation/audit and learning constraints; production learning stays disabled until separately authorized.
- **Full proprietary intelligence and learning utilization:** explicitly cross-reference the [117-entry capability coverage manifest](../../backend/app/ml/genome_coverage_manifest.json), the Nexus internal capability availability map below (26 internal AI/ML model IDs, 18 learning-service IDs and their actual caller/consumer paths), the cross-domain capability crosswalk and NEXUS-DG-001. Inventory all relevant predictive, temporal, adaptive, causal, relational, contextual and sentiment components, anomaly detection, forecasting, risk and success prediction, retrieval ranking, memory/feedback and outcome-informed decision selection; evaluate applicability by business objective and evidence availability, not a handpicked subset or a blanket requirement to invoke every component on every assessment. Qualify eligibility, source-to-caller wiring, calibrated outputs, contribution to decision quality and safe fallback using the existing per-capability evidence manifest and independently labeled synthetic cases. Demonstrate relevant capability utilization across finance, sales, marketing, operations, service, HR and engineering scenarios without creating new registries or duplicate pipelines. Distinguish frozen inference, forecasts, historical observations, feedback and eligible learned changes; validate learning contribution with matched holdouts and verified outcome provenance under the existing promotion gates. The historical 117 grades retain their approved deferred/blocked dispositions; never activate uncertified components or production learning merely because this expansion references them. Explicitly report applicability, proof or precise remaining gap for each relevant capability and reuse verified engineering evidence rather than repeating qualification without cause.
- **Executive briefing and visual quality:** deliver a visually polished, concise, high-level executive summary first, with a small set of relevant business KPIs and metrics (value, unit, reporting period, baseline/comparison, direction, source and confidence where appropriate), prioritized findings and clear recommended actions. Use meaningful charts or tables only where they clarify the story; allow progressive disclosure into department findings, methods, data coverage and source evidence. Make it easy to understand at a glance for a novice, with deeper detail for advanced users. Reuse and evaluate the existing Intelligence overview, reports and outcome views before introducing any surface; where the interface is missing or inadequate, use Claude Design for the visual concept and interaction design, consistent with the Gravitre design system, then implement and verify against the actual connected product and approved reference designs. Do not fabricate a polished mockup's metrics or treat a prototype as a functioning assessment.
- **Recommendations to measurable objectives:** rank cross-functional opportunities by expected value, urgency, evidence strength, feasibility, cost/risk and dependencies with a no-action option. Provide specific suggested next steps, measurable Goals with a defensible baseline and timeframe, tools/data needed, and whether execution is eligible or advisory only. Let the user explore, ask follow-up questions in Chat or Voice, adjust or create a Goal and review the actual plan through existing surfaces. Core alone owns action authorization, budgets, approvals, execution, durable receipt and independent verification. The assessment is read/advisory by default; it does not silently send messages, change spend, records or settings. Autonomous execution only when independently permitted by the shared action contract; never loosen permissions or activate unapproved learning.
- **Front, Voice and Integration:** describe in plain language what will be checked before clicking, visible progress backed by actual stages during the assessment, and a meaningful summary with source-linked detail, next steps and unavailable/failed stages afterwards. Distinguish fresh analysis from cached findings, queued deeper work from verified completion, and no new findings from a failed or unconnected source. Do not label a partial assessment successful because one stage completed. Use the existing durable shared notification system for relevant completed findings and opt-in conversational follow-up; maintain the same objective, evidence and status across supported clients.
- **Synthetic engineering acceptance:** trace the current button end to end through its real API and authorized workspace context. Seed matched finance-heavy, marketing-heavy, operations-heavy, engineering-heavy and mixed-business fixtures; also test a new/empty workspace, missing/revoked data, stale/conflicting evidence, a partial source failure, retry/reconnect, queued deeper sweep, duplicate invocation and unauthorized/cross-tenant requests. Verify evidence-backed business health findings, cross-system reconciliation, recommendations and priority respond to the actual business facts without departmental bias, unsupported capability claims or writes. Verify the recommendation-to-Goal route with legitimate approval, refusal and verified synthetic outcome; check user comprehension before/during/after via the existing browser QA and matched timings. Reuse existing tests and evidence, measure cost and latency, and obtain exact-candidate independent review. Real-provider/customer data and physical/human validation remain post-production QA, with no extra test spend, deployment, live data or production learning authorization from this plan change. Compare against independently labeled expected findings and recommendations in synthetic multi-system business fixtures, including missing evidence, misleading correlations and contradictory records; establish quality, coverage, source accuracy, latency and cost criteria before scoring. Record which eligible intelligence components contributed and why, and verify integration and customer-facing comprehension rather than just isolated model calls.


##### Nexus internal capability availability map

**Founder-approved engineering scope; availability is not yet certified.** Use the existing [117-entry coverage manifest](../../backend/app/ml/genome_coverage_manifest.json) as the implementation and evidence record. This map gives every internal ML model (26) and learning service (18) a defined Nexus role. It does not replace the manifest, change its audit statuses or claim the remaining architecture and orchestration entries are models. Reconcile those entries to the same capability IDs and their actual consumers, with evidence for duplicates, intentional skips and retirements. Use the seven existing router slots: contextual, sentiment, causal, temporal, relational, adaptive and predictive. Keep sentiment subject to existing customer-audience limits; never infer employee sentiment.

**2026-12-26 · M1 certified for the reduced scope only.** Cesar accepted M1 on `e03579a4126b67e8d8d11b08e3e60e089fc0cdaa` / `bed50fd6224892e37e90f7e8a93cd638029654a7` for the approved synthetic engineering scope. [Record and limits](m1-gap-ledger.md#m1-certified-for-the-reduced-synthetic-engineering-scope--2026-12-26-utc). Requirements moved out of M1 stay NOT PASSED or NOT RUN. Production learning stays off, and this is not a release approval. The entries below are earlier history.

**2026-12-22 · Gate 4 remains open.** [Integration reconciled the five registries](m1-gap-ledger.md#gate-4-inventory-and-decision-evidence) on `23e710182850fad0ef47c6acb87c419fd5d2b155` / `800e2e5e962b2fba3168cdba3258ec920605d0d2`. The [21 isolated controls](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51139643429/job/157931637446) passed independent review for inventory integrity. All 117 entries retain their individual gates. Twelve have scoped observations, seven of those have changed source or dependencies. The [accepted four-pair result](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50874713536/artifacts/17469833689) establishes a synthetic benefit from a later saved selection on its original build. The reviewed explanation remains private. Require integrated same-revision evidence, the remaining learning and code-health criteria, independent review and owner acceptance before M1 certification. Keep production learning off.

**M1 closeout evidence · 2026-12-22.** The [M1 closure matrix](m1-gap-ledger.md#m1-closure-matrix--2026-12-22) records [28 inventory controls](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51157589955/job/157994090245) at `d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c` / `8024696bf101175a0c132f567b77785dbe290d1a` and [two unscored SLA controls](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51158658938/job/157997804442) at `3bda19dea7bf18145d0980c75148a088fe6e2350` / `bc15218bd8b7d66e93647c51753ccac208cc7457`. Both are scoped engineering checks. Preserve the independent WITHHOLD on `dfb12c0f` and the accepted synthetic decision comparison on `454a28c8` at their original pins. Of 117 capability IDs, 14 have scoped observations and all still require individual acceptance. Keep the [next synthetic cohort](m1-f7-protocol-r2.md) sealed until a common build is eligible. The [code-health crosswalk](m1-code-health-register.md#code-health-evidence-crosswalk--2026-12-22) identifies required owner decisions. No milestone or release status changes.

**Availability contract.** Resolve a capability by existing registry ID with a versioned adapter on the canonical decision path. Check relevance, consent, data readiness, current verified artifact where applicable, tenant scope and budget; return typed evidence, version, status and fallback reason. A capability is available for an eligible request only after a real product-path test proves it is invoked when useful, skipped when not allowed, and changes the intended decision for the better or selects a safer fallback. Label deliberate gates, unsupported requests and missing infrastructure explicitly. Do not activate planned or disabled models, turn on production learning or route around Core approval and execution.

| ML catalog ID | Nexus slot and engineering target |
| --- | --- |
| `intent_classifier` | Contextual — Route a labeled objective to the relevant capabilities; abstain or fall back to existing rules on weak confidence. |
| `workflow_anomaly_detector` | Predictive — Flag abnormal observed workflow behavior; compare with a labeled baseline and do not turn advisory output into an alert by default. |
| `workflow_duration_forecaster` | Predictive, temporal — Compare a forecast interval to the goal deadline using only information available before prediction; fall back to an explicit unknown. |
| `workflow_success_predictor` | Predictive — Rank feasible workflow options on measured completion history; validate calibration on later runs, not the training sample. |
| `retrieval_ranker` | Adaptive, contextual — Rerank authorized evidence; prove improvement against fixed ranking and a clean fallback after revocation. |
| `query_clusterer` | Adaptive — Group related objectives to improve retrieval or select a strategy cohort; prove separation across tenants and a no-cluster fallback. |
| `memory_promotion_scorer` | Adaptive — Score eligible outcome-backed memory for promotion; never persist prohibited source content or treat frequency as truth. |
| `retrieval_memory_learner` | Adaptive — Improve evidence retrieval from consented relevance signals; compare against fixed retrieval and honor deletion and revocation. |
| `revenue_forecaster` | Predictive, temporal — Estimate a dated range from authorized historical revenue; distinguish realized outcomes from projections and pipeline. |
| `churn_risk_scorer` | Predictive — Prioritize eligible renewal cohorts; test against verified renewals or cancellations, not sent follow-ups. |
| `cf_matrix_factorizer` | Adaptive — Compare eligible recommendations using permitted interaction data; use a rule-based cold-start path and do not pool private tenant data. |
| `sla_breach_predictor` | Predictive, temporal — Estimate risk against the original SLA using pre-breach inputs; test alert precision and useful lead time. |
| `deal_loss_scorer` | Predictive — Prioritize deals for review using pre-outcome CRM signals; score against verified dispositions, not activity volume. |
| `capacity_forecaster` | Predictive, temporal — Compare demand and available capacity; validate against future actuals and expose uncertainty before suggesting reallocation. |
| `causal_impact_analyzer` | Causal — Test measured intervention impact only with appropriate comparison design; otherwise label association or insufficient evidence. |
| `graph_neural_network` | Relational — Evaluate ranking from an authorized entity graph against existing graph traversal; remain gated unless it improves results. |
| `multimodal_router` | Contextual — Choose an allowed interpretation path for supported input types; preserve the same authorization and Voice latency limits. |
| `active_learning` | Adaptive — Select useful consented cases for authorized human labeling; evaluation or training queues only, not autonomous policy changes. |
| `meta_learning` | Adaptive — Test strategy transfer across approved settings against tenant-local baselines; distinguish this catalog adapter from the historical same-named service. |
| `neuro_symbolic` | Contextual, causal — Combine typed constraints with recommendations; deterministic Core policy still wins and contradictions trigger abstention. |
| `agentic_planning` | Contextual, temporal — Compare decompositions and dependencies for an objective through the current planner; do not introduce a second controller. |
| `world_model` | Predictive — Compare hypothetical outcomes in offline simulation; simulated results are never observed evidence or learning credit. |
| `domain_specific_llm` | Contextual — Select a domain reasoning adapter only when data and policy support it; compare with the shared default under matched budgets. |
| `federated_learning` | Adaptive — Keep disabled; assess privacy, consent, isolation and measured benefit offline before any separate founder approval. |
| `diffusion_model` | Contextual — Evaluate only for an eligible creative-output task with policy and rights checks; keep off the normal decision path. |
| `self_supervised_embeddings` | Adaptive, contextual — Compare approved embedding candidates in offline retrieval with matched corpora and opt-out, deletion and rollback checks. |

| Existing learning service ID | Nexus role |
| --- | --- |
| `outcome_learning_service` | Turn attributed, independently verified outcomes into eligible learning inputs once. |
| `intelligence_evaluation_service` | Compare saved decisions against labeled cases, including negatives and null controls. |
| `simulation_service` | Stress-test alternatives off-path without promoting hypothetical results to facts. |
| `training_signal_service` | Collect authorized signals with consent, lineage and explicit promotion gates. |
| `learning_signal_aggregator` | Join only compatible signals and remove duplicate credit before evaluation. |
| `strategy_performance_ledger` | Supply scored strategy evidence to the existing ranker; test the learning-off control. |
| `confidence_calibrator` | Validate stated confidence against actual outcomes; abstain when the calibration cohort is insufficient. |
| `org_learning_profile_service` | Resolve organization-local permissions, preferences and versioned strategy context. |
| `intelligence_outcome_coordinator` | Link original decision, approval, receipt and later outcome without another writer. |
| `correlational_causal_context` | Provide qualified associations and explicitly withhold causal claims without design evidence. |
| `source_reliability_resolver` | Rank authorized evidence by declared reliability, identity and freshness. |
| `predictive_operations_engine` | Coordinate eligible forecasts through the existing predictive slot, keeping results advisory unless separately qualified. |
| `research_monitor_scheduler` | Refresh authorized evidence on approved schedules, off the Voice turn path. |
| `external_knowledge_service` | Retrieve permitted external context with provenance and no unapproved durable copies. |
| `platform_intelligence_dedup` | Suppress repeated signals and proposals without silently losing genuine new evidence. |
| `rl_policy_gate` | Enforce the existing policy gate on learned strategies; no learned policy can grant authority. |
| `long_horizon_policy_service` | Evaluate multi-step strategies under deadlines, current Core scope and action budgets. |
| `agent_memory_conflict_detection` | Flag conflicting evidence or memories and prevent a false confident conclusion. |

**Integration order and lane responsibilities.** Preserve internal M1 blockers first. Reuse exact evidence for intent routing, retrieval ranking and consent revocation. Next, trace the existing duration forecaster into a signed-in deadline decision with a matched on/off case, missing-data fallback and a later verified duration; if the pre-run data is absent, record the precise dependency and keep the output advisory. Then advance success, anomaly, SLA and capacity, followed by the remaining trained entries in domain slices. Evaluate planned entries offline against a baseline before requesting promotion; federated learning stays disabled. Nexus owns adapters, influence evidence and fallback. Core owns consent, registry/version integrity, rights and all effects. Front and Voice use the existing plan and explain the same reason or unavailability without a new dashboard or synchronous learning. Integration pins one development build per batch, verifies selective invocation, source and artifact binding, tenant negatives, replay, consent/revocation and matched ablation, and updates the existing manifest and ledger. This adds no new M1 gate and does not authorize live providers or production changes.


###### Link every internal capability to business expansion

Use this crosswalk with the [cross-domain engineering cases](#cross-domain-nexus-expansion--customer-success-operations-and-marketing). These are intended uses, not proof of availability. A capability can serve more than one domain through the same registry ID. Treat leading indicators, verified actions and independently measured business outcomes separately. Keep evidence tied to the original objective and receipt, with a fixed baseline and window.

| Business application | Existing model and service IDs | Decision and required evidence |
| --- | --- | --- |
| Customer Success | `churn_risk_scorer`, `cf_matrix_factorizer`, `org_learning_profile_service` | Prioritize the renewal cohort using authorized evidence; verify renewal or cancellation, not outreach. |
| Operations and Service Desk | `workflow_anomaly_detector`, `workflow_duration_forecaster`, `workflow_success_predictor`, `sla_breach_predictor`, `capacity_forecaster`, `predictive_operations_engine`, `research_monitor_scheduler`, `long_horizon_policy_service` | Choose feasible work under capacity and deadlines; compare actual duration, delivery or response against the original commitment. |
| Sales and Finance | `deal_loss_scorer`, `revenue_forecaster` | Prioritize opportunities and compare revenue scenarios; verify disposition or realized revenue separately from the estimate. |
| Marketing and impact attribution | `causal_impact_analyzer`, `correlational_causal_context` | Compare qualified pipeline under an agreed spend limit, and analyze interventions only if a valid comparison supports attribution. |
| Shared context and planning | `intent_classifier`, `retrieval_ranker`, `graph_neural_network`, `multimodal_router`, `neuro_symbolic`, `agentic_planning`, `domain_specific_llm`, `source_reliability_resolver`, `external_knowledge_service` | Select the right capabilities and evidence; prove improved routing or grounded recommendations and abstention when evidence is weak. |
| Shared repeat decisions and memory | `query_clusterer`, `memory_promotion_scorer`, `retrieval_memory_learner`, `self_supervised_embeddings`, `meta_learning`, `strategy_performance_ledger`, `agent_memory_conflict_detection` | Improve later decisions in eligible cohorts; compare matched learning-on and learning-off cases and honor revocation. |
| Shared outcome and promotion controls | `active_learning`, `federated_learning`, `outcome_learning_service`, `intelligence_evaluation_service`, `training_signal_service`, `learning_signal_aggregator`, `confidence_calibrator`, `intelligence_outcome_coordinator`, `platform_intelligence_dedup`, `rl_policy_gate` | Measure consented outcome influence once, keep fallback and rollback safe, and keep federated learning disabled. |
| Gated simulation and creative work | `world_model`, `diffusion_model`, `simulation_service` | Evaluate hypothetical or creative outputs offline; no simulated or generated result earns real outcome credit. |

Nexus and Integration record contribution and outcome evidence in the existing manifest and ledger. Core retains approvals and action authority. Front and Voice explain the same decision and uncertainty in existing surfaces. Do not enable production learning, add an M1 gate, or create another engine for this mapping.


##### Production learning rollout — after qualification, opt-in only

**Founder direction: plan to enable eligible production learning after its evidence gates pass, not at deployment by default. No production change is authorized now.** Complete independent Gate 4 / NEXUS-LEARN-001 and NEXUS-DG-001 review on the exact integrated build, including verified attribution, once-only credit, held-out improvement or safer correction, data retention, revocation, tenant isolation, and a tested rollback. Reconcile any production-stage dependencies before proposing activation. Keep existing fixed-model inference separate from permission to learn.

After separately authorized promotion and deployment, obtain explicit approval for the production activation itself: named opted-in workspaces, eligible learner versions, allowed signals, evaluation window, monitoring thresholds and rollback owner. Begin with read-only shadow evaluation where permitted, then enable decision influence for the approved canary only. Continue only if verified benefit or safer correction holds and privacy, correctness, reliability and latency guardrails hold. Pause or roll back to the prior qualified policy when evidence is missing, consent changes, or a guardrail is breached. Expand only with reviewed evidence and authorization. No global default-on, no cross-tenant learning from private data, and no automatic enablement of planned or disabled capabilities. Record exact versions, scope, review, deployment and activation evidence separately in the existing ledger.


###### Production learning implementation and automatic progression by lane

**Automate progression within approval, not approval itself.** A customer going live or opting in is not an activation trigger on its own. After independent qualification and authorized deployment, an explicit rollout approval records allowed workspaces, learner and policy versions, permitted signal classes, start/expiry, sample and quality thresholds, safety limits, fallback and operating owner. Within that approved scope, the existing scheduler may automatically evaluate readiness and move an eligible, currently consenting workspace from shadow evaluation into the approved limited rollout once evidence and thresholds are satisfied. Do not move an unknown, stale, under-sampled or denied workspace forward. New customers default off unless explicitly covered and opted in; a new version, signal class or workspace outside the authorized scope requires fresh approval. The scheduler may pause or fall back automatically on revocation, expiration, regressions or a failed dependency; a retry must not re-enable an expired or revoked approval. Use existing state, consent, evidence, scheduling and kill-switch contracts; no separate rollout engine or write authority.

| Lane | Required implementation and proof |
| --- | --- |
| **Core** | Enforce tenant and environment scope, current consent, approved learner/artifact identity, expiry and kill switch before any signal use, model update or decision influence. Persist auditable, idempotent state transitions and fail closed if any dependency is unknown. Revocation immediately blocks new use and invalidates dependent cached state; recovery cannot replay activation, duplicate credit or broaden permissions. Keep provider approval and execution separate. |
| **Nexus** | Define learner-specific readiness, minimum sample, attribution, pass/fail thresholds and versioned rollback using existing evaluation. Run shadow comparisons without influencing recommendations, then permit only an approved version to influence a limited cohort. Count verified outcomes once; monitor quality, drift and latency against a pinned baseline. Produce machine-readable explanations for progression, pause or fallback and never use simulated, unconsented or cross-tenant evidence as learning credit. |
| **Front** | Reuse existing admin/learning settings for authorized opt-in, scope, status and stop controls. Explain off, evaluating, active and paused in normal language, with the current reason and effective version visible to authorized admins. Keep plan explanations in the existing result view and do not imply activation because a customer signed up. Verify permission boundaries, accessibility and accurate state after revoke or rollback. |
| **Voice** | Explain the same approved-for-display status and recommendation reason when relevant. Do not opt in, enable, expand or train from the conversation. Keep learning, rollout checks and heavy evaluation off the live audio path, with no extra latency from blocked or unavailable learning. |
| **Integration** | On one pinned development build, prove default-off onboarding, opt-in without rollout approval stays off, approved shadow-to-limited progression, no duplicate progression on restart/replay, expiry and immediate revocation, threshold failure, rollback to the prior eligible policy, and isolation of an excluded workspace. Verify Front and Voice state matches Core and Nexus. Publish named checks, exact source and policy versions, independently reviewed artifacts and remaining blockers in existing records. Synthetic acceptance is not production activation; after separately approved release, verify only within the authorized production cohort. |

No production setting is changed by this plan. Preserve current M1 order and keep non-eligible learners disabled. Record rollout decisions in the existing ledger rather than creating a separate checklist.

#### Canonical runtime path and continuous engineering code health

Apply this discipline across Core, Voice, Nexus and Front through their existing owners. Trace representative startup and request paths, including dynamic registration, flags and fallback, before labeling code dead. Eliminate proven redundant controllers, duplicate retrieval and routing, obsolete imports, unnecessary initialization and synchronous work. Route callers directly to a single supported, readable path. Remove obsolete paths only after dependency and caller reconciliation, characterization/contract tests, parity and rollback evidence, and owner-reviewed disposition for historical capabilities. Keep intentional compatibility off the normal path with a named owner and sunset criteria. Reformat or refactor unreadable code where it helps maintainability, without claiming a runtime gain unless profiling shows one. Track baseline and paired after measurements of cold start, p50/p95/p99, CPU/memory, queries/model calls and quality/governance as applicable. Extend existing CI guards against retired imports, duplicate authority, missing adapter coverage, orphaned learning signals and accidental heavyweight initialization. Confirmed critical duplication or bypass blocks affected integrated acceptance. Cosmetic cleanup does not.

### Front — fourth track / product experience and client implementation

**Planned / NOT CERTIFIED.** Front owns what users see and how they use it across browser, desktop and mobile. It extends the approved Claude-designed UI already in GitHub, preserving brand and working experiences. Discovery, inventory and non-invasive baseline work can run in parallel. Final Front acceptance follows integrated Core/Voice/Nexus M1 on a common, pinned source baseline. Core retains auth, tenancy, governance, billing, entitlements and execution. Voice and Nexus retain their own runtime contracts. Front does not create parallel authority, require a new design platform or imply approval to deploy.

| Work item | Required implementation or evidence |
|---|---|
| **FRONT-001 — Creative direction and design quality** | Use the approved UI, design tokens and prior audits as the baseline. Review visual hierarchy, composition, control placement, whitespace, typography, graphics, icons, illustrations, charts, interaction states, accessibility and responsive layouts. Propose targeted improvements with annotated comparisons or prototypes and explicit review. Figma is optional. No off-brand redesign or blanket rewrite. |
| **FRONT-002 — Capability-to-experience traceability** | Map Chat, Voice, Agents, Plays, Nexus, connectors, approvals, outcomes, reporting, billing/subscriptions/entitlements, MSP administration and client isolation, and enterprise identity/federation and governance to routes, roles, gates, UI states, claims and test evidence. Distinguish implemented, partial, intentionally gated, unsupported and certified. |
| **FRONT-003 — Persona journeys** | Reuse the previous audits, Git design history, navigation crawler and test suites. Verify onboarding, key tasks, billing, tenant switching, federation, governed actions and outcome comprehension for SMB, MSP and enterprise personas. Track discoverability, errors, recovery, time and comprehension. Pair Playwright, accessibility, visual regression and performance checks with human usability evidence. |
| **FRONT-004 — Integrated creative and product acceptance** | Require exact-build, role-aware end-to-end evidence on all required surfaces. Verify the feature map, approved visual baseline, usability against preregistered thresholds, critical accessibility, billing, permissions, tenant isolation, truthful states and no material performance regression. Open findings require owners and dispositions. No certification from separate green branches or design mockups. |
| **FRONT-005 — Web browser app** | Extend the existing Next.js app in `apps/web`. Implement and certify critical browser journeys across supported engines, screen sizes and responsive/mobile web, including navigation, session continuity, role and billing states, accessibility and measured web performance. Browser use here means the Gravitre web app, not a new browser or an extension rewrite.  [Required expert UX acceptance rubric](FRONT_005_UX_REVIEW_STANDARD.md) also governs cross-surface validation; not a certification claim. |
| **FRONT-006 — Desktop app** | Continue the existing [desktop companion](../../apps/desktop/README.md) and [Tauri scope](../desktop/PHASE0_SCOPE.md). Implement and certify installable Windows and macOS builds, with Linux handled per existing platform scope. Test signing, install/update, secure session binding and logout, deep links, tray/shortcut behavior, voice/device permissions, approvals/notifications where in scope, and recovery. Keep intentional deep-links to the existing web experiences. Revisit packaging only if evidence justifies it. |
| **FRONT-007 — Mobile app (postlaunch)** | Deliver installable iOS and Android apps, distinct from responsive web. This scope is retained but is not a prelaunch acceptance or CI requirement. Inventory existing work before choosing an approach. Reuse shared APIs and brand conventions. Specify and test secure sign-in and session storage, device permissions, background/foreground and interruption behavior, mobile voice, push/approvals where authorized, deep links, unreliable networks and distribution readiness on actual devices. Scope unsupported or gated capabilities explicitly. |

Record client build/version, matching backend SHA and contract version, test tenant/role, OS/device/browser and outcome evidence. Apply shared design, entitlements, accessibility and governance across clients without forcing identical layouts or exposing intentionally gated functionality. A single passing surface does not certify the others.

## Logical implementation sequence
1. Inventory all active scope documents and actual owners, callers, schemas, dependencies and evidence; reconcile one dependency DAG.
2. Establish identity, tenant/environment isolation, authorization, durable state and privacy.
3. Establish Nexus event contracts, transactional persistence, consumer delivery, recovery and correlation.
4. Establish canonical objective, context, knowledge, reasoning and capability contracts.
5. Establish governed execution, approval/revocation, idempotency, cancellation, ambiguous commit recovery and independently verified outcomes.
6. Integrate voice/chat/workspace/API/agents/Plays/workflows across shared contracts.
7. Expand semantic routing, adaptive scheduling, forecasting and verified learning.
8. Optimize measured resource/latency bottlenecks, comparative benchmarks and scale.
9. Integrated fault, security and real customer-journey certification. Close the Nexus audit and Decision Genome gates before claiming M1.
10. Before launch, certify Front's web browser experience and signed/packaged Windows and macOS Tauri desktop on the integrated baseline (FRONT-005/006). FRONT-007 native iOS and Android remains an accepted **postlaunch** requirement, distinct from responsive web, and does not gate this launch. Non-invasive discovery and independently eligible work can run earlier without certifying or promoting dependent functionality.
11. Controlled readiness, rollback, owner approval and rollout.

This is a dependency graph, not a serial restart: independently eligible tasks can proceed in parallel. Each item records canonical owner, hard prerequisites, downstream consumers, implementation and certification state, tests, migration/retirement and rollback. No dependent promotion while prerequisite evidence is missing. Reuse before creation; continuous downstream testing; retire only after parity. No promise of zero regressions. Full document-by-document graph reconciliation remains open.

## Mandatory integrated acceptance

The [plain-language hands-on test guide](PILOT_HANDS_ON_TEST_GUIDE.md) maps the post-deployment, pre-pilot checks to the existing 12-test QA plan without changing the automated results or engineering certification scope.
Founder precedence: prelaunch requires certified integrated proprietary Core, Voice and Nexus with the current Claude-designed web plus signed/packaged desktop. Retain FRONT-007 after launch; do not treat desktop as a second web app or an independent execution authority. Current Claude-designed tokens and approved implementation supersede incompatible older brand instructions. Keep one shared goal, approval, dispatch and terminal outcome authority; preserve active compatibility paths until caller, state, parity and rollback checks pass. Finance F3/HR H3 live connector tests (including named Plaid, QuickBooks and Gusto smoke paths) and PHI processing remain on hold without separate explicit approval. No new paid staging, production deployment or live provider write follows from this plan.

**Founder scope decision · 2026-12-26 UTC.** The physical-device interruption test (300 ms p95) moves to post-production validation. It is **NOT PASSED** and the threshold is unchanged. M1 uses simulated Voice evidence only, and no voice speed claim may be made until the device test passes. [Record](m1-gap-ledger.md#final-build-scope-and-r2-source-rule--2026-12-26-utc).

Gravitre PCM is Voice's development/integration baseline, not a production transport decision. Preserve the unchanged audible interrupted-reply **300 ms p95** hard gate, first meaningful audible **500 ms p50** and plan-only **5 s p50** targets under their original measurement conditions. Preserve the five consecutive multi-turn Voice acceptance cases, matched WebRTC/PCM settings and genuine device/provider/human evidence. Compare ChatGPT, Claude and Grok behavior under matched conditions; track Manus and Claude Cowork as autonomous-work references, not new release thresholds. Keep older/potential desktop summon or other comparison targets explicitly unverified until their original contracts and measurement conditions are recovered. Nexus N6 remains conditional on measured PostgreSQL/Redis SLO failure and matched comparison with tuned Kafka; production learning remains off.

Spoken and typed "increase sales by 15% this month" -> canonical metric/time window or clarification -> authorized discovery -> evidence-backed baseline (unknown if missing) -> ranked opportunities -> existing or composed executable resources -> required approval -> authorized sandbox effects -> independent provider readback -> durable outcomes -> measured KPI movement and verified learning. Repeat churn and revenue leakage. Mid-turn revision must preserve committed effects and prevent superseded pending actions. A target is not a promise. Plan generation, audio receipt, physical playback, provider effect and business outcome are separate evidence gates. Voice targets first meaningful audible response P50 <=500 ms and plan-only P50 <=5s excluding inherently lengthy external operations. Preserve existing candidate acoustic thresholds, 43 historical findings, 12 QA lanes, no unauthorized effects, no cross-tenant leakage, no stale authority, no silent lost obligations.

## DATA-RETENTION-001 — Proprietary data non-retention and lifecycle enforcement

**Founder requirement:** Gravitre must not function as a durable store of customers' proprietary enterprise PDFs, attachments or raw business documents by default. Prefer authorized, transient access to customer systems of record and retain only minimized, purpose-limited operational metadata and verifiable receipts. Customer proprietary content may be saved to a **user-selected connected data source only after explicit, destination-specific confirmation**, via canonical governed connector writes; no silent Gravitre-hosted fallback storage. Revalidate scope and record minimal independently verified write receipts. All storage, caches, model/provider transfers, logs, backups, Nexus derived data and Voice artifacts require an actual implementation-level data-flow inventory and retention/deletion enforcement. Distinguish no source-document storage from legitimate, scoped persistence of operational records; do not claim zero storage without independent verification. See [Data Retention and Storage Contract](DATA_RETENTION_AND_STORAGE_CONTRACT.md) for category-by-category requirements, exceptions, retention, deletion, backup restoration, provider controls and negative acceptance tests. **Status: specified, not verified or certified.**


### Knowledge evidence: provenance, conflicts and revocation

**Founder-approved clarification; implementation and qualification remain open.** Reuse the [Knowledge Intelligence program](master-knowledge-intelligence-packs-program.md), existing Core retrieval and authorization, NEXUS-DG-001 decision records, and DATA-RETENTION-001. No second knowledge store, planner, UI or execution authority.

- **Trace each material claim.** Link a recommendation or target to the authorized source of record, tenant/workspace/account, source version or observation time, and the decision input it supports. Distinguish an observed fact, estimate and unknown. Store only policy-permitted metadata and references; do not persist proprietary source content or derivatives to make a rationale easier to display. Resolve links and excerpts only under the current viewer's access. Approved saves still use only the explicitly selected authorized connected destination, with independent readback and no internal fallback.
- **Make material disagreement visible.** Check freshness, scope, ownership and domain-specific source precedence. If authority cannot resolve a contradiction that affects the target or action, say what is uncertain, keep it advisory, and ask for the smallest missing evidence when needed. Do not allow model confidence or a newer timestamp alone to override the authoritative record.
- **Enforce revocation before reuse.** Recheck authority on retrieval, cached results, saved-plan reuse, display and learning eligibility. Once access is revoked, the next eligible request must not use, quote, expose or learn from the restricted evidence, even with a warm cache or queued work. Mark dependent results stale or insufficient and remeasure or replan using permitted sources. Reconcile retention and deletion across applicable caches, indexes, logs, queues, and derivatives under the existing contract; retain only authorized audit metadata, never a hidden copy.
- **All lanes share one answer.** Core enforces access, retention and provenance. Nexus explains the evidence that actually influenced a decision and withholds action or credit when evidence is inadequate. Front and Voice show or say the same authorized reason in the existing result, or communicate that it is unavailable without exposing restricted details. Integration verifies source-to-decision lineage, conflicting and stale records, revocation after a cache hit or before later plan reuse, and second-tenant isolation on a single pinned build. Use synthetic fixtures and existing registers; do not declare a production incident or change the current M1 gate sequence.

## Security engineering baseline — founder directive, December 5, 2026

**Objective:** Implement and independently test security controls informed by SOC 2 Trust Services Criteria, ISO 27001/27002, NIST CSF, OWASP ASVS and OWASP LLM guidance, with applicability mapping for PCI DSS and HIPAA. This is **engineering-first** within the existing Master Plan, not a new roadmap, a certification claim or permission to process regulated data. Formal paid attestations/certifications are deferred unless separately authorized; applicable laws and contractual safeguards are not deferred.

**Scope and required engineering evidence:**
1. **Identity and isolation:** least-privilege RBAC/ABAC, tenant/MSP-child/workspace/environment separation across API, workers, database RLS, caches, connectors, Nexus evidence/learning, Voice sessions, Front and audit records. Negative tests for cross-tenant reads/writes, stale sessions, workspace switching and privilege escalation.
2. **Agent and tool security:** untrusted prompt/tool-output boundaries, prompt-injection and exfiltration resistance, connector allowlists and scoped grants, canonical Core authorization, approval digest and argument sealing, revocation/cancellation, idempotency, replay and recovery; adversarial cross-modal browser/Voice/scheduled/agent tests.
3. **Cryptography and secrets:** inventory data flows and classification; verify TLS, encryption at rest and backups, encryption of sensitive tokens, key ownership/rotation/revocation, server-only secrets, redaction, retention/deletion and separation of production from QA credentials. Never publish secrets or decrypted values in evidence.
4. **Cloud and supply-chain security:** remove Preview/Production binding inheritance before hosted QA; verify Railway/Supabase/Vercel effective environment isolation; protected branches, least-privilege CI, dependency/SAST/secrets scanning, artifact provenance, vulnerability remediation and safe patch promotion.
5. **Operational resilience:** security telemetry and tamper-evident audit trails, monitoring/alerting, rate limits and abuse defenses, backup restore and disaster recovery, incident response, access reviews, vulnerability management and lightweight documented risk/ownership procedures.
6. **Regulated-data applicability:** determine and document actual payment-card data flow and PCI DSS scope, and whether healthcare ePHI is handled in a HIPAA covered-entity/business-associate context. Do not claim PCI/HIPAA compliance or enable regulated production workloads without applicable safeguards, agreements and review.

**Execution contract:** Reconcile with existing security findings and E01–E24/M1–M3 gates; avoid duplicating controls or displacing Core–Voice–Nexus–Front functional completion. For each control record owner, threat/risk, source SHA, actual enforcement point, positive and negative tests, hosted evidence where authorized, remediation and independent reviewer disposition. Distinguish implemented, offline tested, hosted verified and independently accepted. Prioritize genuine high-risk defects and release blockers. Maintain the existing ~70% implementation/integration versus ~30% verification balance. No production deployment, credentialed QA, managed migration, live provider writes or compliance certification is authorized by this addition.

## Governing source index
- [Integrated Master QA plan](gravitre-master-qa-tranche27-implementation-plan.md)
- [Remediation program](master-qa-remediation-program.md)
- [Authoritative historical finding register](master-qa-remediation-register.v2.json)
- [Release manifest](master-qa-00-90-release-manifest.json)
- [Workflow consolidation](master-qa-workflow-consolidation.md)
- [Autonomous business mandate](gravitre-autonomous-business-operating-intelligence-mandate.md)
- [Knowledge intelligence program](master-knowledge-intelligence-packs-program.md)
- [Platform cohesion](PLATFORM_COHESION.md)
- [Voice parity standard](voice-parity-standard.md) (also on Track A)
- [Nexus architecture](gravitre-nexus-architecture.md) and [Nexus implementation/evidence PR #632](https://github.com/cesarbohjr/gravitre-saas-backend/pull/632)
- [Existing desktop scope](../desktop/PHASE0_SCOPE.md) and [Gravitre brand specification](../brand/Gravitre_Brand_Alignment_Spec.md)
- Historical release/UX plans: preserved verbatim in the historical annexes below; no independent sequencing authority.
The linked documents retain all detailed scope; inventory their transitive references and active PR scopes before claiming full coverage. No new QA lane or historical finding denominator.

## Resume checkpoint — observed 2026-12-01 UTC
| Workstream | Last observed head | Evidence / disposition |
|---|---|---|
| Core / master | 445556788e38eed098506d2b12c6ce7125fe89fb | Dependency policy and competitive Voice mandate published. QA02/07 passed; QA12/10/06 running; QA03/04/05/01/09 queued at observation. Refresh exact current head. |
| Voice / Track A | f23c997dcd26ec022eab73ec2a1898d76deaedac | Shared objective regression [46771121826](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46771121826): 40 passed, 1 failed. Full utterance ranks opportunities_created instead of won_revenue (job 143084582374). Fix canonical metric ranking/primary objective scope, preserve ambiguity and negative controls. Speech Engine reference passed; native/experimental candidate failures remain promotion blockers. Live audio business acceptance NOT RUN. |
| Nexus / DEC-011 experiment | 8886f3fe3364decdb9abbeeeccdadaf687d71746 | [46768814544](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46768814544) job 143076587697: 4 passed, 1 failed at migration-backed ledger commit/rollback/restart test line 310 (Redis key still exists). Existing measured wake 0.218ms, erasure 10.593ms, reconnect 1.008ms; missed hint/restart passed with simulated ledger. Diagnose actual SQL-backed failure before integration. Other observed eight workflows passed. |
| Prior certified recovery baseline | 3c10d4315d22d67e39b019d267fee510cea76383 | Four real PG/Redis tests, nine workflows passed; simulated ledger limitation. [46748870054](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46748870054). |
| Nexus design | c87a7ae1bf9fbbb0668a5a2a982fad3033515888 | Published architecture, N0 inventory started; N1–N7 not fully certified. |

Branches: Track A feat/qa-master-voice-parity-gates; Track B feat/master-qa-tranche27-orchestration; DEC-011 experiment/dec011-event-wakeup (PR #627 integration pending).
Historical register: retain ECO 15, DEC 20, P27 8 = 43. Do not infer certified closure counts from this checkpoint; read and reconcile the authoritative register. Report addressed, verification-pending and certified-closed separately.

The [historical DEC-011 minimal-governance optimization acceptance contract](dec011-minimal-governance-optimization-gate.md) is retained for current evidence reconciliation. It is experimental, not a release authorization or a second scheduling authority.

### DEC-011 engineering handoff — 2026-12-02 UTC
Experiment PR #627 advanced from `8886f3fe3364decdb9abbeeeccdadaf687d71746` to `34f767466e7d8df6402bbefce4096cdc22d8b3c9` with an expected-head non-force update. Prior failed job 143076587697: 4 passed, 1 failed at committed Redis erasure. Source audit found disposable service_role lacked BYPASSRLS while actual ledger uses RLS and SECURITY INVOKER; SELECT grant alone cannot expose rows. Test-only correction models service_role, asserts role attributes, committed RPC visibility, pagination and anon/authenticated denial; original rollback, restart, tenant isolation and latency thresholds retained. No runtime or migration changes. Hosted confirmation of causal diagnosis remains pending; no local execution claimed. Exact-head [real SQL/Redis acceptance](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46781835011) and [targeted acceptance](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46781834927) in progress at observation; nine returned workflows none completed. Next: inspect exact-head logs and all workflow verdicts, repair any confirmed failure, then controlled integration with QA01/QA10; no DEC-011 closure or production authorization. Track A remains independent. Owner: Nexus/Core engineering.

### DEC-011 controlled integration — 2026-12-02 UTC
Exact experiment `34f767466e7d8df6402bbefce4096cdc22d8b3c9`: all nine hosted workflows passed. [Targeted job](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46781834927/job/143121727480): 4 passed. [Real PG/Redis job](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46781835011/job/143121727559): 5 passed, actual SQL ledger erasure 26.659 ms, postcommit wake 0.174 ms, simulated-ledger Redis erasure 10.986 ms, reconnect 1.261 ms; actual ledger rollback/restart/isolation passed. Corrected service-role visibility, cursor exclusion and unauthorized RPC rejection assertions passed. Disposable database and Redis, not deployed PostgREST HTTP or production proof. Branches diverged 8/6 commits with disjoint changed paths. Two-parent integration `293affd370ff6b8d870dc0b6540729d2fe0edeed` preserves master `b04c9b9ce1702d41dd1df6d9846e1b62054a0d3c` and tested experiment; comparisons against each parent show only the other branch's expected changes. Next gate: exact integrated-head QA01/QA10 and all applicable hosted checks; verify DEC-011 workflow dispatch/coverage and keep live/privacy/benchmark obligations open. No production merge, migration, flag or deployment. Owner: Nexus/Core engineering.

### Integrated DEC-011 acceptance and CI blockers — 2026-12-02 UTC
Core head `2ac92b580ac4a6fd88f0df8c3eb56f510e0c4b3a` extends `2cb97c12c595e4edf3a99ba0fd4a122cfdbe70a0` with two CI trigger corrections only: experiment->Core and Core->main both execute the existing DEC-011 gates. Nine of twelve hosted workflows completed successfully at observation (QA02/03/04/05/06/07/09 and both DEC-011); QA01/10/12 still running. [Real PG/Redis job](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46783221534/job/143126486286): 5 passed, actual SQL ledger erasure 27.117 ms, postcommit wake 0.213 ms, simulated-ledger erasure 11.160 ms, reconnect 1.520 ms, actual rollback/restart/isolation passed. [Targeted job](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46783221433/job/143126486623): 4 passed. Integrated runtime acceptance passed in disposable infrastructure; no production or comparative benchmark certification. Two confirmed failed subjobs: [QA01 dependency audit](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46783221496/job/143127120429) reports critical cross-spawn via eslint, GHSA-ghv9-86vm-4v8m, reported patched >=7.1.0; verify advisory and lockfile resolution before repair. [QA12 synthetic fixture contracts](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46783221685/job/143127521862) fails canonical workflow compiler source inventory guard; reconcile DEC-011 gates with existing source disposition and canonical lane ownership, preserve all assertions and avoid duplicating workflows or disabling guard. QA10 runtime-certification and persisted tenant/full worker lifecycle running. Next: finish exact-head results, remediate confirmed security and inventory failures, verify corrected integrated head including QA01/10/12 and DEC-011 coverage before DEC-012 dependency promotion. No production merge, migration, deployment or flags. Owner: Core/Nexus engineering.

### DEC-011 canonical QA03 integration and security remediation — 2026-12-02 UTC
Core PR #611 exact runtime head `4845426fbc95f8e23bf7e73438f3250b69b0d080`: 9/10 automatic hosted lanes passed at observation, QA01 comprehensive Backend (pytest) still running; no failed workflow observed. QA08/11 manual/release lanes not dispatched. Security repair `33b78a0aa6c4890fc00a2ac5993605157e529ccf` pins cross-spawn 7.1.0 across root/web package and lockfiles. [QA01 dependency audit](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46800681973/job/143186133213) passed frozen install and critical audit; web lint/typecheck/build, shared runtime, smoke and isolated MCP approval crash/restart passed. [QA03](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46800682096): targeted job 143186103128 four passed; real PostgreSQL/Redis job 143186103233 five passed, actual ledger erasure 26.530 ms, postcommit wake 0.179 ms, Redis erasure 10.789 ms, reconnect 0.853 ms, missed hint/restart and actual ledger rollback/restart/isolation passed. These are disposable infrastructure results, not production measurements. [QA10](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46800681898) passed actual isolated runtime-certification job 143188584107 and persisted tenant/full worker lifecycle job 143188585595 (54 tests plus runtime checks); production jobs skipped. [QA12](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46800682079/job/143186114195) passed compiler --check (12 lanes, 96 retained sources, 125 jobs, 99 automatic event contracts), 30 unit tests, 68 supplemental pytest and other checks. Both former standalone DEC-011 definitions removed only after seven exact generated artifact blobs were verified and atomically published; proof run 46789617227, artifact 15561006586. Experiment PR #627 closed/merged; temporary PR #628 remains open and must not be merged. Track A head `f23c997dcd26ec022eab73ec2a1898d76deaedac` unchanged. The full DEC-011 memory ownership finding remains NOT CERTIFIED; live/deployed caller evidence, privacy/rollback/owner gates and comparative Nexus benchmark remain open. DEC-012 engineering promotion remains gated by the exact-head QA01 comprehensive backend result; read-only investigation may proceed, but no dependent implementation promotion. Owner: Core/Nexus. No production merge, deployment, migration, flags or provider-write authorization.

### Independent offline acceptance checkpoint — 2026-12-02 UTC

The published runner head was `5e31504f31f00507f51552a47eb812f3b5da19fb`. This executor lacked Docker, so acceptance used that runner's suite definitions and result checks in a private Linux PID and loopback-only network namespace with disposable PostgreSQL 15.20 and Redis 7.0.15. The first Core run exposed a fixture transport restriction and a runner defect: the migration-backed DEC-011 case requires the `dec011` database. The repair provisions that database and gives the existing test PostgreSQL harness an opt-in loopback transport. Existing assertions and the default Unix socket transport remain intact. The dependency manifest records the resolved environment, including CPU-only Torch. Docker image build and an immutable dependency lock remain open.

| Workstream | Exact source and result |
|---|---|
| Core | Offline PASS on local commit `d92685cbb3dd09604a111ee7c34962b456c817d7`, tree `e50fa9316d91a8a02811c1a497f180d6da420a76`. Compiler check: 12 lanes, 96 contracts, 125 jobs. Compiler and routing: 17 + 10 passed. DEC-012 joined lineage: 14 passed. DEC-011 real SQL/Redis recovery: 5 passed. No automatic push or PR workflow was returned for the published runner head or the immediately preceding DEC-012 integration commit. Earlier Core [QA01 Backend pytest](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46800681973/job/143186133260) was cancelled, while the other nine lanes and the critical dependency audit passed on that earlier SHA. DEC-012 experiment `dcd318dcbf1201f793fb42da0f8fe5c9fbfc3b73` returned nine passing PR workflows. |
| Voice / Track A | `fdd33ffa8a0b1764bf29340ba686658efd9d811c`. Offline synthetic pipeline 6 passed. Governance 26 passed, 2 failed: the adversary never reached the approval and write-effect fences, and the strict adoption case supplied a mock in place of transcript text. Hosted push CI: Speech Engine reference passed, nine workflows failed, including the [shared objective regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46912421213), where 40 passed and the complete utterance still ranked `opportunities_created` ahead of `won_revenue`. Physical audio and live business acceptance are open. |
| Nexus | Learning evidence branch `661157bbacbe6f10e19bad4f2af660a14f90d05d` plus the identical Core fixture-only transport change on local commit `fd71b9edc14c2888fc98aa8fb4c99089b87a36c2`. Offline PASS: six real PostgreSQL learning cases and 13 provenance cases. The parent branch's hosted backend passed, but [its dependency audit](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46848149539/job/143358464193) failed on cross-spawn, already repaired on Core. The learning-utilization requirements branch `3e489a3d709c3dd3b9482183b60c6b322bc3af8d` returned six passing push workflows and lacks the versioned learning test suite. DEC-011 experiment `34f767466e7d8df6402bbefce4096cdc22d8b3c9` returned nine passing PR workflows. |

[Independent runner execution evidence](gravitre-independent-runner-evidence-20261202.json) records source trees, suite verdicts, case counts, failure details, dependency versions and output digests. The historical register retains ECO 15, DEC 20 and P27 8. All 43 entries remain below certification. The single administrative consolidation is not a remediated finding. DEC-011 and DEC-012 received bounded execution evidence. P27-02 and P27-03 retain downstream certification gates.

### Voice governance and shared objective repair — 2026-12-02 UTC

Voice branch published at `a2bb7b69a8946a06a8c34071460c70cf781e7665` using an expected-head update from `fdd33ffa8a0b1764bf29340ba686658efd9d811c`. The shared objective composer prioritizes the metric in the clause containing the relative target before considering metrics named in the surrounding analysis. The governance fixtures now run the simulated adversarial proposal through ReAct and supply transcript text to the strict provider-adoption check. Approval, provider effect, durable state and strict revision assertions executed as before.

Independent verification on the identical published source tree `4b4cc4eb7e1e77653887da552aff9f334086e00e`: 6 Voice pipeline cases, 28 governance cases and 44 shared objective and routing cases passed, with zero skips. [Voice repair evidence](gravitre-voice-acceptance-repair-20261202.json) records the test and published source identities and output digests. Broader hosted Voice lanes and physical/provider audio remain open.

### M1 acceptance scenarios and delivery ownership — 2026-12-13 UTC

**Founder decisions (#638, December 2026), recorded here as M1 scope. They are not new milestones.**
- **One engine, two scenarios.** S1 (clean run plus restart/reinstall) and S2 ("Increase sales next month") are acceptance scenarios for the same shared 11-stage decision-and-learning path. No scenario gets its own planner, broker, write authority or learning store. S2 contract: [SCENARIO](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6cf125af5a0ddc525f73cfa2d141ac33f1d3469/docs/delivery/m1-scenario-s2/SCENARIO.md), [READINESS](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6cf125af5a0ddc525f73cfa2d141ac33f1d3469/docs/delivery/m1-scenario-s2/READINESS.md).
- **Unattended autonomy is mandatory for M1.** AUTO-1 to AUTO-6 run unattended on the qualifying build: no customer prompt after objective submission, and a separate person answers the agent's own approval request. Contract and stage mapping: [M1 acceptance checklist](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6cf125af5a0ddc525f73cfa2d141ac33f1d3469/docs/delivery/M1_ACCEPTANCE_CHECKLIST.md).
- **Learning is not deferred.** Verified learning admission and later reuse (DG-001 stages 8–11) are M1 gates, not M2/M3.

**Delivery ownership.** Nexus owns M1 delivery, implementation, integration, testing and follow-through. Algo provides executive oversight. Core keeps authority over governed execution (authorization, dispatch, approvals, receipts, idempotency, recovery), Voice over interaction and media, and Front over client delivery. Independent reviewers, not the implementing lane, certify the result.

**Live backlog.** The [M1 gap ledger](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6cf125af5a0ddc525f73cfa2d141ac33f1d3469/docs/delivery/m1-gap-ledger.md) holds D01–D12, Q01–Q03, T01 and the evidence gaps, each with status, source and owner. These links are pinned to a branch commit until they land on development. Status: specified; M1 NOT CERTIFIED.

### M2 and M3 customer readiness — continuation of M1

**Founder direction, 2026-12-20 UTC.** M1 proves Gravitre's shared, governed objective-to-verified-outcome and permitted-learning engine. M2 and M3 harden and extend that same platform toward customer readiness, not demo readiness or sales targets. No M1 requirement is moved, relaxed or credited here. No separate planner, execution authority, approval system or learning store. Independent engineering can proceed in parallel where dependencies permit; a later milestone cannot substitute for M1 sign-off.

#### M2 — End-to-end functionality, durability and stability

Qualify the complete launch-scope experience on one immutable development commit and tree. A signed-in customer can connect an authorized system, state an objective via an applicable surface, review evidence-backed options, route an eligible action for approval, and see a consistent verified result across the supported surfaces. Prove safe handling of unavailable connectors, approval denial, revoked access and cross-tenant or wrong-workspace requests. Exercise worker restart, replay, disconnection, connector timeout and partial completion; require no lost committed work, unauthorized or duplicate effects, or false completion status. Retain applicable accessibility, signed desktop, Voice and physical-device gates; synthetic checks do not substitute for them. Exit requires named assertions, retained evidence and independent acceptance on the exact integrated build.

#### M3 — Scalability and operational readiness for customers

Qualify the exact release candidate for a defined initial customer load. Agree on representative tenant, session, workflow and connector mixes and numeric success criteria before testing; preserve any existing thresholds. Measure sustained and burst capacity, tail latency, error rates, queue recovery, and whether a busy tenant degrades others. Rehearse onboarding and offboarding, access isolation, billing and entitlements, consent and data lifecycle, monitoring and escalation, backup and restore, and rollback without losing audit history or repeating an external effect. Exit requires meeting the approved capacity and reliability targets, documented rollback and incident procedures with named owners, no unresolved launch blockers, and independent acceptance on the exact release candidate.

**Cross-lane ownership and release boundary.** Core owns authorization, effects, billing and recovery; Nexus owns planning, evidence and permitted learning; Front and Voice present and exercise the same authoritative state on their supported surfaces; Integration pins the build and verifies the full handoffs, failure recovery and load evidence. Algo reconciles the Master Plan, acceptance records and applicable 43 findings without changing their denominators. Follow the founder-approved qualification order above. Promotion and deployment require separate founder authorization. Required live-provider checks remain deferred until authorized deployment and must pass before opening the affected capabilities to customers. Start access within proven capacity; production learning remains separately gated. This section defines scope; M2 and M3 are not certified.


##### M3 engineering certification and post-deployment validation

**Founder decision, December 29, 2026: zero incremental testing cost.** Continue toward **M3 certified for synthetic end-to-end engineering performance and efficiency only** on `development`. This is a separate result from M3 operational qualification, release approval, or pilot readiness. Use existing evidence, local tests, or already-covered CI and environments where zero incremental cost and isolation are verified. Do not rent split hosts, buy CI minutes, make metered provider calls, repurpose Acceptance, or repeat the stopped Trial 26 page-server experiment. Keep that process off. If a faithful no-cost environment is available, run applicable qualification there without relaxing its criteria.

**Engineering exit, in order.** Pin one candidate commit and tree. M3A: demonstrate measurable gains on matched synthetic end-to-end workloads (first useful reply, approval to action, action to independently verified result, and delivery), with stage timings, latency distributions, and resource/work counts. Keep real queue and document retrieval in the exercised path. Prove applicable authorization, tenant isolation, billing, restart, restore, rollback, and notification behavior without duplicate effects or regressions. M3B: prove a supported ticket journey with faster useful output and truthful, shared progress through waiting, approval, recovery, and verification. M3C: prove joined synthetic typed and spoken journeys, including intent accuracy, interruption, reconnect, and relevant opt-in proactive guidance using shared state. Scope performance claims to the measured paths. Cross-reference the 43-finding register and resolve only findings that directly affect the in-scope M3 engineering acceptance criteria as M3 gates. The full 43-finding reconciliation remains a separate Master Plan completion and release-readiness obligation, not an additional blanket M3 certification gate (Founder clarification, December 30, 2026 local). Reuse qualifying evidence, but do not promote earlier or narrower results to exact-candidate proof; keep deferred production-only validation explicitly NOT RUN/NOT PASSED. Require independent acceptance of the pinned engineering evidence. No M1/M2 recertification.

**Deferred only where no faithful zero-cost option exists.** Record production-shaped load (including the split-host and 60-minute sustained qualification if not runnable as designed) and applicable live-service or physical-device evidence as **DEFERRED / NOT PASSED** with the unchanged criteria, owner, and run instructions. Preserve Trial 26 as **NOT CONSISTENT**. Short passes or synthetic surrogates do not satisfy those gates. Run deferred validation only after a separately approved deployment, using approved isolation, stop rules and rollback. Where a gate protects pilot entry or a capability, it must pass before that access opens; existing explicit post-launch exceptions keep their schedule. No deployment, pilot opening, or production learning is authorized by this decision.

**M3 status · 2026-12-31, independent Algo certification. M3A, M3B, M3C and integrated M3: CERTIFIED / ENGINEERING_QUALIFIED for the Founder-approved synthetic end-to-end engineering scope only**, on development candidate `c692a10e27e18f5719e097b085ae0e0ab9fb5541`, tree `af77537e5aec046b53c9d6afb15dd69d790ae7ee`. [Closeout packet](https://github.com/cesarbohjr/gravitre-saas-backend/blob/737c7886f2256cd5241f2dfe5531468db0b2c4b2/docs/delivery/m1-gap-ledger.md#closeout-packet-for-algo-the-two-remaining-m3a-gaps); [final one-time four-machine run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/53045320702). Independently examined all four hosted job logs and downloaded their four original evidence artifacts (18366340484, 18364299224, 18365603069, 18365638081), checked source identities, original criteria, 80/80 named checks, zero candidate comparison faults and recalculated the eight paired comparisons. The exact runtime is unchanged; `f6c4f16f42bb8f67ca0ff4db438ec56b4741e5f7` differs only in documentation and a workflow comment. Guarded rollback was independently accepted on runtime-equivalent `170823f6`; the corrected joined journey on runtime-equivalent `7cf369ae` passed 25/25. Previous scoped M3B/C acceptance now has its M3A prerequisite met. Historical misses and deferred operational gates remain NOT PASSED. This is not launch, live, device, capacity, production-learning or later-expansion certification.

| Item | Independent disposition | What's left |
|---|---|---|
| M3A: faster than the build M3 started from | **PASS, independently recalculated** from all four final artifacts, eight adjacent matched pairs versus `0d95fd0a`: all 18 comparisons satisfy the predeclared improvement rule. Median p95 ratio: busy page 0.191; burst approval to result shown 0.199; queued other-workspace start 0.034. Zero after-build faults; all eight before turns retained their charge faults | Baseline restricted-document retrieval differs: production-only fixtures now reflect actual app storage, so baseline search missed restricted documents. Do not infer identical retrieval quality or isolate all gains to one code change; retain tail stalls and prior misses |
| M3A: restart, restore, two servers, billing, access removal, notices | Existing scoped passes credited; candidate recovery/approval journeys and full backend/Web/static/startup green | No repetition of unchanged scopes |
| M3A: rollback | **Synthetic engineering evidence independently accepted:** [ordinary and guarded Staging rollback on `170823f6`](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/53042719323), 17/17 + 21/21, same frozen application and migrations, guarded transition to old target `20867a4b`. Tests prove that the unguarded path was unsafe; the guard refuses queue transfer if work remains, preserves audit and revoked access, protects Production's waiting work, and leaves possible sent changes for review without duplicate effects or charges | Retain release precondition: block intake, verify API/worker/scheduler shutdown before guard, use real queue, require successful guard exit, then start only the tested older server; do not allow Staging on it. No arbitrary/rolling rollback or production approval. The guard requires separate qualification for later expansion including held events |
| M3A: quiet page at most 1.50× slower beside a busy workspace | **PASS, exact frozen runtime, all four drawn machines**: 1.3333, 1.3750, 1.2692, 1.2800; sustained/burst approval-start p95 worst 131 ms versus 2 s. [Final run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/53045320702), 20/20 on each, no request errors, 313/313 completed each; queue kill/recovery, retrieval, isolation, one verified effect/receipt and billing checks passed | Longer unscored turns: 1.52–1.61×, not a gate; all four runners were Intel Xeon, no earlier-missing AMD EPYC 7763 drawn. Earlier misses remain historical. Hour-long and split-host load deferred and not passed |
| M3A: workspaces take turns | **PASS** on final candidate: 277 queued runs per machine finished through the actual queue, worker-kill recovery, at most one run of another workspace ahead, and authorized document retrieval | No new load or blanket rerun required for this pin |
| M3B: ticket journey with truthful progress | **Scoped evidence accepted:** [corrected joined job](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/53031017940/job/164207176246), 25/25 including one verified effect, receipt and charge, accurate wait states, no repeat and consistent Voice/Chat/Web; other 14 recovery jobs passed | No additional M3B rerun absent material runtime change; M3A dependency met |
| M3B: faster than a named M3A build, same machine and load | Scoped matched evidence accepted for Goal/document useful output: 4.4–4.9 s to 0.08–0.10 s for Goal status; 4.3–4.4 s to 2.1–2.2 s complete Goal/document answer; no claim of simple-question or approved-work gain | Current candidate has slower tails on some turns; proposed unapproved latency limits are not gates |
| M3C: typed/spoken journeys, interruption, reconnect, proactive updates | **Scoped evidence accepted:** [browser Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/53025585481), five jobs green, explicit spoken/typed environment retrieval and approval negatives in the corrected joined job, shared inbox/suppression and reconnect assertions | Preserve documented limitations; final M3A dependency met |
| M3C: recorded clean/noisy speech, pauses, slow connection | Scoped synthetic evidence accepted; unclear confirmations fail closed, including typed fallback; matched approvals, effects, receipts, charges and audit | Spoken punctuation handling remains a usability issue, not authorization to relax confirmation |
| M3C: first meaningful audio, p50 at most 500 ms | **NOT RUN / NOT PASSED for real devices/providers.** Current simulated client after final words: 359 ms alone, 576 ms busy; typed Voice 439/839 ms; simulated interruption p95 79 ms | Real devices/providers after deployment, original criteria unchanged. Do not set new synthetic limits or represent these numbers as live microphone-to-speaker latency |
| 43 findings: engineering | 38 of 43 recorded complete on earlier evidence; no strict closures claimed | Separate Master Plan closeout; only direct M3 engineering defects block this milestone |
| 43 findings: closed | None | Released build, rollback and Cesar's approval, for each |
| Hour-long load, split hosts, real devices, production speech recognition and live providers, human accessibility checks | **DEFERRED / NOT PASSED** | After deployment, on the approved schedule |

**Independent closeout decision (Algo):** (1) final four-machine run closes the last exact-candidate synthetic load gap: YES; (2) M3A accepted on `c692a10e27e18f5719e097b085ae0e0ab9fb5541`: YES; (3) integrated M3 certified for this exact build and synthetic engineering scope only: YES. All machine-level criteria passed individually without averaging; all eight paired comparisons meet the approved minimum and all 18 measured comparison rows improved under the rule. No repeated scored run. Retain the guarded rollback operational prerequisites, production-shaped capacity and actual device/provider/human checks for the approved post-deployment schedule; no pilot access, production changes, live customer data or additional testing cost authorized. M1/M2 retain their original certification pins. The full 43-finding reconciliation, cross-platform audit beyond the M3 tested scope, incumbent-depth parity and expansion continue separately. Resume the existing post-M3 dependency order, including the Founder-approved bare “Yes,” punctuation compatibility change with explicit negative tests (not longer or ambiguous confirmations), then shared Core/Nexus capability proof, cross-domain expansion, the flagship business assessment, Front/Voice/Integration and packaging. No new architecture, branches, production activation or duplicate work.

**Next, after M3:** Nexus wiring and capability qualification, then *Analyze my business*, then the cross-platform packages.

##### M3A — Architecture, infrastructure and end-to-end speed

**Founder direction, 2026-12-29 UTC. CERTIFIED for the scoped synthetic M3 pin as of 2026-12-31; live/operational gates remain open.** Make the shared engine measurably faster before optimizing the experience presented to users. Map the actual request path and ownership across Front, Voice, Nexus, Core and Integration: input, routing and evidence, planning, approval, admission and queues, database, connector action, verification, and result delivery. For each stage record its owner, authoritative data or state, dependencies, and time spent processing versus waiting. Reuse the existing runtime and taxonomy; fix incorrect wiring, duplicate work, serial operations that are genuinely independent, redundant reads, blocking I/O, resource contention and uneven queue service. Prioritize measured bottlenecks, not architectural churn or speculative model changes.

On approved synthetic fixtures, compare the same workload, inputs, dependencies and settings before and after under idle, sustained and burst load. Time request to first useful text or audio, complete response and plan readiness; separate human approval wait; time approval to first action, action to independently verified result, and delivery to the user. Report sample counts, p50/p95/p99 where supported, errors, retries, resource and usage costs, and quiet-versus-busy workspace behavior. Break down queue, database, model, connector and Voice stages; distinguish synthetic audio from acoustic measurement. Keep approved load and latency limits unchanged; label unapproved speed proposals separately. Short diagnostics do not replace the approved 60-minute workload. Close M3A only with passing applicable gates on one pinned development commit/tree, demonstrated improvement in targeted end-to-end paths, and no regression in accuracy, tenant isolation, authorization, approval, billing, restart, recovery, or single-write/receipt behavior. Preserve the parent M3 operational gates.

**Performance engineering execution requirements (Founder direction, 2026-12-30 local).** Extend the existing implementation, not a parallel architecture. First reconcile what is already implemented and proven. Use the current four-machine artifacts and stage profiles to close the remaining measured isolation gap without loosening the 1.50× per-machine limit or the 2-second approval-start p95. Verify bounded workspace-aware admission and fair queue scheduling, independent interactive and background capacity within the existing infrastructure, bounded connector concurrency, and backpressure without starving eligible work. Profile the actual database query plans, connection acquisition/reuse and API/worker wait times; remove only measured redundant queries, blocking work and unnecessary serialization. Establish per-stage latency budgets from the current exact-build baseline (p50/p95/p99 where supported) for Front, routing, retrieval, models, queues, database, connectors, verification and delivery; track throughput, correctness and resource use together. Make timeouts and retry ownership explicit, bound retries with backoff/jitter, and reconcile uncertain writes instead of reissuing them. Maintain fresh authorization and exactly-once observable effects. Reuse proved mechanisms and matched evidence; demonstrate improvements on the affected path and no regressions under concurrent activity. No new paid infrastructure or repeated diagnostic series; production-shaped capacity checks retain their approved deferred disposition.

**One notification system across devices.** Extend the existing authoritative event and notification path rather than creating per-client stores, rules, or competing sources of truth. Feed it with verified Core results and receipts, approval or action-required states, operational alerts for their responsible owners, and eligible proactive Gravitre/Nexus signals. Apply recipient authorization, workspace scope, user preferences, materiality, freshness, and deduplication centrally. Use one stable event identity and consistent read/dismiss state across browser/web app, Desktop, supported mobile/native apps, and supported in-car surfaces. Do not imply that submitted or awaiting verification means complete. A toast, bell entry, push, or spoken notice is a presentation of the same eligible event, not a separate notification decision. The bell or activity history retains relevant results; interrupt with a toast, push, or speech only when appropriate to urgency, preferences, and device safety. M3A owns event delivery and sync; M3B and M3C reuse it for visual and conversational presentation.

On one pinned development build, exercise a real queued run handled by the separate worker and a relevant proactive signal. Show that an eligible recipient receives one durable, accurate notification record, that a second device sees the same result and read/dismiss state, and that retries, device switches, backgrounding, and reconnect do not lose, duplicate, or prematurely announce a result. Include pending verification, revoked or wrong-workspace access, stale and irrelevant signals, disabled delivery, and role-scoped operational alerts. Reuse the current notification bell, toast, and delivery components where possible. Keep actual push, inbox, and device/in-car delivery separate where physical hardware or live services are required; do not treat browser or simulated delivery as acceptance for another platform. No new live delivery or device gate is authorized by this scope change.

##### M3B — User-facing responsiveness and truthful progress

**Founder direction, 2026-12-29 UTC. CERTIFIED for the scoped synthetic M3 pin as of 2026-12-31; later expansion requires its own qualification.** Build on the qualified M3A baseline. Start with one supported ticket journey from question through evidence, review, approval, action and verified result. Use the same Core-backed run state across Web, Chat and Voice. Apply measured techniques such as direct status and receipt lookups, fewer model round trips, reusable stable context, bounded parallel evidence retrieval, and streaming first useful text or audio. Reuse the proven path across supported surfaces rather than adding parallel planners or approval paths.

**Intelligent routing and safe context reuse (Founder direction, 2026-12-30 local).** Audit and reuse the current direct read paths, shared router and model selection; send routine authorized status, receipt and factual requests through deterministic code when the answer is already known. Use appropriately sized models only where reasoning is needed, escalating on uncertainty or complexity rather than automatically. Combine redundant model round trips, keep stable instructions and tool definitions cache-friendly when supported, and use bounded parallel independent evidence retrieval. Reuse source-scoped context only with applicable workspace, actor, permission, source/version and freshness checks; invalidate on access, source or relevant state changes. Never cache away live approval, billing, revocation, or verified-result checks. Measure actual model calls, input/output/cache-hit counts where supported, first useful response, completion time, source accuracy and intent/action parity across matched simple and evidence-rich requests. Preserve the shared engine and existing passed tests; use the least necessary change, not a new planner or model provider. Keep the synthetic qualification and zero-cost constraints.

Expose accurate progress and what the user can do next: queued, gathering evidence, awaiting approval, executing, sent but not verified, waiting on a provider, verified, or unable to finish. Derive messages from authorized state and actual dependencies; do not invent progress percentages or estimates, imply verification prematurely, or resend a committed write when readback is delayed. Present appropriate next steps, keep controls visible and accessible, and reconcile wording with the hands-on guide. Compare first useful output, full completion, correctness and progress accuracy against M3A with the same inputs and load; prove reconnect, cancellation, revocation, throttled verification and no duplicate effects where applicable. Retain all applicable physical-device and deferred human gates on their agreed schedules. M1 and M2 engineering certification remain scoped to their existing pins. Neither subsection authorizes promotion, deployment, pilot access, live data, paid calls, or production learning.

##### M3C — Conversational latency, turn-taking and proactive business guidance

**Founder direction, 2026-12-29 UTC. CERTIFIED for the scoped synthetic M3 pin as of 2026-12-31; live/device gates remain open.** Extend M3A's measured shared-engine speed and M3B's responsive, truthful experience to joined conversation. Reuse the [Voice parity standard](voice-parity-standard.md), V0–V7, the existing PCM/WebRTC and recovery harnesses, and applicable M1/M2 evidence on its original pins. First inventory what each existing test actually proves and add only missing assertions or measurements. Do not duplicate routing, planning, approval, execution, recommendation, or learning systems. Voice/Front owns input, turn-taking, delivery and playback; Nexus owns ranked, evidence-grounded suggestions and plan reasoning; Core owns current permissions, approvals, verified effects and receipts; Integration owns matched exact-build evidence.

**Prove the full conversation.** On one pinned development candidate, replay matched recorded speech and typed fixtures through the existing Voice/Front, Nexus and Core path. Cover speech to accurate final text, speech to useful text or audio, typed prompt to useful audio or text, and interruption through actual buffer stop in the test client. Time speech-end detection, transcript stability, routing/evidence/plan, first useful output, synthesis, buffering/playback, and approved action to independently verified result separately. Report sample counts, median and tail latency where supported, cold/warm and alone/loaded results, and quality alongside speed. Test pauses, corrections, negation, names and record IDs, noisy input, overlapping speech, network delay, cancellation, reconnect, revoked access, and stale audio suppression. Check that typed and spoken equivalent requests produce the same governed objective, approval and receipt. Interim transcripts may prepare eligible read-only work but never authorize or execute a write. Preserve the existing 500 ms p50 end-of-speech to first meaningful audible response, 5 s p50 plan-only, and 300 ms p95 audible-interruption targets under their original conditions. Synthetic results may prove software improvements, not physical microphone/speaker or live-provider acceptance; keep separate authorized device and post-deployment checks open.

**Overlap safe processing, not authorization (Founder direction, 2026-12-30 local).** On the current Voice transport and shared Nexus/Core path, prepare authorized, cancelable read-only retrieval as speech intent stabilizes; discard superseded preparation when corrections or interruption change the request. Stream the earliest complete meaningful and grounded phrase through existing synthesis and playback rather than buffering an entire answer when unnecessary. Measure endpointing, transcript stability, retrieval/model, synthesis/first audio, client buffer and cancellation separately; tune warm connection reuse and buffering where proven useful. Contrast the lightweight status response fixture with the evidence-rich Voice path, respecting the fixed delays and boundaries of synthetic providers. Verify no stale spoken output, premature execution, cross-tenant leakage, inaccurate transcript or loss of continuity on correction, reconnect or typed handoff. Maintain the original timing targets and separately deferred physical/live acceptance. Do not change the voice provider or standard voice speculatively.

**Proactive speech when the user opens Voice.** With user-controlled proactive speech enabled, offer a brief, ranked set of timely business updates or next questions without making the user ask first. Reuse authorized Core facts, verified actions/results, and Nexus recommendations, forecasts or eligible feedback. Do not invent a second Voice recommendation engine or enable production learning. Respect workspace, user permissions, preferences, consent, freshness, and playback privacy before retrieval and again before speaking. Prefer one salient observation and a few relevant choices; let the user interrupt, dismiss, mute, ask “why?”, or switch topics. Use neutral opening language if spoken details would be inappropriate or there is no material, reliable signal. Scope this to a user-opened, authenticated conversation; no unsolicited calls, out-of-session messages, or external actions.

**Gravitre's standard voice.** Provide one recognizable ElevenLabs default with natural phrasing, clear numbers and names, and restrained expression appropriate to a business coworker. Let users preview eligible alternatives, persist their preference, and reset to the default without changing conversation context, permissions, or execution behavior. Preserve the existing default: Talia, who took Sarah's place when the provider retired Sarah on 2026-12-31 (saved choices keep the name `sarah`), on ElevenLabs Flash v2.5 (`eleven_flash_v2_5`), with eligible agent voice profiles taking precedence. Reuse the existing per-agent voice library, preview and preference flow; verify select, persist, reset and playback across supported surfaces, and close only confirmed personal Voice preference gaps. Eleven v4 Turbo (`eleven_v4_turbo`) is an optional comparison candidate, not a migration requirement; do not replace the existing standard without evidence and founder approval. Validate streaming and interruption compatibility with the existing Voice transport; the vendor's warm synthesis latency is not Gravitre's end-to-end latency. Compare the same business briefing, figures, names, warnings and interruptions; choose and pin the final supported model, voice ID and settings only after authorized listening and matched reliability/latency evidence. Keep real-provider calls and production changes separately approval-gated.

**Voice uses the same notification record.** M3C consumes [M3A's shared notification system](#m3a--architecture-infrastructure-and-end-to-end-speed) for eligible verified results, approval reminders, operational alerts appropriate to the recipient, and proactive business signals. Voice does not create a second feed or rerank alerts independently. Before speaking on Web, Desktop, mobile, or a supported in-car surface, check the current recipient permissions, preferences, relevance, and privacy. Use concise, safe spoken delivery in the car; keep details available in the shared bell or history when appropriate. Preserve the same event identity, delivery history, and read/dismiss state when switching devices or reconnecting. Confirm that a dismissed update is not spoken again, a pending result is not announced as verified, and speech, bell, toast, and push refer to the same event rather than creating duplicate records. Synthetic cross-device proof does not replace required physical or provider delivery checks.

**Assistant-like engagement.** Carry a natural two-way conversation rather than reading a dashboard or forcing a menu. Lead with what changed and why it matters; offer a useful next question or one focused clarification when needed. Remember which finding or option the user chose within the authorized conversation, handle corrections and topic shifts without starting over, and deepen the answer on request with its source, time window and uncertainty. Let the user move between speech and typing without losing the authorized context or pending approval. Test that an interruption stops stale playback, a revised intent supersedes uncommitted work safely, and dismissing a suggestion does not cause it to be repeated on reconnect. Do not infer approval from a partial, ambiguous or superseded utterance.

**Example.** When verified CRM evidence shows sales below a comparable period or the applicable target, make the metric and comparison explicit: “Sales are down against this point last month. Want to see which deals moved, review upcoming renewals, or look at what you could do next?” Mention actual figures only if verified and appropriate to speak. Separate recorded facts from forecasts, hypotheses and advice; do not claim a cause or promise a result without evidence. If the user chooses a follow-up, route it through the existing objective and approval path. The spoken suggestion itself never approves or starts a consequential action.

**Acceptance.** Reuse existing fixtures for one measured sales decline and add a stable/no-signal control, stale or contradictory evidence, forecasts that must be labeled, wrong-workspace and revoked access, disabled/private speech, repeated opening and dismissals, and spoken/typed continuation into a governed action. Verify relevance, numerical accuracy, source explainability, timely first useful suggestion without blocking the user's turn, no repeated or unauthorized spoken disclosure, and no unapproved effects. Compare matched before/after runs and fix the largest demonstrated bottleneck. Keep the M3A/M3B and parent M3 gates, synthetic-versus-live boundaries, and existing release sequencing unchanged. This adds scope only; no deployment, live data, paid tests, or production acceptance is authorized.

##### Cross-platform audit — coverage, end-to-end behavior and usability

**Founder direction, 2026-12-29 UTC. OPEN / NOT PASSED.** Reuse Gravitre's existing Playwright suite, synthetic fixtures, QA inventory and remediation records. Keep one audit across M3A–C, not another test stack or a parallel tracker. Compare the Master Plan's intended behavior, the actual interface and what an uncoached user expects. Report three independent results: **coverage**, **functional correctness**, and **usability**. A green browser test does not by itself prove a feature is understandable.

**Inventory the real platform.** Reconcile the Master Plan and linked contracts with shipped routes/navigation, supported clients, role and permission states, feature flags, and existing tests. Cover onboarding and in-product guidance; Chat and prompts; Goals, Plays and workflow creation/run/history; workflow canvas; agent creation/configuration; Marketplace; connectors; source files, storage and data retrieval; Intelligence; approvals, results and shared notifications. Include transitions between these areas and supported Web/browser, Desktop, mobile, Voice and in-car surfaces. Record intended, present, hidden/flagged, unavailable and deferred states explicitly. Flag a new or changed surface without a test or documented exception; never silently omit it from coverage.

**Two passes on the same pinned development build.** Use deterministic Playwright or the appropriate existing client harness with synthetic data to assert what is shown, what actually runs, persisted outcomes, approval and permission boundaries, and what evidence or receipt comes back. Separately, have an authorized AI browser evaluator attempt business goals without a walkthrough from novice, regular operator and technical-admin perspectives, using appropriate actual roles. Capture what it expects before acting, obviousness of controls and visual guidance, wrong turns, stalls, screenshots, and whether it can explain the result and next step. Compare those observations to the intended behavior. Do not use AI judgment as the sole pass criterion or buy external evaluation without approval. Validate high-impact usability findings with humans and keep required accessibility, signed Desktop, push, real-device Voice and in-car checks separate.

**Intelligence and feedback.** Verify that a user can tell what an insight means, its source and time window, what is verified versus forecast or advisory, why a recommendation changed, and how to give or correct feedback. Test new source evidence, an unverified forecast, feedback that was only recorded, and an eligible synthetic later-decision change with traceable outcome evidence. Label disabled or unproven learning honestly; no production learning is enabled by this audit.

**Evidence and rollout.** Start with one existing Goal-to-verified-result journey and one Intelligence journey; expand from the full inventory, not by creating a new product path. Run deterministic checks in development CI, with broader usability reviews on materially changed journeys and release candidates. For each finding retain exact build, role, surface, expected/observed behavior, evidence and owner. Route by cause: architecture/runtime or sourcing, Front state, or design/guidance; avoid duplicate fixes and use actual screenshots for redesign. Reconcile with existing 43-finding criteria and reuse valid evidence without claiming closure. This scope addition changes no release approval, production or paid-call boundary, or existing M3 gates.

### M1 independent runner dependency lock — 2026-12-02 UTC

The accepted runner candidate pins its Linux amd64 Python base by digest and one SHA-256-verified distribution per Python package. A clean installation of 224 distributions passed `pip check`. The runner checks the source archive's requirement files against the lock inputs and records the lock hash with its evidence. The input guard accepted matching requirements and rejected missing inputs before image build. Debian package resolution still varies across builds. Docker image build and container execution remain open.

[Locked environment acceptance evidence](gravitre-runner-lock-evidence-20261202.json) records independent passes on the separate committed Core, Voice and Nexus source trees with the same locked dependencies. Core compiler `--check` found 12 lanes, 96 sources and 125 jobs. Core passed 27 compiler and routing unit tests, 14 joined lineage cases and 5 real recovery cases. Voice passed 6 pipeline and 28 governance cases. Nexus passed 6 PostgreSQL learning and 13 provenance cases. The runs used private loopback-only namespaces and disposable PostgreSQL and Redis.

No hosted push or PR run was returned for the current Core checkpoint or repaired Voice head at observation. The independent comprehensive Core backend attempt exposed a loopback fixture incompatibility. A focused reproduction confirmed `test_atomic_approval_revocation_and_replay` hardcodes a Unix socket on restart even when the shared fixture is configured for TCP. Other comprehensive pytest failures require triage. No comprehensive QA01 pass, common-baseline pass or M1 certification is recorded.

### Core shared PostgreSQL transport repair — 2026-12-02 UTC

PR #611's independent QA path exposed fixtures that bypassed the selected PostgreSQL connection host. Shared test clients now use the fixture host across audit, governance, persistence and worker tests. PostgreSQL restart reuses the original listener settings and data directory. The default remains Unix sockets and the offline executor uses loopback TCP.

The [transport evidence](gravitre-qa01-loopback-evidence-20261202.json) identifies the tested tree and locked local environment. The compiler check and 27 unit cases passed, along with 14 joined lineage and five DEC-011 recovery cases. All 48 real PostgREST v16.6 cases across DEC-008, DEC-011 and ECO-013 passed without skips. The qa01-regressions selection recorded 12 passed, 0 failed, 0 errors and 0 skipped. The qa01-subprocess-fixed selection recorded 2 passed, 0 failed, 0 errors and 0 skipped. The broader selection reproduced a timezone-sensitive assertion in the terminal retry test. The fixture's PostgreSQL timezone displayed midnight UTC as the previous local date. A follow-up change compares the exact stored instant and passed on rerun. Two process-recovery cases exposed stale socket attributes in child-process fixtures. That wiring now passes the fixture host through to the existing client. Comprehensive hosted QA01 and exact-head hosted Voice coverage remain open.

A merge preview of PR #610 against the Core candidate found three retired workflow files with modify/delete conflicts and source conflicts in app startup and Agent tests. Preserve canonical workflow ownership when reconciling that branch. The Nexus learning source preview was conflict-free. Acceptance on a common source tree remains pending.

### Core, Voice and Nexus gate readback — 2026-12-02 UTC

- Core PR #611 at `ef87e7f5105081f0223e8778e3a9497e702a377b` passed [QA05](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46936136500) and [QA12](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46936136718). The latter includes the actual guards and disposable PostgreSQL job. The canonical compiler check and 27 compiler/routing unit cases also passed locally. [QA01 run 46932772157](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46932772157) was for older source `5e31504f31f00507f51552a47eb812f3b5da19fb` and its comprehensive backend job was cancelled. Comprehensive QA01 on the current Core tree remains open.
- Voice PR #610 at `4840a1acba94e4eb81099fc013af4fb8e733f8b7` passed [Voice Identity](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46934932995), [shared objective and governed regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46934933012), and [Speech Engine reference](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46934933001). Native browser dependencies installed and the reference reached screening, which [failed the 300 ms interruption bound](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46934932997). Onset and receiver candidate screening and adaptive comparison also failed. Voice advanced to `bc4ac0cb0bd76f85065beeb78384f8340627d806` with a correction to overlap alignment in the offline-only stretch prototype. Its unmodified eight-case pitch test passed locally at 44.1 and 48 kHz. Native and browser acceptance remain open.
- Nexus learning head `661157bbacbe6f10e19bad4f2af660a14f90d05d` reconciled with Core in a conflict-free local preview, source tree `0273f51a95ff9954499a2624f1646171af763378`. The canonical workflow compiler check, dependency-input hash checks and Python syntax check passed on that preview. Database learning tests still require execution on the combined tree.

### Common preview QA01 dependency isolation — 2026-12-02 UTC

- Track B `94a2e561bc2d804f14de95e74c6457fbc17ad8d7` passed all ten automatic PR workflows, including [comprehensive QA01](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46942733105). This is Track B evidence, not common-tree parity. DEC-011 experiment `34f767466e7d8df6402bbefce4096cdc22d8b3c9` passed all nine observed PR workflows, including [real PostgreSQL/Redis acceptance](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46781835011). Neither establishes production certification.
- Track A `2620ca770b0636db3f4c12cf9ff23129fd99e0e0`: four push workflows passed (identity, shared objective, Speech Engine contracts, experimental time-scale rejection), six failed (adaptive duplex browser guard and native reference, transport, sender, receiver and onset suites). [Identity](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46950858252) and [duplex](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46950858551) evidence remains source-specific.
- Common preview `e7fb48a28f1f22c689c6b08707ee821bb2667fae`: [QA12 passed](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46968586744); [QA01 stopped during collection](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46968586713/job/143779703670) on missing `aiortc` and `elevenlabs`; [QA06 adaptive promotion failed](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46968587486/job/143784956981): adaptive startup P95 458.9 ms versus fixed 378.9 ms. Do not promote adaptive or weaken thresholds.
- Published common preview `fd035f953f4609b08f0c84d2b770dd73c47e8ec1` with a non-force expected-head check. QA01 now runs both mandatory Voice SDK tests in a disposable, pinned Voice reference environment, excluding only those modules from general pytest collection. Canonical source, rendered lane and regression updated. Exact rendered shell step passed both tests with no skips and passed `pip check` locally; compiler parity (100 sources, 132 jobs, 12 lanes), 18 compiler tests and 11 router tests passed. No runtime requirements or gates changed. [QA01](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46980243920), [QA06](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46980244125) and [QA12](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46980243942) are in progress at observation.
- Next (Core/Voice CI owners): verify the two isolated tests, full backend pytest and the independent acceptance run from the same preview SHA. Track the adaptive promotion and native/physical/provider gates separately. All 43 records still lack certified closure; one administrative consolidation is not remediation. M1 stays open; no M2/M3 certification, production merge, deployment, or provider writes.

### Voice native interruption diagnostics — 2026-12-03 UTC

At Voice #610 head `2620ca770b0636db3f4c12cf9ff23129fd99e0e0`, four of ten push workflows passed. The [native reference job](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46950858382/job/143711339108) exceeded the 300 ms synthetic interruption bound in all 20 trials. The [adaptive comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46950858551/job/143725213708) removed measured audio gaps but regressed startup p95 to 450.9 ms versus 378.9 ms fixed. These are distinct blockers. Keep both thresholds and do not promote either candidate.

Voice #610 advanced to `7f2c793d28858cce6fce90dc6b9c1c2b0818ca3b` with a test-only change. The native browser failure report now separates browser residual from estimated trigger-to-marker, producer cancellation, transport interruption and next-output timing, with clock uncertainty. A missing or invalid residual now fails explicitly. Node syntax and eight focused timing/screening assertions passed locally. The [exact-head hosted reference](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47052724185) and [adaptive comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47052724176) were pending at publication. Read the new stage timings and artifact before changing runtime behavior. Preserve Core authority, shared outcome lineage and the existing production transport configuration. Physical audio, live provider, integrated acceptance and candidate promotion remain open. Owner: Voice engineering.

### Voice stale-audio localization — 2026-12-03 UTC

At Voice #610 source `7f2c793d28858cce6fce90dc6b9c1c2b0818ca3b`, the [native reference artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47052724185/artifacts/15694175353) shows 2–4 old-tone dequeues after transport interruption per trial (last 14–39 ms after interruption). Browser old-tone measurements persisted an estimated 165–191 ms after the last old-tone dequeue. This estimate spans encoding, transport, decoding and browser rendering. It is not packet-level attribution or physical speaker proof. In the [sender paired control](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47052724183/artifacts/15692709531), clearing the queue still left all 20 candidate trials above 300 ms (315–379 ms), so sender cleanup alone is insufficient.

The [receiver paired candidate](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47052724205/artifacts/15694011016) cut stale browser audio to 16 ms p95 versus 336 ms control, but failed non-regression (next reply gap p95 21.3 ms versus 5.3 ms, onset p95 362.7 ms versus 357.3 ms). The synthetic gate uses fixture tone recognition and must not be applied to production speech. Preserve the production voice path. Candidate Voice commit `d6f00a16d287202e51919af537de24c2d3c01ce2` adds bounded sender/receiver evidence to the existing [propagation diagnostic](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47055572956) without changing gates. Syntax and seven local assertions passed. [Unchanged native gate rerun](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47055572915) pending at observation. Next: use authoritative generation identity at the receiver, prove late-old rejection and intact next-reply audio, add false-interrupt controls, and rerun the unrelaxed browser and physical gates. Adaptive buffering remains separately blocked. Owner: Voice engineering.

### Voice transport comparison and promotion protocol — 2026-12-03 UTC

Owner: Voice #610. Compare native WebRTC audio against the actual Gravitre reply-ID-aware PCM path on the same source, browser/device, seeded link profiles and scripted workloads. Pin Deepgram, ElevenLabs and Pipecat versions/settings, providers, inputs, audio fixture and fixed buffering for the primary round. Measure from the same user interruption trigger to last stale output, and run clean and degraded network profiles, genuine and false interruptions, delayed cancelled media/control, reconnect, next-reply onset and continuity, and governed tool flows. Record version/flags, exact source, sample counts, raw evidence and p50/p95/p99. A synthetic stage isolates mechanics but cannot substitute for matched live-provider, real device and tool-governance acceptance. Only test a different transport plus orchestration as a separately labeled combination with the same fixtures and gates. No incumbent exemption and no adaptive-buffering promotion by association.

Preliminary, unmatched evidence: [native propagation](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47055572956/artifacts/15694557815) had 20/20 above 300 ms (336–379 ms even including the sender-clear arm). [Experimental ordered data-channel PCM fixture](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47052724205/artifacts/15694011016) had zero measured stale tail in 20 fenced trials and rejected injected late old PCM, but next-reply onset was 70 ms versus 60 ms for its own unfenced control, failing that experiment's non-regression rule. Different commits, trigger placement and workloads mean the figures are not a head-to-head result, and the experimental fixture is not the full Gravitre PCM path. Voice commit `b022c42cf130d07c4a0e558e1a0c4281a160b608` adds an in-order browser regression for stale interruption control and old media after the next reply is accepted, on both PCM player implementations. Hosted verification remains pending at publication.

Promotion requires the unchanged 300 ms interruption gate, zero cancelled-reply resurrection, preserved initial audio and continuity of the next reply, no false cut, and passing real-device, degraded-network and governed-tool evidence. Maintain Core approval, cancellation and outcome authority. Only a winner may migrate behind a default-off selection flag, with the previous certified path preserved for rollback and a rehearsed switchback. No production activation or certification follows from this checkpoint.

## Next eligible engineering work

Core engineering owns comprehensive QA01 on the current candidate and the locked Docker image build. Voice engineering owns PR #610 hosted coverage and physical/provider audio acceptance. Reconcile the Voice differences through the existing Core owners and verify one common Voice/Core/Nexus baseline after its required checks pass. Continue from the upstream dependency order and retain all 43 finding records and certification criteria. Nexus #632 can proceed with the read-only historical capability and adapter inventory while integrated evidence remains open. Front can inventory existing browser, desktop and mobile work, prior UX evidence and the current brand baseline without changing product behavior. The new gates and Front scope are planning commitments, not completed engineering or a change to any historical verdict.

### Existing-track consolidation checkpoint — 2026-12-03 (roadmap alignment, not certification)

**No new PR, roadmap, delivery track, runtime authority, or launch milestone is authorized by this checkpoint.** The existing Gravitre Master Plan remains the sole scheduling authority; use existing Core #611, Voice #610, Nexus #632 and Front ownership. Issue #633 is an evidence cross-reference, not an alternate roadmap. This checkpoint incorporates previously identified work into the *existing* dependency order.

| Existing owner / scope | Consolidated outstanding work | Evidence and current limit |
|---|---|---|
| Core #611 — release identity and operations (P27-01) | Keep web/API/worker exact source identity, environment isolation, negative mismatch and rehearsed rollback within existing Core release gate | Synthetic regression `backend/tests/master_qa/test_p2701_release_identity_contract.py` committed `65696b7c`; does not prove deployed revision or rollback |
| Core #611 + Front — routing/hosting (ECO-008, DEC-013) | Retain canonical public app/API routing, private backend and Voice proxy behavior; independently verify Vercel/Railway deployed routes and tenant/environment boundaries | `apps/web/lib/production-topology.audit.test.ts` committed `4aa78f83`; source-level only |
| Core #611 — durable outcomes (DEC-019) | Preserve single terminal write authority, mirror consistency, atomic acknowledgements, retries and independent durable readback | `backend/tests/master_qa/test_dec019_terminal_writer_mirror_contract.py` committed `51bc1cbc`; unit boundary only |
| Core #611 — architecture ownership (ECO-006) | Reuse existing source inventory and prove runtime dispatch authority, no shadow owners, with negative tests | Existing QA04 bounded inventory evidence; no runtime certification |
| Voice #610 — turn finalization (DEC-010) | Preserve opt-in stability test on Voice branch, prove yes…wait and false-cut behavior, matched native WebRTC/PCM and unchanged 300ms p95 interruption gate | `test_final_turn_stability.py` exists on Voice; physical/provider and integrated acceptance pending |
| Nexus #632 — event/outcome coordination and Decision Genome | Preserve N0–N7, outcome attribution, authorized durable events and later learning improvement; coordinate with Core without parallel writers or speculative broker | Branch evidence is separate, not certified on common SHA |
| Front — existing web and desktop | Integrate existing brand-preserving web and Tauri desktop, verify cross-track journeys and package desktop before launch; native mobile remains postlaunch | Browser QA is partial; packaged desktop and integrated proof pending |

**Integration dependency and conflict review:** latest Core checkpoint `51bc1cbc` requires exact-head CI case evidence before acceptance. Existing PR changed-path overlap: Core/Voice 11 files (including `backend/app/main.py`, `backend/app/config.py`, `canvas_write_gate.py`, CI and Voice standard); Core/Nexus 1 test file; Voice/Nexus 0. Overlap is not automatically a merge conflict. Resolve semantic ownership and acceptance contracts **within the existing track PRs**, then validate a common integrated source baseline only when the prerequisite gates pass. Do not create another PR or competing plan to perform consolidation.

**Evidence rule:** `IMPLEMENTED`, `CI PENDING`, `TARGETED PASS`, `INTEGRATED PASS` and `CERTIFIED` are distinct. No green result on an earlier SHA certifies later commits. All 43 historical findings remain separately governed by the existing machine-readable register and exact-commit downstream/live evidence. Preserve every original requirement, including E01–E24, 12 QA lanes, 26 models, seven intelligence capabilities, Nexus eight capabilities, Voice parity and Front scope; this checkpoint does not replace their individual crosswalks.

### Founder handoff reconciliation — 2026-12-04 (existing requirement crosswalk)
Use this cross-reference to preserve provenance and explicit exceptions, not to replace the underlying inventories or infer implementation. For any incomplete row, retain the existing owner, source, acceptance criterion and evidence status; do not create a separate roadmap, PR or QA lane.

| Existing scope | Source, owner and evidence disposition |
| --- | --- |
| 15 ECO, 20 DEC, 8 P27 (43 unique findings) | [Per-finding register](master-qa-remediation-register.v2.json) and [remediation program](master-qa-remediation-program.md) govern original IDs, owners, test and closure evidence. Preserve ECO-001 obligations under the administrative ECO-002 consolidation. Keep ECO-006 runtime ownership, ECO-008/DEC-013 deployed topology, P27-01 independent release identity/rollback and DEC-019 terminal/mirror proof open; targeted source tests are not deployed acceptance. DEC-010 exists in Voice #610; shared-baseline and acoustic proof remain open. |
| Seven original intelligence capabilities and 26 model entries | [Original seven-capability scope and consumer bindings](phase2-seven-intelligences-20261020.md) plus [consumer follow-up](phase2-router-coordination-20261021.md); contextual, sentiment, causal, temporal, relational, adaptive, predictive. All 26 named entries are enumerated in [Core's executable catalog](../../backend/app/ml/model_catalog.py) and guarded by [Phase 1 inventory tests](../../backend/tests/ml/test_phase1_lifecycle_evidence.py); 14 TRAINED, 11 PLANNED, 1 DISABLED are catalog metadata only. [Source inventory contract](model-surface-inventory-20261020.md): Core owns capability/model routing, Nexus owns NEXUS-LEARN-001 consumer/decision ablation and outcome attribution with actual positive/negative coverage. Integrated per-entry readiness, effective consent, decision influence and measured outcomes remain NOT VERIFIED; catalog inclusion is not active use. |
| E01–E24 individual journeys and original four-modality contract | [Tranche 27 original scope](gravitre-master-qa-tranche27-implementation-plan.md) retains both obligations. **SOURCE NOT LOCATED** for the exact canonical definitions and acceptance criteria of every journey and the original modality inventory in the checked roadmap/source paths. Core owns E01–E24 under existing integrated QA/M1, with Voice/Front/Nexus consumers; Core/Voice own the modality acceptance contract with Front delivery. Preserve the full denominator; recover the approved source and evidence before claiming coverage, and do not substitute similar tests. No scope exception requested. |
| Twelve operational CI responsibilities versus seven functional QA categories | [Workflow consolidation and migration inventory](master-qa-workflow-consolidation.md) preserves trigger, safety, artifact, permission and required-check obligations; [PR605 canonical QA00/10/20/30/40/50/90](pr605-automated-quality-acceptance-program.md) is the separate functional taxonomy. Existing QA/operations owners retain each obligation until matching exact-SHA replacement evidence and branch protection are verified; a reduced file count or denied visibility is not closure. Earlier selective PR evidence remains reference-only pending reconciliation, not an instruction to merge old branches. |
| Voice V0–V7; Nexus N0–N7/eight capabilities, Decision Genome; FRONT-001–007 | Preserve [Voice parity](voice-parity-standard.md), [Nexus architecture](gravitre-nexus-architecture.md), [platform cohesion](PLATFORM_COHESION.md), [desktop scope](../desktop/PHASE0_SCOPE.md) and the track-specific gates above. The seven original intelligences are not Nexus's eight coordination capabilities. Follow existing owners #610/#632 and Core #611; final cross-track M1/physical/provider/desktop/learning evidence remains NOT VERIFIED. |
| Eight business domains, twelve marketplace packs and commercial/release obligations | Preserve the [original domain contracts](gravitre-autonomous-business-operating-intelligence-mandate.md), [marketplace program and staged/held scope](master-knowledge-intelligence-packs-program.md), plus historic releases in the annexes for identity/security, durable governance, metering/billing/ROI, MSP switching/delegation, federation, connector/OAuth/external MCP, and model economics. Core/Front/Nexus retain applicable owner lanes; existing commercial owners retain pilot, audited revenue, pricing, prospecting, fundraising and partnerships. No inferred current MRR or approved raise; prove pack installation, authorized invocation, independent outcomes, provenance and ROI separately. |

**Bounded exact-commit evidence:** [Hosted Chromium journey](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47276682153) on source `39f8b053fb1b5ba7e2c2178f870121c9c5e78674` passed the two exact [archived](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47276682153/artifacts/15814315892) JUnit cases with no skips. Synthetic microphone PCM drove two read-backs and one approval on one connection; Core recorded one independently verified scoped write, Front rendered the same run, Nexus rejected it as unmeasured. This is targeted DEC-012 / NEXUS-LEARN-001 denial and Front evidence, **not** E01–E24 coverage, live audio latency, positive learning, or one release-wide acceptance baseline.

**Knowledge-transfer disposition:** Founder precedence above is binding. Original E01–E24 and original modality definitions remain source exceptions, and historical item-by-item acceptance mappings remain incomplete; keep knowledge-transfer completion open. First recover those original definitions in the existing Core/Voice QA mapping, while independently eligible exact-head regressions and conflict review continue under their existing owners. Do not substitute an approximate inventory or report coverage from a green workflow alone.

## Status vocabulary
NOT STARTED / IMPLEMENTED / CI PENDING / CI FAILED / TARGETED PASS / INTEGRATED PASS / LIVE NOT RUN / CERTIFIED. A documentation commit is not runtime certification; a synthetic test does not establish live results. No production promotion until all applicable gates pass and owner approval is recorded.


## Document consolidation and supersession

The Gravitre Master Plan is the only active execution plan. Detailed linked technical requirements, architecture specifications, machine-readable registers and CI evidence remain binding inputs, not independent scheduling authorities. Historical annexes below preserve original content without granting authority to historical instructions, status labels, release approval, branch targets or priority order. All unresolved requirements must be mapped into Voice/Core/Nexus/Front and the dependency graph before marking them satisfied. PRs and the phased module document provide implementation detail and evidence. They do not substitute for this plan or set a parallel dependency order. Old approvals do not authorize new production changes. The annexes intentionally preserve original wording and historical relative links; resolve relative references from each original source path and pinned source commit. For safe compatibility, old master-plan paths remain as clearly labeled redirect stubs until all repository and CI references are audited; original text is retained here and in Git history. Do not delete machine-readable registers, CI contracts, architecture specifications or unique evidence. Future retirement requires complete reference census, exact content preservation, regression proof and expected-head update.

### Consolidated legacy scope mapping (not certification)

| Legacy scope | Destination / priority |
|---|---|
| Release security, auth, credential scope, MSP delegation and tenant isolation | Core foundations before dependent execution |
| Approval binding, idempotency, queues, lifecycle, recovery, billing and usage | Core/Nexus durable execution before rollout |
| Chat/voice/context/ML/revocation | Voice/Core shared authority, privacy and measured quality |
| Webhooks, Freshservice, metering, ROI, model catalog and routing economics | Core/Nexus governed integration and measured optimization |
| External MCP, API keys, OAuth, marketplace and distribution | Core security and execution prerequisites before distribution |
| I1/I2 intelligence, A1/A2 activity, navigation, CES 2.0, UX/UI 3.0 Plus | Core/Nexus retain shared runtime and evidence. Front owns customer-facing integration, prior design decisions and authenticated experience evidence. |
| Historical migrations, flags, deployment alignment and acceptance receipts | Evidence only; refresh live state and do not reapply historical migrations |

## Historical annexes — retired master-plan content (verbatim)

These are preserved source records, not current engineering instructions. No historical status is automatically promoted to current PASS. The full dependency reconciliation remains outstanding.

### Historical annex 1: docs/delivery/MASTER_EXECUTION_PLAN_STATUS.md

Original blob: `5cb0a3b7e0485c2f2538ab20d70f2e7dc1a73d47`; source commit: `41b8b883fe7f8aed2ac1c18b2aa340fd013950a2` ([original source](https://github.com/cesarbohjr/gravitre-saas-backend/blob/41b8b883fe7f8aed2ac1c18b2aa340fd013950a2/docs/delivery/MASTER_EXECUTION_PLAN_STATUS.md)).

<!-- BEGIN RETIRED SOURCE 1 -->
# Master execution plan — cross-reference (2026-10-14, reconciled)

**Authoritative per-item matrix (implementation vs production acceptance):** [`MASTER_PLAN_COMPLETION_MATRIX.md`](./MASTER_PLAN_COMPLETION_MATRIX.md)

**Authoritative code:** `origin/main` @ `ce9c53b36`.  
**Merged implementation train:** PRs **#401–#421** (21 branches); **#422** adds migration `20261013081000` (same merge window as #421).

Legend: **COMPLETE** · **PARTIAL** · **NOT RUN** · **NOT STARTED** · **BLOCKED**

---

## 1. Baseline

| Item | Status | Evidence |
|------|--------|----------|
| Repo / PR heads match published locals | COMPLETE | All `claude/*` release tips are ancestors of `main` |
| Production Supabase migrations | COMPLETE (operator) | Through **`20261013080000`** applied; **`20261013081000`** applied (see below) |
| Web deploy | PARTIAL | Operator report: Vercel prod **`4a4397bb0`**; Cloud Agent HTML fetch shows `dpl_9P2FDxLiSMf9uV8ZvZAhy3zUwxWw` @ gravitre.app (2026-10-14) — confirm SHA in Vercel dashboard |
| Backend deploy commit | **VERIFIED (this session)** | `GET https://api.gravitre.app/health` and Railway host → **`git_sha=b642dd156`** @ `2026-10-14T05:25:02Z` |
| Pair alignment (web SHA = backend SHA = main) | **PARTIAL / mismatch risk** | Backend **`b642dd156`** (#427 automate) is **ahead of** reported web **`4a4397b`** (#423 illustrations). Reconcile before acceptance sign-off. |
| Railway flag effective values | PARTIAL | `/health` exposes unified-turn flags only; `DOMAIN_EVENT_RELAY_ENABLED` not in JSON — needs Railway dashboard or `railway_safety_vars` audit job |
| Vercel `SUPABASE_SERVICE_ROLE_KEY` presence-only | BLOCKED | Operator presence check |
| Post-merge production traffic | NOT RUN | Operator: last workflow run / model call **~14:09 UTC**, merge train **~17:54 UTC** — no proof new backend paths exercised in prod |

### Migration `20261013081000` (not in original six-pack)

**Source:** PR **#422** — *Make connector_action_availability read-only for org members* (`claude/project-thread-nokq9w`, merged 2026-10-13T17:54:53Z).

**Purpose:** Drop member **write** policies on `connector_action_availability`; members **SELECT** only. Prevents tampering with planner availability snapshots. File header notes it mirrors SQL already recorded in prod `schema_migrations`.

**Related migrations on main:** `20261013070000` (event trigger types), `20261013080000` (model_calls `run_id` / `turn_id` columns).

---

## 2. Release 1

| Item | Status | Evidence |
|------|--------|----------|
| **A. Publish** | COMPLETE (code) | Six fixes + four follow-ups **#401–#411**; merged in one batch (~2 min), not emergency-first with pause |
| **B. Scope review** | COMPLETE (code) | Pre-merge review / tests |
| **C. Migrations** | COMPLETE (prod) | `005000`–`060000` numeric order + operator postchecks; retrieval backfill counted; relay **off** |
| **C. Deploy** | PARTIAL | Web deployed; backend **`b642dd156`** verified via `/health` |
| **D. Production acceptance** | **NOT RUN** (app-level) | DB-only: member membership INSERT/UPDATE refused. Missing: anonymous `/api/sessions`, role changes, MCP stdio, retrieval +6m, watcher, regression |
| **E1–E5 follow-ups** | COMPLETE (code) | #402, #408–#410 + route audit / grants |
| **E. Vercel key** | BLOCKED | Operator |
| **E. Incident review** | NOT STARTED | — |
| **Product: member agent tool authority** | OPEN | Decision required |

**Release 1 gate:** **OPEN** (acceptance evidence missing).

Automated anonymous smoke: `scripts/verify-release1-production-smoke.py` → `docs/delivery/release1-production-smoke.json` (**PASS** for anon slice @ prod `b642dd156`, 2026-10-14).

---

## 3. Release 2

| Item | Status | PR / notes |
|------|--------|------------|
| Admin approvals bound to exact args, once, audited | COMPLETE (code) | #413 |
| Equivalent external sends same policy class | COMPLETE (code) | #412 |
| One policy check at provider boundary | **PARTIAL** | #414 **shadow** — logs, does not deny |
| No duplicate writes after 5xx | COMPLETE (code) | #415 |
| Background read-back updates chat | COMPLETE (code) | #416 |
| Stale run recovery | PARTIAL | #421 merged, feature **off**; ~19 stuck runs remain |
| Workflow approval bound to reviewed definition | **COMPLETE (code)** | Branch `cursor/full-release-implementation-6b92`: `workflow_approval_scope.py`, canvas gate |
| Stable logical action id + provider idempotency keys | **COMPLETE (code)** | `logical_action_id`, `write_invoke_idempotency` + migration `20261014100000`, `Idempotency-Key` on catalog HTTP |
| Unified lifecycle envelope + durable voice effects | **PARTIAL** | `lifecycle_envelope.py` persisted on task state; voice durable effects unchanged |
| Read-back by prioritized customer use | **PARTIAL** | Existing `write_success_verification` catalog; no new prioritization layer |
| Relay handler readiness + backlog dry run | **PARTIAL** | Handlers registered; `scripts/domain-event-relay-backlog-report.py` (read-only); relay **off**; prod backlog dry-run **NOT RUN** |
| Release 2 acceptance | NOT RUN | — |

---

## 4. Parallel track (conversation / intelligence / memory)

**NOT STARTED** — turn tracing + shared context artifact, P50/P95 latency, Railway LIVE/ranking flags proof, connector lineage enablement, two legacy external memories disposition, document lineage, resurfacing routes (snapshot, glossary, embeddings, tier0, voice prompt, summaries, history).

---

## 5. Release 3

| Item | Status | PR / notes |
|------|--------|------------|
| Signed webhooks, replay dedupe | COMPLETE (code) | #418 |
| SF/Segment/PagerDuty trigger constraints | COMPLETE | #418 + migration **070000** applied |
| HubSpot signature (full URI) | COMPLETE (code) | #417 — **real test delivery NOT RUN** |
| Encrypted signing secrets | COMPLETE (code) | 0 plaintext at seal time (operator) |
| Dedicated automation identity | PARTIAL | Runs credited to configuring admin |
| Freshservice → run → approval → read-back | COMPLETE (code) | #419 — **E2E BLOCKED** (no prod Freshservice connector) |
| Queue long work off inbound HTTP | **COMPLETE (code)** | `event_trigger_use_workflow_queue` + `try_enqueue_workflow_run` |
| Config UI, rotation, test-delivery status | **PARTIAL** | Workflow webhook config API + tests; Freshservice triggers panel; HubSpot test delivery **NOT RUN** |
| Assistant usage per turn | COMPLETE (code) | #411 — billing backfill is operator decision |
| Per-run time and cost | COMPLETE (code) | #420 + **080000** applied |
| model_calls `turn_id` populated | **COMPLETE (code)** | `bind_turn_attribution` on chat streaming path (branch) |
| Metering reconciliation, ROI caps, PSA baselines | NOT STARTED | — |
| Release 3 acceptance | NOT RUN | — |

---

## 6. Release 7 — model routing / economics

**NOT STARTED** (budget caps, adaptive routing gate, packaging from measured economics). Catalog/tier unit tests exist only.

---

## 7. Release 4 — MSP / external MCP

**PARTIAL — Option A decided; MSP partner program CODE COMPLETE, NOT APPLIED** (2026-10-19). MSPs pay Gravitre wholesale per client workspace and rebill clients. Code: `/api/msp/program` (enroll, create/link client, client-owner approval with full or health-only access, detach, rebilling list + CSV), one wholesale Stripe subscription per MSP with per-tier quantities, webhook status mirroring to clients, Settings › Clients, "Billed through" billing view, white label inheritance, pricing `#msp`, public docs. Migration `20261019120000_msp_partner_program.sql` **not applied** (needs approval); wholesale Stripe Prices **not created**; authenticated production acceptance **NOT RUN**. Parent link still grants no access; `MSP_PARENT_ORG_ENABLED` stays `false`. The parent RLS path (`20261014110000`) remains **withdrawn**. External MCP API **NOT STARTED**. See `docs/design/RELEASE_4_MSP_CLIENT_MODEL_OPTIONS.md`.

---

## 8. What blocks “plan complete”

1. **Deploy pair + Release 1 acceptance** — confirm Vercel SHA vs backend **`b642dd156`**, then run full matrix with test orgs (`docs/delivery/release1-production-acceptance.md`). Requires `SUPABASE_*` + mint script or human SSO.
2. **Operator decisions** — Vercel key presence, incident review, agent tool authority, billing missed turns, stuck-run cleanup (#421), write-authority enforce flip.
3. **Release 3 fixtures** — Freshservice connector + HubSpot test delivery.
4. **Remaining engineering (order)** — parallel intelligence track → Release 3 metering/ROI → HubSpot/Freshservice prod acceptance → Release 4 product (switcher, external MCP) → Release 7 routing. **Code train on branch `cursor/full-release-implementation-6b92`** covers approval scope, idempotency, lifecycle envelope, event queue, turn_id, MSP scaffold.

**Do not enable `DOMAIN_EVENT_RELAY_ENABLED` until handler idempotency and backlog dry run are approved.**
<!-- END RETIRED SOURCE 1 -->


### Historical annex 2: docs/delivery/MASTER_PLAN_CLOSEOUT_2026-10-15.md

Original blob: `b5039aeb1ee6271fd1d3b397ac1274306a0a4f57`; source commit: `41b8b883fe7f8aed2ac1c18b2aa340fd013950a2` ([original source](https://github.com/cesarbohjr/gravitre-saas-backend/blob/41b8b883fe7f8aed2ac1c18b2aa340fd013950a2/docs/delivery/MASTER_PLAN_CLOSEOUT_2026-10-15.md)).

<!-- BEGIN RETIRED SOURCE 2 -->
# Master-plan engineering closeout

The user authorized completion of the existing plan on 2026-10-15. Continue
implementation on draft #431 without asking which track to implement next.
Keep production evidence separate from code/test completion. Existing release
instructions still govern exact migration approval and production activation.

## Production schema checkpoint — 2026-10-16 UTC

The owner explicitly instructed running the six pending migrations. All six are
applied. The [apply receipt](./supabase-migrations-applied-2026-10-16.json) maps
original review versions to Supabase-assigned versions; SQL bytes are unchanged.
Never reapply the original filenames or repair/delete the new remote history.
Flag activation and application acceptance remain separate, uncompleted steps.
No account links, idempotency entries, allowance records or historical charges
were created by this schema release. All nine new RPCs are backend-only.

## Current evidence

At `7ad397d`, CI run 38817159040 passed 11,006 backend tests (7 unrelated skips),
web tests/lint/typecheck/build, text/voice parity, integration smoke, PostgreSQL
idempotency and billing gates, and Redis recovery. Billing Playwright skipped.
The historical `20250220000006` reset failure remains a release blocker;
do not edit applied history or silently disable its CI gate.

## Execution order and remaining deliverables

| Order | Existing platform capability to extend | Engineering closeout | Acceptance still required |
|---|---|---|---|
| 1 | Billing/model_calls/usage scheduler | Durable recovery with immutable per-call evidence, bounded retries and allowance consistency; closed-period handling and historical audit | New PG gates, staging, ledger/Stripe reconciliation |
| 2 | Shared write governance/lifecycle | Dynamic resolved-argument review across chat/voice/MCP; durable verification and stale-run proof | Provider commit/timeout and late UI/voice/ROI proof |
| 3 | Source lifecycle/intelligence | Complete document/memory/snapshot revocation and consent lineage; correlated context spans and latency report | Source delete/disconnect through every recall path; P50/P95 evidence |
| 4 | Existing service-desk outcomes | PSA baseline/time-entry coverage, per-run actual cost, measured versus estimated ROI | Freshservice and HubSpot live fixtures, baseline comparison |
| 5 | Existing org membership | Explicit MSP grants and client switching across credentials/runs/approvals/audit | Real-DB cross-client denials and authenticated UI |
| 6 | Existing workflow runner | Scoped hashed API credentials, external MCP over the governed runner, OAuth lifecycle | Revocation/rotation/scope tests and external client proof |
| 7 | Model catalog/router/guardrails | Quality evaluation harness, atomic budget reservations, routing eligibility | Measured workflow quality/cost/latency and concurrency |
| 8 | Release verification | Reconcile migration history, prepare exact flag/migration rollout and rollback package | Release 1 authenticated matrix, production deployment alignment, vendor reviews |

## Durable recovery draft

Migration `20261015232327` adds billing evidence/retry columns to `model_calls`,
a service-only period allowance contract, and RPCs that reuse the existing
atomic ledger functions. Client writes to `model_calls` are revoked so tenant
admins cannot forge billable evidence. Inspect direct client writers in staging
before applying that change; existing backend writes keep service-role access.

When the recovery flag is enabled, the streamed chat/voice context reads the
plan before dispatch and persists the included allowance and computed credits
with each billable model call. Local response-cache hits and embeddings billed
by the RAG path do not receive assistant recovery evidence. Missing schema or
cross-org attribution never falls back to untagged recovery evidence.

The usage scheduler settles at most 100 calls per tick using row locks with
SKIP LOCKED, the same allowance advisory lock, and atomic usage/overage writes.
Calls must be at least ten minutes old and within the current UTC month. Failed
calls back off for up to eight attempts; errors retain SQLSTATE only. Legacy
untagged calls, poison rows after the retry limit, and closed billing months
require an explicit reconciliation report; the sweep never guesses charges.

Rollout order: reviewed migrations `20261015032117` then `20261015222156` then
`20261015232327`; schema-compatible app; `USAGE_ATOMIC_ENABLED=true`, then
`ASSISTANT_BILLING_ATOMIC_ENABLED=true`, finally
`ASSISTANT_BILLING_RECOVERY_ENABLED=true` after staging acceptance. All remain
off in production here. A mid-period allowance change blocks settlement;
proration/credit adjustments need a defined business rule and reconciliation.

## Completion rule

No row is shipped solely because its code is merged or CI passes. Close each
row against its user-facing consumers and cited production acceptance. Keep
engineering work moving while named credential/vendor/product decisions remain
in the final operator package.
<!-- END RETIRED SOURCE 2 -->


### Historical annex 3: docs/delivery/MASTER_PLAN_COMPLETION_MATRIX.md

Original blob: `88bacdc606cef7caa526b1ce881af4779200f761`; source commit: `41b8b883fe7f8aed2ac1c18b2aa340fd013950a2` ([original source](https://github.com/cesarbohjr/gravitre-saas-backend/blob/41b8b883fe7f8aed2ac1c18b2aa340fd013950a2/docs/delivery/MASTER_PLAN_COMPLETION_MATRIX.md)).

<!-- BEGIN RETIRED SOURCE 3 -->
# Master plan completion matrix (authoritative)

**Branch / draft:** [`cursor/full-release-implementation-6b92`](https://github.com/cesarbohjr/gravitre-saas-backend/pull/429)  
**Cohesion rules:** [`PLATFORM_COHESION.md`](./PLATFORM_COHESION.md) · **Split plan:** [`PR429_DEPENDENT_SPLIT.md`](./PR429_DEPENDENT_SPLIT.md)  
**Current implementation:** `codex/master-plan-completion-20261014` (based on #429 at `7fd10c4a`); see [Codex implementation evidence](./CODEX_IMPLEMENTATION_2026-10-14.md). Earlier row statuses below require reconciliation against that increment.

**2026-10-16 resolved MCP approvals (draft):** the existing shared approval
queue now reviews the exact persisted MCP arguments and dispatches through the
existing single-use consume path. Tool schema/name, server endpoint/transport and
credential version are bound to consent; changes require fresh review. An approved
but unconsumed proposal can resume; a consumed proposal cannot be sent twice.
Agent permission is revalidated. MCP write acceptance never claims independent
verification. Local focused tests pass; real-DB race and production acceptance
remain open. Dynamic workflow argument pause/review/resume is still open.
The model-evaluation warning-log defect is corrected locally; full CI must rerun.

**Railway configuration setup (2026-10-16 UTC):** nine previously absent
production backend variables are now explicitly set, with deployments skipped.
New feature activation is pinned off, write authority is `shadow`, and queue
fail-closed is `true`. Names were verified after the write; OAuth redacts value
readback. Existing flags were not overwritten. Running deployment remains
`b642dd156`; saved values apply on the next deployment. This does not activate
the new release. See [configuration receipt](./railway-production-flags-2026-10-16.json).

**Production migration update (2026-10-16 UTC):** all six approved migrations
are applied and schema/role grants verified in `smyeexlrqdpymwjmgzqu`. Supabase
assigned versions `20261016032007`, `032018`, `032029`, `032039`, `032048`, and
`032109` (same date prefix). Repository files are renamed to those exact versions
without SQL changes; DB test paths follow them. Earlier pending-migration labels
below are historical and superseded by this update. No activation flags were
changed and no historical billing recovery was run. This is schema acceptance,
not full application acceptance. See [apply receipt](./supabase-migrations-applied-2026-10-16.json).
Current CI at `eacb3d57` passed all dedicated PG/Redis and focused gates, but the
full backend finished **11,066 passed, 7 skipped, 1 failure**: missing warning
logging in the model evaluation harness. Clean reset still fails at the older
`20250220000006` function return-type change. Both release gates remain open.

**Current closeout evidence (2026-10-15):** #431 at `7ad397d` passed full backend
CI (**11,006 passed, 7 skipped**), web lint/typecheck/build/tests, shared text/voice,
integration smoke, required PostgreSQL billing/idempotency gates and Redis gates
in [38817159040](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/38817159040).
Billing Playwright was skipped. Migration validation passed; the clean reset
remains blocked at historical `20250220000006`. Earlier red CI entries below
are historical evidence, superseded by this run, not current blockers.

**Latest full regression:** #431 at `312fe812` passed CI run 38824440821 with
**11,027 backend tests passed, 7 skipped**, web tests/lint/typecheck/build,
shared text/voice and integration smoke. Dedicated recovery (6 PG + 11 context/
scheduler tests) and company source revocation (15 focused tests) passed.
Billing Playwright remains skipped; production acceptance remains open.

**Segment regression integrity:** invalid identify/group user/group IDs are
refused before HTTP dispatch. Ten synthetic tests passed with `_request` mocked
and invalid requests asserting no call. The broad local connector run was
stopped after automatic approval review blocked an unverified Segment request;
no broad-suite PASS is claimed. Full CI remains required.

**2026-10-16 focused acceptance:** 178 local tests passed across credential
scope/disconnect, memory lineage/liveness, approval projection/fingerprints and
run authority. The writer inventory decreases by exactly four removed untagged
fallback sites; its exact-count guard is retained. Production schema read-only
checks show none of the six repository migrations dated October 14 onward
recorded, no new ledger tables or recovery columns, and existing run/turn IDs.
See [evidence](./platform-integrity-closeout-2026-10-16.json). Full CI remains pending.

**2026-10-16 run-authority revalidation:** the shared catalog invoke spine
revalidates declared run authority against an org-scoped, live approved run with
at least one required approval. A missing/rejected run or mismatched reference
cannot bypass scope validation; the loaded row is reused for argument checks.
Unit and invoke-spine tests added; CI pending. Human/policy/compensation authority
semantics are unchanged. No schema or runtime flag changes.

**2026-10-16 lineage integrity correction:** tagged agent/workspace/temporal
memories and entity observations no longer retry failed writes with their source
columns removed. External agent-memory creation also requires valid lineage
before embedding when the flag is on, matching workspace promotion; user-direct
memories keep their existing behavior. This preserves future disconnect/revocation filtering when
`MEMORY_SOURCE_LINEAGE_ENABLED` is enabled. Untagged legacy writes retain their
existing compatibility behavior. Missing-schema and commit/timeout tests enforce
one tagged attempt and no untagged fallback. No migration or flag change; focused
and full CI acceptance pending. Document lineage and legacy classification remain
open and are not claimed closed by this correction.

**2026-10-16 approval loader correction:** the canonical run loader now selects
`definition_snapshot`, which canvas/ReAct/tool invocation use to verify the
reviewed definition digest. Projection-aware ReAct tests exercise the real loader:
reviewed arguments reach the registry once; changed arguments or definitions
never reach it; a foreign-org run is not returned. No schema or flag change.
CI run 38841395865 at `004d0118` passed the PG gates and 54 credential-focused
tests, but failed one old disconnect mock lacking the new required `org_id`.
The mock now asserts tenant scope explicitly; the full suite still needs rerun.

**Next draft increment:** durable assistant recovery snapshots credits and
allowance on `model_calls`; the existing usage scheduler invokes a bounded,
replica-safe recovery RPC. Migration `20261015232327` and default-off
`ASSISTANT_BILLING_RECOVERY_ENABLED` are not applied/activated. Its required
PostgreSQL gate passed in CI run 38823949550 at `8038f11b`; full regression
acceptance is separate. A changed period allowance blocks settlement for review; old calls,
closed-month recovery, historical overage and plan-change economics remain open.
See [closeout queue](./MASTER_PLAN_CLOSEOUT_2026-10-15.md).

**2026-10-15 draft extension:** atomic assistant usage + overage RPC migration
`20261015032117` and default-off `ASSISTANT_BILLING_ATOMIC_ENABLED`; real-Postgres
acceptance passed in CI [38678073767](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/38678073767), not applied. All other usage sources still
use the legacy nontransactional path. A crash-gap report exists, but automated
recovery (manual bounded command only), historical backfill, plan changes within a period and production
acceptance remain open. Do not count this as fully reconciled billing.

`20261015222156` and default-off `USAGE_ATOMIC_ENABLED` extend the transaction
lock to other app writers. The mixed-source Postgres gate, historical overage
audit and production acceptance remain open. The generic flag must be enabled
before assistant-specific atomic billing, after both migrations pass staging.

The bounded recovery command on #431 now compares assistant usage rows with
measured calls, refuses mismatched or truncated preflight windows, and flags
zero-token charges. Workflow ROI reads paginate, and mark costs, counts and
wait time unknown when coverage is incomplete. CI [38678073767](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/38678073767)
had **10,994 backend passes, 7 skips and one row-cap boundary failure**;
that boundary fix is on #431 pending a complete rerun. None of this is
production acceptance. The old `20250220000006` migration still blocks a
clean `supabase db reset` replay; the new SQL passed migration validation and
its dedicated disposable-Postgres test.

**Last updated:** 2026-10-14 (CI fixes pushed `8d990d685`; prior evidence `617c0a10d`)  
**Legend — implementation:** `NOT STARTED` · `PARTIAL` · `CODE COMPLETE` · `MERGED` · `DEPLOYED`  
**Legend — acceptance:** `NOT RUN` · `PARTIAL` · `PASS` (evidence-linked only)

Columns: **Impl** · **PR / commit** · **Tests executed** · **Migrations** · **Config / flags** · **Production acceptance** · **Blocker**

**Latest draft evidence:** [#431](https://github.com/cesarbohjr/gravitre-saas-backend/pull/431) at `f7585d8a`. CI [38600879096](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/38600879096) passed web tests, typecheck/build, 9 real-Postgres claim tests and 9 real-Redis queue tests; full backend had **83 failures, 10,886 passes, 7 skips**. Scenario fake-PostgREST revision handling and approval test fixtures caused most new failures and are corrected in the next draft increment pending CI. The [migration replay run 38600880008](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/38600880008) passed validation but clean `supabase db reset` failed at the older `20250220000006` migration attempting to change a function's return type via CREATE OR REPLACE. Production acceptance and migration application remain open.

---

## 1. Release 1 — security and authenticated acceptance

| Item | Impl | PR / commit | Tests executed | Migrations | Config | Prod acceptance | Blocker |
|------|------|-------------|----------------|------------|--------|-----------------|---------|
| Anonymous `/api/sessions` no org without auth | CODE COMPLETE | #429 `eb4b16c93` | Vitest `sessions-route-auth`, `require-authenticated-org` (CI `pnpm test` **NOT RUN** locally) | — | — | NOT RUN | Merge + gravitre.app matrix |
| Sanitized session errors (no DB leak) | CODE COMPLETE | `eb4b16c93` | Same | — | — | NOT RUN | — |
| Member / non-member / admin org gate | CODE COMPLETE | `requireAuthenticatedOrg` | Vitest (above) | — | — | NOT RUN | — |
| Role change / MCP stdio / retrieval +6m / watcher | PARTIAL (main) | #401–#411 merged | Various unit; full matrix NOT RUN | Through `20261013081000` applied | Relay off | NOT RUN | `release1-production-acceptance.md` + creds |
| Vercel `SUPABASE_SERVICE_ROLE_KEY` presence | NOT STARTED | — | — | — | — | NOT RUN | Operator |
| Deploy pair (web SHA = backend SHA) | PARTIAL | main vs #427 backend | `/health` `b642dd156` | — | — | PARTIAL | Vercel SHA reconcile |
| Canonical connector-secret tenant scope | CODE COMPLETE (draft) | Required org_id for single/bulk secret, OAuth and masking helpers; 126 app callsites updated | Syntax + scope inventory passed; focused tenant/mixed-bulk tests pending CI | None | Mandatory scoping, no flag | NOT RUN | Full vendor regression and authenticated connector proof |

**Release 1 gate:** OPEN — authenticated prod matrix not evidence-linked.

---

## 2. Release 2 — approvals, binding, idempotency, queue, lifecycle, durability

| Item | Impl | PR / commit | Tests executed | Migrations | Config | Prod acceptance | Blocker |
|------|------|-------------|----------------|------------|--------|-----------------|---------|
| Workflow approval digest + missing scope | CODE COMPLETE | #429 | `test_workflow_approval_scope_audit.py` (local PASS via gates script) | — | — | NOT RUN | Merge |
| Action-specific argument sealing | CODE COMPLETE | `eb4b16c93` | `test_write_approval_fingerprints.py` | — | — | NOT RUN | Dynamic chat/voice still OPEN |
| Claim token + stale finalize fence | CODE COMPLETE | `eb4b16c93` | PG `test_write_invoke_idempotency_pg.py` (CI gate; local skip) | `20261014100000` + `100001` grants | `WRITE_INVOKE_IDEMPOTENCY_ENABLED=false` | NOT RUN | Migration not applied prod |
| Expired lease → uncertain / reconcile | CODE COMPLETE | `eb4b16c93` | PG tests | Same | Same | NOT RUN | — |
| Redis queue ownership / ack / recovery | CODE COMPLETE (single Redis) | Codex branch | Real Redis: atomic movement, process kill, stale owner, competing consumers, poisoned job | — | Queue off; queued writes require idempotency enabled | NOT RUN | Staging rollout; legacy processing reconciliation; Redis Cluster not supported |
| Lifecycle envelope backend | CODE COMPLETE | `617c0a10d` | `test_lifecycle_envelope.py` | — | — | NOT RUN | — |
| Lifecycle consumers (web) | CODE COMPLETE | Codex branch | Full web suite 1,735 passed; typecheck/build pass | — | — | NOT RUN | Authenticated UI and late verification proof |
| Write authority enforce (not shadow) | PARTIAL (main) | #414 shadow | — | — | — | NOT RUN | Product flip |
| Stale run recovery (#421) | PARTIAL | main, flag off | — | — | — | NOT RUN | ~19 stuck runs disposition |

**Release 2 gate:** OPEN — PG/Redis CI green + prod trace after merge/apply.

---

## 3. Chat / voice quality, latency, context, sentiment, ML, revocation

| Item | Impl | PR / commit | Tests executed | Migrations | Config | Prod acceptance | Blocker |
|------|------|-------------|----------------|------------|--------|-----------------|---------|
| Turn tracing + shared context artifact | PARTIAL | Existing cognitive trace/critical-path audits + #431 model-call correlation; no separate context artifact | Existing trace tests; context manifest still open | — | — | PARTIAL | Root-to-provider spans and context coverage |
| P50/P95 latency proof | PARTIAL | Existing baseline reporter; read-only 30-day production aggregate in latency-production-baseline-2026-10-15.json | 1,059 text / 364 voice correlated turns | — | No flags changed | PARTIAL | Compose timing only; browser/first-audio and same-revision SLO proof open |
| Connector lineage enablement | NOT STARTED | — | — | — | — | NOT RUN | — |
| Memory / document lineage / resurfacing | PARTIAL | Existing recall liveness; draft company snapshot fingerprint/liveness recheck | New snapshot revoke/edit/retire tests pending CI | Existing lineage migration | MEMORY_SOURCE_LINEAGE_ENABLED unchanged | NOT RUN | Document lineage, historical summaries, other cache paths; STA-312 / Memory Option B |
| Source revocation complete | PARTIAL | main | Partial unit | — | — | NOT RUN | Audit paths |

---

## 4. Release 3 — webhooks, Freshservice, usage, metering, ROI

| Item | Impl | PR / commit | Tests executed | Migrations | Config | Prod acceptance | Blocker |
|------|------|-------------|----------------|------------|--------|-----------------|---------|
| Signed webhooks + replay dedupe | MERGED (main) | #418 | Unit | `070000` applied | — | NOT RUN | — |
| HubSpot signature + test delivery | CODE COMPLETE (main) | #417 | Unit | — | — | NOT RUN | Live delivery |
| Freshservice trigger → run → approval | CODE COMPLETE (main) | #419 + UI panel | Unit | — | — | NOT RUN | No prod Freshservice connector |
| Event → workflow queue | CODE COMPLETE | #429 | `test_event_trigger_queue.py` | — | `EVENT_TRIGGER_USE_WORKFLOW_QUEUE=false` | NOT RUN | Flag off |
| `model_calls.turn_id` chat streaming | CODE COMPLETE | #429 branch | Unit | `080000` applied | — | NOT RUN | DB verify |
| ReAct / unified-turn tool metering | PARTIAL | Codex branch | Canonical writer, cache tokens, turn/run context tests pass | Existing attribution migration | — | NOT RUN | Failure/cancel usage; billing reconciliation; production row proof |
| Streamed-turn charge from persisted model calls | PARTIAL (per-call measured credits in next draft) | #431 follow-on | Focused mocked route and ledger tests | Existing `model_calls`/usage schema | — | NOT RUN | Durable crash reconciliation; historical backfill; DB concurrency |
| Metering reconciliation / ROI caps / PSA | PARTIAL (streamed charge only) | #431 follow-on | Focused unit | — | — | NOT RUN | Durable sweep, ROI/PSA baselines, production evidence |

---

## 5. Model catalog, pricing, evaluations, routing economics

| Item | Impl | PR / commit | Tests executed | Migrations | Config | Prod acceptance | Blocker |
|------|------|-------------|----------------|------------|--------|-----------------|---------|
| Catalog / pricing | CODE COMPLETE for Haiku/Sonnet slice | Codex branch | Haiku 100k threshold and cache-write pricing; selector/catalog parity | — | Existing routing defaults | NOT RUN | Model quality evaluations and complete pricing refresh |
| Budget caps + adaptive routing | PARTIAL (existing non-atomic policy/budget checks; new direct-provider gate in draft) | #431 next increment | Targeted regressions pending | — | No production activation | NOT RUN | Policy lookup is best effort; no atomic budget reservations or quality evidence |
| Briefing evals (Haiku / Argon / etc.) | PARTIAL | Draft bounded synthetic workflow comparison using existing ModelRouter/model_calls | Focused evaluation tests pending CI; no live model requests | — | Explicit CLI --run only | NOT RUN | Representative task corpus, live provider evidence, routing thresholds; no routing change |

---

## 6. Release 4 — MSP delegation, switching, isolation

| Item | Impl | PR / commit | Tests executed | Migrations | Config | Prod acceptance | Blocker |
|------|------|-------------|----------------|------------|--------|-----------------|---------|
| `parent_org_id` scaffold | PARTIAL (relationship only; explicit client membership required) | #429 + Codex branch | `test_msp_org_context.py` denies parent-only access | `20261014060000` (review) | `MSP_PARENT_ORG_ENABLED=false` | NOT RUN | Apply authorization |
| Parent RLS path | WITHDRAWN | `MSP_RLS_PARENT_ACCESS_DEFERRED.md` | — | `20261014110000` removed | — | N/A | Product Option A/B |
| Workspace/client selection for explicit memberships | CODE COMPLETE (existing) | workspace-switcher.tsx + organizations switch route; no implicit parent delegation | Existing suite; authenticated switching acceptance open | None | Existing membership authority | NOT RUN | Cross-org cache/credential acceptance |
| MSP partner program (wholesale + rebilling, client consent, health-only delegation) | CODE COMPLETE | `routers/msp_program.py`, `billing/msp_billing.py`, Settings › Clients | `test_msp_program.py`, `db/test_msp_partner_program_pg.py`, `msp-clients.test.tsx` | `20261019120000` (not applied) | `STRIPE_PRICE_ID_MSP_*_WHOLESALE` unset = "not set up" state | NOT RUN | Apply migration (approval), create wholesale Prices, two-client acceptance on gravitre.app |
| External MCP product for MSPs | NOT STARTED | — | — | — | — | NOT RUN | External auth design |

---

## 7. External MCP, API keys, OAuth, plugins, distribution

| Item | Impl | PR / commit | Tests executed | Migrations | Config | Prod acceptance | Blocker |
|------|------|-------------|----------------|------------|--------|-----------------|---------|
| MCP tool bridge (backend) | PARTIAL | main | `test_react_mcp_tools.py` | — | — | NOT RUN | Distribution |
| API keys / OAuth surfaces | NOT STARTED for backend authorization | Frontend scaffolds only | No external-auth acceptance | — | — | NOT RUN | Secure backend key/token lifecycle and OAuth implementation |
| Marketplace / plugins distribution | NOT STARTED | — | — | — | — | NOT RUN | — |

---

## 8. Briefing-linked evaluations and competitive comparisons

| Item | Impl | PR / commit | Tests executed | Migrations | Config | Prod acceptance | Blocker |
|------|------|-------------|----------------|------------|--------|-----------------|---------|
| Competitive comparison artifacts | NOT STARTED | — | — | — | — | NOT RUN | Briefing sign-off |
| Third-party dependency proofs | NOT STARTED | — | — | — | — | NOT RUN | Vendor creds |

---

## CI / evidence checklist (#429)

Commit **`617c0a10d`** — run [38538270578](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/38538270578) @ `617c0a10df1dac8de82ed50e68d2a551f352c19c`

| Gate | Status | Evidence (counts) | Next action |
|------|--------|-------------------|-------------|
| `validate-migrations` | **PASS** | Job `115766653265` @ `617c0a10d` | — |
| PG idempotency acceptance | **PASS (0 skip)** | **9 passed** in job step (log ~08:57:11Z) | — |
| Redis queue integration | **PASS (0 skip)** | **5 passed** in job step (log ~08:57:18Z) | — |
| Full Backend pytest | **FAIL** | **10946 passed, 7 skipped, 1 failed** — `test_react_canvas_write_gate.py::test_canvas_run_approved_allows_write` (`approval_scope_missing`) | Fixed in working tree; re-run CI |
| Web unit tests | **FAIL** | **1726 passed, 1 failed** — `sessions-route-auth.test.ts` POST 503 vs 201 | Fixed in working tree |
| Shared runtime text/voice gate | **PASS** | Same run | — |
| Engineering gates script | **PASS (local)** | 52 passed — `release-engineering-gates.json` | Refresh on push |

**Migration apply order (not prod):** `20261014100000` → `20261014100001` (grants). Flags remain **off**.

---

## Stopping condition (not met)

Executable engineering continues on #429 until each row is **PASS** in production or carries a **named owner + handoff** for an external blocker. **Code complete ≠ merged ≠ deployed ≠ production accepted.**
<!-- END RETIRED SOURCE 3 -->


### Historical annex 4: docs/design/GRAVITRE_MASTER_EXECUTION_TRACKER.md

Original blob: `652f9ec1a47282e93b54f2f5a6a00b2aef242cd2`; source commit: `41b8b883fe7f8aed2ac1c18b2aa340fd013950a2` ([original source](https://github.com/cesarbohjr/gravitre-saas-backend/blob/41b8b883fe7f8aed2ac1c18b2aa340fd013950a2/docs/design/GRAVITRE_MASTER_EXECUTION_TRACKER.md)).

<!-- BEGIN RETIRED SOURCE 4 -->
# Gravitre Master Execution Tracker

**Authority:** Cesar master directive 2026-09-20 — UX Reset 2.0 + UX/UI 3.0 Plus + CES 2.0  
**Statuses:** `NOT STARTED` · `IN PROGRESS` · `IMPLEMENTED — NOT PROVEN` · `VERIFIED` · `BLOCKED`  
**Also used for browser rows:** `PASS` · `FAIL` · `BLOCKED` · `NOT PROVEN`

---

## Document conflicts

| Conflict | Resolution |
|----------|------------|
| Activity-first vs Intelligence-first | Intelligence first (master directive) |
| Cesar I1+I2 design gate | **CLOSED — approved** — do not reopen |

---

## Phase 2 — Intelligence I1 + I2

### Reconciliation (2026-09-21 — Workstream C mandatory first step)

| Question | Answer |
|----------|--------|
| Is design I1/I2 the same as shipped OverviewLivingMap? | **YES (A)** — `overview-living-map.tsx` is the production I1 Field Topology + collapsible I2 Change Stream on `/intelligence`. |
| Is `GravitreIntelligenceCoreLive` that surface? | **NO** — orphaned Phase-2 radial; not mounted by `intelligence/page.tsx`. |
| Rebuild / replace / duplicate? | **NO** — design gate CLOSED; do not reopen. |
| “0 entities · 32 relationships” | **OUTDATED** as systemic live bug (KG SELECT fix + `i1-i2-live-recount.json` 4/3). Harness `CurrentProductionStub` may still paint 0/32 as a compare stub — not prod truth. |

### Deployment / API (accepted baseline)

| REQUIREMENT | STATUS | EVIDENCE |
|-------------|--------|----------|
| Cesar design approval | VERIFIED | Approval directive · gate CLOSED |
| KG SELECT + field sample | VERIFIED (API) | tip `61f75c4f` · `docs/delivery/i1-i2-live-recount.json` |
| Prod OverviewLivingMap I1+I2 | VERIFIED (load + lenses) / IMPLEMENTED for deep node/I2 inspect | Auth matrix map + Learns→Predicts PASS 2026-09-21 · commits `22c59fae`…`61f75c4f` |
| G8 live API | VERIFIED | `docs/delivery/g8-intelligence-hub-live.json` PASS |

### Authenticated browser matrix (`https://gravitre.app/intelligence`)

| Check | Result | Notes |
|-------|--------|-------|
| Session available | **VERIFIED** | Mint + surface matrix 2026-09-21 |
| Initial field / map canvas | **PASS** | `intelligence-map-canvas` visible |
| KNOWS / LEARNS / PREDICTS lenses | **PASS** | Learns → Predicts switch |
| Node / relationship / I2 / Ask / list-spatial / search | PARTIAL | Load proven; deep inspect not fully matrix-covered |
| Loading / empty / sparse / error / mobile / reduced | NOT PROVEN | Remaining depth |
| Old IntelligenceGraphStage not default | PASS (code) | OverviewLivingMap mounted |
| KG counts visible in UI (org-specific) | PARTIAL | API recount isolated org; UI shows canonical metrics |

**Intelligence production:** OverviewLivingMap is the approved I1+I2 — do not rebuild as a second field.

---

## Phase 3 — Activity A1 + A2

| REQUIREMENT | STATUS | FILES | TEST |
|-------------|--------|-------|------|
| A1 TRACE rail + story on `/activity` | IMPLEMENTED — load VERIFIED | `components/activity/activity-trace-panel.tsx` · wired in `app/activity/page.tsx` | vitest + auth matrix `/activity` PASS |
| A2 timeline on demand | IMPLEMENTED — NOT PROVEN (deep) | same panel · Story/Timeline toggle | unit |
| Reuse P-1 grammar | VERIFIED (reuse) | EvidenceChip + grammarToneForStepStatus | — |
| Prod browser Activity | VERIFIED (heading load) | surface matrix 2026-09-21 | — |

---

## Authenticated browser verification

**AUTHENTICATED BROWSER VERIFICATION — UNBLOCKED (2026-09-21).**

Session mint via `token_hash` callback + `e2e/.fixtures/gravitre-e2e-storage.json`. Surface matrix `e2e/gravitre-authenticated-surface-matrix.spec.ts` **14/14 PASS** against `https://gravitre.app` (isolated org). Intelligence / Activity / Navigation pin / Agents / Relationships / Workflows / Connectors / Sources / Approvals / Marketplace / Models / Settings / AI Workspace each loaded without login bounce.

Applies to: Intelligence, Activity, Navigation, and Phase-5 surfaces listed above.

---

## Phase 4 — Navigation B (expandable labeled rail)

Commit `7c9ac89e` is on `main`.

| REQUIREMENT | STATUS | EVIDENCE |
|-------------|--------|----------|
| Click expand (not hover-only) | IMPLEMENTED — NOT AUTHENTICATED-BROWSER-PROVEN | `app-shell.tsx` hamburger + persisted `gravitre-nav-expanded` |
| Pin labels | VERIFIED (auth browser) | `data-testid=nav-pin-labels` clicked on `/home` in surface matrix 2026-09-21 |
| Keyboard arrows | IMPLEMENTED — NOT AUTHENTICATED-BROWSER-PROVEN | `cycleNavFocus` + sidebar keydown · vitest 3/3 `nav-rail-focus.test.ts` |
| Mobile drawer | IMPLEMENTED — NOT AUTHENTICATED-BROWSER-PROVEN | Existing overlay; hamburger opens drawer <768 |
| Destinations / org / admin-lite / notifications / AI / palette | PRESERVED | No second nav architecture; top bar unchanged |
| Authenticated browser | VERIFIED (load + pin) | Surface matrix PASS; expand/hamburger not fully exercised (AI helper intercept) |

---

## Phase 5 — Requirements matrix

Authenticated browser load gate: **VERIFIED** via `e2e/gravitre-authenticated-surface-matrix.spec.ts` **14/14** on `https://gravitre.app` (isolated org, 2026-09-21). Row-level interaction depth beyond load remains as noted.

| SURFACE | APPROVED REQUIREMENT | CURRENT IMPLEMENTATION | CATEGORY | CHANGE MADE | TEST EVIDENCE | BROWSER EVIDENCE | STATUS | NEXT ACTION |
|---------|----------------------|------------------------|----------|-------------|---------------|------------------|--------|-------------|
| Agents | Operate team; open profile/handoff; animate delegate edge only on a real handoff; remove giant avatar orbs | Team view is default (compact identity, no hub). Graph edges from parent, swarm, connectors. Inspector opens on select. | A implemented. C: no new fleet spatial model. | Graph sweep runs only when `edge.active` (in-flight swarm). Idle edges stay still. | `phase-3-product-ia.test.ts` asserts `sweep={active}` and no hub on team | NOT RUN — login wall | IMPLEMENTED — NOT AUTHENTICATED-BROWSER-PROVEN | None until a session exists |
| Relationships | Edge + provenance inspect; trace on select; canvas idle | `RelationshipsWorkspace` graph/table + inspector provenance copy and `TracePath`. Mounted from Intelligence learning and admin intelligence. | A already present. C: do not replace the canvas with another spatial model. | None. Working canvas preserved. | Existing IA test: graph mode, selection, no metrics dashboard | NOT RUN — login wall | IMPLEMENTED — NOT AUTHENTICATED-BROWSER-PROVEN | None |
| Workflows | Author/verify; configure/run; execution overlay only on a real run; remove decorative chrome | Builder canvas, node inspect, `traceOverlay`. Connection particles previously looped on idle edges. | A | Glow and flow particles render only when the source node is running, success, or evaluating (or a chosen decision path). | `phase-3-product-ia.test.ts` asserts `isActive && !isDimmedPath` | NOT RUN — login wall | IMPLEMENTED — NOT AUTHENTICATED-BROWSER-PROVEN | None |
| Connectors | Discover then manage; connect/repair; animate only real OAuth; no logo-wall default | Default `viewMode` is the compact list. Topology is opt-in. | A already present. | None. | Existing IA test: default `"grid"`, `variant="list"`, discovery strip | NOT RUN — login wall | IMPLEMENTED — NOT AUTHENTICATED-BROWSER-PROVEN | None |
| Sources | Ingest/verify; remove card-first grids where a table wins; pulse only on a real syncing job | Table of existing source fields. `rag_sources.status` is set to `syncing` by `source_sync_service` during a sync. | A | Category list is a table. Status cell pulses only when `status === "syncing"` (`motion-safe`). Last sync and generic connected/error do not pulse. Selected row still opens the existing tile. | `phase-3-product-ia.test.ts` asserts `<table`, no `xl:grid-cols-4`, and `data-source-ingest="syncing"` | NOT RUN — login wall | IMPLEMENTED — NOT AUTHENTICATED-BROWSER-PROVEN | None |
| Approvals | One primary Approve; continue the same run; remove multi-CTA clutter | Queue selects; inspector Approve is primary; row says “Select to decide”; same-path chip when `runId` exists. | A | Desktop inspector keeps Approve. Mobile uses only the sticky bar (`lg:flex` footer hidden below `lg`) so Approve is not shown twice. | Existing IA test plus `hidden items-center gap-3 lg:flex` | NOT RUN — login wall | IMPLEMENTED — NOT AUTHENTICATED-BROWSER-PROVEN | None |
| Marketplace | Scan catalog packs without a card wall; keep real prices, filters, install, and detail | Scan list: title, department, connector summary, price, Install, Details, Clone. Extra metadata is behind “More about this pack.” | A — list-first disclosure, not a new product model | `b20ef799` inside deployed `a47e002e` | `phase-3` and `phase-6` assert `More about this pack` and no `2xl:grid-cols-4` | NOT RUN — login wall | IMPLEMENTED — NOT AUTHENTICATED-BROWSER-PROVEN | None |
| Models | Honest readiness; no fake TRAINED; no decorative motion | Catalog/studio are list + inspector. No `TRAINED` string on `/models` or the built-in brain. | A already present. | None. | Existing IA test: list + inspector, not card grids | NOT RUN — login wall | IMPLEMENTED — NOT AUTHENTICATED-BROWSER-PROVEN | None |
| Settings | Shared shell and Navigation B. No separate settings spatial model in the approved surface table. | Settings routes already use `AppShell`. Org switch stays inspector-on-selection. | B already present. | None. | Existing IA test: settings orgs inspect, no card chrome | NOT RUN — login wall | IMPLEMENTED — NOT AUTHENTICATED-BROWSER-PROVEN | None |
| AI Workspace | Morph the existing workspace; one `useChat`; voice uses the existing visualizer, not the marketing orb | `useChat({` is called in `ai-workspace.tsx` only. Voice comments keep the orb as presentation, not a second runtime. | A already present. C: no second runtime and no marketing-orb import. | None. | `selected-entity-context.test.ts` reads that `useChat({` transport body | NOT RUN — login wall | IMPLEMENTED — NOT AUTHENTICATED-BROWSER-PROVEN | None |

### Category C

1. **Marketplace discovery density — closed as list-first disclosure.** The catalog is a scan list. A different marketplace product model was not introduced.
2. **Sources ingest pulse — closed.** `source_sync_service` writes `rag_sources.status = "syncing"` for a real sync. The table pulses only on that status. Last-sync text does not drive motion.
3. **Agents and Relationships spatial models — closed by preservation.** Team, list, graph, and the relationships canvas stay. No additional model was added.

Do not reopen Intelligence I1/I2, Activity A1/A2, or Navigation B.

Phase 5 commit `a550ad18` is on `origin/main` and is contained in tip `69593acc`.

| Check | Result |
|-------|--------|
| Main CI `35563489574` | **success** on `69593acc` (all jobs, not only Web) |
| Marketing Lighthouse `35563489629` | **success** |
| Railway workflow `35563489624` | **success** |
| Railway `/health` | `git_sha=69593acc` `status=ok` at `2026-09-21T05:29:42Z` |
| Vercel | commit status **success** on `69593acc` |
| Authenticated browser | **BLOCKED: NO AUTHORIZED SESSION** |

`69593acc` is cognitive-runtime 2.0 K/L/M wiring. It is not UX/UI 3.0 Plus proof and not a live business-path PASS. K/L/M stay TEST PROVEN / live NOT_RUN in `docs/delivery/GRAVITRE_PLATFORM_EXECUTION_2.0_COMPLETION.md`.

Marketplace discovery is a scan list with price and install on the row; pack metadata is behind “More about this pack”. Connector and workflow detail pages use sections instead of card stacks. CES orchestration and governance scenes link to existing docs and can Step one beat, which pauses autoplay. Technology ships the KF-A workbench.

### Deployed tip after the lint fix

| Check | Result |
|-------|--------|
| Commit | `a47e002e` (`fix(creative): use Next links for orchestration and approval docs.`) |
| Main CI | **success** [35566326468](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/35566326468) — Web, Backend pytest, dependency audit, shared runtime gate, integration smoke. Billing E2E skipped. |
| Marketing Lighthouse | **success** [35566326356](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/35566326356) |
| Vercel | **success** — “Deployment has completed” on `a47e002e`: https://vercel.com/gravitre-ai/gravitre-saas-backend/DwA5z5vF1u4ptYHftHLqoxNKjjr1 |
| Railway | Not redeployed. Commit status: “No deployment needed - watched paths not modified.” `/health` `git_sha=eea0b633` `status=ok` at `2026-09-21T06:06:55Z`. That SHA is the last backend commit, not a new 2.0 live proof. |
| Authenticated browser | **BLOCKED: NO AUTHORIZED SESSION** |

### Deployed tip after orchestration Step

| Check | Result |
|-------|--------|
| Commit | `b8aab980` (`feat(creative): let orchestration and governance step one beat.`) |
| Main CI | **success** [35567453840](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/35567453840) — Web, Backend pytest, dependency audit, shared runtime gate, integration smoke. Billing E2E skipped. |
| Marketing Lighthouse | **success** [35567453851](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/35567453851) |
| Vercel | **success** — “Deployment has completed” on `b8aab980`: https://vercel.com/gravitre-ai/gravitre-saas-backend/91Un3edbuaWKh5ytc1ifa7ejPrFE |
| Railway | Not redeployed for this frontend commit (“No deployment needed - watched paths not modified.”). Backend commit `6cd43ae3` Railway workflow **success** [35566969691](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/35566969691). `/health` `git_sha=6cd43ae3` `status=ok` at `2026-09-21T06:31:13Z`. That SHA is compiled HubSpot READ, not a live connected-system business-path PASS. |
| Authenticated browser | **BLOCKED: NO AUTHORIZED SESSION** |

### Deployed tip after remaining CES scene agency

| Check | Result |
|-------|--------|
| Commit | `d198f372` (`feat(creative): add inspect, Step, and Reset on the remaining scenes.`) |
| Main CI | **success** [35569135055](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/35569135055) — Web, Backend pytest, dependency audit, shared runtime gate, integration smoke. Billing E2E skipped. |
| Marketing Lighthouse | **success** [35569135078](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/35569135078) |
| Vercel | **success** — “Deployment has completed” on `d198f372`: https://vercel.com/gravitre-ai/gravitre-saas-backend/5mVjWW5VR6DwA3CKxTgKECe5uCdU |
| Railway | Not redeployed for this frontend commit (“No deployment needed - watched paths not modified.”). `/health` `git_sha=6cd43ae3` `status=ok` at `2026-09-21T06:55:04Z`. Backend remains the last watched-path deploy; not a live connected-system business-path PASS. |
| Authenticated browser | **SESSION UNBLOCKED** — `token_hash` callback mint + consume landed `/ai` with `hasCookieSession=true` / `hasSession=true` (2026-09-21). Playwright: 2/3 pass on production (`typed hello` + window controls stay on `/ai`); landing marker `[data-gravitre-ai-landing]` not always mounted (selector drift, not session). |

No further safe implementation remains for Technology thinning or the KF-A production scene; both are verified on `720a0650`. Google consent (GA4/GSC) and a physical microphone remain required for those live 2.0 proofs. Milestone 1 live reverify [35615787164](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/35615787164) on `720a0650` failed `wave67_spotcheck`, `routing_wave_abcd`, and `retrieval_ab`.

### Auth session blocker (fixed 2026-09-21)

| Check | Result |
|-------|--------|
| Root cause | Admin `generate_link` with `redirect_to=/ai` put hash tokens on an auth-gated route. `proxy.ts` 302 to `/login` discarded the fragment (`hasSession=false`). Server `/auth/callback` also 302'd to `/complete`, dropping `location.hash`. |
| Fix | Mint via `/auth/callback?token_hash=…&type=magiclink&next=/ai` (`scripts/e2e-mint-smoke-session.py` + `e2e/consume-smoke-session.mjs`). HTML hash handoff on `/auth/callback` when neither `code` nor `token_hash` is present (`cbe0a1d0`). |
| Live proof | Consume JSON: `path=/ai`, `hasCookieSession=true`, `hasSession=true`. Storage at gitignored `e2e/.fixtures/gravitre-e2e-storage.json`. |

### Retrieval A — confident connector list without live check (release-blocking)

| Check | Result |
|-------|--------|
| Incident | Live probe A on `720a0650` at `2026-09-21T15:25:18Z`, org `f07e57c0…`, text `You have Apollo, Google Ads, Google Search Console, and Hubspot connected.` with `tool_names: []`. Root cause: intent-gateway `connector_status` shortcut used routing `connected_integrations` / non-live availability instead of `tool_connector_status` (`getConnectorStatus`, `force_live=True`). |
| Fix commits | `6e070c07` (require live status before naming connectors) + `0b5d2567` (emit `getConnectorStatus` fingerprint + real fast-mode `simple` tier on the shortcut) + `5c9d8735` / `166759e7` (named regression fixtures). |
| Named fixtures | `test_retrieval_ab_a_slug_list_is_not_a_connector_status_claim`, `test_retrieval_ab_a_list_names_only_getconnectorstatus_executable_rows`, `test_retrieval_ab_a_format_ignores_routing_slugs`, `test_retrieval_ab_a_shortcut_emits_getconnectorstatus_tool_name`, `test_retrieval_ab_a_fast_route_is_simple`, `test_retrieval_ab_a_20260921_live_false_claim_blocked_without_getconnectorstatus`. Smoke forbids the exact false claim string. |
| CI | Clay retarget tip **success** [35625685819](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/35625685819) on `5c9d8735`. |
| Live re-run | `scripts/smoke-retrieval-ab-live.py --min-sha 0b5d2567` **pass** at `2026-09-21T16:48:54Z` against health `git_sha=6d563e3d` (ancestor of the fix). Query A: `tool_names=["getConnectorStatus"]`, `routing_tiers=["simple"]`, `effective_modes=["fast"]`. Text named executable live rows only; the four-slug routing sentence did not recur. Artifact `e2e/.fixtures/m1/retrieval-ab-live-post-fix.json`. |

### Milestone 1 deferred probes (re-run 2026-09-21)

| Probe | Result |
|-------|--------|
| `routing_wave_abcd` | **PASS** on health `8ee2ae00` — A `fast`+`simple`, B `multi_step`+pending, C `research`. Artifact `docs/delivery/routing-wave-prod-live.json`. |
| `wave67_spotcheck` | Claims **1–4 PASS** on health `7a2eaaab` (2026-09-21). Claim 2 failure chip: `slack_post_message` `errorCode=auth_expired` at `2026-09-21T19:58:19Z`. Root cause class: unit fixture tested `_rule_based_trigger` only; live path short-circuited via `resolution_trace` then crashed on `UnboundLocalError` for `sse_react_tool_start`. Fixes `16c74153` + `7a2eaaab`. Artifact `docs/delivery/wave67-spotcheck-latest.json`. |
| HubSpot continuity (H) | **PASS** on health `4f98e744`, conv `8600c818…`, `hubspot.deals.list`. |
| K/L/M + 3.0-J + golden traffic units | **34 passed** (`test_platform_execution_2_0_klm_invariants`, `test_platform_execution_3_0_j_attention`, `test_golden_benchmark_traffic`). |

---

## Phase 6 — CES 2.0

| REQUIREMENT | STATUS |
|-------------|--------|
| KF-A stable workbench on Technology | VERIFIED — `/features/technology` mounts stable `EntityConvergenceWorkbenchField` (`data-kf-production="workbench"`). |
| KF-A **refined** preview (arrive→…→knowledge) | **IMPLEMENTED — AWAITING PROMOTE** — harness only: `/dev/ai-workspace-preview?s=creative&scene=refined` (also on `compare`). Technology unchanged until Cesar confirms. |
| Pilot 1 mobile ring-spin removal | **VERIFIED (code)** — `department-network-mobile.tsx` uses Relational Topology; vitest forbids `animate-spin`. Concept locked. |
| SceneController foundation | **VERIFIED (code)** — `scene-controller.ts` + `useSceneController`; KF-A stable + refined stepped modes. |
| P-1 TRACE grammar on Activity | **IMPLEMENTED — PARTIAL browser** — `activity-trace-panel.tsx` + `EvidenceChip` / `grammarToneForStepStatus`; auth matrix loads `/activity`. |
| Orchestration / governance Step | IMPLEMENTED in `d198f372` — visitor Step pauses autoplay and advances one beat. |
| Connector fabric select | IMPLEMENTED in `d198f372`. |
| GIBE and voice Step | IMPLEMENTED in `d198f372`. |
| Outcomes activity link | IMPLEMENTED in `d198f372`. |
| Technology page thinning | VERIFIED on production `720a0650`. |
| Production Pilot 3 / stable KF-A promote | VERIFIED — Technology already on stable workbench. **Refined edition not promoted.** |
| Pilot 1 / 2 concept reopen | Locked — do not reopen |

### KF-A refined — STOP before Technology

Preview URL (post-deploy): `https://gravitre.app/dev/ai-workspace-preview?s=creative&scene=refined`  
Compare: `…&scene=compare`  
**Do not swap Technology to refined until Cesar confirms.**

---

## Phase 2 — Final 2.0 / 3.0 ledger (2026-09-21 tip / health `7a2eaaab`)

Evidence tiers: **VERIFIED** = live API or public production proof with pointer. **IMPLEMENTED — NOT PROVEN** = code + unit/integration, no qualifying live proof. **EXTERNALLY BLOCKED** = needs provider OAuth, device, or human consent outside this program.

| Item | Tier | Evidence / blocker |
|------|------|--------------------|
| Auth browser session | VERIFIED | `hasSession=true` mint + consume; storage `e2e/.fixtures/gravitre-e2e-storage.json`. |
| Authenticated surface matrix | VERIFIED (isolated org) | Playwright `e2e/gravitre-authenticated-surface-matrix.spec.ts` vs `https://gravitre.app` — 14/14 PASS after selector alignment (Intelligence map+lenses, Activity, Navigation pin, Agents, Relationships, Workflows, Connectors, Sources, Approvals, Marketplace, Models, Settings sections, AI Workspace). |
| retrieval_ab A | VERIFIED | Live PASS `6d563e3d` + fixtures; tool `getConnectorStatus`, tier `simple`. |
| routing_wave_abcd | VERIFIED | Live PASS `8ee2ae00` A/B/C. |
| wave67 claims 1–4 | VERIFIED | Live PASS `7a2eaaab`; claim 2 `slack_post_message`/`auth_expired` @ `2026-09-21T19:58:19Z`. |
| wave67 claim 2 Slack chip | VERIFIED | Same as above — no longer NOT PROVEN. |
| A0/A traffic golden | EXTERNALLY BLOCKED | GA4 `pending_auth` on isolated org. Units PASS (34 golden+KLM+J). |
| B identity | IMPLEMENTED — NOT PROVEN (multi-OAuth) | Alpha seed + bindings TEST-PROVEN; QBO/Zendesk OAuth pending. |
| C recipes live | EXTERNALLY BLOCKED | GSC reconnect-required; GA pending. |
| D READ | VERIFIED (HubSpot) / EXTERNALLY BLOCKED (Gmail/GA) | HubSpot deals.list continuity PASS `4f98e744` conv `8600c818`. |
| F WRITE compile | EXTERNALLY BLOCKED | Gmail OAuth absent; Apollo write gate live PASS in wave67 claim 3. |
| G multi-source | EXTERNALLY BLOCKED | Needs second live provider (Zendesk/GA). |
| H continuity | VERIFIED | Re-PASS `4f98e744` / `hubspot.deals.list`. |
| I text/voice parity | IMPLEMENTED — NOT PROVEN (PCM) | Shared-runtime CI + units; live mic PCM blocked. |
| K outcome learning | IMPLEMENTED — NOT PROVEN (prod KPI loop) | Units PASS; no live business-metric loop claimed. |
| L scorecard | VERIFIED (isolated) | Automated isolated scorecard; no customer Certified badge. |
| M / 3.0-J proactive | IMPLEMENTED — NOT PROVEN (live notices) | Units PASS (`test_platform_execution_3_0_j_attention`); live opt-in notices NOT RUN. |
| OAuth GA4/GSC/Gmail | EXTERNALLY BLOCKED | Interactive Google consent + Gmail connector on isolated org. |
| Voice PCM / mic | EXTERNALLY BLOCKED | Physical microphone + human VOICE_C. |

**Does Phase 0 unlock prior NOT PROVEN browser items?** Yes — session mint unblocked. Authenticated surface matrix **14/14 PASS** on production against the smoke storage state (2026-09-21). Wave67 claim 2 also LIVE-PROVEN on `7a2eaaab`.

<!-- END RETIRED SOURCE 4 -->


## Legacy reference cleanup checkpoint (2026-12-01)

Second cleanup batch: all 12 active QA workflow definitions and five directly relevant release/remediation validation scripts were inspected at 74c23a58203ba0a1772d19fe35bf8d6f492aebb3; no direct references to the four retired paths were found. GitHub indexed code search returned remaining references in RELEASE_COMPLETION_TRUTH.md (active prose redirected here), platform-integrity-closeout-2026-10-16.json and docs/reconciliation/37-pr-functional-evidence-20261022.json (immutable historical path references, preserved). Indexed search is not branch-complete, and the 917 candidate workflow/script/root entries have not all been inspected; do not claim an exhaustive reverse dependency audit. Keep the four compatibility redirects pending a complete tracked-file reference scan (including dynamic references), active branch reconciliation and exact-head QA. Do not rewrite historical JSON audit evidence or delete unique requirements. The release-completion truth document is now explicitly historical; its original text is preserved verbatim below and in the pinned Git source.

### Historical annex 5: docs/delivery/RELEASE_COMPLETION_TRUTH.md

Original blob: `984526ef70de507e0499523756e1e0c02fc4a2d8`; source commit: `74c23a58203ba0a1772d19fe35bf8d6f492aebb3` ([original source](https://github.com/cesarbohjr/gravitre-saas-backend/blob/74c23a58203ba0a1772d19fe35bf8d6f492aebb3/docs/delivery/RELEASE_COMPLETION_TRUTH.md)).

<!-- BEGIN RETIRED SOURCE 5 -->
> Production schema update: all six approved migrations were applied on
> 2026-10-16 UTC. Exact old/new filename mapping and schema/permission verification:
> [apply receipt](./supabase-migrations-applied-2026-10-16.json). Older unapplied
> labels below are superseded for those six files only. Production flags were
> unchanged. Application acceptance, full CI and remaining engineering stay open.

# Master plan implementation and shipping truth — 2026-10-14

Implementation continues on `codex/master-plan-completion-20261014`, based on draft #429 at `7fd10c4a`. This branch is reviewable engineering; no merge, production migration, deployment, or flag activation has been performed here.

**Current evidence (2026-10-15):** #431 at `7ad397d` passed the full backend
suite (11,006 passed, 7 skipped), web suite/lint/typecheck/build, shared text/voice,
integration smoke and required real PostgreSQL/Redis gates in run 38817159040.
Historical failed-run notes below are superseded by that run. The clean migration
reset still fails at historical `20250220000006`; Billing Playwright skipped.

**Current recovery draft:** migration `20261015232327` adds durable assistant
billing evidence and bounded scheduler settlement, default off behind
`ASSISTANT_BILLING_RECOVERY_ENABLED`. It requires both atomic billing flags and
the prior atomic migrations. Its required PostgreSQL recovery gate passed on
`8038f11b` in CI run 38823949550; context/scheduler and full regression acceptance
remain separate. See `MASTER_PLAN_CLOSEOUT_2026-10-15.md` for the
remaining engineering queue, rollout order and limitations. No production
charge, backfill, migration or flag change has been performed.

**Intelligence follow-on:** existing critical-path audit/latency reporting already
exists. Read-only production aggregates are recorded in
`latency-production-baseline-2026-10-15.json`; these compose checkpoints are not
browser/first-audio SLO acceptance. The new company-memory snapshot guard filters
revoked memories before synthesis and revalidates their exact fingerprints,
active state and connector liveness at the shared prompt reader. With lineage
enabled, legacy snapshots containing unprovenanced memory text are suppressed
until regeneration. No lineage flag was enabled. This closes that snapshot route
only; document-derived memories, summaries and other caches still need review.

## Current implementation increment

- Redis workflow claims move atomically from queued to owned processing. Ownership tokens, leases, heartbeat, bounded recovery and dead-letter transitions prevent lost jobs and fence stale acknowledgements. Concurrent deliveries for the same org/run share a single owner. Subsequent provider writes require a live claim and enabled write idempotency.
- Workflow approval fingerprints seal the full JSON provider payload, including connector, webhook path/headers, CC/BCC, attachments and extension arguments. Dynamic parameter templates remain unsealed and require review after resolution. Existing narrower approvals may require renewed approval.
- Conversation persistence adds server-owned revisions and compare-and-set retries. UI rejects stale revisions, presents uncertainty without a completion claim, and carries the existing lifecycle envelope through desktop/mobile runtime and mission status.
- Provider acceptance without verifier evidence is unverified in the existing business-outcome projection. Its accepted confidence remains visible.
- ReAct and unified LIVE/shadow tool-calling rounds use the existing ModelRouter model_calls writer and attribution context. Synthetic handoffs are not charged as model calls. This does not close all failure/cancellation metering or historical billing reconciliation.
- The deterministic agent-roster response no longer creates estimated AI credits when no provider model ran. Streamed turns still need per-model-call billing reconciliation; the current whole-turn text-length estimate is not actual token usage.

## Streamed billing follow-on (draft)

The assistant stream now captures persisted `model_calls` ids and measured provider tokens for each model round, including tool-calling, and charges each id separately through the existing idempotent usage writer. A same-process model cache hit records zero provider tokens/cost and is excluded from billing. A stream without persisted model-call evidence is logged as unmetered rather than charged from text length. Cancellation and early error paths attempt to settle captured calls before completion, with a final attempt on stream close. This augments the existing billing ledger and intelligence stack; it adds no second cost store.

The usage writer now fails closed if its idempotent upsert errors. It no longer retries the charge with a plain INSERT, which could double-charge after a commit followed by timeout. This requires the already defined billing-idempotency migration `20260531000100` to be applied in each target environment before deployment.
The writer also pages usage totals past PostgREST's default row limit, avoids a minimum credit for a measured zero-token call, and attributes a model call to its database creation month when the provider reply crosses a billing boundary.
The assistant stream mints one `assistant:<uuid>` turn identifier and shares it with its cognitive trace and model-call attribution, including across voice task resumption. This avoids reusing an old conversation trace as the next billing turn. `scripts/report_assistant_billing_gap.py --since <UTC timestamp>` reports aggregate new-stream calls without matching assistant usage by model-call id, with no customer identifiers in output. It is read-only and **must not** be used as an automatic charge or historical backfill. Production currently has no turn-attributed `model_calls` rows; the draft has not been deployed.

**Production baseline, read-only on 2026-10-14:** `20260531000000`, `20260531000100` and `20261013080000` are recorded as applied; the usage and overage uniqueness indexes and org/turn index exist. The last 30 days contain 5,093 `model_calls` (zero with `turn_id` or `run_id`) and 11 assistant usage rows (five estimated-turn sources). These are aggregate counts, not a safe basis to infer which historical calls should be charged. The two `20261014100000/100001` idempotency migrations are not recorded in production. No production write was performed.

**Remaining billing gate:** a process crash or database billing failure after `model_calls` insert can leave an unbilled call. A durable reconciler and a historical credit backfill decision are still required before calling billing complete. The current per-call usage writer also performs sequential plan reads/writes; high-volume load and overage correctness need a real-database concurrency proof. A persistent billing-scope marker on `model_calls` plus an atomic reconciler is the next schema increment. The local Supabase CLI is unavailable for generating and validating a new migration, and no production schema change has been applied. This draft remains unmerged and unactivated.
- Haiku 5.5 joins the existing catalog/selector/registry; its 100,000-token price threshold and cache rates are accounted for. Sonnet 5.5 cache reads use the vendor's October 7 price. No routing defaults or customer credit multipliers change.
- MSP parent links cannot grant child access by themselves. Explicit child membership remains required until client-specific delegation, role enforcement and RLS are delivered.
- A follow-on draft increment fixes the scenario fake database's PostgREST revision comparison, carries model attribution across voice task resumption, uses verifier evidence before lifecycle completion, and requires a runtime-equivalent backend SHA at deployment. Its direct provider model gate reuses existing policy and budget checks, which are not yet fail-closed or atomic.

## Gates and configuration

Existing #429 migrations remain separate from this increment: `20261014100000` then `20261014100001`; `20261014060000` requires link-management review. **`20261014110000` is withdrawn and must not be applied.** No new migration is added here.

Keep `WRITE_INVOKE_IDEMPOTENCY_ENABLED`, `EVENT_TRIGGER_USE_WORKFLOW_QUEUE`, `MSP_PARENT_ORG_ENABLED` and the domain relay off in production until their staging and authenticated acceptance gates pass. Queued writes require the idempotency ledger to be active. `WORKFLOW_QUEUE_LEASE_SECONDS` defaults to 60; leases renew every third of that interval. The existing fail-closed queue setting remains part of the production runbook.

The new claim hash/lease/owner keys coexist with the old processing list. Before rollout, inspect old `gravitre:workflow-runs:processing` entries and reconcile their run/provider evidence; do not blindly replay them. Atomic scripts currently target Gravitre's single Redis deployment, not Redis Cluster.

## Remaining master-plan work

The completion matrix remains open for authenticated Release 1 acceptance, staging migration application, durable verification recovery and production activation; full argument-approval flows for resolved dynamic tasks; complete billing/failure attribution and PSA baselines/ROI; Freshservice/HubSpot live proofs; intelligence latency and complete document-memory lineage/resurfacing; client-scoped MSP delegation and switching; external MCP/API-key/OAuth distribution; model quality evaluations and adaptive routing; and third-party verification and marketplace reviews.

Draft #431 CI has green focused Postgres, Redis and web gates, but its full backend run was red on scenario fake-database behavior and approval fixture expectations. The historical migration `20250220000006` also blocks a clean staging replay through a function return-type change. These are acceptance blockers until the corrected backend suite and clean replay pass; they do not justify activation of any production flags.

The restored increment passed 83 focused lifecycle, approval, voice, model metering and attribution tests and a local Git-history deploy-revision test. Automatic approval review blocked its broader scenario run after detecting attempted external provider storage traffic; the suite has no completed verdict in this environment. CI must prove provider calls are intercepted before replaying it. The draft branch has not been merged or deployed.

These remain implementation or external acceptance work. Passing local tests does not close those rows or authorize a production flag flip. Source privacy and Memory Option B retain the existing owner/consent requirements.

## Evidence

See `CODEX_IMPLEMENTATION_2026-10-14.md` for executed checks and limitations, and `MASTER_PLAN_COMPLETION_MATRIX.md` for the full scope.
## Assistant billing transaction (draft #431, 2026-10-15)

The new `20261015032117_assistant_usage_atomic.sql` is **unapplied**. With
`ASSISTANT_BILLING_ATOMIC_ENABLED=true` and that exact migration reviewed and
applied, a namespaced assistant model call can record its usage and overage in
one transaction, serialized with other calls using this RPC for the same org,
period and environment. The flag defaults off. The real-Postgres test in CI
checks concurrent allowance use, replay, tenant boundary, grants and rollback
on overage failure; its result must be checked before a rollout. The legacy
writer and other usage sources do not share the advisory lock, so mixed-source
concurrency and historical billing still require separate reconciliation.
The read-only gap report does not charge customers.
The default-off `20261015222156_atomic_usage_all_sources.sql` adds a
service-role-only RPC for other allowance-bearing app writers. With
`USAGE_ATOMIC_ENABLED=true`, they share the assistant RPC's advisory lock and
commit usage and overage in one transaction. Assistant-specific atomic billing
requires this generic flag; misconfiguration fails closed with a billing
guardrail event. The mixed-source real-Postgres gate covers concurrency,
replay, tenant separation, grants and rollback. Both migrations and flags need
staging acceptance before production rollout. Historical partial rows, plan
changes within a period, and writers outside this app still need audit.
`scripts/reconcile_assistant_billing.py` is a separate bounded recovery command:
it defaults to read-only, requires an explicit window in the current UTC month
ending at least ten minutes ago, and requires `--apply` plus the enabled atomic
flag to write. It compares existing assistant usage against persisted model
identity and token counts, reports missing versus already billed calls, and
refuses a truncated or mismatched preflight before writing. The RPC also
rejects a duplicate with changed model identity. It replays through the same
RPC. This does not verify that historical overage rows were correctly written,
and plan changes within a billing period still need manual review. It is not an automatic sweep;
an operator must review plan changes and the window before running it. No
production recovery has been run.

## Read-only Railway snapshot (2026-10-15 UTC)

The last successful backend deployment in Railway is `b642dd156`, created
2026-10-14. More recent `main` deployments were marked SKIPPED. The connected
Railway API returned variable **names only**, so values of existing flags have
not been verified. `ASSISTANT_BILLING_ATOMIC_ENABLED`,
`WRITE_INVOKE_IDEMPOTENCY_ENABLED`, `WRITE_AUTHORITY_MODE`,
`EVENT_TRIGGER_USE_WORKFLOW_QUEUE`, `WORKFLOW_QUEUE_FAIL_CLOSED` and
`MSP_PARENT_ORG_ENABLED` were absent by name. Their code defaults apply if/when
the new code is deployed. `DOMAIN_EVENT_RELAY_ENABLED`,
`OUTCOME_LEARNING_HANDLER_ENABLED`, `MEMORY_SOURCE_LINEAGE_ENABLED`,
`UNIFIED_TURN_LIVE_ENABLED`, `CROSS_SOURCE_CONTEXT_ENGINE_ENABLED`, Redis,
Temporal and the Supabase service key were present by name. **Presence does not
establish a flag's value or a feature's live status.** Nothing was changed.

CI on draft commit `dbbbfc2a` (run `38678073767`) passed the dedicated
real-PostgreSQL assistant usage gate and the web suite. Full backend pytest
reported 10,994 passes, 7 skips and one row-cap boundary failure; #431
contains its fix, pending a complete CI rerun. Migration safety validated the changed SQL
but clean local replay still failed at the old `20250220000006` function return
type mismatch; that historical replay requires a separate baseline repair.
The run-cost summary now reads model and step rows in bounded pages; if it
cannot cover the whole run, it returns unknown cost/counts instead of a low
but apparently precise total. This is a draft code change, not production
evidence of MSP ROI.
<!-- END RETIRED SOURCE 5 -->


## Commercial launch execution directive — Core / Nexus / Voice / Front (2026-12-02)

**Authoritative scope for Dot and all engineering PRs.** Deliver a complete, differentiated Gravitre commercial release with certified proprietary Core, Nexus and Voice engineering, plus production-ready **web browser and existing desktop application**. **Mobile (iOS/Android) is post-launch and is not a launch blocker.** Preserve all earlier Master Plan requirements; this section sets the launch sequence and does not falsely certify unfinished work.

### Required deliverables and owners
- **Core — PR #611:** one governed execution and reasoning backbone; agents, Plays/workflows, connectors, tenant isolation, approvals, durable execution, billing/entitlements, MSP enablement, enterprise federation, audit/recovery and secure operational deployment. Resolve the 43-finding remediation register and exact-head QA gates; never bypass P0 release blockers.
- **Voice — PR #610:** complete duplex conversation, streaming, interruption/reconnect, transcript finality, governed actions, outcome honesty and real-device/acoustic acceptance. Integrate with Core and Nexus without duplicate execution authorities.
- **Nexus — PR #632:** audit and preserve historical proprietary AI/ML (including September engineering), complete Decision Genome and verified-outcome learning with provenance, tenant isolation, reversible promotion and controlled decision-quality benchmarks. Reuse Core's authoritative execution/outcome records; do not create a second decision/execution authority.
- **Front — coordinated under Master Plan / Core integration ownership:** existing Claude-designed **web browser application** is a first-class launch deliverable. Complete capability-to-screen mapping, UX/creative improvements, brand-preserving layout/icons/graphics, accessibility, security, responsiveness and authenticated end-to-end browser journeys. Audit and finish the **existing desktop application**, reuse common platform APIs and governance, then package/sign/test supported Windows/macOS distributions as appropriate to its verified stack. Do not assume the desktop packaging technology or rebuild it without evidence. Billing, MSP, federation, Voice and Nexus must be understandable and functional in both applicable interfaces. Mobile work remains documented but deferred.

### Mandatory integrated release gates
1. Reconcile current PR heads, overlaps, CI and ownership; preserve existing passing engineering and do not count prior-head results as current-head certification.
2. Complete proprietary implementation and exact-head automated tests for each track; independently verify business outcomes (not mere provider/API acceptance) and prove learning improves subsequent decisions against controlled baselines.
3. Validate one integrated source tree: objective → Core reasoning/governance → Nexus intelligence → approved execution → independently verified outcome → tenant-scoped learning → Front presentation; Voice and browser/desktop must share the same authority and entitlement boundaries.
4. Certify production-safe billing/entitlements, MSP child access and tenant isolation, enterprise identity/federation, authorization/revocation, recovery, auditability, observability, performance, accessibility and customer onboarding; include negative, replay, concurrency and failure-path tests.
5. Verify authenticated production-equivalent web journeys and desktop install/update/uninstall, signing, compatibility and feature parity where applicable; record exact SHAs, artifacts, outstanding gaps and rollback plans.
6. Release only after required independent reviews, protected gates and explicit owner authorization for merges, migrations, provider writes, paid services and production deployment. Passing CI alone is not production acceptance.

### Dot engineering continuity protocol
Treat this document as the single authoritative backlog and acceptance contract. On every authorized session: inspect Master Plan + open PRs + exact-head CI → choose the highest-priority unblocked dependency → implement minimal cohesive changes in the owning PR → run focused and broad tests → record SHA, evidence, failures, blockers and next task → continue with the next eligible task within session/tool/approval limits. If blocked, preserve a resumable checkpoint and advance another independent permitted task. Do not mark incomplete work certified, invent results, bypass governance, merge or deploy without required authorization. Do not stop merely because one PR increment is complete; resume from documented checkpoints in subsequent sessions. Front web/desktop readiness runs in parallel where independent, but final certification requires integrated Core/Nexus/Voice acceptance.


### FRONT-007 — Founder-approved Driving Voice Mode for first mobile release (2026-12-09)

**Scope/sequence:** Driving Voice Mode is required in the **first native iOS/Android mobile release**, after the initial Core/Nexus/Voice/authenticated-web/packaged-desktop launch. It does not change prelaunch gates, create a separate CarPlay app, or imply a CarPlay dashboard entitlement.

**Experience:** Start, conduct, interrupt, and end a voice-only Gravitre chat using the phone and supported vehicle audio (Bluetooth/CarPlay audio routing), without typing or interacting with a screen while driving. Automatically save each conversation in the existing authorized conversation history, with date/time, title, resumable continuity and optional transcript/summary/follow-ups for review when parked. Preserve shared conversation and governance contracts; do not create a parallel voice history service.

**Security/privacy:** Disclose automatic conversation saving and honor user consent, tenant isolation, retention/deletion/export, and existing proprietary-data non-retention and user-selected connected-storage requirements. Do not silently store raw audio or proprietary connected-source content. Resolve permitted transcript/history fields and destination before certification.

**Owners and acceptance:** Claude/Front: native interface, history and lifecycle; Voice: duplex conversation, interruption and physical latency; Core: secure sessions, authorized persistence and retention; Nexus: existing authorized context. Algo integrates; independent auditor reports evidence. Require real iOS and Android device/car-audio tests for routing, lock/background behavior, call interruptions, reconnect, safe voice-only control, automatic history persistence, resume, consent/deletion and cross-tenant isolation. No certification from mocked/synthetic tests alone. Preserve 12 QA lanes, existing branding, and postlaunch FRONT-007 sequencing.


### FRONT-007 — Conditional Apple CarPlay and Android Auto dashboard support (founder decision 2026-12-09)

**Target:** Founder wants Gravitre to appear as a selectable app icon on Apple CarPlay and Android Auto dashboards (alongside compatible apps such as Spotify/Maps), offering driver-safe voice conversation and saved chat history. Dashboard integration is distinct from the already-required phone-based Driving Voice Mode using vehicle audio.

**Eligibility gate:** Front/Claude with Algo must investigate current Apple CarPlay entitlement categories, Google Android Auto approved app categories, applicable templates, restrictions and review process. Verify whether Gravitre's general-purpose business AI voice assistant is permitted; request documented guidance/approval where appropriate. Do not misclassify the app to circumvent platform policy. Dashboard support is conditional on eligibility and platform approval, not a guaranteed feature.

**If permitted:** Implement compliant minimal-distraction dashboard UX using existing Voice/Core/session/history and privacy contracts; test on relevant simulators and real vehicle hardware, then submit through applicable platform review. **If not permitted:** Record the evidence and continue shipping the phone-based voice/car-audio/saved-history experience. Do not block initial web/desktop launch or standard postlaunch mobile release solely on unavailable automotive entitlements without a new founder decision. Maintain existing QA gates and ownership.


### Cross-platform release packaging and founder distribution handoff · 2026-12-30 (local)

**Founder direction.** Complete all relevant Core, Nexus, Voice, Front and Integration Master Plan engineering, reconcile all 43 findings to actual implemented and verified evidence, and deliver a coherent, cross-device Gravitre product. The full product target includes browser/responsive web, installable Desktop (Windows, macOS and Linux), native iOS and Android, phone-based driving voice mode, and Apple CarPlay / Android Auto dashboard applications where eligible. Preserve platform-specific launch sequencing and the existing conditional dashboard entitlement rules; this is not an authorization to deploy, purchase, publish or waive post-production QA. Do not claim a native app or dashboard is ready merely because the browser works.

- **One authoritative system:** all supported surfaces use the same permission-scoped server contracts for workspace identity, conversation, Goals, evidence, objective/approval state, executions, receipts, Intelligence and relevant notifications. Local cache is disposable, versioned and reconciled after disconnect/restart; no parallel business-state authority, repeated action or stale authorization. Prove cross-client handoffs, synchronization, tenant isolation, no duplicated charges/results, read/dismiss parity, offline/reconnect behavior, accessible controls, relevant platform-specific presentations and safe in-car interactions in synthetic QA. Retain actual signed installation, live device and hardware checks in the approved post-deployment QA checklist.
- **Release deliverables:** inventory current actual client source/build targets and reuse existing packaging; finish reproducible installer/app bundle builds using matching version/contract manifests, signing and updater configurations, installation/removal/reinstall/update methods, secure browser session handoff, logout/revoked access, persistent authorized session and recovery. Desktop must have real installable deliverables for the founder's laptop (not only build receipt JSON); provide signed, notarized macOS DMG/app and trusted-signed Windows MSI/EXE (or approved store package) with checksums, clean install instructions and safe update/rollback steps when credentials and release are approved. Match the download listing and version to the packaged app. Native apps require equivalent versioned builds, permission explanations, secure session storage and distribution-ready metadata; separate platform entitlement, store review, signing and real-device gates remain explicitly tracked.
- **Complete three-OS Desktop commercialization (Founder clarification):** Windows, macOS and Linux are all explicit product completion deliverables. Reconcile the existing Windows distribution before changing it; current `apps/web/public/desktop/latest.json` advertises v0.3.0 for Windows EXE/MSI, macOS Apple Silicon/Intel DMG and Linux amd64 AppImage but marks the release unsigned. A manifest URL is not proof an artifact is accessible, current, signed, compatible or installable. Inventory actual downloads/builds, supported architectures and operating-system versions, dependencies, updater keys and visual/functional differences. Preserve working packages and design a consistent native-quality experience appropriate to all three systems (shortcut, tray, permissions, accessibility, theming, window and installation behavior). Produce actual release-ready artifacts: trusted-signed Windows EXE/MSI, Developer ID-signed/notarized macOS Apple Silicon and Intel or universal DMG/app, and supported Linux AppImage plus suitable distro-native packages where justified by the compatibility matrix. Document Linux distribution, dependencies, checksums/signatures and update mechanism; no unsupported architecture or distro claims. Use the single canonical shared backend and existing Tauri shell, not separate engines. Verify package build and integrity synthetically; actual fresh install, sign-in, use, update/restart/session continuity and uninstall/rollback on all three OSes are separate post-deployment hands-on QA. Provide verified download links appropriate to authorized release, supported OS matrix, customer installation steps, privacy/permissions, versioning/support and founder checklist for signing credentials and distribution approvals. Do not pay for certificates or submit stores/deploy without approval. Complete the commercialization handoff, not merely CI build receipts or unsigned links.
- **Existing browser extension / installer refresh:** explicitly include the Chrome extension in `apps/extension` (distinct from FRONT-005 responsive web) as an updated, commercially ready companion, not a new browser or rewrite. Founder reports an existing published listing linked from gravitre.app that is outdated; verify its identity, current store version and matching download link before changing. Inventory and optimize existing popup, sidebar, context and optional site permissions, Voice/Chat, approvals, session refresh/logout/revocation, connected app access, design tokens, privacy and shared state. Reuse the existing packaging script `scripts/package-extension-chrome-store.py`, unit/browser synthetic tests and source paths; test installed-extension behavior separately in post-deployment QA. Prepare a version-incremented, complete submission ZIP, reproducible build manifest, permission review, store metadata/screenshots and plain instructions for the founder to update the **existing** Chrome Web Store item using its publisher account and 2FA; do not create a duplicate listing or submit without approval. Verify gravitre.app's download/install links against the approved current version after authorized release. Treat installable web app/PWA separately where actually supported. Maintain clear distribution status for the updated desktop, native mobile and browser packages; preserve and enhance existing functionality and design, do not rebuild already working pieces. [Official Chrome update process](https://developer.chrome.com/docs/webstore/update).
- **Founder-ready distribution instructions:** provide a single plain-language checklist of required company accounts, D-U-N-S/legal identity, sign-in and 2FA, developer program enrollment/fees, developer roles, certificates/App IDs, provisioning and signing keys, App Store Connect/TestFlight, Google Play Console organization verification, upload key and Play App Signing, app bundles, privacy/data safety and deletion disclosures, store assets, internal testing/review and publish actions. Apple documents a [voice-based conversation CarPlay category](https://developer.apple.com/documentation/carplay/voice-based-conversation); request the relevant entitlement only with founder approval and verify accepted capabilities and supported OS versions before shipping. Android Auto eligibility must be checked against the [actual supported categories](https://developer.android.com/training/cars), not assumed or misclassified. Provide costed signing/distribution options for Windows and macOS (direct download vs store), secure restricted credential handling, designated steps the founder must personally complete, and actual installation/update test instructions for the approved laptop/phone/car. No enrollment payment, external submission or credential sharing without explicit approval. Engineering completion, founder packaging handoff, post-production QA and marketplace approval are distinct statuses.

### M1 exact-candidate convergence checkpoint — 2026-12-16 UTC

**HOLD / NOT CERTIFIED.** The latest registered [integration handoff #638](https://github.com/cesarbohjr/gravitre-saas-backend/issues/638#issuecomment-7762017801) identifies `4cc1255890bcba4d239398193c189adc953eda74` / tree `0270736ab0290977cbfcab41e4bd2dba196620e2`; the lifecycle/recovery qualification lane pinned `e05c3b63802827af57bf135945ae0da0c3c2c219` / tree `158eb0fa1c151fa158183856a705420f7d8e61e9`. GitHub's exact comparison reports diverged ancestry (common `e47ef19be501da2e25fb57a71b49169a6e3751d1`). A bounded 15-file [blob-level reconciliation crosswalk](https://github.com/cesarbohjr/gravitre-saas-backend/blob/aaaff6ca3c0aa1435345b35455c6e0de4672c2d4/docs/delivery/m1-concurrent-candidate-crosswalk-2026-12-16.md) found six lifecycle-only paths, three clean textual three-way previews, four conflict files (six hunks), and two paths absent on 4cc12558. None is silently restored or overwritten; no new product pin or merge was made.

**Evidence:** [73/73 lifecycle checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49894914338) on e05c3b6, synthetic fixture only; [both approval/restart mechanics](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49893061950) on predecessor 97e0980, but adaptation and target verdict failed. [Security/workspace](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49897511650) and [same-pin signed-in recovery](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49897642668) are in progress; [backend shards](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49885186576) on bf814825 remain incomplete, with 17 skips and zero recorded pytest errors in the four completed reports. Prior results on either lineage are diagnostic/reference only until one agreed integrated build. No paid calls, production writes, development/main changes or premature twelve-lane QA.

**Earliest prerequisite:** Integration/Algo and Core reconcile both exact product lineages and resolve the named conflicts, then pin one immutable tree before remaining acceptance runs. Nexus owns S2-Q3 proposal evidence and E4 adaptation under the original one-sentence S2 contract, without fabricated target or bypass of consent/sample threshold. Gates 1–4, NEXUS-LEARN-001 (117 historical gates still blocked per handoff), NEXUS-DG-001, full code health, independent reviewer and owner acceptance remain required. No progression into capability expansion or M2 based on partial evidence. See [registered M1 checklist](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d05328c3557b078c375d178d59ca060362d6fecf/docs/delivery/M1_ACCEPTANCE_CHECKLIST.md).

### NEXUS-LEARN-001 F3 implementation checkpoint · 2026-12-22

The [signed workspace evidence](m1-gap-ledger.md#f3-signed-workspace-verification) on the private delta against `e2f4a8727022a3dbb2692d4e648d51e63ea27069` covers withdrawal across calibration, selection and source reliability. The reviewed stale-save repair is pending eligible integration and hosted qualification. Gate 4 remains open and production learning remains off.

#### M1 private verification · 2026-12-22

The [private candidate review](m1-gap-ledger.md#private-candidate-review-00481dd5) records NEXUS-LEARN-001 F3 and NEXUS-DG-001 local results. Integration owns the full-source disposable replay and surface handoff. No promotion or activation. Independent M1 WITHHOLD. Prior synthetic evidence remains at its own pin.

### M1 local candidate evidence · 2026-12-22

The [local qualification](m1-gap-ledger.md#local-qualification-00481dd5) resolves the missing signed replan import on the complete private source. Independent review accepted the two explanations, offline speech output, bounded CH-21 measurements and synthetic receipt/credit controls. Warm p95 and p99 increased in both pairings. No proof of better model decisions. Core and Integration require approved isolated hosted replay before this source can qualify. Independent M1 WITHHOLD. No activation or release.

### M1 · 2026-12-22 · Empirical ranking test

[Decision and latency evidence](m1-gap-ledger.md#decision-contribution-and-tail-latency-00481dd5). The verified Play learner changed a saved recommendation through one attributable outcome. The four-pair benefit test failed its frozen strict comparison. No replay or regrading. Nexus owns the unresolved benefit criterion. Core and Integration need an approved isolated hosted F3 route. Keep CH-21 open and production learning off. Independent M1 WITHHOLD.

### Decision Genome · predictive evidence prerequisite

[Benefit diagnosis](m1-gap-ledger.md#decision-genome-benefit-diagnosis-00481dd5). Nexus owns the remaining measurable decision benefit. The prior synthetic comparison assigned outcomes independently of the available predictors. Validate an independent predictive relationship on development fixtures before freezing a new protocol for independent review. No change to the gate or production learning.

### Decision Genome · timing and selection

[Development diagnostic](m1-gap-ledger.md#decision-genome-timing-signal-00481dd5). The synthetic update-age signal reversed across buying processes. The empirical selector lost 105 won selections in negotiation. NEXUS-DG-001 stays open. Nexus must address decision uncertainty and preserve useful switching before a new comparison is considered. No new grade or runtime change.

**M1 Gate 4 · 2026-12-23 · CH-11 HELD.** [Cesar assigned three dormant functions to Nexus](m1-gap-ledger.md#ch-11-dormant-nexus-functions). Each remains noncritical and requires demonstrated need and separate approval before activation or retirement. No learning credit or scope exception.

**M1 · CH-75 · 2026-12-23.** [Dependency and Web build evidence](m1-gap-ledger.md#ch-75-retained-web-inputs) covers the Web tree retained through `6f45b9e6`. The integrated build still requires independent qualification.

**M1 Gate 4 · NEXUS-LEARN-001 / NEXUS-DG-001 · 2026-12-23.** [Private capability reconciliation](m1-gap-ledger.md#private-capability-reconciliation) identifies two uses of one Play feedback update and four consumers that do not themselves update a learner. These six proposed classifications are pending independent review. All individual gates remain open. The combined product and audit changes are NOT INTEGRATED. Preserve the existing production learning hold.

### M1 development qualification · 2026-12-23

[b428b70f](https://github.com/cesarbohjr/gravitre-saas-backend/commit/b428b70f3f623bf5116914d75c3d1c5fd38d54a1) / `9ccf47197f33b00b8f0d4c495a35e4c92a05c5d4` integrates the reviewed private-workspace consent path, saved-revision explanations, guarded strategy ordering and capability reconciliation. The founder authorized separation of the two held CRM cases. See the [qualification matrix](m1-gap-ledger.md#provider-free-qualification-b428b70f) for the one hosted batch, failed checks and scoped local corrections. No held action, blind comparison, F7 rescore, production change or release. Gates 1–4, independent approval and owner acceptance remain open.
