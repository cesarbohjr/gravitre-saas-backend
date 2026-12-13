# M1 gap ledger (Nexus, M1 delivery owner)

**Integration baseline:** `development` `44cff61936cf03467d082cb83bdb39c81eeb3acc`, tree `fb6a5c88be5473293c46ff6714292612bf54d21b`. It was re-pinned on 2026-12-13 and is unchanged since the audit.

**Scope authority:** the canonical Master Plan (PR #611 umbrella), NEXUS-LEARN-001 and DG-001 (PR #632), and founder decisions on #638.

**Statuses:**

| Status | Meaning |
|---|---|
| FIXED-BRANCH | Fixed and verified offline on the Nexus branch, not yet on the integrated build |
| OPEN | Not fixed |
| BLOCKED | Waiting on a named dependency |
| N/A | Not applicable |

The implementation, qualification and evidence lists below are kept separate. Their counts are not added together, and nothing here is certification.

## Implementation gaps

| ID | Gap | Status | Evidence / first remaining step | Owner |
|---|---|---|---|---|
| D01 | Goal intake | FIXED-BRANCH (partial) | `1a18ed3b3`: domain-taxonomy intake with explicit assumptions and no prompt synonyms. The S2 prompt, cash flow and marketing resolve. Hiring returns an honest "domain understood, no supported metric" answer. **Open:** IT downtime is still unclassified. The rule classifier is diluted by keyword count, and the catalog has no uptime metric (data). | Nexus |
| D02 | CRM-history diagnosis during planning | FIXED-BRANCH (partial) | `plan_objective` now reads the metric's system of record (`objective_source_evidence.py`). It uses the catalog list read for the census, the recipe's read action on the governed F1 path for each record, and the recipe's own contribution rule to score it. Facts carry record ids, estimates carry method and sample size, and unknowns are explicit (not connected, refused, empty, unreadable, sample cap). It picks the recipe whose system is connected and names no provider. **Open:** a dated trend, because catalog list reads are not date-scoped, so trend is reported as unknown | Nexus |
| D03 | Research invoked during planning | FIXED-BRANCH (partial) | `objective_external_research` adds outside research to the same evidence packet, as `sourceEvidence.external`. It runs only when the workspace has research (`webResearch`) and the caller passes a reader. Findings are leads: title, URL, domain, date and a snippet of at most 200 characters, each marked `sourceOfRecord: false`. They never change the contract, baseline or ranking. Failure, an empty result or no authorization becomes an unknown, never an exception. The brief adds an "Outside research (leads to check, not your results)" line. Tests: 7, using a deterministic fixture reader. **Residual:** production callers pass no reader, so no live provider is called at planning time. Wiring the governed web-research reader into the chat/API planning call is a separate, explicit authorization (live provider). | Nexus |
| D04 | Evidence-ranked alternatives | FIXED-BRANCH (partial) | `1a18ed3b3`: ranked by the verified-outcome ledger per metric, with evidence shown on each step. **Open:** reproducible calculations from CRM evidence (depends on D02) | Nexus |
| D05 | Dated measurable target | FIXED-BRANCH | The contract target now carries `window` (calendar dates for "next month", "this quarter", "Q1" and "by March 31"; a recurring window for "per week"; a rolling default marked as such) and `measurement` (recipe, verification method, source system, counting rule). A replan keeps the agreed window. Progress is counted inside the window, and `pace` reports met, on pace, behind, missed, not started or unknown. The summary states the dates | Nexus |
| D06 | Compose Workflows, agents and Plays | FIXED-BRANCH (partial) | The shared capability registry now lists the org's active saved workflows (`list_saved_workflows`), using the actions in each workflow's active version and following the runtime order: graph.nodes, else nodes, else steps. It already listed agents (`list_agents`). `objective_registry_resources` turns both into composer resources. A saved asset serves a required capability only through an action that the ontology binds to that capability. A workflow is offered only when every catalog system it calls is connected. A plan-only agent never serves a write. Agents are never marked verified. Selected assets appear in `feasibility.composition.reuses` and in a "Reuses your saved workflow …" line in the brief. Nothing executes or writes; every dispatch still goes through the governed runtime. Tests: 18 new. **Residual:** a saved Play/workflow is not yet turned into an executable plan step (`execution_requests` still maps Play installations only). | Nexus |
| D07 | Nexus reviewer hook reachable | OPEN | Production reviewer wiring: Integration implements, Nexus reviews | Integration |
| D08 | Connector-neutral input binding | OPEN | Requested from Core | Core |
| D09 | Goal-owned monitor | OPEN | Core owns the tick; Nexus owns the measurement trigger | Core + Nexus |
| D10 | Replan from measured result versus target | FIXED-BRANCH | A replan reads verified progress, attaches `adaptation` (measured, expected, target, window) to the plan and records it on the revision as `measuredVsTarget`. Behind or missed forces a new revision (`behind_target`, `target_missed`), once per state change. The scheduled sweep also replans fresh plans that fall off pace. Recurring windows advance to the current occurrence. Ranking still comes from the verified-outcome ledger (`1a18ed3b3`), so no planner or store was added. **Open:** an end-to-end proof on the pinned build (EVD02) | Nexus |
| D11 | Recovery path defaults | OPEN | Prove on the qualifying profile; no global default flip. Requested from Core | Core |
| D12 | DATA-RETENTION-001 in legacy ingestion (Notion first) | FIXED-BRANCH (partial) | `source_copy_policy.py`: the legacy knowledge syncs no longer keep a durable source copy by default. Notion, Confluence, HubSpot, Zendesk and Workday are covered on the scheduled, manual, webhook and vendor-route entry points. A sync runs only when the connector carries a valid approval under the server-owned `managed_durable_source_copy` key: purpose, approving admin, time, the connector's own environment, optional expiry, revocable. The customer config filter already drops `managed_` keys, so a caller cannot approve its own copy. Without approval the sync refuses (403 `DURABLE_SOURCE_COPY_NOT_APPROVED`) before any sync job, RAG source, ingest job, provider call or content log line. Already-queued jobs of unapproved connectors are released by the standalone worker and the pilot without indexing or deletion, and the worker fails closed when the connector cannot be confirmed. On-demand reads are unchanged. No managed setting is changed and no data is deleted. **Open (owner and inventory):** source text already stored in existing `rag_ingest_jobs.request_payload`, chunks and embeddings for connectors that will not be approved needs an owner-approved purge through the existing lifecycle path. The explicit-upload path, logs, traces and backups still need the contract's full data-flow inventory. Approved save to a selected connected destination with independent readback is not built yet. Notion, Confluence, Zendesk and Workday still have no provider revoke | Nexus with Core |
| GOV-Q1 | Operator-pause resume not bound to a runtime-written checkpoint (found by Core, 7666602281) | OPEN | Core implements fixes (a), (b) and (c); Nexus reviews | Core |

## Qualification and process gaps

| ID | Gap | Status | Evidence / step |
|---|---|---|---|
| Q01 | S2 and AUTO not in the controlling M1 section | PATCH READY (Core to apply) | `docs/delivery/master-plan-patches/0001-m1-s2-auto-ownership.patch` (sha256 `fe52aeed…`) applies to the umbrella `docs/delivery/GRAVITRE_MASTER_PLAN.md` on #611 @ `ea58b364`. It adds "M1 acceptance scenarios and delivery ownership": S1/S2 as one engine, AUTO-1–6 mandatory, learning not deferred, Nexus delivery ownership and the live ledger. Sent to Core, the #611 lane, to `git am`. Ownership is also recorded on #638 (the engineering handoff, which serves as the Command Centre). |
| Q02 | Hosted harness doesn't cover S2 or AUTO | OPEN | The S2 case must be registered on the hosted lane (writer below) |
| Q03 | Restart evidence lacks named failures | PATCH READY (rebased) | The qualification head `cbe5a3101` already includes the owner's stronger fence check (`_original_dispatch_fence`: the commit timestamp and claim generation hold across the restart), so 0001 and 0002 no longer apply and are superseded. `docs/delivery/m1-a8/0003-name-restart-invariants-on-cbe5a3101.patch` (sha256 `50a5b3f6…`) applies cleanly on `cbe5a3101` and gives result tree `a4c91e83f3c3bd0fac064022188a02028d3ccab5`. It names 17 invariants, one of them `original_dispatch_fence_preserved`, and each one fails closed. Over 4000 randomized mutations there are 0 violations: where the old expression returned a bool, the gate returns the same bool, and in the 271 cases where it raised, the gate returns False. Harness tests: 153 passed. It needs a writer on the qualification branch. |

## Hosted failure

| ID | Status | Step |
|---|---|---|
| T01 | CLOSED on the qualification lineage | Integration's rerun (#638 7667338348) passed restart_reinstall with A0–A9 PASS. The owner then ported the same fence rule, in a stronger form, into `99dca63db`, and pinned `registered-target.json` to candidate `99dca63db` (tree `08df47b1e72198bafd1f52bc086b85e591b07c6f`) in `cbe5a3101`. `99dca63db` carries `objective_single_write.py` byte-identical to the accepted lineage `ac88627e5`, including the deterministic waiver id (dedupe), together with the A9 `approved_measurement_source` binding. One pin therefore holds both, so a separate combined candidate is not needed. **Next:** a hosted rerun on the `cbe5a3101` registration, then independent certification. |

## Evidence items, not counted as defects
- **EVD01, lineage:** ACCEPT on `ac88627e5`, tree `abbd1719` (#638 7666784561). It must be requalified on the combined candidate.
- **EVD02, unattended AUTO run:** OPEN. It depends on D02–D11.
- **EVD04 and EVD05 (NEXUS-LEARN-001 and DG-001):** the Genome coverage manifest is still 66/66 BLOCKED. Verified-outcome admission is `e044206bc`. The offline proof that outcomes change a later decision is `1a18ed3b3`, test `test_verified_outcomes_change_the_next_plan`. Preregistered ablation instrument `app/ml/nexus_ablation.py`, with the preregistration committed before any run (`b564b2f5d`). First run, NEXUS-DG-001/plan-ranking/strategy-ledger/v1, on a frozen synthetic cohort of 200 cases (sha256 `a5d882f7…`): removing the strategy ledger's verified-outcome evidence changes the first Play in 60% of cases and lowers top-1 accuracy from 0.65 to 0.375 (contributes). The negative control shows no_value. The manifest entry `architecture_registry:reinforcement_learning` moves to partial and stays BLOCKED. Still owed: the other 65 entries, exact-head integrated ablation, shadow evaluation, rollback evidence, and customer (non-synthetic) cohorts. The 7 router intelligences and 26 catalog models are LLM-mediated or provider-backed. Ablating them needs a model judge at matched budgets, which means a live provider and needs explicit authorization.
- **EVD03 and EVD06–EVD22:** carried as listed in the audit, with owners unchanged. The M2/M3 roster has no verified source mapping yet (EVD22). Existing M1 obligations are not moved out of M1.

- **Nexus N0/N1 (coordination gates), FIXED-BRANCH (partial):** `backend/app/services/nexus_event_contract.py` is the versioned contract over the existing `domain_event_outbox`. It covers 4 event types: 3 SQL producers (2 triggers, 1 RPC) and 1 application producer. Each has exact payload keys, an idempotency scope, a criticality and its handlers. The guarantee is stated as at-least-once per handler; there is no exactly-once claim. Tests (18) fail if a migration or module adds a producer, payload key or handler without a contract entry. No new journal, broker or dispatcher. Gaps are recorded, not changed: the row carries no `environment` and no correlation id, and changing that needs a reviewed migration. N2 SQL behaviour already has `tests/db/test_domain_event_outbox_pg.py`. N3–N5 are open, N6 is conditional on a measured PostgreSQL/Redis SLO failure, and N7 is not run.

## Dependency queue (first blocker first)
1. **Hosted-lane writer:** someone authorized to push to `qualification/m1-registered-evidence-20261213`. Needed to apply the Q03 patch and register the combined candidate and S2.
2. **Core:** GOV-Q1, then D08, D11 profile proof and ID carry-through.
3. **Nexus:** D02/D03 → D05 → D10 → D06, then D12.
4. **Integration:** D07 reviewer wiring, the S2 fixture, and the unattended harness.

## Pre-existing failures seen during D02 checks

- `test_platform_execution_2_0_automated_acceptance.py::test_k_tool_success_then_business_outcome_biases_plan` and `test_platform_execution_2_0_klm_invariants.py::test_outcome_bias_ignores_tool_success` fail at `951d74687`, the development merge before any Nexus commit on this branch, with `assert 'business_metric_improved' in ''`. Not caused by D02. Owner to confirm.
- `test_connector_output_contract.py::test_verified_slack_post_message_summary_is_non_empty` and `...engagebay_contact_create...` fail on the branch without the D12 change too. They are pre-existing and not caused by D12.
