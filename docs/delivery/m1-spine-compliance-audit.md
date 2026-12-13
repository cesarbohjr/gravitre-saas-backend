# M1 implementation compliance audit against the Master Plan spine

**Date:** 2026-12-13. **Owner:** Nexus (M1 owner). **Authority:** the Master Plan, `docs/MASTER_PHASED_MODULE_PLAN.md`. The text audited is on PR #632, branch `docs/nexus-learning-acceptance-20261202` at `0ed04872d`, sections NEXUS-LEARN-001 and NEXUS-DG-001. This audit adds no architecture and no product scope. It records where the code departs from the canonical decision-and-learning spine, and which existing component closes each gap.

**Method:**
- The code was read at `development` `44cff6193`, merged into `claude/fervent-euler-u99jdn`.
- Two code traces: the router path (`intelligence_router.py`) and the objective path (`plan_objective` → Objective execute → `_run_play` → `play_outcome_measurement`).
- Key claims were re-checked by hand: the callers of `route()`, the direct insert in `_emit_learning`, the sort in `recommend_plan`, and the kernel's call to `plan_objective`.
- No production data, provider, managed database or deployment was used.

## Stage-by-stage (DG-001 contract stages 1–11)

| # | Stage | Router path | Objective path (S1/S2) | Correction (reuses) | Owner |
|---|---|---|---|---|---|
| 1 | Context and objective | PARTIAL | PARTIAL. "Increase sales next month" became no objective. | Domain-taxonomy intake, through the existing `DomainIntelligenceService` rules plus `metric_definitions()`. **Done locally.** | Nexus |
| 2 | Registry eligibility, flags, readiness | PARTIAL | PARTIAL: connectors, blocks, entitlement, ontology | Record skip reasons from `select_enrichment_work` on the objective brief | Nexus |
| 3 | Selective invocation with skip reasons | PARTIAL | PARTIAL: sequential, with group skip reasons | Invoke `ChatIntelligenceFacade.run_router_enrichments` / `collect_execution_intelligence` for objectives (CRM history and research) | Nexus |
| 4 | Provenance outputs with uncertainty | PARTIAL | PARTIAL: baseline status only | Same packet; cite fixture and record IDs in the brief | Nexus |
| 5 | Evidence fusion and strategy comparison | PARTIAL | **ABSENT**: Plays were sorted by readiness, directness, then name | Rank with `StrategyPerformanceLedger.rank_strategies` per metric segment. **Done locally.** | Nexus |
| 6 | Core-governed approval and execution | PARTIAL: returns `requires_approval` | PRESENT: approval policy, idempotent claims, canonical-run receipt | Unchanged. Connector-independent input binding (only Freshservice today); recovery defaults | Core |
| 7 | Independent verification and correction | PARTIAL | PARTIAL: source-of-record recipes; no human correction path | Human correction routes to the existing `learning_feedback_loop` | Nexus + Core |
| 8 | Learning-signal attribution and routing | PARTIAL | **ABSENT**: `_emit_learning` inserted directly, without a strategy key, bypassing the aggregator | `_emit_learning` now carries `play:<key>`, the objective segment, `objective_id` and the receipt id, and routes through `LearningSignalAggregator.ingest_outcome_event`. **Done locally.** | Nexus |
| 9 | Sandboxed versioned candidate | PARTIAL | PARTIAL: bounded models train only on verified, receipt-bound outcomes | Admission confirms Core's committed receipt; one metric identity; off means pause. **Pushed as `e044206bc`.** | Nexus |
| 10 | Offline/shadow evaluation and approval | PARTIAL: champion/challenger deploys on offline metrics | Same gate | The owner-approved rule today is that consent governs. Shadow evaluation and rollback evidence are still owed for the DG-001 gate. | Nexus (evaluation), Core (approval) |
| 11 | Later reuse, improvement and rollback | PARTIAL: model-tier choice only | **ABSENT**: planning read no outcome state | Planning reads the strategy ledger. A verified outcome reorders the next plan, scoped by metric and tenant. **Done locally.** | Nexus |

