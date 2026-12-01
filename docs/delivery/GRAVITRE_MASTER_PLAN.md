# Gravitre Master Plan
**Canonical umbrella entry point — Voice · Core · Nexus**
Status: BUILDING / NOT CERTIFIED. Owner-directed architecture and dependency-first engineering policy. Checkpoint: 2026-12-01 UTC. This index governs execution sequencing across the linked plans; it does not replace their detailed technical acceptance, existing owners, historical finding IDs or release safeguards.

## Resume protocol (for every new ChatGPT/Codex/engineering session)
Open this file on the current head of feat/master-qa-tranche27-orchestration, not a pinned historical copy. Read the linked scope documents relevant to the next action and the latest checkpoint below. Independently resolve current heads of Track A, Track B and DEC-011 experiment; fetch exact-SHA Actions results and relevant job logs/artifacts. Check concurrent changes before editing. Reconcile the historical register and dependency eligibility; resume the earliest unmet prerequisite without repeating certified work. A checkpoint is historical evidence, not a live dashboard; live GitHub readback overrides stale status. Never infer completion from commit messages or green unrelated workflows. Publish bounded changes with expected-head checks, no force push. Update this checkpoint after each meaningful batch, including exact SHA, evidence, actual failures, prerequisites, outstanding gates, next action and owner. If the master branch cannot be updated safely, preserve a branch-local handoff and reconcile it on the next session. No production merge, deploy or provider write authorization follows from this plan.

New-chat prompt: "Continue the Gravitre Master Plan. Read docs/delivery/GRAVITRE_MASTER_PLAN.md on feat/master-qa-tranche27-orchestration in cesarbohjr/gravitre-saas-backend. Refresh all branch heads and CI evidence, reconcile prerequisites, and execute the next eligible engineering action. Preserve existing certified work and report exact-SHA evidence."

## Product objective
Gravitre is a proprietary autonomous business operating intelligence platform. It understands underspecified objectives, discovers authorized systems and knowledge, diagnoses business opportunities, composes or selects Plays/Agents/workflows, executes governed actions, independently verifies results and learns. Voice, chat, workspace, canvas, API and schedules share one intelligence and execution authority. A workflow builder is optional advanced control, not a prerequisite to accomplishing objectives.

## Three pillars
### Voice — Track A / PR #610
Proprietary human-like, natural full-duplex conversational and media runtime using Deepgram (Flux turn-aware recognition), ElevenLabs (streaming expressive synthesis; qualified baseline/candidates), Pipecat (pipeline orchestration), and Gravitre's proprietary media transport, turn identity, pacing, endpointing, interruption, recovery and speculative adoption. Match or exceed ChatGPT Voice, Claude Voice and Grok Voice on matched measurable behavioral scenarios; do not claim parity until real device/human and provider evidence. Shared CognitiveTurnKernel, objective/capability and governed execution owners; no separate voice brain. Preserve V0–V7 sequence and acoustic gates. See [Voice parity standard](voice-parity-standard.md) and [integrated plan](gravitre-master-qa-tranche27-implementation-plan.md). Track A owns voice-specific implementation; Track B consumes verified contracts.

### Core — Track B / PR #611
Existing shared intelligence, knowledge/context, canonical objective understanding, cross-department evidence, capability discovery, Agents/Plays/workflow builder and runtime, connector access, governance, durable receipts, UI/workspace, Computer Use, scheduling, proactive intelligence, forecasting, ML and verified learning. All scope and original acceptance obligations in [Autonomous business mandate](gravitre-autonomous-business-operating-intelligence-mandate.md), [Knowledge intelligence program](master-knowledge-intelligence-packs-program.md), [Platform cohesion](PLATFORM_COHESION.md), [Integrated implementation plan](gravitre-master-qa-tranche27-implementation-plan.md), [Remediation program](master-qa-remediation-program.md) and [43-finding register](master-qa-remediation-register.v2.json) are retained. Core owns semantic decisions and existing governed execution; never duplicate authority.

