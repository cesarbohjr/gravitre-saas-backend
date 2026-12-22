# PR #611 — Gravitre full-platform audit-to-remediation engineering program

> **Governing product mandate (2026-11-08):** [Autonomous Business Operating Intelligence & Execution Mandate](gravitre-autonomous-business-operating-intelligence-mandate.md). The 43 historical audit findings are a **minimum remediation floor**, not a complete definition of Gravitre. PR #611 must also implement and certify underspecified-goal understanding, evidence-backed cross-department diagnosis, goal-to-typed-plan compilation, reusable Agent/Play/workflow selection, editable executable canvas graphs, governed provider outcomes, calibrated forecasts, proactive goal monitoring, and measured speed/cost/quality. All new capability gates remain NOT CERTIFIED until real execution proof; green historic CI does not imply autonomy. PR #610 owns voice-specific implementation; #611 owns end-to-end business intelligence and execution parity. No release authorization is changed by this document.\n\n**Priority:** this register and its source-to-runtime proof are now the **next governing engineering gate**, ahead of claiming Master QA P0–P5 complete. **Status: BUILDING / NOT CERTIFIED.** PR #610 exclusively owns Voice 3.0 functional/algorithmic repairs; #611 owns platform-wide integration, preflight, deployment evidence and QA30 voice contract ingestion. The two PRs are complementary, not interchangeable.

## Mandatory per-stage legacy retirement and Voice parity (2026-11-09)

**Applies to every engineering step and every finding across the full 43-finding remediation program, including Voice.** Retirement is an **in-sequence exit criterion**, not a deferred end-of-program cleanup. For each step, identify the canonical owner and inventory legacy routers, planners, executors, fallback heuristics, feature flags, duplicate stores, adapters, and all active callers (including Voice, chat, agents, Plays, workflows and canvas). Migrate callers and persisted/resumable states to the canonical governed path; add no-network negative and positive regressions for approval/denial, cancellation, retry/idempotency, tenant isolation, one response/one execution, and durable verified outcomes. **Remove obsolete competing implementations in the same sequence after parity is demonstrated**, together with their unused flags/tests. Do not remove legitimate goal planning, typed execution plans, durable approvals or workflow records merely because their names include “plan.”

**Voice is explicitly in scope.** PR #610 remains the sole owner of Voice-specific STT, duplex, audio/turn and functional implementation; PR #611 owns cross-surface routing/execution parity, integration contracts and certification. Coordinate migration and retirement across these existing PR boundaries without creating a third PR, duplicating Voice code in #611, or advancing Voice implementation out of dependency order. At the relevant Voice stage, retire superseded Voice routers/paths and prove that Voice invokes the same canonical authority and preserves interruption, consent, cancellation, replay and verified-outcome semantics. Do not certify Voice parity from text-path tests.

**Gate:** no stage is complete while an unnecessary parallel authority remains. A compatibility shim may remain only if an identified active caller, persisted approval or older client requires it; document its owner, dependency, migration proof, exact retirement trigger and blocking tests. Do not delete an in-use fallback before a safe replacement is verified. Exact-head CI and independently reproducible acceptance remain mandatory; no merge, deployment or provider writes are authorized by this policy.

## Plain-language explanation requirement — planning documentation only (2026-11-09)

For every finding and engineering sequence in the master plan, include a concise nontechnical explanation of **what the issue means for Gravitre**, which product areas are affected (chat, Voice, agents, Plays, workflows, canvas, connectors, approvals, outcomes and UI as applicable), **what the proposed remediation will do**, why it matters to users, and what remains unverified. Include an accessible cumulative platform-wide summary so the owner can understand the full remediation program without reading source code.

**Scope boundary:** This is a documentation and communication requirement **only**. It does not add implementation tasks, alter technical acceptance criteria, create new engineering gates, or authorize any code changes, test changes, merges or deployments. Keep the existing engineering plan and legacy-retirement requirements unchanged.

