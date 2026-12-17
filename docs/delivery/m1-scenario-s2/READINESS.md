# S2 and product-agent autonomy: current-build readiness

**Pinned at:** `development` `44cff61936cf03467d082cb83bdb39c81eeb3acc`. This is a read-only code trace, not a run. Readiness is not acceptance.

**Method:**
- Traced from source: the objective API (`app/routers/goals.py`), the composer (`app/services/objective_capability_composer.py`), the outcome-pack registry, Plays, execution and measurement.
- Two claims checked directly:
  1. I ran the real metric matcher: "Increase sales next month" returns no metric, and "Grow revenue next month" returns `won_revenue`.
  2. `app.state.goal_recommendation_reviewer` is read in `app/` but never set there; only tests set it.

## Headline
With today's code, "Increase sales next month" does **not** become an objective.
- **Objectives API:** `POST /objectives/plan` asks the user to pick a metric, and `POST /objectives` returns 422 (`objective_capability_composer.py:374-385`, `goals.py:289-290`).
- **Chat:** a fixed 4-step advisory scaffold, with no data read (`decision_intelligence_service.py:279-310`).

The governed loop (metric contract, Plays checked against the org's connectors, approved run, measurement, replan) only starts once a canonical metric is named or matched.

## Readiness by capability

**Research**

| Capability | Verdict | Evidence | First missing piece |
|---|---|---|---|
| Interpret an open goal | ABSENT for this wording | `registry.py:392-409` (synonym and stem match only; no "sales" synonym); composer `:311-312, 374-385` | Infer a metric from open business language. Ask a clarifying question only when it's genuinely ambiguous. |
| Read CRM/sales data during planning | ABSENT | composer `:441-479` (connected vendors only); `business_metrics_service.py:83-90` (the baseline counts only verified Play results) | A historical CRM baseline read (pipeline, deals, leads, conversion), scoped to the org |
| Trend analysis | ABSENT | — (stalled-deal ranking is an LLM task string, `growth_pipeline.py:640-643`) | Deterministic funnel and trend computation over the fetched rows |
| External or market research | ABSENT for objectives | `research_service.py:21-80` is used only by chat's web-search classifier (`context_assembler.py:83-88`) | Have the planner call research, with provenance |

**Reasoning**

| Capability | Verdict | Evidence | First missing piece |
|---|---|---|---|
| Candidate actions | OPERATIONAL once a metric is known | composer `:601-673, 815-846`; sales Plays in `sales_pipeline.py` and `growth_pipeline.py` | Composition from what the shared registry already discovers. No scenario-specific Plays: if a strategy needs a capability that doesn't exist, the gap is closed in the shared engine. |
| Evidence and measurable target | PARTIAL | composer `:409-435` (`metricKey`, baseline, target, period); a step's `why` is fixed Play text (`:831`) | Cited data points; a dated window; a baseline from CRM history |
| Ranking with explanation (Nexus) | FIXTURE ONLY | `pending_goal_recommendation.py:25-26`; set only in tests | Production reviewer wiring (Integration implements it, Nexus reviews it) |

**Execution**

| Capability | Verdict | Evidence | First missing piece |
|---|---|---|---|
| Governed execution | PARTIAL | `goals.py:544-667`; `plays.py:593-634`; `inputs/confirm` accepts only `freshservice.tickets.update_status` (`goals.py:428`) | Bind inputs for any connector's governed writes (AUTO-3) |
| Monitoring / measurement | PARTIAL | progress, composer `:1237-1280`; measurement `play_outcome_measurement.py:604-631`, run on the memory-promotion tick (28,800 s, top 20 orgs; `memory_promotion_scheduler.py:24, 62-73`) | Per-objective scheduled or event-driven measurement (AUTO-2) |
| Outcome-driven adjustment | PARTIAL, manual | replan, composer `:1283-1391`: the diff compares Play keys and vendors only; the auto-sweep runs on plan age (7 days) or a blocked provider | Replan driven by measured results versus target (AUTO-6) |
| Recovery without duplicates | PARTIAL, flag-gated | `write_invoke_idempotency_enabled` and `nexus_durable_core_handoff_enabled` both default False (`config.py:817-818`); the S1 restart path is under qualification | Defaults and evidence for unattended runs (AUTO-5) |

**Tests:** none exercise an open "increase sales" objective. The closest are `tests/outcome_packs/test_outcome_pack_objectives.py:14-47` and `test_objective_parity.py:270-292`. Both plan on an in-memory store with connectors patched in, and neither executes.

## Ownership of the gaps (Master Plan split)
Superseded on 2026-12-13 by the compliance audit (`docs/delivery/m1-spine-compliance-audit.md`). Every gap is closed in the shared engine; none is closed by scenario-specific code.
- **Nexus (decision side):**
  - open-goal intake;
  - planning-time research and CRM history through the shared capability spine;
  - evidence-cited strategy comparison and targets;
  - outcome-driven replan signal;
  - learning attribution.
- **Core (execution side):**
  - connector-independent governed input binding;
  - per-objective scheduled or event-driven measurement ticks;
  - recovery defaults;
  - receipts and write gates.
- **Integration:**
  - production reviewer wiring;
  - the S2 planted-truth fixture;
  - the unattended harness.
- **Independent reviewer:** certification.
