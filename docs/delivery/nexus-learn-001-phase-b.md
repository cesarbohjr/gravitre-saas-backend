# NEXUS-LEARN-001 Phase B: dispositions (2026-12-13)

These are the dispositions for the findings in `nexus-learn-001-phase-a.md`, following the founder decision of 2026-12-13.

Rules:
- Nothing is retired silently. Removing code needs its own per-item, owner-approved change.
- Every item stays BLOCKED in the coverage manifest until it has influence or ablation evidence and outcome lineage.

## Changed in this phase

**Sentiment (no employee sentiment).** Founder decision: keep the check, fix its label, and limit it to conversations with customers.
- `sentiment_friction_service.analyze_for_audience` runs the friction check only when the audience is `customer`.
- Every current chat surface is a workspace (employee) surface, so `CUSTOMER_FACING_SURFACES` is empty.
- Both call sites, `intelligence_router.route` and `contextual_understanding_service.perceive_turn`, now return `status: not_supported` with reason `employee_conversation` and never call the detector.
- Tradeoff: replies no longer adapt to frustration in team chat.
- The overview label now says the check reads customer tone only in conversations with customers, and never analyzes the team's own messages.
- Customer tone that comes from connected systems stays in `entity_observations`. It is off by default and excludes employee and HR sources.
- Test: `tests/services/test_no_employee_sentiment.py`.

**Seven-capability list defined three times.** `intelligence_overview_policy.CAPABILITIES` is now the only definition, and the router imports it. `scripts/phase3_intelligence_coverage.py` keeps an offline copy, which a test checks against the definition.

**O3 (`rads`, `business_digital_twin`).** The manifest marks both as `audited_state: dormant` with a rationale. The code is kept.

## Recorded for later phases (no code change now)

| Finding | Disposition | Phase |
|---|---|---|
| O1: `catalog_model_inputs` is never set, so the router's catalog path is unreachable | Wire it or retire it. Wiring needs the A/B ablation (decision #2) to show the catalog models add value; otherwise it goes on a retirement list for owner approval | C |
| O2: `LEARNING_LAYER_REGISTRY` was read only by tests | Resolved: the coverage validator now reads it (`genome_coverage.live_registries`) | done |
| O4–O9: callerless functions and an unreachable PLANNED branch | List them as dormant in the manifest when each one's registry entry is audited. No deletion without a per-item list | C |
| `meta_learning` names two implementations | Rename one, with a compatibility alias, when either is next touched. Its identity in the manifest is the registry key | C |
| `strategy_performance_ledger` is registered 4 times | Each registration describes a different consumer, so all four are kept. The ablation evidence is recorded once, on `architecture_registry:reinforcement_learning`; the other entries get links when they are audited | C |
| Adaptive and meta learning share one table and one flag | Split the flags before either is activated. Production learning is not activated now | D |
| 3 sentiment mechanisms | Resolved by the audience rule above: workspace gets none, customer conversations get the friction check, connected systems use `entity_observations` | done |
| 2 source-reliability modules, 3 workflow-risk predictors, 4 outcome stores | Pick the canonical one only after an ablation per family. Until then, the canonical outcome store is the one that `nexus_event_contract` names (`outcome_learning.record_run_outcome`) | C |
| 8 catalog classes declare READY but the catalog lists them as PLANNED | Two vocabularies: the class says the implementation is present, the catalog says whether it is promoted. `catalog_base.train` keys off the class. No change | done (documented) |
| The architecture status service echoes declared status as runtime status | The label must say "declared". The fix goes with the Front lane's overview copy; no runtime claim is made from it | C |

## Not changed
- No flags or defaults were changed, production learning was not activated, and no provider was enabled.

## Verified consumers of the strategy ledger

2026-12-21 · Integration / Nexus · [Exact pins, artifacts and remaining requirements](branch-consolidation-20261216/README.md#goal-evidence-and-generic-chat-preference). These entries annotate the existing manifest, Git blob `c7c87de35e316f889e9d39e69abab8e3e9569cb7`. All three remain BLOCKED.

| Registered ID | Scope of evidence |
|---|---|
| [`architecture_registry:reinforcement_learning`](https://github.com/cesarbohjr/gravitre-saas-backend/blob/a9a022efae4173ed740745de5c70b6161430f806/backend/app/ml/genome_coverage_manifest.json#L962) | Count the [signed recurrence](branch-consolidation-20261216/README.md#synthetic-revenue-recurrence-result) and [paired synthetic decision evidence](branch-consolidation-20261216/README.md#paired-signed-revenue-decisions-on-the-frozen-synthetic-cohort) here only. Current planner citation for the verified read is [1083–1090](https://github.com/cesarbohjr/gravitre-saas-backend/blob/a9a022efae4173ed740745de5c70b6161430f806/backend/app/services/objective_capability_composer.py#L1083-L1090). The [handoff to recommend_plan](https://github.com/cesarbohjr/gravitre-saas-backend/blob/a9a022efae4173ed740745de5c70b6161430f806/backend/app/services/objective_capability_composer.py#L1338-L1346) supersedes the historical line 1234 citation on this build. |
| [`learning_layer:strategy_performance_ledger`](https://github.com/cesarbohjr/gravitre-saas-backend/blob/a9a022efae4173ed740745de5c70b6161430f806/backend/app/ml/genome_coverage_manifest.json#L1683) | [Original revision, receipt and replay](branch-consolidation-20261216/README.md#original-revision-on-historical-single-play-results) establish scoped shadow evidence for the Goal consumer above. Generic chat excludes verified Goal rows. Generic outcome production remains unverified. |
| [`architecture_registry:tabular_bandit_v2`](https://github.com/cesarbohjr/gravitre-saas-backend/blob/a9a022efae4173ed740745de5c70b6161430f806/backend/app/ml/genome_coverage_manifest.json#L1349) | [F5 observation](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50876650078/job/157037162644#step:6:1). Both base-segment preference branches changed tier and provider labels. The concrete model returned by the chat resolver stayed the same. No inference, model benefit, cluster or deployed ML result. |

## F7 ticket decision caller after CH-23

**NEXUS-LEARN-001 · Integration · 2026-12-22 UTC · BLOCKED.** This supplements the historical [`ml_catalog:sla_breach_predictor` audit](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b3fe59384cb0b7c8ae172f20fd8df599acee062e/backend/app/ml/genome_coverage_manifest.json#L320-L344). The “no other app/ caller” rationale predates the [registered ticket route](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b3fe59384cb0b7c8ae172f20fd8df599acee062e/backend/app/routers/admin_intelligence.py#L517-L532). The [domain summary](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b3fe59384cb0b7c8ae172f20fd8df599acee062e/backend/app/services/predictive_operations_engine.py#L110-L120) still withholds a per-ticket prediction without features. The signed warning route returns 404 without a server-side ticket store. With the disposable store, [evaluate_ticket](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b3fe59384cb0b7c8ae172f20fd8df599acee062e/backend/app/services/ticket_sla_warning.py#L122-L176) calls catalog inference, checks the prediction trace and model version, applies the support warning rule and rechecks current source and consent before saving. The [scratch readback](branch-consolidation-20261216/README.md#f7-scratch-reconciliation-after-ch-23) establishes this conditional caller only. It provides no production store, activation, measured effectiveness or independent acceptance. Keep the historical inventory and its blocked dispositions intact.
