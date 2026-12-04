# Gravitre Master Plan
**Canonical umbrella entry point — Voice · Core · Nexus**
Status: BUILDING / NOT CERTIFIED. Owner-directed architecture and dependency-first engineering policy. Checkpoint: 2026-12-02 UTC. This index governs execution sequencing across the linked plans; it does not replace their detailed technical acceptance, existing owners, historical finding IDs or release safeguards.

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

### Core and Nexus acceptance preview with current Voice timing evidence — 2026-12-02 UTC

- Core PR #611 `94a2e561bc2d804f14de95e74c6457fbc17ad8d7` is running [QA01](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46942733105). At observation, the comprehensive backend job was running and all other applicable jobs returned had passed.
- Combined preview `d2a4f83ba7cebe1f73ef3b4b15923d18f86d41d4`, tree `9e309d03e04eb46776728092bee55a6cb25de78f`, has Core `94a2e561bc2d804f14de95e74c6457fbc17ad8d7` and Nexus `661157bbacbe6f10e19bad4f2af660a14f90d05d` as parents. The canonical compiler check and requirement-input hashes passed. In the hash-locked Python environment with disposable PostgreSQL 15.20 and a loopback-only network namespace, 6 versioned learning, 13 provenance, and 14 joined lineage cases passed with zero skips. JUnit SHA-256 `84dbcccfddf45c79b93474006c69c34b32cd1565f4e856e81f0d944a591e9bb6`. This is a local Core/Nexus preview. The Voice merge and production acceptance remain pending.
- Voice PR #610 `bc4ac0cb0bd76f85065beeb78384f8340627d806` passed the hosted [experimental pitch check](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46942515007). The [native transport matrix](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46942514791) completed 180 trials across nine configurations without a passing configuration. The best residual p95 was 349.3 ms against the existing 300 ms bound. In the [sender-clearing comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46942515023), all 40 trials missed the residual threshold, with baseline versus clearing p50 of 349.3 versus 352.0 ms and p95 of 381.3 versus 378.7 ms. Marker-to-cancellation was under 1 ms in both arms. Browser interrupt-to-marker p50 was 139.7 and 141.6 ms after clock-offset correction. Native output interruption return to final audible old-tone sample was approximately 218 ms and 212 ms at p50. This interval includes receiver and playback effects, and does not isolate either queue. Sender clearing alone is insufficient. Evaluate the input marker and downstream playback intervals separately before proposing a transport change.

### Integrated Voice, Core and Nexus preview — 2026-12-02 UTC

- Published [integration preview `09e70c888f5d461fa8aba4b31b98e71308b0057f`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/09e70c888f5d461fa8aba4b31b98e71308b0057f), tree `1dcdb667e81b70caa571d9f074efef0b97776949`, from Core `94a2e561bc2d804f14de95e74c6457fbc17ad8d7`, Voice `bc4ac0cb0bd76f85065beeb78384f8340627d806` and Nexus `661157bbacbe6f10e19bad4f2af660a14f90d05d`. The remote tree matches the locally tested tree. The preview preserves Core worker shutdown and Voice import warmup behavior, folds changed CI, provider acceptance and duplex jobs into QA01, QA12 and QA06, and regenerates canonical workflow routing. The 32 additional standalone Voice workflows still require coverage mapping. PR heads are unchanged.
- On that one source tree, locked Python and disposable PostgreSQL with loopback-only networking passed 112 targeted cases with zero skips. Coverage includes startup, spoken objective and shared ranking, governed acceptance and durable DEC-012 outcomes, Voice preferences and provider adoption, and Nexus learning, outcome provenance and joined execution lineage. DEC-012 verifies idempotent replay during active approval and denial once execution is terminal. Six additional synthetic Voice V2 pipeline cases passed. The dependency-input hash checks, pip consistency check, compiler check and 27 compiler/routing unit cases passed. Backend and Voice pipeline JUnit SHA-256 digests are respectively `d894385c2a8a7532daf76ddf0a2ccd91053b271b6dc295fed9cc9352d181dcfb` and `f3e1bd66fece40d00d0e78c71b41ec157304d524ab23a113843e0ff3c9043063`.
- Core PR #611 returned nine passing lane runs at its exact head. [QA01](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46942733105) still had comprehensive backend pytest in progress. The locked Docker image build is outstanding. No hosted common-preview acceptance is recorded.
- Voice PR #610 passed [objective regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46942514819), [speech engine reference](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46942514963) and the experimental pitch check on its exact head. [Voice Identity](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46942514781) failed during the real-WebSocket synthetic recovery case because the browser did not receive strict session readiness. The [duplex guard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46942515030) failed its adaptive-buffer promotion check. Native interruption evidence still exceeds 300 ms p95. Physical and provider audio acceptance remain open.
- The Nexus branch's [hosted CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46848149539) failed its web dependency audit. The current Core head passed the QA01 dependency audit. The integrated preview still needs its own hosted dependency audit and acceptance. The historical 43-finding register is unchanged.