## Implementation checkpoint — canonical goal ownership consolidation (2026-11-08)

**Scope:** first action from the reconciled PR #610/#611 engineering execution queue; no voice-owner changes, merge or deployment.

- **Single semantic owner:** `app.services.goal_service.GoalService` now owns tenant-aware `analyze_for_org`, semantic `GoalAnalysis` (objective family plus connected/missing data requirements), normalization, safe model fallback and reusing a single analysis during draft generation. No independent business-goal object or intelligence engine.
- **Existing builder owner:** sales is a bounded read-only `app.workflows.sales_growth_recipe`, under the existing workflow graph/builder/runtime, never a parallel dispatcher. Execution and persistence still occur only through existing workflow routers, policies, outbox and finalizer. The recipe requires a semantic `increase_sales` objective; it does not match keyword lists.
- **Duplicate files eliminated:** `app.services.business_goal_intelligence` and `app.services.sales_growth_goal_compiler` removed after route and affected regression imports were migrated. Main-branch code-search showed no pre-existing users of these two new modules; all changed-PR callsites were migrated. Future new entrypoints must call `GoalService` and existing builder/runtime owners directly.
- **Integrity:** when the model is unavailable, the fallback is `cross_functional` / `FALLBACK_UNVERIFIED`, with no invented 90% KPI target, no fabricated objective classification and no execution. Tenant-connected systems are looked up from the authenticated org, not from arbitrary user-supplied connector hints. All other departments remain understood but non-certified for execution until their actual workflow contracts pass.
- **Regression evidence pending at current exact head:** `test_business_goal_intelligence.py`, `test_sales_growth_goal_compiler.py`, `test_sales_growth_from_goal_route.py`, `test_actual_workflow_step_pg.py` under the existing Master QA P0 lane. These files keep their historical names to preserve QA compatibility, not service ownership.
- **Residual work:** model-intent scoring quality, real tenant context/RAG, all-domain typed compilation, Play readiness, builder ID round-tripping, independent live provider readback, actual chat/voice ingress wiring, latency and authority parity are **NOT CERTIFIED** and remain the next phases. Any test PASS only certifies its actual scope.

**Go/no-go:** keep #611 unmerged and product-wide release unauthorized until root-cause, test and production gate evidence are complete. Keep #610 as Voice 3.0 owner.

## R2 implementation checkpoint — LIVE/classical authority (2026-11-08)

[Source-traced entrypoint and runtime authority report](pr611-r2-canonical-entrypoint-routing-trace.md) covers existing chat/voice/agent/Play/workflow paths, each owning subsystem and explicitly unverified live behaviors.

**Confirmed and repaired:** `unified_turn_classical_fallback.should_defer_unified_turn_live_to_classical` previously allowed a second regex decision to override an explicit structured `needs_tool_sse=False` from LIVE. The existing helper now honors any supplied boolean and reserves legacy text probing for callers passing `None`. Write proposals, human moments and unsupported outcome types retain their hard guardrails. No parallel router, executor or data store was introduced.

**Proof now required in existing CI:** `tests/services/test_unified_turn_classical_fallback.py` and `tests/services/test_unified_turn_fallthrough_enum.py` are explicitly included in the current additive Master QA P0 lane. Exact-head success, full chat/voice/Play/browser end-to-end parity, runtime caller telemetry, durable terminal effect and deployed evidence are **PENDING**. All ECO-001, ECO-011, ECO-012, DEC-001, DEC-002, DEC-003, DEC-018 and associated findings remain open. PR #610 continues to own voice STT/turn/audio repairs.

**Next:** prove real callpath with correlated privacy-safe traces, fix remaining double-owners only after current-caller parity, run fail/deny/approve/cancel/replay/provider readback across chat, voice, agent, Play and canvas; measure p50/p95 latency and test state/approval authority before considering any ReAct/classical retirement.

## Engineering checkpoint — LIVE/classical/Play authority (2026-11-08)