### Nexus — shared architecture / Track B implementation, Track A consumer
Proprietary intelligent event-streaming/coordination runtime extending existing domain_event_outbox, DomainEventRelay, specialized durable obligations and receipt owners. Eight capabilities: semantic event intelligence, causal graph, adaptive priority, autonomous composition, governed execution, self-healing recovery, predictive allocation, outcome learning. PostgreSQL durable authority; Redis disposable acceleration; notifications optional hints; periodic reconciliation mandatory. No raw audio transport through Nexus, duplicate broker/dispatcher or AI-controlled security. N0–N7 incremental gates; compare against tuned Kafka and current infrastructure on matched guarantees, latency, throughput, CPU, network, cost, recovery and verified outcomes. Superiority is a measured objective, not a present claim. Full [Nexus architecture](gravitre-nexus-architecture.md) is authoritative for detailed requirements.

## Logical implementation sequence
1. Inventory all active scope documents and actual owners, callers, schemas, dependencies and evidence; reconcile one dependency DAG.
2. Establish identity, tenant/environment isolation, authorization, durable state and privacy.
3. Establish Nexus event contracts, transactional persistence, consumer delivery, recovery and correlation.
4. Establish canonical objective, context, knowledge, reasoning and capability contracts.
5. Establish governed execution, approval/revocation, idempotency, cancellation, ambiguous commit recovery and independently verified outcomes.
6. Integrate voice/chat/workspace/API/agents/Plays/workflows across shared contracts.
7. Expand semantic routing, adaptive scheduling, forecasting and verified learning.
8. Optimize measured resource/latency bottlenecks, comparative benchmarks and scale.
9. Integrated fault, security and real customer-journey certification.
10. Controlled readiness, rollback, owner approval and rollout.

This is a dependency graph, not a serial restart: independently eligible tasks can proceed in parallel. Each item records canonical owner, hard prerequisites, downstream consumers, implementation and certification state, tests, migration/retirement and rollback. No dependent promotion while prerequisite evidence is missing. Reuse before creation; continuous downstream testing; retire only after parity. No promise of zero regressions. Full document-by-document graph reconciliation remains open.

## Mandatory integrated acceptance
Spoken and typed "increase sales by 15% this month" -> canonical metric/time window or clarification -> authorized discovery -> evidence-backed baseline (unknown if missing) -> ranked opportunities -> existing or composed executable resources -> required approval -> authorized sandbox effects -> independent provider readback -> durable outcomes -> measured KPI movement and verified learning. Repeat churn and revenue leakage. Mid-turn revision must preserve committed effects and prevent superseded pending actions. A target is not a promise. Plan generation, audio receipt, physical playback, provider effect and business outcome are separate evidence gates. Voice targets first meaningful audible response P50 <=500 ms and plan-only P50 <=5s excluding inherently lengthy external operations. Preserve existing candidate acoustic thresholds, 43 historical findings, 12 QA lanes, no unauthorized effects, no cross-tenant leakage, no stale authority, no silent lost obligations.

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
- [Nexus architecture](gravitre-nexus-architecture.md)
- [Historical Master Plan completion matrix](MASTER_PLAN_COMPLETION_MATRIX.md) (historical evidence; reconcile before treating as current)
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

## Next eligible engineering work
First shared action: reconcile actual SQL-backed DEC-011 failure from job 143076587697 with scheduler/SQL fixture and runtime authority; reproduce and repair only confirmed cause, certify full recovery, then controlled PR #627 integration and QA01/QA10. In parallel Track A may repair canonical metric ranking evidenced by job 143084582374 (avoid voice-only heuristics), certify neighboring objective/streaming tests, then execute isolated real-audio acceptance. Shared N0 inventory can progress read-only in parallel; no new event transport until authoritative producer/consumer contracts and recovery are proven. Advance DEC-012 governed Agent -> write -> durable outcome when prerequisites pass. Update this checkpoint on every substantive handoff.

## Status vocabulary
NOT STARTED / IMPLEMENTED / CI PENDING / CI FAILED / TARGETED PASS / INTEGRATED PASS / LIVE NOT RUN / CERTIFIED. A documentation commit is not runtime certification; a synthetic test does not establish live results. No production promotion until all applicable gates pass and owner approval is recorded.