### Voice browser recovery correction and integrated rerun — 2026-12-02 UTC

- Voice PR #610 advanced to `2620ca770b0636db3f4c12cf9ff23129fd99e0e0`. The synthetic recovery browser test previously opened its socket from the default HTTP harness, which replaced the socket with the Deepgram mock and returned `Results` instead of `session.ready`. The test now selects Pipecat explicitly and waits for harness readiness. TypeScript syntax and the isolated Pipecat WebSocket smoke passed, including strict readiness, the intentional missing original PCM, reply recovery and the interruption acknowledgement. The [exact-head duplex browser guard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46950858551) was queued at observation. Full browser recovery and native timing remain open.
- The [updated common preview `51b27eac26757d8db8f17afd0af0bc5c48297bfd`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/51b27eac26757d8db8f17afd0af0bc5c48297bfd) includes that Voice commit and matches local source tree `ef65812f2d9c4bf55299319548b0cc8342ccdc70`. The isolated backend suite passed all 112 cases again with no skips. Six selected synthetic Voice V2 cases passed. JUnit SHA-256 digests are `43402120df38df6739c1571b5eccfc6d5d310c2da9621f0efe8ffa08e40984ff` and `762ce38b09ba0bf44abc431d4e59069b4733ac82b843b2ea2ff583403b64555e`. Core comprehensive QA01 was still in progress. Evidence remains on this handoff branch to avoid superseding the active Core job.

### Canonical Voice checks and hosted recovery evidence — 2026-12-02 UTC