- **Verified source route:** `unified_turn_reasoning_service.apply_unified_turn_live` passes one explicit `needs_tool_sse` boolean to `unified_turn_classical_fallback.should_defer_unified_turn_live_to_classical`. The helper now treats explicit true/false as authoritative and confines historical regex matching to unconverted legacy callers. Existing conversational, connector-proposal and human-moment exclusions remain.
- **Existing execution ownership:** `chat_orchestration_service.process_turn` owns governed orchestration state, `live_classical_handoff` transfers bounded tool choices, ReAct is a compatibility executor behind the handoff; Play `run_play` resolves tenant installations/readiness and delegates bound workflows to `routers.workflows.execute_workflow`. Canonical `execution_plan_authority`, `execution_outcome.finalize_execution_outcome`, and workflow repository/outbox remain outcome authorities. No new router or execution engine.
- **Defect repaired:** standalone `live_classical_handoff.arm_handoff` used to leave the previous `ContextVar` evidence queue armed; `consume_handoff` prioritizes queued items, permitting a stale previous-turn selection to supersede a newly armed direct choice within a reused execution context. The standalone arm now clears old queue state, while `arm_from_task_state` explicitly preserves the current turn's intentional multi-read queue. Add positive/negative regression in `test_convergence_p0_p6.py`.
- **Not yet proven:** deployed traffic route ownership, all text/voice ingress reachability, actual tenant connector dispatch, worker/provider readback, cancel/revoke and external outcomes. Source traces and synthetic assertions are **not** live acceptance. Voice turn-state/PCM repair remains owned by PR #610.
- **Next dependencies:** exact-head CI for current repair, actual active caller traces, cross-entrypoint contract matrix, independent PostgreSQL and provider result, perf baseline and certification ledger updates. Do not mark ECO-001/011/013 or DEC-001/012 closed from these unit tests.

## Why the old Master QA ledger was insufficient

The original PR #605 audit found duplicate/competing execution authorities, registry vs actual connector readiness, ambiguity in provider/consumer outcome, historical architecture, potentially overlapping front-end hosts, voice handoff bugs, sequential latency and a large CI estate. Earlier #611 source ledger contained 43 entries but **zero tracked implementation commits, only three regression references, and zero certified synthetic or production closures**; 20 architecture decision entries had QA lane UNMAPPED. Several real regression tests were implemented later but never reconciled against each specific failure. A green CI workflow must **not** close a root cause that was not measured.

This program introduces **two independent ledgers**:
- Original historical evidence source (unaltered): `docs/delivery/master-qa-tranche27-findings-evidence-matrix.json`.
- Controlled full-stack remediation register v2: `docs/delivery/master-qa-remediation-register.v2.json`, one identity per ECO-001–015, DEC-001–020 and P27-01–08, totaling 43.

The source-only preflight `backend/scripts/master_qa_wiring_preflight.py` emits current import/call edge observations and unknown downstream claims. The executable invariant guard `backend/scripts/master_qa_remediation_guard.py` checks no finding disappears, every one has an owner/QA lane/source candidate/repair, and no PASS, legacy retirement or global release is authorized without exact-SHA evidence.

## Scope: all architectural and operational boundaries, not just test names