**Shared IDs.** The objective path carries `objective_id` and `governed_receipt` from execution into verification and admission. The router path has no trace or decision ID, and the kernel's `turn_id` doesn't reach `plan_objective`.
- **Correction:** persist the turn and plan-revision IDs in the objective plan fields, then carry them through the run and receipt metadata.
- **Owners:** Nexus creates the IDs; Core carries them.

## Duplicate orchestration (DG-001 non-duplication rule)
The only live caller of `IntelligenceRouter.route()` is the admin endpoint `/api/intelligence/ask`. Chat decides through other modules.

| Module | Classification | Disposition |
|---|---|---|
| `cognitive_turn_kernel` PLAN stage | Duplicate controller | For objectives it already defers to `plan_objective`, so S1 and S2 share one objective engine. It should take enrichment evidence from the router stages, not decide alongside them. |
| `cognitive_planner`, `capability_router` | Duplicate capability selection | Convert to adapters that feed the router's eligibility stage |
| `chat_orchestration_service._plan_segment` | Duplicate connector planning | Route through objective composition when the turn is an objective |
| `intelligence_orchestrator._strategic_plan`, `reasoning_planner_service`, `decision_intelligence_service.scaffold_decision_plan` | Duplicate static planners | Already defer to the objective planner when `looks_like_objective` matches. The intake correction widens that, so "Increase sales next month" reaches the shared engine instead of the 4-step scaffold. |
| `decision_intelligence_service.compare_options`, `nexus_planner_decision` (via `select_scoped_llm_with_decision`), `agent_delegation_strategy` | Dead (no callers) | Record in the NEXUS-LEARN-001 manifest. Wire or retire only with owner approval; no silent deletion. |
| `research_manager`, `adaptive_research_cascade` | Adapter into canonical retrieval | Keep |
| `react_execution_strategy`, `workflow_execution_strategy`, `company_intelligence_orchestrator` | Core execution, and the stage 9/10 retraining loop | Keep |

Removing a duplicate controller changes chat behavior for every org. It is sequenced after the S1 qualification run, and each module is converted to an adapter with tests on the same pinned build. Nothing is deleted without owner approval.

## Corrections in this pass

| Correction | Spine stages | Files | Tests | State |
|---|---|---|---|---|
| Admission confirms Core's committed receipt, keeps metric identity explicit, and pauses when off | 9 | `app/ml/verified_outcome_admission.py`, `app/ml/advanced_training.py` | `tests/ml` 290 passed; the new tests fail 27/33 on the old code | pushed `e044206bc` |
| Open-goal intake through the domain taxonomy | 1 | `objective_capability_composer.py` (intake functions), `domain_intelligence_service.py` (`classify_text`) | 11 new; 7 fail on the old code | local, pending Core's ACK on the ownership split |
| Verified outcomes routed to the canonical learner under a Play strategy key | 8 | `play_outcome_measurement._emit_learning`, `learning_strategy_keys.py` | 7 new (spine); 5 fail on the old code | local, pending ACK |
| Planning ranks Plays by verified record per metric (evidence minimum = the ledger's `MIN_SAMPLES_FOR_UCB`) | 5, 11 | `objective_capability_composer.recommend_plan` / `strategy_evidence` | same file; related suites 1710 passed | local, pending ACK |

## Remaining deviations, ordered by M1 impact
1. **Planning-time research and CRM history** (stages 3 and 4): invoke the router enrichments for objectives and cite records. Nexus.
2. **Connector-independent governed input binding** (stage 6, AUTO-3). Core.
3. **Per-objective measurement ticks and outcome-versus-target replan** (stages 7 and 11, AUTO-2 and AUTO-6). Core owns the tick; Nexus owns the replan signal.
4. **Shared trace and decision IDs** across decision, execution and learning. Nexus creates them; Core carries them.
5. **Duplicate controllers to adapters**, as above. Nexus, sequenced after S1.
6. **Stage 10 evidence:** shadow evaluation and rollback for promoted models. Nexus.
7. **Production reviewer wiring.** Integration.

No merge, flag change, managed action, provider activation or new PR is authorized by this document.
