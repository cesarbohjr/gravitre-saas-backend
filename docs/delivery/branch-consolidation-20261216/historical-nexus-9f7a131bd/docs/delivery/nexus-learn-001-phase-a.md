# NEXUS-LEARN-001 Phase A: inventory findings (2026-12-13)

This is a read-only inventory of `backend/` at `a48700378`. The manifest is `backend/app/ml/genome_coverage_manifest.json`, checked by `backend/app/ml/genome_coverage.py` and `tests/ml/test_genome_coverage_manifest.py`. It now covers five registries, 117 entries in all, and every entry is gate **BLOCKED**:

| Registry | Declared in | Entries |
|---|---|---|
| ml_catalog (the "26 models") | `app/ml/model_catalog.py:40` | 26 (14 TRAINED, 11 PLANNED, 1 DISABLED) |
| router_capability (the "7 intelligences") | `app/services/intelligence_router.py:45` | 7 |
| architecture_registry | `app/ai_architecture_registry.py:14` | 33 |
| learning_layer (added) | `app/learning_layer_registry.py:4` | 18 |
| orchestration (added) | `app/orchestration_registry.py:6` | 33 |

The "8 Nexus capabilities" are a separate set: the coordination capabilities in `gravitre-nexus-architecture.md`. No code registry for them exists. The N0/N1 event contract is `app/services/nexus_event_contract.py`.

## Findings that need a disposition (no code changed under Phase A)
These belong to Phase B. Reuse, modification or retirement needs approval before adapter code is written.

**Orphans**
- **O1.** `context["catalog_model_inputs"]` is never set in `app/`. That makes the router's catalog path (`_run_catalog_capabilities`) unreachable in production, so `CATALOG_CAPABILITIES` only takes effect in tests.
- **O2.** `LEARNING_LAYER_REGISTRY` is read only by tests.
- **O3.** `rads_service` and `business_digital_twin_engine` have no importer. Each appears only as a registry string.
- **O4–O9.**
  - Code with no callers: `ModelSelector.select_scoped_llm_with_decision`, `decision_intelligence_service.compare_options`, `agent_delegation_strategy`, `TrainingSignalService.queue_training_if_threshold_met` and `plays/prospecting_agent.plan_prospect_research`.
  - An unreachable branch at `model_catalog.py:598`, for PLANNED models.
  - Four catalog models are reachable only through generic or diagnostic inference.

**Duplicates**
- The seven-capability list is defined three times.
- Two different implementations are both named `meta_learning`.
- `strategy_performance_ledger` is registered four times.
- Adaptive and meta learning share one table and one flag.
- There are three sentiment mechanisms, two source-reliability modules, three workflow-risk predictors and four outcome stores.

**Status drift**
- Eight catalog classes declare `catalog_status = READY`, but the catalog lists them as PLANNED.
- The architecture status service echoes the declared status as its runtime status.

**Sentiment / employee data**
- The router's sentiment slot reads the chat user's own turns, and chat users are workspace employees. It is rule-based, used only within the turn, and nothing is persisted.
- The customer-facing label calls it "customer tone", which describes it incorrectly.
- `entity_observations` explicitly excludes employee and HR sources, and is off by default.
- Under the plan's "no employee sentiment" rule, the router slot needs a Phase B disposition: relabel it, restrict it, or retire it with owner approval.

## Evidence so far
- One preregistered matched ablation: strategy ledger → plan ranking. The verdict is "contributes"; the negative control is "no_value".
- Ablating the LLM-mediated router intelligences needs a model judge at matched budgets. That uses a live provider and needs explicit authorization.

Side finding, fixed: `POST /api/ml/train/start` did not check that a job belonged to the caller's organization (`20d9dda18`).