| Workstream | Authoritative chain to inspect | Specific audit requirement and missing-proof class | Minimum repair/acceptance |
| --- | --- | --- | --- |
| 01. Production topology and cost | DNS/TLS → Vercel frontend, Railway API/web, Redis → Supabase | Identify actual user-facing domain target, deployed SHAs and effective environment-variable **names**. Existing dual frontend projects are not automatically redundant. | 2 verified requests per route class to identified host, trace/health evidence, cost/owner, zero new paid testing service, rollback. |
| 02. Browser, API and voice proxy | Next.js route → `voice-api-proxy.ts` → `public-urls.ts` → FastAPI HTTP/WS | Static source confirms `voiceFastApiBase` falls back to localhost when `FASTAPI_BASE_URL` is absent. Whether live deploy misroutes is **UNKNOWN**; do not assert without runtime config. | Exact backend origin in sanitized deployed config, auth/org/env forwarded, NDJSON/WS reconnect and fallback negative tests; coordinate voice behavior with #610. |
| 03. Canonical intelligence entry | chat/text/voice/agent entry → intent/model policy → intelligence router → one authorized executor | Map competing LIVE/classical/ReAct callers and actual traffic. Phrase-trigger classical fallback is source-confirmed; runtime impact unknown. | Source + deployed trace per ingress; explicit handoff/failure semantics and parity tests before removing any fallback. |
| 04. Latency and context | policy/settings → classification/context → knowledge/memory → model | Serial awaited stages seen in audit; latency root cause not established. | Stage p50/p95, bounded call graph and tenant context isolation, measured improvement, regression on empty and large context. |
| 05. Agent/Play/workflow ownership | agent selection → Play manifest → workflow graph → governed action → outcome | Registration does not prove executability or correct owner; verify nested/delegated agent, approval and workflow entry modes. | Real persisted run/step, approval/denial/revocation, nested Play path, outcome once, causal identity through every hop. |
| 06. Connector catalog and provider readiness | manifest → action registry → execution matrix → availability → OAuth/native/Nango → authorized invoke → provider readback | `chat_tool_bridge.py` enumerates actions from execution matrix; direct tenant readiness at catalog time is not proven. | Absent, disconnected, expired token, wrong scope, correct scope and approved mutating action; independent provider GET, no invented result or unauthorized write. |
| 07. Persistence, outbox and consumer | `workflow_runs` ↔ `runs`/`run_steps`, audit/event → relay → consumer | Dual writes and mirrored projections are intentional; no schema deletion without reader/consumer proof. | Disposable real PostgreSQL, tenant/RLS, exact terminal status, duplicate callback, replay, consumer fanout, cancellation and reconciled mirror. |
| 08. Worker/process recovery | Redis queue → workflow step checkpoint → SQL recovery lease → provider reconciliation | Process crash after external commit is ambiguous; exact-once dispatch requires authoritative readback, not receipt replay. | Independent OS worker death, unique provider resource, SQL owner fencing, readback and finalizer once, safe pause if unknown; staged opt-in in existing Railway only. |
| 09. Models, prompts, memory and knowledge | provider policy/fallback → retrieval → conversation state → response | Multiple memory/knowledge routes, model fallback and stale context need actual callers, tenant policy and error honesty. | No silent downgraded model or false tool claim, evaluated context continuity, proper erasure and authorization, output trace. |
| 10. Voice 3.0 integration (PR #610) | mic/STT/turn arbiter → governed kernel → TTS/PCM/client | P0 early turn, duplicate transcripts, choppy audio, unsolicited narration; specification exists but not shipped. | #610 delivers V0–V7 engineering/regressions; #611 ingests exact SHA and QA30 results. Physical iOS/desktop 20-minute owner acceptance stays separate. |
| 11. Security, billing, tenant and privacy | auth → org/RBAC/RLS → approvals → Stripe/usage → audit | Historical #605 isolated billing is foundation, not all price/webhook/tenant paths. Live telemetry HMAC approval remains in issue #607. | Deny cross-tenant and revoked scopes, subscription/invoice/webhook state reconciliation, privacy consent, no credentials in artifacts. |
| 12. Release engineering and verification | CI workflows → required checks → migration → Railway/Vercel → rollback | 92 source workflows inspected; activation, required check dependencies, minutes/spend and exhaustive dispositions remain unknown. | Audit individual workflows, preserve protected contexts, additive QA00/10/20/30/40/50/90, exact-SHA evidence, no skipped-as-pass or premature disabled gates. |

## Implementation queue: dependency-aware, no premature closure

**R0 — ledger integrity (in PR #611; source-only).** Preserve all 43 audit IDs; assign accountable subsystem and QA lane; identify candidate chain, concrete remediation and negative tests. Emit two CI artifacts: remediation summary + bounded 21-edge source-wiring graph. This does not imply any finding fixed.

**R1 — prove production topology and current active wiring (read-only).** Resolve DEC-013/015/016/017, ECO-008, P27-01: deployment SHAs, actual DNS, backend/voice ingress path, authentic org/environment propagation, runtime config *names* and current billing exposure. Confirm existing Railway's one API replica/Redis and keep the explicit no-new-paid-environment constraint.

**R2 — canonical authority and tools.** Resolve ECO-001/005/011/012/015 and DEC-001–006/018 using actual route→intent→registry→connector→outcome traces. Add direct read, approved write, denial, disconnected/scope mismatch and repeat callbacks. No classical/ReAct/connector deletion before parity and active caller proof.

**R3 — persisted multi-hop proof.** Resolve ECO-010/013/014 and DEC-007/008/012/019 plus P27-02–06: agent→Play→workflow→connector→provider→run/outbox→consumer. Use durable PostgreSQL integration and independent provider source-of-record, not single-process mocks as substitutes. Distinguish CI synthetic pass from real existing-portal HubSpot acceptance.

**R4 — interruption + tenant/privacy.** Prove orphan recovery, revocation, concurrency and kill/restart against SQL and isolated worker process first; then carefully gated existing Railway child-only interruption with API continuity. Keep both flags OFF by default; no new service or mandatory staging.

**R5 — experience and efficiency.** Measured model/context/latency and real voice V0–V7 from PR #610. Must not claim quality solely because CI passed; record p50/p95, audio glitches, completion accuracy and user-rated naturalness.

**R6 — release truth.** Complete 92-workflow operational disposition; QA00–90 orchestrator, exact-head required checks, immutable evidence links and ticket/owner sign-off, migration and rollback. Every unresolved P0 finding blocks the global full-platform certificate unless a named, approved scoped exception exists.

## Invariant for each closed finding

An audit finding becomes **CERTIFIED** only when it has:
1. A confirmed defect/root cause or documented no-change proof with active source/consumer trace and accountable owner.
2. Exact implementing commit and executable regression test ID; positive and negative proof with affected entrypoints and tenant boundaries.
3. Independent persisted consumer/provider result, including denial, replay and failure behavior; no unauthorized side effect.
4. Exact-head successful CI link, explicitly identified deployed SHA and rollback exercise for live certification; never promote synthetic to production.
5. Explicit owner approval, any necessary security/privacy/provider approvals, and source-of-record evidence. Destructive retirement additionally requires consumer migration/parity and rollback.

The validator makes missing core evidence a hard error when anyone sets PASS or `fix_verified=true`. It rejects unauthorized retirement or `global_release_authorized=true` while P0 findings are open. The release ledger currently has **zero certified closures**, not because no code exists but because individual proof has not yet been mapped and approved.

## Known targeted source findings, not guesses

- Source `backend/app/services/unified_turn_classical_fallback.py` retains `_MESSAGE_TOOL_SSE_PATTERNS` and `needs_tool_sse` signal. Classification: **SOURCE_CONFIRMED split path; actual runtime usage UNKNOWN**.
- Source `backend/app/services/chat_tool_bridge.py` builds registered tools via `build_connector_execution_matrix` and `resolve_registry_action`. Classification: **SOURCE_CONFIRMED registration; token scope/provider success UNKNOWN**.
- Subsequent source audit traces `chat_connector_execution_service._verify_plan_executable` to `find_integration_availability(..., action_key=plan.invoke_action)`, `tool_service._hubspot_connector_and_token` to org-scoped connector retrieval and `ensure_hubspot_access_token`, and the execution matrix to registered handler resolution. These are **real connected source edges**, not proof every ingress uses the guard, nor proof a live token/account was accepted or a provider write succeeded. Connector authorization is therefore **PARTIALLY WIRED / END-TO-END UNVERIFIED**, not simply missing.
- Source `apps/web/lib/voice-api-proxy.ts` returns `http://localhost:8000` when `FASTAPI_BASE_URL` is absent, otherwise `backendBaseUrl()`. Classification: **SOURCE_CONFIRMED fallback; deployed misconfiguration UNKNOWN**.
- Source `backend/app/main.py` starts isolated worker supervisor, child process uses `_worker_loop` with in-process worker explicitly suppressed by its opt-in flag. Classification: **SOURCE_CONFIRMED and targeted CI regression; actual Railway child PID test NOT RUN**.
- Source `backend/app/services/execution_outcome.py` has the canonical terminal writer and documented intentional mirror. Classification: **SOURCE_CONFIRMED; no storage retirement approved**.

## Safety, branch ownership and release boundaries

- PR #610 remains draft, code owner for all Voice 3.0 turn/PCM/STT and naturalness changes. PR #611 may inspect and assert ingress wiring but must not silently reimplement or supersede #610's V0–V7.
- No mandatory second HubSpot account, Railway staging service, Redis replica, dedicated database or paid test vendor; existing infrastructure plus disposable CI are the preferred acceptance surfaces. No guarantee of zero usage-related costs.
- PR #611 remains unmerged; production orphan recovery and isolated child flag remain OFF. No actual provider write, production migration, Railway process interruption, OAuth/scopes change, secrets export, DNS cutover or legacy component deletion is authorized by adding this register.
- A green remediation **integrity** check proves the ledger is well-formed, *not* that its 43 findings are repaired. Full-platform acceptance stays blocked until all required per-finding evidence is complete.


## 2026-11-10 master-register resumption checkpoint (PR #611)

**Authoritative next-step sequencing, not a new roadmap:** The existing master-audit control board requires reconciling the full 43-finding register to current PR heads before addressing the P0 execution-authority cluster, beginning with ECO-001. The historical findings remain a minimum floor for the autonomous business execution mandate.

At PR #611 head `462fda3916017b257ead567babb6d459bd1ca9d9`, CI run [42844977009](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/42844977009) finished **FAILED**: 17,041 backend pytest passed, 1 failed (`tests/services/test_autonomous_invoke_receiver_integration.py::test_real_invoke_tool_never_reissues_uncertain_autonomous_write`). The failure was caused by a test double whose ledger finalization RPC returned a default MagicMock instead of an explicit successful `WriteFinalizeResult`; production now correctly fails closed on unconfirmed finalization. Commit `e52c13c` corrected only the fixture. The protected real connector_chat-to-ledger acceptance and crash/restart scenarios passed in the failed overall CI run; that is not full exact-head certification.

The existing `master_qa_remediation_guard.evaluate` now emits an explicit, read-only `finding_reconciliation` for all 43 original IDs, preserving per-finding PR owner, QA lane, source path existence, regression candidate presence, implementation/evidence state and open/closed truth without promoting a candidate test into PASS. Commits `f8d816d` and `0aed092` add this to the existing guard and regression suite. The source register remains the sole remediation authority, and **all 43 formal closures remain open**, with 30 P0 and 13 P1.

Observed companion PR heads for this checkpoint: Voice #610 `0edac995ea12ae73827a07156461905b7f820157` (open), isolated QA prerequisite #612 `65ebd79074facffe7992fc2148971084e594e068` (open). These are point-in-time references, not proof of complete diff parity or approvals.

**Next unmet P0 after source/test reconciliation:** ECO-001 — authoritative orchestration decision ownership. Current evidence includes source-linked ingress/handoff tracing and single structured LIVE/classical decision tests, but deployed caller tracing, cross-surface authorized execution outcome equivalence and safe retirement of competing owners are unverified. Continue this existing item only with trace-linked actual caller proof, negative/positive runtime regressions and migration/retirement evidence. ECO-005 and the other P0 cluster records retain their existing dependency order; Voice code stays on #610. Latest exact-head CI after the fixture/reconciliation commits is pending; nothing is merge/deploy/retirement certified.


## 2026-12-01 — Gravitre Nexus architectural amendment (owner-directed)

The [Gravitre Nexus architecture and incremental implementation gates](gravitre-nexus-architecture.md) are a governing forward product architecture for Tracks A (#610) and B (#611). Reuse existing domain outbox, relay, objective, approval and outcome owners; no competing runtime. Required practical outcome, benchmark protocol, eight proprietary capabilities, portfolio, safety invariants and N0–N7 gates are specified there. All historical 43 findings, twelve QA lanes, ownership, release thresholds and live acceptance remain unchanged. This amendment is NOT CERTIFIED and does not authorize merge/deployment. Begin with the named Track A objective failure and Track B actual durable SQL ledger acceptance, then shared event ownership inventory.


## 2026-12-01 — Unified dependency-first execution policy (owner-directed)

All active engineering plans and referenced scopes, including Nexus N0–N7, Voice V0–V7, the autonomous business mandate, knowledge, UI, connectors, agents, Plays, workflows, Computer Use, proactive intelligence, learning and the 43 historical findings, must be reconciled into one dependency graph. Preserve existing owners, historical IDs, thresholds, and twelve QA lanes. No document independently overrides a hard prerequisite or release blocker. Dependency stages: (1) inventory and reconcile owners/dependencies; (2) identity, tenant isolation, authorization and durable state; (3) canonical Nexus event identity, delivery and recovery; (4) shared objective/knowledge/intelligence contracts; (5) governed execution and verified effects; (6) cross-surface integration including voice; (7) adaptive intelligence and verified learning; (8) measured performance/scale; (9) integrated fault and customer-journey certification; (10) controlled readiness/rollback. This is a dependency DAG, not a serial restart: independently eligible repairs proceed in parallel, preserve verified evidence, and test downstream consumers continuously. Each deliverable records owner, source document, prerequisites, downstream dependents, current evidence, failure-class tests, migration/retirement, rollback and exact-SHA acceptance. Unknown prerequisites block affected promotion, not unrelated work. Reuse existing owners and validation infrastructure; no redundant broker, planner, scheduler or QA system. No zero-regression guarantee or premature certification. Complete document-by-document reconciliation remains outstanding.

Voice's competitive product mandate is [voice-parity-standard.md](voice-parity-standard.md): ChatGPT Voice, Claude Voice and Grok Voice behavioral benchmarking; proprietary Gravitre conversational/media orchestration using Deepgram, ElevenLabs and Pipecat; shared intelligence and governed execution; real device/human acceptance. The parity standard supplements existing V0–V7 without relaxing gates. Nexus owns business-event coordination, not media hot-path transport.


## Umbrella plan and resume authority

[Gravitre Master Plan — Voice, Core and Nexus](GRAVITRE_MASTER_PLAN.md) is the canonical cross-project entry point and resume checkpoint. Follow its dependency-first sequence and refresh live branch/CI evidence. This document retains its detailed scope and acceptance obligations.

## 2026-12-22 scoped engineering evidence

These four updates preserve the original [43 finding records](master-qa-remediation-register.v2.json), owners and closure rules. None qualifies for `fix_verified`. The [M1 evidence ledger](m1-gap-ledger.md#gate-4-inventory-and-decision-evidence) records trees, provenance and the independent review boundary.

| Finding | Verified engineering evidence | Still required |
| --- | --- | --- |
| ECO-002 including consolidated ECO-001 | [Shard 2](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51126216455/artifacts/17576386438) on `7f6aa5645f2564465987ef1f5d59041d10ecccee`. Three selector cases confirm no duplicate advisory save on an active Goal revision and preserve two ordinary advice paths. | Full routing, outcome, independent readback and latency criteria. No durable audience edit. |
| ECO-006 | [117-entry inventory](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51139643429/artifacts/17581571630) on `23e710182850fad0ef47c6acb87c419fd5d2b155`. 21 controls passed. Seven observed entries have a changed file or dependency. | Active caller and consumer ownership, parity and approved retirement dispositions. No retirement inferred. |
| ECO-010 | [Paired evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50874713536/artifacts/17469833689) on `454a28c8f9f4bffb4779f7bad74193cc06e4b432`. Eight separately approved synthetic effects and outcomes with no duplicate vote on replay. | Verify terminal fanout to every required consumer after approval, denial and interruption. |
| P27-07 | Private review 3 on base `a80ee4db474e47ce19a896b04559831f94964822`. Signed SQLite, Web and Voice text only. | Integration, common build, V0–V7, device and human acceptance. Audible explanation NOT RUN. |

The equivalent additive JSON patch against `23e710182850fad0ef47c6acb87c419fd5d2b155` remains private, SHA-256 `347a9c84f6f6a80ca3669d9aca9f7f0360ba595ac92be003ab9412e63ca18b27`. Its 24 inserted lines add evidence only. Both [integrated](../../.github/workflows/m1-unattended-adaptive.yml) and [research](../../.github/workflows/m1-isolated-research-qualification.yml) jobs watch the JSON path. Keep it out of the branch while held checks are excluded. Production and release evidence remain separately required.

### M1 crosswalk addendum · 2026-12-22

See the [M1 closure matrix](m1-gap-ledger.md#m1-closure-matrix--2026-12-22) and [historical test ID digests and artifacts](m1-code-health-register.md#code-health-evidence-crosswalk--2026-12-22). F refers to `7f6aa5645f2564465987ef1f5d59041d10ecccee` / `8c8607c2d36192633c2bf528093ae6f69487fe4a`, [run 51126216455](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51126216455).

| Finding | Additional engineering evidence | Remaining original condition |
| --- | --- | --- |
| ECO-006 | [117 source and consumer records](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51157589955/artifacts/17588313461) on `d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c` / `8024696bf101175a0c132f567b77785dbe290d1a`. 28 controls, zero skips. | Architecture owner must disposition legacy consumers and demonstrate the remaining effective paths. |
| DEC-020 | F [shard 4](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51126216455/artifacts/17575614327) supplied 13 reviewed selector cases. Revocation removed cached attribution. | Actual runtime traces across callers including Front, RPC and workers. |
| ECO-010 | F CH-30–33 retain their verified-input and replay controls. | Complete durable workflow, outbox and consumer chain joined to the same outcome. |
| DEC-008 | F CH-79 tests the audit trail fixture. | Prove the original audit-store consumer contract including persisted reads. |
| P27-07 | Rechecked private review 3 hashes and preimages. | Integrated PostgreSQL and audible output remain NOT RUN. |

No change to the 43 dispositions or production approval. The JSON register is watched by workflows containing held cases. Keep evidence in this program pending eligible publication. Release readbacks and rollback remain separate.

### P27-07 local PostgreSQL storage · 2026-12-22

The [private candidate review](m1-gap-ledger.md#private-candidate-review-00481dd5) adds paired saved-revision readback and stable predecessor evidence. It does not prove the signed replan through Web and audible Voice. Keep P27-07 open. All 43 original records retain their criteria, engineering owners, production readback and release rollback requirements. No release approval.

### P27-07 signed local explanation · 2026-12-22

See [local qualification](m1-gap-ledger.md#local-qualification-00481dd5) for independently reviewed signed PostgreSQL replan, Goal page, Voice tool and 24 kHz offline playback evidence. Confirmed insufficiency and unknown cause remain distinct. The test used a bundled page and offline synthesis. Preserve the original production readback, trace, physical evidence and rollback requirements where applicable. No release-grade closure or change to the 43 dispositions.