- Registered objective regression, Speech Engine SDK reference and preference migration/rollback in existing QA06 on [common preview `19f9bffbb1e62c803993b8f58bd31367bd34d0ad`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/19f9bffbb1e62c803993b8f58bd31367bd34d0ad), tree `31c8bdbce8558771a09ee3996af898b63858af36`. The compiler and 27 parity/routing tests passed with 12 installed workflows, 99 retained sources, 131 jobs and 104 automatic source-event contracts. The [workflow consolidation record](https://github.com/cesarbohjr/gravitre-saas-backend/blob/19f9bffbb1e62c803993b8f58bd31367bd34d0ad/docs/delivery/master-qa-workflow-consolidation.md) maps all 32 Track A additions. Three are registered. The other 29 retain their Track A coverage pending parity, including Identity's distinctive Python/Vitest checks and the native evidence producers and consumers.
- The isolated rerun passed 112 integrated backend cases and 44 selected shared objective cases with zero skips. The objective network guard exposed real client construction in the typed/spoken test's expression-state persistence. The test now injects an in-memory store while keeping the shared runtime path. Eleven isolated PostgreSQL preference cases and seven speech reference cases passed. The latter includes the pinned ElevenLabs 2.77.0 SDK wire-protocol case with synthetic credentials. Integrated, objective, preference and speech evidence SHA-256 values are `822c28e0fcb8869ec9e5b77fde89746ba590831ea058bbd6471dde7c7ec876e4`, `ee24020da01345865715c4c7b909bad1967cf42ba1f9707d1731db8c46591659`, `5838c7a8ae4fb3abc44b16bd7b1d319b2c36713075fcad432d571279cb742bae` and `d781fd2e63ed41b4f0a18e59664464ccde5f90cf81658497b606b4ebf30ef5c5`.
- Verified the [exact-head Voice duplex capture artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46950858551/artifacts/15646045504) on `2620ca770b0636db3f4c12cf9ff23129fd99e0e0`. Its manifest SHA and file digests match. All five browser cases, nine cancellation cases and 30 PCM cases passed. Eight synthetic continuity scenarios had zero violations. The adaptive and Identity results were still pending. The [native matrix](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46950858371) completed all 180 trials across nine configurations with zero passes and a best interruption residual p95 of 352.0 ms against the 300 ms bound.
- [Core QA01](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46942733105) remained in backend pytest at observation. The independent Docker attempt obtained Docker 28.3.3 and reached isolated daemon startup. The execution environment denied Unix control-socket creation before image build. The independent PostgreSQL/Python results remain valid for the selected cases. Locked image build and hosted acceptance on the common preview are outstanding.

### Voice startup latency attribution — 2026-12-02 UTC

- [Voice Identity artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46950858252/artifacts/15644638397) verified on Track A `2620ca770b0636db3f4c12cf9ff23129fd99e0e0`. Its manifest and file digests match. It contains 264 Python, 51 Vitest and five Playwright cases with zero skips. The same-head [duplex comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46950858551/artifacts/15644653058) evaluated 216 scenarios. The adaptive candidate had zero acoustic failures and zero accumulated gaps. Its startup p50/p95 of 261.5/450.9 ms exceeded fixed at 239.9/378.9 ms. The promotion gate rejected it.
- The [integrated preview `29acff88be5c113b68841931976c14b65041ef91`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/29acff88be5c113b68841931976c14b65041ef91), tree `7473e8ed5bc901b81bcca25ed2cf9e75ffa737e5`, adds packet-supply startup diagnostics to the existing synthetic continuity harness and promotion report. It preserves production playback and the promotion criteria. Three focused tests passed. The updated harness passed eight local Chromium continuity scenarios with zero violations. Replaying 432 recorded reply traces reproduced the prior supply deficits and the two promotion failures. Adaptive startup p95 under uniform jitter was 459.9 ms, with p95 of 281.5 ms required by the optimistic supply model and 239.0 ms above the per-reply bound. These independently computed percentiles are not additive. The reported bound excludes worklet delivery and FIR delay and is for diagnosis.
- [Core QA01](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46942733105) was still running comprehensive backend pytest. Track A remains on its verified Identity head. The locked image and integrated hosted gates remain outstanding.

### Core comprehensive acceptance and common-tree runner — 2026-12-02 UTC

- Core PR #611 at `94a2e561bc2d804f14de95e74c6457fbc17ad8d7` passed all ten automatic PR lanes. The comprehensive [QA01 backend job](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46942733105/job/143683395758) reported 17,755 passed, 97 skipped and 14 passing subtests. Remaining backend job stages and the current dependency audit also passed.
- The [common preview `5e9f61c59e78e69a0716fab0e08385a6abb349b2`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/5e9f61c59e78e69a0716fab0e08385a6abb349b2), tree `71d376123198e14b5d6652c3d41ccd5a5335a098`, adds the integrated mode to the existing locked runner and registers it in QA12. One image and one network-disabled container run Core, Voice and Nexus in order against the same archived source SHA. The preview push route selects only the offline runner for acceptance, with no provider credentials or deployment. Workflow compilation, actionlint, 28 compiler/routing tests, requirement-input hashes and mocked runner dispatch passed. [Hosted QA12](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46960958632) selected the expected job and reached build-and-run. Image and execution results remain pending at observation.
- Track A's hosted comparison shows the policy difference is concentrated at 1× delivery. Adaptive startup p95 was 458.9 ms at 1× and 338.9 ms at 2×, versus fixed at 380.0 and 338.9 ms. Replaying 144 reply traces through the actual queue implementation with a reduced 320 ms guard floor and 40 ms deficit margin improved modeled p95 from 480.0 to 449.9 ms, with two rebuffer events versus zero. Smaller reserves produced stalls beyond 20 ms. The experiments used recorded arrivals and synthetic samples. No policy or threshold changes were made.

### Locked offline common-tree acceptance passed — 2026-12-02 UTC

- [Hosted QA12](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46960958632) built the locked image and passed the integrated suite on `5e9f61c59e78e69a0716fab0e08385a6abb349b2`, tree `71d376123198e14b5d6652c3d41ccd5a5335a098`. The [exact-head artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46960958632/artifacts/15648711778) identifies image `sha256:a0130a0c91fae19f8444c5eea673329b88ca71a6f39aec47b4399af6731c9e9b`. ZIP SHA-256 `19554e79994aa9057dbcd9b23d34e33c4a10def744a4b2540f26f6e09cac1003`. Readback matched all five runner hashes to source and checked each JUnit case.
- One network-disabled container passed 17 compiler and 11 routing cases, 14 Core joined lineage cases, five real PostgreSQL/Redis recovery cases, six synthetic Voice pipeline cases, 28 Voice governance cases, six Nexus learning cases and 13 Nexus provenance cases. All 72 pytest cases passed with zero skips. This satisfies the locked offline execution gate on the common tree. M1 remains open for applicable hosted workflow parity and native, physical and provider evidence. M2 and M3 dependent certification remains pending.

### Hosted common-tree parity and web playback test reconciliation — 2026-12-02 UTC

- [Preview `5f5a9abec7eaa3c9dd05f4b2aa8639786b524ed3`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/5f5a9abec7eaa3c9dd05f4b2aa8639786b524ed3) enables the existing Core CI and four QA06 sources on the isolated preview push, alongside locked QA12. Compiler and actionlint passed with 12 lanes, 100 sources, 132 jobs and 106 automatic event contracts. All 28 compiler/routing tests passed. The check of all 12 lanes selected only the reviewed sources even for paths associated with live checks. Hosted job readback confirmed provider jobs stayed skipped.
- On that exact SHA, [QA12](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46966098290/artifacts/15654050928) passed nine locked checks including 72 pytest cases with zero skips. Artifact SHA-256 `29e90c6923290a727906ffbe749611f1b125b7f65f79cda911145991e6fb9aa0`. [QA06](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46966098198) passed 11 preference cases, seven speech reference cases, 44 objective cases, six synthetic pipeline cases and 28 governance cases. Browser and adaptive comparison were still running. QA01 dependency audit passed. Its web job exposed six assertions across four test files tied to pre-generation playback behavior.
- [Correction `f20d303ec91bf34f5a0dbcc31af84a2197300373`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/f20d303ec91bf34f5a0dbcc31af84a2197300373), tree `3d32b32a3d4a99e8e101fff794b2e1a46babc597`, updates the four tests to exercise reply identity, cancellation epochs and the standing jitter policy. The flush test verifies denial of audio from the cancelled reply and admission of the next reply. Production code is unchanged. All 97 focused web cases passed locally. [QA01](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46966924218) is pending behind the prior comprehensive run. [QA06](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46966924431) and [QA12](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46966924221) are running on the corrected SHA.
- Replayed the [40 matched native onset trials](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46950858314/artifacts/15645035645) on Voice `2620ca770b0636db3f4c12cf9ff23129fd99e0e0`. Early onset changed input-to-marker p95 from 159.1 to 148.8 ms. Server marker-to-output-interrupt-return p95 remained about 1 ms. Measured residual p95 moved from 333.3 to 322.7 ms, still above the 300 ms limit. The clock-corrected post-return interval to the last old tone was approximately 192.8 vs 174.5 ms at p95. That interval includes downstream receiver and playback effects. These separate percentiles are not additive.

### Reconciled web suite and patched Next.js preview — 2026-12-02 UTC

- On `f20d303ec91bf34f5a0dbcc31af84a2197300373`, the full local web unit suite passed 2,064 cases across 326 files. QA01's repository guard scripts, lint and typecheck passed locally. Exact-head [locked QA12](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46966924221/artifacts/15653872415) passed 72 pytest cases with zero skips and 28 compiler/routing cases. The [exact-head synthetic duplex artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46966924431/artifacts/15653897831) verified five browser, nine cancellation and 30 PCM cases plus eight continuity scenarios with zero violations.
- Local build on Next.js 16.4.2 compiled but stopped on the package security advisory check. The [patched preview `e7fb48a28f1f22c689c6b08707ee821bb2667fae`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/e7fb48a28f1f22c689c6b08707ee821bb2667fae), tree `f616be6f37d58266ad085c04791d65b27e938cfe`, pins Next.js 16.4.5 in root and web locks, with matching frontend tooling. The [maintainer advisory](https://github.com/vercel/next.js/security/advisories/GHSA-rhh4-g77r-r9qj) lists 16.4.5 as patched. Frozen dependency installs, all 2,064 web unit cases and the production build passed on the patched tree. The web audit returned zero `next` advisory entries and zero critical findings. Other advisory entries remain. No production deployment was made.
- Exact-head [QA01](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46968586713) is queued behind the first common-tree comprehensive run. [QA06](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46968587486) and [QA12](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46968586744) started on the patched head. M1 remains open pending applicable hosted parity and native, physical and provider Voice evidence. M2 and M3 certification remains dependent.

### Matched Voice browser readiness — 2026-12-03 Vancouver

- Core plan `5fb76af23e17aacc0c977765798195e9a0f9bc0e` keeps WebRTC as the leading path for comparison and Gravitre PCM as benchmark/fallback. Reviewed the [provider-free exact-source browser artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47229030780/artifacts/15784757688) from `cc45840bb89d72e6a2b4076d65c545ae9088afb6`. Chromium rendered at 44.1 kHz in all three arms. Native control received packets and recorded zero audible blocks. With muted receiver activation the native arm recorded 97 audible blocks, and PCM recorded 31. These counts demonstrate startup in the fixture, not comparative latency. The independent joined Core/Nexus/Front job on that run passed.
- On Voice PR #610, the previous [live job](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47198707421/job/144583977318) stopped before valid acoustic measurement and logged missing `av`. [Voice correction `a2fd2540276f4e6b71d046ebcaa9d2084913498f`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/a2fd2540276f4e6b71d046ebcaa9d2084913498f) uses the isolated media requirements before paired runs, carries muted receiver activation into the matched test harness, and accepts 44.1 kHz render evidence. Correlation uses bounded windows while reported timing uses native sample frames. Four codec checks passed locally, including 24, 44.1 and 48 kHz and rejection of identical-sounding replies. TypeScript/TSX syntax and the unchanged workflow event and environment gates were checked. The [exact-head duplex workflow](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47231179809) started with the existing non-paid trigger. The matched live results, 300 ms limit, and physical and governed-tool acceptance remain open.
- Common preview `fd035f953f4609b08f0c84d2b770dd73c47e8ec1` passed [locked QA12](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46980243942). Its [QA01](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46980243920) web, integration smoke, shared runtime and dependency jobs passed, while comprehensive backend pytest was cancelled. [QA06](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46980244125) passed its synthetic browser and objective jobs, with adaptive promotion still failing. No production transport or learning activation occurred.

### Provider-free native reply-trace DTLS qualification — 2026-12-03 Vancouver

- [Original run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47233382928) and [host-only rerun](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47234146829) produced no interruption measurements. In the host-only artifacts all 12 trials selected host-to-host ICE, but Chromium remained the DTLS server in `connecting` and no original audio rendered.
- [Controlled role comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47235505226) used source `7ab08a72c4838468146d5606511163121fc1d044` and held the host-only poll fixture fixed. The [active-answer control](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47235505226/artifacts/15789227149) reproduced the pre-audio stall in six of six trials. The [passive-answer arm](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47235505226/artifacts/15789385652) passed six of six. It measured zero ms of stale audio after the local cut, zero stale windows, replacement onset of 18.7–32.0 ms, and rejected the 24 invalid proof probes. These are provider-free fixture observations. The 300 ms gate remains unchanged.
- [Passive-answer push proof](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47235982074/artifacts/15788672621) passed six of six on the same source. All six acknowledged the data channel and delivered proof messages. Each measured zero ms after local cancellation, zero stale windows and 21.3 ms to the first replacement sample. All 24 invalid proof probes were rejected. The comparison only changes which peer initiates DTLS in the test fixture. No paid run, change to production transport, or transport certification.

### Matched provider-free Voice preflight — 2026-12-03 Vancouver

- Voice PR #610 remains at `a2fd2540276f4e6b71d046ebcaa9d2084913498f`. The exact-head [duplex guard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47231179809) had a passing capture job and three passing adaptive shards, but failed the separate adaptive promotion gate. The live job was skipped. Core PR #611 and the authoritative plan branch remain at `5fb76af23e17aacc0c977765798195e9a0f9bc0e`.
- The [isolated matched preflight](https://github.com/cesarbohjr/gravitre-saas-backend/commit/8d3b641188d2aca560ad20adc336c1fcf0a32146) extends the exact Voice head. Host-only ICE and an aiortc passive answer let Chromium initiate DTLS in the existing matched test harness. The opt-in offline arm uses scripted turns and distinguishable tones with the same native and Gravitre PCM paths, muted browser activation and same-clock, reply-tagged audio attribution. It checks both audible replies, in-reply continuity, the single requested cut and no old audio after replacement. The fixed PCM default and 300 ms cutoff are unchanged.
- The initial hosted attempts stopped before Chromium because system FFmpeg was missing. Corrected source `8d3b641188d2aca560ad20adc336c1fcf0a32146` installed FFmpeg and passed all four codec checks in [hosted run 47240229298](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47240229298). One trial on each arm rendered audible output and recorded one interruption event (native 476 audible render blocks, PCM 374). Neither trial produced a valid interruption measurement. Native reached the PCM-only presence watchdog despite rendered WebRTC audio. PCM could not retrieve its sealed source reference after the client stopped. [Artifacts](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47240229298/artifacts/15791128367).
- Follow-up `d9ae1f9be18c5c42b1fdaa35502e70cee915f333` seals the paired source reference on the observable socket disconnect and saves the provider-free render witness with its source. The synthetic native test uses that witness as playback evidence instead of requiring the PCM-driven presence state. This does not change the product watchdog or validate its native behavior. Four local codec cases and a mocked socket seal check passed. A separate codec-only 44.1 kHz phase sweep identified unaligned edges that still fail attribution. Those windows remain inadmissible, and the corrected browser comparison remains open. No live provider run, production change, or milestone certification.

- [Run 47242533153](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47242533153) verified repaired PCM reference retrieval and orderly pipeline shutdown on `d9ae1f9be18c5c42b1fdaa35502e70cee915f333`, but produced no valid comparison. The native trial rendered audio but had no authoritative interruption: the driver issued the cut approximately 1.9 seconds after submitting its one-second reply. PCM captured 1,116 blocks and both reply IDs, but rejected two different adjacent render quanta with the same Chromium frame stamp. No samples were silently discarded. [Raw PCM artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47242533153/artifacts/15792795094).
- [Test-only correction `c7ae6f9940ab8a6323a94b2f8d18d6467659c1fa`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/c7ae6f9940ab8a6323a94b2f8d18d6467659c1fa) arms a one-shot browser-side cut at the 40th audible block, retains the raw clock beside a consecutive sample counter, and permits only an isolated one-quantum stamp error with a conservative allowance added to timing. Synthetic-only edge matching keeps both existing correlation thresholds and retains the original 16 ms timing window. Tests reject missing audio quanta and indistinguishable replies. Six local codec and regression cases passed. Replaying the prior PCM artifact with inferred clock labels was diagnostic only and does not qualify the old trial. The [first exact-head hosted attempt](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47243902564/attempts/1) exhausted its 20-minute limit during system FFmpeg installation. The Ubuntu mirror took 19 minutes 43 seconds to fetch the packages, and no browser trials started. Requested [attempt 2 on the same SHA](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47243902564/attempts/2) without changing code or enabling providers. Exact-head hosted evidence remains required before any separate live approval. [Attempt 2](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47243902564/attempts/2) reached Chromium and passed all six codec and clock cases. Both arms rendered audio and emitted exactly one interruption event in the first pair. Both source-and-render captures were retained. Attribution rejected native frame 80,221 (108.2 ms before the cut, with a brief drop in signal) and PCM frame 51,299 (2.2 ms after the cut, during the fade). The test stopped after that pair by design. No valid timing or continuity result and no transport winner. Next, reproduce those recorded edges locally and validate a bounded attribution correction against both the captures and genuinely ambiguous or interrupted signals before repeating the six-pair gate. [Captured evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47243902564/artifacts/15792798475).

- [Fixture attribution and six-pair evidence on `1f3b72fe8f95ab3b29aa845b7be1ad735bc59a2b`](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47251562969). Synthetic edge matching now compares waveform shape across active one-millisecond bins without depending on gain, retaining the existing correlation thresholds and timing bound. A separate raw-sample continuity check rejects four consecutive quiet bins bracketed by evidence of the same continuous reply. Replay of the prior PCM capture attributed both replies with a 21.16 ms diagnostic upper bound. Replay of the prior WebRTC capture reported a raw quiet gap inside the old reply, not a successful timing result. Seven local regressions passed, including an injected within-window gap and overlapping reply signals. The provider-free harness waits for a quiet capture tail and runs all six pairs even on a failure. The live-provider settings and 300 ms p95 gate are unchanged.

- The [six-pair run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47251562969) verified all 12 browser attempts and seven codec/clock checks on the exact SHA. PCM qualified four of six trials at 13.92–18.25 ms and rejected two identical short fade tails. WebRTC qualified zero of six, with five raw continuity failures and one ambiguous tail. [Paired captures](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47251562969/artifacts/15802502125).
- [Follow-up `b83ab07a76de2317e4d3b3c86e541215159dc2d1`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/b83ab07a76de2317e4d3b3c86e541215159dc2d1) validates a short PCM fade at the source phase shared with the preceding waveform. The tail must independently match at that source offset and polarity. This repaired both captured PCM rejects locally and cleared none of the captured WebRTC failures. Eight local checks passed, including replacing the tail with the other reply and testing a within-window continuity gap. Results from replay do not count toward the hosted gate.

- [Exact-head rerun on `b83ab07`](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47252576634) completed six paired browser trials and passed all eight codec and clock checks. Gravitre PCM passed six of six at 44.1 kHz, with 10.95–26.96 ms residual and 26.96 ms nearest-rank p95. Qualified PCM trials showed no in-reply continuity gaps or false cuts. WebRTC qualified zero of six: two raw old-reply continuity failures and four unresolved attribution failures. No WebRTC p95 or matched transport pass. Keep the 300 ms p95 cutoff, capture native sender queue and RTP timestamps on the next isolated action to separate sender underflow from codec or receiver behavior, and leave live providers and production paths unchanged. [Exact-source trial records and all 12 captures](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/47252576634/artifacts/15802402330).

## Next eligible engineering work

Core owns the remaining applicable hosted acceptance on the common preview. The locked integrated QA12 gate and comprehensive QA01 on the Core head have passed. Voice owns the adaptive startup latency experiment, the native interruption budget and physical/provider evidence. Continue canonical parity for the 29 remaining Voice sources, then run required hosted acceptance for the shared tree. M1 remains open. Advance dependent M2 and M3 certification after M1 evidence and the applicable dependency gates are met.

## Status vocabulary
NOT STARTED / IMPLEMENTED / CI PENDING / CI FAILED / TARGETED PASS / INTEGRATED PASS / LIVE NOT RUN / CERTIFIED. A documentation commit is not runtime certification; a synthetic test does not establish live results. No production promotion until all applicable gates pass and owner approval is recorded.


## Document consolidation and supersession

The Gravitre Master Plan is the only active execution plan. Detailed linked technical requirements, architecture specifications, machine-readable registers and CI evidence remain binding inputs, not independent scheduling authorities. Historical annexes below preserve original content without granting authority to historical instructions, status labels, release approval, branch targets or priority order. All unresolved requirements must be mapped into Voice/Core/Nexus and the dependency graph before marking them satisfied. Old approvals do not authorize new production changes. The annexes intentionally preserve original wording and historical relative links; resolve relative references from each original source path and pinned source commit. For safe compatibility, old master-plan paths remain as clearly labeled redirect stubs until all repository and CI references are audited; original text is retained here and in Git history. Do not delete machine-readable registers, CI contracts, architecture specifications or unique evidence. Future retirement requires complete reference census, exact content preservation, regression proof and expected-head update.

### Consolidated legacy scope mapping (not certification)

| Legacy scope | Destination / priority |
|---|---|
| Release security, auth, credential scope, MSP delegation and tenant isolation | Core foundations before dependent execution |
| Approval binding, idempotency, queues, lifecycle, recovery, billing and usage | Core/Nexus durable execution before rollout |
| Chat/voice/context/ML/revocation | Voice/Core shared authority, privacy and measured quality |
| Webhooks, Freshservice, metering, ROI, model catalog and routing economics | Core/Nexus governed integration and measured optimization |
| External MCP, API keys, OAuth, marketplace and distribution | Core security and execution prerequisites before distribution |
| I1/I2 intelligence, A1/A2 activity, navigation, CES 2.0, UX/UI 3.0 Plus | Core product integration, preserve prior design decisions and reconcile actual authenticated browser evidence |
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
