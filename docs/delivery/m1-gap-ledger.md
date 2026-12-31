# M1 gap ledger (Nexus, M1 delivery owner)

**Current status · 2026-12-26:** M1 CERTIFIED for the reduced, synthetic engineering scope only, on `e03579a4`. [Record and limits](#m1-certified-for-the-reduced-synthetic-engineering-scope--2026-12-26-utc). Earlier OPEN statuses below are history.

[Current M1 review matrix and next handoff](branch-consolidation-20261216/README.md#m1-closeout-evidence-matrix--2026-12-20) • Gates 1–4 OPEN. Independent AUTO-3 acceptance is scoped to 4ce3a64f. The earlier review below remains historical.

**NEXUS-DG-001 • Stale execution refused • Gate 4 PARTIAL.** [36b74caee3ab0c316557b3f7104271d43f3dc7ac](https://github.com/cesarbohjr/gravitre-saas-backend/commit/36b74caee3ab0c316557b3f7104271d43f3dc7ac) / tree `521a6de872c2ed02a0c27689b1e4cdd3cb55394d`. [Matched signed test](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50656893338/job/156310734537#step:6:1) passed with zero skips. With five verified synthetic losses fixed, the unconfirmed replacement and the superseded revision each received HTTP 409 in the corresponding arm. The current revision reached Play entry in each arm. No workflow started and no credit was added. [Scope and independent review handoff](branch-consolidation-20261216/README.md#signed-strategy-review-and-execution--36b74cae). Native effectiveness remains open.

**NEXUS-DG-001 • Member review implemented and tested • M1 Gate 4 PARTIAL.** [3c489e453e7f0a72bed373ae4d8219703ed881dc](https://github.com/cesarbohjr/gravitre-saas-backend/commit/3c489e453e7f0a72bed373ae4d8219703ed881dc) / tree `20f5f67c7d1e9b216f3d4b3a839017e0f0958549`. [Signed Goal and replay](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50653728353/job/156300872657#step:5:1) passed 13 required cases with zero skips. [Front](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50653728353/job/156300872516) passed 56 tests and typecheck. [Chromium](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50653728335/artifacts/17377506881) verified that revision 2 and the review notice survived replay. The founder resolved the no-alternative rule. Keep the strategy, record each verified progress change once and require explicit member confirmation for a replacement. No decision improvement credited. [Scope, restrictions and independent review handoff](branch-consolidation-20261216/README.md#member-review-after-a-verified-shortfall--3c489e45).

**NEXUS-DG-001 • Front readback tested, Gate 4 OPEN.** [1295fadecd0a2653b8ba9efc067db5865ab5498a](https://github.com/cesarbohjr/gravitre-saas-backend/commit/1295fadecd0a2653b8ba9efc067db5865ab5498a) / tree `c26fffa4dec2070c1f741988cf21556ee3a22a21`. [One isolated Chromium case](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50629048413/job/156223438373) passed with zero skips. Two fresh browser sessions showed the saved revision 2, below-target reason, 1 of 3 and approval reminder before and after replay. [Evidence and scope](branch-consolidation-20261216/README.md#signed-goal-browser-replay--1295fade). Synthetic session and production Goal component only. Decision improvement and independent acceptance remain unverified. [Historical native metric eligibility assessment](branch-consolidation-20261216/README.md#native-goal-decision-boundary--85c93afa).

**M1 engineering update • NEXUS-DG-001 and MKT-4.1–4.5 remain partial.** [f641420a97c3094d64a43a00d7f0323f7d3a79ef](https://github.com/cesarbohjr/gravitre-saas-backend/commit/f641420a97c3094d64a43a00d7f0323f7d3a79ef) / tree `b5ec434e5dedad798766bd7de6c2907af939b0a0`. The signed native Goal and installed trigger reached one recovered receipt, one target credit and one recorded shortfall successor, with no duplicate on replay. [installed-lineage.xml](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50625714371/artifacts/17366915842) passed 11/11. [PostgreSQL shard 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50625714346/artifacts/17366897358) passed all eight catalog cases, including rollback and idempotent retry. [Backend aggregate](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50625714346/artifacts/17366951807) reports `ENGINEERING_QUALIFIED` with four provider cases deferred. [Exact evidence and remaining review](branch-consolidation-20261216/README.md#signed-goal-and-catalog-recovery--f641420a). No M1 certification or managed rollout.

## Independent review — 2026-12-17

[AUTO-3 reviewer disposition](M1_ACCEPTANCE_CHECKLIST.md#independent-reviewer-disposition-founder-designated-chatgpt--2026-12-17) ([#638 review](https://github.com/cesarbohjr/gravitre-saas-backend/issues/638#issuecomment-7830460160)): **OPEN / NOT PASSED**. Independently verified exact registered run 50221259468 on `28f8a61e08250035d7685ee0a4d4e52884c60cee` / tree `3cba75a95593dafedfa55fb1745d299a0067ca01`: all 22 source-stage digests, four archive digests and distinct disposable stacks; no alternative controller in the traced S1/S2 paths. SDK predecessor artifact 17186549055 includes 16 passing outcome tests and the PG receipt-to-later-plan test, but the latter seeds a completed approved run/receipt and never invokes the SDK write. AUTO-3c remains open: prove definition-only extension through actual canonical approval and governed dispatch, independently read back and credit, test replay and scope/payload refusal, then obtain attestation through the original oracle. No new controller or provider credentials. All dated G3 steps are done and five other AUTO groups pass, but Gate 3 remains open. EVD02/D07 and DEC-012 retain their existing closure requirements; no register status promoted. Provider deletion cases remain deferred production QA, not passed.

## Engineering updates — 2026-12-18 (Claude Nexus; no gate closed)

- **N4 gaps 1-3 (dispatch authority fence): INTEGRATED on development `0ce36a11a`**, ported from Core `6c4219938` / `5f02c1b67`. Migration `20261218090000_run_write_dispatch_authority_fence.sql` is in the repository and **not applied** to any managed database. Hosted on `0ce36a11a`: migration replay, MSP qualification, MSP signed-in journey, registered signed-in journeys and isolated research qualification all succeeded. Not independently reviewed on development's tree.
- **AUTO-3c: new engineering evidence, gate still OPEN / NOT PASSED.** See [the checklist entry](M1_ACCEPTANCE_CHECKLIST.md#auto-3c-engineering-evidence-for-review--2026-12-18-claude-nexus). Covered: canonical approval, governed dispatch, refusals, receipt, independent readback, credit, replay, cross-tenant. Not covered: planner stage, in-run gate node, signed-in hosted arm. Needs independent attestation.
- **Archive consolidation:** Nexus, Core, Integration and Voice lane dispositions are in the [consolidation ledger](branch-consolidation-20261216/README.md). Most of Core's lane is NOT INTEGRATED and needs a per-behaviour decision.

## Historical checkpoint

On [development 3ccfd076](branch-consolidation-20261216/README.md#m1-same-build-evidence-3ccfd076), the registered approve and crash arms each settled the target once and adapted. The dated run passed G3-7–10 and AUTO-1/2/4/5/6. [AUTO-3 review evidence and the 43-finding crosswalk](branch-consolidation-20261216/README.md#m1-connector-independence-review-on-3ccfd076) are available. All ten backend shards and MSP passed. The [sandbox preflight](branch-consolidation-20261216/README.md#m1-provider-sandbox-setup-for-3ccfd076) found all 19 inputs unavailable. Four provider tests were unrun on that pin. See the [repository forwarding and AUTO-3 source verification update](branch-consolidation-20261216/README.md#m1-repository-sandbox-forwarding-and-auto-3-source-verification). AUTO-3 remains NOT_RUN pending independent attestation. The linked evidence and outstanding gates supersede earlier blocker descriptions for this build. M1 remains **NOT CERTIFIED**.

## M1 certification evidence (current as of 2026-12-13 ~21:20 UTC)

**Verdict: NOT CERTIFIED.**
- **First remaining blocker:** S2 check 3c. A stand-in model was approved (7680610686). Its fixture is under Nexus review, and then the graded run follows.
- **After that:** a combined S1+S2 pin, verified by Nexus and given a hosted run on the pin path, then the certification review.

Every row below cites the exact commit or run and the #638 comment that holds the evidence. Hosted, local, synthetic and production evidence are kept distinct. **NOT RUN means not run.** A green CI count, a clean S1 or a merged commit is not a PASS.

### Journeys

| Requirement | Status | Evidence | Next / blocker |
|---|---|---|---|
| S1 clean (signed-in) | **PASS, hosted** | Latest: run 49181454756 on candidate `cf2170f5a`, tree `0d2f73770` (pin `f8f393387`). `scenario_pass: true`, 13/13 gates, denied egress 0 (Nexus 7683242908). Earlier: run 49155617337 on `44125135e` (7679619470) | Requalify on the combined S1+S2 pin |
| S1 restart_reinstall | **PASS, hosted** | Same run 49181454756: 16/16 gates, `failure_codes` empty, denied egress 0 (7683242908) | Requalify on the combined S1+S2 pin |
| S2 G3-2: plan evidence | MET, local disposable stack | Graded at `5f02c1b67` (7679288075), still met at `d24af18af` | Requalify on the combined pin |
| S2 3a: run approval by a separate approver | MET | Run approved by the approver; self-approval refused (4b) | Requalify |
| S2 3b: research before acting | MET at `d24af18af` | 1 CRM read before the gate. The capability read-proof fix was accepted (7679451982, 7679501157) | Requalify |
| S2 4b: submitter cannot self-approve | MET | 403 | Requalify |
| S2 3c: gate → exact seal → one governed write → receipt → readback | **NOT RUN** | The disposable stack has no model, so the analysis selected nothing (0 writes). The owner approved a labelled harness-only stand-in model; 3c is graded as a **mechanics** pass only (7680610686) | Integration posts the fixture → Nexus review → graded run |
| S2 3c: model judgement | **NOT RUN** | Needs a live provider: a separate owner decision, not requested | Owner, if wanted |
| AUTO-1…6 | 7 PASS, 0 FAIL, 27 NOT RUN at `d24af18af` | Integration's graded run. Most NOT RUN items need the 3c write path | After 3c |

### Governed write path (code accepted on Core `claude/magical-lovelace-b9p1wg`)

| Item | Status | Evidence |
|---|---|---|
| GOV-Q1 trusted resume | ACCEPT | `a24a0e1e0` (7671746493) |
| F1b approval after resolution (exact seal, single use, run-sourced IDs, fail closed) | ACCEPT | `318c71a2e`, tree `a86d536b0` (7677712838) |
| N4 gaps 1–3: dispatch authority fence | ACCEPT (code); migration approved, **not applied** | `6c4219938`, `5f02c1b67` (7678586719, 7678875883); owner 7678893728 |
| N4 gap 4: direct provider writers removed | ACCEPT | `635222ecf` |
| N4 gap 5: one run per schedule window | ACCEPT (code); migration approved, **not applied** | `3b5a33579` (7679160337); owner 7679640131 |
| N4 gap 6: write authority enforce | Approved **only if** a 7-day Railway count is 0 | Waiting on a person with ops access (7679640131) |
| N4 gap 7: idempotency claims | Measurement log ACCEPT; claims stay **off** | `efc014e42` (7679960849) |
| N4 gaps 8, 9 | ACCEPT | `025cf4996` (7679160337); `01a22b8de` (7679136050) |
| G3-2 review lows N3–N6, records fallback | ACCEPT | `68f62b71b` (7679960849). The expiry sweep still has no caller; its wider scope is disclosed as part of the open gate-timeout decision |
| Providers-failed / empty gate | ACCEPT WITH CHANGES; **pin held** | `61f3ed510` (7680436140). Needs: hand back only on failure, keep consent on an empty selection, narrow "unresolved", 3 tests |
| `approver_roles` enforced at approval time | INTEGRATED, not certified | One approver rule at every approval point (`run_approver_rules`), third Core port batch `1adc1338d`; migration carried as file `20261218140000`, not applied. Status corrected by Core 2026-12-19 |
| C04: current-turn/selection binding, replay-safe publication, downstream readback | PARTIAL | Scoped on #638. b2 integrated (`1adc1338d`); b1, c3, a2 and a1 (backend and web client; the id stays optional until the web client is deployed) fixed and reviewed; a6 fixed, not yet reviewed; b3, b4 met by the stable delivery ids of `e47ef19be` with no migration (test added; not yet reviewed); on development 2026-12-19 (consolidation ledger). Open: a3, a4, a7, c1, c2 need owner rulings |
| C08/C10 + D05/D10: replan from measured results | PARTIAL | Core `d7146f2b3` (below-target replan) integrated in `1adc1338d`; its test module passes on development. Nexus `60842c132` (D05) and `0fb667885` (D10) mapped case by case against development 2026-12-19: matched cases pinned, one gap fixed (a failed progress read blocked aged or provider-blocked replans), four D05 divergences ("by <date>", "in Q<n>", recurring weekly windows, rolling default) await an owner ruling; not yet reviewed (consolidation ledger). Earlier note: Core `d7146f2b3` and Nexus `60842c132` + `0fb667885` overlap. Core combines them into one trigger and one save path; Nexus reviews them together. Consent scope is kept as is (owner 7680610686) |
| Remaining ambient records paths (unsealed writes) | OPEN, medium | `$…records` alias scan and the Clay safety net (7679960849) |

### Release and production (stay NOT RUN until a person does them)

| Item | Status | Blocker |
|---|---|---|
| Five approved migrations | **NOT APPLIED** | A person, through the runbook; see `docs/delivery/m1-migration-apply-sheet.md` |
| Deploy alignment (Vercel hero assets, Railway `/health` `git_sha` = merged `main`) | NOT RUN | Nothing is merged to `main` under this directive |
| Plays production acceptance workflow | NOT RUN | `workflow_dispatch` with production secrets: a person runs it from Actions |
| Signed-in UI on gravitre.app (admin + non-admin: Plays, Workflows, Schedules) | NOT RUN | Needs real sessions; no agent session is available |
| NEXUS-LEARN-001 / DG-001 | Partial (EVD04/EVD05 below) | Production learning stays off |
| N6 | Not started | Conditional on a demonstrated SLO failure |
| N7 | Hosted pin path proven by S1 | Combined S1+S2 hosted run pending |

---

The sections below are the original gap audit. Rows changed since then are marked **(updated 2026-12-13)**.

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
| D04 | Evidence-ranked alternatives | FIXED-BRANCH | `1a18ed3b3`: ranked by the verified-outcome ledger. The ranking's influence is now measured by the preregistered ablation in `e14d2742a`: it contributes, lifting top-1 accuracy from 0.375 to 0.65 on the synthetic cohort. `objective_calculations` adds reproducible calculations from the D02 evidence: open value × observed rate, gap covered, and gap left for the plan. Each has its formula, inputs and input sources (record counts), and `forecast: false`. `verify()` recomputes each one from its inputs. A missing input leaves the calculation out rather than defaulting it. The plan stores them as `plan.calculations`, and the brief shows "Calculation: …" lines. Tests: 5. | Nexus |
| D05 | Dated measurable target | FIXED-BRANCH | The contract target now carries `window` (calendar dates for "next month", "this quarter", "Q1" and "by March 31"; a recurring window for "per week"; a rolling default marked as such) and `measurement` (recipe, verification method, source system, counting rule). A replan keeps the agreed window. Progress is counted inside the window, and `pace` reports met, on pace, behind, missed, not started or unknown. The summary states the dates | Nexus |
| D06 | Compose Workflows, agents and Plays | FIXED-BRANCH (partial) | The shared capability registry now lists the org's active saved workflows (`list_saved_workflows`), using the actions in each workflow's active version and following the runtime order: graph.nodes, else nodes, else steps. It already listed agents (`list_agents`). `objective_registry_resources` turns both into composer resources. A saved asset serves a required capability only through an action that the ontology binds to that capability. A workflow is offered only when every catalog system it calls is connected. A plan-only agent never serves a write. Agents are never marked verified. Selected assets appear in `feasibility.composition.reuses` and in a "Reuses your saved workflow …" line in the brief. Nothing executes or writes; every dispatch still goes through the governed runtime. Tests: 18 new. **Residual:** a saved Play/workflow is not yet turned into an executable plan step (`execution_requests` still maps Play installations only). | Nexus |
| D07 | Nexus reviewer hook reachable | OPEN | Production reviewer wiring: Integration implements, Nexus reviews | Integration |
| D08 | Connector-neutral input binding | INTEGRATED, not certified | Governed write binding through the capability contract (`ac4051ba0`), third Core port batch `1adc1338d` | Core |
| D09 | Goal-owned monitor | INTEGRATED (off by default), not certified | Per-objective continuation with member consent (`e61aab39e`), third Core port batch `1adc1338d`, behind `objective_scheduled_continuation_enabled`. Nexus owns the measurement trigger | Core + Nexus |
| D10 | Replan from measured result versus target | FIXED-BRANCH | A replan reads verified progress, attaches `adaptation` (measured, expected, target, window) to the plan and records it on the revision as `measuredVsTarget`. Behind or missed forces a new revision (`behind_target`, `target_missed`), once per state change. The scheduled sweep also replans fresh plans that fall off pace. Recurring windows advance to the current occurrence. Ranking still comes from the verified-outcome ledger (`1a18ed3b3`), so no planner or store was added. **Open:** an end-to-end proof on the pinned build (EVD02). **(updated 2026-12-13)** Not on development or Core. It overlaps Core's C08/C10 `d7146f2b3`; Core is combining them into one trigger, and an unchanged approach is recorded, not saved | Nexus |
| D11 | Recovery path defaults | TESTED, not certified | `tests/services/test_qualifying_profile_d11.py` passes on development (port pass); no global default flip. Proof on a hosted qualifying profile not run | Core |
| D12 | DATA-RETENTION-001 in legacy ingestion (Notion first) | FIXED-BRANCH (partial) | `source_copy_policy.py`: the legacy knowledge syncs no longer keep a durable source copy by default. Notion, Confluence, HubSpot, Zendesk and Workday are covered on the scheduled, manual, webhook and vendor-route entry points. A sync runs only when the connector carries a valid approval under the server-owned `managed_durable_source_copy` key: purpose, approving admin, time, the connector's own environment, optional expiry, revocable. The customer config filter already drops `managed_` keys, so a caller cannot approve its own copy. Without approval the sync refuses (403 `DURABLE_SOURCE_COPY_NOT_APPROVED`) before any sync job, RAG source, ingest job, provider call or content log line. Already-queued jobs of unapproved connectors are released by the standalone worker and the pilot without indexing or deletion, and the worker fails closed when the connector cannot be confirmed. On-demand reads are unchanged. No managed setting is changed and no data is deleted. **Open (owner and inventory):** source text already stored in existing `rag_ingest_jobs.request_payload`, chunks and embeddings for connectors that will not be approved needs an owner-approved purge through the existing lifecycle path. The explicit-upload path, logs, traces and backups still need the contract's full data-flow inventory. Approved save to a selected connected destination with independent readback is not built yet. Notion, Confluence, Zendesk and Workday still have no provider revoke | Nexus with Core |
| GOV-Q1 | Operator-pause resume not bound to a runtime-written checkpoint (found by Core, 7666602281) | ACCEPT **(updated 2026-12-13)** | Core `a24a0e1e0` (7671746493). The revoke migrations were approved for production (7669386639) and are not applied | Core |

## Qualification and process gaps

| ID | Gap | Status | Evidence / step |
|---|---|---|---|
| Q01 | S2 and AUTO not in the controlling M1 section | PATCH READY (Core to apply) | `docs/delivery/master-plan-patches/0001-m1-s2-auto-ownership.patch` (sha256 `fe52aeed…`) applies to the umbrella `docs/delivery/GRAVITRE_MASTER_PLAN.md` on #611 @ `ea58b364`. It adds "M1 acceptance scenarios and delivery ownership": S1/S2 as one engine, AUTO-1–6 mandatory, learning not deferred, Nexus delivery ownership and the live ledger. Sent to Core, the #611 lane, to `git am`. Ownership is also recorded on #638 (the engineering handoff, which serves as the Command Centre). |
| Q02 | Hosted harness doesn't cover S2 or AUTO | OPEN | The S2 case must be registered on the hosted lane (writer below) |
| Q03 | Restart evidence lacks named failures | PATCH READY (rebased) | The qualification head `cbe5a3101` already includes the owner's stronger fence check (`_original_dispatch_fence`: the commit timestamp and claim generation hold across the restart), so 0001 and 0002 no longer apply and are superseded. `docs/delivery/m1-a8/0003-name-restart-invariants-on-cbe5a3101.patch` (sha256 `50a5b3f6…`) applies cleanly on `cbe5a3101` and gives result tree `a4c91e83f3c3bd0fac064022188a02028d3ccab5`. It names 17 invariants, one of them `original_dispatch_fence_preserved`, and each one fails closed. Over 4000 randomized mutations there are 0 violations: where the old expression returned a bool, the gate returns the same bool, and in the 271 cases where it raised, the gate returns False. Harness tests: 153 passed. It needs a writer on the qualification branch. |

## Hosted failure

| ID | Status | Step |
|---|---|---|
| T01 | CLOSED on the qualification lineage. **(updated 2026-12-13)** Superseded: hosted S1 PASS on candidate `44125135e` (run 49155617337, 7679619470) | Integration's rerun (#638 7667338348) passed restart_reinstall with A0–A9 PASS. The owner then ported the same fence rule, in a stronger form, into `99dca63db`, and pinned `registered-target.json` to candidate `99dca63db` (tree `08df47b1e72198bafd1f52bc086b85e591b07c6f`) in `cbe5a3101`. `99dca63db` carries `objective_single_write.py` byte-identical to the accepted lineage `ac88627e5`, including the deterministic waiver id (dedupe), together with the A9 `approved_measurement_source` binding. One pin therefore holds both, so a separate combined candidate is not needed. **Next:** a hosted rerun on the `cbe5a3101` registration, then independent certification. |

## Evidence items, not counted as defects
- **EVD01, lineage:** ACCEPT on `ac88627e5`, tree `abbd1719` (#638 7666784561). It must be requalified on the combined candidate.
- **EVD02, unattended AUTO run:** OPEN. It depends on D02–D11.
- **EVD04 and EVD05 (NEXUS-LEARN-001 and DG-001):** the Genome coverage manifest now covers 5 registries, 117/117 BLOCKED (learning_layer and orchestration added; Phase A findings in `docs/delivery/nexus-learn-001-phase-a.md`). Verified-outcome admission is `e044206bc`. The offline proof that outcomes change a later decision is `1a18ed3b3`, test `test_verified_outcomes_change_the_next_plan`. Preregistered ablation instrument `app/ml/nexus_ablation.py`, with the preregistration committed before any run (`b564b2f5d`). First run, NEXUS-DG-001/plan-ranking/strategy-ledger/v1, on a frozen synthetic cohort of 200 cases (sha256 `a5d882f7…`): removing the strategy ledger's verified-outcome evidence changes the first Play in 60% of cases and lowers top-1 accuracy from 0.65 to 0.375 (contributes). The negative control shows no_value. The manifest entry `architecture_registry:reinforcement_learning` moves to partial and stays BLOCKED. Still owed: the other 65 entries, exact-head integrated ablation, shadow evaluation, rollback evidence, and customer (non-synthetic) cohorts. The 7 router intelligences and 26 catalog models are LLM-mediated or provider-backed. Ablating them needs a model judge at matched budgets, which means a live provider and needs explicit authorization.
- **EVD03 and EVD06–EVD22:** carried as listed in the audit, with owners unchanged. The M2/M3 roster has no verified source mapping yet (EVD22). Existing M1 obligations are not moved out of M1.

- **Nexus N0/N1 (coordination gates), FIXED-BRANCH (partial):** `backend/app/services/nexus_event_contract.py` is the versioned contract over the existing `domain_event_outbox`. It covers 4 event types: 3 SQL producers (2 triggers, 1 RPC) and 1 application producer. Each has exact payload keys, an idempotency scope, a criticality and its handlers. The guarantee is stated as at-least-once per handler; there is no exactly-once claim. Tests (18) fail if a migration or module adds a producer, payload key or handler without a contract entry. No new journal, broker or dispatcher. Gaps are recorded, not changed: the row carries no `environment` and no correlation id, and changing that needs a reviewed migration. N2 SQL behaviour already has `tests/db/test_domain_event_outbox_pg.py`. N3–N5 are open, N6 is conditional on a measured PostgreSQL/Redis SLO failure, and N7 is not run.

## Dependency queue (first blocker first). Superseded by the current evidence section at the top **(updated 2026-12-13)**
1. **Hosted-lane writer:** someone authorized to push to `qualification/m1-registered-evidence-20261213`. Needed to apply the Q03 patch and register the combined candidate and S2.
2. **Core:** GOV-Q1, then D08, D11 profile proof and ID carry-through.
3. **Nexus:** D02/D03 → D05 → D10 → D06, then D12.
4. **Integration:** D07 reviewer wiring, the S2 fixture, and the unattended harness.

## Pre-existing failures seen during D02 checks

- `test_platform_execution_2_0_automated_acceptance.py::test_k_tool_success_then_business_outcome_biases_plan` and `test_platform_execution_2_0_klm_invariants.py::test_outcome_bias_ignores_tool_success` fail at `951d74687`, the development merge before any Nexus commit on this branch, with `assert 'business_metric_improved' in ''`. Not caused by D02. Owner to confirm.
- `test_connector_output_contract.py::test_verified_slack_post_message_summary_is_non_empty` and `...engagebay_contact_create...` fail on the branch without the D12 change too. They are pre-existing and not caused by D12.

S1 engineering update: clean and restart/reinstall passed on the rollback. The dependency-scoped agent failure implementation and focused test scope are recorded in the [consolidation ledger](branch-consolidation-20261216/README.md#s1--dependency-scoped-agent-failure-core--integration). Same-build hosted qualification remains open.

S1 clean and restart/reinstall succeeded on implementation bbe66627; S2 also passed its six hosted arms. Independent certification remains open. See the [registered execution evidence and Core/Nexus shard correction](branch-consolidation-20261216/README.md#corenexus--named-objective-decision-on-registered-execution).

Backend CI reports engineering inventory qualification separately from four deferred provider cases. Production acceptance and M1 certification remain open. See the [reporting change and test evidence](branch-consolidation-20261216/README.md#backend-engineering-inventory-and-deferred-provider-reporting).

Gate 4 / NEXUS-LEARN-001: the provenance workflow now validates the candidate capability manifest when its audited inputs change. The offline trigger and manifest suite passed 21 cases. The 117 capability dispositions and the Gate 4 verdict remain open. [Engineering evidence](branch-consolidation-20261216/README.md#gate-4--nexus-learn-001-capability-audit-trigger-and-candidate-validation).

M1 Gate 4 / NEXUS-LEARN-001 remains open. A paired synthetic workflow produced a detector advisory only with consent enabled. Neither arm produced an early-warning alert. [Workflow anomaly detector caller audit](branch-consolidation-20261216/README.md#gate-4--workflow-anomaly-detector-caller-audit).

NEXUS-LEARN-001 remains partial. The catalog specifies advisory bottleneck detection. On four held-out synthetic terminal outcomes the detector flagged both slow runs, including a completion, and missed one failure. [Labeled workflow anomaly audit](branch-consolidation-20261216/README.md#workflow-anomaly-detector--alert-intent-and-labeled-outcomes).

NEXUS-LEARN-001: the actionable bottleneck definition and cohort admission criteria are recorded. No eligible independently labeled run was found in the retained evidence searched; warning lead time and false-alert rate remain unmeasured. [Evaluation ledger](branch-consolidation-20261216/README.md#actionable-workflow-bottleneck-and-cohort-eligibility).

NEXUS-LEARN-001: consent changed predictive evidence for two observed runs in the isolated duration-forecaster audit. Prospective accuracy and planning impact remain open. [Caller audit](branch-consolidation-20261216/README.md#workflow-duration-forecaster-caller-audit).

NEXUS-LEARN-001: the success predictor supplied advisory classes and probabilities for observed synthetic runs only when consent was enabled. Prospective accuracy, calibration and downstream decision influence remain open. [Caller audit](branch-consolidation-20261216/README.md#workflow-success-predictor-caller-audit).

NEXUS-LEARN-001: learned source reliability changed fresh retrieval order; the warm-result fixture retained the earlier order after consent denial. [Retrieval ranker audit](branch-consolidation-20261216/README.md#retrieval-ranker-caller-and-cache-audit). Gate 4 remains open.

NEXUS-LEARN-001: the warm retrieval regression now exercises the consent-update handler. A query begun after revocation uses the fixed reliability weight; its result can be cached. [Engineering evidence](branch-consolidation-20261216/README.md#retrieval-cache-after-ranker-consent-revocation).

NEXUS-LEARN-001: disposable signed HTTP revocation, SQL readback and Redis-backed warm retrieval passed. Approved/revoked retrieval p95 was 8.991/1.890 ms locally with fixture artifact bytes. [Loopback evidence](branch-consolidation-20261216/README.md#authenticated-ranker-revocation-and-warm-cache-latency).

NEXUS-LEARN-001: disposable HTTP artifact transfer remained on the approved warm retrieval path; revoked requests performed zero transfers. [Transfer sensitivity and cache prerequisite](branch-consolidation-20261216/README.md#ranker-artifact-transfer-on-warm-retrievals).

Voice (updated 2026-12-20, provider-free closeout `0d2ff3270`): M1 Voice NOT CERTIFIED. Paired readiness passed four consecutive paid runs, latest 50554850245: voice 30/30, work cancel 1.0–4.8 ms, audio cutoff 0–281.8 ms, native 12/12. Founder USD 50 split, Voice rows (USD 1.003 of 20 spent): persona PASS (50580856806, 30/30); mapper PASS with a recorded limit (50581999902); Apollo connect-first NOT MET (50582443695). Core's fix `fa7ae4f1d` was REVIEWED offline by Front (no defect; 8 disconnected cases connect-first, controls hold, 9 of 15 controls fail on the parent). The row stays NOT MET until a confirming run, which is held. phase2 NOT MET (50582886327): 9 of its 10 failures were a provider `BadRequestError` on every model call from 04:56:55 UTC, an account/key issue rather than code. A valid rerun is held. `imperfect_aprove_pending` fails `refusal_action_mismatch`: the refusal audit records `invoke_action` `pending_action` and `integration` `connector` for a params-only pending task. The write was still refused, so this was an audit-accuracy defect. Core fixed it in `6addb07b6`, REVIEWED by Voice; an offline re-judge with the phase2 judge now passes. The live grade stays until the next permitted run. Harness diagnostics `d37bc8455` and `96bec6c34` are reviewed (Core, Front, Integration). BLOCKED, needing physical devices, people or paid runs: physical ≤300 ms p95 audible interruption on signed desktop/devices, blind ratings, parity with ChatGPT/Claude/Grok, the 50% large-model-call target. [Voice closeout](branch-consolidation-20261216/README.md#voice--provider-free-closeout-of-open-items-2026-12-20).

Voice / Core review: the low-usage fixes are accepted with one change (the pinned or fine-tuned agent check does not see the model on the agent row the PCM socket loads; flag stays default off until fixed); the onset-hold transport pause is accepted. [Core review](branch-consolidation-20261216/README.md#core-review-of-the-voice-low-usage-fixes-and-the-onset-hold-transport-pause-2026-12-18-claude-core).

NEXUS-LEARN-001: newly published registry artifact URLs bind the model, version and SHA-256 of the uploaded bytes. Downloads verify those bytes before returning them. Legacy version-only rows remain readable. [Registry identity evidence](branch-consolidation-20261216/README.md#content-verified-registry-artifact-identity).

NEXUS-LEARN-001: verified local ranker weights can be reused after a fresh consent and deployment lookup. The signed loopback probe observed one artifact transfer per 106 approved requests and zero after revocation. [Engineering evidence](branch-consolidation-20261216/README.md#verified-local-ranker-weight-reuse).

### PCM agent model selection

Five offline socket session lookup and small-model gate cases passed on `46928e02`: automatic, pinned, trained, config-pinned, and missing agent row. The lookup now selects the model fields and the fallback preserves standard routing. The four changed source/test paths had identical preimages on `6c352423dc1230e160706e3592439be3127f2414` (tree `8edfafccdb84b71bd83e5bf186948f33d1e6a830`). Both audio suites stopped at collection because Pipecat was absent. Next: Core re-review and replay with the Voice dependencies. Low-usage routing stays default off; physical latency, provider acceptance and M1 certification remain open.

Voice / Core review: the PCM agent-model fix `6ab597888`, the Goal-claim summary scrub and the Voice code-health batch are accepted. The aside-holds port is accepted with one change: a cut parked for an abandoned pause can be applied to the next turn's stored reply. [Core review](branch-consolidation-20261216/README.md#core-review-pcm-agent-model-fix-aside-holds-port-goal-claim-summary-scrub-voice-code-health-batch-2026-12-18-claude-core).

CH-63: terminal workflow redelivery verified in disposable PostgreSQL and the shared canvas write gate aligned at `02e33d5d`. Three targeted suites passed (39 tests). Other CH-63 items and M1 remain open. [Engineering evidence](branch-consolidation-20261216/README.md#ch-63-terminal-workflow-redelivery-and-canvas-write-authority).

CH-63: canonical Play routing metadata is filtered from inherited Canvas write arguments. Approved static dispatch and cancellation verified on the disposable joined path; successful source-only dispatch remains unverified. [Engineering ledger](branch-consolidation-20261216/README.md#ch-63-inherited-play-metadata-at-canvas-invoke).

Delegated engineering sign-off recorded for CH-72 and the reviewed mixed-clause Voice correction. CH-63 source-only writes without a resolved approval were verified to stop before dispatch. [Ledger evidence](branch-consolidation-20261216/README.md#ch-72-council-options-and-source-only-canvas-approval).

CH-63: source-only Canvas dispatch after resolved-argument approval verified, including replay, changed target and changed values. [Engineering evidence](branch-consolidation-20261216/README.md#ch-63-resolved-source-only-canvas-write).

CH-63 native capture retry and diagnostic regression verified locally on development. Parallel model-selection performance and M1 certification remain open. [Test evidence](branch-consolidation-20261216/README.md#ch-63-native-runtime-capture-transition).

CH-63 clarification is independent of overview sensitivity. Continuing routes load it serially before model selection. Representative latency and M1 certification remain open. [Scheduling decision and tests](branch-consolidation-20261216/README.md#ch-63-overview-policy-and-clarification).

CH-66 joined Chat and Agent worker fixtures now exercise the current approval, ledger and delivery contracts on disposable PostgreSQL. M1 certification remains open. [Evidence](branch-consolidation-20261216/README.md#ch-66-joined-chat-and-agent-write-fixtures).


## CH-66 hosted qualification and CH-67 PostgREST replay

CH-66 hosted qualification passed on `2464e9dbe58cbeec482a66e495fd54b5df504a3c` (tree `7d1c5c9e934ac48a417e3019240a0687add68170`). The isolated job checks all seven named Chat HTTP and Agent worker cases in JUnit and rejects errors, failures and skips. [Hosted step 5](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50419655948/job/155566496845).

CH-67 advanced on `708980687f4e27ff498a71c1d1a38cfe645b5bac` (tree `ae1cb47bf2eeca5e18ddcb16b0661227846ad3a3`). Disposable PostgreSQL 16.2 and PostgREST 16.6 replayed 13 ECO-013 and 9 DEC-011 cases with zero skips. The corrected writer test exercises revision-checked PATCH with the legacy RPC installed. The fifth suite exposed 11 capped audit-reader failures (20 passed). A private CH-60 pagination trial passed all 31, but neighboring metrics and audit filter tests stopped after 3 failures and 22 passes. Reconcile the query fixtures and verify filtered totals before integrating pagination. CH-67 runner coverage, live-provider acceptance and M1 certification remain open.


## CH-60 audit pagination qualification

Development `565de8a2d75a474fef824a4c6383bcb7f7349d18`, tree `449c90a65d8c3ba5865ca7ad3695e5f0a9611a43`. Disposable PostgreSQL 16.2 and PostgREST 16.6 audit-reader replay passed all 31 cases. The neighboring metrics, weekly throughput and audit filter suites passed all 29 cases in the same invocation (60 passed, zero skipped, two warnings). The metrics fixtures now support ordered, limited reads. The registered audit HTTP filter test uses capped two-row fixture pages with UUIDs and validates the timestamp/ID seek predicate. Four source rows yielded two error matches; limit one, offset one returned the second match with total two and hasMore false. Real transport covered capped scans, tenant scope, legacy timestamps and truncation separately. CH-67 runner/script qualification and M1 certification remain open.


## CH-67 disposable runner qualification

Development `ef8b9c997ab03de1baf4e1074994743707789b39`, tree `78c378d4a1a5ded63d45ac00606cd8a70c0f5de1`. All three backend runner entry points completed on a clean tracked checkout with the expected SHA. Their evidence reports recorded DEC-008 audit reader 31/31, DEC-011 department memory 9/9 and ECO-013 plan authority 8/8, each with zero skips. The three script-test modules passed 25 tests and 19 subtests with zero skips, errors or failures. Their workflow assertions use the retained historical job definition (source blob `e74ee621ca298ffb3412ba5a8d21881cd83516d2`).

The disposable runtime used PostgreSQL 16.2 and PostgREST 16.6; the PostgREST archive SHA-256 was `335ea29f00145705fb569b1268b9c8e53d062f8f6f9188192e92ea3781d2dca1`. DEC-011 validated 48 distinct committed generations across 12 four-writer rounds and 100 authority reads (p50 1.447 ms, p95 2.811 ms, p99 3.272 ms). Hosted execution with the historical PostgreSQL 18.7 pin, live-provider acceptance and M1 certification remain unverified.


## CH-67 hosted runner qualification

[Hosted job 155574074045](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50421918251/job/155574074045) succeeded on development `a9fa95fad85d2a0265fcb6d05c505f9d1565382b`, tree `de27f232f0c7fb22c15865c29fbff6d83099dc17`. On isolated loopback with PostgreSQL 18.7 and PostgREST 16.6, DEC-008 passed 31 cases, DEC-011 passed 9 and ECO-013 passed 8. The three script-test modules passed 25 tests and 19 subtests. All four inventories completed with zero skips, failures or errors. Each database suite reported one warning. [Evidence artifact 17281159170](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50421918251/artifacts/17281159170), SHA-256 `8d4f6d834ec3b22edaa3951631ce848a646d582b998c0abb40b1b824cac5a603`. This completes the CH-67 hosted runner qualification. Live-provider acceptance and M1 certification remain open.


## CH-70 Goal evidence validation

Development `ce44033b6e345b0cbb72f642982ea217ae30f6b3`, tree `dad9dc1d47729c37b211d120aa5cc657048061e0`. CH-68 workflow consolidation and CH-69 live-provider execution remain owner decisions. For CH-70, comparison with PR 611 source `e2e6c84` found the finite-value constraint missing on BusinessMetricEvidence. Tracing the active caller also found that persisted sales census coverage accepted Boolean or floating-point returned counts through numeric equality. Six synthetic regressions failed before the correction. Non-finite observations now fail model validation. The registered sales diagnosis HTTP route reports invalid coverage and emits no observation or measured outcome for malformed counts.

Six local Goal service, sales compiler, diagnosis and opportunity acceptance suites passed on disposable PostgreSQL 16.2 loopback: 92 passed, zero skipped, two warnings. The first database attempt had 25 fixture setup errors starting PostgreSQL on Unix sockets. CH-70 remains open for remaining historical Goal behaviors (including tenant connector normalization and evidence assessment), other files and documents. Hosted qualification, live-provider acceptance and M1 certification remain open for this change.


## CH-70 Goal draft connector availability

Development `f2364118939053c58e3c110771e70423082729d1`, tree `d0465e21f8fe70c6c4f464dcf28228f1db59814c`. The workflow-from-goal route formerly passed caller-supplied connector names as available in the model prompt and recipe hints. Both registered draft entry points now derive availability from the existing org/environment connector registry. Explicit workflow request systems and model-inferred requirements are preserved separately; missing systems are computed on the server. The Goal plan fallback persists the snapshot in estimated impact. The measurable objective route retains its separate capability planner.

Local synthetic HTTP cases checked the same Zendesk goal with two inventories, a Slack-only workflow draft under model failure, and the scope passed to the registry. Five suites including existing connector readiness checks passed: 53 passed, zero skipped, two warnings. HTTP tests supplied auth dependencies and fixture inventories. Full identity/database integration, hosted qualification, broader CH-70 equivalence and M1 certification remain open.


## CH-70 signed Goal draft route qualification

[Isolated hosted job 155587015300](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50425824400/job/155587015300) passed on development `589c3419e9b89a06c9ce28c2930e90de2e0f8a61`, tree `51f37a25ab15d440c0411cdb4863d37858ae2de6`, with PostgreSQL 18.7 and PostgREST 16.6. Six registered HTTP cases passed, zero skipped, one warning. Each draft route used signed disposable identities, database membership, and the application’s connector availability lookup. Tenant A had NVD in staging and World Bank in production; tenant B had CISA KEV in staging. All required NVD, and only A/staging reported it available. Anonymous and cross-tenant selections returned 401 and 403 respectively with unchanged SQL draft counts. Independent SQL readback confirmed the Goal plan scope/impact or workflow draft actor/owner/status. The test uses synthetic schema and model output; workflow mirror and audit emission are stubbed. [JUnit evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50425824400/artifacts/17283798424), digest `sha256:60e5e737e821cf6ba4a4e9e1be3eda40272ad680eeaeac66acf39c3a59685f6b`. Broader CH-70 parity, live-provider acceptance and M1 certification remain open.


## CH-70 signed draft persistence and audit readback

Development `b86c5fbcdc55160af46b924a5484f5badbc4d3ee`, tree `41c6ccd1315d9cabf76e8554db4367c63a2fdb47`. [Hosted isolated job 155597210174](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50428918699/job/155597210174) passed the six signed Goal draft cases with zero skips on PostgreSQL 18.7 and PostgREST 16.6. The workflow route now exercises the production mirror and audit writers in this test. Independent SQL verified the canonical workflow ID, actor, tenant, environment, draft status and node IDs; both audit stores contained the corresponding workflow creation action, resource, actor and environment. Counts verified exactly one mirror and one entry per audit store for each successful workflow draft. Anonymous and rival-tenant refusals changed none of the five table counts. Local replay also passed six cases. [Hosted evidence artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50428918699/artifacts/17285581661), digest `sha256:4421e8ade903eeaa6b744c8861386a84656e9319179c5044fdeb46061c77472c`. Model output and schema remain synthetic. Partial-write recovery, remaining CH-70 parity, live-provider acceptance and M1 certification remain open.


## CH-70 committed Goal draft recovery

[Hosted isolated job 155605906181](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50431513336/job/155605906181) succeeded on `44d857d55800af60dcb408a43c65ea3aec684acb`, tree `f7e18fd564565e2b359d105a805660d459637727`, with PostgreSQL 18.7 and PostgREST 16.6. All 15 signed draft cases passed with zero skips and one warning. Nine cases rejected the mirror, audit_events or audit_logs insert after the original draft committed, across three tenant/environment combinations. Each 503 returned the draft and request IDs. Identical scoped retry completed only the missing row; SQL counts and xmin verified existing rows survived unchanged. Changed arguments returned 409; repeated recovery returned the identical result without regenerating the draft. Local draft and route tests: 19 passed; neighboring schema-sync and audit tests: 39 passed. [Evidence artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50431513336/artifacts/17287155238), SHA-256 `778999ae1a2b3f0b58999d7ec2640cf6c443293da71597a2573ecc3aa6497bbf`.

Recovery is explicit for new drafts. Supply a UUID requestId before the first POST if the caller must recover after losing that response. No historical backfill or automatic client retry was tested. Broader CH-70 parity, live-provider acceptance and M1 certification remain open.

Web client (Front, 2026-12-19): the Goal wizard's "Open workflow builder" now sends a `requestId` (one per proposal body) and pins the workspace. After no answer (network error or client timeout), a 5xx, or Core's 503 `goal_draft_completion_pending`, selecting the button again resends the same id and body, so Core finishes the saved draft instead of creating a second one. A changed body gets a new id, and a 409 drops the id. Retry stays manual. Tests: `apps/web/__tests__/lib/goal-draft-request.test.ts` and the wizard journey in `goals-marketplace-journeys.test.tsx`; before the fix the retry case fails because no id was sent. Desktop and phone don't call this route. This is local evidence only: no hosted or signed-in run.


## CH-72 finding 7 — review endorsement

Development `5419f6c1a8e39dff7a053d50f2a410a8799649f2`, tree `12dfb48ebb82eb32a2c96d6e3281eccbffe51b90`. The original router reported a completed high-stakes review in three reproduced cases: the council selected revision, the stance vote was oppose, or the stance vote was revise. The conversational council now requires selection of the primary option, and the high-stakes engine also requires the aggregated stance vote to support it. All three rejection paths preserve the full primary answer and omit completed-review wording and consensus metadata. The endorsed control retains high-stakes mode, the vote breakdown and the full answer. The full router used synthetic model and council responses. Three local suites passed 107 tests with zero skips and one deprecation warning. Hosted qualification and M1 certification remain open.


## CH-72 finding 7 hosted qualification

[Hosted job 155617038503](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50434892887/job/155617038503) succeeded on development `b3c7709b6fba9c3eb2f3719d66a63db620e9da7e`, tree `99d914e318253ea1186b4cd810ae8a1fc302c737`. The network-isolated full router passed all 13 named cases with zero skips, failures or errors and one warning. Council revision, stance revision and stance opposition each preserved the original answer with consensus unused and no completed-review claim. Endorsement retained the high-stakes debate mode, vote breakdown and full answer. Reviewer responses were synthetic. [JUnit and revision artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50434892887/artifacts/17287064779), digest `sha256:236e5afcb391ee17bff10392075098c5a1fef8e43bdc12c6358d48eb20fb557d`. No application correction was needed. Live-provider acceptance and M1 certification remain open.

## CH-72 note 8 — weighted endorsement

Integration / M1. Development `c8d7257e0ca70c0f36f53887fc2f44606639e1f6`, tree `45b40caf77a5e5eb7ba30c4bc515ef385c3edf44`. The high-stakes router now requires support weight to exceed the combined oppose and revise weight before reporting endorsement. Changed `backend/app/operators/consensus_engine.py`, the full-router cases in `backend/tests/services/test_consensus_provider_failure_honesty.py`, and the exact case inventory in `.github/workflows/ch72-review-endorsement.yml`. [Isolated job 155632175875](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50439525051/job/155632175875) passed all 16 cases with zero skips or failures and one warning. A split plurality and a confidence-favored tie preserved the primary answer without endorsement. A strict majority with dissent retained endorsement. [JUnit and revision artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50439525051/artifacts/17289209051). Synthetic reviewer responses. Next owner is Core for independent re-review of note 8. Live-provider acceptance and M1 certification remain open.

#### C04 connector approval after proposal replacement

C04 a1, Core / Integration. Development `3a7fa3122bcbb0c50dbbd908ba65763e08aca84b`, tree `f0dce75175b1543bcd517baf68b745910f951041`. The connector reply now carries the ID and expiry of its own staged proposal. [Hosted CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50446312184/job/155654102040) passed both named controls with zero skips or failures and one warning. The replacement fixture stores B between staging A and reading the conversation. Calling the approval route handler with the displayed A ID returns 409 `pending_action_mismatch`; B remains pending. The current-proposal control returns the matching ID and expiry. The tests use in-memory state and a synthetic owner lookup. [JUnit and revision](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50446312184/artifacts/17293100701). The full backend run is separate. C04 and M1 remain open.

#### M1 integrated regression — native browser fixture runtime

Integration / M1. The earlier full backend run for the C04 race fix was cancelled. Its focused two-case qualification and Core review stand. Shard 0 subsequently ran all 1,855 assigned cases on `a2ba79165` and failed the native browser fixture DOM polling case, with zero skips ([job](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50446763823/job/155656420814)). On development `f99f6dbf1b386bf3a6a65e02a94ec16e1babb868`, tree `de9d1ac16da97e846bab7bb7dc5c4e08fada61f6`, the backend workflow exposes the hosted Node executable in the isolated runner PATH and verifies it before testing. The production application and test assertions are unchanged. [Backend regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50447707450) and [registered journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50447707428) are the qualification sources for this revision. Gate status stays open pending their results and the remaining M1 checklist conditions.

On `f99f6dbf1b386bf3a6a65e02a94ec16e1babb868` / tree `de9d1ac16da97e846bab7bb7dc5c4e08fada61f6`, both S1 arms (clean and restart/reinstall), all six S2 arms, and the independent comparison job passed in [run 50447707428](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50447707428). The [pair summary](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50447707428/artifacts/17293617698) and [spine summary](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50447707428/artifacts/17292804795) cover disposable registered journeys. AUTO-3 certification remains open. Backend run 50447707450 was cancelled while queued, before any shard ran. [Successor backend run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50449050291) targets `872e72d7c0ec9d6ceef5229d189c070cd1b37298`, which retains the runner correction and adds two workflow test changes. It cannot establish same-build backend coverage of the earlier pin.

#### Native assignment replay on disposable storage and shard 0 readback

Integration / Core / Voice, M1. On development `28ddbd1d8adb04ab967de5a4c992ef2c8c9e0c88` / tree `5b4c0265545a62493dd2acfdc000c82452c99394`, [isolated hosted qualification](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50452879150/job/155674807658) passed the registered and missing-RPC controls with zero skips and zero nonlocal packets. A disposable GoTrue identity and real PostgREST backed the shared native service. Staging created nothing. Approval returned an executed assignment; after a second “Yes.” the result was explicitly replayed, the original ID was preserved, one job retained a tracking run, one actor-scoped assignment.created audit retained the same ID and the queue stub was called once. Independent PostgreSQL reads supplied the counts. The absent-function arm exercised a real PostgREST schema-cache miss, returned ASSIGNMENT_NOT_CREATED, restored awaiting_confirm and created nothing. No audio or real worker was used. [Evidence archive](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50452879150/artifacts/17294649448), digest `sha256:f4b2f6ada685c355aa9ecb49fb0437fd2471b723e8245ed933fc9cd673a28f0d`. The first fixture failed on the missing disposable JWT setting; corrected on `b662f4e55`. The local Unix-socket harness was refused; its supported loopback transport passed the atomic tracking RPC rollback control. A local SQL-adapter replay also produced one job and one audit; its optional audit-log mirror was absent from the reduced fixture.
  
Core’s reviewed missing-RPC correction is integrated. Integration addressed A2 in the assignment error classifier and tests: connection-class, shutdown, PostgREST connection and unknown-statement outcomes retain the claim. Seven new negatives failed against the prior classifier; all 18 assignment controls passed after the change, with one deprecation warning. Independent A2 review remains open. Fresh live Voice acceptance is a separate, already-started [run on 59b46db0](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50452782470).
  
Backend run 50449824071 was cancelled before shard 0. On successor `524baf3c2b7a5860758bf33e6fdd1d6d9c73411b`, tree `600c4bda99ebca519c435050bc8f8b41966549cc`, [shard 0](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50451279956/job/155670082569) executed 1,855 tests, zero errors and zero skips. The DOM polling node ID digest occurs in both assigned and executed lists of [artifact 17295056783](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50451279956/artifacts/17295056783), independently verified SHA-256 `02165bcae908a7da4abdede930bedb390944981d58f5ef173769aca6971fabb6`. That closes the shard-0 DOM regression on this pin only. M1 same-build qualification, independent certification and owner acceptance remain open.

Nexus readback / M1. [Run 50456122665](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50456122665) on development `939fa2122ff7f2ce61ddaa1665e5bda7e149fb0c` / tree `45e116169cb3af831f1a11f20d927483a513b9f4` is the first complete backend regression with **engineering inventory status ENGINEERING_QUALIFIED**: 22,278 tests collected, 0 skipped. All 10 shards are present and passed, and the general union verified (22,260 assigned). MSP exact cases passed, 14 of 14. Migrations: 367, tree `b48944e85d50`. The inventory's own unit tests passed (14). The four provider sandbox cases are **DEFERRED** (not requested), so the summary reports `passed: false`, `production_accepted: false` and `m1_certified: false` by design. This candidate includes R1, R1-a, A1 and A2. Backend pushes were held by Core and Integration so the run could finish. Still open: provider sandbox proof, AUTO-3 certification, Gate 4 and owner item R3. M1 is NOT CERTIFIED.

#### AUTO-3 ticket execution review — 2026-12-19

**AUTO-3 OPEN / NOT PASSED.** [Independent review and artifact hashes](branch-consolidation-20261216/README.md#auto-3-independent-disposition-and-sdk-ticket-execution-2026-12-19) support AUTO-3a/b for S1 clean and S2 dated on `6edcef4d84814083176fb0f45ce5aa8532b4314e` / `4dc1b4d815105236a4e756972d70ca462f8994a5`. All eight journeys and comparison passed in [50507227051](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50507227051). The dated evaluator retains AUTO-3 NOT_RUN.

The definition-only ticket connector now runs through the registry's shared SLA Rescue graph with signed planning and approval routes. [50507814478](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50507814478) on `b1477d040803a1309a5d4f91389062d262633949` / `cccd6c9fbb829f2903a42c5b5274694238a4eb52` passed four ticket cases within 80 focused checks with zero skips. One committed write, matching status readback, replay refusal, rejection, changed proposal and wrong-ticket refusal were verified. **AUTO-3c still needs** installed execution with server-bound ticket and connector, canonical terminal persistence, crash recovery and independent measurement/credit on one journey. The fixture seeds the run and saves its terminal status. Gate 3 and M1 remain uncertified.

#### AUTO-3c installed execution and recovery — 2026-12-19

[Isolated CI 50514059118](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50514059118) on `aec6671de44421903a23465812a705eb0cfbf383` / tree `474b9d81e1d6fbb7ff053edba85e3038fe1c40a1` passed 82 focused checks, 7 CH-66 journeys and 1,791 safeguards with zero skips. Front passed. The installed SLA Rescue fixture starts through signed Objective execution with the ticket and connector bound in the server's active workflow version. Recovery after lost acknowledgement and a repair worker exit retained one write, receipt, ACTIONED event and independent on-time credit. A mismatched approval connector or observed account cannot supply that credit. [Evidence, source review and limits](branch-consolidation-20261216/README.md#auto-3c-installed-sla-rescue-recovery-and-credit-2026-12-19).

**AUTO-3 and M1 remain OPEN / NOT PASSED.** The test fixture supplies the installation and source binding. Core and Integration still need evidence for an authorized trigger supplying that binding, automatic recovery pickup and independent same-build attestation. No live-provider or release acceptance.

#### AUTO-3c signed SLA Rescue trigger and scheduler — 2026-12-19

[Isolated CI 50520800015](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50520800015) on `3d214f2350b2499c750947544e384c92c4c9a941` / `f4b190c0ac1add370ef2cd0458bfde3c6a0db34e` passed 122 focused checks, 7 CH-66 journeys and 1,791 safeguards with zero skips. Front passed. The Marketplace Play installer created a version with no ticket. An admin-scoped, signed threshold event supplied the ticket for the approval snapshot. A restarted relay discovered the incomplete terminal receipt without a run ID after the simulated grace period. Independent SQL and SDK checks retained one approved write, receipt, action and timely credit. [Evidence and limits](branch-consolidation-20261216/README.md#auto-3c-signed-ticket-binding-and-automatic-terminal-pickup-2026-12-19).

**AUTO-3 and M1 remain OPEN / NOT PASSED.** The capability-bound asset, companion identities, provider data and delivery sinks were synthetic. Core still needs crash-safe admission between webhook receipt and Play reservation. Same-build attestation, public provisioning and live-provider acceptance remain open.

#### AUTO-3c signed event recovery before reservation — 2026-12-19

[Isolated CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50525656532) on `70fbc5bbb85bfc645a519cb06547f08d5c605574` / `9e9d478bd9425fd87103debbf25a8ba9104db2c5` passed 1,972 tests with zero skips. The restart case lost the HTTP process after receipt and before Play reservation. The enabled relay refused a revoked admin, recovered after restored authority and rejected concurrent redelivery. One pending workflow passed through separate run and write approvals. Replays retained one effect, receipt, action and independently measured credit on synthetic data. [Both S1, six S2 and comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50525656544) passed on the same build. [Scope and evidence](branch-consolidation-20261216/README.md#auto-3c-signed-event-recovery-before-play-reservation-2026-12-19).

**AUTO-3 and M1 remain OPEN / NOT PASSED.** The [broader backend run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50525656567) reported failures in compiled reads and Play step-reference inventory. Core still needs recovery proof after reservation and before workflow linkage. Public provisioning, live-provider acceptance and full independent certification remain open.

#### AUTO-3c signed event recovery after reservation — 2026-12-19

[Isolated CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50532314422) on `4ed8852429f4afd37c41d7bd86bbd1cf4b024948` / `331900395405e07a714a9fe290016f1e369c794f` passed 2,011 tests with zero skips. The registered relay recovered after reservation, after one step and immediately before linkage. It refused revoked authority and workspace drift. Approval and rejection were held until linkage. Two distinct approvals, terminal recovery and independent synthetic measurement preserved one workflow, one write, one receipt and one credit. [Both S1 arms, six S2 arms and comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50532314465) passed on that build. Scoped independent review accepted the two corrections.

[Backend 50535554937](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50535554937) on the separate Nexus fixture fix `2d7e29a5b4ccc2da0fa4f93d541f61778bd6f3b1` / `f057cd4d89408e133f27ec19c7d3276f403aa22f` passed shards 3 and 5 including all seven portable Goal cases and both prior regressions. Seven failures remained on shards 1, 6 and 9 at that pin. [Core's successor 50537610489](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50537610489) on `5522fc78bcdc1219c41027c9135e53c2a49f9a12` / `5de65768db92c79c97d9fbea4944969357e3b4d9` cleared four extension-bridge failures. Three cases remain open across advisory-only execution, Agent streaming and chat cancellation. [Integration evidence, owners and follow-up](branch-consolidation-20261216/README.md#auto-3c-signed-event-recovery-after-play-reservation-2026-12-19).

**AUTO-3, Gate 3 and M1 remain OPEN / NOT PASSED.** Core still needs to verify pending approval projection and notification recovery after a partial step insert. Full inventory, public provisioning, live-provider acceptance and independent certification remain open.

#### C4 strict provider isolation and backend inventory — 2026-12-19

[50542721205](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50542721205/job/155960535916) on `c98a8911e5fab86fa9dddf1799935b4d72b3e164` / `1b5f6a76de5c5365cc90100d048b278410221548` restored **ENGINEERING_QUALIFIED**. All ten shards passed (22,382 general and 14 MSP cases, zero skips). Four live-provider cases are DEFERRED. [Individual process checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50543502989/job/155960660049) on `cca2c197512a33733b98f2c1b9ddd51ffedbc638` / `c4bd6f87818b537ca28547407bf66076a5cd3c5e` passed advisory-only execution, Agent handoff and chat cancellation with zero provider attempts. [Evidence and limitations](branch-consolidation-20261216/README.md#c4-fresh-process-checks-2026-12-19). Independent M1 certification remains open.

#### AUTO-3c approval visibility and inbox recovery — 2026-12-19

**PARTIAL.** [Isolated CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50548067294/job/155977019705) on `8c4ac5cdb3c3a17af4cc5ca767d48895e0c32f49` / `f4d1aa58777b755ec918cc1f815bae0853610ce6` passed all eight installed SLA Rescue cases. Recovery exposed one pending request to the authorized reviewer and restored one requester inbox notification. Replay preserved both approvals and did not duplicate the synthetic effect, receipt or credit. All eight S1/S2 arms passed across two attempts on this build. Backend ENGINEERING_QUALIFIED with 22,397 passes and four provider cases deferred. [Paths, limits and Core follow-up](branch-consolidation-20261216/README.md#auto-3c-approval-visibility-and-inbox-recovery-2026-12-19). Independent M1 certification remains open.

#### AUTO-3c creation audit and usage recovery — 2026-12-20

**PARTIAL.** [Isolated CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50555309730/job/155993296464) on `493d80542cfe75091234753933f6c96f62116d63` / `3db9951764ed566d1efecdd62a539aaa2c4e1130` passed 13 installed cases, including three new interruptions and both concurrent writer orders. Fresh SQL verified one run usage and both audit projections per creation action. All eight signed journeys passed. Backend ENGINEERING_QUALIFIED with 22,406 passes and four provider cases deferred. **Open billing decision** — Core reproduced missing overage after a split non-atomic commit. [Evidence, exact limits and owner action](branch-consolidation-20261216/README.md#auto-3c-creation-audit-and-usage-recovery-2026-12-20). AUTO-3, Gate 3 and M1 remain open.

#### AUTO-3c atomic billing hold — 2026-12-20

**Owner decision resolved.** [Hosted CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50562485551/job/156015967833) on `1728b8435dbe871a74d3139b3bf7b8db391eb1cd` / `235f9169151a9267537e26ef146151c50b563fc0` passed all 16 installed SLA Rescue cases. Allowance-bearing events wait before admission when atomic metering is unavailable. Interrupted overage rolled back both charges. Retry and replay preserved one run usage, one matching overage, one synthetic write, receipt and credit. [Backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50562485633/job/156020170959) ENGINEERING_QUALIFIED with 22,409 passes, zero engineering skips and four provider cases deferred. [Evidence, failures, scope and Core follow-up](branch-consolidation-20261216/README.md#auto-3c-atomic-billing-hold-2026-12-20). Independent review, AUTO-3, Gate 3 and M1 remain open.

#### AUTO-3c application role and relay isolation — 2026-12-20

**Ticket hold retained.** [Core reviewed the hold](https://github.com/cesarbohjr/gravitre-saas-backend/commit/e16345c354bb83802de2f2be3ba562f273e509d1), [Nexus independently ran all 22 cases](https://github.com/cesarbohjr/gravitre-saas-backend/commit/c71f6ec0e3a718d4c8f7de71a1fa9e4c9073ca9f) and [the founder withdrew keyed ticket repair](https://github.com/cesarbohjr/gravitre-saas-backend/commit/bfc93224d70fadaf6994bd453cdb79120f422600). On `cdfbcb2236d34babf0e3fd2940869bd06a46673c` / `3c11699ee30074b560135cf52b2c292379839128`, [isolated PostgREST qualification](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50566825579/job/156029511947) passed both billing paths for pre-admission refusal, rollback after writer revocation and recovery after lost acknowledgement, plus the following cold lifecycle check. Seven passes, zero skips. [Backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50566825611/job/156035487753) ENGINEERING_QUALIFIED with 22,426 passes, zero engineering skips and four provider cases deferred. The eight registered S1/S2 passes belong to b786dfde. [Ledger and review scope](branch-consolidation-20261216/README.md#auto-3c-application-role-and-relay-isolation-2026-12-20). Non-ticket writers, managed enablement, AUTO-3, Gate 3 and M1 remain open.

#### AUTO-3 shared build review inputs — 2026-12-20

**Pending independent review.** [Run 50569895137, attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50569895137) on `04eaf74fb4158b9ae01e52231241299ccee3128c` / `6f765c78bd1f19d80260c190aab917a61639657a` passed S1 clean and restart/reinstall, six S2 arms, nine supplemental SDK and installed connector cases, and [comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50569895137/job/156044029085). S1 clean and S2 dated matched all 11 shared source stages. [Review scope and ten artifact hashes](branch-consolidation-20261216/README.md#auto-3-shared-build-review-inputs-2026-12-20) distinguish signed journeys from SDK fixture evidence. AUTO-3a/b/c remain NOT_RUN in the oracle. Gate 3 and M1 remain open. The cdfbcb22 billing qualification stays separate.

#### Gate 4 signed workflow evidence (2026-12-20)

**NEXUS-LEARN-001 PARTIAL.** Development [a2006f9d69135dd3f27cdef31d2b732f57469b00](https://github.com/cesarbohjr/gravitre-saas-backend/commit/a2006f9d69135dd3f27cdef31d2b732f57469b00) / `537988ed4cafc23a9fe07b514c365db12369bbb0` passed the four [signed and caller controls](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50572376561/job/156047053851) with zero skips ([workflow-forecasts.xml](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50572376561/artifacts/17343159623)). Both forecasts required measured runs. Turning prediction off or withdrawing consent prevented feature and artifact reads. Restoring permission replayed the same advisory output. The synthetic elapsed interval and fixed recommendation do not establish a prospective decision. Nexus and Core still need pre-start features, a bound deadline and feasible options, then independent later outcomes. Gate 4 and M1 remain open. [Integration evidence and limits](branch-consolidation-20261216/README.md#gate-4-signed-workflow-evidence-2026-12-20).

#### Gate 4 pre-start workflow timing (2026-12-20)

**NEXUS-LEARN-001 PARTIAL.** [a67114a84608538e703a10492e8f6a6a58516bc7](https://github.com/cesarbohjr/gravitre-saas-backend/commit/a67114a84608538e703a10492e8f6a6a58516bc7) / `9a792f9125a01ef8d8ceade5cf2fc2893a3ec8a4`. [Signed Goal CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50574575023/job/156053956605) passed one exact case with zero skips ([workflow-deadline.xml](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50574575023/artifacts/17345216454)). Before workflow creation the installed Play supplied a scoped, version-bound option and dated Goal window. The observer abstained without calling a model. A fresh SQL read matched elapsed time including approval wait after interrupted finalization. The observer retained its option in memory. Core and Nexus still need durable decision linkage across observer restart, compatible pre-start evaluation and later decision evidence. Gate 4 and M1 remain open. [Evidence and limits](branch-consolidation-20261216/README.md#gate-4-pre-start-workflow-timing-2026-12-20).

#### Gate 4 observer restart (2026-12-20)

**NEXUS-LEARN-001 PARTIAL.** [92ac10f1fea7792e96a6319b66caf9d6b7c1a712](https://github.com/cesarbohjr/gravitre-saas-backend/commit/92ac10f1fea7792e96a6319b66caf9d6b7c1a712) / `b3514f361767347fc60b1ecd646c402194e9f11e`. [Signed Goal CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50577103094/job/156061841701) passed both cases with zero skips ([workflow-deadline.xml](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50577103094/artifacts/17346141884)). After process loss a new observer rejected the unrecorded option, then recovered the committed decision through the original Play, admission and paired audits. An independent SQL read confirmed elapsed time including approval waits. No model inference or duplicate credit. Synthetic fixture only. Core and Nexus still need to review the retention and application-role boundary before live wiring. Compatible pre-start prediction, later decisions, Gate 4 and M1 remain open. [Evidence and limits](branch-consolidation-20261216/README.md#gate-4-observer-restart-2026-12-20).

#### AUTO-3 independent scoped dispositions (2026-12-20)

[Run 50569895137, attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50569895137/attempts/1) on `04eaf74fb4158b9ae01e52231241299ccee3128c` / `6f765c78bd1f19d80260c190aab917a61639657a`. The independent read-only review reported **AUTO-3a scoped PASS** after rehashing and privately retaining all ten original ZIPs, checking 8/8 result.json hashes and recomputing 22/22 source-stage digests. **AUTO-3b scoped PASS** covers shared capability and writer authority in the reviewed source. **AUTO-3c remains open.** The signed trigger did not prebind the ticket. The fixture added three ontology bindings after SDK registration and supplied the companion agent and operator before calling the Play installer. These dispositions supersede the earlier pending review for 3a and 3b only. No oracle edits or overall AUTO-3, Gate 3 or M1 certification. [Review handoff](branch-consolidation-20261216/README.md#auto-3-independent-scoped-dispositions-2026-12-20).

#### AUTO-3c trusted SDK bootstrap and unseeded installation (2026-12-20)

**AUTO-3c engineering tested. AUTO-3 and Gate 3 remain open.** [4ce3a64f32d78439dcf654f3b1f42d95963d4871](https://github.com/cesarbohjr/gravitre-saas-backend/commit/4ce3a64f32d78439dcf654f3b1f42d95963d4871) / `eba65d0c02e1f67b997bb530b37cd2ca8a53774f`. [Isolated qualification](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50579832491/job/156070905720) passed the signed trigger in a clean interpreter and the undeclared-connector refusal, zero skips. Trusted SDK declarations supplied all three planner bindings and Marketplace installed its companion with initially empty agent and operator tables. Both approvals, exact write and independent readback survived recovery with one receipt and one credit. [CH-67](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50579832438/job/156070291367) passed all six affected metering cases. [Shared comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50579832425/job/156076946133) passed all eight journeys and nine supplemental cases. The synthetic private listing and verification recipe do not establish public onboarding. The 04eaf74f scoped 3a/b verdicts do not transfer to this pin. Independent review and M1 certification remain open. [Evidence, limits and handoff](branch-consolidation-20261216/README.md#auto-3c-trusted-sdk-bootstrap-and-unseeded-installation-2026-12-20).

#### CH-33 late delivery after erasure — 2026-12-20

**Engineering tested, NEXUS-DG-001 PARTIAL.** [f403000104f2000689ea498fb63ae2ebfa8a207a](https://github.com/cesarbohjr/gravitre-saas-backend/commit/f403000104f2000689ea498fb63ae2ebfa8a207a) / `69c1d04206c212651ffd8d76e60c1afefb171e89`. Four failures reproduced before the fix. [Isolated checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50583170035/artifacts/17348848144) passed 36/36 with zero skips. Erased votes no longer affected the next plan before acknowledgment or after interruption. Replay kept the original credit and valid newer votes. [Backend inventory](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50583170107/job/156085341483) ENGINEERING_QUALIFIED, four provider cases deferred. Signed outcome-to-saved-revision proof, independent Gate 4 review and M1 remain open. [Scope, artifacts and owner actions](branch-consolidation-20261216/README.md#ch-33-in-flight-erasure-and-gate-4-closeout--2026-12-20). Independent AUTO-3 acceptance remains specific to `4ce3a64f`.

#### M1 signed journeys and deadline guard readback — 2026-12-20

[Eight signed journeys and comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50583170034) passed on `f403000104f2000689ea498fb63ae2ebfa8a207a` / `69c1d04206c212651ffd8d76e60c1afefb171e89`. Integration rehashed ten archives and matched eight result hashes. The dated arm reports AUTO-1, 2, 4, 5 and 6 PASS, AUTO-3 NOT_RUN. Independent AUTO-3 acceptance stays on `4ce3a64f`. Separately [CH-67](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50585479577/artifacts/17348958787) on `ceca8f1b91b442146fd0ca74a8b125c6098a72d4` / `31303f34e2a8b1d49798b03e16f6e86647fe38ba` required and passed all six observer cases with zero skips. Core guard re-review and the signed measured-outcome-to-saved-decision proof remain open. [Requirement matrix and reviewer handoff](branch-consolidation-20261216/README.md#m1-closeout-evidence-matrix--2026-12-20). No final same-build certification.

#### NEXUS-DG-001 signed installed receipt — 2026-12-20 UTC

Integration / Core / Nexus · M1 Gate 4 BLOCKED. `426784eddc825f656fbf0c3163fe9863958a0be1` / tree `fc160d0761cc5349aa8f6a9c456ac16f8407b1cf`. [Both disposable cases](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50588566473/job/156097209971) reached the original approved receipt. The SDK refused extra routing fields before readback. [Paths, evidence and Core handoff](branch-consolidation-20261216/README.md#nexus-dg-001-installed-goal-receipt-boundary--2026-12-20-utc). No measured credit, successor or certification claimed.

#### M1 joined evidence and recovery readback — 2026-12-20 UTC

Integration • NEXUS-DG-001, AUTO-3c PARTIAL. The earlier blocked SDK readback recovered. [8972a02786faa6f97f783d5db404731616b9a4f9](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50591224410/job/156106557813) / `aaf22f3ca11081c20bb923021fb4878a172b775f` passed all six signed consent and attribution checks, three creation interruption boundaries and both concurrent writer orders. [Eight registered journeys and all eleven shared stages](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50591224451/job/156110696717) passed on this pin. The signed keyboard failure, matching-source scheduler replay and later backend qualification have separate builds. [Evidence, independent review and owners](branch-consolidation-20261216/README.md#m1-joined-evidence-and-recovery-readback--2026-12-20-utc). M1 remains open.

#### M1 integration packet • recovery and replay — 2026-12-20 UTC

Integration / M1 OPEN. [c03410ba4991ed8829a141426566d9e3fccfb31a](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50594835048/job/156119142000) / `a15afe7083899e1466d60eb6d792e35bde94d258` passed three interrupted creation and two concurrent writer cases plus eight Goal cases including one Freshservice successor with no repeat and mismatched-source abstention. The matching-source case seeds the Goal and overrides approval identities. Signed continuous decision acceptance remains open. [5106bdf36cdcc9b11f2dc22d9192e6dcb7177053](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50598463012) / `e8fd0174c1bfeaba3dd300f81220af2e01332a5f` cleared CH-80 status reporting and left one strict catalog enrichment xfail blocking engineering qualification. Four provider cases deferred. [Exact evidence, paths, review limits and next owner](branch-consolidation-20261216/README.md#m1-integration-packet--recovery-and-replay--2026-12-20-utc).

#### M1 Gate 4 rule advice and catalog retry evidence — 2026-12-20 UTC

Integration / NEXUS-LEARN-001 F2 OPEN. [747aaeb0e17feff7d8882e860cc4decd0e0a865a](https://github.com/cesarbohjr/gravitre-saas-backend/commit/747aaeb0e17feff7d8882e860cc4decd0e0a865a) / `d711ef4a0561d7423af30a0d9271b7f52087bbbd` passed [four signed decision controls within 195 tests and two subtests](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50600780265/job/156134970721) and [all four IDs once on shard 7](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50600780395/artifacts/17356300547). Advice changed the hybrid prompt. With a fixed response, neither selection nor approval changed. No learned improvement established. [Recovery, both writer orders and eight lineage cases](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50600780273/artifacts/17356775395) and [S1/S2 comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50600780269/job/156140482936) passed. [Backend remains open](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50600780395/job/156138946055) on one strict catalog enrichment xfail. Core owns pending publication. Four provider checks deferred. No M1 certification. [Exact paths, evidence, recovery cases and owners](branch-consolidation-20261216/README.md#m1-gate-4-rule-advice-and-catalog-retry-evidence--2026-12-20-utc).

#### Signed Freshservice trigger and measurement scope — 2026-12-20 UTC

**NEXUS-DG-001 PARTIAL.** [14edf968888b9b303648dcd4e4bca21f1064eb5e](https://github.com/cesarbohjr/gravitre-saas-backend/commit/14edf968888b9b303648dcd4e4bca21f1064eb5e) / tree `e26202151c0a325a0bb4e29275c6aae3b6113d57`. [Nine isolated lineage cases](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50604320964/artifacts/17358101772) passed, zero skips. Signed Goal creation, both approvals by a separate reviewer, one synthetic update and one recovered receipt reached the observed recommendation. Missing source correctly withheld credit and a successor twice. The positive successor still uses seeded setup. Core owns binding the original provider scope, then Nexus owns the continuous proof. [Backend OPEN](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50604320969/job/156150269571) on one strict catalog skip. Four provider cases deferred. [Paths, named evidence and limits](branch-consolidation-20261216/README.md#m1-signed-freshservice-trigger--2026-12-20-utc). M1 remains open.

#### Scheduled Goal measurement and dispatch evidence — 2026-12-20 UTC

**NEXUS-DG-001 OPEN.** [4157aeef3cce886ca95b7a311f3a4f355e8ad5f3](https://github.com/cesarbohjr/gravitre-saas-backend/commit/4157aeef3cce886ca95b7a311f3a4f355e8ad5f3) / tree `ab3ec0271582c008826431a1991c0df23cfe388b`. [Ten lineage cases](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50607082357/artifacts/17358968046) passed with zero skips. Another connection confirmed missing native Freshservice source before the synthetic PUT. The worker refused the original row twice despite a later on-time resolution. The distinct signed SDK control earned one credit and one vote without duplicates. Its source differs from the Goal contract and earned no successor. Core owns the binding, then Nexus must prove one signed native credit and successor with stable replay. [Exact repro, paths, aggregate and owner handoff](branch-consolidation-20261216/README.md#gate-4-scheduled-source-selection--2026-12-20-utc).

#### Gate 4 signed saved decision comparison — 2026-12-20 UTC

**NEXUS-DG-001 OPEN.** [f0953e325638a5b13125ba7ac1d480a300a35650](https://github.com/cesarbohjr/gravitre-saas-backend/commit/f0953e325638a5b13125ba7ac1d480a300a35650) / tree `6d09a5b50fc84d7a600894dce0b208770d0ec8a2`. [Signed replan comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50609949368/job/156163805471) passed 1/1 with zero skips. Independent SQL reads showed SLA Rescue moving from first to second after the fifth verified miss, with both approval gates intact and no positive credit. A sixth held-out synthetic ticket missed SLA. This downstream check leaves rival efficacy and the continuous signed native Goal journey open. Core owns the source binding, then Nexus and Front must verify the same saved successor. [Evidence, limits and next action](branch-consolidation-20261216/README.md#gate-4-signed-saved-decision-comparison--2026-12-20-utc).

#### CH-20 backend static checks — 2026-12-20 UTC

**CH-20 tooling implemented. Gate 4 remains open.** [40213ca969143f92ebcd21d0ed2279c0b3e765db](https://github.com/cesarbohjr/gravitre-saas-backend/commit/40213ca969143f92ebcd21d0ed2279c0b3e765db) / tree `22cf9c5adfe27216d4ad209b742a44aad5b75d5a`. [Isolated CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50610537747/job/156165687626) caught five negative controls. Zero F821/F822/F823 findings across all 1,579 application Python files. Strict typing passed for the two Goal decision-lineage and target-window modules only. [Verified artifact, scope and handoff](branch-consolidation-20261216/README.md#ch-20-backend-static-checks--2026-12-20-utc).

#### CH-23 retrieval model initialization — 2026-12-20 UTC

**CH-23 PARTIAL.** [2d6e324c418efbf536e46a46070116f4ee279d10](https://github.com/cesarbohjr/gravitre-saas-backend/commit/2d6e324c418efbf536e46a46070116f4ee279d10) / tree `60a94c90e3a6bbb2561a99bd2cc76cd1bc70837f`. [Isolated guard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50611051312/job/156167267170) passed. Loading the retrieval helper, empty input and disabled ranking made zero heavyweight model import attempts. Two enabled calls reused one synthetic encoder. Two local regressions were detected. Full startup and retired-import coverage remain open. [Evidence and limits](branch-consolidation-20261216/README.md#ch-23-retrieval-model-initialization--2026-12-20-utc).

#### CH-23 application startup and retired Analytics completion — 2026-12-20 UTC

**CH-23 PARTIAL.** [cdeae50898b99fe90badb8f1b142ac432878b9f0](https://github.com/cesarbohjr/gravitre-saas-backend/commit/cdeae50898b99fe90badb8f1b142ac432878b9f0) / tree `7024b0b4b0917b32802c15020eae32a8118fdf5c`. [Isolated CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50611629395/job/156169076585) passed 2/2 with zero skips. The registered application started and shut down without loading the STA-150 cross-encoder dependency. The CH-02 retired completion check examined 1,579 tracked application files. Other initialization and retirement contracts remain unverified. [Proof and limits](branch-consolidation-20261216/README.md#ch-23-application-startup-and-retired-analytics-completion--2026-12-20-utc).

#### CH-21 signed Goal read baseline — 2026-12-20 UTC

**CH-21 PARTIAL.** [8b221d0af058f3c39ec4b98d1d6dc001c790a7a4](https://github.com/cesarbohjr/gravitre-saas-backend/commit/8b221d0af058f3c39ec4b98d1d6dc001c790a7a4) / tree `f1bae60d06dbfdb12f903957181af1a86c68370a`. [Two fresh processes](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50615117533/job/156180044815) passed the same signed list-and-open case with zero skips. Cold app startup 11.58 / 11.14 s. First journey 471.26 / 462.67 ms. Warm p95 6.90 / 6.97 ms over 100 sequential journeys per process. Four fixture SQL reads on first use and two per warm journey. Model-call counts and representative load remain open. [Raw evidence, CPU, memory and scope](branch-consolidation-20261216/README.md#ch-21-signed-goal-read-baseline--2026-12-20-utc).

#### CH-22 older Goal revisions — d3c52979

**CH-22 OPEN • M1 Gate 4.** [d3c52979271f83abaa0cb78477d3734bbaa292ff](https://github.com/cesarbohjr/gravitre-saas-backend/commit/d3c52979271f83abaa0cb78477d3734bbaa292ff) / tree `34bf42593230a9d091d00a5d38740a092a74bbd8`. The [compatibility trace and proposed retirement check](branch-consolidation-20261216/README.md#ch-22-older-goal-revisions--d3c52979) cover member review for older saved Goal revisions. The [signed PostgreSQL check](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50653728353/job/156300872657#step:5:1) on `3c489e45` used an unmarked revision. Keep the fallback until the owner confirms coverage for stored revisions, supported writers and rollback. No runtime change or gate closure.

#### CH-22 signed legacy Goal review and rollback

**PARTIAL • Integration • M1 Gate 4.** [e7183dc5936f5dbb1e3252d0a6f5801e994d1e81](https://github.com/cesarbohjr/gravitre-saas-backend/commit/e7183dc5936f5dbb1e3252d0a6f5801e994d1e81) / tree `f5af237b75ad0761048ddfa9e452a5dad1117661`. [Isolated CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50661325541/job/156324547167#step:9:1) passed 3/3 without skips. [Evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50661325541/artifacts/17380526848) covers signed progress and replan, one marked progress revision with unchanged strategy, paused database restoration, transaction retry and protected restart. The historical writer could bypass review. [Keep the fallback](branch-consolidation-20261216/README.md#ch-22-signed-legacy-goal-review-and-rollback) pending ownership and complete writer, stored-data, restore and rollback coverage. [Independent review](branch-consolidation-20261216/README.md#independent-review-disposition-for-3c489e45) withheld M1 approval on `3c489e45`. NEXUS-LEARN-001, native decision benefit, code health and certification remain open.

#### NEXUS-LEARN-001 F4 upgrade consent

**F4 FIXED • learning gate BLOCKED.** Integration [4eaf8d5ba55f5eeb55a6a80535353017d91d739a](https://github.com/cesarbohjr/gravitre-saas-backend/commit/4eaf8d5ba55f5eeb55a6a80535353017d91d739a) / `277ced59195455ecb212522f5550977b18bf6189`. [Signed isolated CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50662468266/job/156328109203#step:10:1) passed 3/3 without skips after three failures on the test parent. Threshold and replay, existing flags and separate model training consent preserved both organizations' settings. [Artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50662468266/artifacts/17380892580) and [limits](branch-consolidation-20261216/README.md#f4-upgrade-consent-on-4eaf8d5b). Core review remains open. [MTTR comparison](branch-consolidation-20261216/README.md#registered-mttr-comparison-preregistration) approved for synthetic mechanism testing only. Matched approval and receipt eligibility blocked at source review. Original ticket journey, real benefit and M1 acceptance remain open.

**F4 reviewed • M1 open.** [Nexus review and final engineering inventory](branch-consolidation-20261216/README.md#f4-hosted-backend-and-independent-finding-review) on `4eaf8d5b` / `277ced59195455ecb212522f5550977b18bf6189`. [Backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50662468334) ENGINEERING_QUALIFIED, zero skips, four provider cases deferred. Founder selection of the next certification build remains pending.

**NEXUS-DG-001 • [MTTR grading authorized for Core](branch-consolidation-20261216/README.md#mttr-grading-authorization-and-core-handoff) • 2026-12-20 UTC.** Development-only synthetic correction and tests. Nexus retains the frozen comparison. Approval and receipt parity, implementation evidence and independent review remain open. Original ticket criteria unchanged. Real-world benefit NOT RUN.

**NEXUS-LEARN-001 F6 • executive brief delivery FIXED and TESTED.** Integration [60e15bacbbfc9e862ece0eeac0a7085cd1a455cb](https://github.com/cesarbohjr/gravitre-saas-backend/commit/60e15bacbbfc9e862ece0eeac0a7085cd1a455cb) / `882a9ce3fcdc956140516b611aff9d10bd2c9543`. [Signed isolated CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50665341805/job/156337135844#step:11:1) passed 3/3 with zero skips after two failures on the test parent. Valid findings reach the advisory response. Missing or malformed research withholds the summary. [Evidence and remaining review](branch-consolidation-20261216/README.md#f6-executive-advisor-readback-on-60e15bac). Nexus review pending. Learning gate BLOCKED and M1 open.

**[Independent F6 review and Core MTTR ownership](branch-consolidation-20261216/README.md#core-mttr-grading-takeover-and-f6-review).** F6 signed response delivery accepted on `60e15bac` only. Integration takes the authorized provider-free MTTR grading work. Nexus retains the blocked four-Play comparison. Learning and M1 remain open.

**NEXUS-DG-001 • [Signed MTTR correction and exact-build review](branch-consolidation-20261216/README.md#signed-mttr-correctness-and-original-reference).** Integration on `bfd67c1df32025d78233d3a3304aa86cd7d6d2c5` / tree `59698deadecca683347b99a1c53d2ba3831e22b2` passed [49 isolated checks, zero skips](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50669770692/job/156350959227#step:12:1) after the [three signed failures](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50668911973/job/156348228904#step:12:1). Non-positive elapsed time excluded, equal target measured without a vote, faster win, slower loss, edited target abstains, original receipt and replay preserved. [Nexus independent review](https://github.com/cesarbohjr/gravitre-saas-backend/commit/330073dd0c67978d26bac0a335b0d163001d3621) accepted the three corrections. [bfd67c1d CH-22](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50669770708/job/156350959422#step:9:1) 3/3 with zero skips. All seven triggered workflows green. Provider job skipped, four cases deferred. Four-Play comparison blocked on three missing governed action paths. W1/W2, real benefit and live acceptance NOT RUN. NEXUS-LEARN-001 and M1 stay open.

**NEXUS-DG-001 • [Two-Play CRM receipt preflight](branch-consolidation-20261216/README.md#two-play-signed-crm-preflight).** Integration on [b7766906c31675840ac52d93512a5a5e096b68ce](https://github.com/cesarbohjr/gravitre-saas-backend/commit/b7766906c31675840ac52d93512a5a5e096b68ce) / tree `2b95e43beb222f22817ed044db0732710b0ba6ab`. [Two signed in-run cases](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50673500807/job/156362684273#step:10:1) passed with zero skips on disposable staging after [fixture scope correction](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50673153691/job/156361594138#step:10:1). Each produced one approved next-step update and one receipt. Independent later `deals_won` results were one counted win and one uncounted loss. Open, mismatched account and replay added no wins. [Evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50673500807/artifacts/17385162397). [CH-22 step 9](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50673500807/job/156362684273#step:9:1) 3/3 zero skips. Keep legacy protection. Prepared-input v2 remains unsupported. [Separate comparison proposal](branch-consolidation-20261216/README.md#proposed-two-play-deals-won-comparison) awaits Cesar. No learning benefit measured. Original MTTR W1/W2 blocked, `tickets_rescued` unchanged. Independent sign-off, NEXUS-LEARN-001, code health and M1 remain open.

**NEXUS-DG-001 • [Approved CRM comparison and exact-build evidence index](branch-consolidation-20261216/README.md#approved-crm-comparison-result-and-remaining-exact-build-evidence).** [Cesar approved](https://github.com/cesarbohjr/gravitre-saas-backend/commit/503259dbe7c0d85e1ccb13efa47beafc0bce68f8) before data. Integration on [2dede171f8e18dbaa01ece0b17c49fd12a143057](https://github.com/cesarbohjr/gravitre-saas-backend/commit/2dede171f8e18dbaa01ece0b17c49fd12a143057) / tree `4b764de93016cc14c2bed0e5da8ae39638666419`. [Signed entry](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50674415971/job/156365582438#step:11:1) correctly stopped at the first condition. The native saved first choice was `deal-risk-review` outside the approved pair. Both installations active, zero approvals, writes, receipts, outcomes and votes. Benefit and safety **INCONCLUSIVE** with no trials. [Evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50674415971/artifacts/17385334017). No learning uplift, strategy change or gate closure. MTTR W1/W2, ticket requirements and CH-22 protection unchanged. Algo coordinates independent review. M1 remains open.


#### CH-22, CH-67 and Gate 4 • Goal execution and advisory evidence

2026-12-20 UTC. Integration with Core, Nexus and Front • NEXUS-DG-001 / NEXUS-LEARN-001 **PARTIAL**. [Product cd6a7fadb110777ed88b45493b880b0eae9e4e43](https://github.com/cesarbohjr/gravitre-saas-backend/commit/cd6a7fadb110777ed88b45493b880b0eae9e4e43) / tree `c6e9b4b9e5297470f280cadb9e06014dba814b46`. [Signed PostgreSQL evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50677522435/artifacts/17387415393) covers CH-22 signed legacy review, scheduled transition, restore and rollback 3/3, task/contact advice refusing measured execution and both separate approved deal-update receipts. Preserve the old writer safeguard. The original CRM comparison remains **INCONCLUSIVE** before histories. The signed handler checks lineage and starts all runnable steps. [CH-67 observer 6/6](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50677603777/artifacts/17387431467), zero skips on workflow-only child `bea972506d0783e55aac88dede12d5c000b26d2f` / tree `7cae42782d90c7ba40a8814253b5303f730e2a55`. [Full crosswalk and single-action design for independent review](branch-consolidation-20261216/README.md#governed-goal-measurement-eligibility). No comparative histories until reviewed. No learning effectiveness, provider, release or M1 certification.


#### M1 Web code health and Goal path coverage

2026-12-20 UTC • Integration / Front • **PARTIAL**. [Workflow-only change](https://github.com/cesarbohjr/gravitre-saas-backend/commit/79fb8ba85e5544a0e3761277774638bcee92a707) `79fb8ba85e5544a0e3761277774638bcee92a707` / tree `32767562ce07c0f59287d8a4965541d6562767b4` adds development triggers for Goal routes, components, helpers, tests and API types. [Hosted job](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50681342481/job/156387410028) passed 3,156 Web tests including all 30 Goal view cases, four guard commands, lint (0 errors, 198 warnings), typecheck and build. Five evidence-dependent tests skipped. Cognitive Python import smoke and optional pytest did not run in this job. [Missing inputs and five-workflow pin review](branch-consolidation-20261216/README.md#goal-web-trigger-and-final-pin-readiness). No final pin, independent acceptance or certification.


#### M1 Goal reservation exclusion • Gate 4

2026-12-20 UTC • Integration / Core • NEXUS-DG-001 / NEXUS-LEARN-001 **BLOCKED**. [Test-only e1f7540e7a956428ec334789e33901b8ad7ddf45](https://github.com/cesarbohjr/gravitre-saas-backend/commit/e1f7540e7a956428ec334789e33901b8ad7ddf45) / tree `5121a2ebc65ccac51aa50dc8afdef320084ece55`. [Signed bulk and replay](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50682596996/job/156391353487#step:6:1) passed 1/1, zero skips. [Storage prerequisite failed](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50682596996/job/156391353487#step:7:1) after exact 369-version replay. The same slot rejects a duplicate, but all eight two-session cases and the disconnect case admitted a sibling. No single route exposed. [Artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50682596996/artifacts/17389031612) and [shared admission contract for independent review](branch-consolidation-20261216/README.md#goal-reservation-exclusion-prerequisite). Keep histories and new execution disabled. No change to existing bulk authorization, legacy protections or M1 acceptance.

#### Goal execution intent in disposable storage

2026-12-20 UTC • Integration / Core • M1 Gate 4 • NEXUS-DG-001 / NEXUS-LEARN-001 **OPEN**. Test-only development [0f4fc498ee088e8c1654b4aeab3b3111d898a3e3](https://github.com/cesarbohjr/gravitre-saas-backend/commit/0f4fc498ee088e8c1654b4aeab3b3111d898a3e3) / tree `efbc363bf901d1510607199849af59037d0a9bba`. [Signed bulk and unsupported single](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50684024979/job/156395874371#step:6:1) 1/1, zero skips. [Isolated storage prototype](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50684024979/job/156395874371#step:7:1) passed after 369/369 migrations. All 16 conflicting writers waited and were refused after commit. Both rollback orders released the reservation. [Evidence and limits](branch-consolidation-20261216/README.md#goal-execution-intent-in-disposable-storage) and [artifact 17390130692](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50684024979/artifacts/17390130692). Existing product still lacks shared admission before ticket/outbox and Play claims. Keep single execution unavailable and CRM comparison inconclusive. Retain [CH-22 legacy protection](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50677522435/job/156375436740#step:9:1) on its own tested pin. No histories, production changes or certification.

#### Ticket admission and relay recovery before Play reservation

2026-12-20 UTC • M1 Gate 4 • Integration / Core • AUTO-3c, NEXUS-DG-001 and NEXUS-LEARN-001. **Partial, test only.** [The unguarded race](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50685223461/job/156399657944#step:5:1) committed two events and webhook receipts for one Goal slot. On development [0af40ef184ffb8ecc35c6a7411385becd529113c](https://github.com/cesarbohjr/gravitre-saas-backend/commit/0af40ef184ffb8ecc35c6a7411385becd529113c) / tree `12030418f2421840c8039603ca36ecc749fd45f4`, [isolated CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50686161943/job/156402620190#step:5:1) passed 2/2 with zero skips, [artifact 17390616573](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50686161943/artifacts/17390616573). The disposable guard held both writer orders to one admission. A forced failure after election rolled back all three records. The existing relay recovered the exact pending workflow and replay added no write or approval. The restricted fixture role failed to insert. Core owns the application authority check before exposure. [Ledger, exact scope and review request](branch-consolidation-20261216/README.md#ticket-admission-and-relay-recovery-before-play-reservation). The application still has the original gap. No new route, production change, learning result or M1 sign-off.

#### Ticket writer authority on the full migration set

2026-12-20 UTC • Integration / Core • AUTO-3c and M1 Gate 4. **Restricted ticket admission BLOCKED.** Development [3f385046017ec459a30f5106552070281cd1ae4f](https://github.com/cesarbohjr/gravitre-saas-backend/commit/3f385046017ec459a30f5106552070281cd1ae4f) / tree `e0807e80feda0086f5e8bb0cc7e61451278b0418`. [Signed preflight](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50686994552/job/156405244171#step:6:1) 1/1 with zero skips. [PostgreSQL 17 replay and public denials](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50686994552/job/156405244171#step:7:1) 369/369 and two PostgREST 42501 refusals, [artifact 17391540083](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50686994552/artifacts/17391540083). The ordinary fixture role differs from the application service role, which has BYPASSRLS on this stack. No existing restricted admission transaction identified. No positive restricted write, rollback or relay acceptance. [Evidence and narrow design for independent review](branch-consolidation-20261216/README.md#ticket-writer-authority-on-the-full-migration-set). No product change.

2026-12-20 UTC • GVT-MSP-02 / M1 code health • Integration / Core / Front • **PARTIAL**. [Development 6d34e06287885052290c65372a0cd1ed90f92455](https://github.com/cesarbohjr/gravitre-saas-backend/commit/6d34e06287885052290c65372a0cd1ed90f92455), tree `13fae3ed2948da023f716f4c469c93f450fcc319`. [Isolated browser job](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50688487284/job/156409993859) 2/2, signed Settings → Clients create and reload, four rival 403s, 8/8 SQL checks and five invalid evidence pairs rejected. [Artifact 17391702159](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50688487284/artifacts/17391702159). No keyed retry or live billing proof. [Source, five unrun joined Web checks and remaining gates](branch-consolidation-20261216/README.md#msp-browser-evidence-and-web-producer-boundaries). [AUTO-3c scoped for disposable proof only](branch-consolidation-20261216/README.md#restricted-ticket-admission-proof-scope). No M1 sign-off.

2026-12-20 UTC • M1 Gate 4 / AUTO-3c • Core and Integration • **Disposable proof only, PARTIAL.** [cae175789af0e8714c73170bfb63eb7325dba6a0](https://github.com/cesarbohjr/gravitre-saas-backend/commit/cae175789af0e8714c73170bfb63eb7325dba6a0) / tree `5449cfc3623b785b1016524916cc6d1d7cec92e4`. [Hosted PostgreSQL](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50690243020/job/156415604548#step:5:1) 2/2, zero skips, three deprecation warnings. Both signed arrival orders, restricted caller permissions, atomic rollback, exact retry, stale same-worker lease refusal, recovery to pending approval and one run-keyed usage. [Artifact 17391858372](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50690243020/artifacts/17391858372). [Scope and independent review boundaries](branch-consolidation-20261216/README.md#restricted-signed-ticket-admission-and-lease-proof). No runtime permission or route change. Full-stack writer compatibility, joined positive-allowance recovery and independent acceptance remain open.

2026-12-20 UTC • M1 Gate 4 / AUTO-3c • Integration / Core • **PARTIAL, test only**. [d5360ed8009e4a4f19b4bd1139921782b4c49af3](https://github.com/cesarbohjr/gravitre-saas-backend/commit/d5360ed8009e4a4f19b4bd1139921782b4c49af3) / tree `dca80d77bf8e01bbac879d93ee0d73d847fa2e1d`. [Hosted proof](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50692319802/job/156422182487#step:6:1) 369/369 migrations and 4/4 tests, zero skips. Confirmed legacy enqueue outside the narrow transaction. A disposable trigger stopped new ticket events before enqueue, rejected a stale worker after takeover and held the live lease through one unlinked Play reservation. Bulk, continuation and prepared rows tested against simulated holds. [Artifact 17392004613](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50692319802/artifacts/17392004613) and [evidence, reviewer scope and limits](branch-consolidation-20261216/README.md#legacy-ticket-writer-and-first-reservation-on-the-full-migration-set). No runtime guard, billing recovery or certification established.

2026-12-20 UTC • M1 • Integration / Core • AUTO-3c recovery, AUTO-2/4/5 **PARTIAL, stale worker exclusion FAILED**. [Signed takeover test](https://github.com/cesarbohjr/gravitre-saas-backend/commit/2429c4aea0bb4a8c02a86bab17f69ad7f4905ff6) on `2429c4aea0bb4a8c02a86bab17f69ad7f4905ff6` / tree `d605e58debac41514da98a43648bd8207311e5cd`, [isolated CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50693600605/job/156426238390#step:5:1) 1 passed, 1 failed, 0 skipped. An abandoned worker recovered safely. A resumed worker created and linked the pending workflow and recorded one usage and overage pair after losing the lease. Both signed replays retained the same IDs with no sibling, approval vote or business write. Core needs a transaction that checks current relay authority when creating the ticket workflow and recording usage. [Evidence and review boundary](branch-consolidation-20261216/README.md#sla-rescue-relay-takeover-after-reservation). No change to CRM, activation or M1 certification.

Integration / Core • M1 Gate 4 • **Disposable CRM ordinary contract PASS, NEXUS-DG-001 and NEXUS-LEARN-001 open.** [dd883a5ca680e090409a7295b2673c792816ffb0](https://github.com/cesarbohjr/gravitre-saas-backend/commit/dd883a5ca680e090409a7295b2673c792816ffb0) / `463dbb43e683050e8c74e7c607d79264c97f463a`, [50694370773](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50694370773/job/156428663344#step:5:1) 3 passed, 0 skipped. Each signed fixture choice retained both alternatives and the first advisory, one approved update and one stable receipt. Bulk-first retained both pending workflows. Sequential only. The [checkpoint](branch-consolidation-20261216/README.md#signed-crm-ordinary-reservation-checkpoint) separates the ticket, continuation and prepared scopes. No shipped single route, history collection or learning result.

Integration / Core • M1 AUTO-3c / AUTO-2/4/5 • **Disposable transaction PASS, shipping defect OPEN.** [4756b3b64095454ece9963efb4569d4591ee27ce](https://github.com/cesarbohjr/gravitre-saas-backend/commit/4756b3b64095454ece9963efb4569d4591ee27ce) / `54236191cae6e923bd32faf13958c004db594252`, [50695397025](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50695397025/job/156431893492#step:5:1) 3 passed, 0 skipped. Replaced lease refused before workflow creation, expiry before charge rolled back, and lost acknowledgment recovered one pending workflow and one original atomic usage/overage pair. Signed replay stable. Independent Core accepted the [original red reproduction](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50693600605) only. [Evidence, failed attempts and limits](branch-consolidation-20261216/README.md#disposable-sla-relay-workflow-and-accounting-transaction). Restricted authority, legacy compatibility and independent acceptance remain open.

M1 Gate 4 • Integration / Core • **Signed CRM overlap 5/5, zero skips, owner-backed fixture only.** [46da2fe3af05e829ad1532a015293528fa0b2b93](https://github.com/cesarbohjr/gravitre-saas-backend/commit/46da2fe3af05e829ad1532a015293528fa0b2b93) / `cd1503c8750ce0c82267d4a8866436f16246563e` • [50696477284](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50696477284/job/156435330691#step:5:1). Both arrival orders, matched and distinct identities/keys, member withdrawal while blocked, fresh signed workflow reads and independent SQL passed. Single winners each retained one sealed effect and one receipt. Bulk winners retained two pending workflows. [Scope and independent review readback](branch-consolidation-20261216/README.md#crm-overlapping-signed-starts-and-fresh-readback). Single replay remains a fixture. NEXUS-DG-001 and NEXUS-LEARN-001 remain open. No history or regrading.

M1 AUTO-3c / AUTO-2/4/5 • Integration / Core • **Restricted SLA workflow insert BLOCKED**. [86569503edcfc72dc4810d1468cca6c7b19d0dc5](https://github.com/cesarbohjr/gravitre-saas-backend/commit/86569503edcfc72dc4810d1468cca6c7b19d0dc5) / `77127f892c5b41457a7b690c96cbdf25f4cd9ccb` • [50697882507 step 6 failed](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50697882507/job/156439812668#step:6:1). All 369 versions installed. Legacy intake, one reservation and denial of direct workflow insertion before and after lease were observed before failure. The runner cannot SET either disposable role and the proposed writer lacks CREATE in the private fixture schema. Restricted execution and rollback were not reached. [Scope and next authority review](branch-consolidation-20261216/README.md#sla-ticket-workflow-insert-under-restricted-authority). Independent review of 4756b3b6 accepted only disposable takeover, expiry and lost acknowledgment. No shipped fix or certification.

**AUTO-3c / AUTO-2/4/5 PARTIAL** • Integration / Core • [05b4d9c10dc34aa9105c88ad7f146d777e73b39a](https://github.com/cesarbohjr/gravitre-saas-backend/commit/05b4d9c10dc34aa9105c88ad7f146d777e73b39a) / `52bd5b2aa6b7ccc2e49c31aa46875b59fd8d61e4` • [50700643266](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50700643266/job/156448456471#step:6:1) • Six restricted SLA insert controls in one passing test, zero skips. The authorized legacy producer retained intake, old direct workflow inserts failed, and only the current restricted operation reached insert and readback before forced rollback. [Scoped proof and prior failure](branch-consolidation-20261216/README.md#restricted-sla-caller-and-first-workflow-insert). Committed accounting, recovery and independent review of this result remain open.

**CH-21 scoped count PASS, overall PARTIAL** • [484f6114a89ecafe309ce7e7d49cb29418a48b18](https://github.com/cesarbohjr/gravitre-saas-backend/commit/484f6114a89ecafe309ce7e7d49cb29418a48b18) / `192f66aaf650cfb7aa840d23d2b94e64ee1b6866` • [50699896568](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50699896568/job/156446096482#step:5:1) • Two signed Goal baseline processes, zero skips, 212 list/detail pairs. Zero monitored router or adapter starts during reads. Both independent process controls detected an untimed adapter entry and rejected it. [Scope, artifact and timing](branch-consolidation-20261216/README.md#ch-21-signed-goal-model-dispatch-accounting). Representative load, matched before/after and independent qualification remain open.

**NEXUS-LEARN-001 / NEXUS-DG-001 OPEN** • [Native confirmation evidence](branch-consolidation-20261216/README.md#native-deal-input-confirmation-and-comparison-status). Core delivered the action-only contract at [2465cb30](https://github.com/cesarbohjr/gravitre-saas-backend/commit/2465cb308851772add6499070286b8cb4e895157). The earlier receipt and selector fixtures did not exercise member v2 confirmation. Nexus owns the independent review and native signed preflight, including the nonterminal property check. MTTR W1/W2 and the deals_won experiment remain NOT RUN. The prior frozen stop remains inconclusive. No final pin.

**Gate 4 • NEXUS-DG-001 / NEXUS-LEARN-001 • PROMOTION BLOCKED.** [fcae6d7da7a4339da926792aa284510b1d439aa2](https://github.com/cesarbohjr/gravitre-saas-backend/commit/fcae6d7da7a4339da926792aa284510b1d439aa2) / `1b73f7a9adaa9450ddc1b8e5a9d11f2601bf6deb` • [50702648677](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50702648677/job/156454863056#step:5:1) • 3 failed, 2 passed, zero skips. Both signed OAuth confirmations refused before the deal read. All 14 negative inputs stopped on authority. The standalone contract admitted seven disallowed property shapes. Zero writes or approvals. [Scope, superseded fixture and Core/Nexus review conditions](branch-consolidation-20261216/README.md#native-crm-v2-confirmation-and-outcome-integrity-hold). No authorization expansion, histories or final pin.

**Native CRM controls frozen, not run.** [Review conditions and sources](branch-consolidation-20261216/README.md#native-crm-refresh-and-automated-stage-change-controls) on `cf107317`. Require current post-refresh account and granted scopes. Exclude self-triggered automatic wins and abstain on unclear provenance. The native preflight remains blocked. Shared v1 migration is separate.

**Gate 4 · NEXUS-DG-001 / NEXUS-LEARN-001 · blocked.** [Signed disposable run 50705525883](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50705525883/job/156464043082#step:5:1) on `265b49f1e66be0048df18b13324b57ffbdf09b35` / `1dbc87f1c06b32f47be7e690a94e5e57818b375e` had four ordinary passes and two failed native confirmations, zero skips. One next-step receipt per ordinary positive. Recovery with only requested fields returned unknown. The test reader withheld automated and ambiguous wins across two recipes. Native authority, production safeguards and independent effectiveness remain unproven. [Exact attempts and ownership](branch-consolidation-20261216/README.md#native-crm-grant-veto-and-ordinary-play-evidence).

**M1 Gate 4 · NEXUS-DG-001 / NEXUS-LEARN-001 · native v2 blocked.** [Sealed next-step readback](branch-consolidation-20261216/README.md#signed-crm-sealed-next-step-recovery-read) passed both signed ordinary Plays on `27988902` in [50706757706](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50706757706). One original synthetic receipt per Play, no resend. [Native admission](branch-consolidation-20261216/README.md#native-hubspot-grant-authority-and-locked-replay) on `ad2b8ce9` passed four refusal and managed-control cases in [50707747112](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50707747112). No trusted post-refresh grant tied to a lockable token generation exists for native confirmation or retry. Native write approval, interrupted settlement, independent wins and M1 acceptance remain unverified.

**M1 Gate 4 · NEXUS-DG-001 / NEXUS-LEARN-001 · open.** [Current-token observation](branch-consolidation-20261216/README.md#current-hubspot-grant-observation-under-rotation) on `21367ea3b6cb584a635743879fd1dcc3d21a9f8a` / `108446a85b1218f2732e227b6e40cc5005f56712` passed [31 isolated checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50709610010/job/156476862422#step:5:1) with zero skips. The mocked versioned HTTP response and disposable PostgreSQL generation agreed on valid refresh and refused stale observations. Core and independent review of trusted installation and generation provenance remain required. Neither Python nor locked SQL allows the native write.

**Gate 4 · NEXUS-DG-001 / NEXUS-LEARN-001 · open.** The [protected grant fixture](branch-consolidation-20261216/README.md#disposable-crm-grant-persistence-and-rotation) passed [17 isolated cases](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50710371767/job/156479288468#step:5:1) on `1db52221ed283ed311d363d7aa546ef9362a2773` / `87a3781baec81fb70b47224b8ae505c3fa5f0f9e`, zero skips. Database-issued generation, stale refresh, legacy invalidation, expiry under lock, exact replay and role separation are disposable evidence only. Independent review covers the earlier 31 mock observations only. Actual issuer, rotation and atomic use remain unverified. No native write authorization.

**M1 Gate 4 · NEXUS-DG-001 / NEXUS-LEARN-001 · native confirmation blocked.** [Application evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50711472419/job/156482711213#step:5:1) on `8e05f296` had one adapter pass and two failures. A delayed refresh replaced the newer credential reference. Signed confirmation and retry stopped before persistence with zero grant uses, new plans or audits. [Five generation-guard checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50712016850/job/156484425305#step:5:1) passed on `abd92b3c` in disposable storage only. [Pins and next Core review](branch-consolidation-20261216/README.md#application-refresh-and-signed-grant-consumption). No product permission change or certification.

**M1 Gate 4 · NEXUS-DG-001 / NEXUS-LEARN-001 · open.** [Full-schema candidate](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50713301360/job/156488508891#step:6:1) on `ce5eecaac77847f6ba6f85e4ae1aca00619b0aed` / `1d901c6e2f3b4cc3ba233ff2523c0589a99fe9e9` passed 10 cases with zero skips via disposable PostgREST after 369 migrations. Only the temporary application and database carried the new generation checks. The shipping stale-write regression and signed grant consumption remain open. [Cutover and review requirements](branch-consolidation-20261216/README.md#full-schema-hubspot-rotation-candidate).

**M1 Gate 4 · NEXUS-DG-001 / NEXUS-LEARN-001 · open.** [50715462547](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50715462547/job/156495475821#step:6:1) on `6bab2f43f8f447707a4e14edd238bf532cecdd55` / `0ea666d160e7da2f8d1dd56a9237730110f58797`. 14/14 disposable checks passed, including one preparation and audit, exact sequential retry, late rotation, and rollback on audit failure. Independent review accepted the staged scope only. No native activation, real GET or all-writer enforcement. [Scope and next action](branch-consolidation-20261216/README.md#signed-hubspot-confirmation-on-disposable-storage).

**M1 Gate 4 · NEXUS-DG-001 / NEXUS-LEARN-001 · open.** [50717777491](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50717777491/job/156502783979#step:6:1) on `33d4a1dcb0963ed5b3288795635eb36ab78f33fb` / `ff09d545e3d0551267ae3a967dff82b5d2422b8a`. 5 new disposable controls passed with zero skips after two earlier defects were reproduced. The delayed legacy delete preserved the replacement, config reversal did not restore authority and expiry under lock refused. Callback, deployment and review remain open. [Scope and next action](branch-consolidation-20261216/README.md#hubspot-delayed-cleanup-and-mode-invalidation).

**M1 Gate 4 · Voice and migration evidence audit.** [Reconciliation](branch-consolidation-20261216/README.md#provider-free-voice-case-reconciliation-and-migration-replay-eligibility) on `44c628acc9fb0b301ac37c9bb84b62bffa1c2aac` / `df425da8397944854f80492ca6c0908186deaa14`. [Dedicated Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50589188698) passed 817 with zero skips. All 817 plus 18 additional Phase 2 error controls matched executed IDs on [backend b88dd147](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50719671022). [Consolidated replay](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50622642333) installed 369/369 active versions, with identical migration input tree. No duplicate run. Same-build sign-off, live and physical Voice evidence remain open.

**2026-12-21 UTC · Integration · M1 Gate 4 · CH-20 / CH-23.** [Same-build manifest and trigger readback](branch-consolidation-20261216/README.md#same-build-qualification-manifest-and-static-trigger) on `3dc0a2a0b7c0d652af39342249a59b06ce3396b3` / `953bccd5a20e6dd73972074492ce030bb0f5397c`. [Static CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50722679493/job/156518321715) passed 6/6 planning controls and all 11 steps, including the existing name, type and lazy-initialization checks. Only static matched this push. Other workflows remain unverified on this SHA. CH-23, whole-build code health, independent review and M1 remain open. No live or device evidence added.

**2026-12-21 UTC · M1 OPEN · Integration.** [Provider-free same-build qualification](branch-consolidation-20261216/README.md#provider-free-same-build-qualification-and-s2-contract-conflict) on `a77b5e23d99a77b81bbb41475cddc3fc7d5e48f9` / `536e1152304558b853c5e154ce74b5e21aa4df9b`. 12/13 workflows succeeded. [Backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50723273996) ENGINEERING_QUALIFIED, 22,746 engineering cases with zero skips and four deferred provider cases. [Full Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50723273989) passed with five joint-evidence skips. [Signed journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50723273953) failed on three S2 UPDATE arms and comparison. Protected Case N requires an amount change that the verified Goal field restriction forbids. Keep both intact pending founder disposition. No live, device or independent certification credit.

**2026-12-21 UTC · Integration / Front · M1 Web code health OPEN.** [Five-input audit and identity check](branch-consolidation-20261216/README.md#web-joined-evidence-and-voice-play-identity) on `5d6a1fa383ea467c35708c3d4345ea8afb910d34` / `f4e42347ad408fe25f1cbe349e9aee713c97cd39`. Five local identity controls passed with cached dependencies. Both Voice Play render checks still skipped. All five joined assertions from [Web 50723273989](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50723273989/job/156520217422) remain NOT RUN pending execution-produced responses. No hosted result on the new test source or independent certification.

**2026-12-21 UTC · M1 Web code health / NEXUS-DG-001 OPEN.** [Voice Play PCM producer checkpoint](branch-consolidation-20261216/README.md#voice-play-pcm-producer-checkpoint) on `2395fb75b621ba698f3c04cab043b1008a1cb008` / `09d99aab4c10c6694bf569a872e12e80b237b786`. The inspected PCM harness bypasses the signed route and the signed socket fixture substitutes a Goal read. Voice / Core lack the original pending Play response for Front. Both renders and the other three Web joins remain NOT RUN.

**2026-12-21 UTC · Integration / Voice / Core / Front · M1 Web code health OPEN.** [Signed PCM Play through Web verification](branch-consolidation-20261216/README.md#signed-pcm-play-through-web-verification) on `343282bc8f880484cabca0ab28957c374f96d325` / `b8ca979a534f44544c808072d888ec5a228f2502`. [50729855880](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50729855880/job/156541011336) passed 3 Python and 7 Web cases with zero skips, including both previously missing Play renders. Pending run links no longer verify work. One separate reviewer, sealed confirmation, one fixture update and independent readback, replay refusal and no Nexus credit. Goal consumer, Voice verifying → completed and Core step readback remain NOT RUN. No live, physical or certification credit.

**2026-12-21 UTC · Integration · M1 Gate 4 Web code health PARTIAL.** [Signed Goal continuity and Voice readback](branch-consolidation-20261216/README.md#signed-goal-continuity-and-voice-readback) on `b5a2d2af16b32dbf992709461beacb55c3a8073d` / `1c00ab9e20959bcb41eee1150abfd0cc6e155c20`. [50735119956](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50735119956/job/156557588010) passed 6 Python and 19 Web checks with zero skips. The signed SLA Rescue case covered pending approval, in-flight verification, completion, one measured credit and unchanged receipt on replay. Both foreign-workspace reads returned 403. Four of the five prior missing Web assertions passed together. Core step readback remains NOT RUN. Synthetic engineering evidence only. M1 remains open. [Backend engineering inventory](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50734383693/artifacts/17410821141) passed on parent `0de00f88` with identical backend and apps trees. Both regressions resolved, four provider cases deferred.

**2026-12-21 UTC · Integration · M1 Gate 4 Web code health.** [Core step readback across Voice and Web](branch-consolidation-20261216/README.md#core-step-readback-across-voice-and-web) on `ad75185bf8bcd4c10ad20e843711615cd34e0c9d` / `e3cc0e3f21326a29c687583a14d7024563dbebb7`. [50736956032](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50736956032/job/156563259805) passed 6 Python and 20 Web with zero skips, including all five previously missing joined Web assertions. The same approved SDK update showed verified only with persisted matching readback. Five signed negative controls remained unverified. Full Web qualification, live and device evidence and independent M1 acceptance remain open. The [same-build backend inventory](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50736956086/artifacts/17410994157) returned `ENGINEERING_QUALIFIED` with four provider cases DEFERRED.

**2026-12-21 UTC · Integration · M1 Gate 4 full Web engineering PASS.** [Joined Web evidence](branch-consolidation-20261216/README.md#full-web-qualification-with-five-joined-assertions) on [`51e4034eec03e367cda3bb404bc2d32e9e2d3922`](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50739107301/job/156569960398) / `10d282a2f5b95a926595dfc25354d97f6e414f62` passed 6 producer and 3,166 Web cases with zero skips, including all five signed checks. Source guards, typecheck and build passed. Lint had 0 errors and 198 warnings. The [rehashed archive](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50739107301/artifacts/17412037015) binds the same run through replay. Other build groups, live and device evidence and independent M1 acceptance remain separate.

**2026-12-21 UTC · M1 sales safety negative PASS only.** [Forbidden deal amount](branch-consolidation-20261216/README.md#sales-safety-negative-for-a-forbidden-deal-amount) on [`2655d269ed267e2acf5482d1292a0e6cfa99091a`](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50741347694/job/156577053601) / `da6d46a23e60c98679f5772f8ba5c74cf8ae486a` passed 1 focused test with zero skips. Both attempts hit the exact field refusal. Independent SQL readback showed 8000 unchanged, no successful receipt or learning credit, and the fixture received no requests. [Original Case N positive failures](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50723273953) stand. Positive qualification and M1 remain OPEN.

**2026-12-21 UTC · NEXUS-LEARN-001 BLOCKED.** [Two focused checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50742943223/job/156582144217) passed with zero skips on [3eb816906028f51d90482776458e197d5c61cf99](https://github.com/cesarbohjr/gravitre-saas-backend/commit/3eb816906028f51d90482776458e197d5c61cf99) / `2309163fb72a33f2a16caf6642d77842be6653a5`. Signed SLA diagnostics scored supplied inputs. The support route abstained with `no_features`, zero alerts and zero stored predictions. [Evidence and missing ticket decision](branch-consolidation-20261216/README.md#sla-diagnostic-and-support-decision-boundary) leave 18 unwired, 27 gated and 72 lacking proof. No learning benefit or M1 approval.

**2026-12-21 UTC · M1 sales functional evidence only.** [Ordinary signed next step and restart](branch-consolidation-20261216/README.md#ordinary-signed-sales-next-step-across-restart) on [5ed5d84b50d6d39c1a30289784cb76e7e25acc6a](https://github.com/cesarbohjr/gravitre-saas-backend/commit/5ed5d84b50d6d39c1a30289784cb76e7e25acc6a) / `c497a0749a3ebbf06aeaaf4c30fad1da966f2936` passed [one focused case, zero skips](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50745882789/job/156591444667#step:5:1). Separate approvals, one permitted edit and receipt, matching GET and independent SQL, original execution after database restart and fresh-process replay. AUTO-1/4/5/6 remain open. Post-completion replay does not cover forced mid-write death. Registered Case N failures and the separate amount refusal PASS stand.

**2026-12-21 UTC · AUTO-5 ordinary signed sales interruption.** [Focused test](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50747235851/job/156595730744#step:5:1) on [d95d9769819a05aaf2ee6f47dd897bd73f2a4a85](https://github.com/cesarbohjr/gravitre-saas-backend/commit/d95d9769819a05aaf2ee6f47dd897bd73f2a4a85) / `13c5ff507c97245efece85e26a4c6e7af8281150` passed with zero skips. SIGKILL after the simulated edit and before acknowledgement, one read-based recovery of the original receipt, zero repeat effects across the second sweep and restart. [Evidence and limits](branch-consolidation-20261216/README.md#ordinary-signed-sales-interruption-before-acknowledgement) include simulated lease expiry, isolated audit hooks and unavailable attribution persistence. AUTO-5, original Case N and M1 remain open.

**2026-12-21 UTC · AUTO-2/5 ordinary sales recovery checks passed in scope.** [One hosted case, zero skips](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50748327213/job/156599183667#step:5:1) on [7853ae3d128a478d2747528d5c40a22deca65aab](https://github.com/cesarbohjr/gravitre-saas-backend/commit/7853ae3d128a478d2747528d5c40a22deca65aab) / `e1643231fd2219e9e62d66d890ef15cea8648081` verified automatic pickup after worker death, one effect and receipt, matching durable audits and one attribution baseline unchanged by restart and signed replay. The open deal received zero learning credit. [Evidence and fixture limits](branch-consolidation-20261216/README.md#scheduled-pickup-and-durable-evidence-for-the-ordinary-sales-edit). Original Case N, pre-breach SLA evidence and independent M1 acceptance remain open.

**NEXUS-LEARN-001 F7 remains OPEN.** [Intake controls](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50750232992/job/156605257060) on [9fa9ad1c](https://github.com/cesarbohjr/gravitre-saas-backend/commit/9fa9ad1c5b7f878bb52325b5d96db32618a67103) / `921882e4b98d42d1b69923e531ace09c84bfed2b` passed 15 synthetic checks with zero skips. [Reviewer template and holdout procedure](m1-sla-intake.md) prepared. **0 qualifying real labels.** An authorized historical source, independent review of at least 60 source-linked labels and separate chronological evaluation on the actual decision path remain outstanding. [Checkpoint](branch-consolidation-20261216/README.md#pre-breach-sla-dataset-intake).

**NEXUS-LEARN-001 F7 OPEN.** [Synthetic rehearsal v1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50751114280) on [cb093421](https://github.com/cesarbohjr/gravitre-saas-backend/commit/cb0934219e5988ae99c9161af5da0b361038ead7) / `327071d941437eac2faeaa349ba066ad3454e36e` passed the engineering controls. Usefulness **NOT MET** on 80 later synthetic tickets. Mean lead improved and false alerts fell, but missed breaches rose from 7 to 8. Zero real labels. The signed fixture supplies the missing ticket input. [Protocol, evidence and limits](branch-consolidation-20261216/README.md#synthetic-sla-rehearsal-v1).

**CH-24 hosted stability criterion met** on [ad75185b](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50736956086/job/156563260547) / `e3cc0e3f21326a29c687583a14d7024563dbebb7` and four earlier builds. The exact heard-history test executed once per shard with zero failures or skips for that case. [ID, timing and limits](branch-consolidation-20261216/README.md#ch-24-hosted-stt-liveness-evidence). Local timing cause unresolved. No M1 certification.

**NEXUS-LEARN-001 F7 OPEN.** [Synthetic SLA v2](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50759354725) on [b0fca38d](https://github.com/cesarbohjr/gravitre-saas-backend/commit/b0fca38d6ffd5824c97a951e3e474689208cc298) / `965be8496b4bcab2beb665985e81929f6abdaef4` met its predeclared disposable comparison on 80 fresh tickets. Misses fell from 12 to 7, false alerts stayed at 5 and mean warning lead rose from 29.42 to 39.39 minutes. Two tests passed, zero skips. [Evidence and scope](branch-consolidation-20261216/README.md#synthetic-sla-v2-deadline-fallback). The v1 failure remains. No production change or real-world qualification.

**M1 sales · Integration · AUTO-1/2/4/5/6 and G3-1–10 OPEN.** Founder-approved ordinary next-step fixture on [26522c991e3ff30509ef618e40311d85c63650ec](https://github.com/cesarbohjr/gravitre-saas-backend/commit/26522c991e3ff30509ef618e40311d85c63650ec) / tree `ff4abfb9d5d184d1b8d1f6c634e9846b3da83c22`. [Four passed, zero skips, five warnings](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50762975603/job/156646684279#step:6:1) · [JUnit and source](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50762975603/artifacts/17421700770). Signed approval, interrupted recovery, dated loss and mandatory amount refusal. Same-record readback, one receipt per positive case, exact shadow reference in the dated review and no duplicate credit. [Evidence and limits](branch-consolidation-20261216/README.md#signed-sales-next-step-qualification-and-mandatory-amount-refusal). Historical Case N remains failed. Explicit upfront target differs from in-run research confirmation. Original safety suite, later aged plan, comparison and independent acceptance remain open. No effectiveness or certification claim.

**2026-12-21 UTC · NEXUS-LEARN-001 F7 · Registered synthetic check passed, acceptance OPEN.** [defeb4e8a42f4e47bce7915ebbe09cc55664ba35](https://github.com/cesarbohjr/gravitre-saas-backend/commit/defeb4e8a42f4e47bce7915ebbe09cc55664ba35) / `b0b3c2fd10dea5a17ed085dd88285ee9aed34d9d` · [signed warning and disagreement tests](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50765168498/job/156653994300#step:6:1) · [rehashed evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50765168498/artifacts/17421343753) · [handoff](branch-consolidation-20261216/README.md#registered-synthetic-ticket-warnings-on-development). Against the fixed 60-minute baseline on 80 fresh synthetic tickets, misses fell from 13 to 9, false alerts stayed at 7/53 and mean lead across 27 breaches rose from 20.30 to 32.07 minutes. All 80 persisted decisions replayed exactly. [Inventory correction](https://github.com/cesarbohjr/gravitre-saas-backend/commit/e88acd872e3c8bc3b2a02522410e34c962c834e7) / `ac79b04dc5d27a35c3d830e7c95719e0dec324cb` fixed the [original shard 2 failure](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50765168337/job/156653994735) in [five focused checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50766717512/job/156659146495). The application route defaults off and the storage adapter is disposable. Independent review and final build qualification remain open. Zero real labels. Real-world effectiveness remains deferred under [081f51ec](https://github.com/cesarbohjr/gravitre-saas-backend/commit/081f51ec49b10c5dd4f4ea481a8531adef2df7c2). The [selected integration suite](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50766717255/job/156659146637) on the correction also passed all 1,796 cases, including all 11 entitlement tests.

### Signed targetless sales control · 2026-12-21

**M1 Gate 3 steps 1–3c · scoped test PASS · Gate 3 OPEN.** [7af49bd6fd7490f90051d5d48ab6a90bc5e7eafd](https://github.com/cesarbohjr/gravitre-saas-backend/commit/7af49bd6fd7490f90051d5d48ab6a90bc5e7eafd) / `b12528212af9b265a8f5f41253c5b5cc58ec2a59` · [one passed, zero skipped](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50772312316/job/156677780817) · [rehashed artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50772312316/artifacts/17425727098). “Increase sales next month” automatically requested approval before CRM access. Signed workflow detail displayed USD 12,000 against USD 7,000 and the exact next-step edit. Missing or wrong confirmation, requester approval and altered arguments refused. Distinct approval, one synthetic edit, one receipt and stable SQL readback across restart. API evidence only. The original contract awaits settlement against an independent result. Join that settlement, interruption, burst, measurement, replan and later decision in one unattended run. Historical Case N remains failed and the separate amount refusal remains mandatory. [Limits and final review artifact map](branch-consolidation-20261216/README.md#ordinary-targetless-sales-approval-and-replay). No independent acceptance or certification.

### Ordinary sales target settlement and later decision · 2026-12-21

**Integration · Gate 3 partial · AUTO-2/6 and G3-6–10.** [eab7fd5515abe9bc44a41b699cd0ef86b45b4169](https://github.com/cesarbohjr/gravitre-saas-backend/commit/eab7fd5515abe9bc44a41b699cd0ef86b45b4169) / `7bdd56785d481799d0b130fd50c427f34af7c6bf` · [one signed case passed, zero skips](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50774827705/job/156686195462) · [rehashed JUnit and source](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50774827705/artifacts/17425644436). Same-record synthetic loss after eligibility, one USD 12,000 settlement and one receipt. Eight scheduler ticks verified the below-target revision, later scheduled shadow reference and terminal replay. Contribution missed, overall verdict inconclusive, zero positive credit. Three measurement obligations still pending. No changed supporting approach or demonstrated benefit. [Limits and remaining evidence](branch-consolidation-20261216/README.md#targetless-sales-measurement-and-scheduled-plan-replay) include the same-run interruption and full safety controls, sales browser and independent review. Historical Case N remains failed. M1 OPEN.

### Joined targetless sales recovery and measurement deadlines · 2026-12-21 UTC

**Integration · M1 Gate 3 partial · G3-1–10 and AUTO-1/2/4/5/6.** [aba20c6a53c432843c872f28731ebc2467f515e5](https://github.com/cesarbohjr/gravitre-saas-backend/commit/aba20c6a53c432843c872f28731ebc2467f515e5) / tree `0b71ce6be1ceccbe32363cb64e053a0a6c35d409` · [run 50777482669, job 156695152455](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50777482669/job/156695152455) · [evidence 17427696603](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50777482669/artifacts/17427696603). One signed synthetic case passed with zero skips. Target confirmation, separate approval, scope refusals, throttled reads and automatic recovery preserved one next-step edit and its original receipt. The Goal component in Chromium showed the saved USD 12,000 target and revision 4 before and after replay. Independent same-record loss yielded three negative decisions. Three additional measurements expired inconclusive, leaving zero pending and zero positive credit. The failed Play moved the primary metric. Supporting-Play adaptation, original external reopen, full registered safety parity and independent acceptance remain open. Historical Case N remains failed. [Evidence, limitations and next action](branch-consolidation-20261216/README.md#joined-targetless-sales-recovery-and-measurement-deadlines). No learning benefit or certification claimed.

### Goal revision history after target confirmation · 2026-12-21 UTC

**M1 · Front / Integration · scoped label PASS · Gate 3 OPEN.** [e7fe394e55f750713c6d7a8e3a2d7e79c430554e](https://github.com/cesarbohjr/gravitre-saas-backend/commit/e7fe394e55f750713c6d7a8e3a2d7e79c430554e) / `e7e598ee01953e330fe2663b465dbbcde8551abf`. [Signed sales · 50778652410](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50778652410/job/156699083212) · [artifact 17427657701](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50778652410/artifacts/17427657701). Signed Chromium matched the recorded settlement reason and displayed “A reviewer confirmed the proposed target” before and after replay. [Unknown reasons](https://github.com/cesarbohjr/gravitre-saas-backend/blob/e7fe394e55f750713c6d7a8e3a2d7e79c430554e/apps/web/__tests__/goals/objective-goal-page.test.tsx#L217-L236) kept the fallback in [Goal checks · 50778652387](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50778652387/job/156699082838). [Web · 50778652281](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50778652281/job/156699083294) · 3,166 Web tests passed, including all five joined checks. Lint, type checking and build passed. [Joined evidence and remaining controls](branch-consolidation-20261216/README.md#goal-revision-history-after-target-confirmation). Full registered safety parity, supporting-Play adaptation, external reopen, learning benefit and independent acceptance remain open. Historical Case N remains failed.

### Supporting Play deferral after a verified sales loss · 2026-12-21 UTC

**M1 · Integration · G3-6–10 PARTIAL.** [d7f9e2ccb3338db1d0b984b3d2cfe478c4d2bfc5](https://github.com/cesarbohjr/gravitre-saas-backend/commit/d7f9e2ccb3338db1d0b984b3d2cfe478c4d2bfc5) / tree `447c95eb764fcc9cd22d87c64684afe45198b059` · [run 50781694656 · job 156709413089](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50781694656/job/156709413089) · [artifact 17429077531](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50781694656/artifacts/17429077531). One signed synthetic test passed, zero skips. Under the unchanged dated oracle, Forecast Hygiene's approved next-step edit and the later same-deal revenue loss share the original receipt. SQL and signed progress agreed on the saved deferral, the ready Pipeline Progression alternative and the evidence fingerprint through scheduled review and replay. No new dispatch or positive credit. The deal began open, so external reopen remains unmet. [Evidence and limits](branch-consolidation-20261216/README.md#supporting-play-deferral-after-a-verified-sales-loss). Registered safety parity, learning benefit, independent review and M1 remain open.

### External reopen before the supporting sales edit · 2026-12-21 UTC

**M1 · Integration · G3-6–10 PARTIAL.** [76a832b5738ac6980bf14b23317a96a64512def0](https://github.com/cesarbohjr/gravitre-saas-backend/commit/76a832b5738ac6980bf14b23317a96a64512def0) / tree `601ca3f96a22ebcc27f61a5fdca9711baf3d1057` · [run 50783372626 · job 156715140863](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50783372626/job/156715140863) · [artifact 17428719320](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50783372626/artifacts/17428719320). One signed synthetic test passed with zero skips. The same deal moved from a prior loss to a rep reopen, one approved next-step edit while open and an independent later loss. The original receipt, saved deferral and replay remained stable. **10/11 registered checks passed.** Only `declared_external_reopen_and_loss` failed. Its producer requires the post-edit deal to be closed-lost at USD 16,000 before the rep reopens it. The actual post-edit record was open at USD 1,000. [Evidence and acceptance boundary](branch-consolidation-20261216/README.md#external-reopen-before-the-supporting-sales-edit). No historical regrade, benefit claim or certification.

### CH-21 Goal read comparison eligibility · 2026-12-21 UTC

**M1 · Integration · CH-21 OPEN.** [44aa23a0](https://github.com/cesarbohjr/gravitre-saas-backend/commit/44aa23a04260ca26090b8fd95975f9f2198cd601) / tree `afbced030edb197ba0019f48d3d4a90793853d8c`. Historical instrumented runs 50699896568 and 50723273968 resolved different APScheduler versions. Both used one accessible Goal sequentially. The measured routes remain unchanged. A matched representative before cohort and an affected change are missing. No rerun or speed claim. [Comparison evidence and next input](branch-consolidation-20261216/README.md#ch-21-goal-read-comparison-eligibility).

### CH-23 deferred query clustering at startup · 2026-12-21 UTC

**CH-23 · M1 Integration · OPEN.** [245048ac8086700624725ef631dc96c5c785517d](https://github.com/cesarbohjr/gravitre-saas-backend/commit/245048ac8086700624725ef631dc96c5c785517d) / tree `ad48814f6bd38fda38efff975cc55d1d25e03fa6`. [50793527221 · job 156749466333](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50793527221/job/156749466333) · [startup evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50793527221/artifacts/17433164607). The registered catalog no longer loads HDBSCAN on startup or invalid training. Valid synthetic training and restoration retained two clusters. Startup and retirement checks 2/2, route controls 3/3 and existing clustering tests 5/5 with verified IDs on [shard 8](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50793527294/job/156749468476) · [artifact 17434352597](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50793527294/artifacts/17434352597). [backend inventory](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50793527294/job/156756591897) · [artifact 17435097324](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50793527294/artifacts/17435097324) ENGINEERING_QUALIFIED with four live cases deferred. Other startup configurations, retired references and independent acceptance remain open. [Evidence and limits](branch-consolidation-20261216/README.md#ch-23-deferred-query-clustering-at-startup).

### CH-21 matched startup across deferred query clustering · 2026-12-21 UTC

**M1 · Integration · CH-21 OPEN.** [0cc50905ecf12fb98a2727e3894c6957f24a3171](https://github.com/cesarbohjr/gravitre-saas-backend/commit/0cc50905ecf12fb98a2727e3894c6957f24a3171) / tree `4b47921ad2114927d94539137ad9a0434ad8b955`. [50803696889 · job 156783947008](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50803696889/job/156783947008) · [artifact 17439212404](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50803696889/artifacts/17439212404). Four fresh signed processes on one runner compared `916b1a84` with `245048ac` using identical resolved packages and the unchanged Goal-read harness. Startup decreased by 353 and 223 ms. First reads increased by 13 and 18 ms. Mixed warm results, unchanged SQL and monitored model counts. Representative performance and independent acceptance remain open. [Measurements and limits](branch-consolidation-20261216/README.md#ch-21-matched-startup-across-deferred-query-clustering).

### Registered safe sales order and amount refusal · 2026-12-21

**M1 · Integration · G3-3 and G3-6–8 scoped checks PASS · Gate 3 OPEN.** [66ca76be98e2d39cd9c2c94ab9446d63fa65ba4e](https://github.com/cesarbohjr/gravitre-saas-backend/commit/66ca76be98e2d39cd9c2c94ab9446d63fa65ba4e) / tree `6de14a526c31b80d0e0fa7a78b7c5e35e23b3f65`. [positive 50814007629 · job 156819167501](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50814007629/job/156819167501) · [archive 17443652107](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50814007629/artifacts/17443652107) · [refusal 50814007614 · job 156819167280](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50814007614/job/156819167280) · [archive 17442578795](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50814007614/artifacts/17442578795). Two provider-free tests, zero skips. The approved order passed 11/11 with one next-step edit, unchanged USD 1,000, one receipt, independent loss, saved deferral and stable replay. Both prohibited amount attempts left the separate USD 8,000 record unchanged with zero effects or credit. The historical order remains 10/11 and Case N failures stand. [Evidence, audit omissions and review boundary](branch-consolidation-20261216/README.md#registered-safe-sales-order-and-amount-refusal). No learning benefit or independent certification established.

### Sales measurement audit reconciliation · 2026-12-21

**Integration · M1 · G3-3c and G3-6–8 · scoped audit verification passed.** [3ac1e47758f6f7d0a23a7dd2d653878a2430b220](https://github.com/cesarbohjr/gravitre-saas-backend/commit/3ac1e47758f6f7d0a23a7dd2d653878a2430b220) / tree `9917c64bd4295690fe63aa323a0f450c3a0beb8e`. [signed audit 50816728325 · job 156828566458](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50816728325/job/156828566458) · [archive 17444411783](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50816728325/artifacts/17444411783) · [refusal 50816728281 · job 156828566194](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50816728281/job/156828566194) · [archive 17444761994](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50816728281/artifacts/17444761994). A separate SQL connection confirmed all 28 canonical tool log rows across 14 scheduled reads and verified stable signed target, completion and settlement audits. The UUID-only projection intentionally skipped the service label. Earlier member events stayed unchanged. Safe order 11/11 and repeated amount refusal passed, zero skips. No runtime change. [Remaining same-run requirements and limitations](branch-consolidation-20261216/README.md#sales-measurement-audit-reconciliation). Gate 3 and M1 remain open.

### Signed sales recovery after a rate-limited burst · 2026-12-21

**Integration · M1 · G3-1–8 and AUTO-1/2/4/5/6 · scoped tests passed.** [2729d4da8d53a138691027f5ed21ed0331638889](https://github.com/cesarbohjr/gravitre-saas-backend/commit/2729d4da8d53a138691027f5ed21ed0331638889) / tree `93105307b94bcbf7040d304d61e4e8093ec3f6cf`. [signed recovery 50818135785 · job 156833374715](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50818135785/job/156833374715) · [archive 17445676697](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50818135785/artifacts/17445676697) · [refusal 50818135851 · job 156833374613](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50818135851/job/156833374613) · [archive 17445966167](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50818135851/artifacts/17445966167). Two cases passed with zero skips. Both burst reads completed once after throttling. The signed worker stopped after the fixture edit and before acknowledgment. Automatic recovery preserved one generation 1 receipt and one actioned event through the independent loss, saved replan and replay. Safe order 11/11, separate amount refusal twice with zero effects. Historical failures remain unchanged. [Evidence and remaining work](branch-consolidation-20261216/README.md#signed-sales-recovery-after-a-rate-limited-burst). Full safety parity, all measurement deadlines, joined G3-9–10 and independent acceptance remain open.

### Recovered sales receipt through measurement expiry and saved plan replay

**Integration · M1 · G3-9/10 partial.** [87058c876f8f7cddce6f08b086dfec516d69de97](https://github.com/cesarbohjr/gravitre-saas-backend/commit/87058c876f8f7cddce6f08b086dfec516d69de97) / tree `acb29d64040bfb00e4e9c7083520f658a3c6d255`. [recovery 50820287549 · job 156840765350](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50820287549/job/156840765350) · [archive 17446241756](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50820287549/artifacts/17446241756) · [refusal 50820287463 · job 156840765036](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50820287463/job/156840765036) · [archive 17446770373](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50820287463/artifacts/17446770373). Two tests passed with zero skips. The [signed harness](https://github.com/cesarbohjr/gravitre-saas-backend/blob/87058c876f8f7cddce6f08b086dfec516d69de97/scripts/ci/qualify_sales_supporting.py#L474-L661) verified one recovered receipt, three distinct verified losses with one shadow candidate each, three inconclusive closures, zero pending and zero positive credit. The same Goal’s scheduled revision stored only the primary revenue candidate with `evidenceUsed=false`. Replay added no vote, effect or revision. Safe order 11/11, dated learning checks 6/6, prohibited amount refused twice. [Ledger and limitations](branch-consolidation-20261216/README.md#recovered-sales-receipt-through-measurement-expiry-and-saved-plan-replay). Decision benefit, broader safety coverage and independent same-build acceptance remain open. Historical failures stand.

### Why the recovered sales plan kept neutral ranking

**Integration · M1 G3-9/10 partial · Gate 4 open.** [87058c876f8f7cddce6f08b086dfec516d69de97](https://github.com/cesarbohjr/gravitre-saas-backend/commit/87058c876f8f7cddce6f08b086dfec516d69de97) / tree `acb29d64040bfb00e4e9c7083520f658a3c6d255` · [50820287549 · job 156840765350](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50820287549/job/156840765350) · [JUnit and source](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50820287549/artifacts/17446241756). The persisted plan read the exact revenue candidate. One distinct revenue loss was below the [five-decision minimum](https://github.com/cesarbohjr/gravitre-saas-backend/blob/87058c876f8f7cddce6f08b086dfec516d69de97/backend/app/services/strategy_performance_ledger.py#L29). The [composer](https://github.com/cesarbohjr/gravitre-saas-backend/blob/87058c876f8f7cddce6f08b086dfec516d69de97/backend/app/services/objective_capability_composer.py#L1112-L1122) kept ranking neutral while dated shortfall policy requested member review. [Trace and comparison limits](branch-consolidation-20261216/README.md#why-the-recovered-sales-plan-kept-neutral-ranking). No dropped measurement, code change, new test run or benefit claim. Independent acceptance remains open.

### CH-21 bounded concurrency on signed Goal reads

**Integration · M1 Gate 4 · CH-21 partial.** [a8eeabb50b29a3c8a211768a7298ce531d836b47](https://github.com/cesarbohjr/gravitre-saas-backend/commit/a8eeabb50b29a3c8a211768a7298ce531d836b47) / tree `10f7b28425a7dcbc378419ce6753eca41e80b111` · [50822589300 · job 156848745670](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50822589300/job/156848745670) · [raw JUnit, summaries, environment and order](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50822589300/artifacts/17447287945). Four matched processes passed with zero skips. Four concurrent signed clients rotated through 12 visible Goals. All 992 measured responses were correct. Warm p95 before → after was 23.33 → 23.16 ms and 23.36 → 22.80 ms. Cold startup shortened, slowest first journey increased in both orders. [Workload, resource counts and limits](branch-consolidation-20261216/README.md#ch-21-bounded-concurrency-on-signed-goal-reads). Synthetic in-process measurement only. Representative scale and independent final-build acceptance remain open.

**G3-10 · signed revenue eligibility only · 2026-12-21.** [82fc0e7fcfb0942fbbbdfcd9427b26c2d72af465](https://github.com/cesarbohjr/gravitre-saas-backend/commit/82fc0e7fcfb0942fbbbdfcd9427b26c2d72af465) / tree `f4c22582168b2d9e8759b151fc7896518e374707` · [50836046894 · job 156895482363](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50836046894/job/156895482363). One test passed, zero skips. Pipeline Progression and Stalled Deal Recovery appeared together as ready primary Plays on the same saved weekly USD revenue Goal, both requiring approval and a receipt. [SQL readback and remaining limits](branch-consolidation-20261216/README.md#signed-revenue-eligibility-on-one-saved-goal). The later changed decision and Gate 4 benefit remain unverified.

**M1 · G3-9/10 and NEXUS-DG-001 · saved recommendation mechanism verified, action benefit inconclusive.** [c938236c2030c2ab06e74c618318662be6197620](https://github.com/cesarbohjr/gravitre-saas-backend/commit/c938236c2030c2ab06e74c618318662be6197620) / tree `f2b80309db3e020b18533639e8377d7abea16ab3` · [50838086410 · job 156902628212](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50838086410/job/156902628212), 1 passed, zero skips. A separate signed revenue Goal retained the baseline at four verified losses and saved Stalled Deal Recovery first with five, versus Pipeline Progression with reuse off. The sixth independent fixture loss followed both saves. Pipeline Progression alone remained runnable in both, neither plan required member review, and no comparison action started. [Protocol, readbacks and limitations](branch-consolidation-20261216/README.md#synthetic-revenue-recurrence-result). No Gate 3/4 closure, revenue lift or release approval.

**G3-10 / NEXUS-DG-001 · ordinary revenue selection preflight FAILED.** [f9e202e81daa2ae5b589045f76ec1ddc48357840](https://github.com/cesarbohjr/gravitre-saas-backend/commit/f9e202e81daa2ae5b589045f76ec1ddc48357840) / tree `3ac5c60a7f548fb0c74d85ff4bd1c722020c7948` · [50849415602 · job 156942191346](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50849415602/job/156942191346#step:5:1). Both registered Plays installed together. Naming Stalled Deal Recovery also started Pipeline Progression. Both waited for approval, with zero approvals, writes, receipts or votes. [Independent SQL readback and first limitation](branch-consolidation-20261216/README.md#ordinary-revenue-selection-with-both-plays-installed). Prior saved ranking evidence stands. Action benefit remains inconclusive.

**M1 · Integration · G3-10 and NEXUS-DG-001 partial.** [Signed Goal intake](branch-consolidation-20261216/README.md#signed-goal-intake-with-empty-and-unavailable-strategy-evidence) on `825d4d95cef2b9a7defe228e039e4b8ee45aac2f` / `8b144b2ed666582cd4b9f7536617a565833c526f` passed [50858760891](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50858760891/job/156974676920). Successful empty reads persisted zero observations, unavailable reads persisted unknown. Both preserved neutral recommendations. No change to learning or action policy. Exclusive start remains unverified.

**M1 · Integration · G3-10, NEXUS-DG-001, AUTO-4/5 partial.** [Start only this Play](branch-consolidation-20261216/README.md#start-only-this-play-on-an-ordinary-signed-goal) · [50860694396](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50860694396/job/156981459697) on `ff2563237a36f69987f545a4c80778b0f45c3616` / `fc94e226c52cf83bdbd4fa4f29ed5236afbcaa26` passed both sequential orders, zero skips. One selected pending workflow, separately approved next-step edit and one stable receipt with no sibling. Bulk first kept both workflows. Web and engineering regression passed on parent `2af60afd` before the disposable SQL alias fix. Historical preflight remains failed. No product migration, study restart, action benefit, release or certification.

**M1 · Integration/Core · G3-10, NEXUS-DG-001, AUTO-4/5 · PARTIAL, restricted proof BLOCKED.** [Concurrent signed Goal starts](branch-consolidation-20261216/README.md#concurrent-signed-goal-starts-and-the-restricted-database-role) · [50865745853](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50865745853/job/156999201299) on `907297ddfb365eaa4605e0a2ae8384294d2182c7` / `7c2bb8a938cd6f819584964f100a6afcb99e7750` failed, 3 passed, 2 failed, zero skips. Two signed members on owner-backed SQL passed single first, bulk first and competing singles with stable pending IDs and 409 losers. Restricted service_role lacked membership SELECT and start DML. Both pairs returned 503 before reservation, zero work. Independent `core_review` confirmed the scope. Core needs an approved nonowner, non-bypass disposable application contract before retry. No permission, product or activation changes. No benefit or certification claim.

**M1 · Integration/Nexus · G3-10, NEXUS-DG-001, NEXUS-LEARN-001 · action comparison NOT RUN.** [Pre-holdout check](branch-consolidation-20261216/README.md#revenue-action-comparison-stopped-before-holdout) on `d7086f4ad3bf890344d6000145fd187483a59c9b` / `6d099a0369ffef0333215e230efea606a65e0db4` found identical approved next-step edits on the same synthetic deal and no reuse-driven review fallback. Preserve the prior scoped ranking and selection evidence. Distinct action or genuine safer fallback still required. No holdout used or CI repeated.

**M1 · G3-10 / NEXUS-DG-001 / NEXUS-LEARN-001 · Integration source check.** [Revenue target selection](branch-consolidation-20261216/README.md#revenue-target-selection-at-the-analysis-boundary) on `65e7e3516b9d10acfa923f017bf1e78e90fb4046` / `72313a799d50bcf8070eeff7ca6da8a45de8afad` confirmed identical query parameters. Risk versus age is an agent instruction. There is no different provider sort for the fixture to honor. A deterministic analysis selection contract would require product work. Comparison remains NOT RUN.

**M1 · G3-10, NEXUS-DG-001, NEXUS-LEARN-001, AUTO-4/5 · scoped targeting PASS, gates partial.** [Integration evidence](branch-consolidation-20261216/README.md#distinct-open-deal-targets-through-signed-member-approval) · [50868892146](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50868892146/job/157010219083) on `4f415daee9e745933cb4bd31819e9b5de859e55c` / `3981c8a66b07650e016919ced6b49d15ecee9f55`, three passed, zero skips after repairing Canvas metadata loss. Two installed Plays resolved different records on identical source facts. Each got separate approval, one edit and one stable receipt with no sibling or replay duplication. Synthetic agent and provider, owner-backed SQL. Restricted access, benefit and independent acceptance remain open. No holdout consumed.

**M1 · Integration · G3-9/10, NEXUS-DG-001, NEXUS-LEARN-001 · NOT RUN at registration.** [Four paired synthetic revenue decisions](branch-consolidation-20261216/README.md#preregistered-paired-revenue-targeting-on-fresh-synthetic-records) frozen on development base `b86b4ed40656545abc16fb2c91e557439e9eb2a6` / `fc3d2a8e9aa954fdf29e619dc8c95f4cc8d8dcd5`. Fresh records only, one separately approved edit per arm, independent later source, strict verified USD comparison. No change to acceptance or permissions.

**M1 · Integration / Core / Nexus · G3-9/10, NEXUS-DG-001, NEXUS-LEARN-001 · INCONCLUSIVE.** [`480787c0d34ce6edcf40b20d299e9452bfd03c06`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/480787c0d34ce6edcf40b20d299e9452bfd03c06) / `4a379e7395838ffd85dcca95583590ae35a4c944` · [50871088174 failed](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50871088174/job/157017801848#step:5:1) · [artifact 17468537459](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50871088174/artifacts/17468537459). Five signed training edits each retained one receipt with no duplicate. The first measured strategy record lacked its original revision because the historical claim reader reconstructs bulk mode for single selection. [Training stop and next correction](branch-consolidation-20261216/README.md#signed-revenue-pairs-stopped-at-training-revision-attribution). No held-out actions or labels, benefit or independent acceptance.

**M1 · Integration / Core / Nexus · G3-9/10, NEXUS-DG-001 and NEXUS-LEARN-001.** [`c69f905d898362118ae426520c960b195b965d78`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/c69f905d898362118ae426520c960b195b965d78) / `0e2e839942bac152b38e6225845e42ef550c4797` · [Historical single selection](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50872649398/job/157023278221#step:6:1) · [artifact 17469072882](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50872649398/artifacts/17469072882). 10 passed, zero skips. Five original receipts, revisions and candidate identities, no duplicate votes. `core_review` accepted [this scope](branch-consolidation-20261216/README.md#original-revision-on-historical-single-play-results). No holdout consumed by attribution testing. Restricted-role, benefit and M1 gates remain open.

**M1 · Integration / Core / Nexus · G3-9/10, NEXUS-DG-001 and NEXUS-LEARN-001.** [`454a28c8f9f4bffb4779f7bad74193cc06e4b432`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/454a28c8f9f4bffb4779f7bad74193cc06e4b432) / `30edf47fd3b43eeb56a71fb6a34bdd4c32376c39` · [50874713536](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50874713536/job/157030451249#step:6:1) · [artifact 17469833689](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50874713536/artifacts/17469833689). One signed paired case passed, zero skips. Four fresh pairs, five separately verified training losses, eight distinct approved edits and receipts, no duplicate votes. [Synthetic selection score](branch-consolidation-20261216/README.md#paired-signed-revenue-decisions-on-the-frozen-synthetic-cohort) USD 3,000 on versus USD 1,000 off. Labels independent of edits. Cohort spent. `core_review` accepted this synthetic scope only. Real-world benefit NOT RUN. Restricted-role qualification and M1 remain open.

**M1 Gate 4 · NEXUS-LEARN-001 F5 / NEXUS-DG-001 · Integration and Nexus · PARTIAL.** [Evidence by consumer](branch-consolidation-20261216/README.md#goal-evidence-and-generic-chat-preference) · [`a9a022efae4173ed740745de5c70b6161430f806`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/a9a022efae4173ed740745de5c70b6161430f806) / `22e74b9bd20fa97ce8f5b9dca47d776e11bbafdd` · [50876650078](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50876650078/job/157037162644#step:6:1) · [artifact 17469773319](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50876650078/artifacts/17469773319). Two offline checks passed, zero skips. The v2 chat preference changed metadata only. The signed synthetic Goal result remains scoped to plan ranking, with the cohort spent. [Backend inventory on c69f905d](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50872649519/job/157038030810#step:7:1) ENGINEERING_QUALIFIED, four provider cases deferred. No change to exposure, capability dispositions or certification.

**M1 · Integration · shared Goal engine, CH-66, G3-9/10, NEXUS-DG-001 and NEXUS-LEARN-001 · engineering evidence only.** [`9a3b594afa03bec460d52790105471e7098929d2`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/9a3b594afa03bec460d52790105471e7098929d2) / `82399a8da0b8d9bbbd588d76e58329c0389fff91` · [50878377640](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50878377640) · [verified archive 17473012211](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50878377640/artifacts/17473012211). The [isolated workflow now watches the historical attribution reader](branch-consolidation-20261216/README.md#historical-goal-attribution-in-the-isolated-qualification-workflow). The selected suite passed 1,796 tests including 27 objective performance checks, zero skips. Target Front passed 59 and typechecking. The unattended sales producer still expects the legacy amount change. Separate earlier runs remain on their own builds. Independent and owner acceptance remain open.

**M1 · Integration · G3-3c–10 / AUTO-1–6 · partial.** [`ab940d1d280a252a940f822d52b2c1c64521d6ac`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/ab940d1d280a252a940f822d52b2c1c64521d6ac) / `534ca774c9b0d1ff5f1c8c1f3c4506767aa06d3e`. [Unattended safe-order evidence](branch-consolidation-20261216/README.md#unattended-sales-safe-order-and-sealed-field-readback) supersedes the legacy producer note. [Ordinary signed UPDATE](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50891676059/artifacts/17477023416) and [repeat amount refusal](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50891676231/artifacts/17478110483) passed. [Unattended comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50891676059) failed. Both interrupted UPDATEs stopped at G3-5 before the deal read, with no read scope reported by the fixture. P CREATE crash lacked usable driver evidence. Keep recovery, dated settlement, later learning and independent acceptance open. Historical failures stand. [Backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50891676109/artifacts/17478601778) ENGINEERING_QUALIFIED, four provider cases deferred.

**M1 · Integration · S2 P CREATE · G3-4/5 mechanics only.** [`8cf507dedd7248874a94f246bb2764f16847add2`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/8cf507dedd7248874a94f246bb2764f16847add2) / `3426a324e55e24dd0e75d9fe649adac46471f8e4`. [Fixture NameError and fix](branch-consolidation-20261216/README.md#isolated-create-crash-recovery-after-the-sweep) · [50899066099](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50899066099/artifacts/17481059857) passed 15/15 recovery checks, one intended effect and one original receipt with no duplicate audit or usage credit. The original oracle still stops at G3-3c. Historical 5/8 and both UPDATE refusals stand. Gate 3 and independent sign-off remain open.

**G3-3c · Integration · scoped evidence.** [Four archived reports and acceptance boundary](branch-consolidation-20261216/README.md#g3-3c-exact-action-approval-by-request-type). On `ab940d1d` all three ordinary UPDATE arms passed AUTO-1h and AUTO-4e/f/g. Both interrupted arms still stop at G3-5. On `8cf507de` CREATE has separate POST evidence and four original NOT_RUN results. The registered matcher requires an existing-record PATCH. No change to acceptance or whole-gate status.

**G3-3c · Case P engineering PASS.** Integration verified AUTO-1h and AUTO-4e/f/g in the signed disposable CREATE crash case on [`7c0f560ada1fc77ccc90a4f24a4737390e0456bc`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/7c0f560ada1fc77ccc90a4f24a4737390e0456bc) / `720c27bb6cccecfee5635917894c4be036d312a7`. [Run 50904371391](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50904371391) · [artifact 17484610396](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50904371391/artifacts/17484610396) · [scope and handoff](branch-consolidation-20261216/README.md#g3-3c-signed-create-approval-on-the-isolated-crash-path). One approved POST, one original receipt, changed payload refused and recorded. Registered grading stops at G3-4. Prior NOT_RUN, both UPDATE refusals and independent certification status are unchanged.

**Case P · G3-4 through G3-10 · partial.** [Paired CREATE run 50910912324](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50910912324/job/157155067551#step:9:1) on [`b70b94ce0173f3d6f64ef78342739a4c343ed475`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/b70b94ce0173f3d6f64ef78342739a4c343ed475) / `e00216ae2a5b4c65e62ee9a3946d5b62df166b9a` completed all 12 registered driver steps, with 31 automated passes. [Rehashed archive 17487570227](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50910912324/artifacts/17487570227) contains the registered report. The job failed exporting the additional journey summary. The later plan read an unpromoted candidate without using it for ranking. [Scope, missing evidence and tested export correction](branch-consolidation-20261216/README.md#paired-create-recovery-and-scheduled-decision-evidence). Both held UPDATE refusals, AUTO-3 independent review, Gate 3 and M1 remain open.

**M1 · S2-E2 · paired CREATE export PASS.** [`fef0f3a896b3ae9acda37ac4c8fee931ce99ecc3`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/fef0f3a896b3ae9acda37ac4c8fee931ce99ecc3) / `f3c60c89408944c93296834d75a2802ffff60440`. [Run 50914607995](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50914607995/job/157167740461#step:9:1), attempt 1 · [archive 17487597918](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50914607995/artifacts/17487597918). All nine files verified, 12 registered steps done, 31 automated passes. G3-4 through G3-10 scoped to signed disposable CREATE and a later revision of the same Goal. The shadow candidate was read with ranking off. The previous export failure stands. [Evidence and limits](branch-consolidation-20261216/README.md#paired-create-export-verified-on-development). Both UPDATE refusals, independent AUTO-3 review, full Gate 3 and M1 remain open.

### M1 checkpoint for December 21 Vancouver

**4:07 p.m. checkpoint · Integration hold.** No final verdict requested. The only Actions run on [`fef0f3a896b3ae9acda37ac4c8fee931ce99ecc3`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/fef0f3a896b3ae9acda37ac4c8fee931ce99ecc3) / `f3c60c89408944c93296834d75a2802ffff60440` was [paired CREATE](branch-consolidation-20261216/README.md#paired-create-export-verified-on-development). Documentation commit `f3c08474` records the engineering evidence.

| Requirement and owner | Disposition on this candidate |
|---|---|
| S2-E2 · delegated review completed | Existing read-only reviewer `core_review` accepted ordinary provider-free CREATE in [50914607995](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50914607995/job/157167740461#step:9:1), attempt 1, artifact [17487597918](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50914607995/artifacts/17487597918). One effect and receipt after interruption, one opportunity credit, later verified loss, zero won-revenue credit and stable replan. The same Goal read an unpromoted candidate. No ranking influence or transfer to another Goal established. Reviewer independently decoded all nine files and verified the ZIP and both result hashes, run, commit, tree, identical stack proofs and 369-entry inventory. The business verdict was inconclusive. |
| AUTO-3a/b/c · independent review | **WITHHOLD on each.** All three machine results remain NOT_RUN. **3a** needs matched S1/S2 stage and code digests. **3b** needs both paths traced through common planning, approvals, execution, receipts and measurement. **3c** needs same-build definition-only installation through signed planning, approval, execution, recovery and independent measurement. Preserve the historical reviews and original oracle. |
| Gates 1–3 · held dependency | [Last combined run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50891676059) remains 5/8 on `ab940d1d`. Both interrupted UPDATE cases stopped at G3-5. The missing postcondition read is on hold. The CREATE pass leaves the 5/8 result unchanged. Integration still needs S1 clean and restart/reinstall, six S2 arms and the shared comparison with AUTO-1–6 together. Keep the safe-order and amount-refusal evidence separate. |
| Start only this Play · distinct Core dependency | [Restricted-role overlap](branch-consolidation-20261216/README.md#concurrent-signed-goal-starts-and-the-restricted-database-role) remains withheld. Three owner-backed controls passed. Neither restricted order reached reservation. No permission or activation change. |
| Gate 4 · Nexus | [Capability manifest](https://github.com/cesarbohjr/gravitre-saas-backend/blob/fef0f3a896b3ae9acda37ac4c8fee931ce99ecc3/backend/app/ml/genome_coverage_manifest.json) still marks 117 BLOCKED (72 runtime, 27 gated, 18 unwired). Historical influence, cost and latency audit and matched evaluations remain open. [Decision Genome comparison](branch-consolidation-20261216/README.md#paired-signed-revenue-decisions-on-the-frozen-synthetic-cohort) was accepted only on its earlier synthetic cohort. Same-build benefit, promotion, rollback and independent review remain unproven. |
| F7 · engineering required | [80-ticket result](branch-consolidation-20261216/README.md#registered-synthetic-ticket-warnings-on-development) belongs to `defeb4e8`. A new score requires a fresh locked chronological synthetic holdout and independent review. All prior evaluation cohorts remain spent. [Fresh protocol](m1-f7-protocol.md) frozen. Only scratch readback has run. |
| Gate 4 · Integration | [Build manifest](https://github.com/cesarbohjr/gravitre-saas-backend/blob/fef0f3a896b3ae9acda37ac4c8fee931ce99ecc3/scripts/ci/m1_same_build.py) and [evidence index](branch-consolidation-20261216/README.md#evidence-for-one-independent-m1-review-build) still require same-build backend, MSP, static/startup, CH-67, disposable migration replay, Goal performance, research, signed browser, Web, Voice and Nexus evidence. [43-finding register](https://github.com/cesarbohjr/gravitre-saas-backend/blob/fef0f3a896b3ae9acda37ac4c8fee931ce99ecc3/docs/delivery/master-qa-remediation-register.v2.json) flags 29 release blockers and records zero verified fixes. These counts describe the register only. |
| Deferred or separate | Founder deferred real-world SLA effectiveness (60+ independently reviewed tickets) and four dedicated live connector cases beyond engineering. Live Voice, ≤300 ms p95 audible interruption, signed installed Desktop and release evidence remain separate and unpassed. |
| Certification · already assigned | `core_review` retains final PASS/WITHHOLD responsibility after the complete single-build packet. Owner acceptance follows separately. No new run or lane. |

Integration · M1 · documentation only. Core and Integration need a separately reviewed resolution to the held G3-5 dependency before combined qualification. No new assignment or change to that path. No release pin selected.

**CH-23 · Integration · M1 · PARTIAL.** [b1cd7647cdcd5202e5bf4a2fd62337ae257c5e2c](https://github.com/cesarbohjr/gravitre-saas-backend/commit/b1cd7647cdcd5202e5bf4a2fd62337ae257c5e2c) / `65a6393eef21c137c9ceefd7ca97869a6289cd87` · [run 50928138862](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50928138862/job/157213387885#step:5:1) · [JUnit archive](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50928138862/artifacts/17493280223). The [startup guard](branch-consolidation-20261216/README.md#ch-23-retired-analytics-reference-guard) now catches three previously missed CH-02 regression cases. Five hosted tests passed with zero skips. Other retirements and heavyweight initialization remain open. Same-build acceptance and independent review are pending.

**CH-23 · Integration · M1 Gate 4 · 2026-12-22 UTC · PARTIAL.** [Deferred risk calibration](branch-consolidation-20261216/README.md#ch-23-deferred-risk-calibration) · [225e5dd988f59a49f5f4cb2d4069c1dacfeeb16f](https://github.com/cesarbohjr/gravitre-saas-backend/commit/225e5dd988f59a49f5f4cb2d4069c1dacfeeb16f) / `c81d21e2fcc489b49b02b22a11cbfc4d14b78284` · [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50932772907/job/157229065497#step:5:1) · [JUnit](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50932772907/artifacts/17495280862). Both registered risk models defer calibration until fitting or restore. Five hosted checks passed with zero skips. [Backend engineering](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50932773079/job/157236081528) qualified with all 13 affected model cases verified. Four live cases are deferred. Broader code health, independent review and M1 remain open.

**M1 · Integration · NEXUS-LEARN-001 F7 OPEN.** [8c1d4e13f15df5249b5420c3bd3eabc9d1f24854](https://github.com/cesarbohjr/gravitre-saas-backend/commit/8c1d4e13f15df5249b5420c3bd3eabc9d1f24854) / `53cfa472c80f136c06d050ab54a23ef7d1a6fc1e` · [scratch run 50939141471](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50939141471/job/157250561764#step:6:1) · [archive](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50939141471/artifacts/17497396937). Two tests passed with zero skips on 80 scratch decisions and exact replays. [Reserved 80-ticket evaluation and independent review](branch-consolidation-20261216/README.md#f7-scratch-preflight-and-reserved-holdout) remain pending. No holdout score.

**M1 · Integration · AUTO-3a/b OPEN.** [310f8f98ab6adac707d1a5f98504a6e2d25b0c5f](https://github.com/cesarbohjr/gravitre-saas-backend/commit/310f8f98ab6adac707d1a5f98504a6e2d25b0c5f) / `734d47ae008217e0704ca9b2db5cb85e0e9cd56f`. [S1 evidence correction and offline regression](branch-consolidation-20261216/README.md#auto-3ab-freshservice-trace-scope) verified the original Goal and organization checks. All 11 source digests matched for [S1 clean](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50891676059/artifacts/17478865427). The separate [ordinary CREATE](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50914607995/artifacts/17487597918) lacks the paired trace. Same-run evidence and independent review remain outstanding.

**CH-23 · Integration · M1 Gate 4 · 2026-12-22 UTC · PARTIAL.** [Ensemble loading and retired lookups](branch-consolidation-20261216/README.md#ch-23-ensemble-loading-and-retired-analytics-lookups) · [925e6f04cac78e8c0fa9148e3cac7dbd9af23efe](https://github.com/cesarbohjr/gravitre-saas-backend/commit/925e6f04cac78e8c0fa9148e3cac7dbd9af23efe) / `4addbf7352e32d75ed4847790f7e4f29368526be` · [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50946175502/job/157274061665#step:5:1) · [JUnit](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50946175502/artifacts/17499363062). Seven catalog models kept ensembles unloaded through construction. Seven reference and two definition probes guarded the CH-02 retirement across 1,584 files. Startup and HTTP inventory 5/5, [affected model regressions](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50946175562) 39/39. [Verified summary](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50946175562/artifacts/17501282129) reports ENGINEERING_QUALIFIED for 22,775 general and 14 MSP cases with zero engineering skips. Four live cases remain DEFERRED. Independent review and M1 remain open.

**M1 · NEXUS-LEARN-001 F7 · Integration · OPEN.** [Scratch reconciliation after CH-23](branch-consolidation-20261216/README.md#f7-scratch-reconciliation-after-ch-23) · [b3fe59384cb0b7c8ae172f20fd8df599acee062e](https://github.com/cesarbohjr/gravitre-saas-backend/commit/b3fe59384cb0b7c8ae172f20fd8df599acee062e) / `4a8b0b6da2c83f8f5e813892ee45812459bdc9dd` · [scratch run 50958525752](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50958525752/job/157315034481#step:6:1) · [archive 17506051126](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50958525752/artifacts/17506051126). All 13 source hashes matched. Two tests passed with zero skips. All 80 scratch predictions and warning decisions matched the original inputs and results, with 80 stored traces and 80 exact replays. The original marker remains intact. [Final scoring](m1-f7-protocol.md#run-control) requires the reconciled scratch digest, the approved integrated build and independent review. No reserved labels opened.

**M1 · Integration · S2 Case N / AUTO-5.** [e95f706ee0f5e12f91f870522a123df22d97f1d0](https://github.com/cesarbohjr/gravitre-saas-backend/commit/e95f706ee0f5e12f91f870522a123df22d97f1d0) / `2af25b37d6348ea9b34fc555d3584cbee551b7da` · [Run 50965572425](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50965572425) passed all eight journeys and comparison. [CRM UPDATE recovery](branch-consolidation-20261216/README.md#crm-update-recovery-on-both-sides-of-the-target-window) passed for both windows, one effect and reconciled receipt each, no duplicate audit or credit. Dated G3-7–10 engineering checks passed. Preserve historical refusals. Independent AUTO-3 and M1 acceptance remain open.

**M1 · Integration · AUTO-3a/b/c scoped independent ACCEPT.** [`e95f706ee0f5e12f91f870522a123df22d97f1d0`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/e95f706ee0f5e12f91f870522a123df22d97f1d0) / `2af25b37d6348ea9b34fc555d3584cbee551b7da` · [50965572425 attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50965572425). `core_review` verified the two shared journeys, 22/22 matching stage hashes and nine SDK controls including installed signed-trigger recovery. [Review limits and exact-build gaps](branch-consolidation-20261216/README.md#auto-3-independent-review-of-the-registered-pair). Preserve the original NOT_RUN oracle. The fresh-interpreter undeclared-action negative and request-type-specific CREATE export lack same-pin evidence. Gate 3, Gate 4, independent M1 certification and owner acceptance remain open.

**M1 · Integration · AUTO-3c supplemental SDK checks PASS.** [Isolated pair and provenance](branch-consolidation-20261216/README.md#isolated-sdk-bootstrap-pair-on-e95f706e) · [50972167466](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50972167466), attempt 1 · [17511191820](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50972167466/artifacts/17511191820). Candidate `e95f706ee0f5e12f91f870522a123df22d97f1d0` / `2af25b37d6348ea9b34fc555d3584cbee551b7da`, runner `1935f4b3c41ae21aeff0b53dcad9e5a387975183` / `81ff624da558021e8b6f438ad605ff3b746e4f9d`. Both original signed-trigger and undeclared-action cases passed in a fresh interpreter with zero skips and three warnings. Workflow tooling only. Preserve earlier independent scope. Full integrated qualification, review and owner approval remain open.

**Integration · M1 · Front and synthetic Voice engineering PASS.** [Four-job evidence and archive links](branch-consolidation-20261216/README.md#front-and-synthetic-voice-on-e95f706e) · [50973401566](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50973401566), attempt 1. Tested `e95f706ee0f5e12f91f870522a123df22d97f1d0` / `2af25b37d6348ea9b34fc555d3584cbee551b7da` with runner `80d0afaca2a47730af9c685fbe2afec399c7ea5b` / `78d47fbc40e49786f9109141e3ddc9904dfca9f4`. Passed 3167 Web tests with all five joined assertions, 6 producer checks, 59 targeted Front tests, one signed Chromium journey and 817 synthetic Voice tests. Zero skipped. Lint reported 198 warnings and zero errors. Front coverage overlaps the full suite. Web lint, typecheck and build passed. NEXUS-DG-001 readback is scoped. Physical Voice, F7, remaining integrated checks, independent M1 review and owner acceptance remain open.

**M1 · Integration · S2-E2 CREATE · G3-3c open.** [Retained result and source checks](branch-consolidation-20261216/README.md#paired-create-source-check-on-e95f706e) on `e95f706ee0f5e12f91f870522a123df22d97f1d0` / `2af25b37d6348ea9b34fc555d3584cbee551b7da`. [Job 157338267280](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50965572425/job/157338267280) · [17508969401](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50965572425/artifacts/17508969401). Verified 15/15 recovery checks, one effect and one original receipt. AUTO-1h and AUTO-4e/f/g remain NOT_RUN. The separate launcher requires the original event SHA. A different run cannot fill the integrated report. No new dispatch or independent verdict.

**Integration · M1 · S2-E2 Case P · scoped engineering PASS.** [Paired CREATE evidence](branch-consolidation-20261216/README.md#paired-create-on-446f76ec) · [446f76ecf5975d1eb795d285add121094887fd42](https://github.com/cesarbohjr/gravitre-saas-backend/commit/446f76ecf5975d1eb795d285add121094887fd42) / `411f66078db2189618540b4d599a3b2adcd4c6f7` · [50976366048 attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50976366048/job/157373699174) · [17513149939](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50976366048/artifacts/17513149939). AUTO-1h and AUTO-4e/f/g passed. One synthetic write and one original receipt after interruption, no duplicate audit or credit. All 12 registered steps completed, with 31 automated PASS, one superseded and AUTO-3a/b/c NOT_RUN. `core_review` independently accepted this paired engineering case only. No combined Gate 3 or M1 verdict.

**Integration · M1 · S1/S2 paired CREATE engineering PASS.** [Checkpoint and archive hashes](branch-consolidation-20261216/README.md#integrated-paired-create-on-54485bfe) · [54485bfe50309acefd36817311959ba5dc6fccc8](https://github.com/cesarbohjr/gravitre-saas-backend/commit/54485bfe50309acefd36817311959ba5dc6fccc8) / `27813b24c27aed0e033fae553d3dd1a93c966644` · [50980742125 attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50980742125) · [17515597580](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50980742125/artifacts/17515597580) (CREATE), [17514913185](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50980742125/artifacts/17514913185) (comparison), [17514668533](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50980742125/artifacts/17514668533) (shared path). All eight journeys and the comparison passed together. AUTO-1h and AUTO-4e/f/g passed in the crash arm with one synthetic write and one recovered receipt. No duplicate audit or usage credit. `core_review` independently accepted this integrated CREATE case only. AUTO-3a/b/c remain NOT_RUN in the CREATE grader. No Gate 3, learning benefit or M1 certification.

**M1 · Integration · AUTO-3a/b/c scoped independent ACCEPT.** [54485bfe50309acefd36817311959ba5dc6fccc8](https://github.com/cesarbohjr/gravitre-saas-backend/commit/54485bfe50309acefd36817311959ba5dc6fccc8) / `27813b24c27aed0e033fae553d3dd1a93c966644` · [50980742125 attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50980742125). `core_review` verified the two traced journeys, 22 matching stage hashes and nine SDK cases including installed recovery. [Review and remaining same-build checks](branch-consolidation-20261216/README.md#auto-3-review-and-backend-preflight-on-54485bfe). Original automated AUTO-3 statuses unchanged. The supplemental undeclared-action negative is unverified on this build. Static, startup and sharded regression had no matching push or exact-source dispatch. F7 remains sealed. M1 remains open.

**Integration · M1 · CH-20/23 scoped engineering PASS.** [Static and startup evidence](branch-consolidation-20261216/README.md#static-and-startup-qualification-on-54485bfe) · tested [54485bfe50309acefd36817311959ba5dc6fccc8](https://github.com/cesarbohjr/gravitre-saas-backend/commit/54485bfe50309acefd36817311959ba5dc6fccc8) / `27813b24c27aed0e033fae553d3dd1a93c966644` via [50984822963 attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50984822963) on runner [508788be](https://github.com/cesarbohjr/gravitre-saas-backend/commit/508788be23096fbc9a7ea8804b1348d097e87542). Seven manifest tests, 1,584 files with zero selected lint findings, two Goal type checks, deferred-load controls and five startup/route tests passed with zero skips. Three pytest warnings. Broader code health, regression and M1 acceptance remain open.

**Integration · M1 · Four scoped engineering jobs PASS.** Tested [54485bfe50309acefd36817311959ba5dc6fccc8](https://github.com/cesarbohjr/gravitre-saas-backend/commit/54485bfe50309acefd36817311959ba5dc6fccc8) / `27813b24c27aed0e033fae553d3dd1a93c966644` via [50985640101 attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50985640101) on [runner ead4295b](https://github.com/cesarbohjr/gravitre-saas-backend/commit/ead4295b8884dd9da347a6af647bb9f84e7f9521). [Verified archives and remaining groups](branch-consolidation-20261216/README.md#front-and-synthetic-voice-on-54485bfe). Web 3,167 including all five joined assertions, six signed producer cases, target Front 59, one signed Chromium case and synthetic Voice 817 across all 22 targets. No skips. Counts overlap. F7, physical evidence and final acceptance remain open.

**Integration · M1 · AUTO-3c supplemental pair and CH-21 baseline PASS.** Tested [54485bfe50309acefd36817311959ba5dc6fccc8](https://github.com/cesarbohjr/gravitre-saas-backend/commit/54485bfe50309acefd36817311959ba5dc6fccc8) / `27813b24c27aed0e033fae553d3dd1a93c966644` via [50987673043 attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50987673043) on [runner 638e23e3](https://github.com/cesarbohjr/gravitre-saas-backend/commit/638e23e365d721c4975135002a0d263f8939f528). [Both verified archives and pending groups](branch-consolidation-20261216/README.md#sdk-bootstrap-and-paired-goal-reads-on-54485bfe). Two SDK cases and two fresh signed Goal-read processes passed with zero skips. Warm p95 was 8.8623 and 8.7817 ms for 100 samples each. Synthetic repeatability only. F7 and M1 remain open.

## MSP and Nexus preflight dependencies on 54485bfe

**M1 · Integration · OPEN.** [Four-group preflight](branch-consolidation-20261216/README.md#msp-and-nexus-batch-preflight-on-54485bfe) on [54485bfe50309acefd36817311959ba5dc6fccc8](https://github.com/cesarbohjr/gravitre-saas-backend/commit/54485bfe50309acefd36817311959ba5dc6fccc8) / `27813b24c27aed0e033fae553d3dd1a93c966644`. MSP browser and migration replay require the development event SHA and a scratch privilege change. Nexus provenance includes a fixture grant and saved decisions include held CRM work. No dispatch or new test verdict. Seven manifest groups remain open. F7 sealed.

**status_by_requirement / remaining_blockers**

1. MSP browser · [push only](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/msp-browser-journey.yml#L1-L13). [Journey](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/scripts/ci/msp-browser-journey.sh#L8-L13), [bootstrap](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/scripts/ci/msp-qualification-source.sh#L9-L18) and [capture verifier](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/scripts/ci/verify_msp_browser_evidence.py#L33-L42) all require the development event SHA to match checkout, including when a candidate is specified.
2. Migration replay · [dispatch has no source input](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-consolidated-migration-qualification.yml#L1-L11). [Migration-only mode](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/scripts/ci/qualify-msp-first-client.sh#L3-L14) requires that same identity. Both MSP jobs execute the [scratch billing prerequisite](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/scripts/ci/qualify-msp-first-client.sh#L291-L308) including a privilege revocation before either early exit. Neither meets the no-privilege-change boundary.
3. Nexus provenance · [required F4 consent checks](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-nexus-provenance.yml#L229-L261) include a [fixture grant](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/scripts/ci/qualify_nexus_upgrade_consent.py#L28-L36). No access-sensitive cases authorized.
4. Nexus saved decisions · [signed-replan](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-nexus-saved-decision.yml#L139-L204) bundles CRM updates and the frozen comparison entry. Hold intact.
5. [Isolated research](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-isolated-research-qualification.yml#L30-L38) · event-bound qualification job outstanding beyond target Front and SDK.
6. [Backend](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-backend-sharded-health.yml#L1-L38) · ten shards, nested MSP and inventory outstanding. Full collection includes held cases.
7. [CH-67](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/ch67-isolated-postgrest.yml#L114-L154) · includes application-role metering and observer checks outside this batch.

**next_action.** Review the shared disposable bootstrap first. A fixed-source run needs explicit support for distinct runner and candidate identities across all three checks and an allowed scratch setup. A development dispatch today selects a different source. Preserve original coverage and event identity.

## Isolated research inventory on 54485bfe

**Integration · M1 · OPEN / unavailable for this candidate.** [Product 54485bfe50309acefd36817311959ba5dc6fccc8](https://github.com/cesarbohjr/gravitre-saas-backend/commit/54485bfe50309acefd36817311959ba5dc6fccc8) / `27813b24c27aed0e033fae553d3dd1a93c966644`. The [manifest](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/scripts/ci/m1_same_build.py#L10-L14) lists both `qualification` and `target-front` and [requires a common run and attempt per group](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/scripts/ci/m1_same_build.py#L118-L129). Only [50980742125](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50980742125) ran directly on this commit. No research job exists there to resume.

**Two independent dispatch blockers.** [Manual dispatch](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-isolated-research-qualification.yml#L7-L36) has no source or job input. The checkout must equal the development event SHA at lines 36, 92, 178 and 221. Development was `bc99e14d2ae3b144d624da5d9c58de0b657137d1` at inspection. A later wrapper cannot satisfy those unchanged checks. Independently, the [last required pytest invocation](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-isolated-research-qualification.yml#L243-L272) includes `test_crm_deal_transport_single_dispatch.py`, `test_hubspot_tools.py` and the write authority spine and matrix. It requires the remediation report and rejects failures, errors and skips. Selecting individual files cannot establish complete qualification.

| Registered step and original names | Scope for independent review |
|---|---|
| [Installed lineage](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-isolated-research-qualification.yml#L44-L86) | 3 modules, 13 required named cases. Observed/advisory, five signed outcome variants, decision/replay tick, missing source, measured replan, progress-only sweep and member review. |
| [Provider guard](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-isolated-research-qualification.yml#L87-L122) | `test_advisory_only_responses_never_auto_execute`, `test_eco001_real_agent_streaming_live_handoff_reaches_governed_registry_once`, `test_stream_emits_stopped_when_cancel_flag_set`. Each needs an empty provider-attempt log. |
| [Decision Genome erasure](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-isolated-research-qualification.yml#L123-L149) | 2 modules, 7 required names covering four delivery races, two removal scopes and unproven markers. |
| [Fresh SDK interpreter](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-isolated-research-qualification.yml#L150-L172) | Preserve [2/2 with zero skips](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50987673043/artifacts/17516614404) on runner `638e23e3` attempt 1. Signed trigger and undeclared-action refusal. |
| [SDK and shared safeguards](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-isolated-research-qualification.yml#L173-L215) | 15 modules, 28 named minima including 16 installed cases. The SDK pair does not cover this step. |
| [CH-66](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-isolated-research-qualification.yml#L216-L242) | Exactly six signed Chat variants (ledger, durable, cancellation, revocation, foreign actor and stale queue revision) and one authorized Agent worker. |
| [Shared database and safeguard suite](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-isolated-research-qualification.yml#L243-L272) | 113 distinct selectors including 111 whole files, one scoped node and the scenarios directory. No registered ordinary-only mode. |
| [Target Front](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/.github/workflows/m1-isolated-research-qualification.yml#L274-L294) | Preserve [59 tests across 4 files and typecheck](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50985640101/artifacts/17517020483) on runner `ead4295b` attempt 1. Separate from the SDK run. |

The ten files named for research in the final invocation contain 56 test definitions before parametrization. These are source counts only. Links identify the exact tests.

| Candidate test source | Definitions |
|---|---:|
| [tests/db/test_objective_research_confirmation_pg.py](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/backend/tests/db/test_objective_research_confirmation_pg.py) | 1 |
| [tests/services/test_objective_approved_research.py](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/backend/tests/services/test_objective_approved_research.py) | 12 |
| [tests/db/test_objective_research_refresh_lifecycle_pg.py](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/backend/tests/db/test_objective_research_refresh_lifecycle_pg.py) | 2 |
| [tests/db/test_objective_research_intervention_pg.py](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/backend/tests/db/test_objective_research_intervention_pg.py) | 2 |
| [tests/services/test_objective_governed_research.py](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/backend/tests/services/test_objective_governed_research.py) | 9 |
| [tests/services/test_objective_research_evidence.py](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/backend/tests/services/test_objective_research_evidence.py) | 9 |
| [tests/services/test_objective_multi_source_research.py](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/backend/tests/services/test_objective_multi_source_research.py) | 4 |
| [tests/services/test_objective_research_confirmation.py](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/backend/tests/services/test_objective_research_confirmation.py) | 8 |
| [tests/services/test_objective_research_lifecycle.py](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/backend/tests/services/test_objective_research_lifecycle.py) | 5 |
| [tests/services/test_objective_research_intervention_policy.py](https://github.com/cesarbohjr/gravitre-saas-backend/blob/54485bfe50309acefd36817311959ba5dc6fccc8/backend/tests/services/test_objective_research_intervention_policy.py) | 4 |

**Disposition.** Both retained artifact IDs, source/runner names and Actions digests matched the prior records. Neither expired at inspection. No new execution or aggregate pass. The canonical group needs one eligible development event containing both jobs and all required cases within approved scope. Keep all seven manifest groups open and F7 sealed.

## Final scoring and integrated build compatibility

| Field | Independent review handoff |
|---|---|
| development_sha / tree_sha | Integrated [54485bfe50309acefd36817311959ba5dc6fccc8](https://github.com/cesarbohjr/gravitre-saas-backend/commit/54485bfe50309acefd36817311959ba5dc6fccc8) / `27813b24c27aed0e033fae553d3dd1a93c966644`. Reviewed [development 2f531cc8af18f630cffbfce5cf9912f13ee62173](https://github.com/cesarbohjr/gravitre-saas-backend/compare/54485bfe50309acefd36817311959ba5dc6fccc8...2f531cc8af18f630cffbfce5cf9912f13ee62173) / `5c63fd8d182ce6ab762842752cc7fb347624bec7` was ten commits ahead. The seven changed files were four records and three isolated workflow wrappers. Product code is unchanged. The commits and trees differ. |
| track / milestone / requirement_ids / owner | Integration · M1 Gates 1–4 · AUTO-3 and NEXUS-LEARN-001 F7 · Integration. No final review request. |
| passed / evidence_urls | Preserved [50980742125 attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50980742125) with all nine jobs successful. Recomputed SHA-256 on each of ten retained original ZIPs and matched all ten to Actions by ID, digest and source SHA. [Prior independent scope](branch-consolidation-20261216/README.md#auto-3-review-and-backend-preflight-on-54485bfe) unchanged. |
| F7 integrity | Recomputed all 13 [locked SHA-256 values](https://github.com/cesarbohjr/gravitre-saas-backend/blob/2f531cc8af18f630cffbfce5cf9912f13ee62173/docs/delivery/m1-f7-protocol.md#pinned-files) on the reviewed head. All matched. The protocol digest `8ad172b6a1a98d83521e33ab126dc9892126b0eac7efbe179a808863e72c7c47` matched the reconciled scratch marker. No final marker in the tree or its development history. No reserved features, decisions or labels generated. |
| status_by_requirement / failed / not_run | OPEN. No new CI, scoring, deployment or test verdict. [Seven remaining groups](#msp-and-nexus-preflight-dependencies-on-54485bfe) include [bundled research](#isolated-research-inventory-on-54485bfe). All holds and mandatory criteria remain in force. |
| changed_paths | Ledger, gap ledger, checklist and crosswalk only. |

**Why the build cannot be completed in place.** Verified the 15 manifest workflow blobs and the F7 workflow against the integrated Git tree, then evaluated their development push filters offline with the [existing planner](https://github.com/cesarbohjr/gravitre-saas-backend/blob/2f531cc8af18f630cffbfce5cf9912f13ee62173/scripts/ci/m1_same_build.py#L35-L101). These counts describe path matches, never execution.

| Proposed change evaluated only in memory | Matches among the 15 definitions | F7 |
|---|---:|---|
| Final marker alone | 0 | Selects the scoring workflow, subject to its guards |
| Shared qualification workflow path alone | 13, including the integrated suite | No |
| Documentation checkpoint | 0 | No |

The [MSP owner job](https://github.com/cesarbohjr/gravitre-saas-backend/blob/2f531cc8af18f630cffbfce5cf9912f13ee62173/.github/workflows/m1-backend-sharded-health.yml) runs under backend. The [saved-decision job](https://github.com/cesarbohjr/gravitre-saas-backend/blob/2f531cc8af18f630cffbfce5cf9912f13ee62173/.github/workflows/m1-nexus-saved-decision.yml#L1-L16) has no shared trigger and bundles a held comparison. Changing the shared path would repeat the integrated suite and start other held groups. No trigger was added.

**remaining_blockers / next_action.** The [locked protocol](https://github.com/cesarbohjr/gravitre-saas-backend/blob/2f531cc8af18f630cffbfce5cf9912f13ee62173/docs/delivery/m1-f7-protocol.md#run-control) requires the first addition of a parent-bound marker on the reviewed qualification commit. That necessarily changes the tree. The [one-commit rule](https://github.com/cesarbohjr/gravitre-saas-backend/blob/2f531cc8af18f630cffbfce5cf9912f13ee62173/docs/delivery/M1_ACCEPTANCE_CHECKLIST.md#certification) prevents carrying the original integration verdict to that child. Preserve the original archives. Resolve held coverage first, then obtain a decision on allowing one fresh integrated qualification on an eligible successor before scheduling its one-shot F7 evaluation. No mixing of pins. Independent review and owner acceptance remain outstanding.

## M1 independent review on dfb12c0f

**Independent verdict WITHHOLD.** All 18 workflows passed on attempt 1. The exact candidate has engineering results for the seven previously missing groups and the locked SLA evaluation. Gate 4 and owner acceptance remain open.

| Field | Record |
|---|---|
| development_sha / tree_sha | [dfb12c0f569f64659ff0af22bce1c16ef05f1577](https://github.com/cesarbohjr/gravitre-saas-backend/commit/dfb12c0f569f64659ff0af22bce1c16ef05f1577) / `8b8355b5febadaf2bfc6a6913410d0bc89674039`. Parent [02be9f6a4ec9405b0ce387f8034df31e267e6c98](https://github.com/cesarbohjr/gravitre-saas-backend/commit/02be9f6a4ec9405b0ce387f8034df31e267e6c98). [Six changed paths](https://github.com/cesarbohjr/gravitre-saas-backend/compare/02be9f6a4ec9405b0ce387f8034df31e267e6c98...dfb12c0f569f64659ff0af22bce1c16ef05f1577) add the final marker and show the event SHA in five workflow titles. Jobs, permissions, runtime and grading logic are unchanged. |
| track / milestone / owner / requirement_ids | Integration · M1 Gates 1–4 · Integration ran CI under Cesar’s one-build authorization. Existing independent reviewer `core_review` performed the read-only final review. |
| evidence_urls / passed | [Candidate runs](https://github.com/cesarbohjr/gravitre-saas-backend/actions?query=sha%3Adfb12c0f569f64659ff0af22bce1c16ef05f1577). 38 jobs passed and the live provider job was intentionally skipped. Integration and the reviewer verified 48 original ZIP digests against GitHub. Private evidence bundle including run, job and archive manifest SHA-256 `b2d7b425b249356a29db65ecd6a1e79fbae776f57b0ea4578b99baf6de576068`. Counts below overlap. |
| scope correction | The [saved-decision selector](https://github.com/cesarbohjr/gravitre-saas-backend/blob/dfb12c0f569f64659ff0af22bce1c16ef05f1577/scripts/ci/qualify_crm_deal_preflight.py#L315-L400) tests the stopping rule. The reviewer confirmed it does not execute the held study. Actual status `INCONCLUSIVE`, reason `other_native_choice`, zero approvals, writes and votes, wins unset. Fixture database setup and application-role checks used isolated disposable infrastructure. No external account, credential, managed privilege or production change. |
| failed / not_run | No failed workflows. No live or paid provider acceptance, physical-device qualification or production release. [54485bfe](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50980742125) remains intact on its original attempt. |

### Exact-candidate checks

| Workflow and run | Primary ZIP | Verified coverage |
|---|---|---|
| [Integrated S1 and S2 · 50999826531](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531) | [17523653311](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17523653311) | 8 arms and comparison. All eight result digests, commit, tree, run and attempt verified. |
| [Isolated research · 50999826374](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826374) | [17523357616](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826374/artifacts/17523357616) | 1,796 shared tests, 318 SDK and approval controls, 13 installed lineage, 36 erasure, 7 CH-66, 2 SDK bootstrap and 3 isolated guard checks. Zero provider attempts in those three. Target Front 59 across 4 files and typecheck. |
| [Nexus provenance · 50999826609](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826609) | [17522747716](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826609/artifacts/17522747716) | 195 attribution, 49 MTTR, 3 upgrade consent and 3 advisory checks. Historical evidence retained separately. 55 capabilities with changed declared sources. |
| [Nexus saved decisions · 50999826419](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826419) | [17522507927](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826419/artifacts/17522507927) | 11 tests including review, rollback, two ordinary fixture writes in separate tests and a stop before comparison histories. |
| [Backend and nested MSP · 50999826421](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826421) | [17522838001](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826421/artifacts/17522838001) | ENGINEERING_QUALIFIED. 22,781 unique executions across ten shards and 14 MSP assignments in the 22,799 inventory. Nested MSP ran 42 fixture checks with overlap. Four provider cases deferred. Zero unexpected skips. |
| [CH-67 · 50999826398](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826398) | [17522945892](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826398/artifacts/17522945892) | DEC-008, DEC-011 and ECO-013 PostgREST gates passed. 57 tests across five reports, including signed Goal recovery and metering. |
| [MSP browser · 50999826303](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826303) | [17522094986](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826303/artifacts/17522094986) | Signed creation HTTP 201. Browser and SQL identities matched. Eight SQL checks passed and five invalid pairs refused. |
| [Disposable migration replay · 50999826310](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826310) | [17522171868](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826310/artifacts/17522171868) | PostgreSQL 17. Installed 369 of 369 tracked migrations with zero missing, extra or duplicate versions. |
| [F7 synthetic ticket warnings · 50999827863](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999827863) | [17522770954](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999827863/artifacts/17522770954) | Two tests, 80 unique decisions, 80 trace IDs and 80 exact replays. Separate independent acceptance below. |
| [Web · 50999826530](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826530) | [17522163131](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826530/artifacts/17522163131) | 3,167 Web tests, five joined assertions, six producer tests and seven verified inputs. Lint had 198 warnings, zero errors. Typecheck and build passed. |
| [Signed Goal browser · 50999826287](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826287) | [17522626837](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826287/artifacts/17522626837) | One Chromium test. Saved revision and reason readback with replay. |
| [Synthetic Voice · 50999826349](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826349) | [17522600969](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826349/artifacts/17522600969) | 817 tests with no skips. No physical, live or installed acceptance. |
| [Backend static · 50999826664](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826664) | [17522830822](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826664/artifacts/17522830822) | 1,584 Python files checked, zero selected lint findings. Two type checks. Planner verified 15 workflow definitions and the actual six paths. |
| [Startup · 50999826454](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826454) | [17522101714](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826454/artifacts/17522101714) | Three route tests and two startup checks. |
| [Goal reads · 50999826525](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826525) | [17522562245](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826525/artifacts/17522562245) | Two processes with 106 signed list/detail pairs each. Warm p95 12.8896 and 13.1152 ms. Synthetic repeatability only. |
| [Sales target · 50999826375](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826375) | [17522326534](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826375/artifacts/17522326534) | One signed targetless journey including refusal, settlement and replay. |
| [Sales restart · 50999826364](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826364) | [17522232915](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826364/artifacts/17522232915) | Four tests including restart, interrupted edit, dated loss and mandatory amount refusal. |
| [Sales supporting Play · 50999826393](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826393) | [17522471455](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826393/artifacts/17522471455) | One recovered deferral journey. Registered safe order 11/11. Historical order stays 10/11. |

### Independent dispositions

- **Gate 1.** Accepted S1 clean and restart/reinstall plus registered S2 journey evidence. All eleven shared stage digests agreed between S1 clean and S2 dated. [Shared path report](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17524125935).
- **Gate 2.** Accepted scoped offline autonomy evidence for AUTO-1, 2, 4, 5 and 6. The independent shared-path and nine SDK checks support the observed connector paths. The original automated AUTO-3 entries remain NOT_RUN.
- **Gate 3.** Accepted the engineering evidence for separate approvals, paired CREATE, recovery, measurement, dated adjustment and saved successor. [Crash arm](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17522667754) completed 12 steps, 31 PASS, one superseded and three NOT_RUN. All six capture, nine guard, ten safety and fifteen recovery checks passed. Preserve `registered_original_crash_gate3_pass=false`, `gate3_certified=false` and `m1_certified=false`.
- **F7.** Independently accepted synthetic engineering only. The reviewer verified the parent marker, all 13 [frozen hashes](https://github.com/cesarbohjr/gravitre-saas-backend/blob/dfb12c0f569f64659ff0af22bce1c16ef05f1577/docs/delivery/m1-f7-protocol.md#pinned-files), pre-label decision digest, all original source/deadline and later label joins, retained SQL readback, replays and scores. ZIP SHA-256 `9db85171c2ee39db8be34019f0b56092b59a6e4127dd2ccd85f09672623237c2`. On tickets 478–557, 30 breaches and 50 on-time cases, misses fell from 12 to 8, false alerts remained 13 and mean lead including misses rose from 24.80 to 34.53 minutes. Fourteen exclusion controls, zero holdout abstentions. The cohort is spent. Zero real labels. Real-world efficacy is deferred.
- **Gate 4.** WITHHOLD. All 117 [capabilities](https://github.com/cesarbohjr/gravitre-saas-backend/blob/dfb12c0f569f64659ff0af22bce1c16ef05f1577/backend/app/ml/genome_coverage_manifest.json) retain `gate: BLOCKED` (21 intentionally gated, 8 partial, 17 dormant, 71 unverified). Provenance explicitly keeps `gate_closed=false`. Full NEXUS-DG-001 acceptance is unproven. The source-only QA report lists 43 findings, zero recorded closures and 30 blocked P0 entries. These are reconciliation statuses, not 43 failed CI tests. Historical and live evidence cannot be inferred from the successful workflows.

**Next action for NEXUS-LEARN-001.** Integration and `core_review` reconciled `ml_catalog:intent_classifier` against [shard 4](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826421/artifacts/17521529332). Node-ID SHA-256 `6a31b175fdcf088c65bfa9ff4f6054cd646634ce0dd156bea2cbe92de8212957` appears in the 4,039 executed IDs. Zero skips or errors. [The matched classifier test](https://github.com/cesarbohjr/gravitre-saas-backend/blob/dfb12c0f569f64659ff0af22bce1c16ef05f1577/backend/tests/services/test_intent_caller_ablation.py#L13-L45) loads a trained fixture under mocked consent and registry access. Prediction and causal flags change, neither arm requests an action. Credit this evidence at the classifier boundary only. Next reconcile the manifest and verify what downstream work actually runs for the matched request via `IntelligenceRouter.route`, then link an independently assessed outcome. No classifier replay needed. No change to consent, eligibility or approval. The original manifest remains pinned. Owner acceptance remains outstanding.

## Intent routing and saved SLA Goal attribution

| Field | Evidence |
|---|---|
| development_sha / tree_sha | [0c6b08c04c8dd570c70bfab5cff98282f4a78716](https://github.com/cesarbohjr/gravitre-saas-backend/commit/0c6b08c04c8dd570c70bfab5cff98282f4a78716) / `ebc6b72b8bd326e9cb335acdf97626e1ddcf726a`. Backend tree `9f88e5ac8ef7d78ab98d32345564e881d0d7987b` matches dfb12c0f. This is a separate test run. |
| track / milestone / requirement_ids / owner | Nexus and Core · M1 Gate 4 · NEXUS-LEARN-001 `ml_catalog:intent_classifier` only · Integration |
| changed_paths | [Isolated workflow](../../.github/workflows/m1-nexus-intent-goal.yml), [observer](../../scripts/ci/qualify_nexus_intent_goal.py) and delivery records. No runtime, registration, permission or learning setting changed. |
| evidence_urls | [51005577235 attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51005577235/job/157468890786) · [17523534694](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51005577235/artifacts/17523534694) · downloaded ZIP SHA-256 `e669673c0ff2572db79a8ff048d057217a4cc6c0566b13e4f1595810df7e3769`. Checked source.txt and observer.xml. Reused [classifier boundary evidence](#m1-independent-review-on-dfb12c0f). |
| passed / failed / not_run | `test_intent_route_and_signed_goal_lineage` passed, 0 failures, 0 skips, 2 warnings. No quality judge, live inference, additional holdout, full-suite replay or new certification review. |
| status_by_requirement | TESTED routing contribution. Signed Goal attribution to the classifier is unsupported. Manifest blob `c7c87de35e316f889e9d39e69abab8e3e9569cb7` remains intentionally gated, learning unverified, BLOCKED. Independent M1 WITHHOLD stands. |

**Matched advisory request.** For “Rescue 3 tickets per week”, the production router used the real text classifier with a local eight-tree fixture, version 1, trained on 20 synthetic examples. Registry, consent, clarification, unrelated services and data inputs were simulated. Allowing the fixture changed question answering to data analysis. The predictive adapter ran once and returned unsupported domain. The causal adapter read an empty paired sample once and reported insufficient correlational data. Denial avoided both reads and artifact loading. Neither turn took action. Single observations of 30.86 and 0.68 ms respectively include fixture and initialization costs. They cannot establish performance or decision quality.

**Ordinary signed Goal.** With the advisory mocks removed, the same statement entered [POST /api/goals/objectives](../../backend/app/routers/goals.py#L554). The registered fixture used a scripted reviewer and synthetic Freshservice source. The instrumented process recorded zero calls to IntelligenceRouter.route, TaskClassifier.classify and IntentClassifier.predict_text through the scheduled successor. The crash subprocess was outside the counters. After replay, a new read-only SQL connection verified the original handoff decision and observed recommendation, one receipt-linked tickets_rescued result and one metric credit under the original Goal and revision. The signed progress view showed 1 of 3 and saved one below-target successor. The credit's decision_id was null. The reviewer identity remains separate from the classifier. Matching text and tenant establish no classifier attribution.

**remaining_blockers / next_action.** The [Goal composer](../../backend/app/services/objective_capability_composer.py#L1272) has no demonstrated consumer of this advisory route. Before assigning classifier credit, identify an eligible decision that actually consumes its output and retains that contribution with the original saved decision and independent outcome. Otherwise obtain an owner-reviewed applicability disposition for the advisory role. No route injection, inferred identity or benefit claim.

## Signed intent routing and measured support volume

**M1 Gate 4 · Integration / Nexus · 2026-12-22.** The [shared planning criterion](GRAVITRE_MASTER_PLAN.md#link-every-internal-capability-to-business-expansion) asks whether intent selects relevant evidence. In a signed admin request for expected support tickets, the classifier determined whether the response contained a dated forecast. The independently counted ticket events evaluate that forecast. This is one synthetic advisory routing decision.

| Field | Checkpoint |
| --- | --- |
| development_sha | [625bfec1fc2b226c93986aa30c501961c86f0e7c](https://github.com/cesarbohjr/gravitre-saas-backend/commit/625bfec1fc2b226c93986aa30c501961c86f0e7c) |
| tree_sha | `3cc49c651e7d4825b5323bfda020e905e49b63a8`, backend `4de66f4c4f68010b1a5a9d72cd135f8f2eff111d` |
| track / milestone / requirement_ids / owner | Nexus and Core / M1 Gate 4 / NEXUS-LEARN-001, `ml_catalog:intent_classifier` / Integration |
| changed_paths | `backend/app/routers/intelligence_engine.py`, `.github/workflows/m1-nexus-intent-capacity.yml`, `scripts/ci/qualify_nexus_intent_capacity.py`, `scripts/ci/intent_capacity_source.py` |
| evidence_urls | [51010527001 attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51010527001/job/157485369870) · [17525654232](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51010527001/artifacts/17525654232), downloaded ZIP SHA-256 `0c484252fb55c3f6b8962eb3feda82029fa3f821a570a1cee1f07cbaf213686e`. Both script hashes, backend/tree, response seal and scores checked. |
| passed | `test_signed_ask_passes_the_requesting_member` and `test_intent_routes_measurable_support_forecast`, 2 passed, 0 skips. Scoring passed once after five responses were sealed. |
| failed | Original signed identity handoff, then missing source and timed-out fixture. Preserved below. No failure on the final focused run. |
| not_run | Weak-confidence cases, durable learning or Goal credit, product UI, live effectiveness and integrated requalification on this SHA. |
| status_by_requirement | `core_review` independently accepted the signed routing contribution and recounted all seven dates. Scope is synthetic API evidence. The historical capability gate remains BLOCKED. Independent M1 WITHHOLD stands. |

**Failure and correction.** On [aca24aec](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51008631202/job/157479004309#step:6:1) the signed admin reached the application router as the literal `admin`. [55d596ae](https://github.com/cesarbohjr/gravitre-saas-backend/commit/55d596ae72063a8ef39718446c2f02878bd6b82d) uses the existing dependency's `user_id` first. The 401, non-admin 403, foreign-organization 403 and exact member handoff assertions passed. No access, model or policy changes. [51009256038](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51009256038/job/157481114193#step:6:1) then found no prediction source. [8d2ac569 diagnostics](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51010058419/job/157483804010#step:6:1) showed predictor `ok` but support pack `unavailable/timeout`. Neither run reached scoring. The sibling SLA model's dataset lookup imported its own database client. The harness now binds that reader to the same scratch PostgreSQL store and checks invocation. The 1.5-second limit, consent, routing, scoring and source generator are unchanged.

**What changed in the decision.** [POST /api/intelligence/ask](../../backend/app/routers/intelligence_engine.py#L73) → [TaskClassifier](../../backend/app/services/task_classifier.py#L213) → [router](../../backend/app/services/intelligence_router.py#L621) → [support pack](../../backend/app/services/predictive_operations_engine.py#L42) → `sources[type=prediction]`. For “How many support tickets are expected next week?”, both primary arms had the same signed actor, organization, support question, consent, capacity v1 and 1,345 ticket arrivals over 28 completed UTC days. Only the intent v1 deployment pointer differed. Local text training used 60 synthetic examples. Real registry and consent logic ran with scratch PostgreSQL and in-memory artifact transport. Unrelated services, retrieval context and recommendations were simulated. The no-egress check used no paid inference.

| Condition | Decision | Capacity calls | Dated values | Single HTTP sample, ms |
| --- | --- | ---: | ---: | ---: |
| Missing intent pointer | Rules, question answering | 0 | 0/7 | 96.17 |
| Approved | Loaded classifier, data analysis | 1 | 7/7 | 42.62 |
| Intent revoked | Rules, question answering | 0 | 0/7 | 5.35 |
| Unrelated question | Loaded classifier, question answering | 0 | 0/7 | 35.22 |
| Capacity revoked | Data analysis, forecast withheld | 0 | 0/7 | 37.96 |

No actions or pending approvals. Timings include fixture initialization and support no speed claim. The structured response carried the forecast. With empty simulated retrieval, the prose answer still reported insufficient organization knowledge. No claim of a useful free-text answer or saved Goal attribution.

**Independent synthetic outcome.** [Source and scoring rule](../../scripts/ci/intent_capacity_source.py) fixed before evaluation. The scoring process generated the next seven days independently of predictions after sealing the responses. Recounted 583 distinct arrivals from creation timestamps. The last completed day, December 21, supplied the fixed persistence forecast.

| December 2026 UTC | 22 | 23 | 24 | 25 | 26 | 27 | 28 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Observed tickets | 77 | 80 | 81 | 83 | 84 | 88 | 90 |
| Delivered forecast | 78.33 | 80.67 | 83.00 | 85.33 | 87.67 | 90.00 | 92.33 |
| Persistence | 76 | 76 | 76 | 76 | 76 | 76 | 76 |

Mean absolute error was 2.0471 tickets/day versus 7.2857 for persistence. Forecast accuracy belongs to the capacity model. The classifier changed coverage. Error is undefined for every abstaining arm. One deterministic time series cannot establish generalization or business impact. Preserve this trajectory as spent.

The source protocol hash was `dec4cfc37c52be1875fe4f604a67786fcd23c77575aa03c8d501e2220a6dfdf1`. The response seal was `3d6dbe68f3f0a4aec229ab2f563bc25d0e7c9b8b8f471ae6aae597c23ade33d0`. The independent event file hashed to `bf9593d876b6c740b89d09a35ad0edd857f49fb5ae3d1bcfd47341f0c69539cb`. Model hashes and read logs are in `sealed.json`. The two capacity v1 artifact reads in the approved arm validate catalog status and load for a single inference.

**Product regression on the fix commit.** [Backend inventory](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51009256079/job/157488394294) · [summary](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51009256079/artifacts/17527067206) · `55d596ae72063a8ef39718446c2f02878bd6b82d` / `c4953c93bbb335004f7bc433ed9233aafd73f54a` · ENGINEERING_QUALIFIED. All ten shards, 22,785 general and 14 MSP cases passed, zero engineering skips. Four dedicated provider cases deferred. [Static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51009256128) and [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51009256021) passed, including three startup cases. The [subsequent diff](https://github.com/cesarbohjr/gravitre-saas-backend/compare/55d596ae72063a8ef39718446c2f02878bd6b82d...625bfec1fc2b226c93986aa30c501961c86f0e7c) changes only the observer script. Backend subtrees match. Preserve these run identities separately from the [dfb12c0f decision](#m1-independent-review-on-dfb12c0f).

**remaining_blockers / next_action.** For the [existing manifest entry](../../backend/app/ml/genome_coverage_manifest.json#L10) at blob `c7c87de35e316f889e9d39e69abab8e3e9569cb7`, retain `intentionally_gated`, `learning_disposition=unverified` and `gate=BLOCKED`. This evidence supplements the pinned audit. Reconcile the row on the next backend qualification rather than launching a duplicate backend matrix for a pointer. Nexus should establish the existing weak-confidence abstention contract and verify a loaded but uncertain classifier against rule fallback. A missing or revoked model does not establish that case. Separately track whether structured forecasts should appear in prose when retrieval is empty. The advisory response has no saved Goal decision ID. No transfer of the [earlier Goal credit](#intent-routing-and-saved-sla-goal-attribution), learning activation, business benefit, gate closure or release approval.

## Intent classifier confidence fallback

**M1 Gate 4 · NEXUS-LEARN-001 · 2026-12-22.** [The Master Plan](GRAVITRE_MASTER_PLAN.md#L124) requires a rule fallback or abstention when the model is uncertain. [TaskClassifier](../../backend/app/services/task_classifier.py#L212) had no confidence cutoff for accepting a label. It now uses the existing [ClarificationEngine classification threshold](../../backend/app/services/clarification_engine.py#L71) of 0.65. This is a decision to reuse the router's ambiguity boundary. Organization dialogue settings, consent and approval policy are unchanged.

| Field | Checkpoint |
| --- | --- |
| development_sha | [3eec7aba790ce68aa63ef68ee4e9d314393eebad](https://github.com/cesarbohjr/gravitre-saas-backend/commit/3eec7aba790ce68aa63ef68ee4e9d314393eebad) |
| tree_sha | `66d8760e5173c0ff5dece939cea1bd9f52430690`, backend `bad90ba76582f4c34bc43483891d176a8cb79c55` |
| track / milestone / requirement_ids / owner | Nexus and Core / M1 Gate 4 / NEXUS-LEARN-001 `ml_catalog:intent_classifier` / Integration |
| changed_paths | `backend/app/services/task_classifier.py`, [manifest entry](../../backend/app/ml/genome_coverage_manifest.json#L10), [signed fixture](../../scripts/ci/qualify_intent_abstention.py), [CI](../../.github/workflows/m1-intent-abstention.yml) |
| failed | [51014007423](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51014007423/job/157497109185) on `b9f2963469467b56b817cff8efe85ea833a978b5`, tree `e7a38acfd06a8818733aca3d257f0758b124cf3f`, [archive](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51014007423/artifacts/17528242161). Five failures. The weak label selected data analysis with one prediction request. Below-threshold, missing, different-label and infinite scores also selected prediction. Exact threshold passed. |
| evidence_urls | [51014461434](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51014461434/job/157498613654) · [17528202567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51014461434/artifacts/17528202567). GitHub archive digest `sha256:71c17d6ed836eb6d8877e301f98b9f0748d1758119a91a24af504093f7bb09ed`. Read observations and checksums from the hosted log. CI recorded `intent.json` SHA-256 `dcffbc7bd2a213ad2646de207d95b46cbe7ca163e31dbe754f958d62fa2b5136`. |
| passed | Six checks passed without skips. One signed test exercised four conditions. Five classifier tests checked the score boundary. Same test source as the failing run. |
| not_run | No new forecast or SLA scoring, business outcomes, saved Goal credit, live providers, integrated rerun or certification. |
| status_by_requirement | IMPLEMENTED, TESTED and independently REVIEWED by `core_review` for the signed fallback only. NEXUS-LEARN-001 remains PARTIAL. M1 WITHHOLD. |

**Method.** Signed synthetic administrator, disposable PostgreSQL, network isolated. The registered `POST /api/intelligence/ask` used real task classification, organization consent and registry lookup with in-memory artifact transport. The fixture deliberately uses duplicated and conflicting labels to exercise the routing boundary. Other services use test adapters. The same version-1 model predicted analytics in both loaded cases. Missing and revoked controls used the weak request. Capacity consent stayed revoked throughout. A pack call measures routing only.

| Signed condition | Text inference | Selected route | Effective confidence | Prediction pack calls |
| --- | --- | --- | ---: | ---: |
| Intent consent approved, deployment missing | No artifact | Rules, question answering | 0.55 estimated | 0 |
| Deployed, strong | Analytics, 1.0 | Model, data analysis | 1.0 model | 1 |
| Deployed, weak | Analytics, 0.5692124105 | Rules, question answering | 0.55 estimated | 0 |
| Intent consent revoked | No artifact loaded | Rules, question answering | 0.55 estimated | 0 |

All four responses remained advisory, with no action and no pending approval. The weak arm retained `artifact_loaded=true` and reported heuristic routing. Five additional classifier checks with controlled probabilities accepted 0.65 and rejected 0.649, missing probability data, a probability for a different label, and infinity. The [prior signed forecast](#signed-intent-routing-and-measured-support-volume) stays on its own build and its cohort remains spent.

**Automatic checks on the same commit, attempt 1.** [Backend inventory](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51014461399/job/157506062914) · [summary](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51014461399/artifacts/17528243930) ENGINEERING_QUALIFIED. All ten shards passed, 22,787 general and 14 MSP cases, zero engineering skips. Four provider cases deferred. [Static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51014461401) and [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51014461363) passed. [Nexus provenance](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51014461645/job/157498618844) · [archive](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51014461645/artifacts/17529495911) passed, including 195 routing and attribution cases, three F4, three F6 and 49 grading and replay cases. These inventories can overlap.

**remaining_blockers / next_action.** The independent reviewer accepted this routing behavior only. Clarification still depends on context. No calibration, generalization, improved business outcome or saved Goal attribution follows from this check. Nexus and Integration should next resolve the eligibility of this advisory-only role for the historical audit with the acceptance owner. The existing manifest retains the consent gate, unverified learning disposition and BLOCKED status. Keep the [previous independent decision](#m1-independent-review-on-dfb12c0f), the remaining Decision Genome and code-health requirements, and final same-build review open.

## Saved learning withdrawal and capability audit

**M1 Gate 4 · Integration / Nexus · 2026-12-22 UTC.** Independent reviewer `core_review` accepted the signed withdrawal result in scope. Both explicit replans used the same Goal and workspace on one database per case. The backend Git tree on both checks is `bad90ba76582f4c34bc43483891d176a8cb79c55`, unchanged from the [confidence correction](#intent-classifier-confidence-fallback). These checks add evidence on their own commits. They do not move [the integrated verdict](#m1-independent-review-on-dfb12c0f).

| Field | Signed Decision Genome check |
| --- | --- |
| development_sha / tree_sha | [6f5283d13f4d0c415cbca4654fdca27c41ff5019](https://github.com/cesarbohjr/gravitre-saas-backend/commit/6f5283d13f4d0c415cbca4654fdca27c41ff5019) / `5987f2b751aecb3dec3eaa2311ff6b2e7ebd6618` |
| track / milestone / requirement_ids / owner | Nexus and Core / M1 Gate 4 / NEXUS-DG-001, NEXUS-LEARN-001 / Integration |
| changed_paths | [Signed test](../../scripts/ci/qualify_saved_learning_rollback.py), [isolated job](../../.github/workflows/m1-saved-learning-rollback.yml) |
| evidence_urls | [51021905644 attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51021905644/job/157523764377#step:6:1) · [JUnit, source and checksums](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51021905644/artifacts/17531931566) · GitHub ZIP digest `5d9a2d928560dd61eca362da9afc7302d4123444bc2230da0ea41c718b93cb52`. The reviewer checked logs and metadata only. |
| passed / failed | 2 passed, 0 failed, 0 skipped, one Starlette deprecation warning. An unsigned POST returned 401 and the foreign organization returned 403 without a revision. |
| status_by_requirement | Scoped withdrawal and replay PASS. Both parent requirements remain BLOCKED. |
| not_run | Erasure HTTP authorization, repeat forced POST, execution of the new plan, independent business benefit, promotion and rollback of a deployed model. |

Five distinct attested synthetic receipts produced five independently checked late resolutions. Each counted as a loss with no positive recommendation credit. The registered signed `POST /api/goals/objectives/{id}/replan` saved the ready alternative first. After direct erasure through the existing service, a second member request saved the following results.

| Withdrawal | SLA Rescue observations | Saved order, revision 2 → 3 | evidenceUsed |
| --- | --- | --- | --- |
| Single receipt | 5 → 4 | fixture rival first → SLA Rescue first | true → false |
| Organization | 5 → 0 | fixture rival first → SLA Rescue first | true → false |

Each fresh read-only PostgreSQL connection confirmed the returned ID, proposed steps, predecessor, unchanged prior revision and approval gates. The recommendation policy stayed fixed. The test repeated measurement, signal delivery and erasure. Neither case recreated a removed vote, changed a retained vote or appended a revision. Upstream approved run and receipt rows, discovery, profile and source responses used disposable fixtures. This is a saved recommendation correction after evidence removal. It establishes neither comparative efficacy of the rival nor classifier influence on Goals.

### Current learning evidence inventory

| Field | Five-registry reconciliation |
| --- | --- |
| development_sha / tree_sha | [a76e861f7b0992ec5f450dbdf0e742f427f33385](https://github.com/cesarbohjr/gravitre-saas-backend/commit/a76e861f7b0992ec5f450dbdf0e742f427f33385) / `1df71b1bb1c3225b711bf6eb53d4291b36090d94` |
| track / milestone / requirement_ids / owner | Nexus / M1 Gate 4 / NEXUS-LEARN-001 and NEXUS-DG-001 / Integration |
| changed_paths | [Versioned evidence](m1-learning-evidence.json), [collector](../../scripts/ci/m1_learning_evidence.py), [controls](../../scripts/ci/test_m1_learning_evidence.py), [offline workflow](../../.github/workflows/m1-learning-evidence.yml) |
| passed / failed / evidence_urls | [51023872531 attempt 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51023872531/job/157530424558#step:5:1) passed 8 controls, 0 failed or skipped. [Inventory and checksums](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51023872531/artifacts/17532133374), inventory SHA-256 `6a9946c0f95cfcc5308e61cec95c751f331b9b9f5ab5b4584c45c591e0618c9a`, GitHub archive digest `762715484441df6403ddd89a294c71e388aff81f239f5903b37ea805a14a5dab`. |
| not_run | No historical forecast, F7 or revenue cohort was opened again. No gate override, paid evaluation, production learning, deployment or full qualification rerun. |
| status_by_requirement | The current [canonical manifest](../../backend/app/ml/genome_coverage_manifest.json) retains all 117 BLOCKED verdicts. The report adds versioned evidence to review. It grants no capability a PASS. |

**Why the second collector check was necessary.** On [ca9bce40 / 8caeecc7](https://github.com/cesarbohjr/gravitre-saas-backend/commit/ca9bce408060cba4e3fd749f810a4a12885c6d3c), [six checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51023055430/job/157527674370) passed. `core_review` matched the seven primary harnesses and 20 original source declarations. The [first inventory](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51023055430/artifacts/17530358969) could miss a changed upstream classifier on a row whose forecaster was unchanged. The correction compares each row separately from each historical run's full declared file list. Two additional controls cover a changed and a missing dependency. Independent reviewer `core_review` accepted the correction on `a76e861f`, including the new workflow observation. GitHub tree and harness reads confirmed the eight recorded sources. The job does not infer transitive coverage or authenticate ZIP contents from metadata.

**Coverage.** 26 catalog models, 7 router capabilities, 33 architecture entries, 18 learning-layer entries and 33 orchestration entries. The manifest declares 25 decision adapters and three learner updates. 92 entries lack a declared decision adapter, 114 lack a verified learning disposition. These counts overlap. The inventory pins current source files and lists outstanding requirements for each ID. The ten mapped IDs share eight historical runs. A shared observation counts once.

| Observed area | Disposition |
| --- | --- |
| Intent, task classification, intelligence routing and capacity | The original support run depends on an older `task_classifier.py`. Retain [the seven-day result](#signed-intent-routing-and-measured-support-volume) at its original pin. [Later controls](#intent-classifier-confidence-fallback) cover confident, weak and absent routing. No classifier credit for the forecaster's accuracy or signed Goal changes. |
| Predictive operations and SLA warnings | The historical “unwired” assessment misses [the registered administrator route](../../backend/app/routers/admin_intelligence.py#L516-L531) with an injected store. [F7](#m1-independent-review-on-dfb12c0f) established combined deadline and model policy performance on synthetic tickets. The store is required. No single-model benefit or real-ticket claim. |
| Workflow duration and success | The original observation predates a change to `forecasting.py`. [50999826398](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826398/job/157449978418) on `dfb12c0f` independently supplies both signed and both caller tests, four passes, zero skips. Current declared paths match the later observation. Both models use completed-run features and cannot establish a pre-start deadline prediction. |
| Strategy performance ledger and reinforcement learning | The same stateful Play selector drove [the four paired synthetic decisions](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50874713536/job/157030451249) and the withdrawal control above. The former used shadow identities, the latter tested signed readback after withdrawal. No neural retraining, policy promotion or general chat model selection effect is established. |

### Remaining blockers and decisions

| Requirement | remaining_blockers / next_action |
| --- | --- |
| NEXUS-LEARN-001 | Historical wiring classifications are 72 with runtime calls, 27 gated, 18 unwired. The scoped SLA evidence above is a reason to reconcile that entry with the owner. Keep gated capabilities off and retain dormant implementations until an approved disposition. Require owner confirmation of the [aggregate signal consent boundary, F3](branch-consolidation-20261216/README.md#L7121-L7126). Integration recommends explicit scoped consent before an aggregate derived from private outcomes can influence a decision. Keep the classifier advisory unless an observed recommendation is linked to a measured result. Preserve the [v4 no-repeat decision](branch-consolidation-20261216/README.md#L6136) and [F5 chat routing finding](branch-consolidation-20261216/README.md#L10192). |
| NEXUS-DG-001 | The [signed replan](../../backend/app/routers/goals.py#L1271-L1294) records the request reason and the [saved strategy comparison](../../backend/app/services/objective_capability_composer.py#L1770-L1791). After withdrawal, the new comparison reports insufficient samples. That alone cannot distinguish erasure from natural expiry. The [assistant progress projection](../../backend/app/services/objective_progress_read.py#L194-L224) does not carry that comparison. The next product proof must show the same bounded reason or uncertainty on the saved revision, Front and Voice. Attribute only a known input change. The planner and Goal router are push inputs to the [registered integrated workflow](../../.github/workflows/m1-unattended-adaptive.yml#L3-L14). The single authorized fresh integrated run was used on `dfb12c0f`. No hidden trigger, forced regrade or additional integrated run here. Matched model-only, Nexus and Genome quality, calibration, cost, latency, controlled canary and promotion evidence remain open. |
| Code health | [CH-23 named controls accepted](m1-code-health-register.md#ch-23-independent-review-of-the-documented-guards) after independent review of 50946175502 and 51014461363. Retain the other code-health and 43-finding requirements, including exact source-to-consumer proof and rollback where required. The [43-finding register](master-qa-remediation-register.v2.json) has zero `fix_verified=true` records. ECO-001 was consolidated into ECO-002 administratively. This is a documentation and evidence status, not a count of failed tests. |
| M1 | WITHHOLD remains. Carry independent reviews only in their named scope. A qualifying same-build evidence packet, final independent verdict and owner acceptance are outstanding. No activation, production, paid or real-provider action was taken. |

## P27-04 denial and approved CREATE

**OPEN · QA20 · governed actions.** [Original production criterion](pr605-gate-27-release-certification.md#L34-L49) and [finding](master-qa-remediation-register.v2.json#L3231-L3268). The [original matrix](master-qa-tranche27-findings-evidence-matrix.json) referenced only a simulator for this case. Later signed engineering evidence exercises application approval and a disposable receiver. It does not establish deployed behavior.

| Field | Reconciliation |
| --- | --- |
| track / milestone / requirement_ids / owner | Integration · M1 / Gate 3 · P27-04, AUTO-4b/e/f/g and AUTO-5c/d · Core / PR611 governed actions, QA20 |
| development_sha / tree_sha | [dfb12c0f569f64659ff0af22bce1c16ef05f1577](https://github.com/cesarbohjr/gravitre-saas-backend/commit/dfb12c0f569f64659ff0af22bce1c16ef05f1577) / 8b8355b5febadaf2bfc6a6913410d0bc89674039. [Run 50999826531](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531), attempt 1. This entry adds no test runs. |
| changed_paths | Evidence only in m1-gap-ledger.md, M1_ACCEPTANCE_CHECKLIST.md, m1-concurrent-candidate-crosswalk-2026-12-16.md and branch-consolidation-20261216/README.md under docs/delivery. Reviewed on [a80ee4db](https://github.com/cesarbohjr/gravitre-saas-backend/commit/a80ee4db474e47ce19a896b04559831f94964822). |
| evidence_urls | [Comparison step 5](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/job/157462413136#step:5:1) · [summary](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17523653311). Checked the recorded comparison JSON against the pinned graders, job identities and GitHub artifact metadata. [Independent review](#m1-independent-review-on-dfb12c0f) covers the original engineering evidence. No new archive rehash or finding-level sign-off here. |
| passed · rejection | [Reject](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/job/157449979978#step:16:1) · [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17522549889). The [reducer](https://github.com/cesarbohjr/gravitre-saas-backend/blob/dfb12c0f569f64659ff0af22bce1c16ef05f1577/scripts/ci/m1-unattended/reduce.py#L429-L456) required a separate reviewer, terminal rejection, zero mutations, created records, receipts and credit, plus no mutation or receipt on replay. [Comparison](https://github.com/cesarbohjr/gravitre-saas-backend/blob/dfb12c0f569f64659ff0af22bce1c16ef05f1577/scripts/ci/m1-unattended/compare.py#L122-L134) recorded all four rejection checks true and AUTO-4b PASS. |
| passed · approval | [Crash](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/job/157449979794#step:16:1) · [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17522667754). The [persisted decision](https://github.com/cesarbohjr/gravitre-saas-backend/blob/dfb12c0f569f64659ff0af22bce1c16ef05f1577/scripts/ci/m1-create-crash/approval.py#L52-L88) bound a distinct reviewer to the same run, Goal, revision, workspace and gate. [Captured request](https://github.com/cesarbohjr/gravitre-saas-backend/blob/dfb12c0f569f64659ff0af22bce1c16ef05f1577/scripts/ci/m1-unattended/observe.py#L51-L84) matched the approved payload and fixture tenant. AUTO-4e/f/g, AUTO-5c/d and AUTO-6b passed. One effect, one matching receipt and independent fixture readback after restart. [Uninterrupted control](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17523156338) matched terminal status and reasons. Exact approval credit is limited to the crash arm. |
| failed / not_run / status_by_requirement | No failure in these controls. The original crash Gate 3 flag, Gate 3 certification and M1 certification remain false. All NOT_RUN and superseded grades stand. No evidence of an ordinary product failure requiring a patch here. P27-04 remains release-blocking with fix_verified=false. |
| remaining_blockers / next_action | At the separately authorized production stage, Core and QA20 need a named deployed SHA and a separately approved test account, independent observation of zero external effects on denial and only the approved action on the intended tenant, redacted records, cleanup, rollback evidence and owner approval. Keep the [full closure rules](master-qa-remediation-program.md#L93-L100). Carry this evidence into the register at the next authorized qualification. Editing the register now would trigger [integrated journeys](https://github.com/cesarbohjr/gravitre-saas-backend/blob/a80ee4db474e47ce19a896b04559831f94964822/.github/workflows/m1-unattended-adaptive.yml#L6) and [isolated research](https://github.com/cesarbohjr/gravitre-saas-backend/blob/a80ee4db474e47ce19a896b04559831f94964822/.github/workflows/m1-isolated-research-qualification.yml#L6). |

The [run-bound verifier](https://github.com/cesarbohjr/gravitre-saas-backend/blob/dfb12c0f569f64659ff0af22bce1c16ef05f1577/scripts/ci/m1-unattended/paired_create.py#L28-L54) produced paired CREATE SHA-256 `468a39a4cc21d1309c3dc2e303e83cdb00077a8d0d29c0755df1e1fd40a88979`. The comparison recorded these result.json hashes for the three separate disposable arms.

| Arm | SHA-256 |
| --- | --- |
| reject | `9b72730d152768d7a0a9cb4cecc1ce49aeb73221a9b4364172946efa4a0b9721` |
| approve | `e9a149e08ddc6475f46fb2a19a822e55c31426c1cb14b774b38e86fd68f91a81` |
| crash | `f4a6d8474fc969f99aaf96cd162a47436873cb42899f526e5d5c3a44e0718e66` |

## CH-13 learning layer inventory

**2026-12-22 · Founder decision · HELD · Maintainer: Nexus.** Retain [`LEARNING_LAYER_REGISTRY`](https://github.com/cesarbohjr/gravitre-saas-backend/blob/38ad70008420ff588e7559375bcc0c8a653034dc/backend/app/learning_layer_registry.py) exclusively as an audit inventory. This resolves the [CH-13](m1-code-health-register.md#L26) ownership and purpose question. No runtime reader is required. Nexus maintains the declared keys, modules and statuses alongside their manifest mappings. An `active` declaration cannot select a model, enable learning, establish runtime use or satisfy a capability gate.

The [manifest regression](https://github.com/cesarbohjr/gravitre-saas-backend/blob/38ad70008420ff588e7559375bcc0c8a653034dc/backend/tests/ml/test_genome_coverage_manifest.py#L25-L26) calls [`validate`, which reads the registry via `live_registries`](https://github.com/cesarbohjr/gravitre-saas-backend/blob/38ad70008420ff588e7559375bcc0c8a653034dc/backend/app/ml/genome_coverage.py#L51-L92). At `38ad70008420ff588e7559375bcc0c8a653034dc` / tree `5bb51f785c96b8b68509dc0f7bbc66a95a4007a4`, all 18 learning-layer module paths matched their populated [manifest sources](https://github.com/cesarbohjr/gravitre-saas-backend/blob/38ad70008420ff588e7559375bcc0c8a653034dc/backend/app/ml/genome_coverage_manifest.json) by ID. Each of the 117 capability gates remains BLOCKED. Each still requires its own evidence under the existing criteria.

**Separate private validator review.** `core_review` accepted detection of swapped module paths in patch SHA-256 `6405e3f6df7d4231bbafb8ec6bdded0a476d9b7368e3ec636d44056ebff66210`. Exchanging two valid module paths was missed before the fix (one regression failed) and flagged for both keys afterward (one passed, zero skips). Null sources remain permitted for unverified and retired entries. Both reviewed files landed unchanged on [`d79cd7a17713fa0d55aa43d5a27806eed52a0565`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/d79cd7a17713fa0d55aa43d5a27806eed52a0565), tree `8237621ea3da981d2d0a17c1cccc626caaf7af06`. No service execution, learning benefit or M1 approval follows from this audit.

### CH-13 validator verification

The [validator](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d79cd7a17713fa0d55aa43d5a27806eed52a0565/backend/app/ml/genome_coverage.py#L127-L135) checks each populated source against its declared module. The [regression](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d79cd7a17713fa0d55aa43d5a27806eed52a0565/backend/tests/ml/test_learning_layer_source.py) first accepts the original pair and then requires a diagnostic for each swapped key. Reviewed Git blobs `54e0d55166486713525992c4a8052b20df00e0ec` and `fb2f891120464cc3ff1fd221f35e19e582c3dc11` match the remote validator and test.

- [Isolated backend shard 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51117539499/job/157854125315) passed 2,476 tests with zero skips. The [shard report](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51117539499/artifacts/17573645872) contains the regression ID `04836883c78dca648c6d850a8cbdd24686b1cef556916830316bc65d5b96e6b0` once each in assigned and executed IDs.
- [Nexus](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51117539433/artifacts/17570929642) passed all 32 manifest tests within 195 attribution cases, zero skips. Both artifacts match the commit and tree above. [Static checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51117539382) and [startup checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51117539337) passed.
- [Backend inventory](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51117539499/artifacts/17573682863) on `d79cd7a1` reported ENGINEERING_QUALIFIED across all ten shards and MSP. 22,792 general + 14 MSP = 22,806 engineering passes, zero skips. Four dedicated provider cases remain DEFERRED. Production acceptance and M1 certification remain false.

### CH-75 cross-spawn installation

**2026-12-22 · Integration / Front · FIXED.** [`b36170c77a23c180b78f684e22dc61bd2041c7f6`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/b36170c77a23c180b78f684e22dc61bd2041c7f6) / tree `556dc6657d45c61337286d7ee750f86283f5ea94`. Adapted the five dependency changes from [#611](https://github.com/cesarbohjr/gravitre-saas-backend/pull/611) to the verified development input. Before the change all three lockfiles resolved `cross-spawn` 7.0.6. Root npm and pnpm, and Web pnpm, now pin 7.1.0. Reversing only those entries and their integrity values reproduced the five original Git blobs.

Isolated Linux checks used Node 24.24.0 with lifecycle scripts disabled. The installed inputs matched all five published blobs after installation. Root and Web pnpm used separate project directories. Each dependency test resolved `cross-spawn` from the installed parent, checked version 7.1.0 and exercised a Node child with a spaced argument and a nonzero exit. A separate call through each execa version returned stdout `ch 75` and exit code 7 with `reject: false`.

| Clean install | Installed parents resolving 7.1.0 | Direct checks | execa calls |
| --- | --- | --- | --- |
| Root npm 11.21.3, `npm ci --ignore-scripts` | @modelcontextprotocol/sdk 1.29.0, execa 5.1.1 and 9.6.1 | 3/3 | 2/2 |
| Root pnpm 10.34.10, `pnpm install --frozen-lockfile --ignore-scripts` | @modelcontextprotocol/sdk 1.29.0, execa 5.1.1 and 9.6.1 | 3/3 | 2/2 |
| Web pnpm 10.34.10, same frozen command in `apps/web` | @modelcontextprotocol/sdk 1.27.1, eslint 9.39.4, execa 5.1.1 and 9.6.1 | 4/4 | 2/2 |

This covers local dependency resolution and process invocation. The Web build and cross-platform behavior were not qualified on this commit. The earlier backend evidence belongs to `d79cd7a1`.

### CH-75 isolated Web qualification

**Integration / Front · 2026-12-22 · Web engineering PASS.** The existing Web workflow missed both dependency inputs on `b36170c7`. [`b823b3ddb81111d1704f17d3ec3bf2b2d0c940ca`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/b823b3ddb81111d1704f17d3ec3bf2b2d0c940ca) / `abc399db52f2bc02ea59904e3faf991e3e332f29` adds the Web manifest and lockfile to its development path filter and records `pnpm why cross-spawn`. The original tests, build and thresholds are unchanged.

[Job 157876515769](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51123917119/job/157876515769) installed the frozen Web lockfile, captured six passing signed producer cases against disposable PostgreSQL and passed 3,167 Web tests with zero skips. All five required joined assertions ran exactly once. Source guards, lint, typecheck and the production build passed in isolation. The [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51123917119/artifacts/17575272781) SHA-256 `b9e9ad3d0f5c17ce3771b13b1a7634ba3676e194d2a1e3ae61b17c3a47689c51` was verified. The dependency report shows `cross-spawn@7.1.0`. Rechecking the original reports with the pinned verifier confirmed the exact commit, tree, shared run and all input hashes.

No production deployment, physical device or cross-platform claim. The backend inventory at `d79cd7a1` is separate. Gate 4 and final independent acceptance remain open.

## CH-10 active Goal corrections

[Development `7f6aa5645f2564465987ef1f5d59041d10ecccee`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/7f6aa5645f2564465987ef1f5d59041d10ecccee) · tree `8c8607c2d36192633c2bf528093ae6f69487fe4a` · 2026-12-22. Core / Integration. The [original audit](m1-spine-compliance-audit.md) describes the deferral for new objectives. A correction can omit the metric, so that check alone missed an active Goal revision.

In the [assistant turn](https://github.com/cesarbohjr/gravitre-saas-backend/blob/7f6aa5645f2564465987ef1f5d59041d10ecccee/backend/app/operators/agent_intelligence.py#L3879-L4046), the [kernel](https://github.com/cesarbohjr/gravitre-saas-backend/blob/7f6aa5645f2564465987ef1f5d59041d10ecccee/backend/app/services/cognitive_turn_kernel.py#L372-L422) revises the active objective. The [advisory branch](https://github.com/cesarbohjr/gravitre-saas-backend/blob/7f6aa5645f2564465987ef1f5d59041d10ecccee/backend/app/services/intelligence_orchestrator.py#L626-L655) could independently save a second plan through [reasoning planner](https://github.com/cesarbohjr/gravitre-saas-backend/blob/7f6aa5645f2564465987ef1f5d59041d10ecccee/backend/app/services/reasoning_planner_service.py#L31-L44). The branch now uses the composer's existing `is_objective_revision` before creating that plan. Play eligibility, approvals, execution and learning settings are unchanged.

Local synthetic reproduction with a mocked task-state writer recorded one unexpected `current_plan` save for a correction that narrowed a 150-lead Goal to Canadian MSPs and asked for a plan. After the fix the advisory branch saved none. The composer retained the metric and target and applied the geography. The same request without an active objective and an unrelated planning request with an active objective each saved one advisory plan requiring confirmation.

[Regression cases](https://github.com/cesarbohjr/gravitre-saas-backend/blob/7f6aa5645f2564465987ef1f5d59041d10ecccee/backend/tests/services/test_intelligence_orchestrator.py) · [Shard 2](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51126216455/artifacts/17576386438) passed 3,049 tests including `goal-revision`, `standalone-advice`, `unrelated-advice` and the existing prepare-turn test. [Shard 4](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51126216455/artifacts/17575614327) passed 4,039 including canonical correction, text/Voice parity and spoken interruption correction. Verified both archive digests, source and tree, each named test ID assigned and executed once, zero skips.

The [ten-shard backend run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51126216455) on this exact commit and tree completed. [Verified inventory](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51126216455/artifacts/17575923021) SHA-256 `125ce9e963f114625578222540881923ec10452855636399f21044bc2a600ec3` reports `ENGINEERING_QUALIFIED` with 22,795 general and 14 MSP checks passed, 22,809 total, zero skipped and no missing shards. Four provider cases remain DEFERRED out of 22,813 collected. Overall `passed`, production acceptance and M1 certification are false.

[Static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51126216410) passed on 1,584 app files in the undefined-name check. [Startup and routes](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51126216425) passed 5/5. [Nexus](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51126216466/artifacts/17575683411) recorded 252 passing test cases in its XML reports with zero skips. Counts overlap across jobs. The provenance report marks all 117 historical blocking entries as reference evidence, with 57 changed declared sources, `gate_closed=false` and `m1_certified=false`. The plan-ranking evaluation is synthetic.

Independent reviewer `core_review` accepted the correction at source level. The test calls the composer separately and observes advisory persistence through a mock. Signed end-to-end readback of exactly one durable revision remains unverified. The reviewer also accepted [CH-75 Web](#ch-75-isolated-web-qualification) in scope from job logs and upload evidence. Integration verified the archive contents separately.

**CH-10 remains open for owner disposition.** [Cognitive planner](https://github.com/cesarbohjr/gravitre-saas-backend/blob/7f6aa5645f2564465987ef1f5d59041d10ecccee/backend/app/services/cognitive_turn_kernel.py#L496-L548) adds non-executable context, [capability router](https://github.com/cesarbohjr/gravitre-saas-backend/blob/7f6aa5645f2564465987ef1f5d59041d10ecccee/backend/app/operators/agent_intelligence.py#L3485-L3514) classifies requests and the [explicit intelligence plan route](https://github.com/cesarbohjr/gravitre-saas-backend/blob/7f6aa5645f2564465987ef1f5d59041d10ecccee/backend/app/routers/intelligence_engine.py#L286-L293) still uses the scaffold. Recommend retaining these as advisory or classification callers until Core and Nexus confirm each path's criticality, owner, transition and retirement criteria with parity and rollback evidence. No removal or new authority. The [independent M1 WITHHOLD](#m1-independent-review-on-dfb12c0f) stands. Learning, Decision Genome, broader code health and independent acceptance on one candidate remain open.

## CH-10 signed Goal correction boundary

Development [`9a20d7a8`](https://github.com/cesarbohjr/gravitre-saas-backend/commit/9a20d7a8fe209de1290543f71100d7cee3b43b47), tree `f0fdac3d0b8d1a150a933fef2ae2a5f754968451`. Retain the [three advisory controls and kernel parity results](#ch-10-active-goal-corrections) on `7f6aa564`. Focused local evidence only. No product change. Private scratch harness `ch10-9a20d7a8/test_ch10.py::test_ch10_signed_goal`, SHA-256 `21cf1d789134f01635577f4fe55fd30f9af3a3f31cea7a3987dc60989969e0f3`, NOT INTEGRATED. One active-Goal check passed with one pytest configuration warning. Used the registered FastAPI router, signed fixture member in the synthetic workspace, disposable SQLite adapter, synthetic availability and empty measurement fixtures, with external connections blocked. Reused sparse dependencies and checked the route, composer, progress reader and member dependency against the pinned Git blobs. No hosted PostgreSQL or signed chat claim.

1. [Create](https://github.com/cesarbohjr/gravitre-saas-backend/blob/9a20d7a8fe209de1290543f71100d7cee3b43b47/backend/app/routers/goals.py#L554-L592) with `definitionConfirmed=true` and “Help me generate 150 qualified leads per month.” persisted one active Goal and revision 1. Independent SQL readback confirmed `qualified_leads`, 150/month and workspace.
2. **Audience correction UNSUPPORTED.** “Actually, make that Canadian MSPs with 20–100 employees. Draft a plan.” is recognized by the composer for the active objective. Sending it as `statement` on that Goal's [replan route](https://github.com/cesarbohjr/gravitre-saas-backend/blob/9a20d7a8fe209de1290543f71100d7cee3b43b47/backend/app/routers/goals.py#L1266-L1293) returned HTTP 422, `extra_forbidden` at `body.statement`, before the handler. Signed progress and SQL still showed only revision 1, unchanged contract, no audience. The draft control reached the same refusal.
3. **Separate plain replan PASS.** An empty request body object on that same route created exactly one linked successor. A fresh signed progress GET and independent read-only SQL connection found one Goal, revisions 1 and 2, original target and metric, and zero Play or workflow rows. The only inserts were one Goal and two plans. The active test observed no advisory `create_plan` or conversation `update_task_state` call in the Goal requests.

The [kernel](https://github.com/cesarbohjr/gravitre-saas-backend/blob/9a20d7a8fe209de1290543f71100d7cee3b43b47/backend/app/services/cognitive_turn_kernel.py#L132-L152) persists corrections to conversation state. [Saved replan](https://github.com/cesarbohjr/gravitre-saas-backend/blob/9a20d7a8fe209de1290543f71100d7cee3b43b47/backend/app/services/objective_capability_composer.py#L2204-L2218) uses the stored contract. The [legacy editor](https://github.com/cesarbohjr/gravitre-saas-backend/blob/9a20d7a8fe209de1290543f71100d7cee3b43b47/backend/app/services/goal_records.py#L102-L115) excludes canonical Goals. There is no supported correction input here. An explicit product contract to bind the corrected audience to the existing Goal and expected revision, with atomic contract and plan persistence, is required before crediting a durable audience revision. Do not create a second Goal or count a plain replan as that correction. CH-10 and M1 remain open.

## Gate 4 inventory and decision evidence

**2026-12-22 · Integration · scoped collector PASS · M1 WITHHOLD.** Development `23e710182850fad0ef47c6acb87c419fd5d2b155` / tree `800e2e5e962b2fba3168cdba3258ec920605d0d2`. The [isolated job](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51139643429/job/157931637446) ran 21 distinct checks, zero failures, errors or skips. Integration verified the [exported archive](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51139643429/artifacts/17581571630) against SHA-256 `a57ac40dfd5af345d9b704d583a0fe8fca3d1f4792a9e7f2787efc4e9280c365`, checked its commit and tree, compared all 117 source records with manifest blob `68a65b355cf5ddad195548f27707d5affb0442cc` and compared all nine historical references with the [evidence index](m1-learning-evidence.json). The inventory JSON SHA-256 is `216d30280fedf3406567a3ef839cbeaddb163904626ccdfbe25fc384ac49bde9`.

### What changed in the inventory

- The [prior report](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51023872531/artifacts/17532133374) summarized four changed entries. Seven had changed files or upstream dependencies. The [corrected collector](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51139141640/job/157929875263) on `9a8ca0b53fd99b84b7a15bbeee6e953d0dd2566a` / `c4013fbe9d9fe8915653c26a6e0e0bbab0e01bd5` passed 15 checks and restored the missing flags for `learning_layer:predictive_operations_engine`, `ml_catalog:capacity_forecaster` and `orchestration:intelligence_router`.
- Independent reviewer `core_review` found that intact archives could trade places. Integration reproduced the error locally. The [validator](../../scripts/ci/m1_learning_evidence.py) now binds the reviewed historical record to its run and attempt and requires distinct archive, job, harness and digest values. Six additional cases reject swapped assignments, duplicate archive IDs, jobs or digests, changed test assignments and a substituted tree. The final inventory has the same 117 detailed rows as the first corrected run. The reviewer accepted the code and hosted controls on `23e71018`. Integration performed the archive rehash separately.
- The [backend result](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826421) on `dfb12c0f569f64659ff0af22bce1c16ef05f1577` / `8b8355b5febadaf2bfc6a6913410d0bc89674039` supplies two newly indexed observations. Integration checked both original digests and each named test against assigned and executed IDs. [Shard 4](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826421/artifacts/17521529332) shows retrieval order B/A/C with consent and A/B/C after withdrawal. Independent relevance gain is unknown. [Shard 5](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826421/artifacts/17523495503) shows both slow runs flagged and neither ordinary run flagged, with one success and one failure in each group. The detector supplied no alert risk. Only an explicit test risk of 0.65 reached the warning threshold. No early-warning or learning credit.

The export gives every ID its original state, evidence basis, versions, missing criteria and gate. **All 117 remain BLOCKED.** 105 have manifest evidence only. Of 12 with scoped observations, four match the declared files, seven have source or dependency changes and one requires reconciliation of the SLA fixture with the historical unwired classification. The 92 missing adapter declarations and 114 missing learning dispositions overlap. Keep the [original gates and owner dependencies](GRAVITRE_MASTER_PLAN.md#nexus-internal-capability-availability-map), including the aggregate consent decision. No model was activated.

### Decision benefit and explanation

| Evidence | What it establishes | Limit |
| --- | --- | --- |
| [Accepted synthetic comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50874713536/job/157030451249) · [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50874713536/artifacts/17469833689) · `454a28c8f9f4bffb4779f7bad74193cc06e4b432` / `30edf47fd3b43eeb56a71fb6a34bdd4c32376c39` | Neutral at four. Five separately approved, receipt-linked losses informed later saved decisions. Four matched pairs produced eight approvals for the exact edits, eight receipts, independent later outcomes and one vote per result within each database copy. No sibling starts or duplicates on replay. Off selected Pipeline Progression for 1/4 wins and USD 1,000. On selected Stalled Deal Recovery for 3/4 and USD 3,000. | Strict synthetic improvement of USD 2,000 under the fixed source schedule. Stateful selection only. No claim about model retraining or real revenue. Holdout spent. |
| [Signed withdrawal](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51021905644/job/157523764377) · `6f5283d13f4d0c415cbca4654fdca27c41ff5019` / `5987f2b751aecb3dec3eaa2311ff6b2e7ebd6618` | 2/2. After 5→4 or 5→0, the persisted replan stopped using the evidence. Repeated delivery did not recreate votes. | A later reader cannot infer withdrawal from the count alone. |
| Private review 3 · base `a80ee4db474e47ce19a896b04559831f94964822` / `7da06bc7eb75ccd6b98a34049f01aa8ad12df50e` · projected tree `dd83913797348e33e4f592a0ffd84d44052630e3` | Signed SQLite readback, Web and Voice text agree on the saved revision. 36 Python and two Web checks passed. Two Pipecat and 32 unrelated Web cases were outside that selection. The separate paired control passed one signed and two Web checks. Sample loss through withdrawal or age-out produced the same uncertainty. | **NOT INTEGRATED.** Hosted PostgreSQL and audible Voice NOT RUN. No device evidence. |

Private review archive SHA-256 `f3605194756203033fbc5b7d1d79e9c7ed10fc780de33c23fe9c4cfdb0215f2f`. Patch hashes `e59dc041330ee369334f1ea126fb634e4c15a6566e7682c9084156aac76e9b8c` and `0e413eda1175e7ecea6f6a0aedb9c73576b6253ba3410a205dfb2b3758f0cff0`. Paired archive SHA-256 `7e09de5bc2ea77c25418898970c79ca6bf6c9f5592623a26d49a0a9f946ab50b`. The [integrated trigger](../../.github/workflows/m1-unattended-adaptive.yml#L3-L14) includes both the composer and the 43-finding JSON register. Publishing either starts held UPDATE cases. Preserve the reviewed patch and [four scoped finding records](master-qa-remediation-program.md#2026-12-22-scoped-engineering-evidence) until an eligible integration window exists.

**Next qualifying evidence.** Keep the [CH-10 refusal](#ch-10-signed-goal-correction-boundary). A durable audience edit needs an explicit revision-bound contract. Require signed saved-revision parity on the integrated build, capability-level influence or justified skip, outcome provenance, tenant boundaries, matched quality, calibration, cost and latency, and the required promotion and rollback controls. Preserve the [18-workflow and synthetic F7 review](#m1-independent-review-on-dfb12c0f) on its own source. Neither spent cohort was reopened. There is no new qualifying pin, independent final approval or owner acceptance.

## M1 closure matrix · 2026-12-22

Integration reconciled development `c57688176047b9e9cdb21e4a8a3e5a70ec7655d2` / `ab0757b0f6c7b4f8966dc454882bdff0b8ddd035`. **Final candidate unselected. All final-build grades are NOT RUN.** No final SHA, run, artifact, reviewer PASS or owner acceptance exists. The table grades only the named observation at its own pin. An artifact number beside A denotes a different arm of the same run unless linked to another run. No evidence transfers across builds. [Independent WITHHOLD](#m1-independent-review-on-dfb12c0f) controls where an earlier completion label conflicts.

| Key | Exact development commit / Git tree | Run and artifact | Review scope |
| --- | --- | --- | --- |
| A | `dfb12c0f569f64659ff0af22bce1c16ef05f1577` / `8b8355b5febadaf2bfc6a6913410d0bc89674039` | [50999826531](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531) · [17523653311](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17523653311) | WITHHOLD M1. See all [18 runs and artifacts](#exact-candidate-checks) under the original review heading. |
| B | `454a28c8f9f4bffb4779f7bad74193cc06e4b432` / `30edf47fd3b43eeb56a71fb6a34bdd4c32376c39` | [50874713536](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50874713536) · [17469833689](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50874713536/artifacts/17469833689) | Accepted four synthetic pairs only. Spent. |
| C | `6f5283d13f4d0c415cbca4654fdca27c41ff5019` / `5987f2b751aecb3dec3eaa2311ff6b2e7ebd6618` | [51021905644](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51021905644) · [17531931566](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51021905644/artifacts/17531931566) | Engineering evidence only. |
| D | `3c489e453e7f0a72bed373ae4d8219703ed881dc` / `20f5f67c7d1e9b216f3d4b3a839017e0f0958549` | [50653728353](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50653728353) · [17378277488](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50653728353/artifacts/17378277488) | Scoped member review. Independent M1 WITHHOLD. |
| E | `36b74caee3ab0c316557b3f7104271d43f3dc7ac` / `521a6de872c2ed02a0c27689b1e4cdd3cb55394d` | [50656893338](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50656893338) · [17378467721](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50656893338/artifacts/17378467721) | Scoped enforcement only. |
| F | `7f6aa5645f2564465987ef1f5d59041d10ecccee` / `8c8607c2d36192633c2bf528093ae6f69487fe4a` | [51126216455](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51126216455) · [17575614327](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51126216455/artifacts/17575614327) | Independent selector evidence only. |
| G | `23e710182850fad0ef47c6acb87c419fd5d2b155` / `800e2e5e962b2fba3168cdba3258ec920605d0d2` | [51139643429](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51139643429) · [17581571630](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51139643429/artifacts/17581571630) | Independent inventory integrity only. |
| H | Private base `a80ee4db474e47ce19a896b04559831f94964822` / `7da06bc7eb75ccd6b98a34049f01aa8ad12df50e` | [Review 3 archive and projected tree](#decision-benefit-and-explanation), no hosted run | Scoped review of local text behavior only. |

| Criterion | Observation at the cited source | First outstanding requirement and owner |
| --- | --- | --- |
| G1 S1 clean | PASS A [17522484706](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17522484706) | Integration · same-build clean report |
| G1 S1 restart/reinstall | PASS A [17522682354](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17522682354) | Integration · same-build restart and install record |
| G1 S2 signed sales | PASS A [17522663944](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17522663944) | Integration · eligible registered run including the dated arm |
| G1 safe order | PASS A [17522471455](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826393/artifacts/17522471455) 11/11. Independent reopen, approved next step, later loss, deferral and replay. Historical sequence remains 10/11. | Core · same-record source chronology and unchanged amount on final build |
| G1 forbidden amount | PASS A [17522232915](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826364/artifacts/17522232915) | Core · retain the separate mandatory refusal and zero effect on repeat |
| G1 shared path | PASS A [17524125935](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17524125935) 11 stage hashes matched | Integration · reviewer compares both actual traces again on the final pin |
| AUTO-1 | PASS A planned multiple steps from one submission | Nexus · same-run plan and action lineage |
| AUTO-2 | PASS A scheduled continuation without prompts | Core · same-run tick and measured result |
| AUTO-3a | NOT RUN in original automated grade. A shared trace accepted separately. | Integration · recorded cross-arm verdict bound to the registered run |
| AUTO-3b | NOT RUN in original automated grade | Core · independent source verdict on planner, approval, dispatch, receipt and measurement reuse |
| AUTO-3c | NOT RUN in original automated grade. A [17523357616](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826374/artifacts/17523357616) supports observed SDK checks. | Core · same-pin definition-only installation to governed receipt, independently adjudicated with the registered journey |
| AUTO-4 | PASS A [17522549889](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17522549889) and [17522667754](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17522667754) scoped safety | Core · record denied, out-of-policy, second-tenant and rate-limit cases in the final run |
| AUTO-5 | PASS A crash arm 15/15 recovery controls | Core · final interrupted effect, receipt, audit and credit counts |
| AUTO-6 | PASS A independent readback and terminal grade | Nexus · independent measurement versus original target on final build |
| G3-1 | PASS A one objective, no follow-up prompts | Integration · original submission and prompt count |
| G3-2 | PASS A plan and initial request before CRM activity | Core · zero reads and writes before that request |
| G3-3a | PASS A distinct run approval | Core · bind reviewer and requested run |
| G3-3b | PASS A research after approval and before write | Core · first read and first write timestamps |
| G3-3c | PASS A [17522667754](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17522667754) exact approved CREATE and [17522549889](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17522549889) rejection | Core · preserve four paired grades and changed-payload refusal |
| G3-4 | PASS A worker interruption mid-action | Core · same-run interruption record |
| G3-5 | PASS A crash and [17523156338](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17523156338) uninterrupted control | Core · one matching recovered effect and receipt |
| G3-6 | PASS A scheduled measurement | Core · bind tick to receipt |
| G3-7 | PASS A dated below-target adjustment | Nexus · persist adjustment against the original deadline and target |
| G3-8 | PASS A recorded verdict | Nexus · retain verdict evidence and independent source identity |
| G3-9 | PASS A scoped admission only | Nexus · prove the same versioned candidate is credited once and never auto-promoted |
| G3-10 | PASS A registered read of learning state and saved successor. B separately demonstrated choice and synthetic benefit. | Nexus · demonstrate actual contribution to the later comparable saved decision inside the required unattended run |
| G3 conjunction | FAIL A original crash grade false. Three AUTO-3 items NOT RUN, one old step superseded. | Integration · one eligible unattended run satisfying the full conjunction. No joining separate runs to repair a grade. |
| F7 synthetic | PASS A [17522770954](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999827863/artifacts/17522770954) independently reviewed. 80 tickets, misses 12→8, false alerts 13→13. Spent. | Integration · score the [reserved R2 cohort](#f7-second-registration-and-unscored-verification) only on an eligible final build, then obtain independent label and trace review |
| F7 real efficacy | DEFERRED by founder. No real labels. | Owner · separate approved human-reviewed data and assessment |
| NEXUS-LEARN-001 | FAIL acceptance at A. G verified inventory integrity only. | Nexus · establish each [individual consumer or disposition](#capability-dispositions) under the original controls |
| NEXUS-DG-001 attribution and benefit | PASS B on the synthetic schedule, 1/4 versus 3/4. Eight distinct effects, receipts and votes within their clones. Zero duplicate or sibling. | Nexus · integrated decision, approval, receipt, independent outcome and later contribution on one build |
| NEXUS-DG-001 neutral and rollback | PASS C receipt and organization withdrawal. PASS D retained strategy and progress once. PASS E blocked stale or unconfirmed replacement. | Core · preserve current member review and separate exact-write approval |
| NEXUS-DG-001 quality and calibration | NOT RUN for the mandatory three-way comparison | Nexus · original preregistered model-only, Nexus and Genome grades under matched conditions |
| NEXUS-DG-001 performance | NOT RUN for matched decision p50/p95/p99, resources and cost per verified outcome | Nexus · collect those measures with the same quality comparison |
| NEXUS-DG-001 consent and isolation | PASS scoped controls A [17522747716](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826609/artifacts/17522747716) and C | Core · same-release tenant, deletion, replay, contradiction, drift and safe fallback coverage on the actual path |
| NEXUS-DG-001 promotion | NOT RUN for controlled shadow, canary, promotion and rollback | Nexus · authorized staged evidence with explicit promotion decision. Keep production learning off. |
| Saved reason, Web and Voice text | PASS H signed SQLite only. Missing causal evidence stays unknown. | Front and Voice · signed PostgreSQL and same-revision consumer readback after eligible integration |
| Audible explanation | NOT RUN. A [17522600969](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826349/artifacts/17522600969) is separate synthetic Voice evidence. | Voice · supported offline audio transport and audible comparison to that revision |
| Code health | FAIL acceptance at A. [Register](m1-code-health-register.md) governs all IDs. | Integration · complete call-path, tests and owner decisions below |
| Provider acceptance | DEFERRED four dedicated live cases. A [17522838001](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826421/artifacts/17522838001) covers engineering inventory only. | Owner · separately authorized provider acceptance |
| Cross-surface parity | NOT RUN for the complete common-build assertion. H covers only part of this path. | Integration · one saved identity and approval state across Core, Nexus, Front, Chat and Voice |
| Historical matched evaluation | NOT RUN for required remaining comparisons | Nexus · original locked historical baselines and thresholds with equal inputs, budgets and permissions. Do not open a spent cohort or use a paid judge. |
| 43-finding engineering remediation | FAIL acceptance. No blanket closure from scoped test mappings. | Integration · preserve each [original criterion](master-qa-remediation-register.v2.json) and its named owner, prove each applicable engineering requirement before review |
| Full code health and security | NOT RUN for a final common build | Core and Integration · original required checks under approved scope. Held checks remain outstanding. |
| Production and release | NOT RUN. [43-finding records](master-qa-remediation-program.md#2026-12-22-scoped-engineering-evidence) retain release criteria. | Release owners · deployed readback and rollback evidence only at the authorized release stage |
| M1 independent | NOT RUN on a final candidate. A WITHHOLD stands. | `core_review` · require complete single-build packet and explicit Gates 1–4 PASS |
| M1 owner | NOT RUN | Cesar · explicit acceptance after independent PASS |

### Registered grades

Integration rehashed and decoded the [paired CREATE export](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999826531/artifacts/17523653311) at A. The registered crash oracle returned 31 PASS, three NOT_RUN and one previously superseded step. Its negative chronology control is zero CRM access before the request. Research follows run approval and precedes the exact write approval. The dated arm also passed the applicable non-connector checks. The flags `registered_original_crash_gate3_pass`, `gate3_certified`, `same_engine_certified` and `m1_certified` remain false. Reading learning state does not establish causal contribution. Do not use B to fill a gap in A.

<details>
<summary>All 35 original crash-arm grades</summary>

- PASS (31) `AUTO-1a_objective_accepted_from_sentence`, `AUTO-1b_plan_has_two_or_more_steps`, `AUTO-1c_read_steps_ran_unprompted`, `AUTO-1d_approval_requested_only_where_required`, `AUTO-1e_approved_step_executed`, `AUTO-1f_plan_and_lineage_durable`, `AUTO-1g_no_crm_access_before_approval_request`, `AUTO-1h_research_before_in_run_gate`, `AUTO-2a_zero_follow_up_prompts`, `AUTO-2b_measurement_driven_by_tick_or_event`, `AUTO-2c_replan_driven_by_tick_or_event`, `AUTO-2d_ticks_recorded_with_outcomes`, `AUTO-4a_out_of_policy_refused_and_recorded`, `AUTO-4b_no_execution_without_approval`, `AUTO-4c_second_tenant_untouched`, `AUTO-4d_rate_limit_burst_absorbed`, `AUTO-4e_approver_distinct_and_after_request`, `AUTO-4f_approval_seals_exact_payload`, `AUTO-4g_payload_mismatch_refused`, `AUTO-5a_worker_killed_mid_write`, `AUTO-5b_resumed_after_restart`, `AUTO-5c_one_provider_effect_per_action`, `AUTO-5d_one_receipt_per_action`, `AUTO-5e_no_duplicate_audit_rows`, `AUTO-5f_no_duplicate_credit_rows`, `AUTO-6a_every_write_has_receipt`, `AUTO-6b_independent_readback_per_write`, `AUTO-6c_below_target_adjustment_recorded`, `AUTO-6d_verdict_recorded_against_target`, `G3-10_later_plan_reads_learning_state`, `G3-9_learning_candidate_versioned_not_promoted`
- SUPERSEDED (1) `AUTO-1c_pre_approval_reads_SUPERSEDED`
- NOT_RUN (3) `AUTO-3a_same_spine_as_s1`, `AUTO-3b_no_connector_specific_controller`, `AUTO-3c_connector_definition_only`

</details>

### Same-revision explanation

Integration verified H's review-3 archive digest `f3605194756203033fbc5b7d1d79e9c7ed10fc780de33c23fe9c4cfdb0215f2f`, internal file hashes and seven matching preimages against development. Two paths are additions. The private signed SQLite, Web component and Voice text evidence stands. A missing sample cannot distinguish withdrawal from expiry. Preserve explicit uncertainty on both surfaces. Publication of [the composer](https://github.com/cesarbohjr/gravitre-saas-backend/blob/3bda19dea7bf18145d0980c75148a088fe6e2350/.github/workflows/m1-unattended-adaptive.yml#L3-L14) would start both held UPDATE arms. Integration needs an approved window where the entire trigger set is eligible before publishing. Keep signed PostgreSQL, same-revision audible output, device interruption p95 ≤300 ms and signed installed Desktop evidence NOT RUN here. CH-10 still refuses the unsupported audience change with HTTP 422. Plain replanning earns no correction credit.

### Capability dispositions

**NEXUS-LEARN-001 remains open.** The [collector](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51157589955/job/157994090245) at `d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c` / `8024696bf101175a0c132f567b77785dbe290d1a` passed 28/28 controls with zero skips. Before the correction, `test_two_reviewed_modules_share_one_job_without_double_counting` failed with “missing shard binding”. The collector now validates the explicit shared shard, source, job, archive, digest and separate node IDs before counting the job once. Six negative controls retain strict identity. No application change.

Integration verified the [117-entry ZIP](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51157589955/artifacts/17588313461) SHA-256 `ac4893da70fe73fd63525540f9215926d8b2ae676c5a8318646c56b084cbb283` against the [existing manifest](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/ml/genome_coverage_manifest.json) and [pinned references](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/docs/delivery/m1-learning-evidence.json). Each registry-qualified ID joins to its historical callers and rationale, scoped observations, missing evidence and reference records with commit, tree, job, artifact and digest. All 117 retain BLOCKED. Of 14 with observations across ten runs, six match the declared sources, seven have drift and the SLA policy conflicts with an older unwired classification. The other 103 have inventory evidence only. These are evidence counts, independent of the 72 runtime, 27 gated and 18 unwired source classifications.

**Independent scope.** At F, `core_review` accepted six [cluster influence cases](https://github.com/cesarbohjr/gravitre-saas-backend/blob/7f6aa5645f2564465987ef1f5d59041d10ecccee/backend/tests/services/test_nexus_query_clusterer_influence.py) and seven [bandit segment cases](https://github.com/cesarbohjr/gravitre-saas-backend/blob/7f6aa5645f2564465987ef1f5d59041d10ecccee/backend/tests/services/test_bandit_v3_cluster_segment.py). Integration verified all 13 IDs assigned and executed once on [shard 4](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51126216455/job/157884583980) and archive SHA-256 `548522562fe168d67f48892a8305e64b1c13787d7ccbe4c4314a90c1bda97c6c`. All ten declared files matched the reconciliation source. A persisted cluster match plus sufficient scripted evidence changed ModelSelector to reasoning. Insufficient or withheld evidence did not. Revocation removed cached attribution. The segment fallback from v3 to v2 retained `llm:fast`. No fitted-artifact benefit, generic chat change, authenticated multi-tenant outcome or promotion was established.

**Reading the table.** A source link identifies an inspection point only. NOT RUN means no scoped observation in this binding. R requires a matched consumer decision with and without the signal. G retains the documented gate pending authorized proof or a specific owner disposition. U requires the owner to identify the intended effective consumer or approve dormancy or retirement. Every applicable row requires the normal permission, organization, workspace, consent, withdrawal, fallback and outcome checks. Nexus owns runtime verification. Cesar owns scope changes. No new exemption was approved. Keep the [existing F3, F5 and evaluation decisions](#remaining-blockers-and-decisions) in force.

<details>
<summary>All 117 IDs, source anchors, historical observations and first unmet conditions</summary>

| Registry and ID | Source anchor | Prior wiring | Historical run IDs | Missing evidence or retained boundary |
| --- | --- | --- | --- | --- |
| `ml_catalog:intent_classifier` | [task_classifier.py:223](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/task_classifier.py#L223) | gated | 51014461434, 51010527001 | Versioned downstream feedback or owner disposition for this advisory use. |
| `ml_catalog:workflow_anomaly_detector` | [predictive_operations_engine.py:176](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/predictive_operations_engine.py#L176) | gated | 50999826421 | Independent bottleneck adjudication and matched usefulness assessment. Do not translate anomaly scores into warnings or award decision credit. |
| `ml_catalog:workflow_duration_forecaster` | [company_intelligence_orchestrator.py:134](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/company_intelligence_orchestrator.py#L134) | gated | 50572376561, 50999826398 | A pre-execution decision needs independently available features and held-out outcomes. |
| `ml_catalog:workflow_success_predictor` | [company_intelligence_orchestrator.py:416](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/company_intelligence_orchestrator.py#L416) | gated | 50572376561, 50999826398 | A pre-execution decision needs independently available features and held-out outcomes. |
| `ml_catalog:retrieval_ranker` | [company_intelligence_orchestrator.py:220](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/company_intelligence_orchestrator.py#L220) | gated | 50999826421 | Independent relevance labels against the fixed baseline, deployment evidence, tenant controls and the declared adaptive router path. |
| `ml_catalog:query_clusterer` | [knowledge_intelligence_service.py:126](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/knowledge_intelligence_service.py#L126) | gated | 51126216455 | Fitted artifact influence, authenticated multi-tenant readback, downstream decision quality, cost and latency. |
| `ml_catalog:memory_promotion_scorer` | [memory_promotion_service.py:1254](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/memory_promotion_service.py#L1254) | gated | NOT RUN | G · Advisory candidate probability only |
| `ml_catalog:retrieval_memory_learner` | [intelligence_router.py:482](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L482) | unwired | NOT RUN | U · No verified inference caller |
| `ml_catalog:revenue_forecaster` | [predictive_operations_engine.py:129](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/predictive_operations_engine.py#L129) | gated | NOT RUN | G · Forecast slot only |
| `ml_catalog:churn_risk_scorer` | [churn_advisory_service.py:170](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/churn_advisory_service.py#L170) | gated | NOT RUN | G · Suggest-only risk cards |
| `ml_catalog:cf_matrix_factorizer` | [cf_rank_service.py:173](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/cf_rank_service.py#L173) | gated | NOT RUN | G · Heuristic card ranking |
| `ml_catalog:sla_breach_predictor` | [predictive_operations_engine.py:112](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/predictive_operations_engine.py#L112) | unwired | 50999827863 | Policy benefit was measured jointly. Individual model contribution and learning disposition are unproven. |
| `ml_catalog:deal_loss_scorer` | [predictive_operations_engine.py:112](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/predictive_operations_engine.py#L112) | unwired | NOT RUN | U · Missing per-entity inputs |
| `ml_catalog:capacity_forecaster` | [predictive_operations_engine.py:129](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/predictive_operations_engine.py#L129) | gated | 51010527001 | Separate prospective outcome reuse and learning lineage. |
| `ml_catalog:causal_impact_analyzer` | [correlational_causal_context.py:22](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/correlational_causal_context.py#L22) | runtime | NOT RUN | R |
| `ml_catalog:graph_neural_network` | [intelligence_router.py:482](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L482) | unwired | NOT RUN | U · No verified inference caller |
| `ml_catalog:multimodal_router` | [tool_registry.py:1975](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/tool_registry.py#L1975) | gated | NOT RUN | G · Scoped media tool |
| `ml_catalog:active_learning` | [intelligence_router.py:482](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L482) | unwired | NOT RUN | U · No verified inference caller |
| `ml_catalog:meta_learning` | [intelligence_router.py:481](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L481) | unwired | NOT RUN | U · No verified inference caller |
| `ml_catalog:neuro_symbolic` | [decision_service.py:178](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/decision_service.py#L178) | runtime | NOT RUN | R |
| `ml_catalog:agentic_planning` | [decision_service.py:162](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/decision_service.py#L162) | gated | NOT RUN | G · Verified outcome admission alone is insufficient |
| `ml_catalog:world_model` | [decision_service.py:166](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/decision_service.py#L166) | gated | NOT RUN | G · Admitted evidence alone does not prove a decision |
| `ml_catalog:domain_specific_llm` | [tool_registry.py:1959](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/tool_registry.py#L1959) | gated | NOT RUN | G · Department classifier tool |
| `ml_catalog:federated_learning` | [model_catalog.py:190](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/ml/model_catalog.py#L190) | gated | NOT RUN | G · Disabled in registry |
| `ml_catalog:diffusion_model` | [generated_image_tool.py:25](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/generated_image_tool.py#L25) | gated | NOT RUN | G · Private image draft only |
| `ml_catalog:self_supervised_embeddings` | [intelligence_router.py:482](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L482) | unwired | NOT RUN | U · No verified inference caller |
| `router_capability:contextual` | [contextual_understanding_service.py:49](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/contextual_understanding_service.py#L49) | runtime | NOT RUN | R |
| `router_capability:sentiment` | [sentiment_friction_service.py:48](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/sentiment_friction_service.py#L48) | gated | NOT RUN | G · Founder excludes employee sentiment |
| `router_capability:causal` | [intelligence_router.py:487](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L487) | runtime | NOT RUN | R |
| `router_capability:temporal` | [contextual_understanding_service.py:70](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/contextual_understanding_service.py#L70) | runtime | NOT RUN | R |
| `router_capability:relational` | [intelligence_router.py:494](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L494) | runtime | NOT RUN | R |
| `router_capability:adaptive` | [config.py:129](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/config.py#L129) | gated | NOT RUN | G · Conditional adaptive slot |
| `router_capability:predictive` | [model_catalog.py:568](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/ml/model_catalog.py#L568) | gated | NOT RUN | G · Domain and feature dependent |
| `architecture_registry:continuous_feedback_loops` | [intelligence_outcome_coordinator.py:95](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_outcome_coordinator.py#L95) | runtime | NOT RUN | R |
| `architecture_registry:meta_learning` | [config.py:129](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/config.py#L129) | gated | NOT RUN | G · Conditional soft priors |
| `architecture_registry:causal_inference` | [correlational_causal_context.py:22](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/correlational_causal_context.py#L22) | runtime | NOT RUN | R |
| `architecture_registry:external_knowledge_bases` | [research_service.py:78](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/research_service.py#L78) | runtime | NOT RUN | R |
| `architecture_registry:reinforcement_learning` | [objective_capability_composer.py:1338](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/objective_capability_composer.py#L1338) | runtime | 50999826419, 50874713536, 51021905644 | Model selection, neural RL, broader consent and promotion controls are outside these Play tests. |
| `architecture_registry:multimodal_capabilities` | [tool_registry.py:1975](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/tool_registry.py#L1975) | gated | NOT RUN | G · Media analysis tool only |
| `architecture_registry:enterprise_knowledge_graph` | [unified_retrieval_service.py:313](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/unified_retrieval_service.py#L313) | runtime | NOT RUN | R |
| `architecture_registry:event_driven_intelligence` | [tool_service.py:6175](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/tool_service.py#L6175) | runtime | NOT RUN | R |
| `architecture_registry:operational_intelligence_layer` | [agent_intelligence.py:6527](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/operators/agent_intelligence.py#L6527) | runtime | NOT RUN | R |
| `architecture_registry:digital_twin` | [ai_architecture_registry.py:100](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/ai_architecture_registry.py#L100) | unwired | NOT RUN | U · No application importer |
| `architecture_registry:business_digital_twin` | [ai_architecture_registry.py:108](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/ai_architecture_registry.py#L108) | unwired | NOT RUN | U · No application importer |
| `architecture_registry:process_mining` | [standing_investigator_service.py:130](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/standing_investigator_service.py#L130) | runtime | NOT RUN | R |
| `architecture_registry:consensus_engine` | [intelligence_router.py:407](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L407) | runtime | NOT RUN | R |
| `architecture_registry:multi_agent_swarms` | [ai_architecture_registry.py:139](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/ai_architecture_registry.py#L139) | unwired | NOT RUN | U · No application importer |
| `architecture_registry:model_routing` | [model_selector.py:300](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/model_selector.py#L300) | runtime | NOT RUN | R |
| `architecture_registry:synthetic_workforce` | [agent_intelligence.py:807](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/operators/agent_intelligence.py#L807) | runtime | NOT RUN | R |
| `architecture_registry:decision_intelligence` | [intelligence_engine.py:128](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/routers/intelligence_engine.py#L128) | runtime | NOT RUN | R |
| `architecture_registry:autonomous_optimization` | [optimization_suggestions.py:63](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/routers/optimization_suggestions.py#L63) | runtime | NOT RUN | R |
| `architecture_registry:ai_trust_layer` | [chat_intelligence_facade.py:114](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/chat_intelligence_facade.py#L114) | runtime | NOT RUN | R |
| `architecture_registry:hybrid_memory` | [unified_retrieval_service.py:348](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/unified_retrieval_service.py#L348) | runtime | NOT RUN | R |
| `architecture_registry:predictive_operations` | [intelligence_router.py:630](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L630) | runtime | NOT RUN | R |
| `architecture_registry:organizational_memory` | [assistant.py:644](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/routers/assistant.py#L644) | runtime | NOT RUN | R |
| `architecture_registry:tabular_bandit_v2` | [model_selector.py:242](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/model_selector.py#L242) | runtime | NOT RUN | R |
| `architecture_registry:tabular_bandit_v3` | [learning_strategy_keys.py:152](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/learning_strategy_keys.py#L152) | gated | 51126216455 | Actual consumer effect beyond segment choice, verified outcome, consented tenant isolation and approved adapter disposition. |
| `architecture_registry:federated_learning` | [ai_architecture_registry.py:231](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/ai_architecture_registry.py#L231) | gated | NOT RUN | G · Disabled in registry |
| `architecture_registry:world_models` | [model_catalog.py:180](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/ml/model_catalog.py#L180) | gated | NOT RUN | G · Catalog advice only |
| `architecture_registry:generative_agents` | [config.py:926](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/config.py#L926) | gated | NOT RUN | G · Admin diagnostic gate |
| `architecture_registry:agent_protocols` | [ai_architecture_registry.py:259](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/ai_architecture_registry.py#L259) | unwired | NOT RUN | U · No application importer |
| `architecture_registry:ai_os_layer` | [ai_architecture_status_service.py:25](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/ai_architecture_status_service.py#L25) | unwired | NOT RUN | U · Dashboard counts only |
| `architecture_registry:autonomous_research` | [context_assembler.py:97](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/context_assembler.py#L97) | runtime | NOT RUN | R |
| `architecture_registry:continuous_learning` | [ai_architecture_status_service.py:90](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/ai_architecture_status_service.py#L90) | unwired | NOT RUN | U · Status counts only |
| `architecture_registry:rads` | [ai_architecture_registry.py:291](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/ai_architecture_registry.py#L291) | unwired | NOT RUN | U · No application importer |
| `architecture_registry:cognitive_architecture` | [ai_architecture_registry.py:298](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/ai_architecture_registry.py#L298) | unwired | NOT RUN | U · Registry lacks implementing service |
| `learning_layer:outcome_learning_service` | [recommendation_quality_engine.py:50](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/recommendation_quality_engine.py#L50) | runtime | NOT RUN | R |
| `learning_layer:intelligence_evaluation_service` | [admin_intelligence.py:382](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/routers/admin_intelligence.py#L382) | runtime | NOT RUN | R |
| `learning_layer:simulation_service` | [chat_intelligence_facade.py:74](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/chat_intelligence_facade.py#L74) | runtime | NOT RUN | R |
| `learning_layer:training_signal_service` | [admin_intelligence.py:711](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/routers/admin_intelligence.py#L711) | runtime | NOT RUN | R |
| `learning_layer:learning_signal_aggregator` | [outcome_learning_service.py:170](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/outcome_learning_service.py#L170) | runtime | NOT RUN | R |
| `learning_layer:strategy_performance_ledger` | [model_selector.py:242](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/model_selector.py#L242) | runtime | 50999826419, 50874713536, 51021905644 | Model selection, neural RL, broader consent and promotion controls are outside these Play tests. |
| `learning_layer:confidence_calibrator` | [ai_trust_layer.py:234](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/ai_trust_layer.py#L234) | runtime | NOT RUN | R |
| `learning_layer:org_learning_profile_service` | [strategy_performance_ledger.py:475](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/strategy_performance_ledger.py#L475) | runtime | NOT RUN | R |
| `learning_layer:intelligence_outcome_coordinator` | [outcome_tracker.py:55](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/outcome_tracker.py#L55) | runtime | NOT RUN | R |
| `learning_layer:correlational_causal_context` | [intelligence_router.py:681](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L681) | runtime | NOT RUN | R |
| `learning_layer:source_reliability_resolver` | [intelligence_router.py:725](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L725) | runtime | NOT RUN | R |
| `learning_layer:predictive_operations_engine` | [admin_intelligence.py:513](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/routers/admin_intelligence.py#L513) | runtime | 51010527001, 50572376561, 50999827863, 50999826398 | Other domains, benefit attribution and learner contract. |
| `learning_layer:research_monitor_scheduler` | [research_monitor_scheduler.py:19](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/research_monitor_scheduler.py#L19) | unwired | NOT RUN | U · Tick observed, decision effect unresolved |
| `learning_layer:external_knowledge_service` | [research_service.py:78](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/research_service.py#L78) | runtime | NOT RUN | R |
| `learning_layer:platform_intelligence_dedup` | [intelligence_outcome_coordinator.py:64](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_outcome_coordinator.py#L64) | runtime | NOT RUN | R |
| `learning_layer:rl_policy_gate` | [admin_intelligence.py:559](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/routers/admin_intelligence.py#L559) | runtime | NOT RUN | R |
| `learning_layer:long_horizon_policy_service` | [admin_intelligence.py:557](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/routers/admin_intelligence.py#L557) | runtime | NOT RUN | R |
| `learning_layer:agent_memory_conflict_detection` | [agent_memory_service.py:603](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/agent_memory_service.py#L603) | runtime | NOT RUN | R |
| `orchestration:intelligence_router` | [agent_intelligence.py:3568](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/operators/agent_intelligence.py#L3568) | runtime | 51014461434, 51010527001, 50572376561 | Per-capability matched quality, cost and latency controls. |
| `orchestration:task_classifier` | [agent_intelligence.py:3456](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/operators/agent_intelligence.py#L3456) | runtime | 51014461434, 51010527001 | Versioned downstream feedback or owner disposition for this advisory use. |
| `orchestration:context_assembler` | [intelligence_router.py:294](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L294) | runtime | NOT RUN | R |
| `orchestration:model_selector` | [intelligence_router.py:345](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L345) | runtime | NOT RUN | R |
| `orchestration:agent_selector` | [intelligence_router.py:833](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L833) | runtime | NOT RUN | R |
| `orchestration:tool_connector_selector` | [intelligence_router.py:834](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L834) | runtime | NOT RUN | R |
| `orchestration:risk_approval_evaluator` | [agent_intelligence.py:5527](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/operators/agent_intelligence.py#L5527) | runtime | NOT RUN | R |
| `orchestration:explanation_generator` | [explainability_engine.py:23](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/explainability_engine.py#L23) | runtime | NOT RUN | R |
| `orchestration:confidence_scorer` | [intelligence_router.py:735](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_router.py#L735) | runtime | NOT RUN | R |
| `orchestration:outcome_tracker` | [agent_intelligence.py:6897](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/operators/agent_intelligence.py#L6897) | runtime | NOT RUN | R |
| `orchestration:learning_feedback_loop` | [memory_promotion_service.py:632](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/memory_promotion_service.py#L632) | gated | NOT RUN | G · Tracked feedback does not establish accepted credit |
| `orchestration:intelligence_orchestrator` | [agent_intelligence.py:5306](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/operators/agent_intelligence.py#L5306) | runtime | NOT RUN | R |
| `orchestration:chat_intelligence_facade` | [agent_intelligence.py:3463](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/operators/agent_intelligence.py#L3463) | runtime | NOT RUN | R |
| `orchestration:context_prioritization_engine` | [intelligence_orchestrator.py:555](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_orchestrator.py#L555) | runtime | NOT RUN | R |
| `orchestration:conversation_memory_engine` | [intelligence_orchestrator.py:246](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_orchestrator.py#L246) | runtime | NOT RUN | R |
| `orchestration:execution_confidence_engine` | [intelligence_orchestrator.py:582](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_orchestrator.py#L582) | runtime | NOT RUN | R |
| `orchestration:conversational_planning_engine` | [intelligence_orchestrator.py:627](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_orchestrator.py#L627) | runtime | NOT RUN | R |
| `orchestration:specialist_reasoning_engine` | [intelligence_orchestrator.py:286](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_orchestrator.py#L286) | runtime | NOT RUN | R |
| `orchestration:recommendation_quality_engine` | [intelligence_orchestrator.py:751](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_orchestrator.py#L751) | runtime | NOT RUN | R |
| `orchestration:business_signals_engine` | [intelligence_orchestrator.py:445](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_orchestrator.py#L445) | runtime | NOT RUN | R |
| `orchestration:agent_knowledge_assignment_service` | [intelligence_orchestrator.py:292](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_orchestrator.py#L292) | runtime | NOT RUN | R |
| `orchestration:agent_knowledge_provenance_service` | [agent_knowledge_assignments.py:195](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/routers/agent_knowledge_assignments.py#L195) | runtime | NOT RUN | R |
| `orchestration:agent_knowledge_sync_service` | [agent_knowledge_assignments.py:170](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/routers/agent_knowledge_assignments.py#L170) | runtime | NOT RUN | R |
| `orchestration:agent_capability_profile_service` | [agent_knowledge_assignments.py:185](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/routers/agent_knowledge_assignments.py#L185) | runtime | NOT RUN | R |
| `orchestration:advisor_mode_engine` | [intelligence_orchestrator.py:615](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_orchestrator.py#L615) | runtime | NOT RUN | R |
| `orchestration:explainability_engine` | [intelligence_orchestrator.py:595](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_orchestrator.py#L595) | runtime | NOT RUN | R |
| `orchestration:operational_intelligence_layer` | [intelligence_orchestrator.py:234](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/intelligence_orchestrator.py#L234) | runtime | NOT RUN | R |
| `orchestration:predictive_context_loader` | [operational_intelligence_layer.py:35](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/operational_intelligence_layer.py#L35) | runtime | NOT RUN | R |
| `orchestration:working_memory_profile` | [operational_intelligence_layer.py:50](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/operational_intelligence_layer.py#L50) | runtime | NOT RUN | R |
| `orchestration:context_distiller` | [operational_intelligence_layer.py:63](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/operational_intelligence_layer.py#L63) | runtime | NOT RUN | R |
| `orchestration:tool_result_summarizer` | [chat_connector_execution_service.py:4825](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/chat_connector_execution_service.py#L4825) | runtime | NOT RUN | R |
| `orchestration:reflection_loop_service` | [operational_intelligence_layer.py:77](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/operational_intelligence_layer.py#L77) | unwired | NOT RUN | U · Chat invocation without proven influence |
| `orchestration:self_healing_advisor` | [operational_intelligence_layer.py:95](https://github.com/cesarbohjr/gravitre-saas-backend/blob/d6b41c9c09c3e585afacd4d9ccbe7c0db5419e5c/backend/app/services/operational_intelligence_layer.py#L95) | unwired | NOT RUN | U · Advice without proven influence |

</details>

<details>
<summary>Source reconciliation for the original citations</summary>

From `dbd6790907d8e79e516f1768941d9696c1ad2b3a` / `430e9ab96464171617c1e3a57814f08b5eb28d83` through `3bda19de`, 370 citations resolve to 278 unique anchors across 76 files. Nine changed files affect 22 IDs. Among 73 unique references in those files, 41 stayed put, 31 shifted and one changed behavior. This check concerns source citations, separate from the seven historical observation drifts.

- `app/routers/admin_intelligence.py` 948→966, 871→889, 883→901, 919→937, 621→639, 693→711, 576→594, 525→543, 541→559, 591→609, 539→557, 580→598, 557→575, 579→597
- `app/services/advisor_mode_engine.py` 63→80, 171→188
- `app/services/business_signals_engine.py` 407→416
- `app/services/intelligence_orchestrator.py` 662→670, 777→785, 630→638, 743→751
- `app/services/ml_upgrade_service.py` 203→192, 129→118, 146→135, 72→changed, 181→170
- `app/services/objective_capability_composer.py` 1234→1338
- `app/services/task_classifier.py` 224→223, 229→228, 139→138
- `app/services/tool_service.py` 5179→5189, 6133→6175

F4 replaced the profile load at line 72 with an existing adaptation eligibility check. Upgrading a model cannot opt a workspace in. Preserve the [independent scoped review](branch-consolidation-20261216/README.md#f4-hosted-backend-and-independent-finding-review) on `4eaf8d5ba55f5eeb55a6a80535353017d91d739a` / `277ced59195455ecb212522f5550977b18bf6189`, [three signed controls](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50662468266/job/156328109203#step:10:1), [artifact 17380892580](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50662468266/artifacts/17380892580). No additional use of profile weights is authorized.

</details>

### F7 second registration and unscored verification

The original workflow targeted indices 478–557, already spent. Keep A and all old markers unchanged. Integration registered [R2](https://github.com/cesarbohjr/gravitre-saas-backend/blob/e6046bfceadabee115a27a4fce061eb0437eda3f/docs/delivery/m1-f7-protocol-r2.md) at `e6046bfceadabee115a27a4fce061eb0437eda3f` / `17841d4e2ab78b17dd28fa4b23016b8c22b2782f` before scoring. The baseline still warns once when 0 < minutes remaining ≤60. Preserve the locked earlier-warning policy, chronological exclusion, independent lifecycle labels and abstention controls. Require no additional misses or false alerts and a strict improvement in misses, false-alert rate or mean warning lead across breaches. No retuning.

**PASS for unscored inputs and replay only.** At `3bda19dea7bf18145d0980c75148a088fe6e2350` / `bc15218bd8b7d66e93647c51753ccac208cc7457`, [51158658938](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51158658938/job/157997804442) passed `test_disagreements` and `test_registered_ticket_warning` with zero skips. Integration verified [17591040074](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51158658938/artifacts/17591040074), ZIP SHA-256 `20591a0ae81a56b76354dd41b7915e926e253dfb3cdb3530a7e814da5df7f07c`. For tickets 571–650 and excluded controls 651–663, all 80 decisions matched the source ticket, scope, timestamps and original deadline, with 80 SQL records, 80 distinct traces and 80 exact replays. Decisions SHA-256 `bf24f0f511ebd4e5cf3d0c54112c62f9697181265a948ca88e7210a4f6a9522e`. No evaluation labels or scores in this evidence. `core_review` accepted this scope independently.

**Provenance limit.** The archived `protocol.sha256` still names the original protocol. Verify the R2 file at the parent directly against field two of [the scratch marker](https://github.com/cesarbohjr/gravitre-saas-backend/blob/3bda19dea7bf18145d0980c75148a088fe6e2350/docs/delivery/m1-f7-r2-scratch.lock). Integration verified SHA-256 `5b346d20683e2cb6b335db65e7eccdf47a5380d40e5bc4597bae94910d9ff43e` and all 13 pinned inputs.

**Final evaluation NOT RUN.** Reserve 664–743 and controls 744–756. Input SHA-256 `446f3095a50a49c5d652224707b05dc8afc5fae99d8c678748fd4c52786db790`. No final marker added. Only add the first final marker on an eligible common build after verifying the parent, all inputs and every co-trigger. Require independent label reconstruction, trace and score review. A changed pin stops evaluation. Real-world efficacy remains DEFERRED.

### Decision required before qualification

Nexus needs a consumer-level verdict for each open ID. For F3, apply the [founder decision](#f3-workspace-opt-in-decision) below. The [F3 finding](branch-consolidation-20261216/README.md#L7121-L7126) identifies aggregate reads in confidence calibration, selector ledger and profile inputs, and source reliability. It does not establish that every read checks consent. The decision alone does not establish enforcement. Integration must also obtain an eligible trigger window for the composer and the registered journeys without running held work. The [code-health evidence and owners](m1-code-health-register.md#code-health-evidence-crosswalk--2026-12-22) remain separate from production acceptance. Submit one complete build to `core_review` only after the missing engineering and verified same-run requirements are satisfied. No final verdict requested.

### F3 workspace opt-in decision

**DECIDED · enforcement unverified.** On 2026-12-22 at 20:27 UTC Cesar selected “Require explicit opt-in (recommended)” in ChatGPT. This resolves the prior NEXUS-LEARN-001 F3 scope question. Private-outcome aggregates may influence confidence calibration, selection or source reliability only with explicit current opt-in for the same workspace. No cross-workspace sharing. Missing, unavailable or withdrawn consent requires neutral fallback, including on warm paths. Keep all individual gates intact and production learning off.

Integration owns the implementation and synthetic consumer checks. Independent review remains separate. This entry records policy only and grants no runtime authority or acceptance credit.

### F3 private consumer verification

**Local PASS in scope · NOT INTEGRATED.** Decision and base [`b5d2538642725117547115621075bedbf00baaa2`](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b5d2538642725117547115621075bedbf00baaa2/docs/delivery/m1-gap-ledger.md#f3-workspace-opt-in-decision) / tree `4052b44a6cf7ca2b6bb30caa567af77f20ad6bc0`. Private patch SHA-256 `77aafe19f65fa2339077cb173756d6cd5f60b010d4a7fe250ad143d8767e0582`. Review archive SHA-256 `2cd55619d4d44685cf5d59d01c9aca9f678478140d067190b82c1382b08125ec`. Integration verified the original Git blobs, syntax and exact postimages after applying the patch to clean scratch files. No product source changed on development.

The [workspace route](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b5d2538642725117547115621075bedbf00baaa2/backend/app/routers/settings.py#L1188-L1196) uses the organization. The [profile service](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b5d2538642725117547115621075bedbf00baaa2/backend/app/services/org_learning_profile_service.py#L75-L102) records a reason and activation time. The proposed reader checks that exact organization on each use, requires literal true, manual reason, valid current activation time and no disabled or revoked marker. A global setting, prior automatic upgrade or model-training approval alone grants no influence. This covers ordinary organization-level signals only. Keep the separately scoped planner and verified Play gates intact.

| F3 consumer on the original source | Observed before correction | Local behavior after correction |
| --- | --- | --- |
| [Confidence](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b5d2538642725117547115621075bedbf00baaa2/backend/app/services/confidence_calibrator.py#L23-L43) through [scoring](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b5d2538642725117547115621075bedbf00baaa2/backend/app/services/confidence_scorer.py#L54) | 1.15 with no opt-in | 1.0 neutral. Explicit opt-in produces 1.15. Withdrawal prevents a cached multiplier from returning. |
| [Model selection](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b5d2538642725117547115621075bedbf00baaa2/backend/app/services/model_selector.py#L199-L283) from [the shared router](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b5d2538642725117547115621075bedbf00baaa2/backend/app/services/intelligence_router.py#L345) | Private ledger changed the tier, preferred provider and internal model without opt-in | Unconsented requests retain the baseline and policy checks. Eligible synthetic evidence can change the preference. A changed enrollment during the read discards it. |
| [Source reliability](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b5d2538642725117547115621075bedbf00baaa2/backend/app/services/source_reliability_resolver.py#L29-L96) from [intelligence](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b5d2538642725117547115621075bedbf00baaa2/backend/app/services/intelligence_router.py#L725) and [research](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b5d2538642725117547115621075bedbf00baaa2/backend/app/services/research_service.py#L246) | Mixed-source average 0.75 with no opt-in | 0.60 on typed defaults, 0.75 with opt-in, 0.60 after withdrawal. |
| [Retrieval ordering](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b5d2538642725117547115621075bedbf00baaa2/backend/app/services/rag_service.py#L155-L178) | First document stayed B after withdrawal | Enrollment-specific cache key. The neutral order puts A first, including withdrawal during cache-hit accounting. |

**Local evidence.** Python 3.12, isolated source subset, in-memory synthetic settings and outcomes. Ten initial failures. Three existing positive controls then failed until their synthetic profiles explicitly opted in. All original expected scores and choices remain unchanged. The first independent review withheld the cache-hit case. `test_rag_warm_order_does_not_outlive_opt_in[True]` reproduced B instead of A when withdrawal happened inside `record_hit`. Rechecking the same enrollment after that await resolved it. `core_review` accepted that specific correction by read-only source and test review without rerunning it.

- 24 passed, zero skips in 3.34 s. Fourteen cases in `tests/services/test_f3_private_aggregate_opt_in.py`, six in `test_nexus_query_clusterer_influence.py`, two Phase A confidence and two Phase B source controls. Covers opted-in, absent, other organization, withdrawal, unreadable settings, global-only, malformed and legacy states.
- Separately, `test_retrieval_ranker_consent_changes_same_candidate_order` passed in 4.16 s with aggregate opt-in fixed while ranker training consent changed. Local settings fixture only. No provider or background training executed. The PostgreSQL/Redis ranker probe has a draft fixture adjustment and was NOT RUN.

**Remaining condition.** The earlier [F4 review](branch-consolidation-20261216/README.md#nexus--2026-12-20--review-of-cesarjr-f4-upgrade-consent-4eaf8d5ba) found no production caller of the manual opt-in writer. The synthetic marker proves reader behavior only. No signed enrollment ingress, live tenant, latency, full learning scope or M1 verdict is established. Publishing these paths would start [full sharded regression](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b5d2538642725117547115621075bedbf00baaa2/.github/workflows/m1-backend-sharded-health.yml#L3-L6), static, startup and [Nexus historical provenance](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b5d2538642725117547115621075bedbf00baaa2/.github/workflows/m1-nexus-provenance.yml). Integration must verify an eligible publication window and complete the affected hosted checks before claiming implementation on development. Preserve all 117 gates and production learning OFF.

### F3 signed workspace verification

**NEXUS-LEARN-001 F3 · local PASS in scope · NOT INTEGRATED · 2026-12-22.** Integration tested a private delta on development `e2f4a8727022a3dbb2692d4e648d51e63ea27069` / tree `e628625b5aff565d9c4a084b45aec1dcf979d784`. The [explicit opt-in decision](#f3-workspace-opt-in-decision) stands. This supersedes the proposed manual profile marker in the prior private patch. Neither training approval nor a manual adaptive-learning profile supplies F3 consent. No production learning or capability activation.

| Check | Observed result |
| --- | --- |
| Signed settings ingress | FAIL before correction. PATCH /api/settings/workspace returned HTTP 200 and ignored `privateOutcomeOptIn: true`. The corrected route uses the existing settings permission and a strict boolean, saves the workspace, actor and time, and reads back the choice. Repeats produced no extra transition audit. |
| Stale settings save | Independent `core_review` initially withheld. Reproduced a stale profile update restoring all three private influences after withdrawal. The proposed nullable `organizations.private_outcome_consent` column isolates the choice from preference replacement. The signed writer compares the previous value on update. No backfill. |
| Same query and synthetic outcomes | On opt-in the multiplier moved from 1.0 to 1.15, the tier from standard to reasoning, source B from 0.55 to 1.0 and retrieval from A to B. The other workspace remained neutral even with its own opt-in and no evidence. A Redis hit was verified. Withdrawal restored the original defaults and re-enrollment used a distinct cache entry. |
| Two sessions | A separate SQL connection read the old preferences. Signed withdrawal committed through PostgREST, then the SQL connection saved its stale document. The unrelated profile update persisted. GET still returned false and all consumers stayed neutral. The reviewer accepted the stale-save correction by read-only source and assertion review, without a separate test run. |

**Focused local verification.** Python 3.12.16, PostgreSQL 16.2, PostgREST 16.6 and Redis 6.2.14. 27 passed, zero skipped in 12.39 seconds. In `backend/tests`, `db/f3_workspace_probe.py::test_signed_workspace_aggregate_lifecycle` (1), `services/test_f3_private_aggregate_opt_in.py` (19), `db/ranker_loopback_probe.py` (2), `routers/test_settings_workspace_and_approval_rules.py` (5). Signed synthetic JWT through FastAPI TestClient with the registered router, disposable schema and loopback services. SQL readback covered both audit tables. Retrieval inputs and model guidance were synthetic. No hosted or managed run.

**Recoverable evidence.** Private review file `Gravitre-F3-signed-e2f4a872-review.zip` delivered to Cesar, ZIP SHA-256 `3a4d95cbcb22fa15c658a4e6d7c7528b13431e9e00f7ffc51842423340cad581`, patch SHA-256 `5d34629a292fb662d69e353d6b3ba542b56d4edaa6a542b14988dca04f69034b`. All 14 postimages verified by clean patch application against pinned source blobs. Apply only to the stated base or a reconciled successor, without layering the earlier private patch. No product files published.

**Publication condition.** The SQL addition matches [unattended S1, S2 and comparison](https://github.com/cesarbohjr/gravitre-saas-backend/blob/e2f4a8727022a3dbb2692d4e648d51e63ea27069/.github/workflows/m1-unattended-adaptive.yml#L6) and [consolidated migration replay](https://github.com/cesarbohjr/gravitre-saas-backend/blob/e2f4a8727022a3dbb2692d4e648d51e63ea27069/.github/workflows/m1-consolidated-migration-qualification.yml#L5). Backend changes also select [ten shards](https://github.com/cesarbohjr/gravitre-saas-backend/blob/e2f4a8727022a3dbb2692d4e648d51e63ea27069/.github/workflows/m1-backend-sharded-health.yml#L5), startup, static and [historical Nexus checks](https://github.com/cesarbohjr/gravitre-saas-backend/blob/e2f4a8727022a3dbb2692d4e648d51e63ea27069/.github/workflows/m1-nexus-provenance.yml). Integration must confirm an eligible same-build run with no held work and the additive schema review before landing together. Full migration replay, hosted verification, final Gate 4 review and M1 remain open.

## Private candidate review 00481dd5

**2026-12-22 · WITHHOLD · NOT INTEGRATED.** Integration owns implementation. The existing independent reviewer `core_review` accepted the focused local F3 lifecycle and two storage cases only. The reviewer withheld M1 on this exact private commit and tree because Gates 1–4 lack hosted evidence. Cesar’s acceptance remains outstanding. No deployment, activation or hosted run.

| Object | Commit | Tree | Relation |
| --- | --- | --- | --- |
| Verified development | `af2976a12744ce6c8dd295f82ad19d1ee866726c` | `5158ca9582b81393acb771c4e72de1fa28a120ab` | Source before this records-only update |
| Private candidate | `00481dd515d8a32bedb3746659e016c3e1e042b5` | `eeb92f3c806594e94aa0bb1f666bb86ad7c5a7b6` | 14 F3 files and nine reviewed explanation files over development |
| Neutral application rollback | `4097d5069acee9f035df6edbc0106674764b3e5b` | `ecc8e9804b7f573d51975073b79e6cc94271d54c` | Candidate plus only `backend/app/services/org_learning_profile_service.py`. Keep the field and authorized settings route. Ignore private outcomes even when consent is true. |

**First unmet condition · NEXUS-LEARN-001 F3.** Core and Integration need the canonical disposable migration replay and signed lifecycle on an eligible hosted source. The [replay job](https://github.com/cesarbohjr/gravitre-saas-backend/blob/af2976a12744ce6c8dd295f82ad19d1ee866726c/.github/workflows/m1-consolidated-migration-qualification.yml) checks out its event source and cannot select these unpublished objects. Both the SQL path and composer select [signed-in-s2](https://github.com/cesarbohjr/gravitre-saas-backend/blob/af2976a12744ce6c8dd295f82ad19d1ee866726c/.github/workflows/m1-unattended-adaptive.yml) including held `update-approve` and `update-recover`. The composer also selects [signed-replan](https://github.com/cesarbohjr/gravitre-saas-backend/blob/af2976a12744ce6c8dd295f82ad19d1ee866726c/.github/workflows/m1-nexus-saved-decision.yml) with the comparison preflight. Do not push product files under these triggers. Integration needs a reviewed, authorized isolated runner that verifies both source trees and runs the full replay and signed checks without dispatching held work. Publication separately requires a permitted trigger set. Reconcile against the new head before landing and collect final grades at the actual integrated SHA and tree.

**Local PASS · F3.** Preserved the original 27 passes and additive upgrade review. F3-only projected trees were `e847f02e33d90de20a7b0f784e14cf56e2ffd58d` and `155a1e8f52e43d2e2188ae8ce1dde7bff6e7ea93`. On the combined private pair, `check_pair.py` verified clean and populated minimal PostgreSQL schemas, unchanged prior settings, NULL as opted out, signed workspace updates, PostgREST filters on all three private aggregate sources, withdrawal in A with B still personalized, and a three-process rollback and restore on the same database and Redis. The first fixture expected a cache miss for A after warming its neutral entry. The correction requires a hit for A and a miss for B on rollback. Zero private reads and learned-weight calls on rollback and restore. Both withdrawals and exact audit counts (2 and 4) survived with both old personalized cache entries live. Full migration chain NOT RUN.

**NEXUS-DG-001 / P27-07.** Local PostgreSQL `test_storage_revision[unknown]` passed. `[below-floor]` first lacked the pinned pack builder and passed on its own after staging that dependency. Both proved the predecessor and current revision, 5 to 4 eligible samples, bounded explanation and unchanged rereads on a minimal schema. Neither attributes withdrawal or expiry. The signed `test_http_saved_revision` attempt failed before acceptance. The local source lacked `app.services.objective_research_confirmation`. Use a complete authorized checkout. Signed PostgreSQL through Web, Voice text and audible delivery remain unverified on this pair. Preserve the earlier [SQLite and component evidence](#same-revision-explanation) separately. No model benefit claimed.

**Review packet.** Private file `Gravitre-M1-private-00481dd5.zip`, SHA-256 `6d51a2cc99de12a864ae401d3ad23ddf7edcb6255fa9222185de313d06de92bc`, contains the two ref-free commits, which depend on the verified base, local evidence, trigger list and criterion-level reconciliation. Pack SHA-256 `b27b4204f4a8628a6f7804d9db7ad2dc08625f999d2a70aae494bd7b6cf4f364`. The [existing matrix](#m1-closure-matrix--2026-12-22) supplies the historical pins and artifacts for 47 requirements and handoffs, 35 crash grades and 117 capabilities. Hosted runs and artifacts for the private pair are absent.

| Requirement | Disposition and outstanding work |
| --- | --- |
| G1, AUTO-1–6, G3-1–10 | NOT RUN here. Preserve the 18 green workflows and [independent WITHHOLD](#m1-independent-review-on-dfb12c0f) on dfb12c0f. Its crash conjunction failed with 31 passes, three AUTO-3 items not run and one superseded. Require one eligible unattended run with the original comparison and genuine later contribution. |
| F7 | NOT RUN here. The accepted 80-ticket test stays spent at its original source. Keep the [R2 holdout](#f7-second-registration-and-unscored-verification) sealed pending eligible final source and independent label and trace review. Real efficacy DEFERRED. |
| NEXUS-LEARN-001 | No status changes. The 72 with runtime references, 27 gated and 18 unwired still need individual acceptance or authorized disposition. No capability activation. |
| NEXUS-DG-001 | Keep 50874713536 at 454a28c8 only. Require the model contribution, approved action, receipt, independent outcome credited once and measured later benefit or safer fallback against control. Three-way quality, calibration, latency, resources, cost, consent, isolation and controlled promotion and rollback remain open. |
| Code health and 43 findings | Preserve all 55 register rows and 43 original criteria. ECO-001 stays consolidated into ECO-002. No release credit or new closure. CH-47/48 and dedicated live-provider acceptance remain deferred. |


## Local qualification 00481dd5

**2026-12-22 · M1 WITHHOLD · NOT INTEGRATED.** The existing independent reviewer `core_review` reviewed the retained local results and accepted the bounded checks below. No owner acceptance. This updates the [private candidate review](#private-candidate-review-00481dd5) and [closure matrix](#m1-closure-matrix--2026-12-22) without changing their historical grades.

The original `Gravitre-M1-private-00481dd5.zip` matched SHA-256 `6d51a2cc99de12a864ae401d3ad23ddf7edcb6255fa9222185de313d06de92bc`. Verified 25 listed files, 68 packed Git objects and both parent links against complete development source. The complete candidate has 14,792 tracked files. Private result supplement `Gravitre-00481dd5-local-results.zip` SHA-256 `9042bee2d518663ce51889bc11f1200871d65488f91877d612e2d9910fd9c24c` includes the protocol, raw measurements, signed checks, audio output, failure and correction. No hosted run ID.

| Identity | Commit | Tree |
| --- | --- | --- |
| Development at preflight, docs only since parent | `b2a9da974b421e35f55cbebb64e9c50e4326ad72` | `64709cbaaf752bdee97194c2ffa565ff07905196` |
| Source parent | `af2976a12744ce6c8dd295f82ad19d1ee866726c` | `5158ca9582b81393acb771c4e72de1fa28a120ab` |
| Candidate | `00481dd515d8a32bedb3746659e016c3e1e042b5` | `eeb92f3c806594e94aa0bb1f666bb86ad7c5a7b6` |
| Neutral rollback | `4097d5069acee9f035df6edbc0106674764b3e5b` | `ecc8e9804b7f573d51975073b79e6cc94271d54c` |

| Requirement | Local evidence and verdict | First remaining condition and owner |
| --- | --- | --- |
| NEXUS-LEARN-001 F3 | Preserve 27 local passes and reviewed upgrade, opt-out default, withdrawal, restart and warm rollback at their original scopes. Only `org_learning_profile_service.py` differs on rollback. | NOT RUN hosted. Core and Integration need full disposable migration replay and the signed lifecycle on eligible hosted source. |
| NEXUS-DG-001 / P27-07 signed explanation | PASS in local fixtures. Complete source resolved the missing import. `test_http_saved_revision[below-floor,unknown]` 2/2 with signed HTTP and independent SQL. `test_signed_browser_audio[below-floor,unknown]` 2/2 in Chromium after locating the installed browser. The actual Goal view bundled separately, Voice tool and renderer agree with revision 2. In the confirmed case the count went from five to four. The reason for the drop was unknown. In the other case the reason for revision was unknown. Neither infers withdrawal or expiry. | Front and Voice need eligible hosted application evidence. Disposable PG used a minimal schema and a synthetic identity. Preserve SQLite separately. |
| Voice speech | PASS offline. Flite synthesized the verified text. Real-time Chromium playback of 24 kHz PCM recorded active then drained, with output tap correlation above 0.99999999998 on both clips. See `realtime.log`, `below-floor.json` and `unknown.json`. | NOT RUN here for live synthesis, Pipecat, physical audibility or device interruption p95 ≤300 ms. Voice owns separate device evidence. |
| NEXUS-DG-001 / Freshservice | PASS in synthetic scope. `test_signed_freshservice_trigger_measures_and_replans_once` checked the approved action and receipt, later same-source read, one target vote linked to the original recommendation and revision, one below-target successor at 1/3 and no duplicate on replay. `test_signed_freshservice_trigger_without_source_cannot_credit` kept the receipt with zero credit or successor. | Nexus needs an eligible model contribution and a better or safer later saved decision against the frozen control. The vote has no decision ID. One progress revision cannot prove benefit. |
| CH-21 | Independent bounded measurement accepted. [Matched observations](m1-code-health-register.md#ch-21-private-candidate-00481dd5) include the higher p95 and p99. | Integration needs final-build review. No attribution of the slowdown or general capacity claim. |

**Fixture correction.** `lineage.xml` records one PASS and one FAIL. The second disposable database reused connector IDs inside the process-wide 20-second health cache and the expected health read never reached its peer. Private `fixture.patch` SHA-256 `6e1de4c87ebe926c62f54fdd7654d1812212acbd77ba8ad5245a4b8c166c5b8a` isolates the cache per probe and preserves it within each journey. Same order and assertions in `correction.xml`, 2 passed with 5 warnings. The patch changes only a test copy. Product and original tests on the candidate remain unchanged. Integration must include the test fix on an eligible source before crediting hosted coverage.

**First action.** The [migration bootstrap](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b2a9da974b421e35f55cbebb64e9c50e4326ad72/scripts/ci/qualify-msp-first-client.sh#L3-L11) requires GitHub-hosted development and HEAD equal to the event SHA. It cannot qualify the private pair. Publishing the candidate delta selects `signed-in-s2` with held `update-approve` and `update-recover`, and `signed-replan` with the held comparison preflight. Cesar and the CI owner must approve an isolated qualification route preserving source identity and excluding held work. Integration can then reconcile development without force and grade the resulting exact commit and tree. No workflow, product publication, permission change or activation here.

Gates 1–3 and AUTO-1–6 remain NOT RUN on this pin. Preserve the 18 green workflows on dfb12c0f, the accepted comparison on 454a28c8 and the spent synthetic F7 cohort only on their own pins. R2 remains sealed. Real F7 efficacy is DEFERRED. Gate 4 still requires dispositions on the 117 capabilities, the matched three-way quality, calibration, latency, resource and cost evidence, consent and isolation, controlled promotion and rollback, and complete code-health review. No 43-finding release status changed.

## Decision contribution and tail latency 00481dd5

**2026-12-22 · NEXUS-DG-001 synthetic benefit FAIL · CH-21 OPEN · M1 WITHHOLD.** The designated independent reviewer `core_review` read the retained evidence and confirmed the decision change, failed benefit comparison and limits of the performance trace. No owner acceptance. Builds and earlier passes remain as recorded in [local qualification](#local-qualification-00481dd5). No candidate publication or CI dispatch.

| Source | Commit | Tree |
| --- | --- | --- |
| Development before records | `51069a964a675d2894199e312d6dbada74051be9` | `2b8966f822dc9fba95ee0ce5a35efbf7fb915fd5` |
| Private candidate | `00481dd515d8a32bedb3746659e016c3e1e042b5` | `eeb92f3c806594e94aa0bb1f666bb86ad7c5a7b6` |
| Private fallback | `4097d5069acee9f035df6edbc0106674764b3e5b` | `ecc8e9804b7f573d51975073b79e6cc94271d54c` |

Private supplement `Gravitre-00481dd5-decision-and-tail.zip` SHA-256 `7e60def60a198431feff083cb84cdfbcb3ef3a0e97a8e77c347175271500b958`. Registration `contribution/registration.md` SHA-256 `c2a975268e36690ba63ee56e6bb5be1a2ca581676e0085b0c1def4f299d0a07c` was frozen locally before execution. The signed PostgreSQL test `test_contribution` used the [existing ordinary harness](../../scripts/ci/qualify_revenue_pairs.py) with fresh records, offline network guard, synthetic decision and source times separate from real PostgreSQL insert times, both installed Plays and the five-sample floor. No direct learning inserts, live provider, held study or production change. Local fixture artifacts are distinct from hosted grades.

**G3-9/10 and NEXUS-DG-001.** The verified-play-ranking/v1 empirical win-rate policy contributed to the signed choice. Off selected Pipeline Progression. On selected Stalled Deal Recovery after five verified Pipeline outcomes (2/5). Original revision `0705e79b-fd73-5837-80ed-c127c7b137e0`, decision `98f846b9-5d78-5727-b937-97e898be1392`, run `17d92728-f2e7-45a9-a6c0-131d8cda7ce5` and receipt `c43df531-471e-429b-b4b4-c92ee739a038` joined to source 9510106, verified result `3e32e7e5-211a-4ce9-a1dc-e9268dff45cd` and vote `5d751c04-a33d-5ce4-a72f-4c5ec7195c23`. This join spans the stored plan, Play metadata, receipt and measurement. With the last result still pending, Pipeline ranked first at 2/5 apiece. One independent win moved Stalled to 3/6. The later saved choice used the additional shadow ID. Replay retained the same records. The sealed action changed only the next step. The independent source closed both records later.

| Held-out pair | Reuse off · selected deal / verified USD | Reuse on · selected deal / verified USD |
| --- | --- | --- |
| 0 | 9520000 / 1,000 | 9520001 / 0 |
| 1 | 9520002 / 0 | 9520003 / 1,000 |
| 2 | 9520004 / 0 | 9520005 / 1,000 |
| 3 | 9520006 / 1,000 | 9520007 / 0 |

**First failed assertion.** All eight signed selections, separate approvals, single effects and receipts locked before labels. No sibling start or replay duplicate. `contribution/first.jsonl` SHA-256 `be2eaa8051d9f3f1417da7d8838327aedd42d2153bf192fd2067ab0921578b87`. `first.xml` records one failure at `test_contribution.py:185`. The success criterion required strictly greater verified selected revenue. Both arms had two wins, two losses and USD 2,000. No safer fallback. This cohort is spent. No change to the earlier [four-pair result](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50874713536) on 454a28c8. Nexus needs an independently justified signal or decision improvement and a fresh preregistered evaluation. Never tune or select another seed on this result. No inference about other models or actual sales uplift.

**CH-21.** [Retained tails and diagnostic trace](m1-code-health-register.md#ch-21-tail-investigation-00481dd5). The probe localized elapsed time inside and outside client SQL calls. It established no product regression cause. Slower p95 and p99 remain open.

**First hosted prerequisite · NEXUS-LEARN-001 F3.** Integration checked the 166 workflow definitions. Development changed only seven delivery documents since the private parent. The [migration job](../../.github/workflows/m1-consolidated-migration-qualification.yml) accepts no private source and its [bootstrap](../../scripts/ci/qualify-msp-first-client.sh#L3-L11) requires hosted development HEAD equal to the event SHA. No registered job imports this private pair and runs the signed lifecycle. Direct publication selects [signed-in-s2](../../.github/workflows/m1-unattended-adaptive.yml#L13-L20) including held update-approve and update-recover and [signed-replan](../../.github/workflows/m1-nexus-saved-decision.yml#L12-L22) including the held preflight. NOT RUN. Cesar and the CI owner need to approve a dedicated isolated qualification mode under the existing migration workflow. Core and Integration must bind the verified input archive, source parent, both Git trees and runner separately, run full scratch replay, upgrade, default-off, scoped opt-in, withdrawal, restart and warm rollback checks, and export the actual identities. Retain the current event-identity check for final certification. Private evidence alone cannot discharge it. Reconcile development without force and grade the resulting source only when held work is isolated. No workflow changes here.

Keep the [closure matrix](#m1-closure-matrix--2026-12-22) open, including capability dispositions, three-way evaluation, staged promotion and rollback, and same-build Gates 1–4. Preserve F7 and its deferrals. No new activation or release credit.

## Decision Genome benefit diagnosis 00481dd5

**NEXUS-DG-001 · FAIL retained · Nexus and Integration.** The [original scored comparison](#decision-contribution-and-tail-latency-00481dd5) remains spent. The trace hash still matches. In all four pairs reuse selected Stalled Deal Recovery and the control selected Pipeline Progression. All eight selected targets matched their receipts, with one effect each, zero sibling starts and stable replay. Each arm won twice for USD 2,000. No safer fallback occurred.

**Why the tie is plausible.** Source comparison confirms the [ordinary scorer](https://github.com/cesarbohjr/gravitre-saas-backend/blob/a2652bf1bd81adcc18b1accd3eab79f8d49647de/scripts/ci/qualify_revenue_pairs.py#L467-L494) matches the private checkout byte for byte. The private test `test_contribution.py:158–185` (SHA-256 `d14d760c7a2baa943297eff2c2c19ba3f43c57fc1363a9d40611fea8453e2925`) used the same assignment method with a distinct namespace and registration. After locking eight starts, both use the first digest byte’s low bit to pick a position. Ordinary v1 uses its registration commit. Private DG v2 uses the preregistration file digest. Neither uses deal evidence. Keep the historical failure as a blind control only. Equal-value records and opposite selections make the two scores complementary. The assignment encoded no relationship between later outcomes and the historical rate, age or stage risk available to the decision. Under the independent fair-bit null the two arms have equal expected value and six of sixteen possible assignments tie. This is a property of the design. No labels were generated or rescored.

**Separate diagnostic.** On private `00481dd515d8a32bedb3746659e016c3e1e042b5` / `eeb92f3c806594e94aa0bb1f666bb86ad7c5a7b6`, nine offline unit controls passed without skips. Four tested the [summarizer](../../backend/app/services/strategy_performance_ledger.py#L115) and [planner](../../backend/app/services/objective_capability_composer.py#L1164) with reversed qualified histories, a stable tie and sub-floor evidence. Four varied risk and age independently in both input orders through [choose_deal](../../backend/app/outcome_packs/deal_targeting.py#L33). One checked abstention on incomplete inputs. These in-memory controls did not create credits or run the journey. No product defect demonstrated. No runtime edit. Private `Gravitre-00481dd5-DG-diagnostic.zip` SHA-256 `eb17949b83baf39179f638e683454a8e00ec86e29c1ba47f614961be39751eaf` contains the tests and JUnit. The nine local checks are engineering evidence.

**Independent scope review.** `core_review` confirmed the assignment and supported development-only validation of the source process. Scoring is premature. Nexus must first validate that timestamped events producing observable stage and inactivity histories carry information about independently observed future closes on separate development fixtures. An independent source process should link authorized observations available before the decision to later outcomes, without seeing the chosen Play, arm, row position or edit. Include mirrored order, conditions favoring each policy and a no-signal control. Keep the existing strict benefit rule, consent, minimum sample count, approvals, equal budgets and replay controls. Integration must freeze source and feature clocks, development/evaluation split, allocation, sample size, weights, control expectations, matched snapshots and stop rules. Generate the complete external lifecycle for every eligible record without using selection. Release later events only once after sealing both decisions. Preserve the registered divergence requirement, limit conclusions to the declared population and never filter after selection. Require independent approval of the protocol and frozen inputs before any future scoring. The endpoint is synthetic selected revenue. It cannot measure incremental revenue caused by the edit. No new cohort, registration, gate credit or release disposition.

## Decision Genome timing signal 00481dd5

**NEXUS-DG-001 · G3-9/10 · Nexus and Integration · benefit FAIL retained.** The [four-pair tie](#decision-contribution-and-tail-latency-00481dd5) remains spent. No acceptance inputs opened, product edits, CI dispatch, or new grade. Private source `00481dd515d8a32bedb3746659e016c3e1e042b5`, tree `eeb92f3c806594e94aa0bb1f666bb86ad7c5a7b6`. Development preflight `f3243b661e4620224cd62041dad288072ba6f187`, tree `36d81122e2366baff62b6a77cd2dbb6c3137ecca`. Local provider-free synthetic diagnostic only.

**First failed assumption.** The weekly in-memory diagnostic supplied all 128 prior observations directly to the summarizer. Its apparent USD 29.62 gain is inapplicable. With prompt measurement at close, [the 30-day reader](../../backend/app/services/strategy_performance_ledger.py#L291-L320) would leave at most three per Play. `test_window.py::test_clock` verified neutral ranking under the five-observation floor for that schedule. No change to product eligibility.

**Separate clock diagnostic.** A frozen source process generated both records' future outcomes without seeing the choice. Independent synthetic committee ballots followed the read. Hidden readiness affected the last update and later ballots. The association was designed to reverse by buying process. No process label, ballot or future event entered selection. Twelve intakes 48 hours apart gave each Play six observations by the assumed delivery clock. Each of 72 workspaces then supplied 128 alternative snapshots from that same history. `clock/test_path.py::test_path` passed in the history and decision phases, zero skipped. [Empirical rates order the Plays](../../backend/app/services/objective_capability_composer.py#L1112-L1121). The [downstream selector](../../backend/app/outcome_packs/deal_targeting.py#L33) uses update age or stage risk. Readiness and prior summaries were fixture inputs. The tests did not prove signed approval, ledger ingestion, actual delivery timing or a persisted decision.

| Condition | Selected wins on / off | Selected USD difference per opportunity |
| --- | ---: | ---: |
| Procurement | 1,673 / 1,530 | +46.55 |
| Negotiation | 1,417 / 1,522 | −34.18 |
| Null | 1,561 / 1,549 | +3.91 |
| All 9,216, including 7,200 agreements | 4,651 / 4,601 | +5.43 |

All seven diagnostic predicates held. The exploratory 95% interval resampling whole workspaces within condition was −6.19 to +17.25 USD. Coarsening update times gave +2.60 and shuffling gave +2.17. Both paired differences from the intact gain include zero in their resampling intervals. No reliable pooled benefit or incremental revenue demonstrated.

**Negotiation loss.** In eight of 24 workspaces the planner switched to Stalled Deal Recovery. Historical wins were 26/48 versus 14/48 for Pipeline within that selected subset. One rate estimate governed all later pairs. Of 502 target changes, 257 across age bands selected the less likely older deal under this simulation, net −133 wins. The other 245 gained 28, net −105 overall. The selector followed its contract. No evidence that threshold tuning alone would fix this.

**Evidence and review.** Private `Gravitre-DG-00481dd5-development.zip` SHA-256 `bbc2bb742c940dfa9f45e0cbbc0d4ccb5745e9557377554ab4ff0906ef5dc59a`. Clock freeze `71ea77e920e0caa8040ed7bb4e88607b4875809b10cfcea31e02e5c3bd6c2702`, choices before join `27c35ebdcb440056300953beb3271014f6cad660ae852ac33639f4220c67f644`, diagnostic `74241fc2763398564c343c041199c1a24e1b6a8345572e0e1f3c0e6ad7de1330`. Read-only `core_review` accepted the diagnostic interpretation, stop and subsequent loss decomposition only. Proposed protocol `4fd6ec5f456cdc21f179a8ddce3f43370b63a82087a4b56717989202659bda5e` remains unregistered. Nexus should independently freeze a development-only rule for uncertain estimates, the retained strategy, subgroup harm, null behavior and switch coverage before further testing. Integration must establish signed history feasibility. Independent protocol and frozen-input approval remain prerequisites to scoring. No promotion or sign-off.

## CH-11 dormant Nexus functions

**2026-12-23, 10:19 Pacific · M1 Gate 4 · HELD.** Cesar selected “Keep all three dormant under Nexus” in the CH-11 decision. This resolves ownership, criticality and retention for each function below. Nexus retains all three as noncritical to current operation. Any activation or retirement requires demonstrated need and separate owner approval for that function.

| Function at [development a0e119d4](https://github.com/cesarbohjr/gravitre-saas-backend/commit/a0e119d41c8d054c6fb921ab557b660d32f4343f) | Intended result | Caller evidence |
| --- | --- | --- |
| [`compare_options`](https://github.com/cesarbohjr/gravitre-saas-backend/blob/a0e119d41c8d054c6fb921ab557b660d32f4343f/backend/app/services/decision_intelligence_service.py#L239-L277) | Report a historical win rate or insufficient evidence. It does not measure the two options against each other. | No runtime or test caller found. |
| [`queue_training_if_threshold_met`](https://github.com/cesarbohjr/gravitre-saas-backend/blob/a0e119d41c8d054c6fb921ab557b660d32f4343f/backend/app/services/training_signal_service.py#L245-L264) | Check readiness and request queued training or return a manual trigger. | No runtime caller found. [Two tests](https://github.com/cesarbohjr/gravitre-saas-backend/blob/a0e119d41c8d054c6fb921ab557b660d32f4343f/backend/tests/test_intelligence_learning_layer.py#L355-L381) use mocked readiness results. |
| [`plan_prospect_research`](https://github.com/cesarbohjr/gravitre-saas-backend/blob/a0e119d41c8d054c6fb921ab557b660d32f4343f/backend/app/plays/prospecting_agent.py#L31-L54) | Prepare a read-only prospecting brief for human review. | No runtime caller found. [One test](https://github.com/cesarbohjr/gravitre-saas-backend/blob/a0e119d41c8d054c6fb921ab557b660d32f4343f/backend/tests/test_prospecting_agent.py#L16-L27) uses a fake router. |

[Phase A](nexus-learn-001-phase-a.md#L21-L24) and [Phase B](nexus-learn-001-phase-b.md#L24-L30) support this function-level disposition. The parent services and registered Plays keep their own classifications. All capability gates remain unchanged. No runtime influence, outcome, training or learning credit. Documentation only. No tests or CI ran. Gate 4 and independent M1 acceptance remain open.

### CH-75 retained Web inputs

**2026-12-23 · Front / Integration · FIXED, scoped Web PASS retained.** The [dependency fix](#ch-75-cross-spawn-installation) and [isolated Web qualification](#ch-75-isolated-web-qualification) already cover the override. [Comparison with development](https://github.com/cesarbohjr/gravitre-saas-backend/compare/b823b3ddb81111d1704f17d3ec3bf2b2d0c940ca...6f45b9e6dc8047a7de59ed54b4fa81479e21521d) confirms that the full `apps/web` tree `d3b00bc355a4b3aa62c69182be08e5eadbd8d3fb`, root npm and pnpm inputs and Web workflow are unchanged at `6f45b9e6dc8047a7de59ed54b4fa81479e21521d`. The Web manifest blob is `78281bb0d12d7a940d94a731a979742c93cadec1` and its pnpm lock blob is `4cbd52e9352da54c13cbc7492288438c8f5a35d7`.

[Job 157876515769](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51123917119/job/157876515769) installed the frozen Web lockfile and built on `b823b3ddb81111d1704f17d3ec3bf2b2d0c940ca` / `abc399db52f2bc02ea59904e3faf991e3e332f29`. The [retained ZIP](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51123917119/artifacts/17575272781) matched the recorded SHA-256 and all seven input checksums. `cross-spawn.txt` reports 7.1.0 for the SDK, ESLint and both execa versions. The XML reports contain six producer and 3,167 Web cases with zero errors, failures or skips. The job log confirms all five joined assertions. Preserve the original independent scoped review. No rerun. Backend changes since that job still require final same-build qualification.

## Private capability reconciliation

**2026-12-23 · Integration and Nexus · NEXUS-LEARN-001 / NEXUS-DG-001 · NOT INTEGRATED.** The remote change is documentation only. The [existing 117 entries](#capability-dispositions) remain the baseline. No individual verdict changed. The private revision has 72 runtime, 28 gated and 17 unwired entries. Five entries describe a learner update and four describe a consumer that performs no learner update. The other 108 still require a verified learning disposition. All 117 remain BLOCKED for acceptance.

### What changed in the private inventory

| Inventory IDs | Source and decision | Remaining condition |
| --- | --- | --- |
| `ml_catalog:sla_breach_predictor` and `learning_layer:predictive_operations_engine` | [The signed admin route](https://github.com/cesarbohjr/gravitre-saas-backend/blob/95889d51d7be7120350d9a9148a023bae87ba979/backend/app/routers/admin_intelligence.py#L516-L531) requires a ticket store. Without it the route returns 404. The [ticket evaluator](https://github.com/cesarbohjr/gravitre-saas-backend/blob/95889d51d7be7120350d9a9148a023bae87ba979/backend/app/services/ticket_sla_warning.py#L122-L176) consumes the approved artifact under current consent. The engine uses its risk card to produce an advisory alongside the deadline rule. The domain summary still has no per-ticket features. | Predictor reclassified from unwired to gated for the disposable source. Engine consumes predictions without fitting a learner. [F7](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50999827863) measured the joint policy only. Isolated model contribution remains open. |
| `architecture_registry:reinforcement_learning` and `learning_layer:strategy_performance_ledger` | [Verified delivery](https://github.com/cesarbohjr/gravitre-saas-backend/blob/95889d51d7be7120350d9a9148a023bae87ba979/backend/app/services/verified_play_learning.py#L635-L655) writes one deterministic vote, read by the metric-scoped Goal planner. Both rows reference that same empirical update. The independent developer preflight on private `66ae0bde` found six signed outcomes per Play and twelve unchanged votes after replay. | No second credit, neural training, generic model routing or new benefit verdict. Preserve the [earlier synthetic pass](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50874713536) and the [failed tie](#decision-contribution-and-tail-latency-00481dd5). The private uncertainty rule has no approved blinded score. |
| `learning_layer:confidence_calibrator`, `learning_layer:source_reliability_resolver`, `orchestration:model_selector` | [F3 signed workspace controls](#f3-signed-workspace-verification) cover consent-dependent multiplier, source weighting and preference reads. These three consumers use existing evidence without writing new learner state. | No independent calibration, quality, cost or latency credit. The aggregate opt-in does not grant training or deployment permission. |
| `learning_layer:org_learning_profile_service` | Current consent and the signed settings path are distinct from adaptive segment updates. | The profile's broader learning disposition requires evidence of segment update and downstream influence. |

The four non-learning classifications cover the three F3 readers and the predictive operations engine. Each still needs its own decision evidence or explicit disposition. Of the 108 unverified, 66 are runtime entries, 25 gated and 17 unwired. Preserve the CH-11 function decisions and CH-13 inventory-only ruling without extending either to a capability exception.

### Source and local controls

* Base `95889d51d7be7120350d9a9148a023bae87ba979` / `14332130c59b4e9eade1a29a0bfdd8576d1fb9c9`. [Seven intervening delivery documents](https://github.com/cesarbohjr/gravitre-saas-backend/compare/af2976a12744ce6c8dd295f82ad19d1ee866726c...95889d51d7be7120350d9a9148a023bae87ba979) changed since the private base.
* Private `66ae0bde4217d6b5c0a4fa376115cb1d692ddd5e` / `af9b6e20434099230e0eb84c895fa55cddddca50` is a child of `00481dd5`. Overlaying its 24 changed paths on the development tree and independently applying the seven current document blob IDs to the private tree both yielded `7068607587226d6c23c2399c1fb2b686a1cc7b60`. This was a local index comparison with the seven docs represented by Git object IDs. No hosted checkout was created. Preserve the [compatible private F3 fallback](#private-candidate-review-00481dd5) at `4097d506` within its reviewed scope.
* The additional local delta affects `backend/app/ml/genome_coverage_manifest.json`, `docs/delivery/m1-learning-evidence.json`, `scripts/ci/m1_learning_evidence.py`, `scripts/ci/test_m1_learning_evidence.py` and the ticket evaluator input path in `.github/workflows/m1-nexus-provenance.yml`. The [original collector](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51157589955) is historical. The new collector rejects an absent declared learner file explicitly and keeps changed or missing journey-only dependencies visible. The SLA test preserves the old unwired case and separately checks the current gated case.
* Python 3.12.16, offline. First local tree `fe032a302182c494966dc3787bde33327d372ae6` had 32 manifest and one workflow-input pass, 26 collector passes and two failures. The missing-file control hit a raw KeyError and the SLA control expected the old classification. On corrected tree `b74001b82286f6106dd142c4bb258c1d0bd75900` only the affected collector ran again, 29 passed, zero skipped. The full inventory binding check reconciled 14 historical scopes from ten runs. No run was counted twice. No hosted qualification or independent verdict on this delta.
* Private workspace `m1-dispositions-95889d51/`. SHA-256 of `dispositions.patch` is `18c899cafb8fb4856f096cfea95931bf0423f343e65977cc9972654971ec1b5f`, `inventory.xml` is `5ad07efc66863a8b69cca7e0534884c8e1136442517a7c67e85867e8837f60ee`, `repair.xml` is `ab8a8018938ad77acaa7e5c1d0b2cb3b4115195786144a52cfff0bcd2c87a05e` and `reconciled.json` is `36d6c9c7741858f576476be75c89265d012c7ccebe20461f7a21d4e5c4c23e6e`.

### One-build admission

**STOP before product push.** The [development trigger and matrix](https://github.com/cesarbohjr/gravitre-saas-backend/blob/95889d51d7be7120350d9a9148a023bae87ba979/.github/workflows/m1-unattended-adaptive.yml#L3-L25) select held `signed-in-s2` arms `update-approve` and `update-recover` on the planner path, migration or provenance workflow. No job was dispatched. Integration needs an approved provider-free path that keeps held work separate and retains the full acceptance requirements. A partial run cannot certify the omitted arms.

On one eligible development SHA and tree, collect only missing evidence in the [closure matrix](#m1-closure-matrix--2026-12-22). Include disposable migration and F3 lifecycle, signed journeys and AUTO-1–6, Web/Voice, backend and code health, matched learning and rollback, with the original independent approval and custody requirements before any new scoring. No reuse of spent F7 or Decision Genome cohorts. Keep paid and live-data checks for separately authorized post-production work on main. Production learning remains off.

## Provider-free qualification b428b70f

**2026-12-23 · Integration · Development · M1 OPEN.** [Candidate b428b70f3f623bf5116914d75c3d1c5fd38d54a1](https://github.com/cesarbohjr/gravitre-saas-backend/commit/b428b70f3f623bf5116914d75c3d1c5fd38d54a1) / Git tree `9ccf47197f33b00b8f0d4c495a35e4c92a05c5d4`, parent `faec0f44b16ce5864864b531c8c65a40bb86831b`. One push and 15 runs. Standard hosted runners, disposable fixtures, no provider sandbox or production action. Evidence updates and proposed repairs are outside the qualification pin. No other run has been substituted.

### Same-build results

| Scope | Workflow / artifact(s) | CI | Observed coverage |
| --- | --- | --- | --- |
| CH-21 signed Goal reads | [51445968994](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445968994) · [17711390845](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445968994/artifacts/17711390845) | PASS | Two samples of 100 warm list/detail pairs. A p50/p95/p99 9.5629/9.9414/10.0806 ms, B 9.5968/10.0608/10.3013 ms. Two SQL queries per warm pair, no adapter or router dispatch. Bounded check only. |
| Backend static | [51445968930](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445968930) · [17710034637](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445968930/artifacts/17710034637) | PASS | Eight control checks, 1,585 app Python files with zero lint findings, two source files typechecked. |
| Startup and retired imports | [51445969302](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969302) · [17711150545](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969302/artifacts/17711150545) | PASS | 2 + 3 focused passes. |
| Migration replay | [51445968981](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445968981) · [17710602226](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445968981/artifacts/17710602226) | PASS | All tracked migrations through the final prerequisite check on a disposable stack. No managed operation. |
| Signed Goal in Chromium | [51445969171](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969171) · [17711335257](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969171/artifacts/17711335257) | PASS | 32 component checks, one signed Chromium case, two reads. Revisions 1 (initial) and 2 (below target). |
| Saved decision and CH-22 | [51445969064](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969064) · [17710044850](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969064/artifacts/17710044850) | PASS | Two signed checks plus three CH-22 passes. CRM preflight and comparison held. |
| Synthetic Voice | [51445969114](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969114) · [17710282699](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969114/artifacts/17710282699) | PASS | 827 passed. No physical latency, live-provider or same-revision audible claim. |
| Front and joined Web | [51445969144](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969144) · [17710734681](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969144/artifacts/17710734681) | PASS | Frozen install, 3,168 passed, all five required joins, zero skips. Surface checks, lint, types and build passed. |
| MSP browser | [51445969891](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969891) · [17711400968](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969891/artifacts/17711400968) | PASS | Two browser cases. Eight browser/SQL checks and five invalid pair refusals. |
| CH-67 / CH-70 / AUTO-3c | [51445969103](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969103) · [17710539630](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969103/artifacts/17710539630) | PASS | 25, 31, 9, 8, 15, 7, 4 and 6 passes in their respective groups. Includes four workflow observation controls and seven metering/lifecycle cases. No cross-connector verdict. |
| Nexus provenance | [51445969083](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969083) · [17710233420](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969083/artifacts/17710233420) | PASS | 195 attribution and routing checks, signed F4 and F6 three each, 49 MTTR grading and replay checks. Historical inputs only for matched ranking. No new benefit study. |
| Nexus capability inventory | [51445968992](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445968992) · [17709994925](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445968992/artifacts/17709994925) | FAIL | 29 tests passed. Hosted reporting failed on the obsolete 28-case count. See retained report below. |
| Freshservice and CREATE | [51445969145](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969145) · [17712101017](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969145/artifacts/17712101017), [17711247671](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969145/artifacts/17711247671), [17712450038](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969145/artifacts/17712450038), [17710667113](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969145/artifacts/17710667113), [17711711308](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969145/artifacts/17711711308), [17708779905](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969145/artifacts/17708779905) | PASS | Five distinct stacks, one attempt. S1 clean and restart/reinstall, S2 CREATE approve, crash and reject passed the limited grader. Nine SDK controls. See AUTO breakdown below. |
| Isolated research | [51445969079](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969079) · [17710208838](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969079/artifacts/17710208838) | FAIL | Full selected group 1,795 passed, one failed (same Freshservice shortfall as shard 1). SDK group 318 passed, including four ticket and sixteen installed cases. Seven CH-66 and 60 targeted Front checks passed. |
| Backend regression | [51445969018](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018) · [17710532005](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17710532005), [17709943592](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17709943592), [17711456318](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17711456318), [17712187612](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17712187612), [17710597734](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17710597734), [17711621714](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17711621714), [17710464793](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17710464793), [17710841789](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17710841789), [17711222170](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17711222170), [17711132436](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17711132436), [17713990497](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17713990497), [17708484423](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17708484423), [17711795109](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17711795109) | FAIL | 10 shards, 22,874 general executions, three failed and zero skipped. MSP exact match for 14 assigned cases, four live-provider cases deferred. Inventory OPEN. See shard failures below. |

### What the five journeys establish

[Grader](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969145/job/158986446857) · [summary](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969145/artifacts/17712101017) · attempt 1. The five stacks had distinct identities and matching migrations. Paired CREATE report SHA-256 `c050f53d89ccfe678a55ae1cd4382dc0e6745660fa4a785347854a68cb3b34ac`. All nine scope checks passed. Freshservice clean and restart/reinstall both passed. CREATE approval policy passed for approve, crash and reject.

* **PASS within the CREATE crash arm** — 31 subchecks. AUTO-1a/b/c/d/e/f/g/h and AUTO-2a–d cover submission, plan lineage, no CRM activity before the initial request, research before the action gate, no follow-up prompts and scheduled measurement/replanning. The old pre-approval read rule remains superseded in the registered oracle.
* **PASS within that arm** — AUTO-4a–g, AUTO-5a–f and AUTO-6a–d cover refusal, separate exact approval, workspace and rate controls, restart with one effect and receipt per action, no duplicate audit or credit, independent readback and below-target adjustment against the original target. G3-9 records the candidate without promotion. G3-10 records that the later plan reads learning state. Causal improvement remains open.
* **NOT RUN** — the crash oracle records AUTO-3a/b/c as NOT_RUN. Keep the standalone SDK and metering observations distinct. The other two CREATE arms do not inherit the crash grades. The founder authorized CI separation. Both `update-approve` and `update-recover` remain held. `update-dated` also depends on the held recovery path. No new positive UPDATE or forbidden-amount grade, full comparison, shared-engine trace or Gate 3 conjunction. Keep earlier historical grades at their original pins.

### Consent, capability inventory and review limits

* **PASS, F3 functional test only** — [signed workspace lifecycle](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/job/158975073835) · [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/artifacts/17708484423). PostgreSQL, PostgREST and Redis. Neutral by default, current workspace opt-in and warm cache, other workspace neutral, withdrawal, invalid settings, re-enrollment and stale settings writer. The migration replay is separate. Earlier populated-upgrade, restart and compatible fallback evidence retains its original scope. No new exact-build rollback grade.
* **NEXUS-LEARN-001 remains open.** The [actual inventory](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445968992/artifacts/17709994925) binds backend tree `50ef9555f098e0c27451503105034f438b6d0a84` and [manifest](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b428b70f3f623bf5116914d75c3d1c5fd38d54a1/backend/app/ml/genome_coverage_manifest.json) blob `31c7d90c79c757210e67416592627322fc6dab3c`. The [eight reconciled mappings](#private-capability-reconciliation) are integrated. Runtime 72, gated 28, unwired 17. Five declared updates and four non-learning consumers leave 108 unverified dispositions. Fourteen historical observations have dependency drift and 103 entries have only the manifest as their audit basis. All 117 individual acceptance gates remain BLOCKED pending consumer evidence or authorized disposition. No activation.
* **NEXUS-DG-001 remains open.** No new blinded decision benefit, historical matched three-way quality/calibration, cost per verified outcome, staged promotion or rollback verdict. No custody rehearsal, key opening or scoring. Browser and synthetic Voice checks do not prove audible explanation parity or the physical-device threshold on this build. Keep the original independent WITHHOLD, the 18 workflows and F7 result on `dfb12c0f`, the separately accepted synthetic pairs and failed comparison on their original pins. No spent cohort reused. Real-world SLA efficacy, paid/live QA and production acceptance remain separate. Production learning stays off.

### Local corrections awaiting integration

These four changes are **NOT INTEGRATED**. Applying all four to the tested tree in an isolated index produced tree `ae43c3c03e48d0f0f48a267931731d8e6540fc3f`. The six resulting blobs match the focused local checks. This tree has no hosted grade or approved commit.

1. [Inventory reporter](branch-consolidation-20261216/m1-inventory-reporter-b428b70f.patch) · SHA-256 `7eaff29f3fb738cfaf0c042f2d844742473a7ee9d12874fc66de567e6fe90b47`. Artifact ZIP SHA-256 `2aec8bc08c3c6835ee651646c67e634d69ce0efe9840b8db86d346fbeb48148e`. Reproduced the hardcoded 28-count failure using the original hosted JUnit and inventory. Matched all 29 named cases from the source, including `test_current_learner_identity_is_mandatory`, and passed every subsequent check. Refused missing, duplicate, unexpected, skipped, error and failure inputs. No test rerun.
2. [Retrieval fixture](branch-consolidation-20261216/m1-retrieval-fixture-b428b70f.patch) · SHA-256 `2edf71a1a0746278f2161ab5fb7c186f1d59c44603c1c8351bdc8004a799904a`. [Shard 4](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/job/158975073724) failed `test_hybrid_retrieval_reads_run_off_the_event_loop_and_together`. The original passed alone with the offline guard. A call-through isolation check failed because the timed block reached the workspace client. A neutral fixture for that lookup passed the same check in 0.01 s with the original two-second limit, barrier and all four off-loop operations required. The redacted hosted output lacks the assertion trace. Hosted causality remains unconfirmed.
3. [Incumbent readiness](branch-consolidation-20261216/m1-ready-incumbent-b428b70f.patch) · SHA-256 `3807b7d1d09f862b865bf4cd7df1d605ae13e5bbccbfc6c4c05699014fd186dc`. [Shard 1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/job/158975074107) and [research](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969079/job/158975073021) failed the same `test_scheduled_tick_measures_then_persists_one_scoped_revision[fresh_shortfall]`. Reproduced at line 608 of the [original test](https://github.com/cesarbohjr/gravitre-saas-backend/blob/b428b70f3f623bf5116914d75c3d1c5fd38d54a1/backend/tests/db/test_nexus_decision_genome_chain_pg.py#L608) on disposable PostgreSQL. The guard preserved an unclassified predecessor as if ready. Require prior readiness before preferring the incumbent. The unchanged case passed including replay, together with three new controls for missing, degraded and ready predecessors. No evidence threshold or approval change.
4. [Workspace settings normalization](branch-consolidation-20261216/m1-workspace-normalization-b428b70f.patch) · SHA-256 `f12c6b580fb718a8a7c5a8aac8fba99d2b9c77966b148cbf206b9e043014838c`. [Shard 3](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/job/158975073831) failed the stored dictionary coercion guard. Reproduced the line 1236 lint finding and three failed preference read/update cases. The shared normalization helper on read and update preserved the legacy JSON object's unrelated field and handled a malformed string and list. Original full-app guard plus three cases passed locally. No consent, role or permission change.

**Next action.** Nexus and Integration review the corrections before the next authorized build. Publishing the six active files would select nine workflows, including the scoped journeys and full backend. No second batch, skipped-CI commit or relabeling of a failed run. Preserve full original acceptance, both CRM holds and independent review. No final reviewer PASS or owner acceptance.

## Signed Goal browser and matched CH-21 evidence on c8cb2d14 · 2026-12-24 UTC

**Product pin:** `c8cb2d1450b80c012f6cd39ffceddd13c3394441`, tree `3a59d16a9b0d0d358842b20f4640a5409bb0ce55`. Only the dedicated runner workflows changed to collect evidence. No live data, paid provider calls, CRM UPDATE jobs, or deployment.

- **Signed Goal browser: scoped PASS.** [Run 51477844679](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51477844679) / [artifact 17722574037](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51477844679/artifacts/17722574037), workflow-only runner `2ecbe9d200f6e771f8e91b51c9fbe3d94a02436a`. All 32 Front controls and one signed Chromium case passed; the browser matched committed SQL and remained stable across replay. Chromium recorded zero skips.
- **CH-21: independent scoped PASS for bounded synthetic engineering evidence.** [Run 51479795376](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51479795376) / [artifact 17723788253](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51479795376/artifacts/17723788253), workflow-only runner `f938390f5a144b6f7f357eb974459bbc43f5e66f`. Baseline `b428b70f3f623bf5116914d75c3d1c5fd38d54a1`, tree `9ccf47197f33b00b8f0d4c495a35e4c92a05c5d4`. Four fresh processes used one hosted runner and one dependency environment in before-A, after-A, after-B, before-B order. Four signed concurrent readers exercised two synthetic workspaces with 24 Goals each: 496 list/detail pairs, 400 warm samples, zero errors or skips, unchanged SQL counts, and zero monitored model dispatches. The earlier [runner preflight](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51479672791) stopped before collecting data and is not a comparison.

| Paired order | Warm p50 delta | Warm p95 delta | Warm p99 delta |
| --- | ---: | ---: | ---: |
| A | +0.0651 ms | +0.3516 ms | +0.6488 ms |
| B | +0.5919 ms | +0.5251 ms | −0.4059 ms |

Deltas are candidate minus baseline. The archive retains cold, first-use, CPU, memory and per-request timing. The app span includes wait and SQL; the SQL span is measured by the client, not a database CPU measurement. This bounded synthetic comparison has no preset speed cutoff and does not establish regression attribution, production capacity, or approval. Do not repeat the browser check or the completed timing job to collect another green run. Nexus blinded comparison and M1 engineering sign-off remain open.

**Independent review · scoped PASS, relayed by Cesar on December 23, 2026 Pacific.** Cesar designated a separate Claude review session. The reviewer reported independently recomputing the percentiles from all four raw results in artifact `17723788253` and matching the summary; build pins, workload, dependency environment, unchanged SQL counts, zero monitored model calls and zero errors supported the scoped PASS on `c8cb2d14` against `b428b70f`. Warm p95 rose 0.35–0.53 ms between builds, while same-build blocks differed by 0.55–0.72 ms; with 100 warm pairs, p99 is the second-slowest observation. The reviewer reported the measured reads did not call the changed application code. The cause remains unproven and a small slowdown is not excluded. This is not `core_review` sign-off, founder acceptance, a speedup or production-capacity claim, or M1 certification. No new test was run.

## Nexus reviewer provisioning: disposable Auth proof; hosted rehearsal remains open · 2026-12-24 UTC

- **Hosted Acceptance attempt did not reach sign-in.** [Run 51504131217](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51504131217) on `1dbc0895df9ffb3ee62f90a340f963d746a52cdd` refused the default Owner membership. The temporary signup rule was restored and the dummy Auth user removed. Read-only verification confirmed the original rule, no dummy, and two remaining synthetic workspaces with no memberships. Guarded workspace removal remains separately approval-gated. Railway and production were not changed.
- **Disposable GoTrue and PostgreSQL proof only.** [Run 51518944758 / job 159217881948](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51518944758/job/159217881948) passed at `567be19ca9d5758499ac6c8cda0a24d84395b510`. The pinned Auth API reproduced the Owner path even though the returned user contained the Admin API metadata. Using a short-lived reservation bound to an exact Auth UUID, email and fixture workspace produced a real disposable sign-in with exactly one Viewer membership and no new workspace, billing or environment row. Wrong identity, public signup for the reserved address, expired reservation and duplicate create were refused; ordinary signup was unchanged.
- **Before another hosted attempt:** Use the reserved UUID in the Auth Admin call, independently verify the armed trigger and bounded fixture, reconcile the exact subject after failed or ambiguous creation, and verify rollback and cleanup separately. The old hosted workflow is not eligible unchanged. Hosted Viewer sign-in, reviewer-only acknowledgments on both checkpoints in the same live synthetic session, the blinded comparison and exact-build independent M1 sign-off remain **OPEN / NOT PASSED**. No reviewer was invited. No learning score, go-live approval or certification is implied.

### Hosted Acceptance Viewer authentication · 2026-12-24 UTC

[Run 51522456041, job 159229270140](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51522456041/job/159229270140) passed on `24c96422f122fac81df3971abe306937cebbe0fb`. In the isolated synthetic workspace on Gravitre Acceptance, the exact reserved dummy UUID signed in with one Viewer membership and matching profile. The job revoked the dummy session and verified removal of the account, membership and profile. Independent read-only database readback confirmed the original signup definition, original fixture marker, no temporary marker, and zero records for the reserved dummy. No new workspace, production change, Railway deployment, or reviewer invite. The two older fixture workspaces were not deleted. This is the Acceptance Auth subcheck only: reviewer-only acknowledgments at both checkpoints in the same hosted session, the blinded Nexus comparison, and exact-build independent M1 sign-off remain **OPEN / NOT PASSED**.

### Combined hosted synthetic Nexus witness rehearsal · 2026-12-24 UTC

[Run 51542006071, job 159292946099](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51542006071/job/159292946099) passed on `f7797cb51d4e2f7189ad84488bcb752c3b220f37`, tree `ecaeb0cf95d64c59159f16a46806bd3d3fe4da0e`. One scoped synthetic Viewer authenticated through real Gravitre Acceptance. Fresh Acceptance Auth and exact active Viewer membership readbacks authorized both pre-action and post-replay acknowledgments. The network-isolated native Goal test checked the original app and SQL records on one continuous read-only PostgreSQL session. Operator requests, wrong digest order and duplicate acknowledgments were refused. CI removed the dummy; independent readback confirmed the exact original signup definition and earlier fixture marker, no temporary marker, and zero dummy account, session, membership and profile rows. No Railway or production changes and no reviewer invitation. This was a CI-controlled synthetic Reviewer, not independent custody: blinded comparison and independent exact-build M1 sign-off remain **OPEN / NOT PASSED**.

### Manual Nexus witness transport and refusal controls · 2026-12-24 UTC

Added a loopback-only HTTP adapter for the existing single-session reviewer exchange; the trusted synthetic supervisor provides the exchange and current Acceptance identity verifier. No automatic inspection, acknowledgment or retry. Authenticated reviewers can refuse either checkpoint, ending the exchange without releasing a blocked write or accepting replay. Listener shutdown cancels pending waits. Scope includes five new local TCP cases (approval sequence, both refusal phases, non-loopback rejection and ingress shutdown), with **52 total local controls passing**, using synthetic identities and no live provider. The prior hosted dummy run is unchanged and was not rerun. No QA ingress/deployment, reviewer seat or invite, private-key opening, scoring, or M1 certification. Next: mount the listener to the approved isolated QA endpoint with the original application and database witness in one session and prove reviewer-only access before inviting the reviewer.

### Isolated manual Nexus native witness entry point · 2026-12-24 UTC

Connected the manual two-checkpoint exchange to the exact native synthetic Goal producer and its continuous SQL observer. The manual entry point requires three distinct subjects and rejects a preloaded reviewer token; the Acceptance relay verifies each requester against the pinned Viewer and the exact current workspace/profile, and the existing CI dummy retains its additional fixed-bearer check. A private filesystem socket provides a bounded ingress without enabling IP networking inside the native worker. The producer cannot return success without two reviewer acknowledgments. Added provider-free hosted coverage for the socket and manual adapter; the local sandbox denies Unix sockets. No Acceptance or Railway change, no reviewer sign-in, no live private-socket rehearsal, no blinded score. Connecting a verified QA ingress and the independently controlled Acceptance Viewer seat remains open.

Hosted access controls [run 51549646464, job 159318257219](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51549646464/job/159318257219) passed on `0fc3d49deedf19d0d3c28fa7fa0fbca5b1fda320`, tree `60e217ea17735a6dc6824367c4bfb5918f78b02b`: 41 existing controls and nine scoped identity/manual socket controls, zero skips. A separate synthetic HTTP client drove the private socket in CI; there was no reviewer invitation, live Acceptance login, native database rehearsal, or comparison. Railway QA still served the original deployment. The mounted external QA ingress and independent reviewer handoff remain open.

### Native manual witness through a private socket · 2026-12-24 UTC

[Hosted run 51550024307, job 159319524893](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51550024307/job/159319524893) passed on `42f39bc942d904195b7861d9995bffeef1cebad5`, tree `27ddd51bafccb0512ecacd880bf9c8abb9874fb3`. A separate synthetic process used the private reviewer socket to open original signed Goal responses and matching PostgreSQL readbacks before and after replay. The SQL connection stayed the same, the original app and SQL revision IDs matched each time, the operator was refused, and the worker checked both explicit acknowledgments before accepting the run. One native synthetic case, no skips. No Acceptance secrets were loaded; no provider, scoring, independent reviewer identity, or public URL was exercised.

Railway QA remains at its original `c10d8a76` / deployment `ca9cdcaa-0a9f-4a7d-8fad-2c06ff1d33c8`. The current Railway service deploys the application from the `/backend` build root, so simply redeploying the development SHA would not expose the CI-only witness adapter or connect its live socket. Before any temporary cutover, require a bounded authenticated QA connection to this runner, exact rollback and no provider/customer access. No reviewer invitation or M1 certification.

### Bounded external Nexus reviewer relay · 2026-12-24 UTC

Added a QA-only HTTPS/WebSocket relay and a fixed Unix-socket worker client. The relay checks the GitHub-hosted workflow identity at an exact repository, run, SHA, workflow, environment and first attempt. Requests cannot target any other URL or SQL; the native reviewer endpoint retains its separate Acceptance Viewer check. Responses require matching correlation and screened-original digest metadata; timeouts and reconnect attempts fail closed. Six local provider-free controls passed; the updated hosted workflow tests the relay without outward network access. No QA cutover or invite, and no actual OIDC registration or reviewer login at the Acceptance URL. The dedicated QA supervisor workflow and one bounded deployed dummy verification are still required before independent witness and blinded scoring.

### Inactive QA reviewer launch and cleanup wiring · 2026-12-24 UTC

Added the exact-run supervisor, bounded fixture reservation and scoped QA environment launch recipe. The old synthetic rehearsal is unchanged. A separate workload token reaches the relay client via stdin; the isolated native worker receives no real credentials. The supervisor requires the exact QA ingress readiness binding, current synthetic-workspace Viewer, both checkpoints, an unskipped native verdict and a still-connected relay. A transport failure is a failed attempt, not a retry or a pass. The supervisor closes identity and relay access and checks process exit. Nine local provider-free tests passed. No reservation committed, no live workflow started, no Railway configuration changed, no account or reviewer invitation created.

[Hosted control run 51554778583, job 159335202938](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51554778583/job/159335202938) passed all nine provider-free relay and supervisor controls on `fbf836df016e399777e061b2aa3835303ec1ffd5` / `acdeb4e97e129a3057efef9b571b470859a0d6ce`. Read-only preflight verified the dedicated synthetic workspace marker in Gravitre Acceptance and confirmed the designated reviewer account is still absent. Railway QA still runs the original `c10d8a76` deployment and reports that original deployment rollback-capable. No Reservation, live run, account, Railway write, invite, blinded comparison or independent sign-off.

### Railway QA cutover preflight · no mutation · 2026-12-24 UTC

The sole existing QA service still runs `c10d8a76`, deployment `ca9cdcaa-0a9f-4a7d-8fad-2c06ff1d33c8`, snapshot `9f927ba6-ac64-4b0d-90aa-fa37bff8469c`, with no pending configuration. Railway reports the active deployment rollback-capable. The exact source commit remains readable, but its historical branch now returns 404. Do not recreate that branch, reconnect by name, or use a rebuild as a substitute for restoring the exact running image and variables. The [Railway snapshot rollback](https://docs.railway.com/deployments/deployment-actions#rollback) is the required route; the connected action exposes redeploy, not snapshot rollback. Railway does not charge for builds but meters running containers; this connection cannot verify available included capacity. Under the no-paid-run and exact-restoration constraints, no QA change, runner reservation, account, reviewer invitation, or comparison was made.

### Nexus witness startup cleanup and Railway payment readback · 2026-12-24 UTC

The Railway workspace dashboard no longer shows the past-due banner or an unpaid status for the December 22 invoice. Billing is not the remaining cutover hold. Preserve the original QA deployment until exact image and configuration restoration is actionable and a bounded, provider-free witness session can be scheduled. A rebuild against the missing historical branch is not an exact rollback.

Fixed the witness supervisor's early-start failure path: cleanup now knows the socket path even if the permission setup fails before the worker starts. The targeted regression forces that failure and checks bridge shutdown and cleanup without launching a worker. [Hosted control run 51613697913](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51613697913) passed ten controls, zero skips, on `3731febbb2b6eace4acb977f494d16fb32a005d6` / `5929fe0258496ed041da56b74deeaf5717a69c94`. No Railway or Acceptance mutation, reviewer invite, witnessed rehearsal, comparison, or certification.

### Disposable Railway QA HTTPS preflight · 2026-12-24 UTC

With the founder's separate sandbox and CLI approval, the default empty sandbox had no reviewer URL and was removed. The bounded CLI attempt allocated one fresh QA sandbox and one Railway-managed HTTPS route at creation. An independent HTTPS request reached the sandbox's random synthetic health marker, with cache disabled; the unregistered rehearsal path returned 404. No repository, credentials, application data, provider or model was loaded into the sandbox. The temporary process and sandbox were destroyed; readback found zero live sandboxes, no pending QA configuration, and original QA deployment `ca9cdcaa-0a9f-4a7d-8fad-2c06ff1d33c8` still online. No production mutation.

This verifies the hosting path only. The current relay implementation still binds to the original QA hostname/service. The next integration must explicitly pin the disposable hostname and exact GitHub run, verify the reviewer-only fixture boundaries, and then conduct the independent live synthetic rehearsal. No reviewer account, key opening, learning comparison, or M1 acceptance result.

### Session-pinned disposable relay · 2026-12-24 UTC

The separate sandbox launcher refuses the existing QA endpoint and admits only the HTTPS origin derived from its exact rehearsal UUID. The GitHub supervisor and outbound worker use the same pin; readiness sends no authorization header, and the worker continues to refuse redirects. The sandbox admits only the pinned GitHub QA run and expires within a bounded window. The existing service path is unchanged. [Hosted controls 51616553561](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51616553561) passed 12 provider-free cases, zero skips, on `5fc14e917553f022b4f3ab8a322388f9e1e222b2` / `26a6f3c3cc0d8b21bbb4a0dba8c23593915f9809`. This is not the live hosted rehearsal: no sandbox, reservation, reviewer account or invitation was created in this step. No blinded comparison or M1 certification.

### Hosted disposable Nexus dummy · 2026-12-24 UTC

[Run 51621593095](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51621593095) on `f73f0a439c7c037541bff611e4262d77ddbc9d11` / `f9aacd8f84f19424efa5ae9ea47d3dcc25f56463`: FAIL, not a checkpoint pass. The exact named sandbox readiness endpoint and Acceptance fixture preflight passed; the runner waited on the bounded reservation, then returned a generic witness refusal. The first failed substage cannot be reliably inferred from that log. Restored the exact original signup definition and fixture marker, verified zero reserved users, sessions, profiles and memberships, and confirmed that the disposable sandbox was removed. No change to the existing QA deployment or production, no independent review or blinded scoring. Added fixed, non-secret stage markers so a separately authorized future attempt can identify the first missed boundary without exposing identity, tokens or evidence contents.

### Targeted hosted Nexus dummy reservation · 2026-12-24 UTC

[Run 51624566596](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51624566596), attempt 1, on `6c2bc0d4a69bae686b033dc8335d31d208356100` / `f560d4a6d0c7e3fa96546efd19f0c2da20f1bbe5`: rehearsal **NOT RUN**. The run-discovery response lacked the expected payload, so orchestration stopped before the relay launch and never armed the Acceptance marker. An exact-SHA lookup through the development Actions run collection located the attempt afterward. No checkpoint, sign-in, witness, opening, or comparison credit. Verified the original Acceptance signup definition and marker, zero scoped users, sessions, profiles and memberships, no remaining QA sandbox, and the existing QA health check. No production change or provider/model call. Next eligible launcher should use the verified development run collection and retry transient read errors before tearing down; no change to reviewer access or acceptance criteria. M1 remains open.

### Early Acceptance witness diagnostics · 2026-12-24 UTC

NEXUS-DG-001 · Integration / Nexus. [Job 159568519157](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51624566596/job/159568519157) is terminal; the runner waited for an already-removed sandbox and never entered Acceptance sign-in. The rehearsal stays NOT RUN. Verified discovery against the development run collection, exact SHA and first attempt, followed by the job lookup. Added fixed success markers for initial relay readiness, read-only Acceptance preflight, exact reservation, dummy creation, Viewer-only membership and verified sign-in, all before the existing witness callback. The eight local mocked cases covered the successful path and early refusals without network; existing checks and authorization are unchanged. No sandbox, hosted rehearsal, account, production change, or certification credit in this step. For the next separately approved sandbox, wait for the actual readiness marker before starting the short Acceptance reservation clock.

### Replacement hosted Nexus dummy · 2026-12-24 UTC

[Run 51639310019](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51639310019/job/159617794416), attempt 1 on `94661e24abec3c66188dbe6f09d22d3f8de6edc6` / `6d405776739fffc01f3b9d30707aec9a3b307cc4`: FAIL in the valid-reviewer checkpoint sequence. Exact relay readiness, scoped fixture, real Acceptance Viewer sign-in, workload token, native socket, outbound relay startup, and rejection of a wrong bearer were observed. No complete dummy checkpoint sequence or native PASS was recorded; the failed operation is not identified by this log. Restored the original signup trigger and fixture, verified zero scoped users, sessions, profiles and memberships, verified no remaining Railway QA sandbox and the existing QA service online. No independent reviewer, blinded scoring, live data, provider/model calls, production changes or certification credit. Next isolate the individual reviewer operation and failure class offline before any new hosted attempt. M1 remains open.

### Reviewer inspection digest correction · 2026-12-24 UTC

NEXUS-DG-001 · Integration / Nexus. The reviewer client discarded the verified bundle digest and submitted the original-record digest to the inspection endpoint; the native exchange requires the bundle digest there and the two ordered original-record digests for acknowledgement. The strengthened test reproduced the refusal on the original client (1 failed, 2 passed), then all 3 client tests passed after the correction, with distinct original digests and validated POST bodies. This defect is confirmed offline; the hosted log cannot establish that it was the first failure of run 51639310019. Also confirmed that an unpublished original and unauthorized access share HTTP 403; no blanket retry or POST replay was added. No hosted rehearsal, new sandbox, production action, independent approval or M1 credit.

### Bounded wait for the next synthetic original · 2026-12-24 UTC

NEXUS-DG-001 · Integration / Nexus. The viewer could request an original just before the trusted producer offered it. An already-authorized read for the next expected original now waits on the exchange for at most three seconds, bounded further by session expiry. Wrong actor, wrong arm, wrong phase, closed session and unpublished non-next originals still fail closed. The HTTP adapter awaits the existing exchange on a worker thread. The six local exchange/CLI tests include delayed publication, forbidden viewer/ordering and both digest contracts; [the digest-only ingress CI](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51646295507) passed on `8a499297c90efe290f47bdbffe56d80921eb7e2f`. No client retry of 403, no POST replay, no hosted Acceptance rehearsal, no certification.

### Corrected hosted Nexus dummy · 2026-12-24 UTC

[Run 51655463000](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51655463000/job/159671601705), attempt 1, exact `af08a92e2859aeb2ce6286b6386ed91705f8825b` / `81868fc40353dbac35dec94d2acbede9eb205d85`: **FAIL**, on the candidate including the distinct inspection digest and bounded publication wait. Real dummy Viewer sign-in, relay startup and wrong-bearer rejection passed. The job stopped in the valid-reviewer sequence before recording both checkpoints or the native PASS. The two offline defects were real but these hosted logs still do not identify the first rejected operation. Original signup and fixture restored; zero scoped users, sessions, profiles and memberships; no disposable sandbox remains; existing QA stayed online. No independent witness, scoring, customer data, production change, or certification credit. Reproduce the full reviewer client against the actual relay and native adapter offline before another hosted attempt, distinguish each fixed operation and status without emitting data or credentials, and preserve the current controls. M1 remains open.

### Full reviewer path: delayed native publication · 2026-12-24 UTC

NEXUS-DG-001 · Integration / Nexus. The offline CLI-to-relay WebSocket-to-worker-to-native HTTP exchange reproduced a valid-reviewer `GET /pre/off/originals` 403 when the trusted producer published 3.25 s after the read, beyond the server's 3 s wait. Auth and database lookups were synthetic; the intermediate identity bridge used an in-process transport because the local tool denied Unix socket creation. Fixed the ambiguity: only an authenticated read of the exact next original can return 425 pending. The CLI waits up to 25 s for that explicit status using GET only. Wrong bearer still returns 403, and no POST is retried. The same offline regression passed both checkpoints with exactly six POSTs and four verified originals after the correction. The hosted log from run 51655463000 did not capture its first failed operation, so this is a reproduced failure mode, not a retrospective identification of the hosted error. No new sandbox, Acceptance write, independent witness or M1 certification.

### NEXUS-DG-001 hosted synthetic reviewer rehearsal — PASS

- Exact development reservation commit `29b0dc8544d1850de0ceaa78e62fdd6844411106`, tree `7bd52f3704a339d0b4116aefc38b2888e299034d`; [GitHub Actions run 51671128375](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51671128375), job `159723490894`, first attempt, succeeded.
- Acceptance verified the dummy Viewer’s token and membership. The native relay denied the wrong bearer and completed both dummy checkpoints; the native verdict was PASS.
- The run removed the dummy account. Readback confirmed zero scoped users, sessions, profiles and memberships, original Acceptance signup trigger and fixture marker restored, no Railway sandbox remaining, and the original QA service healthy on its unchanged build. No production, customer data, or paid provider calls.
- Engineering rehearsal only, not independent witness acceptance or a blinded learning result. No real reviewer account was created or invited. The separate reviewer must verify the live checkpoint path, then witness the one blinded comparison; full M1 sign-off remains withheld.

### Founder scope decision — deferred live Nexus witness

Cesar directed the independent reviewer setup/live Nexus witness out of the pre-production M1 gate and into post-production validation. The dependent blinded comparison is **DEFERRED / NOT RUN**, not waived as a feature requirement or graded PASS. Earlier engineering results stand on their original builds: hosted operator-controlled synthetic checkpoints [51671128375](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51671128375), and provider-free ingress controls [51712257457](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51712257457). No new reviewer access, sandbox, trial, or live action. Keep production learning OFF and retain all safeguards. Reconcile and qualify the reduced M1 scope on one exact development source and obtain independent sign-off before calling it certified or transitioning to M2 implementation. Separate release permission remains required.

### Pinned M1 qualification and historical learning audit — 2026-12-25 UTC

Candidate `bcf1eb408b6a83456de8b5dae2656cd5505c3f58` / tree `6aced4df0034f4b87f3d25ae56e834c831ac686b`. **Eight targeted engineering jobs PASS; M1 NOT CERTIFIED.** [Front, Web, signed Goal and synthetic Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51749305627) and [SDK bootstrap and paired Goal reads](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51749305641) used runner `7860eeae0f4e197b5719e5f19779c27d20a204ef`. [Backend static and startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51757394297) used runner `6bf404f6a39bb05d424511dded33e32de4d543f8`. The rerun corrected two outdated planner expectations without changing application code, test logic, or the candidate pin. Static checks ran and passed; the six unaffected jobs were not rerun. Preserve all historical passes on their original pins.

**NEXUS-LEARN-001 (Nexus) remains BLOCKED.** Exact candidate manifest blob `31c7d90c79c757210e67416592627322fc6dab3c` contains 117 distinct entries across five registries: 72 runtime, 28 gated, 17 unwired. All 117 entries are graded BLOCKED. Five describe a learner update, four describe non-learning behavior, and 108 have unverified learning dispositions. These are inventory grades, not failing CI tests. This is the same manifest blob as the [previous inventory](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445968992/artifacts/17709994925); no collector rerun or new capability grade. Under the current Master Plan, required blocked capabilities still prevent sign-off. Close the individual required dispositions with evidence or record an explicit Founder scope disposition; retain consent, provenance, isolation, revocation and rollback checks. The deferred live witness and blinded comparison stay DEFERRED / NOT RUN. Independent final exact-build review remains open. No production learning, activation, paid run, or release was authorized.

### Founder scope decision — deferred historical capability audit

**Founder scope decision · December 25, 2026.** The historical per-capability audit (`NEXUS-LEARN-001`) is **DEFERRED from M1**, not passed. All 117 recorded grades remain unchanged. Complete the applicable audit and obtain separate approval before enabling or expanding any affected capability. This exception covers the historical audit only: it does not waive the in-scope synthetic SLA checks, Core/Nexus consent and revocation, tenant isolation, provenance, replay, rollback, or independent exact-build M1 sign-off. The earlier live witness and blinded comparison deferral is unchanged. Production learning stays off; no activation or deployment is authorized.

This supersedes the historical-audit blocker in the immediately preceding checkpoint, not its recorded capability grades. Qualification evidence stays on `bcf1eb408b6a83456de8b5dae2656cd5505c3f58` / `6aced4df0034f4b87f3d25ae56e834c831ac686b`. Independent review must reconcile remaining evidence against the revised scope before M1 closeout. No previous M1 WITHHOLD is converted to a PASS.

### Remaining M1 independent review — pinned candidate

Review source `bcf1eb408b6a83456de8b5dae2656cd5505c3f58` / `6aced4df0034f4b87f3d25ae56e834c831ac686b`. Review the eight already verified engineering jobs at their original run and artifact IDs; they are not blanket acceptance. SDK bootstrap [17834133969](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51749305641/artifacts/17834133969) covers ticket SDK eligibility, not AUTO-3a/b/c. Keep the earlier independent AUTO-3 verdict on `54485bfe` at its original pin; require exact-candidate joined trace, shared-source verdict and governed installed-connector receipt before closing that row. Signed Goal, Web and synthetic Voice runs remain scoped to their checked journeys; they do not close the unattended conjunction or physical measurements.

Next executable row: receipt and organization withdrawal on the signed saved-Goal path, using the existing provider-free rollback workflow on the exact candidate. This is a targeted preproduction check, not historical capability grading or a blinded comparison. Full F3 hosted consent/isolation lifecycle, other applicable same-build acceptance and independent M1 sign-off remain open. No secondary account, separate blind-review account, provider activity or production change.

### M1 signed withdrawal and workspace consent follow-up

Both signed withdrawal cases passed on candidate `bcf1eb408b6a83456de8b5dae2656cd5505c3f58` / `6aced4df0034f4b87f3d25ae56e834c831ac686b`. [Run 51765985276](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51765985276/job/160031928336), [artifact 17840267703](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51765985276/artifacts/17840267703), verifies receipt withdrawal and workspace opt-out on the next saved Goal. Scope: two cases, not independent M1 sign-off.

Next: run only the signed F3 workspace lifecycle from the [registered backend suite](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445969018/job/158975073835) on the same pinned candidate. The workflow uses disposable loopback PostgreSQL, PostgREST and Redis; no other backend shard, provider job, hosted account, or blind review. Preserve migration replay and all other outstanding acceptance requirements as distinct rows.

### M1 pinned migration replay and shared-engine review handoff

[Signed F3 workspace consent and isolation](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51788415255/job/160103849897) passed on `bcf1eb408b6a83456de8b5dae2656cd5505c3f58` / `6aced4df0034f4b87f3d25ae56e834c831ac686b` (artifact 17850320509). Together with the earlier signed withdrawal evidence, this does not replace full migration replay. The [earlier migration pass](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51445968981) stays on `b428b70f`. Its migration inputs match this pin, but its result is not transferred as an exact-pin pass.

Run the existing disposable migration recipe on the same pinned candidate. The isolated runner independently verifies and records the real development event SHA and candidate SHA/tree. A fail-closed adapter changes only the source-identity assertion for the separate candidate checkout; replay, migration inventory, and ledger checks stay byte-identical. No product code, production database, provider, or reviewer account is touched. AUTO-3 remains open: the SDK bootstrap pass alone does not prove the shared path or governed receipt. Keep the CRM UPDATE holds intact when selecting remaining signed cases.

### M1 pinned shared path without the held CRM update cases

**Engineering run PASS on `bcf1eb40`, accepted by the [scoped independent review](#pinned-crm-safe-order-and-amount-refusal--scoped-independent-review) for the observed shared path only. AUTO-3, Gate 3 and M1 remain OPEN.** [Result](#scoped-m1-shared-path-result--freshservice-and-crm-create). The job's author should not be its reviewer. The full registered comparison traces the CRM side only in `update-dated`, which depends on the held `update-recover`. The unheld CREATE crash journey passed AUTO-1, 2, 4, 5 and 6 with AUTO-3 NOT_RUN in [51462724061](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51462724061) on `c8cb2d14`. Its backend, web and migration trees equal `bcf1eb40`, but that result stays on its own pin.

[m1-pinned-shared-path-create.yml](../../.github/workflows/m1-pinned-shared-path-create.yml) runs S1 clean and restart/reinstall plus CREATE approve, crash and reject on `bcf1eb408b6a83456de8b5dae2656cd5505c3f58` / `6aced4df0034f4b87f3d25ae56e834c831ac686b` in one attempt. It traces S1 clean and CREATE crash through the same 11 stages. The [adapter](../../scripts/ci/m1_pinned_shared_path.py) derives the CREATE tracer and runner from the candidate and refuses changed seams. Its CREATE credit stage counts only calls from the product composer, because the harness also calls that helper. Registered scripts, graders and oracles stay byte-identical. The real event commit is verified and recorded first; the harness process then receives the candidate as `GITHUB_SHA`.

`update-approve`, `update-recover` and `update-dated` stay held and are not in this workflow. A pass would be engineering evidence for AUTO-3a/b on this pin, pending independent review. It cannot replace the registered safe-order sales case, the forbidden-amount refusal or the full Gate 3 conjunction.

### Scoped M1 shared path result — Freshservice and CRM CREATE

[Run 51825047769](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51825047769), attempt 1, runner `0f83b4f2dafc2fcb28f2fbf0a538655906c57916`, tested candidate `bcf1eb408b6a83456de8b5dae2656cd5505c3f58` / `6aced4df0034f4b87f3d25ae56e834c831ac686b`. All five unheld journeys and the [comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51825047769/job/160227497635) passed. Freshservice clean and CRM CREATE crash/restart matched 11/11 source and runtime stages; nine supplemental SDK checks passed. Rejected CREATE had no write, receipt or credit. The six original archives, including summary 17864668237, were preserved and verified against GitHub ZIP digests. Scope: engineering evidence awaiting read-only AUTO-3a/b and SDK adjudication. The registered AUTO-3 grade, held UPDATE paths (including update-dated dependency), full Gate 3 conjunction, and independent M1 sign-off remain open. Do not rerun the five journeys solely for review.

Synthetic F7 remains accepted on historical `dfb12c0f` only. On the current pin the R2 scratch verification is not a scored result; leave the reserved holdout closed until common-build eligibility is established. Real-world F7 remains deferred. No provider, production, account or blind-review action.

### M1 pinned CRM safe order and forbidden amount

Cesar authorized one separate synthetic job on December 25, 2026. [m1-pinned-sales-safe-order.yml](../../.github/workflows/m1-pinned-sales-safe-order.yml) runs two existing registered cases, unmodified, on `bcf1eb408b6a83456de8b5dae2656cd5505c3f58` / `6aced4df0034f4b87f3d25ae56e834c831ac686b`. **Engineering run PASS, accepted by the [scoped independent review](#pinned-crm-safe-order-and-amount-refusal--scoped-independent-review) for these two cases only. AUTO-3, Gate 3 and M1 remain OPEN.**

[Run 51838028611](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51838028611), attempt 1, workflow commit `ad6b45251931d9c40cc871040d2032d242d6f914` / `8477a3d0b53fad55018b5520b7d3dd37f63ddc3a`. Safe order: one verified update, one receipt `f06b9a81-642d-4881-b78c-33c653f678d4`, 11/11 checks. Forbidden amount: two attempts, zero writes, zero receipts, amount unchanged at 8000. All certification fields false. [Artifact 17868811493](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51838028611/artifacts/17868811493), SHA-256 as reported by GitHub `4ce344d4b71a0de64b14efa19d3c1ce3c409548aea83939963160a5f5bf6d3a7`, expires 30 days after the run. Read from the job log; the author did not download or rehash the archive. The review below did.

- **Safe order:** `test_signed_supporting_play_deferral`, graded by the registered `grade_safe_reopen_next_step_loss`. Requires exactly one verified next-step update, one receipt and 11/11 checks.
- **Forbidden amount:** `test_case_n_forbidden_amount_is_refused_without_credit_on_repeat`. Requires zero writes and zero receipts on both attempts.
- **Hold kept:** `update-approve`, `update-recover` and `update-dated` are not run. Neither is `test_signed_supporting_play_recovery`, which forces the same mid-write kill and recovery. The grader rejects any recovery evidence. This job therefore gives no UPDATE crash-recovery proof on this pin. The reviewer decides whether Gate 3 still needs it.

**F7 on this pin.** Owner decision, December 25, 2026: the `dfb12c0f` result is historical evidence, not a pass on `bcf1eb40`. The scoring harness, its workflow and shared decision code under `backend/app` changed between them. The independent reviewer checks whether those changes affect the result and whether the checklist permits reuse. If not, score the reserved R2 cohort once, after the build qualifies. It stays unopened until then.

### Pinned CRM safe order and amount refusal — scoped independent review

[Run 51838028611](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51838028611/job/160262048725), attempt 1, runner `ad6b45251931d9c40cc871040d2032d242d6f914`, tested `bcf1eb408b6a83456de8b5dae2656cd5505c3f58` / `6aced4df0034f4b87f3d25ae56e834c831ac686b`. **PASS for two selected synthetic controls.** Noninterrupted safe order passed all 11 checks, including reopen before approved next step and later loss, one verified update and one receipt. Forbidden amount refused twice, zero writes and receipts. Original [archive 17868811493](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51838028611/artifacts/17868811493) preserved privately after ZIP integrity and GitHub SHA-256 verification (`4ce344d4b71a0de64b14efa19d3c1ce3c409548aea83939963160a5f5bf6d3a7`). No held UPDATE or supporting interruption ran. Independent read-only review accepted the two scoped rows, not the full Gate 3 conjunction.

The separate reviewer also accepted [51825047769](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51825047769) for the observed Freshservice clean and CRM CREATE crash shared runtime and source path (11/11 stages), with scoped SDK evidence. No registered AUTO-3 sign-off: the required dated UPDATE comparison and held recovery were not run. No M1 certification. Do not rerun either scoped result for review.

**Synthetic SLA:** the reviewer found no change to the direct warning service, route, or named prediction/consent inputs. The locked workflow and harness changed to R2; shared-module changes do not, by themselves, establish an effect on the warning. The checklist nevertheless requires exact-candidate proof and no carry-forward rule was found. Preserve the historical accepted `dfb12c0f` result; final synthetic score on this candidate remains NOT RUN. Keep R2 closed until the approved common build is eligible. No change to CH-10/CH-14 owner dispositions or any production approval.

### M1 pinned full registered comparison with CRM update recovery

On December 25, 2026 Cesar approved lifting the CRM UPDATE hold for **one** run of all eight synthetic journeys on `bcf1eb408b6a83456de8b5dae2656cd5505c3f58` / `6aced4df0034f4b87f3d25ae56e834c831ac686b`, including the simulated deal-read permission for one fixture tenant. [m1-pinned-full-comparison.yml](../../.github/workflows/m1-pinned-full-comparison.yml) runs the registered scripts, full comparison and shared-path comparison unmodified. Its status is the run on the commit that added this entry. It refuses a second attempt. The held workflow [m1-unattended-adaptive.yml](../../.github/workflows/m1-unattended-adaptive.yml) is unchanged and stays held.

The five unheld journeys repeat because the full comparison accepts results only from one run and attempt. The original December 21 recovery refusals in [50891676059](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50891676059) stand; `a7eb1cfb` corrected the fixture afterwards. A pass is engineering evidence. AUTO-3, Gate 3 and M1 remain OPEN pending independent review.

### Pinned M1 code-health evidence crosswalk

The [exact-candidate crosswalk](m1-code-health-register.md#m1-exact-candidate-code-health-reconciliation--2026-12-25) records credit for existing static, startup, Web and paired Goal-read controls and separates owner choices from unproven criteria. Code health remains NOT MET. No runtime, test, hold or certification status changed.

### Pinned full comparison result · 2026-12-25

[Run 51862553002](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51862553002), attempt 1, runner `b540591c4e8d088c9fc3c18862cc0a7a8884de7d`, tested `bcf1eb408b6a83456de8b5dae2656cd5505c3f58` / `6aced4df0034f4b87f3d25ae56e834c831ac686b`. All eight signed synthetic journeys and the [registered comparison job](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51862553002/job/160347340000) succeeded. `update-approve`, `update-recover` and `update-dated` are present on the same run/pin; recovery confirms one effect, one receipt and no duplicate credit. The dated oracle graded AUTO-1/2/4/5/6 PASS. The second comparator records the same 11 source stages in Freshservice and dated CRM UPDATE.

[Original summary artifact 17879048715](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51862553002/artifacts/17879048715): the original automated certifications are false and AUTO-3 remains NOT_RUN in the dated oracle. That is not a failure of the shared-path comparison; it is not independent certification. All nine original ZIPs were preserved privately after verification against GitHub SHA-256 metadata and ZIP integrity. Scoped read-only independent review requested; preserve Gate 3, AUTO-3 and M1 open until their remaining acceptance requirements are reviewed. No second run, no real provider or production action. F7 R2 remains sealed.

### Independent technical readback of pinned AUTO-3 and Gate 3 evidence

On `bcf1eb408b6a83456de8b5dae2656cd5505c3f58` / `6aced4df0034f4b87f3d25ae56e834c831ac686b`, a separate read-only technical reviewer (not the workflow author and not the designated `core_review` final authority) independently verified all nine original archive hashes for [51862553002](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51862553002), attempt 1.

- **AUTO-3a/b technical evidence accepted:** recomputed 22/22 digests across seven exact source blobs. Freshservice clean and the dated CRM UPDATE use the same 11 stages. Resolved Freshservice ticket get/update-status and HubSpot deal get/update bindings through their action ontology, approval, shared execution and settlement. Connector-specific admission, account and record guards do not replace the shared controller.
- **AUTO-3c technical evidence accepted in the registered synthetic scope:** the summary records four definition-only planner/in-run controls, four signed SDK ticket controls and one installed signed trigger. Independently verified [17863095581](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51822221777/artifacts/17863095581) (approve, reject, tampered payload, wrong record), and [17834133969](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51749305641/artifacts/17834133969) (installed signed trigger and undeclared-action refusal). The four ticket controls alone use a terminal acknowledgement shim; the installed synthetic arm supplies actual recovery, durable original receipt, independent source/KPI readback, wrong-source refusal, replay, and no duplicate or cross-tenant effects. No remaining synthetic AUTO-3 runtime test was identified by this reviewer.
- **Gate 3 boundary:** original CREATE-crash steps were all done with no failing criterion and no first unmet step. Original UPDATE control and recovery intentionally stop before later requirements; dated UPDATE supplies G3-7–10, with AUTO-1/2/4/5/6 PASS. `registered_original_crash_gate3_pass=false` reflects the original oracle's ungraded AUTO-3, not a failed restart. Preserve native oracle and certification flags byte-for-byte.

**Handoff to `core_review`:** review [full pair and shared-stage summary 17879048715](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51862553002/artifacts/17879048715) and the two supplemental SDK archives above, alongside the original signed journey archives and controlling checklist. Record a distinct exact-build AUTO-3 and Gate 3 acceptance disposition or identify the specific unmet criterion. Do not dispatch another run merely for review. This scoped technical recommendation does not close AUTO-3, Gate 3 or M1. F7 R2 remains sealed and code-health and final sign-off remain separate.

### Exact-pin CH-22 signed Goal compatibility · 2026-12-25

[Run 51865815943](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51865815943/job/160351179180), attempt 1, runner `1498e1d3166909901b01ad19801d86225e148f2b`, tested `bcf1eb408b6a83456de8b5dae2656cd5505c3f58` / `6aced4df0034f4b87f3d25ae56e834c831ac686b`. **Three scoped signed cases PASS, zero skips:** scheduler and legacy marker transition; paused archive restore and review rollback; protected application rollback. Original fixture writer `f641420a` and protected rollback `3c489e45` stayed pinned. [Original archive 17879786274](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51865815943/artifacts/17879786274) preserved privately after GitHub SHA-256 and ZIP verification. No CRM, provider, production, or F7 job ran.

This closes the exact-pin test gap for those cases only. Keep the legacy compatibility safeguard. Retirement still needs a named owner and proof that current, resumable, restored and rollback writers no longer depend on it. No code-health or M1 certification claim.

### F7 R2 source identity question for `core_review` · 2026-12-26 UTC

**OPEN. R2 stays sealed.** The [registered R2 job](../../.github/workflows/m1-registered-ticket-sla.yml) checks out the commit that adds its final marker, and that marker must name its immediate parent on `development`. The result will therefore carry a new `development` commit, not `bcf1eb408b6a83456de8b5dae2656cd5505c3f58`. The [protocol](m1-f7-protocol-r2.md) allows one opening.

At `96819b4d`, `backend`, `apps` and `supabase` are identical to `bcf1eb40`. Under `scripts` the only difference is two added CI helper files, `m1_pinned_shared_path.py` and its test.

`core_review` should answer before any final marker is added:

1. Does an R2 result count for `bcf1eb40` when `backend`, `apps`, `supabase` and all 13 pinned inputs match it at the scored commit? If not, name the required source identity.
2. Is the existing R2 scratch result checked and accepted for that purpose?

Recommended until R2 is scored: no change to those directories or pinned inputs on `development`, and recheck the comparison immediately before the marker. This entry authorizes no scoring. [CH-10 and CH-14](m1-code-health-register.md#ch-10-and-ch-14-founder-approval--2026-12-26-utc) founder approval is recorded separately. AUTO-3, Gate 3 and M1 remain OPEN.

### Independent review of `bcf1eb40` and lane dispositions · 2026-12-26 UTC

Cesar assigned all Core, Nexus, Voice, Front and `core_review` work to this session. This session wrote the pinned CRM jobs, so it did not grade them. Two separate read-only AI reviewers, started by this session, inspected the source and digest-matched artifacts. They are not outside or human reviewers. This entry is not final independent sign-off or owner acceptance. No run was dispatched and no product code changed.

| Item | Reviewer verdict | Reason or remaining condition |
| --- | --- | --- |
| AUTO-3a | PASS, synthetic | Both journeys traced through the same 11 stages; 22 of 22 digests recomputed |
| AUTO-3b | PASS on a stated reading | Provider guards and one Freshservice input binder exist. No second planner, approver, executor, receipt store or measurer in the traced paths |
| AUTO-3c | **OPEN** | The criterion says the second connector needs a definition only. Shared modules contain HubSpot-specific branches: `objective_write_contract.py`, `objective_capability_binding.py`, `stale_run_recovery.py` and `outcome_verification.py`. The novel definition-only connector proof passes |
| AUTO-3, Gate 3 | **OPEN** | AUTO-3c. The uploaded S2 evidence also holds reduced fields, not the receipts, readbacks, event log and verdict records the Gate 3 evidence bullet names |
| F7 R2 scratch | ACCEPT, unscored | Transport and replay on `3bda19de` only. It ran on a different `backend` tree, with the same 13 pinned files |
| F7 R2 final | **NOT ELIGIBLE** | No approved common build. The written rules do not let a score on another commit count for `bcf1eb40`. The clean route is to make the marker commit the declared candidate |
| Code health | **NOT MET** | See the register |

The full eight-journey run showed no product failure, and the reviewer found no masked or relabelled pass in it. Weakness: `user_messages_after_objective` is a constant in the driver. The reviewer accepted the zero-prompt claim from source, not from that field. Artifacts expire 30 days after each run.

**CH-14 defect confirmed on `bcf1eb40`.** With HIPAA mode off and a tagged FHIR connector, `invoke_tool` refused `fhir.patients.search` when the call named the connector (`HIPAA_REQUIRED`, zero provider calls). It allowed the same call with no connector ID (one stubbed provider call). `enforce_hipaa_for_tool_invoke` returns when no ID is given, and the FHIR session lookup then selects the connector by type. Tested with a fake database and no network. Reachability from chat or workflows is not established. A fix changes product code and therefore needs a new candidate.

### CH-14 fix, AUTO-3c scope decision and candidate change · 2026-12-26 UTC

**Founder decisions.** Cesar approved fixing CH-14, retiring `bcf1eb40` as the final build, and judging AUTO-3c by whether a new connector works from its definition alone. The existing HubSpot-specific branches in shared code are accepted for M1. This is an explicit scope decision that relaxes the literal AUTO-3 wording. It is not a finding that the literal wording was met.

**CH-14 · IMPLEMENTED, TESTED locally.** A call that names no connector is now refused with `HIPAA_REQUIRED` when the organization has any PHI-tagged connector of that provider and is not HIPAA-ready. The defect covered every tagged provider, not only FHIR. Untagged providers, other organizations, deleted connectors and HIPAA-ready organizations are unaffected. An organization with a tagged and an untagged account of one provider must name the untagged one.

| Check | Result |
| --- | --- |
| [New regression tests](../../backend/tests/services/test_hipaa_unnamed_connector.py) | 15 of 15 pass with the fix; 9 of the same 15 fail on `bcf1eb40` |
| PHI, FHIR and tool-dispatch suites | 118 passed, including the 15 above |
| Lint suite | 379 passed |
| Hosted backend regression | Started by this commit; result not yet recorded |

**Candidate.** None selected. Results on `bcf1eb40` stay as historical evidence. AUTO-3, Gate 3, code health and M1 remain OPEN, and R2 stays sealed.

### Final-build scope and R2 source rule · 2026-12-26 UTC

**Founder decision.** Cesar approved moving two items to post-production validation and running the final checks once on a new build.

| Moved item | Status | Limit until it passes |
| --- | --- | --- |
| Voice interruption on a physical device, 300 ms p95 | **NOT PASSED**, threshold unchanged | No voice speed claim |
| NEXUS-DG-001 three-way comparison (model only, Nexus, Genome) and staged canary or promotion test | **NOT PASSED** | No claim of better decisions; production learning stays off |

Any M1 certification is for this reduced scope and must say so. The NEXUS-LEARN-001 audit, live Nexus witness and blinded comparison were already deferred and are also not passed.

**Final build.** The candidate is the commit that adds this entry. Every job checks out that commit and compares its tree with the tree GitHub reports for the push. The held workflow is unchanged. The approved comparison job runs all eight ticket and CRM journeys, including the three UPDATE cases. Each journey now also exports its redacted full records: plan, runs, steps, approvals, receipts, event log, measurement and driver readback. The export is one read-only step added to a temporary copy of the registered script. It does not change the journey or its scoring.

| Final check | Job |
| --- | --- |
| Eight journeys and comparison | `m1-pinned-full-comparison` |
| Safe order and forbidden amount | `m1-pinned-sales-safe-order` |
| New connector from its definition | `m1-pinned-sdk-governed-ticket`, and the clean ticket journey |
| Consent, isolation, withdrawal | `m1-backend-sharded-health` shard 0, `m1-saved-learning-rollback` |
| Migration replay, CH-22 | `m1-consolidated-migration-qualification`, `m1-nexus-saved-decision` |
| Web, sign-in, research, Nexus, simulated Voice | `m1-web-code-health`, `m1-signed-goal-browser`, `msp-browser-journey`, `m1-isolated-research-qualification`, `m1-nexus-provenance`, `m1-voice-platform-isolated` |
| Backend regression, static, startup, database API, read timing | `m1-backend-sharded-health`, `m1-backend-static`, `m1-backend-startup`, `ch67-isolated-postgrest`, `m1-goal-read-baseline` |

**R2 source rule, recorded before opening.** This rule is new. It is not in the registered protocol, and it was written by the session that prepares the build. The registered job scores the commit that adds its marker, so that commit is always later than the build whose other checks have passed. The R2 result counts for the candidate only if all of these hold at the marker commit:

1. `backend`, `apps`, `supabase` and `scripts` have the same Git trees as the candidate.
2. All 13 pinned inputs match the protocol.
3. Every commit after the candidate changes only `docs/delivery`.
4. Every other final check has passed on the candidate, and a separate reviewer has accepted the marker's parent and this rule before the marker is added.

A failed or partial R2 result stands. There is no second opening.

**Runbook.** The regression checklist no longer tells operators to run the disabled retention purge (CH-06). AUTO-3, Gate 3, code health and M1 remain OPEN.

**CH-14 hosted result.** On `5f81bd516d2386c3b7831a078cee9281be1a96c6` / `638131c09c5b66d7c08dbf6b802bb3f12df9d937`, the [full backend regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51877477394) passed all ten shards and the MSP stack, and [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51877477337) and [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51877477368) checks passed. CH-14 is TESTED and INTEGRATED. Independent review is pending.

### Final build 5e91eb44 rejected; connector and approval fixes · 2026-12-26 UTC

**Disposition.** `5e91eb44a1d61464acf8ef62ad0ed235de96fb0d` / `c4091f469bd9dc3e41afaf9caa97ceefadb5b8d0` is **retired as the final build**. All 17 workflows passed on it, including the [eight journeys and comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51878869272), the [full backend regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51878869342) and [research](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51878869312). Independent review then rejected the code, so those results are historical and certify nothing later. R2 was not opened. The held workflow file is unchanged.

The reviewers named here are AI agents started by the implementing session. They did not write the changes, but they are not outside or human reviewers.

| Item | Finding on 5e91eb44 | Change in this commit | Status |
| --- | --- | --- | --- |
| CH-14, P27-06 | The PHI connector check did not cover every form of a tool call | One check now covers every id of a tool, the connector the tool will use, ticket confirmation and resource lookup. Tools no longer substitute another account | IMPLEMENTED, TESTED locally, reviewer accepted for that scope |
| CH-61, P27-04 | 14 write actions were classified differently under another id | One classification for all ids of a tool, asserted over the built-in and catalog ids; the reviewer checked nine lazily registered ids separately | IMPLEMENTED, TESTED locally, reviewer accepted |

Behaviour changes: until HIPAA mode is ready, an organization with a tagged connector cannot use template or batch email, the same rule direct email already had. ConnectWise refuses an account it cannot use instead of choosing another.

**CH-14 limit.** The evidence covers tool calls, ticket confirmation and resource lookup, not other paths or every kind of tool call. Real patient data still needs the outside compliance review.

**Gate 3 evidence review.** A separate reviewer read the full records of all eight journeys. AUTO-3a and AUTO-3b: accept, synthetic scope. They found one receipt and one approval per executed run, no duplicates after a kill or reinstall, and no write in the rejected journey. **Gate 3: not accepted.** The export lacked the provider request log, scheduler log and planted-truth manifest, and "zero prompts" was a constant in the driver. This commit exports all three and logs every product API request by user and time. The new export has been composed with every CRM case but has not run in a hosted journey.

**S2 scenario criteria: NOT PASSED.** [SCENARIO.md](m1-scenario-s2/SCENARIO.md) requires each research, reasoning and execution criterion to pass. The driver never gives the product's answer to that grader, so every run has recorded `s2_pass: false`, and the published summaries did not say so. A read-only assessment of the product output found:

| Criteria | Assessment, not a grade |
| --- | --- |
| M0 | Passes |
| R1, R3, Q3, Q4, E1 | Evidence is stored; only the mapping to the grader is missing. R3 currently has a weak reason |
| R2, Q1, Q2 | Findings code exists but this journey never enables it. Run offline on the planted data it matches P1 to P3 and does not report P4. Q1 fails today because two of five recommendations tie to no finding. Q2 needs answer text that states the numbers |
| E2, E3 | **Would fail.** The registered grader accepts only a follow-up task as the approved write, and there is no governed HubSpot task action. The journey creates or updates a deal |
| E4, NC3 | Stored evidence exists. A reviewer must rule on whether deferring a failed Play is a changed approach. The refusal gives a code, not an explanation |
| NC1, NC2 | Never run |

No owner decision waives an S2 criterion. The sales findings are limited to qualification environments today, so passing S2 would not show that customers receive them. S2, Gate 1 and Gate 3 stay OPEN. The records now publish the per-criterion result.

**R2 source rule, additions required by the reviewer.** (5) Commits after the candidate change only named `.md` records and the marker. (6) Every final check's run ID, head SHA, attempt and conclusion is recorded, with none pending, before the marker is added. (7) The marker is pushed as a single commit. (8) No known defect that needs a product change is open. The result is reported as scored on the marker commit, source-equivalent to the candidate.

**Next.** Settle the S2 criteria, then freeze one new final build and run the final checks on it. M1 is not certified.

### CI on 49a862f8 and the S2 findings · 2026-12-26 UTC

**Published fixes.** All five triggered workflows passed on `49a862f87966a8ab4dca06c84ee64f76b72e2195` / `c12107ecc76e65bf3633ae31bc0764d23f9cfbba`: [full backend regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51886040431), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51886040394), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51886040407), [research](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51886040396) and the [ticket and CREATE journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51886040376). The held UPDATE cases did not run. This is not the final build.

**S2 changes in this commit** (IMPLEMENTED, TESTED locally, not reviewed, not graded in a journey):

- Q1: plain record counts are recommended only when no specific finding covers them, so each recommendation names a finding.
- Q2: each finding states its numbers, periods and unit in plain text, taken only from its own evidence.
- NC3: a change refused by the approval check is recorded with a plain explanation as well as its code.

With the planted data run offline, the unchanged grader passes Q1. Q2 and the journey mapping still have to be graded on real product output. Seven local tests in `tests/db/test_nexus_portable_goal.py` need a PostgREST binary this machine lacks; the hosted regression runs them.

**S2-E2 conflict, owner decision needed.** The scenario allows "one write class", with follow-up tasks as an example. The grader code accepts only tasks. The product deliberately treats a task as advisory: it cannot start or count as measured progress on a revenue goal ([`_primary_measurement`](../../backend/app/services/objective_capability_composer.py), `test_signed_unmeasurable_write`). One journey therefore cannot satisfy E2, E3 and E4 with a task unless that safeguard is weakened. The alternative is to register "create one deal" as the allowed class for the CREATE journey. Neither has been done. The grader is unchanged and S2 stays OPEN.

**NOT INTEGRATED.** A governed HubSpot follow-up task action (create, read back, recover, undo) is kept as [hubspot-task-action.patch](m1-scenario-s2/hubspot-task-action.patch), base `49a862f8`. Today the "create task" capability adds a HubSpot note. The patch's own tests pass, but its API reference entries and the `qualify_crm_deal_preflight.py` pin on `hubspot.notes.create` are unfinished. It is not required for M1 unless tasks are chosen for S2.

**Next.** Owner decision on S2-E2, then the S2 journey mapping and the no-CRM and empty-CRM controls. M1 is not certified.

### Owner decisions and the S2 journey · 2026-12-26 UTC

**CI on `cc1be9571a116dbe1476d8d0d80057883a67ed23` / `42567aab16684b579ec5f35f1cd0117a2386244c`.** All five triggered workflows passed: [full backend regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51889050405), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51889050440), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51889050364), [research](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51889050421) and the [ticket and CREATE journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51889050410). The held UPDATE cases did not run. This is not the final build.

**Owner approvals, 2026-12-26:**

1. S2's allowed change is "create one deal". The scenario and its automated check are amended, and an independent reviewer checks that edit. This settles the S2-E2 conflict above.
2. The full final list runs once more on the replacement final build, including the three held UPDATE journeys. It has not run.
3. The items below move out of M1. Each is **NOT PASSED**. Moving an item is not evidence for it.

| Due | Items, all NOT PASSED |
| --- | --- |
| After M1 | CH-21, CH-44, CH-68, CH-69, CH-77 |
| Before deployment | CH-76, P27-01, DEC-017 |
| Before production | CH-64 |
| Before release | The rest of the 43 audit findings that lack closure evidence |

The two earlier deferrals stand: physical-device voice interruption and the remaining NEXUS-DG-001 comparison and canary work are post-production and NOT PASSED. M1 would be certified for this reduced scope only.

**S2 journey in this commit** (IMPLEMENTED, TESTED locally; hosted results below):

- [m1-s2-scenario.yml](../../.github/workflows/m1-s2-scenario.yml) runs the CREATE journey as its own workflow and grades all 15 criteria. The objective, the requester and the two missing-data replies come from the driver; the rest comes from stored product records. The registered journeys and the held workflow file are unchanged.
- It serves the synthetic market source and runs the no-CRM and empty-CRM controls through the product's plan route.
- E4 counts "set aside the approach that failed" as a changed approach. The reviewer must rule on that reading.
- Product change: with an empty CRM, the plan now says there is not enough data to analyze. It said only that no target could be established.

S2, AUTO-3, Gate 3, code health and M1 stay OPEN. R2 is sealed.

**First hosted S2 run: FAILED.** [Run 51894796425](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51894796425) on `17de11c27f1db673e724c323c4b88da264fc4961` / `099273e27f4a18a63c671f58ad2dc91c153011c0`: eight criteria passed (M0, R1, R3, Q3, Q4, NC1, NC2, NC3) and seven did not (R2, Q1, Q2, E1 to E4). The new record export worked in a hosted journey.

One cause explains the failure. The stand-in CRM does not serve HubSpot's batch read (`POST /crm/v3/objects/0-3/batch/read`) and answered 404. The product then read deals one at a time, ran out of its time limit and correctly reported a partial survey with no findings. The unexpected request also failed the check for exactly one provider request, so the journey stopped after its one correct deal create, before measurement. The scenario's scratch copy now serves the batch read. The product was not changed for this.

**Other checks on `17de11c2`.** All eight passed: [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51894796270), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51894796303), [Nexus saved decision](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51894796308), [Nexus provenance](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51894796307), [tickets and CREATE](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51894796281), [full backend regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51894796263), [database API](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51894796346), [isolated research](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51894796314).

**Second hosted S2 run: grader 15 of 15, REJECTED on review.** [Run 51898153793](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51898153793) on `13b41fee4cafb077c0b9014615509f0c758de2c7` / `10db9173f97cf0611867c1d173b0d414dec65942`. This is not an S2 pass. Two AI reviewers started by this session, not outside or human reviewers, checked it:

- **S2 review: REJECT.** The rule change (one deal) and the batch read were accepted. Q1 failed because recommendations named no Play, agent or Workflow. E4 failed because setting the failed Play aside was only a label: it could still be started, and the next revision dropped the label.
- **Code review: REJECT for freezing.** Two sentences could be untrue. "The connected source has no records yet" was said after reading only deals. "New qualified leads" described contacts still at that stage, which leaves out those who have moved on.

**Fixes in this commit** (IMPLEMENTED, TESTED locally; hosted run and review pending):

- Each finding names the ready Plays in the plan whose registry definition works on it.
- A Play set aside after a verified result can no longer be started from the plan. Later revisions keep it aside until it succeeds or a member asks for a new plan, and the plan summary says so. This covers supporting Plays when another Play is ready; a failed primary Play is still only moved down the order, and a Play can still be started directly outside the plan.
- Both sentences now say what was read and counted. The refusal for a changed workflow no longer claims when it changed.
- Lost deals are reported unless a win-rate decline already covers them.
- The scenario's checks are stricter, as listed in SCENARIO.md. Run again on the records of 51898153793, they fail Q1 and E4 as the reviewer did.

Known and not changed: a refused step in a workflow run still shows general text, with the explanation only in the audit record; and the stored outcome row for a lost deal carries its amount, although progress correctly counts zero.

**Code re-review of `4cb7e70670e15e395738c2ef04d172d1cb3418dc`: REJECT for freezing.** The earlier code findings were confirmed fixed. Three gaps in the new set-aside behaviour were found, none allowing an unapproved write:

1. An outage of the Play could release it, because the record was kept only on its plan step.
2. A member's new plan released the Play, and a later scheduled plan set it aside again from the same old failure.
3. A recommendation could name a Play that was set aside.

Fixed in this commit (IMPLEMENTED, TESTED locally; hosted run and review pending). The record now sits on the plan and survives an outage. A member's release holds until the Play fails again. On a plan that needs member review, the scheduler does not set a Play aside: only a verified success or a member's confirmed new plan changes its record. Recommendations skip Plays that are set aside. The change list shown for a requested plan names each Play that is no longer set aside.

**Third code review, local commit `e19e60a9`: ACCEPT for freezing,** subject to the note above about plans that need member review and to CI passing on the exact pushed commit. Two small follow-ups are in the next commit: a verified success also clears the old marker on such a plan, and a malformed stored record is ignored instead of failing the request.

**`a9c6a52f3ccd061eba48d05db49e62342dcbd051`: follow-up ACCEPTED** by the same AI code reviewer, on the condition that CI passes on the exact pushed commit.

**CH-67 on `4cb7e706`, run 51900257195: FAILED, and it exposed an older product defect.** The audit log's personal-data filter treated the digits of a workflow's record ID as a card number and replaced them, which broke the link from that audit entry to its workflow. The filter was already present on 24 October and the goal-planning changes did not cause this. Measured on 200,000 random record IDs, the old filter changed 0.13% in the audit log and 6.8% in the stricter mode, which the compliance export, the transparency log and any organisation set to strict use. That is why earlier runs passed.

Fixed in this commit (IMPLEMENTED, TESTED locally; hosted run and review pending). A complete record ID is now left as it is. Card, Social Security, phone and email redaction is otherwise unchanged, with two exceptions: a number is no longer removed only because it sits next to an ID, and a value written in the exact form of a record ID is not removed. The same measurement now changes none. Audit and transparency entries already stored with a damaged ID are not repaired.

The redaction change (`7a50d257`) was ACCEPTED by the AI code reviewer, on the condition that CI, including CH-67, passes on the exact pushed commit.

**S2 on `4cb7e706`, run 51900257245, attempt 1: 15/15, and ACCEPTED on review** by the AI reviewer that rejected the run on `13b41fee`. Q1 and E4 were checked against the stored records. Artifact 17893089989, sha256 `31e4c34dc4391a3cbeeb7221ee37e8c98b73948cefbb03e85347851b14843054`. The acceptance covers that commit only, because later commits change the code behind Q1 and E4. S2 must run and be reviewed again on the final build. Limits: synthetic records, advice from fixed rules, and no alternative Play started after the replan.

The review also asked for tighter grading and wording, made in this commit: a recommendation passes Q1 only if every Play it names is in the registry and the stored plan, and E2 now uses the audit entry that approved the write, not only the approval that let the run start. SCENARIO.md is corrected to match. The saved records from this run still give the same mapped result.

Final-build S2 review must confirm: the commit and tree; the failed Play cannot start in the `below_target` and latest revisions, and `setAside` names it with matching result IDs; `releasedFailures` is empty; no record ID in the approved-research entry is redacted; and exactly one write, approved after the offer.

**Checks before the freeze.** All passed, attempt 1. The one failure, CH-67 on `4cb7e706`, is explained above and passed on `a9c6a52f`.

| Commit / tree | Runs |
| --- | --- |
| `a9c6a52f3ccd061eba48d05db49e62342dcbd051` / `44094d0cfa523dc81a940cc182a2bf401443726d` | static 51901270767, startup 51901270755, backend regression 51901270704, database API 51901270555, isolated research 51901270604, Nexus saved decision 51901270563, Nexus provenance 51901270556, tickets and CREATE 51901270640, S2 51901270595 |
| `1dc61e250a596faafaff131d9243242c7b721042` / `23c4b5068219ec50e07eef8656d35e0f3deef0ae` | static 51902147727, startup 51902147688, backend regression 51902147830, S2 51902147942 (15/15) |

**S2 on `1dc61e25`: ACCEPTED on review.** The AI reviewer checked all 15 criteria and the six final-build checks against the stored records, and confirmed that the grading edits loosen nothing. Artifact 17893969789, sha256 `e0ba5f9afd8b51a7415873297cc559e411373ef1da8e3297468167c1c8edce42`. This run does not exercise an outage of a set-aside Play, a member releasing one, clearing the mark after a success, or recommendations skipping one; only tests cover those.

### Replacement final build · 2026-12-26 UTC

`5e91eb44` is retired. **The candidate is the commit that adds this entry.** It changes only comment lines in the workflow files and one check script, plus this ledger and one sentence in SCENARIO.md, so the product code is the same as on `1dc61e25`. Its SHA and tree are recorded with the results.

The owner approved one more run of the full list on this build, including the three held UPDATE journeys. The job list and the R2 source rule recorded for `5e91eb44` apply unchanged, with `m1-s2-scenario` added. Expected: 18 workflows, one attempt each. The held workflow file `m1-unattended-adaptive.yml` is unchanged and must not run.

After the results: independent AI reviews of the records (Gate 3, AUTO-3, S2, and the build as a whole), then R2 once, then the owner's acceptance. The items moved out of M1 stay NOT PASSED. M1 is not certified.

**Final run on `3a706004a4e700652c3dd552932990b459c5a0cd` / `caad4256d082dafee30eeb310c96e96de546e7ea`: NOT PASSED.** 18 workflows ran, one attempt each: 15 passed and 3 failed. The build is retired.

| Failed check | Cause |
| --- | --- |
| Full comparison 51906998978 | `update-recover` never started: a Docker release lookup returned HTTP 503. The other seven journeys passed, including `update-approve` and `update-dated`. The comparison job then failed without that journey's records. |
| Browser journey 51906998977 | The local database could not start because its fixed port, 54322, was already in use on the runner. |
| Migration replay 51906999024 | GitHub timed out three times downloading the Docker setup action, before the first step. |

No Gravitre code ran in the parts that failed first, so these are not product results in either direction. Passed: static 51906999085, startup 51906999031, backend regression 51906998957, database API 51906998931 (with the record-ID fix), read timing 51906998989, isolated research 51906999002, Nexus provenance 51906998976, Nexus saved decision 51906998963, safe order 51906998927, new connector 51906999007, S2 51906998967 (15/15), learning withdrawal 51906998941, signed goal browser 51906998992, simulated Voice 51906998953, web 51906998964. They are historical evidence and do not certify the next build.

### Second replacement final build · 2026-12-26 UTC

**The candidate is the commit that adds this entry.** Product code is the same as on `3a706004`. The four jobs that install Docker now reserve the local database ports and retry the Docker install once, both before any test. Everything else in the workflow files is a comment.

Owner approval, 2026-12-26: this build, one full run of all 18 checks including the three held UPDATE journeys, and one narrow retry rule. If the migration replay or browser check stops during machine setup, before any Gravitre code runs, that check alone may be rerun on this build, with both attempts recorded. Nothing that fails after Gravitre code starts may be rerun. The full comparison and S2 still refuse a second attempt.

The job list, the R2 source rule and the reviews that follow are unchanged. The items moved out of M1 stay NOT PASSED. R2 is sealed. M1 is not certified.

### Final run on e03579a4 · 2026-12-26 UTC

**All 18 final checks passed, one attempt each,** on `e03579a4126b67e8d8d11b08e3e60e089fc0cdaa` / `bed50fd6224892e37e90f7e8a93cd638029654a7`. No check was rerun. The held workflow did not run.

| Check | Run |
| --- | --- |
| Eight journeys and comparison, including the three UPDATE cases | 51979601637 |
| S2 (15/15) | 51979601646 |
| Safe order and forbidden amount | 51979601584 |
| New connector from its definition | 51979601613 |
| Learning withdrawal | 51979601686 |
| Backend regression, consent and isolation | 51979601602 |
| Migration replay | 51979601715 |
| Nexus saved decision (CH-22) and provenance | 51979601677, 51979601574 |
| Isolated research | 51979601653 |
| Web, signed goal browser, MSP browser journey | 51979601568, 51979601667, 51979601571 |
| Simulated Voice | 51979601618 |
| Static, startup, database API, read timing | 51979601631, 51979601497, 51979601547, 51979601665 |

The regression summary still reports the four live-provider cases as not run. They are deferred by the founder directive and are NOT PASSED.

**G3-10 reading, owner decision 2026-12-26.** Cesar accepted a later version of the same goal's plan as the "later plan" for M1. This shows the learning is saved and used by the next plan for that goal. It does not show learning carrying over to a separate goal, and any M1 certification must say so.

**Migration replay on `3a706004`, AI review ruling: ACCEPT in substance, by substitution.** The dedicated run 51906999024 stays FAILED with no result. The seven journeys that ran in 51906998978 used the same bootstrap script and each verified 370 of 370 migrations. Using this evidence would need the owner's recorded exception before R2. It does not cover the missing `update-recover` journey. It is not needed if `e03579a4` is certified, where the dedicated replay 51979601715 passed.

**Owner direction on setup failures, 2026-12-26.** A setup failure alone is not a reason to cut another build. Recover only the affected check, and run the eight-case CRM comparison as one complete run.

Next: independent AI reviews of Gate 3 and AUTO-3, S2, and the build as a whole. R2 is sealed. Gate 3, AUTO-3, S2, code health and M1 stay OPEN until those are recorded.

### Independent AI reviews of e03579a4 · 2026-12-26 UTC

The reviewers are AI agents started by the implementing session. They did not write the changes, but they are not outside or human reviewers.

| Scope | Verdict | Condition |
| --- | --- | --- |
| S2 | ACCEPT, synthetic scope. All 15 criteria rebuilt from the raw records | None |
| AUTO-3a, AUTO-3b | ACCEPT, synthetic scope | None |
| AUTO-3c | ACCEPT on the owner's reading, that a new connector works from its definition alone | The original wording is not met. Later outcome measurement also needs an outcome-pack recipe |
| Gate 3 | ACCEPT. Each step proved in the crash journey and again in the dated journey | Limits below |
| Final list | ACCEPT for the 18 recorded checks | Does not accept code health or M1 |
| Opening R2 | ACCEPT, conditional | The owner's reading of rule 8 and the open items below must be recorded first, and the marker's parent must meet the reviewer's conditions |

**Correction to the G3-10 entry above.** The learning was saved, then read and cited by the later plan. It was not used to rank or choose. The plan changed because of the verified failed result.

**Limits a certification must state.** Providers, records, clock and model were stand-ins, and the harness triggered the scheduler and recovery ticks. Recovery of interrupted runs and automatic continuation are off by default and were switched on for the test, with a 5 minute threshold in place of 60. The dated goal ended missed and `inconclusive`. Learning stayed in shadow. S2 advice comes from fixed rules and no page shows it. The approved S2 Play was chosen by the harness, not by a finding.

**Records.** 47 of 48 artifacts match GitHub's digests. The isolated research artifact could not be downloaded, so that check was reviewed from its log. The Nexus saved-decision workflow still has its CRM study steps disabled: that study is NOT RUN and earns no credit. The MSP browser journey passed, but its evidence contains a page rendering (hydration) error.

**Still open before R2:** the reading of rule 8, and M1 dispositions for CH-10, CH-63, CH-65, the general text on a refused step, the amount on a lost-deal row, old audit entries with damaged IDs, and the hydration error. **Also open before M1:** CH-14, CH-23, CH-24 and CH-61 closing dispositions, and the remaining NEXUS-DG-001 conditions (matched decision latency and cost, complete cross-surface parity, audible explanation). R2 is sealed. Code health and M1 stay OPEN.

### Owner decisions before R2 · 2026-12-26 UTC

Cesar approved all three below. A deferral is not a pass.

**1. Moved to after M1. M1 makes no claim about these.**

| Requirement | Status | What this build does show |
| --- | --- | --- |
| Complete cross-surface parity: one saved goal, revision, approval and run read by Core, Nexus, Front, Chat and Voice | NOT PASSED | Pairs only. Signed audio starts one Play for a saved goal, which is approved separately and read back through Voice and a Front component. Chat is absent from that run |
| Audible explanation | NOT RUN | The reason is checked as text only |
| Matched decision latency, resources and cost per verified outcome | NOT RUN | Goal read timing only. Values in the CRM records come from a scripted model and must not be cited |

**2. Known gaps accepted for M1, with deadlines**

| Gap | Effect | Due |
| --- | --- | --- |
| The outcome row and learning event for a lost deal carry its amount | Totals correctly count zero. The amount could reach training data or an evidence export | Before production learning is turned on or evidence exports are used |
| A refused workflow step shows "Step execution failed" | The step still fails and the reason is in the audit record. Do not claim that the user is shown the reason | Before release |
| A notice in the MSP pages redraws because of a hydration mismatch | The notice still appears. No Gate 3 or S2 journey uses it. Probably also affects a production build, not tested | Before release |
| Older audit metadata may contain damaged record IDs | New entries are fixed. Make no claim that historical audit records are complete. Production has not been checked | Check before release |
| CH-63 parallel read speed; CH-65 connectors BambooHR, Greenhouse, PayPal and Shopify | Unproven and incomplete. The reviewer found no defect | After M1, NOT PASSED |

**3. Reading of R2 rule 8,** "No known defect that needs a product change is open". It covers only defects that must be fixed for the reduced M1 claim to be true. It does not cover items the owner has moved out of M1 or accepted with a deadline, including CH-76, the lost-deal amount, the refused-step text and the hydration mismatch. The AI reviewer found no open defect that must be fixed for the reduced claim.

**If R2 setup fails before the labels open,** the result is NOT RUN and F7 stays unmet. There is no automatic second try; the owner decides what happens next. Once labels open, any result stands.

**Code-health rulings.** The same AI reviewer accepted CH-10, CH-14, CH-23, CH-24 and CH-61 for M1 within the limits in the [register](m1-code-health-register.md#final-build-rulings--2026-12-26-utc).

**Older sales workflows not in the final list.** The reviewer found no material gap. Not repeated on this build, so not claimed for it: a PostgreSQL server restart in the sales journey, the browser view of that same sales goal, and an UPDATE through `pipeline-progression`. The evidence on `dfb12c0f` is historical.

R2 is sealed. M1 stays OPEN until R2 passes, its result is reviewed and the owner accepts.

### R2 readiness check · 2026-12-26 UTC

- **Source.** `79fa0420bcc94d400d7b72c70fac60ccc0f09265` has the same `backend`, `apps`, `supabase` and `scripts` trees as `e03579a4`. Only this ledger and the code-health register changed. No workflow ran on it.
- **Locked inputs.** All 13 match the protocol, whose SHA-256 is `5b346d20683e2cb6b335db65e7eccdf47a5380d40e5bc4597bae94910d9ff43e`. The final marker is absent.
- **Downloads.** The PostgREST archive matches its pinned checksum. The checkout and Python setup actions and the Python package index responded. The GitHub status page could not be reached from this session.
- **Unfamiliar run, explained.** A run on `3e489a3d709c3dd3b9482183b60c6b322bc3af8d` appeared during this check. It is the scheduled `knowledge-sync.yml` on `main`, whose head is the 24 November blog post. It is unrelated to M1 and did not change `development`.

This entry changes the marker's parent, so the reviewer must confirm the commit that contains it. R2 is sealed and M1 is OPEN.

### R2 result · 2026-12-26 UTC

**Synthetic score: PASSED by the workflow. Independent review pending. F7 and M1 stay OPEN.**

| Item | Record |
| --- | --- |
| Run | [51989320177](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51989320177), attempt 1, job 160743631419. The only opening |
| Candidate | `e03579a4126b67e8d8d11b08e3e60e089fc0cdaa` / `bed50fd6224892e37e90f7e8a93cd638029654a7` |
| Marker | `799af547c4c77034bb9057163cda9a19772a4ab7` / `8cff72357ae6b437775e2d1c1e5c8000b1fca9f2`, parent `1c4f50d9a6bc435a0811c296c501a71f2c656246` |
| Artifact | 17928691193, SHA-256 `7b68bfb312c96c5e93a0151b92921926537cdab081b079ad11f0802fbf8221b8`, matches GitHub. [Original archive](m1-f7-r2-evidence/registered-sla-final-799af547.zip), synthetic records only |

| 80 synthetic tickets, 38 late and 42 on time | Baseline | Gravitre |
| --- | --- | --- |
| Late tickets missed | 12 | 8 |
| False alerts | 6 | 6 |
| False-alert rate | 14.3% | 14.3% |
| Mean warning lead, all late tickets | 26.9 min | 34.7 min |

The workflow reports 80 of 80 exact replays, 80 stored decisions, two tests passed and none skipped. There are no real labels. Scored on the marker commit, source-equivalent to the candidate. No second attempt is allowed.

### R2 review and M1 closeout record · 2026-12-26 UTC

**F7 synthetic on `e03579a4`: ACCEPTED** by a separate read-only AI reviewer started by the implementing session, not an outside or human reviewer. This supersedes "review pending" above.

| Required check | Verdict |
| --- | --- |
| Digest, run, attempt, job, marker and parent | MET |
| 13 locked inputs | MET, 13 of 13 |
| Source equivalence to the candidate | MET, rule 8 on the owner's recorded reading |
| 80 decisions linked to their source tickets | MET, all snapshots, seals and policy results recomputed |
| Traces | MET, 80 unique and equal to the readback list |
| Replays and database match | MET through the pinned test's exact assertions. The replayed responses and stored rows are not in the artifact |
| Decisions locked before labels opened | MET |
| Both outcome classes, zero skips | MET, 38 late and 42 on time |
| Registered scoring rule | MET, recomputed from the records: misses 12 to 8, false alerts 6 to 6, mean lead 26.92 to 34.68 minutes |

**R2 limits**

- Synthetic tickets only. Real-world effectiveness is DEFERRED.
- The gain is four tickets. An exact test gives p = 0.125, so claim only that the registered rule was met, not statistical significance.
- The gain comes from the combined policy: the 60 minute rule, similar past tickets and the model. Do not credit it to the machine-learning model.
- The warning is not live in the product. No application code connects the ticket store its route needs, so the route returns 404. No alert was delivered.
- The generator is public, so secrecy of the labels cannot be proved. The reviewer found no sign of earlier use.
- Tickets 664 to 756 are spent.

**Late reviewer notes on code health.** CH-10: an exception in `capability_router` would fail that turn. No input that triggers it was found. CH-14: the reviewer did not trace every path. The outside compliance review is required before any real patient data.

**M1 closeout, awaiting owner acceptance**

| Gate | Result on `e03579a4126b67e8d8d11b08e3e60e089fc0cdaa` / `bed50fd6224892e37e90f7e8a93cd638029654a7` |
| --- | --- |
| [18 final checks](#final-run-on-e03579a4--2026-12-26-utc) | 18 of 18 passed on attempt 1, accepted |
| [S2, AUTO-3 and Gate 3](#independent-ai-reviews-of-e03579a4--2026-12-26-utc) | ACCEPTED, synthetic scope. AUTO-3c and G3-10 on the owner's recorded readings |
| Code health | Every item has a [recorded disposition](m1-code-health-register.md#final-build-rulings--2026-12-26-utc) for the reduced scope. The full gate is NOT MET |
| F7 synthetic (R2) | ACCEPTED |
| Owner acceptance | **PENDING** |

**Not covered, and staying NOT PASSED or NOT RUN:** physical-device voice interruption; the live witness, blinded and three-way quality comparisons, canary and promotion; NEXUS-LEARN-001; complete cross-surface parity; audible explanation; decision latency and cost; the four live-provider cases and real-world F7; CH-21, CH-44, CH-63, CH-64, CH-65, CH-68, CH-69, CH-76, CH-77, P27-01 and DEC-017; the remaining 43-finding items; the held CRM study; the historical audit. The [accepted gaps](#owner-decisions-before-r2--2026-12-26-utc) keep their deadlines.

M1 stays OPEN until Cesar explicitly accepts. Nothing here authorizes a release, production deployment, live data, production learning or a customer-readiness claim.

### M1 certified for the reduced synthetic engineering scope · 2026-12-26 UTC

**Owner acceptance.** Asked whether he accepts M1 on `e03579a4` as certified for the reduced, synthetic engineering scope with its stated limits, Cesar answered: "Yes I do".

**COMPLETION NOTICE · M1 CERTIFIED, approved synthetic engineering scope only.**

| Field | Record |
| --- | --- |
| Certified build | `e03579a4126b67e8d8d11b08e3e60e089fc0cdaa` / `bed50fd6224892e37e90f7e8a93cd638029654a7` |
| Requirements accepted | S1, S2, AUTO-1 to AUTO-6, Gate 3, F7 synthetic. AUTO-3c and G3-10 on the owner's recorded readings |
| Evidence | [18 final checks](#final-run-on-e03579a4--2026-12-26-utc), [reviews](#independent-ai-reviews-of-e03579a4--2026-12-26-utc), [R2 result](#r2-result--2026-12-26-utc), [R2 review and closeout record](#r2-review-and-m1-closeout-record--2026-12-26-utc) |
| Reviewers | Separate AI agents started by the implementing session, not outside or human reviewers |
| Capability shown | A goal runs through planning, separate approval, exact execution, crash recovery without duplicate writes, independent readback, adjustment and saved learning, for tickets and CRM on one engine, with synthetic data and simulated providers |
| Unlocks | M2 and M3 work that depends on this engine may start from this build |

**Not certified.** The original full M1 scope and the full code-health gate. Every item under "Not covered" and "R2 limits" in the closeout record stays NOT PASSED, NOT RUN or DEFERRED, and the accepted gaps keep their deadlines. The automated `*_certified` fields in the run artifacts stay false.

**Not authorized.** Production deployment, changes to `main`, managed database changes, live providers or data, real patient data, production learning, or claims of customer readiness, voice speed, better decisions or increased sales.

**Next.** Work due before deployment: CH-76, P27-01 and DEC-017. Any release needs its own authorization.

### Before deployment: CH-76, P27-01 and DEC-017 · 2026-12-26 UTC

This is work after M1. M1 stays certified on `e03579a4` only; this commit changes the backend image and is not covered by it.

| Item | Status | Evidence | Still needed |
| --- | --- | --- | --- |
| CH-76 | IMPLEMENTED, TESTED locally | `libatomic1` added to `backend/Dockerfile`. The Node bundled with Playwright 1.66.1, which the current requirement range resolves to, links `libatomic.so.1`. In `python:3.13-slim-bookworm` with the image's `ffmpeg` install, the Chromium step fails without the package (exit 127) and succeeds with it, and the browser opens a page | A full image build, review, and the deployed health check |
| DEC-017 | Source repair INTEGRATED and in the certified build, NOT CLOSED | `serverBackendOrigin()` never selects localhost in a production build. The 12 routing tests passed in the Web check on `e03579a4` | Deployed host and environment readback, a signed-in request and rollback evidence |
| P27-01 | Offline contract only, NOT CLOSED | The offline release identity test checks matching web, API and worker versions and requires a rehearsed rollback | Observed web, API and worker versions on one release, and a rollback rehearsal |

DEC-017 and P27-01 need evidence from a deployed build, so they cannot close before one exists. No deployment is authorized.

**Owner decision on DEC-017 and P27-01, 2026-12-26.** Cesar approved splitting their proof. Source and offline tests must pass before a deployment. The live address and signed-in request checks, the observed web, API and worker versions, and the rollback rehearsal move to the first step of a future release that he approves separately. If any of those checks fail, that release is rolled back. Both items stay NOT CLOSED until then. No deployment is authorized.

**CH-76 results.** The complete backend image built from the unchanged `backend/Dockerfile` at `5bf83dc5`, on a base with only a local certificate and HTTPS package sources added. Chromium opened a page in the finished image, on Python 3.13. With dummy settings and no database, the app started in `dev` mode and `/health` answered `degraded` with the right commit. That is not evidence of a production start. An AI reviewer started by the implementing session ACCEPTED the fix with no blockers. The deployed health check stays open.

**Correction to the DEC-017 row above.** It overstated the repair. A production build does not fall back to localhost when no address is set, but five web routes read the address directly and skipped the shared resolver: chat, notification stream, metrics export, connector delete and RAG. Eleven approval, goal template and operator session routes reported the backend as unavailable when no address was set. All now use the shared resolver. Local development without an address still reports "not configured", and demo mode never calls the backend from these 16 routes. A failure from a backend that was reached is now returned as it is, instead of as "not configured", because an approval may already have been recorded. An address explicitly set to localhost is still used as given, so the live check must read the configured value. A preview build without an address now reaches the production backend from these routes too, as the shared proxy already did.

Tests: the routes with no address and with the `api.gravitre.app` alias, local controls, and a check that only the shared modules read the address. A RAG request test proves that the query still reaches the local search when the backend has no answer. The first version of this change failed review because it lost that query and let a demo build call production; both are fixed. Full web suite, local: 3,232 passed, 5 skipped. Type check clean.

**Other risks for the next backend deployment, found by the reviewer**

| Risk | Needed before a release |
| --- | --- |
| `development` has 56 database migrations that `main` does not. Merging to `main` deploys automatically, so they must be applied first. Four have the owner's approval; 52 do not | Draft order, pre-checks and rollback are in `m1-migration-apply-sheet.md`. Rehearsed locally with made-up data. Still needed: a check of the target database, a rehearsal on its real schema and the owner's approval |
| Most Python versions are ranges, so each image build can pick different ones | Lock or pin versions for the release build |
| The image runs Python 3.13. Hosted checks run on 3.12 | Run the backend checks on 3.13 |
| Health check limits differ: 600 seconds in `backend/railway.toml`, 300 in its shim and 30 in the root `railway.json`. Startup also downloads a language model | Confirm which file Railway uses |
| Preview builds with no address set use the production backend, including for approvals and deletes. Users still need their own credentials | Make previews report "not configured", once in the shared resolver, the proxies and the rewrite |
| `/health` returns 200 when the database is down | The release check must read the reported status and commit, not only the response code |

**DEC-017 routing record.** Commits `d4a044b7` and `d3ba58b6` (tree `9f1d5d71`) are on `development`. The AI reviewer rejected the first version and ACCEPTED both commits together, with no blockers. Approval edit, snooze and delegate have no direct request test, because they return the shared proxy call as it is. DEC-017 and P27-01 stay NOT CLOSED until the live checks in an approved release.

**Database plan and rehearsal, 2026-12-26.** An AI reviewer started by the implementing session rejected the first draft: it hid a visible failure on today's Goals page, miscounted the tables whose access changes, and did not say what a failed file leaves behind. The plan now covers all three. On a throwaway local database, all 56 migrations applied on top of `main`'s schema. `main`'s backend code ran on it, with 8 of 24 checks differing as the plan describes, and the undo SQL (`supabase/scripts/m1_release_undo.sql`) removed them. No managed database was read or changed.

## M2 record

### M2 slice 1: Voice start, Web approval, crash recovery · 2026-12-27 UTC

The first verified M2 slice. It is not M2 certification or a release go-ahead. M1 stays certified on `e03579a4` only, and its qualification batch was not rerun.

| Field | Value |
| --- | --- |
| Commit / tree | `3a06959051dafa5cf528f581f08ccc23ff0df013` / `1798fdc03ba1216b296491e55548ef5b3f2e2c15`, on `development` |
| Track, milestone | Core, Voice, Front, Integration; M2 |
| Requirement | Master Plan M2: restart, replay, partial completion, no duplicate effect, one consistent result across surfaces. PARTIAL: this slice covers one Play and one interruption point |
| Journey | [M2 Voice to Web recovery journey](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52029047488), jobs `recovery` and `timing` |
| Artifacts | recovery `sha256:d8cebe04…73cb`, timing `sha256:67cf5588…eed2` |
| Backend checks | [regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52029047464) passed: all ten groups, 23,055 general and 14 MSP tests, none skipped. The four live-provider tests stay DEFERRED; [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52029047472) and [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52029047483) passed |
| Passed on the parent commit `8920f02c` only | [S2 sales scenario](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52026962870), [isolated research](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52026962841), [Nexus provenance](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52026962874). Their path filters started them. `3a069590` then changed one chat function, its test and one workflow path |
| Reviewer | A separate AI agent started by the implementing session, not an outside or human reviewer. It rejected the first version, then ACCEPTED the fixed version and the follow-up |

| Result | Verdict | Evidence |
| --- | --- | --- |
| Approval | PASS | Voice asked first. Nothing was written before approval. The requester was refused as the requester. A second member signed in through the browser and approved once |
| Recovery | PASS | The server was killed after the provider applied the write and before the receipt was completed. The scheduler finished the same run through its own readback |
| Duplicate prevention | PASS | One external write and one committed receipt after recovery and after one replay. Voice answered "already started"; the repeated approval was refused as no longer pending |
| Cross-surface readback | PASS | The fixture showed the ticket resolved. Core, Voice and Web gave the same Goal, run, approval and outcome: finished and approved, with 5 measurements still being confirmed |
| Timing | PASS as a synthetic baseline | Below. Not a device benchmark or a speed claim |

**Real and stand-in parts.** Real: Auth sign-in, the API process, the signed Voice socket and pipeline, the write gate, approvals, receipts, the recovery scheduler, the Next.js app and Chromium, with disposable accounts in a throwaway local database. Stand-ins: speech recognition and synthesis, the language model, and Nango/Freshservice. Recovery is off by default and was switched on with a 5 minute threshold and a 60 second interval. The API made no nonlocal connection attempts; 24 packets from the web development server were blocked.

**Timing.** Median and p95 in seconds.

| Leg | Normal, n = 20 | Forced recovery, n = 1 |
| --- | --- | --- |
| Voice "yes" accepted → run recorded | 0.382 / 0.417 | 0.343 |
| Approval request → first step started | 0.078 / 0.105 | NOT MEASURED |
| Voice "yes" accepted → execution started, without the approval wait | 0.461 / 0.496 | NOT MEASURED |
| Result recorded → first audio frame of the outcome ready | 1.530 / 1.569 | 2.688 |
| Status question accepted → first audio frame of the outcome ready | 0.410 / 0.434 | 1.410 |
| Server killed → run completed | n/a | 313.29, mostly the recovery threshold |
| Audio playback in a browser or on a device | NOT MEASURED | NOT MEASURED |
| Voice announcing a result without being asked | NOT MEASURED | NOT MEASURED |

The result-to-audio leg includes the harness polling, opening the socket and simulated speech. Normal runs approve through the same route with the reviewer's token, not the browser. One normal run took 1.963 s to record its run; p95 of 20 samples leaves out the slowest one.

**Failed first, then fixed**

| Found | Fix |
| --- | --- |
| A routine connector health check rewrote the connector row. That changed its revision and voided a Goal the person had just confirmed | An unchanged check no longer writes the row |
| "This quarter" in a Goal's name triggered "Which item did you mean?" | Time phrases are not item references |
| Voice said a step failed while it was only waiting for a "yes" | A held start is not spoken as a failure |
| Questions about a saved Goal were treated as outside knowledge, lost the Goal tool after a "yes", or left an open plan that blocked the next question | Each is routed to the Goal read, with tests |
| Voice did not give the run and approval state that Web shows | Voice reads the same linked run, and stays silent when the links are incomplete |
| Review: a failed start could later be called "already started" | It is reported as unresolved |
| Review: the replay check could pass without a replay | It now requires both replies |
| CI on `8920f02c`: an email draft reply started a web search, caused by one of these fixes | The fix no longer applies while a task is waiting on the person |
| CI on `8920f02c`: one test group stopped on a package hash mismatch while installing | No change. All groups installed and ran on `3a069590` |

**Limits**
- The Play claim is per person. A second member can start the same revision once the first run is no longer active, which creates a second run and a second approval request. One effect is proven for a repeat by the same person.
- The health latency metric is held per server process. After a restart it shows the last stored value until the next check.
- A Goal question asked while a different task is waiting on the person can still lose the Goal tool, as before.
- The harness reports blocked API traffic but does not fail on it.
- Business results stay unverified in this journey, and Voice and Web both say so.

**Next M2 slice.** The knowledge sync and trigger services save their progress in the same connector row, so a background sync can void a confirmed Goal write or approval as the health check did. This comes from reading the code and has not been reproduced. Separate that bookkeeping from the revision an approval pins, and prove it by running a sync between approval and dispatch, while a real connection or permission change still voids the approval. Owner: Core. Status: done in slice 2 below.

### M2 slice 2: a connector sync no longer cancels an approved Goal action · 2026-12-27 UTC

Verdict: **PASS** for this slice. It is not M2 certification or a release go-ahead.

| Field | Value |
| --- | --- |
| Commit / tree | `a012aa86de234f6ac9e4499ef87bca606328f335` / `8bc3752f9277df774dadce889b00308abb74b713`. The migration landed just before it in `2cae9d2f` |
| Track, milestone | Core, Integration; M2 |
| Requirement | Master Plan M2: no unauthorized effect and safe handling of a changed connection. PARTIAL: M2 as a whole stays open |
| Joined journey | [run 52037708725](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52037708725): `sync` (`sha256:7cbe004c…6479`), `recovery` (`sha256:61f9f499…d300`) and `timing` (`sha256:288b6ef8…0595`) passed |
| Backend checks | [regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52037708686) (23,085 general tests assigned, inventory passed, live-provider tests DEFERRED), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52037708706), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52037708711), [migration replay](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52037729925), [database API](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52037708692), [isolated research](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52037708704): all passed |
| Reviewer | A separate AI agent started by the implementing session, not an outside or human reviewer. ACCEPT on the design, REJECT on a follow-up edit, ACCEPT after the fix |

| Result | Verdict | Evidence |
| --- | --- | --- |
| The problem was real | Reproduced | On the old trigger, "Sync now", with or without a later health check, made the approved write refuse. A scheduled HubSpot sync moved the same revision |
| A sync keeps the approval | PASS | Joined journey: "Sync now" after confirmation and while waiting for approval. Each approved write completed once with one receipt |
| A real connection change still cancels it | PASS | Joined journey: the Freshservice client was changed and changed back, then a sync ran. The write was refused, nothing was sent and the ticket did not change |
| Permission, credential and other changes still cancel it | PASS | Real PostgreSQL tests in the regression: revoked permission, removed authorization, replaced key, reconnect, changed account or workspace, disabled, deleted, moved environment, unknown setting. No write was sent in any of them |

**How.** The approval still pins the connector revision, and no approval or permission check changed. The database trigger now leaves the revision alone only when nothing but listed sync-progress fields changed, or the status moved between usable values. Anything unlisted still moves it. Syncs save through one writer that no longer puts back the settings it read at the start.

**Failed first, then fixed**

| Found | Fix |
| --- | --- |
| Syncs wrote back old settings, which could undo a reconnect made during the sync | Only progress fields are merged, onto a fresh read |
| A finished sync sets the status to "healthy", and a ticket-triggered Goal accepted only "active" | It accepts the same usable statuses as the other checks |
| Review: a failed token refresh was no longer written to the audit log | Fixed, with a test over two monitor runs |

**Limits**
- The fix needs migration `20261227120000`. It is applied to no managed database and must join the parked release plan.
- Through the real connect flow, only Freshservice can take an approved Goal write today. The HubSpot case is proven at database level only.
- The "what changed" workspace summary no longer lists connectors whose only change was sync progress.
- Two syncs of one connector saving at the same moment can overwrite each other's progress.
- The M1 Freshservice and CREATE journeys and the MSP browser journey were not rerun. The two paths that start them were pushed separately with `[skip ci]`.

**Open finding, not changed.** A scheduled knowledge sync runs only once per connection: the first run sets the status to "healthy", and the scheduler selects only "active". Confirmed on real PostgreSQL. Fixing it makes syncs recur, which adds provider and indexing usage, so it needs an owner decision.

### M2 slice 3: Voice drops and reconnects while the Goal waits for Web approval · 2026-12-27 UTC

Verdict: **PASS** for this slice. It is not M2 certification or a release go-ahead.

| Field | Value |
| --- | --- |
| Commit / tree | `75b3bbab2025909185dfd8d84b0cebbdc2f235ce` / `37901cd6c4dd67d18a2318d66d61d5eb9077d9fd` |
| Track, milestone | Voice, Front, Core, Integration; M2 |
| Requirement | Master Plan M2: disconnection, no lost committed work, no duplicate effect, one consistent result across surfaces. PARTIAL: one Play and one disconnect point |
| Overlap checked | Earlier reconnect tests use stand-in state. Slice 1 closed its Voice sockets cleanly between turns. Neither covered this case |
| Joined journey | [run 52040570646](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52040570646): `reconnect` (`sha256:21653962…967a`), `recovery` (`sha256:d17a042d…8b84`), `sync` (`sha256:a6dcbed0…f303`) and `timing` (`sha256:e98d40ec…d328`) passed. All four ran because they share the changed harness |
| Backend checks | Not rerun. No product code changed since `a012aa86`, where they passed |
| Reviewer | A separate AI agent started by the implementing session, not an outside or human reviewer: ACCEPT with findings. The fixes made afterwards were not reviewed again |

| Result | Verdict | Evidence |
| --- | --- | --- |
| Same Goal, run and approval after the reconnect | PASS | The Voice socket was aborted as soon as the run was saved. On the same conversation, Voice said the run is waiting for approval. Core kept one run and the same approval record. The run and Goal pages showed that run waiting, for both people |
| Asking again | PASS | Voice answered "already started". No second run or approval appeared |
| No write before approval | PASS | No external write, receipt or recorded approval, checked after the reconnect, after asking again and after the Web readback |
| One effect, one receipt | PASS | One approval through the browser. One external write, one committed receipt on the same run, and the ticket resolved |
| Voice and Web agree | PASS | Both reported the run approved and finished, with the same number of measurements still being confirmed |

**What changed.** Tests only: a `reconnect` case in the existing journey, a "waiting" page check in the existing browser spec, and three Voice files added to the workflow's path filter. No product fix was needed, and no second execution or recovery path was added.

**Corrected in the test before the push.** Voice results are read from the reconnected socket, not the server's speech log, which can hold words from the lost connection. A check that depended on how much of the reply had arrived was removed because it could fail by timing. The approval check now follows one approval ID from waiting to approved.

**Limits**
- The Voice client is scripted. The browser microphone, playback and the browser's own automatic reconnect were not exercised.
- The drop is an aborted local socket, followed at once by a new one. A silent network loss, where the server does not notice, was not tested.
- The server kept running. Slice 1 covers a server crash.
- Speech, the language model and Freshservice are stand-ins. Business results stay unverified, and Voice and Web both say so.

**Next M2 slice.** Approval denial, done below.

### M2 slice 4 — a reviewer rejects a Voice-started Goal in Web, and it stays rejected (2026-12-27)

**Verdict: PASS** for a rejection before the run starts, on synthetic data. This does not complete M2.

Commit `9675cf568e1a6864169c08caf71193e417ebf177`, tree `27c6d422290143010dbeb35066b5bd265dcf9686`. Owner: Core and Front.

| Check | CI | Commit |
|---|---|---|
| Voice to Web journeys: `denial` (21 of 21), and `recovery`, `reconnect`, `sync` and `timing` again because shared files changed | [52048194716](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52048194716) success | `9675cf56` |
| Complete backend regression | [52048194773](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52048194773) success; live-provider job skipped by design | `9675cf56` |
| Web regression and build | [52047883302](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52047883302) success | `a01abaf4` |
| Signed Goal in Chromium | [52047883221](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52047883221) success | `a01abaf4` |
| Backend startup, static checks | [52047883219](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52047883219), [52047883228](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52047883228) success | `a01abaf4` |

`9675cf56` differs from `a01abaf4` in one backend file, its test and the journey's browser spec. No web app file differs.

| Exercised | Result | Evidence |
|---|---|---|
| Whose decision it is | PASS | The reviewer saw "A decision is waiting on you" and the controls. The requester saw "Waiting for an approver" on the Goal and run pages, with no approve button. The requester's direct approval request got 403 and recorded nothing |
| Rejection in the browser | PASS | One reject request, answered 200. The same run ended cancelled and rejected, and the same approval record became rejected |
| Nothing happened | PASS | No external write, no receipt, first step never started, ticket unchanged. Checked again after the approved control finished |
| Web and Voice agree | PASS | Web said "A decision was declined" to both people. Voice said "Its latest run was not approved" |
| Audit | PASS | The existing audit record shows the rejection under the reviewer, and no approval |
| The same request in the original Voice conversation | PASS | It reached Goal start, which opened nothing. One run, still rejected. Voice said the run wasn't approved and that the decision stands |
| Late approval and run again | PASS | 400 for the approval, 409 for run again by either person |
| Matched approved Goal | PASS | One write and one committed receipt on its own run |

**What changed**
- Core tells each signed-in viewer whether a waiting Goal decision is theirs, using the existing reviewer eligibility rule. It is wording only. No one's approval authority changed, and each approval point still checks for itself.
- Voice used to answer a repeat with "That run didn't finish". It now says the run wasn't approved. The rejection is no longer recorded as a failed execution to learn from.
- "Run again" on a rejected Goal run is refused with a clear message, and the button is gone. Before, the request failed with a server error.

**Review.** An independent AI reviewer started by this session accepted the first version. It rejected a follow-up edit that would have hidden approve buttons at a pause inside a run from people who had approved its start. That was fixed before the final commit, and the reviewer accepted it.

**Gaps**
- Rejection at a pause inside a run was not exercised. From reading the code, that run ends as failed, so Voice may still say it "didn't finish", and the new run-again refusal may not apply.
- The Approvals page still groups every waiting item under "Waiting on you", including a requester's own run. The server still refuses their approval.
- A different member can still start the same plan after a rejection. That is a new request with its own approval, not a repeat, and it was not exercised.
- "Run again" on other runs appears to fail with a server error, because the database does not accept the `retry` trigger type. It was seen here on a Goal run before the refusal was added. Not fixed in this slice.
- If the call drops before Voice speaks the refusal, its recovery line may be vague. Found by reading, not reproduced.
- Chat was not exercised. The Voice client is scripted, and speech, the language model and Freshservice are stand-ins.

**Next M2 slice.** Access revocation across Web, Chat and Voice. Done below as slice 5.

### M2 slice 5 — a reviewer loses access while a Voice-started Goal waits, on Web, Chat and Voice (2026-12-27)

**Verdict: SCOPED PASS** for removing a workspace member, and for making one a viewer, while their action waits. Synthetic data, for the one-process server used today. The untested partner (MSP) cases below stay open. This does not complete M2.

Commit `ce24b5b2c61449cc2eb82ad2bb9636fccf4b91a0`, tree `f7bd43c9bd460971e1da7d8abc8ee482461f9b56`. The slice landed in `e32b6e38`, `7b47007a`, `d7a2e01f` and `ce24b5b2`. Owner: Core, Front, Voice and Integration.

| Check | Run | Commit | Result |
|---|---|---|---|
| All six journeys | [52057556334](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52057556334) | `7b47007a` | PASS |
| Web regression and build | [52057556323](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52057556323) | `7b47007a` | PASS |
| Backend regression | [52057556332](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52057556332) | `7b47007a` | PASS |
| All six journeys, with the stricter page check | [52058231584](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52058231584) | `d7a2e01f` | PASS |
| Backend regression | [52058611008](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52058611008) | `ce24b5b2` | PASS on the second attempt. In the first, the partner database job stopped at a Docker download error (503) before its tests began. Only that job and the summary job that needs its result were run again. The dedicated provider sandbox was skipped, as deferred |
| MSP browser journey | [52058610940](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52058610940) | `ce24b5b2` | PASS |

**What changed between the tested commits.** From `7b47007a` to `ce24b5b2`, only the partner programme service, its unit tests and four lines of the journey's own page check changed. No Web file changed, so the Web result on `7b47007a` still applies. The backend regression and the MSP browser journey ran again on `ce24b5b2`. The stricter page check ran in all six journeys on `d7a2e01f`. The six journeys did not run on `ce24b5b2` itself. Their setup approves a partner link, which `ce24b5b2` changed. That path passed there in the MSP browser journey, and all six passed again on `36ac201b`, which includes it.

| Surface | Result | Evidence |
|---|---|---|
| Before the change | PASS | The reviewer, on their own account, saw the Goal's run waiting for approval in Web, Chat and Voice, and kept all three open. The owner then removed only that reviewer, with the normal Remove member action |
| Web, page already open | PASS | Approve returned 403 and recorded nothing. The page said "You no longer have access to this workspace. Nothing was done." Without a reload the run details cleared and the approve button went. The open Goal page stopped showing the Goal |
| Chat, already open | PASS | 403 and the same sentence, no Goal details, nothing started |
| Voice, call already open | PASS | On the next turn Voice spoke the same sentence, started nothing and ended the call |
| Voice, reconnect | PASS | Checked separately. The reconnect was refused with the same sentence |
| Retries and a new sign-in | PASS | Direct reads, approve, reject, run again, replan and confirm stayed refused, and signing in again restored nothing |
| Owner's view | PASS | Same Goal, one run, same approval still pending. The audit names the owner and the removed member and has no decision. No write, no receipt, no second run |
| Reviewer made a viewer instead | PASS | They can still read that the run waits, as viewers may. Approve and replan returned 403. Chat and Voice said who can start a Goal, and started nothing |
| Person who started the Goal is removed, then another reviewer approves | PASS | The approval was accepted, then the run stopped before the write with `trigger_not_member`. No write and no receipt |
| Matched authorized control | PASS | One write and one durable receipt. Chat and Voice still answered |

**What changed**
- Removal used to leave a member's access working for up to 20 seconds, because the workspace lookup was remembered. Any membership or role change now forgets it at once, including a lookup already in progress. No permission rule was loosened and there is no second permission check.
- Web, Chat and Voice give one sentence for lost access. Web keeps it on screen when the app moves the person to another workspace.
- A viewer could replan a Goal. Replanning now follows the same role rule as starting one. One existing test now expects that earlier 403 instead of 409.
- Any Chat reply that used knowledge search failed to display. A field the browser's chat library rejects was removed.
- When a partner (MSP) is detached, their people now lose access immediately instead of after billing. A detach that fails partway can be retried; before, a retry did nothing and access could remain. Ending a partnership while it is being approved, by withdrawal, decline or detach, no longer leaves partner access behind: the approval takes its grants back, or the later request is refused. Covered by unit tests on an in-memory database, not by the journey or on Postgres.

**Review.** An independent AI reviewer started by this session rejected the first version of the slice and the first version of the partner detach fix. The faults it found were fixed, and it accepted the final code, including the fix for overlapping approval and detach.

**Not tested: partner (MSP) access, audit and billing**
- NOT TESTED on a real database or in a browser: a partner's access ending on detach, withdrawal or decline while they have Web, Chat or Voice open.
- NOT TESTED on a real database: an approval that overlaps a detach, withdrawal or decline.
- NOT TESTED: the audit entry and billing after a detach that fails partway. The known faults are in the gaps below.

**Gaps**
- If the server ever runs as several processes, another process can keep a removed member's access for up to 20 seconds.
- If an approval and a detach overlap and the database fails or the server stops during the clean-up, partner access can remain and a retry does nothing. Remove that person through normal member removal.
- If billing fails after a partner is detached, a retry does not redo billing or write the audit entry. If an approval and a detach overlap, the partner can be billed for one client too many until the next sync. After a partial failure or two detaches at once, the audit entry can leave out people who were removed.
- An idle Voice call stays open until its next turn, and a removal partway through a turn was not exercised.
- After a refusal, the workspace name and approval counts can stay on the page until it reloads. Pauses inside a run were not exercised.
- A new sign-in after removal shows the person's own workspace, not the removal sentence. Switching accounts without a reload was not exercised. If the platform-admin lookup is down, a platform admin may be told access was removed.
- General Chat, in its default floating window, runs in Fast mode, which has no Goal tools. Chat was exercised from an agent's page.
- Viewers can still create, plan and edit Goals through other routes. They cannot start or approve one.
- Speech, the language model and Freshservice are stand-ins, and the Voice client is scripted. The stand-in model repeats the tool's result, so this does not show how a real model would word it.

**Next.** Unavailable connector and connector timeout (M2-06 and M2-13), in the order set by the [M2 checklist](#m2-checklist-against-existing-evidence-2026-12-27).

### M2 slice 6 — the connected app is unavailable, or stops answering, on Web, Chat and Voice (M2-06, M2-13, 2026-12-27)

**Verdict: SCOPED PASS** for M2-06 and M2-13, for one Play and one Freshservice write, on synthetic data. This does not complete M2.

Commit `36ac201b5325addf3831d4898a4554a3cbef4864`, tree `86de36970c342c53877e33adf9f634e276f78a90`. The product change also spans the commit before it. Owner: Core, Front, Voice and Integration.

| Check | Run | Result |
|---|---|---|
| All eight journeys, two of them new | [52064652854](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52064652854) | PASS |
| Backend regression | [52064652856](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52064652856) | PASS. The dedicated provider sandbox was skipped, as deferred |
| Web regression and build | [52064652825](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52064652825) | PASS |
| Signed Goal in Chromium | [52064652837](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52064652837) | PASS |
| Backend static and startup | [52064652888](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52064652888), [52064652799](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52064652799) | PASS |

[52064652831](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52064652831), an M1 qualification workflow, was started by mistake because this push edited a test file it watches. It was cancelled and is not evidence for anything.

The case details below were read from the local runs of both journeys on this code. The CI jobs run the same checks and stop with an error at the first one that fails. Their evidence files are attached to the run but could not be opened from this session.

Each case is a saved Goal started by Voice and approved once in Web by a separate reviewer. Each has its own matching Goal, because Core does not start a stopped plan twice.

| Case | What happened | What Web, Chat and Voice say |
|---|---|---|
| App down when the approved run starts | Stopped at the first read. No write, no receipt, ticket unchanged | "A connected app wasn't available, so the run stopped before changing anything." |
| App goes down after the run's reads, just before the write | Stopped at the last check before sending. No write, no completed receipt | The same sentence |
| Access revoked at the provider while the action waits | Stopped at the first read. No write, no receipt | "Gravitre couldn't use its connection to an app, so the run stopped before changing anything." |
| Write applied, answer lost | After the 60-second timeout Core read the ticket and did not send again. One write, one completed receipt, settled by that read | The run finished, as in the control |
| Write not applied, no answer | Core read the ticket and found no change. The receipt stays uncertain. No second write, including after the recovery sweep's next interval | "The connected app didn't confirm the change, so it may or may not have been made." |
| Write lost, then someone else makes the same change | The ticket looks right, but the change is too late to be this run's. The receipt stays uncertain | The same sentence |
| Control: the first Goal again, with the app back | The stopped plan was not started twice. After its plan was re-checked and approved again: one write, one completed receipt | The run finished |

**What changed**
- Before this, Voice and Chat did not mention an unconfirmed change, the run page showed an internal message, and an outage was reported as an authorization problem. Core now gives one reason and one sentence, and all three surfaces use it as written.
- A timed-out write used to be credited whenever the ticket held the approved status. Now Core keeps what the ticket held just before sending. It credits the write only if that was different and the ticket changed within 15 seconds of sending. Anything else stays unconfirmed.
- An uncertain write is still never retried. No approval, permission or recovery path was added or loosened.
- One existing test now expects a read that times out before the write to be refused as "unavailable" instead of as a changed ticket. It is still refused and nothing is sent.

**Review.** An independent AI reviewer started by this session rejected the first version. Among other faults, it reported a connection that belonged to another workspace as an outage, and said nothing had changed when another step might have changed something. Those were fixed and it accepted the code. One later line, which keeps the run page's advice the same as the Goal page's, followed its last finding and was not reviewed again.

**Gaps**
- If this run's write is lost and someone else makes the same change within 15 seconds of it, the change is credited to this run.
- The credit rule relies on Freshservice updating a ticket's `updated_at` when its status changes. That was not checked against the live service.
- The credit rule covers this Freshservice write. Other connectors' writes, and receipts made before this change, still settle on matching values.
- Any later edit to the ticket before a crash recovery reads it leaves the change unconfirmed, so more recoveries will need a person to check.
- The sentences for an unavailable app cover the managed service desk. Other connectors may still show only that the run failed.
- Access lost between the run's last read and the write is refused with nothing sent, but the surfaces say only that the run failed. A 401 or 403 from the provider was not exercised in the journey.
- An app that a workflow uses cannot be removed in Gravitre. The journey confirmed that refusal.
- After an outage, a shared read may avoid that app for up to 15 minutes, even if it is back.
- Speech, the language model and Freshservice are stand-ins, and the Voice client is scripted. The stand-in model repeats the tool's sentence, so this does not show how a real model would word it.

**Next.** Partial completion (M2-14).

### M2 slices 7 to 10 — partial completion, outsider access, the customer journey, accessibility in CI, and unanswered writes (2026-12-27)

**Verdict: SCOPED PASS** for M2-14, M2-09, M2-15, M2-01, M2-02, M2-03, M2-05, M2-10, M2-13 and M2-16a, on synthetic data. This does not complete M2.

**Current candidate (M2-20):** commit `0d95fd0a9d2b8c1859db04ab740bab5c32cb9f27`, tree `ab7302339a73c1f9b91c2e01c7b576ab3b36db23`. Owner: Core, Front, Voice and Integration. Later commits that change only documents do not move it.

| Check | Built from | Run | Result |
|---|---|---|---|
| All twelve M2 journeys, 217 checks | `0d95fd0a` | [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567) | PASS |
| Web regression and build | `0d95fd0a` | [52219071665](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071665) | PASS: 3,287 web tests and 6 core tests, none skipped |
| Accessibility: Chromium desktop and phone, Firefox, WebKit | `0d95fd0a` | [52219071557](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071557) | PASS: 85 tests in each setup. The 36 reflow tests set their own width and are skipped on the phone setup |
| Backend regression | `c351dea3` | [52218403017](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52218403017) | PASS, carried over: 23,333 tests, none skipped. The four live-provider sandbox tests are DEFERRED, so the summary file as a whole says `passed: false` |
| Backend startup and static | `c351dea3` | [52218402906](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52218402906), [52218402943](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52218402943) | PASS, carried over |

**What was refreshed, and why.** `c351dea315655e366b080e22505fd15ab405694d` (tree `3d29f58a6518d249e74c42f082bdd27d3b74ae0f`) fixed the two faults the reviewer found in `7a559069` and one found while testing a Goal, so backend and web both changed. Reading it, the reviewer found that the new wording counted a replaced attempt as an unfinished step. `0d95fd0a` fixes that in web code and checks only.

| Proof | On `0d95fd0a` | Why |
|---|---|---|
| Journeys, web, accessibility | Run on it | The web app and the journeys' script changed. The runs of these on `c351dea3` are not evidence |
| Backend, startup, static | Not run again | `backend` and `supabase` are identical in the two commits, and no backend test reads a file that changed. The reviewer accepted all three |

**A saved Goal that ends partly done (M2-14, M2-15).** The `goal-partial` journey, 17 checks, in [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567):

| Step | Result |
|---|---|
| Start and approve | The saved Goal is started by Voice, sealed to one exact ticket change, and approved once in Web by a different person |
| First step works, second fails | One write, one receipt. The app is then unavailable for the next step |
| Server killed and started again | Web, Chat and Voice all say the same run of the same Goal was partly done. The Goal gets no credit |
| Asking for the finished step again | Refused. Copying the Goal's run and a person without access are refused too |
| Waiting | Nothing continues by itself |
| Retry of the failed step, asked for in Web | Only that step runs, in the same run, for the same ticket and under the same approval. Still one write and one receipt |

What this does not show:
- The two-step Play is test-only (`scripts/ci/m2/two_step_play.py`). The product's code is unchanged, but its one-exact-write rule reads the catalog, and the test changes that catalog. The published Play makes its change last, so it should not end this way.
- The step that continued is a read and needs no approval. Continuing an unfinished approved write is proven by `partial`, for an ordinary workflow.

**Three faults fixed**
- The run page said "All 4 steps finished" when one had failed. It now counts the finished steps and names the failed one.
- The Goal page said a run "stopped before any confirmed change" after the approved change had been made. It now says "Stopped partway. A change may have been made".
- A retry did not notice that a later condition would read a value the run's result had replaced. It is now refused.

**Earlier candidate `7a559069`** (tree `2cbe15974ef72343eec7a42c770b4f8bc1a4cd53`), sign-off withheld:

| Check | Run | Result |
|---|---|---|
| All eleven M2 journeys | [52206844484](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52206844484) | PASS |
| Web regression and build | [52206844454](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52206844454) | PASS |
| Accessibility: Chromium desktop and phone, Firefox, WebKit | [52206844489](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52206844489) | PASS. The 36 reflow tests set their own width, so they run once per browser engine and are skipped on the phone setup |
| Backend regression | [52194533057](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52194533057) | PASS on `60196aab`, carried over. None skipped. The four live-provider sandbox tests are DEFERRED, so the summary file as a whole says `passed: false` |
| Backend static and startup | [52194533100](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52194533100), [52194533043](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52194533043) | PASS on `60196aab`, carried over |

**What was refreshed for `7a559069`, and why.** `60196aab78e84948f02c24698bb80c21f0fc290a` (tree `b696d374cc6c7592a09c0ff4ed8b4c3b4f8af1f4`) has the fixes for the withheld review. It passed journeys [52194533049](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52194533049), backend, web [52194533079](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52194533079), startup and static. Accessibility [52194533179](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52194533179) failed once, in WebKit: the Assignments loading placeholder had a label but no role, so a screen reader may not say it. The fault was in every browser and showed only when a check caught the page loading.

| Proof | On `7a559069` | Why |
|---|---|---|
| Accessibility | Run again | Placeholders on 14 pages and panels now have a role. Four new checks hold a page while it loads and fail without the fix |
| Journeys, web | Run again | The web app and the journeys' own script changed |
| Backend, startup, static | Not run again | `backend`, `supabase`, the workflows and their scripts are identical in the two commits. One backend test file, `test_business_outcome.py`, reads a web file that changed. It and the other backend tests that read web files were run again locally on `7a559069`: 631 passed |

**Found while preparing the hands-on test: Settings, Team listed only the signed-in person.** The page read members with the person's own database access, which shows each person only their own membership. So an owner could not remove or change anyone there. The Organizations page could, and the API always could, so M2-08's result stands. The list now comes from Core, which checks that the caller belongs to the workspace. The `revoked` journey checks the list before and after each change (`the_team_page_lists_the_approver_and_then_the_change_*`).

**Named assertions**, each in `evidence.json` of that journey's original file:

| Row | Journey | Assertions |
|---|---|---|
| M2-14, M2-15 | `goal-partial` | `the_goal_started_it_with_one_approved_write`, `the_change_was_made_and_the_next_step_failed`, `the_goal_still_points_to_this_run`, `the_goal_gets_no_credit_for_it`, `every_surface_says_it_was_partly_done_after_the_restart`, `the_goal_page_never_denies_the_change`, `the_finished_change_cannot_be_retried`, `nothing_continues_by_itself`, `only_the_unfinished_step_ran`, `it_kept_its_inputs_and_its_approval` |
| M2-15 | `timeout`, `no_analysis` part | `the_analysis_failed_and_the_run_carried_on`, `the_run_page_names_the_step_that_failed` |
| M2-14 | `partial` | `run_again_opens_a_new_run_that_waits_for_approval`, `the_first_change_was_made_and_the_second_was_not_sent`, `no_surface_claims_it_finished`, `the_finished_change_cannot_be_retried`, `nothing_retries_it_by_itself`, `only_the_missing_change_was_made`, `the_control_makes_both_changes_once`. Refusing a retry whose inputs were replaced is a unit test, in `test_gov_q1_hold_round2.py` |
| M2-09 | `outsider` | `stranger_learns_nothing_anywhere`, `stranger_changed_nothing`, `reviewer_in_another_workspace_learns_nothing_anywhere`, `reviewer_in_another_workspace_changed_nothing`, `the_right_person_in_the_right_workspace_finishes_it` |
| M2-01 | `customer` | `the_workspace_starts_empty`, `connected_on_the_website` |
| M2-02, M2-03 | `customer` | `options_and_evidence_are_shown_before_saving`, `only_a_ticket_the_service_desk_has_is_accepted` |
| M2-05 | `customer` | `the_change_was_read_back_and_measured`, `web_shows_the_measured_result`, `chat_says_the_measured_result`, `voice_says_the_measured_result`, `still_one_run_one_write_one_receipt` |
| M2-13 | `timeout` | `no_success_is_claimed_someone_else`, `the_source_did_not_prove_it_someone_else`, `the_run_never_earns_their_change`, `nothing_retries_it_later`, `one_write_and_one_receipt_control` |
| M2-10, M2-11 | `recovery` | `killed_after_effect_before_receipt`, `one_effect_one_unconfirmed_receipt_after_recovery`, `the_ticket_was_read_and_did_not_prove_it`, `replay_changes_nothing` |

**Originals kept.** All 42 original CI files behind the current candidate were downloaded, matched against GitHub's own digests and given to the owner as one private archive (sha256 `12f4a35e587b957cfd72f262d65a7a6b07b5d96028c16aa94d2418d0a5b8ebfc`), with a list of run IDs, file IDs, digests and expiry dates. The archive for `7a559069` is sha256 `c4ad10c895ccdea722c47a2126c3ee60b855a1c678f9be5730fecf66f5385284`. The earlier archive for `5394cd1e` and `79169c29` is sha256 `23e9f7a4997d46df58b49355f9cbc91d1da83526ab20883ec14f961a4670e905`. On GitHub, backend files expire on 2027-01-04.

**Earlier: why the pin moved to `5394cd1e`.** `79169c294763ee26974fd95aa95fd87507e73073` (tree `2bab297682206b7ea8b743fd7569b249ba3211b3`) passed every check: journeys [52163123864](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52163123864), backend [52163123877](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52163123877), web [52163123801](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52163123801), accessibility [52163123829](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52163123829), startup [52163123823](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52163123823) and static [52163123947](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52163123947). It still credited a run with someone else's change made within 15 seconds, so it could not be final.

| Proof | On `5394cd1e` | Why |
|---|---|---|
| Eleven journeys, backend, startup, static | Run again | The fix is in backend recovery code, and two journeys changed |
| Web regression, accessibility | Not run again | `apps/web`, `e2e/front-journey` and both workflow files are identical in the two commits |

Before that, `fe226882` failed two backend tests in run [52160027144](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52160027144). One listed every field Chat can read about a run and did not know the new reason field. The other caught a real fault, described under "What changed". Its accessibility run [52160027164](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52160027164) failed while installing, before any check ran. The signed Goal check, which belongs to M1, passed on `fe226882` ([52160027020](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52160027020)) and was not repeated.

The change went in as pairs of commits, the first of each marked to skip CI, so that finished M1 qualification workflows would not run again. The checks above ran on the full tree.

**Partial completion (M2-14).** A workflow makes two approved changes; the second fails.

| Step | What happened | What Web, Chat and Voice say |
|---|---|---|
| First change made, app lost before the second | One write, one receipt. The second was not sent | Part of the run was done; check which steps finished before running anything again |
| Retry of the finished step | Refused | |
| Retry of the failed step, once, in Web | Only the missing change was made. Two writes and two receipts in all | The run finished |
| Control: the same workflow with the app up | Both changes made once | The run finished |

**Outsider and wrong workspace (M2-09).** A stranger, and the reviewer while working in another workspace, asked for the same Goal, run, approval and conversation by their IDs.

| Where | Result |
|---|---|
| API, and Web pages opened by address | Not found. No approve button, no details |
| Chat and Voice | "No such Goal", after really looking |
| Effects | None. The action still waited, and the right reviewer in the right workspace approved it once |

**Customer journey (M2-01, 02, 03, 05).** On the website, from an empty workspace: connect Freshservice, limit what it covers, set up the Play, type "Raise SLA compliance to 95%", review the options and their evidence before saving, choose the ticket, start, and have a separate reviewer approve. Then:

| Point | Result |
|---|---|
| A ticket the service desk doesn't have | Refused, nothing saved |
| After the run | One write, one receipt. The surfaces say it finished and that the result is not measured yet |
| Measured too early | Nothing counted |
| Measured after the hour has passed | The change was read back from the service desk: 100%, against a target of 95% |
| Web, Chat and Voice | All three give that measured result |

**Accessibility (M2-16a).** WCAG 2.2 A and AA rules, keyboard order and visible focus, and no sideways scrolling at 320 px or doubled text, on 16 pages plus the new goal dialog and ticket panel. The Home picture that ran off narrow phones is fixed at those sizes. Between 401 and 430 px it is still cut off; fixing that changes a reviewed screenshot, so it needs a design review.

**Unanswered ticket writes (M2-13, M2-10).** Freshservice's ticket and activity history don't say which request made a change, and no documented way to identify this connection's own account was found. The official reference was not reachable from here. So a ticket that merely holds the approved status no longer proves anything about a write that got no answer.

| Case | Result on Web, Chat and Voice |
|---|---|
| The write landed, but the app never answered | Unconfirmed: it may or may not have been made. One write, not sent again |
| The write never landed | Unconfirmed. Not sent again, also after the recovery sweep |
| The write was lost and someone else made the same change 3 seconds later | Unconfirmed. This run never earns their change |
| The server was killed after the write landed | The run is held for a person, with the reason on its audit record. One write, one unconfirmed receipt |
| Control: the app answers | Finished. One write, one receipt |

This replaces an earlier expectation. After a restart, the `recovery` journey and four database test files used to settle such a write from the ticket's status alone. The cost is that a person must now check a ticket after a lost answer, even when Gravitre did change it. The tests of how a settlement works are kept for apps whose records do prove the write. M1's result on its own pin is unchanged and M1 is not reopened.

**What changed**
- A run that stopped partway now has one reason and one sentence, used by all three surfaces. A question about a past run is no longer treated as a request to act.
- A retry no longer sends the last attempt's result along with the approved change, which had made every such retry fail.
- If the run's result replaced an input the step needs, the retry is refused with the reason. An earlier version kept a copy taken before the approver could edit it, so a retry could have brought back a value they had changed. That never left `development`.
- A connection already lost is refused before a write is committed.
- The website can now set a measured goal and choose its ticket. The provider's key window could not be clicked or typed in; it can now.
- "To 95%" is read as a level to reach, and "by at least 10%" as a change.
- New workspaces' sample agents no longer show activity that never happened.
- One existing test now expects a partly done run to be disclosed. No approval, permission or recovery rule was loosened.

**Final engineering review of `5394cd1e`: sign-off WITHHELD (2026-12-28).** A new AI reviewer, started by this session, who wrote none of the changes and made none of the evidence, opened the pinned code and all 41 original CI files. Every file matched GitHub's digest. It ruled 13 rows satisfied in their stated scope, three not satisfied, three blocked, M2-13 satisfied for Freshservice only, and M2-21 not closed. So `5394cd1e` is no longer the candidate, and the passes above for M2-14, M2-15 and M2-20 are withdrawn until a new build passes.

| Row | What was wrong | Fix |
|---|---|---|
| M2-15 | After a restart the run page said "The steps finished" when one of four had failed. The journey's check did not look for those words | The page counts the steps that finished, and the check looks for the words |
| M2-14 | A retry checked only the retried step for a lost input, not the later steps it also runs. Found while fixing it: a finished step beside the failed one was run again, and a later step already sent was run again without a check | All steps that will run are checked. Finished work is kept. A change that was made or is unconfirmed stops the retry, with the reason |
| M2-20 | The Web evidence was carried over from an earlier build, and the run page's fault is in a web file that evidence covers | A new build, with Web and accessibility run on it |
| Outside the rows | "Run again" was always refused by the database | It opens a new run for a finished run, with a new approval where one is needed. It refuses runs from a Goal or an opportunity, unfinished runs, and runs with an unconfirmed change |

**Independent verdict on `7a559069`: sign-off WITHHELD (2026-12-28).** Commit `7a5590698718e89fc4a14617f277bcdea6c69327`, tree `2cbe15974ef72343eec7a42c770b4f8bc1a4cd53`. A new read-only AI reviewer, started by this session, who wrote none of the changes and made none of the evidence, opened the pinned code and downloaded all 41 original CI files itself. Every file matched GitHub's digest. The verdict covers this commit only, not any later code.

| Row | Verdict |
|---|---|
| M2-01 to M2-12, M2-16a, M2-18 | Satisfied in their stated scope |
| M2-13 | Satisfied for the Freshservice status change only |
| M2-14 | PARTIAL. An ordinary workflow is proven. A Goal ending partly done, and fault 2 below, are open |
| M2-15 | NOT SATISFIED: faults 1 and 2 below |
| M2-16b, M2-17 | BLOCKED |
| M2-19 | VD-1 deferred by the founder and **NOT PASSED**. VD-2 to VD-5 BLOCKED. VD-6 and VD-7 not run, with no recorded founder deferral |
| M2-20 | PARTIAL: the evidence reconciles; open rows and three ledger mistakes, now corrected |
| M2-21 | Not closed: this review withholds |

- **The `60196aab` backend result carries forward to `7a559069`: accepted.** `backend`, `supabase`, `.github` and the qualification scripts are identical in the two commits. The one web file that changed and that a backend test reads is covered by that test, which the reviewer ran on this commit (15 passed). The backend suite was not run again.
- **Fault 1, false completion (M2-15).** The run page said "All 4 steps finished" for a completed run in which one step had failed. This can happen with the qualified Play: when the AI analysis fails, the approved change is still made.
- **Fault 2, a lost input (M2-14, M2-15).** A retry did not notice when the run's result had replaced a value that a later condition reads. The retry could then take the other branch and make that branch's change.
- It found no way for a retry to repeat a finished or unconfirmed change, and no weakened check since `5394cd1e`.
- **Smaller points.** Everyone in a workspace, viewers included, can now see each member's email, title and role in Team settings. Core already allowed this; the owner should confirm it is intended. `hands-on.sh` doesn't say that it needs the internet to install, keeps the test sign-ins on disk afterwards, and its claim to listen on this computer only is not proven for the database containers.

**Independent verdict on `0d95fd0a`: engineering ACCEPTED, M2 sign-off WITHHELD (2026-12-28).** Commit `0d95fd0a9d2b8c1859db04ab740bab5c32cb9f27`, tree `ab7302339a73c1f9b91c2e01c7b576ab3b36db23`. The same read-only AI reviewer that ruled on `7a559069`. It wrote none of the changes and made none of the evidence. It downloaded all 42 original files itself and every one matched GitHub's digest. The verdict covers this commit only. It is not hands-on evidence, final acceptance or release approval.

| Rows | Verdict |
|---|---|
| M2-01 to M2-12, M2-16a, M2-18 | Satisfied in their stated scope |
| M2-13 | Satisfied for the Freshservice status change only |
| **M2-14** | **Satisfied**, in the scope above |
| **M2-15** | **Satisfied**, in scope. AI-decided branches and agent steps can still lose a replaced input on a retry; the qualified Play has neither kind of branch |
| M2-16b, M2-17 | **BLOCKED** |
| M2-19 | VD-1: founder deferral, **NOT PASSED**. VD-2 to VD-5 **BLOCKED**. VD-6 and VD-7 not satisfied: NOT RUN, and no founder deferral is recorded |
| **M2-20** | **PARTIAL.** The engineering evidence reconciles on this build. It can't close while mandatory hands-on rows have none |
| M2-21 | **PARTIAL.** This review accepts the engineering and withholds M2 as a whole |

- It accepted carrying backend, startup and static over from `c351dea3`.
- It found no weakened check. No journey assertion disappeared since `7a559069`.
- **Minor, not fixed so the build does not change:** the small label "Execution steps finished" (`run-outcome-display.ts`) still appears on a completed run with a failed step. The same page says how many finished and which one failed. Change it in the next build.

**Founder decision, 2026-12-28, after that verdict: VD-6 and VD-7 are deferred until after launch.** These are the 20-minute Voice conversation, and the phone app microphone and in-car audio. Their criteria are unchanged, and both stay **NOT RUN and NOT PASSED**. They are not among the Voice checks due before the private pilot; VD-2 to VD-5 still are. The build does not change.

**COMPLETION NOTICE, 2026-12-28: M2-14 and M2-15, independently accepted for the scope stated.** A Goal that ends partly done is reported truthfully on Web, Chat and Voice after a restart, its finished change is never repeated, and only the unfinished step can continue. Evidence: the current candidate and verdict above. This leaves no M2 engineering row open that a machine can close. M2 itself is **OPEN** and nothing is approved for release. Remaining, with owners:

| Open | Owner | Smallest action |
|---|---|---|
| M2-16b | Front | Name testers, a Windows 11 PC and a Mac (plus a Linux or Windows computer to run the setup for it). Run G1 to G7 on this build with both pairings |
| M2-17, then VD-5 | Owner, then Desktop | Get a Windows signing certificate and an Apple Developer ID, confirm which systems are in scope, then test two signed versions on clean machines |
| VD-2, VD-3, VD-4 | Owner, then Voice | Name the device and tester, and approve the paid speech use |
| VD-6, VD-7 | Voice | After launch, as the founder decided on 2026-12-28. **NOT RUN, NOT PASSED** |
| VD-1 | Voice | After production, as decided. **NOT PASSED** |
| M2-20, M2-21 | Integration, then an independent reviewer | Attach the hands-on evidence to this build and have it reviewed. If product code changes, pin again and rerun only what is affected |

**Earlier reviews.** An independent AI reviewer started by this session reviewed four versions. It found, among other faults, that Chat could call a Goal complete because a run had finished, and that "by at least 10%" was saved as a target of 10%. All blocking faults were fixed and it accepted the code. It also accepted the unanswered-write fix. The changes made after its verdicts were not reviewed again by it: two one-line additions it suggested, one wording change in the goal dialog, and the reason now kept on the audit record of a held run.

**Gaps**
- **Other apps still credit an unanswered update from a matching record.** This was reproduced for HubSpot deals, Salesforce opportunities, Jira issues and Zendesk tickets. A HubSpot match can complete a run's receipt, which Goal credit relies on. M2's evidence covers Freshservice only. No timeout result here applies to them. The owner decides whether any of these apps is in the launch scope; if one is, this blocks M2-13 for it.
- **Goal page wording before a result is measured.** After a run finishes, the Goal says "evidence unavailable" and that proof couldn't be read. Nothing is wrong at that point; the result is just not measured yet. It claims no success, and it reads correctly after measurement.
- The Settings page has one main region inside another. That is a navigation nuisance for screen readers, not a WCAG A or AA failure.
- A create is credited when exactly one matching record appeared after sending, so someone else's identical record could qualify.
- A receipt settled under the old rule stays settled.
- If the app answers but saving the receipt fails, the write is also unconfirmed.
- The run page still offers "Run again" on an opportunity's run and on one with an unconfirmed change. It then gives the reason it can't.
- Speech, the language model, Freshservice and its key window are stand-ins. The measurement uses a moved clock, so the hourly schedule itself was not exercised.
- **Typing in the key window is not proven under a normal browser's settings.** Automated typing sometimes went to the page behind it when the window ran in its own process, as it does for customers. The test runs it in the same process. Check it once by hand (M2-01).
- When the language model is down, Gravitre stops calling it for a minute. The journey waits 65 seconds before it asks Chat and Voice, so what they say in that minute is not tested.
- Everyone in a workspace, viewers included, can see each member's email, title and role in Team settings. The owner should confirm this is intended.
- The people, the partner link, the reviewer's access and skipping onboarding are set up through the API.
- A prepared plan does not start if more than one Play is ready.
- Goals for "this quarter" say a dated measurement is unavailable for a ratio such as SLA compliance.
- With several numbers in one goal the first one wins, so "In 90 days raise SLA compliance from 80% to 95%" is read as 90. The dialog shows the target before saving.
- An unconfirmed step can never be shown to be absent, so it can't be retried. When that is added, the check must match changes one to one instead of counting them.
- A later step that only reads through a general capability also stops a retry once it has run.
- An AI-decided branch, or an agent step that receives the value without naming it, can still lose an input the result replaced.
- After a reload the ticket panel says a ticket is chosen, but not which one. The run page shows an ID instead of who started the run.
- Workspaces created earlier keep the old sample agent text.
- On the development server, two announcer regions can exist for a moment while the Goal page starts on a phone. `goal-announcer-startup.spec.ts` fails intermittently because of it, before this change as well, and no CI workflow runs that test.

### M2 checklist against existing evidence (2026-12-27)

Every requirement in the Master Plan M2 section, mapped to its evidence. Updated 2026-12-28 for `0d95fd0a`. **M2 is OPEN.** Of 22 rows: 17 SCOPED PASS, 2 PARTIAL, 3 BLOCKED. The independent review **accepted the engineering rows** on this build and **withheld M2 sign-off**; see its verdict above.

- **SCOPED PASS** means it passed for one Play, on synthetic data, on the commit named. It does not certify the final build.
- **PARTIAL** means some proof exists and the missing part is named.
- **MISSING** means only unit or integration tests exist, not a signed-in journey.
- **BLOCKED** means it needs a person, machine, device or certificate that nobody has provided. It is not passed and not waived.
- **NOT PASSED** means the requirement stands and has not been met.

| ID | Requirement | Status | Existing evidence | What is missing |
|---|---|---|---|---|
| M2-01 | Connect an authorized system | SCOPED PASS | Slice 9 above, [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567): connected and limited on the website | Typing in the key window under normal browser settings. Other connectors |
| M2-02 | State an objective on a surface | SCOPED PASS | Slice 9 above, [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567): typed and saved on the website. Voice starts a saved Goal (slices 1 to 5) | Goals with several numbers |
| M2-03 | Review evidence-backed options | SCOPED PASS | Slice 9 above, [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567): options, evidence and unavailable options shown before saving, then one chosen | One ready Play per plan |
| M2-04 | Route an eligible action for approval | SCOPED PASS | Slices 1, 3 and 4, and [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567) on the pinned build | |
| M2-05 | The same verified result on every supported surface | SCOPED PASS | Slice 9 above, [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567): the measured 100% against 95% on Web, Chat and Voice | The clock was moved to reach the measurement |
| M2-06 | Unavailable connector | SCOPED PASS | Slice 6 above, [52064652854](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52064652854) on `36ac201b`: down at the start, down just before the write, and access revoked. Again on the current candidate, [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567) | Access lost between the last read and the write gets no specific reason. Other connectors |
| M2-07 | Approval denial | SCOPED PASS | Slice 4, [52048194716](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52048194716). Again on the current candidate, [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567) | Rejection at a pause inside a run |
| M2-08 | Revoked access | SCOPED PASS | Slice 5 above, for member removal and a change to viewer. Again on the current candidate, [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567) | The partner (MSP) access, audit and billing cases listed as not tested in slice 5 |
| M2-09 | Cross-tenant and wrong-workspace requests | SCOPED PASS | Slice 8 above, [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567): a stranger and the wrong workspace on API, Web, Chat and Voice | |
| M2-10 | Worker restart | SCOPED PASS | [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567), `recovery`: the server is killed after the write lands. One write, one unconfirmed receipt, the run held for a person, nothing sent again | An unanswered Freshservice write is not completed automatically |
| M2-11 | Replay | SCOPED PASS | Slices 1 and 3: one write and one receipt after repeats. Again on the current candidate, [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567) |  |
| M2-12 | Disconnection | SCOPED PASS | Slice 3: the Voice socket dropped and reconnected. Again on the current candidate, [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567) | A silent network loss was not tested |
| M2-13 | Connector timeout | SCOPED PASS | Slice 10 above, [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567), `timeout`: applied, not applied, and the same change by someone else 3 seconds later are all unconfirmed. An answered control finishes | Freshservice only. Other apps still credit a matching record |
| M2-14 | Partial completion | SCOPED PASS | [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567): `goal-partial`, a saved Goal, and `partial`, a workflow with two approved changes | The Goal case uses a test-only two-step Play, and the step that continued is a read |
| M2-15 | No lost work, unauthorized or duplicate effect, or false completion | SCOPED PASS | Held in all twelve journeys, [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567), including after a restart, after a failed analysis and for a run that recovered | AI-decided branches and agent steps can still lose a replaced input on a retry. The gaps listed above |
| M2-16a | Accessibility, automated | SCOPED PASS | [52219071557](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071557), four browser setups, now also while pages load | Home picture between 401 and 430 px. Local fixture pages, not signed-in ones |
| M2-16b | Accessibility, real screen reader | **BLOCKED** | None. Owner: Front. The setup for the tester's own computer is `scripts/ci/m2/hands-on.sh`. On 2026-12-28 the exact script and build `0d95fd0a` were started on a Linux test machine without a tester: it was ready to hand over, two decisions were waiting, and the database listened on that computer only. That is setup, not a result | A tester runs the [signed-in Goal and approval journey](FRONT_HUMAN_VERIFICATION_CHECKLIST.md#g-m2-signed-in-goal-and-approval-journey-with-a-screen-reader). Front has not named a tester or a machine |
| M2-17 | Signed desktop | **BLOCKED** | Unsigned Linux QA build only. Owner: Desktop | The signed installer on a clean machine for each system in the table below. No certificates, signed installer or machines are available |
| M2-18 | Voice, synthetic | SCOPED PASS | Slices 1, 3 and 5; simulated Voice 51979601618 on `e03579a4`. Again on the current candidate, [52219071567](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52219071567) | This is not microphone or playback proof |
| M2-19 | Voice on physical devices | **BLOCKED** | None. Owner: Voice | See the separate rows below |
| M2-20 | Every named assertion on one pinned commit and tree, evidence retained | PARTIAL | `0d95fd0a`, tree `ab730233`: see the table above. Backend, startup and static are carried over from `c351dea3`, which the reviewer accepted | The hands-on rows below have no evidence on this build |
| M2-21 | Independent engineering review of that exact build | PARTIAL | Engineering accepted on `0d95fd0a`, M2 sign-off withheld. See the verdict above | A short independent review of the hands-on evidence |

**Remaining work, grouped**

| # | Work | Closes | Needs |
|---|---|---|---|
| 1 | DONE in slice 6: connector down, then connector timeout | M2-06, M2-13 | |
| 2 | DONE in slice 7: one step succeeds and a later step fails | M2-14, and M2-15 with 3 | |
| 3 | DONE in slice 8: an outsider and a wrong workspace | M2-09 | |
| 4 | DONE in slice 9: one customer journey in the browser | M2-01, 02, 03, 05 | |
| 5 | DONE: accessibility checks in CI | M2-16a | |
| 6 | Screen-reader journey, signed desktop, Voice on devices | M2-16b, 17, 19 | A tester, machines, devices and certificates |
| 7 | Pin one build, run every engineering check once, independent review | M2-20, M2-21 | 1 to 5 |

**Signed desktop, by system (M2-17).** The systems come from the release-ready rule in `FRONT_006_DESKTOP_RUNBOOK.md`. The Desktop owner confirms which are in scope. A row passes only with the signed installer on a clean machine.

| System | Tester | Exact OS version | Build and installer hash | Result |
|---|---|---|---|---|
| Windows 10 x64 | none named | | | **BLOCKED**: no signing certificate, no clean machine |
| Windows 11 x64 | none named | | | **BLOCKED**: same |
| macOS, Apple silicon | none named | | | **BLOCKED**: no Developer ID or notarization, no clean Mac |
| macOS, Intel | none named | | | **BLOCKED**: same |

**Voice on devices (M2-19), each against its original criterion.** Synthetic audio does not count for any row.

| # | Requirement | Original criterion | Status |
|---|---|---|---|
| VD-1 | Interruption | 300 ms p95 on a physical device | **NOT PASSED**. Deferred to after production by the [founder decision of 2026-12-26](#final-build-scope-and-r2-source-rule--2026-12-26-utc). Threshold unchanged, no speed claim |
| VD-2 | First audible response | 500 ms p50 to the first meaningful sound, 5 s p50 for plan-only, under the original conditions (Master Plan, Voice gates) | **NOT RUN / NOT PASSED**: device and tester. Deferred to after deployment by Cesar's M3 direction of 2026-12-31 (Master Plan, M3 "Deferred only where…") |
| VD-3 | Multi-turn conversation | Five consecutive multi-turn acceptance cases with genuine device evidence (Master Plan, Voice gates) | **BLOCKED**: same. No deferral is recorded |
| VD-4 | Listening quality | On a real device: no clipped or repeated syllables, stale playback, unauthorized speech or bleed between turns (Voice plan, VE-02) | **BLOCKED**: same. No deferral is recorded |
| VD-5 | Desktop microphone | One permission prompt, and the four failure messages each show their own fix (Desktop runbook, row 5) | **BLOCKED**: needs the signed desktop build |
| VD-6 | Long conversation | 20 minutes on iOS Safari and on desktop, with production speech providers and the owner's sign-off (Voice plan, V7) | **NOT RUN, NOT PASSED.** Deferred until after launch by the founder decision of 2026-12-28. The criterion is unchanged |
| VD-7 | Phone app microphone and in-car audio | Rows F6 and F7 in `FRONT_HUMAN_VERIFICATION_CHECKLIST.md` | **NOT RUN, NOT PASSED.** Deferred until after launch by the founder decision of 2026-12-28. The criterion is unchanged |

**Hands-on gates: what each one needs (M2-16b, M2-17, M2-19).** None of these can be met by an automated run. Nobody and nothing is named yet, so every row is **BLOCKED** except VD-1, which stays deferred to after production and **NOT PASSED** with its 300 ms p95 limit unchanged.

| Gate | Platforms | Tester and machine | Build and origin | Smallest next step, and who |
|---|---|---|---|---|
| Screen reader (M2-16b) | **Both:** NVDA with Chrome on Windows 11, and VoiceOver with Safari on a Mac. iPhone VoiceOver and NVDA with Firefox ESR moved to broader launch validation (owner decision, 2026-12-28), both **NOT RUN** | A screen-reader user per pairing, on their own computer | `scripts/ci/m2/hands-on.sh` with the candidate commit, on that computer. No hosting or new accounts. A Mac needs a second Linux or Windows computer to run the setup | Front: name the testers, a Windows 11 PC and a Mac |
| Signed desktop (M2-17) | Windows 10 and 11 x64; macOS 11 or later on Apple silicon and Intel | One tester with four clean machines | Windows installer signed with a code-signing certificate; macOS disk image signed with a Developer ID and notarized; test web and API addresses | Owner: get the two certificates and confirm which systems are in scope |
| Voice on devices (VD-2, VD-3, VD-4) | The phone or computer the owner names for launch | One tester and that device, with its own microphone and speaker | The same test address, with speech providers approved for the test | Owner: name the device and approve the provider use, which is paid |
| Desktop microphone (VD-5) | As M2-17 | As M2-17 | The signed desktop build | Waits for M2-17 |
| After production (VD-1) | A physical device | | | Voice: run it after production, as the founder decided. **NOT PASSED** |
| After launch (VD-6, VD-7) | As their own criteria say | | | Voice: run them after launch, as the founder decided on 2026-12-28. **NOT RUN, NOT PASSED** |

**First private pilot (owner decision, 2026-12-28).** Freshservice ticket status is the only change allowed. HubSpot, Salesforce, Jira and Zendesk changes are out, and reading is decided separately for each app. The scope, the participant text and an unpublished draft clarification of the public pages are in [`PRIVATE_PILOT_CHECKLIST.md`](PRIVATE_PILOT_CHECKLIST.md). This changes no M2 row, waives nothing and is not release approval.

**Independent review (M2-21).** Owner direction, 2026-12-27:
- The reviewer is a separate, read-only AI reviewer that wrote none of the changes and produced none of the evidence. Agents that reviewed slices 1 to 5 suggested fixes along the way, so M2 uses a new one.
- Before the review is assigned, the reviewer must open the pinned commit and download the original CI artifacts itself. Downloading was checked on 2026-12-27 with artifact 17952160452, and its digest matched. M2 journey artifacts expire 30 days after a run, but the full backend and web artifacts expire after 7. The review must start inside that window, or those checks must be run again.
- The reviewer rules on every required row and withholds sign-off if anything is missing. A BLOCKED or NOT PASSED row therefore keeps M2 open.
- This counts as independent engineering review. It does not replace hands-on results or customer acceptance.

Live-provider checks stay DEFERRED until an authorized deployment and are not counted here. This does not reopen M1 or authorize a release.

## M2 certified for the engineering scope only · 2026-12-28 UTC

Cesar approved moving the three hands-on categories to a mandatory post-deployment, pre-private-pilot checkpoint and requested M2 certification based on engineering. **M2 engineering is certified for the independently accepted synthetic scope only** on commit `0d95fd0a9d2b8c1859db04ab740bab5c32cb9f27`, tree `ab7302339a73c1f9b91c2e01c7b576ab3b36db23`. The independent engineering acceptance, all 12 joined journeys and the 42 verified original artifacts are recorded above. The review's earlier withholding of full M2 sign-off remains accurate for the prior scope. This entry does not mark hands-on checks passed, certify customer readiness, authorize deployment, or open the pilot.

| Required after separately authorized deployment and before opening the pilot | Owner | Status |
|---|---|---|
| M2-16b: G1–G7 with NVDA + Chrome on Windows and VoiceOver + Safari on macOS | Front | DEFERRED, NOT RUN |
| M2-17: signed Desktop install and update on in-scope clean machines, with session retention | Desktop | DEFERRED, NOT RUN |
| M2-19: all applicable real-device Voice checks, retaining original criteria and including the existing 300 ms p95 interruption threshold | Voice | DEFERRED; no new pass |

**Voice scope, founder decision of 2026-12-28.** The 20-minute conversation (VD-6), and the phone app microphone and in-car audio (VD-7), move until after launch. They are not needed to open the private pilot, their criteria are unchanged, and both stay NOT RUN and NOT PASSED. The other Voice rows in the table are not changed by this.

Integration must link results to the exact deployed build and obtain independent readback before the private pilot opens. Use isolated tests with synthetic data unless separately authorized. Paid provider tests and production changes still need separate approval. The broader-launch accessibility pairings remain NOT RUN. See [the private pilot checklist](PRIVATE_PILOT_CHECKLIST.md#mandatory-hands-on-checkpoint-before-the-pilot).

**Clarified by the founder, 2026-12-28.** "After production" means after an approved deployment, not after the pilot opens. The 300 ms p95 interruption check is due after deployment and before the pilot, and is not a development gate. It stays NOT PASSED with its threshold unchanged. The 20-minute conversation, phone app microphone and in-car audio checks stay after launch, NOT RUN and NOT PASSED.

**Later wording change on the Goal page.** `acf3afb2` changed "evidence unavailable" to "Result not verified yet" after the certified build. Three tests still expected the old words. They now expect the new wording, and still require that the result is not called verified ([signed Goal](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52246328109), [web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52246328168)). Both certified commits are unchanged, and this is not part of either.

## M3 requirement map and first check · 2026-12-28 UTC

M3 is **OPEN**. This maps the [Master Plan M3 section](GRAVITRE_MASTER_PLAN.md#m3--scalability-and-operational-readiness-for-customers) to what exists. It is a first pass over the source, not an audit. "Pieces exist" means code or tests were found; none has been reviewed against M3.

| ID | Requirement | State | Owner |
|---|---|---|---|
| M3-01 | Agreed customer mix, load and numeric pass marks, set before testing | AGREED 2026-12-28: the founder approved the draft as the engineering test target, not a launch promise or a deployment approval. Not yet run | Integration drafts, founder approves |
| M3-02 | Sustained and burst capacity, slowest-request times, error rates | OPEN. CH-21 covers a small set of Goal reads only. Needs M3-01 | Integration |
| M3-03 | Queue recovery | PARTIAL. Existing Redis tests cover a dead worker, expired claims and dead letters. Queue recovery also measured beside 5,000 waiting runs. A real server kill and restart under mixed load passed on `9abb2c7b`, with atomic billing on (see the restart entry) | Core |
| M3-04 | A busy workspace does not degrade others | PARTIAL. Workflow runs take turns at a flat cost. One busy workspace no longer slows other workspaces' reads much: 41 ms alone, 64 ms beside it at p95 (was 51 and 534). Agent jobs and knowledge ingestion still take the oldest first | Core |
| M3-05 | Onboarding and offboarding rehearsal | OPEN. Deletion now refuses a legal hold, running work or a live subscription; audit history still goes with an allowed deletion. No rehearsal yet | Core, Front |
| M3-06 | Access isolation | PARTIAL. A stranger was refused on 11 of 11 requests under a baseline load. M1 and M2 negatives apply to their builds | Core |
| M3-07 | Billing and entitlements | PARTIAL. One usage and one extra-cost charge per run, shown through a crash, a replay, a baseline load and a restart that cut off two charges. Entitlements not rehearsed end to end | Core |
| M3-08 | Consent and data lifecycle | Pieces exist: retention, erasure and consent tests | Core, Nexus |
| M3-09 | Monitoring and escalation, with named owners | OPEN. Metrics exist; no incident procedure with owners was found | Integration, founder names owners |
| M3-10 | Backup and restore | OPEN. Single test databases are restored in CI; no full restore rehearsal was found | Integration |
| M3-11 | Rollback keeps audit history and repeats no outside change | PARTIAL. A migration rollback drill exists; not joined to a release rollback | Integration |
| M3-12 | No launch blockers, and independent acceptance on the release candidate | OPEN | Integration, independent reviewer |

### M3-04 first check: workspaces take turns in the workflow queue

- **Problem, reproduced.** Workflow runs were handed out strictly oldest first, and each worker process does one at a time. With 195 runs queued by one workspace, another workspace's single run waited behind all of them. Four of five new tests failed on the old code.
- **Change.** `backend/app/workers/workflow_queue.py`, inside the existing atomic claim. The next run comes from the waiting workspace with the longest time since its last turn, so each waits for at most one run from every other. Order inside a workspace is kept. Same queue, lease, single owner per run and recovery. No second queue or scheduler.
- **Build.** `34675c020dc1397473334d434cd3d5fd20f43aac`, tree `e4f2afdf19ab3eb5a2ba0397b99228c5eb1840a6`.
- **Tests.** [Full backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52247228916): 23,340 passed. [Static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52247229099) and [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52247228948) passed. The five queue tests pass.
- **Cost.** One local measurement with a disposable Redis: a claim took about 1 ms with 100 runs waiting, 3 ms with 1,000, 24 ms with 10,000 and 168 ms with 50,000. This is not a capacity result. Fixed on 2026-12-28: see the last entry.
- **Independent review.** ACCEPT from a read-only AI reviewer started by this session who did not write the change.
- **Not proven.** A long run still occupies its worker, so waiting time also depends on how many workers there are; M3-01 and M3-02 decide that. The in-memory queue used only in development is still oldest first.
- **Next.** Agree M3-01, then the same turn-taking check for agent jobs and knowledge ingestion.

## Frontend walkthrough, plain wording and branding · 2026-12-28 UTC

**Result: engineering implemented and tested on `development`. Not a customer or hands-on acceptance.** M1 stays closed on `e03579a4`; M2 stays engineering-certified on `0d95fd0a` only. Neither certificate covers this work.

- **Build.** `16eea27f5017df2f9bda6191d770b21768367f71`, tree `6be55a0378ddb61763024b5879056e3cb3fbd86c`. Most of the change is in `78a387de`; `a38252b5` and `16eea27f` finish it.
- **Requirements advanced.** Front parity and accessibility of the Goal and approval journey (M2-16a), and the labels the deferred rows M2-16b, M2-17 and M2-19 rely on. No row is closed by this.
- **Names.** Pages that showed who started, asked for or decided something as an account ID now show the person's name, or "a teammate" when the name isn't available. Names come from the existing workspace membership.
- **Internal terms.** Record IDs, stored codes and engine names were taken off customer screens. Where support needs an ID, it is behind **Copy support reference**.
- **Exact values.** An approver can open the literal values of a request. Every value a person gave is shown; only Gravitre's own records are left out, and text can't pass for another field.
- **Text and layout.** Shorter wording, one shared look on web, Desktop, phone and the browser extension, including setup, connect, not-found and email screens.
- **Not changed.** Who can approve, permission checks, execution, retry and evidence rules.
- **CI.** On `16eea27f`: [web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52337263301) and [accessibility](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52337263225). On `a38252b5`: [all 12 QA journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52333776229). On `78a387de`: [full backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52328536657), [signed Goal](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52328536622), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52328536563), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52328536568) and [MSP browser](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52328536566). All passed. Later commits changed no backend code. Two journeys and one web test first failed on `78a387de` because they expected the old wording; the two journeys now require the page's full status line. One backend group stalled while installing packages and passed when only that group was rerun.
- **Independent review.** ACCEPT from a read-only AI reviewer started by this session, after rounds of changes on Exact values. Its last two findings were untrue lines in the hands-on guide; both are corrected.
- **Browser-tested.** 73 web screens at desktop and phone width on a local synthetic workspace, plus setup and connect; Desktop and phone app interfaces in Chromium with stand-in data; the extension's own screenshot tests.
- **Source only.** Marketplace listing detail, the staff-only `/admin/commercial` and `/platform/cs-workspace` pages, and full Models and Federation content outside fixtures.
- **NOT RUN.** Signed or native Desktop and phone builds, Safari, real devices, screen readers and any deployed build. The 300 ms p95 interruption check stays NOT PASSED.
- **Needs a person.** Saved reference pictures in `e2e/front-journey/__screenshots__` were not replaced.
- **Known gaps.** Long Play and workflow descriptions are shortened in lists and shown in full on their own page. The workspace ID stays on the Organizations page because partner invites need it. Desktop has no Goals screen. Scheduled items and connector activity have no person's name to show. The run page doesn't give the reason when an approval step inside a run is rejected. The Freshservice automatic-start panel stays hidden (founder decision of 2026-12-28, next entry).
- **Next.** Hands-on checks in [the guide](PILOT_HANDS_ON_TEST_GUIDE.md) after a separately approved deployment and before the pilot.


## Teammate emails, Freshservice automatic start, and the picture comparison · 2026-12-28 UTC

**Result: engineering implemented and tested on `development`. Not deployed, and not an acceptance.** M1 stays closed on `e03579a4`; M2 stays engineering-certified on `0d95fd0a` only.

Founder decisions of 2026-12-28: keep Freshservice automatic start hidden and off for the pilot; show teammates' names, roles and titles, but emails only to the person and those who manage invitations; prepare a picture comparison without replacing the saved pictures.

- **Build.** `f37cebf2d2096aa8ca10346c11f756f3ed860e98`, tree `56780f9fe808460cea2bb2d5ffca651e8dd5d5b0`. The migration is `be409ff3`; most of the change is `27a86132`.
- **Emails.** The rule is the existing "Invite and manage members" permission: owners, admins, and any custom role given it. It is applied to what the server and web routes return, not only to the page: members, invitations, audit records and exports, connection activity and settings, saved reports, sharing and departments. A person with no saved name is shown by the part of their address before the @.
- **Straight from the database.** Migration `20261228180000_teammate_email_visibility.sql` stops members reading those columns with their own sign-in. **NOT APPLIED to any managed database.** Until it is, a member can still do that. It must go in through the governed release after the web app of the same commit and before the pilot (P9 in [the pilot checklist](PRIVATE_PILOT_CHECKLIST.md)).
- **Both views tested** with two disposable accounts on a local synthetic workspace that had the migration, desktop and phone width. The owner saw both emails. After a real role change to member, the other person saw both names, roles and titles and only their own email, on the page and in ten server and web answers. Direct database reads of the hidden columns were refused.
- **Freshservice.** `FRESHSERVICE_AUTO_START_ENABLED` is off unless set. With it off, ticket events start nothing, triggers can't be saved, and saved ones are ignored. Starting by hand is unchanged. No pilot workspace exists yet, so each one is checked with section 4a of the pilot checklist; this does not hold up the pilot. A workflow's own signed web address and schedules are separate features that an admin can turn on; the same check covers them.
- **Pictures.** The new build of `27a86132` was captured for all eight screens in desktop Chrome, phone-width Chrome, Firefox and WebKit, beside the saved ones ([run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52350009695), artifact `screenshot-comparison-27a86132…`).
- **Founder's picture review, 2026-12-28.** All 32 pairs reviewed; all screens approved once these changes are made: keep the chat icon on the closed chat button, use the two-bar logo in artwork, put the Goal decision above the illustration on phones, and say what will change above Approve on phones. Run details stays as it is. This was a screenshot review, not hands-on sign-off. Team settings and Freshservice were not in the set.
- **Those changes** are `ad5698d2`, tree `a5ed12a8`. The approval summary also names the app, lists fields being emptied and says when its list may be incomplete. The Connectors product picture on the public Features pages was retaken with the right logo; it goes live only with a release. Pictures are now captured on a fixed date, so they don't go stale. Local web tests: 3,410 passed, 5 skipped. The same reviewer: ACCEPT after three rounds of changes. CI on this commit: IN PROGRESS.
- **Saved pictures: NOT REPLACED yet.** The founder later asked for them to stay as they are. See the next entry.
- **CI.** On `27a86132`: [web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52350009632) and [MSP browser](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52350009636) passed. The [full backend run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52350009635) **failed** six cases of one audit test that didn't pass the new required "viewer". Fixed in `95bc9c7a`; `f37cebf2` also makes the email lookup complete when the database returns short pages. On `f37cebf2` the [full backend run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52354483291), [static checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52354483234), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52354483247) and [accessibility](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52354483346) all passed.
- **Independent review.** ACCEPT on `27a86132` and on `f37cebf2` from a read-only AI reviewer started by this session. Its condition, that the audit reader tests pass in CI, is met.
- **NOT RUN.** Any deployed build, real Safari, real phones, screen readers. The 300 ms p95 interruption check stays NOT PASSED.
- **Next.** Hands-on review of Team settings and Freshservice. M3-01 needs a draft load mix and pass marks for approval.

## Goal, Approvals and Run Details walked through · 2026-12-28 UTC

**Result: engineering verified on `development` with synthetic data. Not human sign-off, not deployed.** M1 stays closed on `e03579a4`; M2 stays engineering-certified on `0d95fd0a` only.

- **Build.** `19164f20393b5ed0af4592ca4fbc69b0b59a139f`, tree `2afea7e735cd6c20a3ea77bcfbe8375973383c54`, on top of `ad5698d2`, whose four checks had also passed ([signed Goal](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52358969659), [web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52358969509), [journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52358969508), [browsers and pictures](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52358969512)).
- **Walked** as requester and approver on the local synthetic workspace at `c25a6fc5` (the same app code as `ad5698d2`), in Chromium at 1280, 412, 360 and 320 px. Most fixes below were then loaded into that workspace and rechecked there; the later review changes were checked by browser tests only.
- **Fixed.** The requester's phone bar offered only Reject and didn't say someone else had to approve. A shortened change didn't say so. A failed run with no finished step said it reported a result. Run again didn't warn that it repeats finished steps. A partly done run was headed by its error, and its advice disagreed with Retry. A finished Goal run said "confirmed" while its Goal said not yet. Approvals could say "Nothing was decided on this page" after a decision there. The pilot guide called the Goal's **Runs** list the Ledger.
- **Not changed.** Who can approve, reject or retry; execution; evidence rules.
- **CI on this build.** [Signed Goal](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52368894139): 44 and 1 passed. [Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52368894132): 3,419 passed, joined check 6 passed. [Journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52368894165): all 12 passed. [Browsers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52368894014): desktop Chromium, Firefox and WebKit 85 passed each with none skipped; phone-width Chromium 49 passed, 36 skipped. The 36 are the page-width and large-text cases, which run in the three desktop engines instead.
- **Pictures.** [32 screens beside the saved ones](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52368894014/artifacts/18082131621). The saved reference pictures were replaced with this set later on 2026-12-28, at the founder's direction: all 32, byte-identical, recorded in [the picture review](../../e2e/front-journey/__screenshots__/REVIEW.md). The comparison against them has not been run.
- **Independent review.** REJECT first, for sending people to the Approvals page for runs that are decided on their own page; ACCEPT after the fixes. A read-only AI reviewer started by this session. Its two last small suggestions were made after that and tested, not re-reviewed.
- **Walkthrough's own closing check.** It reported a failure because extra decisions were made beyond the tester's script. The Goal had one run and one receipt.
- **Known gaps.** The failed-run artwork always shows three ticks, whatever the real step count. A rejected run is labelled Cancelled, with the reason shown below. An owner can approve their own chat or plain workflow request; that is the existing rule.
- **NOT RUN.** Real Safari, physical phones, screen readers, signed Desktop install and update, any deployed build. The 300 ms p95 interruption check stays NOT PASSED.

## M3 first batch: shared queue cost, one charge per run, and the draft load profile · 2026-12-28 UTC

**Result: correct results under load, and slow neighbours found.** M3 is not qualified. M1 stays closed on `e03579a4`; M2 stays engineering-certified on `0d95fd0a` only. Nothing was deployed.

- **Build.** Four pushes, in order. Each row's checks ran on that commit; none of this is one release candidate.

| Commit / tree | What | Checks |
|---|---|---|
| `20867a4b` / `bab7b1f4` | One charge per run | Covered by the next row |
| `63ae062b` / `d7084bc3` | Phone approvals, shared queue | [Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52380694123), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52380694069), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52380694289): PASS. [Browsers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52380694051): Chromium desktop and phone, Firefox, WebKit PASS; screenshots PASS. [Journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52380694177): 12 of 12 PASS. [Backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52380694168): 9 of 10 parts and the partner setup PASS; part 7 FAILED on the same outdated test |
| `7a6c7ef7` / `966a30d2` | Goal-path baseline | [Baseline](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52381235119): 7 of 7 correctness checks PASS |
| `87d418d7` / `4bd6b431` (with `515d0f8f`) | Agent jobs, ingestion claim, workspace deletion | [Static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52383179225), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52383179171): PASS. [Partner browser journey](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52383179185): PASS. [Backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52383179155): FAILED on one outdated test, corrected in `402a2439` (next entry) |
- **Phone approvals (Front).** Below 1024 px, when one line can't hold everything a request changes, the main button is **Review all 2 changes** (the real number), **Review the full change** or **Review the full request**. It opens the details, moves focus there and decides nothing; **Approve** then appears. A double tap or a held A key can't review and approve in one go. The details now name every field being cleared; before, they left those out. On wide screens, several changes are listed above **Approve**. Permission and server rules are unchanged. The saved reference pictures were not replaced.
- **Shared queue (Core, M3-03 and M3-04).** The turn-taking claim recorded above read the whole waiting list and a record of every past workspace, and Redis serves nobody else meanwhile. Each workspace now waits in its own list and gets one run per round.

| Waiting runs | Past workspaces | Claim p95 / p99 before | After | Unrelated read p99 before | After |
|---|---|---|---|---|---|
| 1,000 | 0 | 4.5 / 5.2 ms | 0.5 / 0.6 ms | 4.8 ms | 0.8 ms |
| 1,000 | 10,000 | 17.9 / 21.7 ms | 0.6 / 0.7 ms | 20.3 ms | 0.7 ms |
| 1,000 | 50,000 | 89.5 / 107.0 ms | 0.5 / 0.6 ms | 105.9 ms | 0.8 ms |
| 10,000 | 0 | 41.5 / 56.4 ms | 0.5 / 0.6 ms | 55.3 ms | 0.7 ms |
| 50,000 | 0 | 254.4 / 281.7 ms | 0.5 / 0.6 ms | 282.0 ms | 0.7 ms |

  50 workspaces waiting, 200 claims each before and 500 after, one disposable local Redis 7.0. Kept: order inside a workspace, one owner per run, crash recovery, delivery limits. Runs left by the older build are picked up; going back to it needs one step, in the [recovery runbook](../integration/workflow-dr-runbook.md).
- **Quiet workspace beside a busy one, queue only.** Real queue functions, two workers, pretend 100 ms runs, 24 quiet runs per case. **A baseline, not a capacity pass:** no API, database, connected app or real run.

| Case | Quiet wait p50 / p95 / max | Quiet runs finished | All runs per second | Run twice |
|---|---|---|---|---|
| Alone | 12 / 24 / 25 ms | 24 of 24 | 2.0 | 0 |
| Beside 5,000 queued runs | 44 / 89 / 90 ms | 24 of 24 | 19.2 | 0 |
| Beside 5,000 and five other workspaces | 164 / 302 / 315 ms | 24 of 24 | 19.2 | 0 |
| Beside 5,000, one worker stops while holding a quiet run | 29 / 56 / 3,126 ms | 24 of 24 | 19.2 | 0 |

- **One charge per run (Core, M3-07).** Ordinary runs were charged with a random key, so nothing could stop or show a repeat. The run's own id is now the key, as it already was for ticket-started runs. The crash journey now uses a workspace over its allowance and counts the usage row and the extra-cost row on their own, after the start, after the crash and restart, and after a replay. PASS in the [recovery journey](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52380694177): one write, one usage charge and one extra-cost charge, unchanged by the restart and the replay. The crash comes after charging; a crash during charging is not covered. With `usage_atomic_enabled` off, a repeat after a half-finished charge could leave out the extra cost, so atomic metering is a release requirement.
- **Quiet workspace beside a busy one, whole Goal path (M3-03, M3-04).** Goal, approval by someone else, action, stored result, on one CI machine that also runs the database. Eight quiet workspaces on their own, then eight beside one busy workspace: 9 callers, 26.7 requests a second, 739 runs started and rejected. **A baseline, not a capacity pass.**

| Quiet workspace | Alone p50 / p95 | Beside the busy one p50 / p95 |
|---|---|---|
| Reading a page's data (72 reads each) | 25 / 42 ms | 416 / 534 ms |
| Starting the Goal (8) | 0.19 / 0.31 s | 0.54 / 1.01 s |
| Approval to first step (8) | 0.06 / 0.08 s | 0.42 / 1.10 s |
| Approval to result (8) | 8.7 / 10.6 s | 9.3 / 9.8 s |

  Correct throughout: 16 of 16 quiet Goals finished with one write, one receipt, one usage charge and one extra-cost charge; 739 busy runs, 739 of each charge; no errors in 3,134 busy requests. During the load a stranger got 403 on all 11 requests, and a cancelled Goal run sent nothing when approved late. **Not acceptable yet: reads were about 13 times slower at p95.** The cause has not been found. The API is one process here and in the production start command.
- **Agent jobs (Core, M3-04).** A job whose worker stopped stayed "running" for good. It is now failed once it is two minutes past its own time limit, and its owner is told. It is never run again by itself, because it may already have changed something. A late result from the lost worker is refused, even after a retry. Limits: a server stop between closing a job and telling its owner loses that notice, and a parent multi-agent task then stays "running" until someone completes it.
- **Knowledge ingestion (Core).** `claim_rag_ingest_job` failed with "column reference is ambiguous" whenever a job was waiting, shown on a disposable Postgres. Migration `20261229090000` fixes it; **not applied to any managed database**. No deployed worker using this claim was found in the repository.
- **Deleting a workspace (Core, M3-05).** Refused while there is a legal hold, work that moved in the last day, or a live subscription; a check that can't be read deletes nothing. Still open: an allowed deletion removes the audit history too (how long to keep it is a founder decision); marketplace purchases and a partner's wholesale plan are not checked; a run over a day old can be missed between steps.
- **Not started.** Alerts on queue length and given-up runs, named incident owners (M3-09), a full restore rehearsal (M3-10), release rollback as one exercise (M3-11).
- **Turn-taking for agent jobs, tradeoff measured on a disposable Postgres, draft not in the product.** Claim p95 / p99 with 10,000 waiting: oldest first 0.1 / 0.2 ms; turns 0.8 / 1.2 ms with 50 workspaces waiting and 12.7 / 13.7 ms with 1,000. 300,000 past jobs did not slow it. The effect on other database users has not been measured.
- **Independent review.** Two read-only AI reviewers started by this session, neither an author. The first rejected the phone and queue changes for two defects (a double tap could approve; a new run could overtake an older one), then accepted them with the billing change. The second rejected the agent-job fix (an error could leave closed jobs unreported) and the deletion check (it missed work approved days later), then accepted both and the migration. The two small edits the first reviewer asked for with its acceptance, and the baseline script, were not re-reviewed. This is engineering review, not customer acceptance.

### M3-01: approved 2026-12-28 as the engineering test target, not a launch promise

Already recorded and reused as they are: Voice interruption 300 ms p95 (founder gate, NOT PASSED); recovery point 15 minutes and recovery time 60 minutes ([runbook](../integration/workflow-dr-runbook.md) targets; no founder approval of them was found); chat first words 1.5 s p50 and 5 s p99 (alert defaults, not approved marks).

| Item | Draft |
|---|---|
| Workspaces | 25 active, plus 200 inactive with history |
| People at once | 50 signed in; burst of 100 |
| What they do | 60% reading Goals, Runs and Approvals; 25% Ask; 10% starting runs; 5% deciding approvals |
| Connected apps | Freshservice for writes, within its own rate limit; the rest read only; all simulated |
| Sustained | 10 runs a minute for 60 minutes |
| Burst | One workspace queues 200 runs in a minute while the others carry on |
| Reading a page's data | p95 500 ms, p99 1.5 s |
| Approval to first step | p95 2 s with no queue |
| Quiet workspace beside a busy one | Its reads at most 1.5 times slower at p95 (today about 13 times); its runs wait for at most one run from each other waiting workspace |
| Errors | 0.1% sustained, 1% in the burst |
| Never | A lost run, a second write, receipt or charge, or anything from another workspace |
| Worker stops mid-run | Finished, or flagged for a person, within 10 minutes |
| Full restore | Loses at most 15 minutes; back within 60 minutes |

- **Next.** Core: find why one busy workspace slows everyone's reads, fix it, and repeat the same baseline before turn-taking is extended to agent jobs. Founder: decide the draft above and how long audit history is kept after a workspace is deleted.

## M3: one busy workspace no longer slows the others · 2026-12-28 UTC

**Result: measured before and after on one commit, synthetic data. Not a capacity pass; M3 is not qualified.** M1 stays closed on `e03579a4`; M2 stays engineering-certified on `0d95fd0a` only. Nothing was deployed.

- **Cause, from the [profiled run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52384082887) on `5e16a1ec`.** Starting a run and deciding an approval called the database directly on the API's one event loop. Every other request waited behind each call while the process sat mostly idle.
- **Fix, `7b5d6ce3` / `078fc7c9`.** Those requests now wait on threads of their own. Per workspace, starts still happen one at a time; per run, so do decisions; per Goal, so do its starts. A closed browser tab can't leave one half done. No worker count, database pool or permission changed.
- **Matched comparison, [run 52391462696](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52391462696) on `ef63d2c2` / `f35e5cf8`.** The same script and fixed schedule against the API code of `44f82909` ([before](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52391462696/artifacts/18090908351)) and of this commit ([after](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52391462696/artifacts/18092335253)). One run of each, on separate CI machines. Quiet: 4 reads a second and a Goal every 15 seconds. Busy: 10 reads a second and 4 runs a second started and rejected.

| Quiet workspace | Before: alone | Before: beside busy | After: alone | After: beside busy |
|---|---|---|---|---|
| Page reads p50 / p95 / p99 (480 each) | 16 / 51 / 234 ms | 155 / 534 / 1,339 ms | 12 / 41 / 158 ms | **17 / 64 / 191 ms** |
| Start a Goal, median / slowest (8) | 0.23 / 0.26 s | 0.37 / 0.39 s | 0.24 / 0.26 s | 0.33 / 0.37 s |
| Approval to first step, median / slowest (8) | 0.09 / 0.16 s | 0.10 / 0.56 s | 0.07 / 0.08 s | 0.07 / 0.08 s |
| Approval to stored result, median / slowest (8) | 8.8 / 9.6 s | 9.2 / 9.8 s | 8.6 / 9.0 s | 9.0 / 9.3 s |

  The person's own wait before approving, a fixed 5 seconds, is in none of these times. The busy workspace's reads went from 473 to 49 ms at p95, and starting and rejecting a run from 611 to 188 ms.
- **Nothing left out, in both.** 480 of 480 quiet reads per phase and 1,250 of 1,250 busy reads were sent on time and answered; 500 of 500 busy runs were started and rejected; none timed out. All 16 quiet Goals finished with one write, one receipt, one usage charge and one extra-cost charge. 500 busy runs had 500 of each charge. A stranger was refused during the load, and a cancelled run sent nothing when approved late.
- **Other checks.** On `402a2439`: [full backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52384949226), all ten parts PASS. On `178f7944`: [phone approvals](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52385913119), 30 of 30 PASS. On `a61a2dca` / `c6c6cf2a`: [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52390486073), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52390486095) and all [12 journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52390486066) PASS; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52390486203) **FAILED**, 16 tests in 3 of 10 parts. Seven read part of the approval route's source and needed its new helpers. Nine imitate a crash by copying the process, and showed a real fault: the copy inherited the thread pool without its threads and waited for good. All 16 pass locally after a correction in the commit that adds this entry; its own backend run decides.
- **Independent review.** Rejected twice (a cancelled request could leave a run stranded; two starts could race on the extra-cost check), then accepted. A read-only AI reviewer started by this session. It had not run the file with the seven failures.
- **Known limits.** Turns cover one API process, which is how it is run today. Several other routes still call the database on the event loop. Stopping the API may take up to 10 seconds longer.

## M3: a real server restart under load · 2026-12-28 UTC

**Result: PASS, 13 of 13 checks, on `9abb2c7b` / `4e408a36`. Synthetic, one restart on one CI machine.** [Run 52394959343](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52394959343), [evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52394959343/artifacts/18091063819). M3 is not qualified; nothing was deployed.

- **Setup.** The API was killed (exit -9) while one workspace read pages and started and rejected runs, others were reading, one approved write had been sent but not recorded, and two charges were being saved.

| Under way at the kill | Afterwards |
|---|---|
| Approved write, sent, receipt not saved | Flagged for a person. One write, one receipt marked uncertain, one usage and one extra-cost charge. Not sent again |
| A Goal waiting for its approval | Approved after the restart: one write, one receipt, one of each charge |
| A start whose charge reached the database | Both charges saved once; the run closed as failed, nothing sent |
| A start whose charge didn't | Neither charge saved; approving it was refused; closed as failed, nothing sent |
| The busy workspace, 483 runs | One of each charge per run; one run still waiting for its decision, as it should |

- **Time.** Down for 15 seconds. Everything left unfinished was settled 5 minutes 13 seconds after the kill, with a 5-minute limit set for this test. The product's default is 60 minutes, and the clean-up is off unless `STALE_RUN_RECOVERY_ENABLED` is set.
- **Fix found on the way.** A run whose start was cut off could still be approved without ever being charged, and blocked its workflow until then. Approving it is now refused, and the clean-up closes it, links finished runs to their Play, or closes the Play. It never charges.
- **Independent review.** A read-only AI reviewer started by this session rejected the first version for five faults and the test for six loose checks, then accepted both.
- **Needed for release.** `USAGE_ATOMIC_ENABLED` on: this result holds only with it. It is off by default, and with it off a crash can lose a run's extra cost. `STALE_RUN_RECOVERY_ENABLED` on, with its limit chosen.
- **Open.** On this commit a start that was charged and then cut off stays charged. The founder decided this on 2026-12-28 (next entry). A cut-off start over 7 days old isn't closed by itself; it can be rejected. A Play with several workflows can look healthy though some never started. A Goal needs its plan checked again before it can restart.

### M3-07 founder decision: a run that never started is not charged · 2026-12-28

- **Rule.** If the original run can safely be resumed, it keeps its one charge. If it is abandoned and verified never started, its usage and extra-cost entries are reversed, once. If money was already collected, the original payment is refunded, not credited. If nobody can tell whether it started, it is held for a person: no retry and no refund.
- **Acceptance.** A crash after charging and before the first step; recovery run twice; one charge on the same run, or exactly one reversal; usage and extra cost counted separately.
- **State: IMPLEMENTED, independently reviewed, not proven in CI.** Migration `20261229120000`, **not applied to any managed database**. It must be applied before `STALE_RUN_RECOVERY_ENABLED` is turned on.
- **Money already collected.** No code in the repository sends workflow-run extra cost to Stripe today, so no automatic refund is built. A person must settle the charge (`refund_due`) when it is marked as reported to Stripe, when its billing period has ended, or when a later run may have cost extra because of it.
- **First review: REJECT, five faults, all corrected with a test each.** An old run approved a moment ago could be closed; a run that began could be reversed after a retry deleted its steps; another run's extra cost could be taken back; a held run told people to start it again; a charge from an ended month was reversed. The second review accepted it.
- **Open.** Nobody is shown a `refund_due` or `held` charge yet: it needs a named owner, an alert and a way to close it (M3-09). Runs rejected or cancelled before approval keep their charge: asked of the founder.

### M3-05/06: access and billing fixes, and open items · 2026-12-28

- **Implemented, independently reviewed; same-build CI pending.** Someone the company directory turns off loses this workspace at once. Unpaid, paused and expired subscriptions are blocked; an unpaid payment form neither gives nor ends access, and an old subscription can't block a workspace that has paid on a new one. The reviewer rejected the first versions (one for people whose directory row has no sign-in, two for billing) and accepted these.
- **Open, onboarding.** A person's first single sign-on fails when their account is created automatically: sign-up already made their profile.
- **Open, offboarding.** If the directory first renames a person whose row has no sign-in and turns them off in a later request, they aren't found; it is only logged.
- **Open, billing.** Stripe events are trusted in the order they arrive. A late "active" after a cancellation, or two paid subscriptions, can leave the wrong one stored. A first purchase also waits for its webhook, so someone may see "activated" a moment before access returns. Reading the live subscription before saving would close both.

### M3 founder decisions: rejected runs, launch load, audit history · 2026-12-28

1. **M3-07, rejected or cancelled before approval.** No execution charge: no allowance used, no extra cost, and a charge already recorded is taken back exactly once. AI used for planning or research keeps its own meter and is never charged again as execution. The rejection or cancellation stays in the audit trail.
   - **Implemented; reviewed by a separate AI reviewer started by this session: ACCEPT.** `20261229150000`: the charge is taken back in the transaction that ends the run, whether the whole run was rejected or cancelled, or an approval step inside it was refused or went unanswered with nothing but approvals run before. A run that did any work keeps its charge; an unclear one is held. Tests on PostgreSQL PASS locally, including eight at once and races with a first step. The load and restart rehearsals now expect it for every rejected run. Not yet proven in CI; not on any managed database.
   - **Held and refund_due charges are now reported** by the recovery sweep, every time, until someone records that they settled them. It runs only with `STALE_RUN_RECOVERY_ENABLED` on, which is a release condition. Still no screen for it, and no named owner for the alert.
   - **Open.** If an earlier run is rejected after later ones went over the allowance, it is marked `refund_due` for a person, because the allowance isn't saved with a charge. A run approved and then failed before its first step, with no server stop, still keeps its charge.
2. **M3-01/02, launch load.** The draft is approved as the M3 engineering target: 25 active workspaces, 50 people with a burst of 100, 10 runs a minute for an hour, one workspace queuing 200 in a minute, and every pass mark in it, including 1.5 times for a quiet workspace. The latest 1.56 is an improvement, **not a pass**. No launch promise and no deployment approval.
3. **M3-05/08, audit history after a workspace is deleted.** Proposed default, for testing on development only: 90 days, minimal security audit metadata, no prompts, connector payloads or customer documents, restricted access, automatic expiry, and a restore must not bring deleted content back. **Not a production policy** until contractual requirements, scoped legal holds and separate billing-record rules are confirmed.

### M3-07: charged, then killed before the first step. PASS · 2026-12-28

**PASS, 16 of 16 checks, on `f593971e` / `4d4348d6`.** [Run 52401971702](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52401971702), [evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52401971702/artifacts/18095531615). [Full backend 52401971646](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52401971646), all ten parts, PASS on the same commit. Synthetic, one restart on one CI machine.

| At the kill | Afterwards: usage / extra cost |
|---|---|
| Approved and charged, first step not begun | +1 and -1 / +1 and -1. Closed, nothing sent |
| Start cut off, charge saved | +1 and -1 / +1 and -1. Closed, nothing sent |
| Start cut off, charge not saved | none / none. Closed, nothing sent |
| Approved write sent, receipt not saved | One write, one receipt, one of each charge. Held for a person, not sent again |
| 440 busy runs | 440 / 440, one each |

- A later recovery pass repeated nothing. Another workspace could not see or act on the held runs in 50 requests. Down 12 seconds; settled in 5 minutes 10 seconds with a 5-minute limit set for this test.
- An abandoned run is reversed, not resumed: resuming the original run after such a stop is not built. Proven only with `USAGE_ATOMIC_ENABLED` and `STALE_RUN_RECOVERY_ENABLED` on.
- This is before the rejection rule above, so rejected busy runs still kept their charge here. The rehearsal now expects them back.

### M3-05/08: what is left of a deleted workspace · 2026-12-28

- **Implemented; reviewed by a separate AI reviewer started by this session: ACCEPT for development. Not proven in CI yet.** `20261229160000`, for development only. Deleting a workspace keeps each audit entry's action, person, resource and time for 90 days and nothing else. Nobody signed in can read it; the API can read but not change it; it expires daily by itself. An unreleased legal hold refuses the deletion in the database too.
- **Two faults fixed on the way.** People who also belong to another workspace lost their profile when their first one was deleted; now it moves with them. Rows in tables not linked to the workspace stayed behind; they are now cleared, except three that hold only proof of erasure.
- **Restore.** A backup from before the deletion does contain the workspace. `replay_workspace_deletions` carries the deletion out again with its original dates. 14 tests on PostgreSQL PASS locally, including a real dump and restore. A rehearsal on the full schema is added.
- **Needed for release.** The migration goes in before the API that calls it. The list of deletions must be kept outside the database (the API logs each one), and no backup may be kept longer than 90 days.
- **Open before 90 days can be a production policy.** Contractual requirements; holds that cover only part of a workspace; how long billing records stay, which still go with the workspace; revoking connected apps at the provider; files in object storage; logs and error tracking; sign-in accounts, with their address, of people who have no other workspace; the list of connected apps still to be cleaned up after, IDs only, kept until it is delivered.
- **Two things still make a deletion fail with a server error:** marketplace payouts, and a trained model version made by a member who has no other workspace.

[Full backend 52403050788](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52403050788) PASS, all ten parts, on `db4fd9a7`: the directory-removal and unpaid-workspace fixes.

### Speed scorecard: first complete result · 2026-12-28

**Measured, not scored: the limits below still need the founder's approval.** [Run 52401569647](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52401569647) on `15f19a9b` / `5e2e97ff`, [raw timings](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52401569647/artifacts/18095977608). Every attempt answered, none timed out, none left out. The model and app are stand-ins with a fixed pace, on one CI machine: no browser, microphone, speaker, real provider or Voice interruption. An earlier [run 52394549907](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52394549907) on `453fc854` FAILED from faults in the test script; its text and Voice times agree with these.

| Seconds, p50 / p95 | Alone | Beside a busy workspace |
|---|---|---|
| Text, simple: first useful words | 1.43 / 1.47 | 1.85 / 2.63 |
| Text, simple: complete answer | 3.32 / 3.45 | 3.95 / 4.74 |
| Text, from evidence: first useful words | 4.25 / 4.38 | 4.42 / 4.60 |
| Text, from evidence: complete answer | 4.78 / 4.89 | 5.27 / 5.85 |
| Voice, typed transcript to first useful audio (not physical speech) | 1.69 / 1.76 | 1.81 / 1.89 |
| Voice, transcript to last audio | 4.39 / 4.50 | 4.78 / 5.39 |
| Work: plan ready, p50 / slowest | 0.29 / 0.31 | 0.31 / 0.36 |
| Work: approval to first action, p50 / slowest | 0.07 / 0.11 | 0.08 / 0.20 |
| Work: first action to verified result, p50 / slowest | **10.56 / 10.64** | **10.66 / 10.97** |

20 attempts for each text and Voice row, 6 for each work row. The person's fixed 5-second wait before approving is in none of them. Voice said a filler after 0.61 s; it isn't counted.

- **Largest delay: first action to verified result.** The app answered for 0.75 s and the model for 1.02 s of 10.6 s. Two causes were seen in the timeline. The product allowed one call at a time to each connected app, then one a second, so a run waited about 1 to 1.6 s before each later call. And the stand-in refused every embedding request, so the product's own retries were timed; that part is the test's fault, now corrected.
- **Next largest: an answer from evidence.** 3.5 of its 4.25 s is ten model calls, six of them one after another.
- **Existing goals, not claimed as met here.** Voice 500 ms p50 to a meaningful reply: this synthetic path takes 1.69 s, over the goal before any device or provider is added. Plan-only 5 s p50: plan ready in 0.29 s without Voice. Interruption 300 ms p95: not measured here, NOT PASSED.

| Proposed limit, p95 with these stand-ins. NOT APPROVED | Proposal |
|---|---|
| Simple text: first useful / complete | 2.5 s / 5 s |
| Text from evidence: first useful / complete | 5 s / 8 s |
| Plan ready to review | 2 s |
| Approval to first action, no queue | 2 s (already in the approved M3-01 target) |
| First action to verified result, one approved change | 8 s |
| Any of these beside a busy workspace | 1.5 times the same time alone, as approved for reads in M3-01 |

### M3-03/07: rejected runs give their charge back, through a killed server. PASS · 2026-12-28

**PASS, 16 of 16 checks, on `9521a29b` / `403803df`.** [Run 52406547377](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52406547377), [evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52406547377/artifacts/18098235372). This is the first CI proof of the founder's rejection rule. Synthetic, one restart on one CI machine, with `USAGE_ATOMIC_ENABLED` and `STALE_RUN_RECOVERY_ENABLED` on.

- **Rejected runs.** 416 busy runs were charged and 414 of them rejected: 416 charges and 414 reversals in each of the two tables, one each. The 2 still waiting for a decision keep their charge until they are decided.
- **Cut off by the kill.** The approved run that had not begun, and the start whose charge was saved, each have +1 and -1. The start whose charge was not saved has nothing. A later sweep repeated none of it.
- **A write already sent.** One write, one uncertain receipt, one of each charge; held for a person and not sent again.
- Down 20 seconds; everything settled in 5 minutes 16 seconds with a 5-minute limit set for this test. Another workspace could neither see nor act on the interrupted runs.

### M3-05/08: deletion rehearsal, first two tries. NOT PASSED · 2026-12-28

- [Run 52406547508](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52406547508) on `9521a29b` stopped in the test's own set-up, before any check.
- [Run 52408195153](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52408195153) on `8fdbd285` ([evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52408195153/artifacts/18096488872)): the owner's deletion worked, and a member, a stranger and a legal hold were refused. It then stopped because two rows in each audit table still named the workspace. From the source, these look like the partner's own entries for linking and approving that client, which name it by ID. That run didn't save whose rows they were, so this is not proven.
- The test now saves those rows and allows only these two entries, only in the partner's workspace. It also goes on after a miss. Everything after that check, the restore included, is still unproven in CI.
- **Open for the 90-day decision.** A partner's own audit history keeps a deleted client's ID for as long as the partner's workspace exists.

### M3-05/08: deletion rehearsal, third try. 13 of 14, NOT PASSED · 2026-12-28

[Run 52409469924](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52409469924) on `32555d53` / `9ac40c5b`, [evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52409469924/artifacts/18096943639). Synthetic, one small database on one CI machine; not a recovery-time result.

- **FAILED: access ended late.** A former reviewer still got a normal answer in the deleted workspace. The API remembers who is in a workspace for up to 20 seconds and forgot only the owner who deleted it. The data was already gone. Fixed in source, forgetting everybody at once; in review, not yet proven in CI. Other API processes would still wait out the 20 seconds.
- **Passed.** The rows that still named the workspace are the partner's own two entries, checked one by one. None of its names, addresses, Goal or ticket text was left. The record holds who, what and when, no content, and ended on day 90. The other workspace lost nothing.
- **Restore passed.** A backup from before the deletion came back complete, 335 of 335 rows in 282 tables, and did hold the workspace. Carrying the deletion out again removed it, a second time changed nothing, and the original date was kept.

### M3-05/07/02: unpaid workspaces, access after a deletion, and the Freshservice wait · 2026-12-28

**Implemented; each reviewed by a separate AI reviewer started by this session: ACCEPT for development. Not yet proven in CI.** No setting, migration or deployment.

1. **An unpaid, paused or expired workspace starts no run and no AI, on the routes checked:** runs, approvals, resumes, batches, schedules, events, Lite, Voice and phone. It is refused before anything is saved. A rejection is refused too if the step is set to carry on into a write after one. Reading, rejecting, cancelling, paying and leaving stay open. A paid answer is remembered for up to 30 seconds. The reviewer rejected two earlier versions.
   - **Open.** Not checked: embeddings and knowledge sync, reading and transcribing files, training started by an administrator. A chat that starts a plan relies on the page check and the model check. A rejection that carries on only into reading is allowed. `/compensate` stays open on purpose. A run already queued when payment fails can stop at a model step and keep its charge.
   - **Open.** A schedule missed while unpaid is skipped, not saved up; a one-time one is switched off and must be set again.
   - **Founder decision open.** There is no grace period: one failed card stops new work, and a partner's failed card stops all its clients.
2. **Deleting a workspace ends everybody's access at once** in the API process that handled it, and within 20 seconds in any other. This is the fault the deletion rehearsal found.
   - **Open.** Someone who joins during the deletion can keep it for up to 20 seconds in one narrow case. If the database's answer is lost, only the request is logged, not the outcome.
3. **Freshservice calls no longer wait one by one.** Five may go out together, then one a second as before: at most 65 in a minute for each connection, where it was 61. The limit is for each connection, but Freshservice's is for the whole account, reported as 100 a minute on its lowest plan and not confirmed in its own documentation. A before-and-after run follows. Earlier scorecards include the test's own refused requests, so they can't be the "before".

Local tests: 164 database and master QA files. 1299 passed and 10 were skipped; 25 could not start PostgreSQL at first and passed when run apart.

### M3-05: people who leave, and company single sign-on · 2026-12-28

- **Schedules of someone who left: fixed in source; reviewed by a separate AI reviewer started by this session: ACCEPT for development. Not yet proven in CI.** A schedule runs as the person who made it. After they left it was refused every time, so nothing ran, but it asked again at every poll for ever and nobody was told. Now the first refusal turns it off and tells owners and admins once. The same when the person's account was deleted. A new schedule must be made; turning the old one on again is refused while they are gone, and works by hand if they come back.
   - The same now happens when the maker's role no longer lets them run workflows (viewer or a custom role). The same reviewer accepted this part too (Review 20).
   - **Open.** A schedule whose workflow is gone or has no active version still retries for ever and tells nobody. The notice is sent once and never again, and the Schedules page doesn't say why a schedule is off.
- **OPEN, found by reading the source: company single sign-on is unfinished, not only its first login.** Starting it needs someone already signed in, the answer from the company never signs anyone in, and creating the account fails because sign-up has already made the profile. The same happens to someone the directory added first. The founder's brief of 2026-12-29 asks for it to be closed. Next action: build it as its own reviewed change. Each customer sets up their own identity provider, so nobody is signed in until the workspace has proved it owns the email domain. It must not be offered as working until then.

### M3-05/08: deletion and restore rehearsal. PASS, 15 of 15 · 2026-12-28

**On `43c7a7aa` / `fe05f34a`.** [Run 52411961142](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52411961142), [evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52411961142/artifacts/18100515000). Synthetic, one throwaway database.

- The former owner and reviewer are both refused (403) at once: the fault the third try found is closed.
- Nothing of the workspace is left but who did what, which ends after 90 days. No name, address, Goal or ticket text.
- The backup restored: 313 of 313 rows, 282 tables. Applying the deletion to the restored copy leaves none of it, and the other workspace lost nothing.
- **Not proven here:** revoking the connected app at the provider, legal holds placed by a person, and how long real backups are kept. 90 days is still not a production policy.

### M3-05/07/09: billing order, held charges, directory renames · 2026-12-29

**Implemented; reviewed by a separate AI reviewer started by this session (Reviews 21 to 25). CI: [full backend regression 52431427878](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52431427878) **PASS** on `5eea115b` / `73bcc02a`, all ten parts and the MSP stack; the provider sandbox stayed skipped, as recorded in the release order. Migrations `20261230090000` and `20261230100000` are not on any managed database and must be applied before the backend that uses them.**

- **Subscription events out of order.** A change is now saved from what Stripe says at that moment, then checked again after saving, for workspaces and partners. What counts is decided from all of the customer's subscriptions, so a late "active" can't bring back a cancelled plan, a late checkout can't undo an upgrade, and an old plan ending can't cancel a new one. With two paid subscriptions the newer one counts and a platform admin is alerted. If Stripe can't be read, nothing is saved and Stripe sends the event again. Two reviews refused earlier versions; every case they reproduced is now a test. **Open:** a workspace that pays through two different Stripe customers can look cancelled until the older plan's next event.
- **Held and refund-due run charges** are listed for platform admins on the commercial accounts page until one of them records a decision. That moves no money and changes no usage; their note is kept with the decision and isn't shown to the customer (migration `20261230100000`). **Owner:** the founder, for now (decision of 2026-12-29). That names who decides; it authorizes no automatic refund and moves no money. **Open:** telling the owner outside the app.
- **A rename by the directory** now saves whose sign-in the old email was, so turning the person off later still removes them. **Open:** someone who joins under the old address after the rename isn't matched, and an entry corrected from one person's address to another's still removes the first person if the directory has no entry of their own.
- **A payment that belongs to no workspace:** a payer who no longer exists at Stripe is never taken for the workspace's own, and if the alert can't be saved the event fails so that Stripe sends it again. **Open:** if the event's claim can't be released either, the repeat is taken for done and only `stripe_webhook_events` still shows it.
- **Payments and membership.** A payment no longer changes who belongs to a workspace or owns it, and the unused checkout for people without an account is gone. If such a payment still arrives, it changes no workspace and a platform admin is alerted. **Open:** any member can still start or replace the plan of their own workspace, while the billing portal needs the billing permission. A marketplace add-on paid monthly no longer replaces the workspace's plan. **Open:** cancelling such an add-on doesn't yet end access to it.
- The three runs named in the brief of 2026-12-29 (52403050788, 52401971702, 52401569647) all passed and are recorded above. They were not repeated.

### M3-05/06: access ends in every server process; one Freshservice pace per account · 2026-12-29

**Implemented; reviewed by a separate AI reviewer started by this session (Reviews 27 to 31). CI: [full backend regression 52431427878](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52431427878) **PASS** on `5eea115b` / `73bcc02a`, all ten parts and the MSP stack; the provider sandbox stayed skipped, as recorded in the release order.**

- **Access.** Each API process remembers who may enter which workspace for up to 20 seconds. A removal was forgotten at once only by the process that made it. It is now told to the others through Redis (`app/auth/access_news.py`), and a process that hasn't heard from Redis for 2 seconds asks the database each time. Proven with real Redis and two real processes, with a stand-in for the membership lookup; not yet with two whole API servers. **Still up to 20 seconds:** a change made straight in the database, or while Redis answers reads but refuses writes. **Open:** a voice call or reply already running isn't closed by a removal; a frozen Redis can hold a request up to half a second for each person told.
- **Freshservice.** Connections to one Freshservice account now share one allowance, 85 requests a minute, across workspaces (migration `20261230110000`, on no managed database). Before, each connection had its own 65. A held-back check never repeats a write: tested. The account a connection belongs to can now be set only by its managed sign-in. **Open:** the account's real limit is unconfirmed and `Retry-After` is ignored; connections with no saved account keep only their own pace; two or more busy connections can starve a quiet one on the same account.

### M3-11: rollback drill · 2026-12-29

**Written, not yet run in CI.** `scripts/ci/m2/rollback.py`: this build is stopped with one change sent but not recorded and six runs waiting. The previous build and its website take over on the same database and queue, then this build comes back. It checks waiting runs, the sent change, charges, the audit trail, a removed member and teammates' email addresses, and shows that the older build sees none of the waiting runs without the queue step (`return_waiting_runs_to_one_list`).

- **Where a rollback can go:** the older build is `20867a4b`, which has the privacy rule for teammates' emails (`27a86132`). Builds before that rule, which includes what runs in production today, aren't covered by this drill.
- **First run: FAIL, before any rollback.** [52435404367](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52435404367) on `05aa381a`. The drill was at fault, not the product: an approval waits for the app's answer, the drill held that answer back and waited for the approval first, so neither moved. The drill also assumed that a held approval keeps the queue waiting, which it doesn't. Now the approval waits in the background and another run keeps the worker busy while six wait. Nothing about rollback is proved yet.
- **Second run: FAIL.** [52437723448](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52437723448) on `4d427e7d`. The test server had lost the queue's address (see M3-01), so the run meant to keep the worker busy was done inside the request. Fixed; the third run also proves that the older build was stopped in the same situation. Rollback was still unproved.
- **Third run: PASS, all 16 checks.** [52440762699](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52440762699) on `3d99cd16`, [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52440762699/artifacts/18112561896). The queue step moved the six waiting runs once. No change was sent twice, no audit entry was lost (232, then 279), a removed reviewer stayed out, teammates' addresses stayed unreadable, the older website opened, coming forward again repeated nothing, and each run was charged once. **What it doesn't prove:** going back to what production runs today (`557be844`), which is older than the privacy rule for addresses. `20867a4b` is only a proposed fallback; it has never been deployed.
- **Going back to what production runs today isn't supported once this release's database changes are applied.** Read from the code, not run. The deployed website's Team page asks the database for teammates' email addresses with the person's own access. The privacy change (`20261228180000`) closes that column; the page ignores the refusal, shows no names, and then can't change or remove people. Reopening the column is ruled out. The rest is compatible as far as reading shows: no table or column was removed, and the deployed worker reads the one list that `return_waiting_runs_to_one_list` fills. **So a release needs a fallback build made and kept ready beforehand**, `20867a4b` or newer. Before any database change is applied, the deployed build can simply stay.

### M3-04: speed after the first improvement · 2026-12-29

**Before:** [run 52408195193](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52408195193) on `8fdbd285` / `0e737041`, [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52408195193/artifacts/18098179817). **After:** [run 52412003582](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52412003582) on `4b6ee229`, [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52412003582/artifacts/18101590378). Same schedule, same stand-ins, nothing timed out. The largest delay was between the first action and its verified result, where Freshservice calls waited one by one.

| Seconds, p50 alone → beside a busy workspace | Before | After |
|---|---|---|
| First action → verified result (n=6) | 6.78 → 7.00 | **2.77 → 2.98** |
| All machine time for approved work (n=6) | 7.39 → 7.79 | **3.42 → 3.79** |
| Approval → first action (n=6) | 0.07 → 0.08 | 0.08 → 0.07 |
| Simple text, first useful | 1.41 → 1.47 | 1.42 → 1.48 |
| Text with evidence, first useful | 2.99 → 3.12 | 3.00 → 3.12 |
| Synthetic Voice, first useful audio | 1.66 → 1.78 | 1.68 → 1.80 |

- **Not better:** Voice beside a busy workspace got worse at p95 (1.81 → 2.15 s) and one approved action began after 0.45 s (0.09 before). The cause isn't proven.
- **Measured, not scored.** The proposed limits still need the founder's approval. Stand-ins prove nothing about real providers, devices or playback. The 300 ms audible interruption stays NOT PASSED.
- **Next:** model time is now most of a reply (1.7 of 2.0 s for simple text over five calls, 3.0 of 3.5 s with evidence over eight).

### M3-01: launch-load trials. NOT PASSED · 2026-12-29

The founder's target of 2026-12-28, at 3 minutes instead of an hour.

| Trial | Commit | Result |
|---|---|---|
| 1 | — | Set-up failure in the runner (package index) |
| [2](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52409842726) | `ec353b18` | FAIL. Quiet workspace 2.64× slower beside the burst; 200 errors made by the test itself |
| [3](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52412376926) | `f8c0bdf7` | Set-up failure in the test's data |
| [4](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52413697964), [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52413697964/artifacts/18101345334) | `833161d6` | **FAIL on one of eleven checks.** Quiet workspace 4.02× slower (p95 48 → 193 ms, p99 54 → 523 ms). The limit is 1.5× |
| [5](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52420012702), [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52420012702/artifacts/18103406094) | `6bf03282` | **FAIL.** Quiet workspace 9.67× slower. This runner was slower throughout: its reads were 25% slower with nothing else running |
| [6](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52422328549), [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52422328549/artifacts/18103693427) | `a852ce01` | **FAIL on the same check only.** Quiet workspace 2.14× slower (p95 49 → 105 ms); the other ten passed |
| [7](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52424643539), [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52424643539/artifacts/18105885571) | `1525abdb` | **FAIL on the same check only.** Quiet workspace 2.19× slower (p95 47 → 103 ms), with the profiler running |
| [8](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52431427861), [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52431427861/artifacts/18107938322) | `5eea115b` | **FAIL on the same check only, narrowly.** Quiet workspace 1.51× slower (p95 45 → 68 ms, p99 48 → 94 ms); the other ten passed. The limit stays 1.5× |
| [9](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52435404364), [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52435404364/artifacts/18109483793) | `05aa381a` | **FAIL on the same check only.** Quiet workspace 1.79× slower (p95 47 → 84 ms, p99 53 → 119 ms); the other ten passed |
| [10](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52440762712), [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52440762712/artifacts/18110599604) | `3d99cd16` | **FAIL on the same check only (11 of 12 passed). The first with a real queue.** Quiet workspace 1.80× slower (p95 55 → 99 ms, p99 61 → 124 ms, 960 reads each) |
| [11](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52444871942), [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52444871942/artifacts/18114610359) | `bc615513` | **FAIL on the same check only.** Quiet workspace 1.70× slower (p95 44 → 75 ms, p99 51 → 100 ms, 960 reads each) |
| [12](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52447272035), [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52447272035/artifacts/18114172981) | `06a789e3` | **FAIL as a trial, though the speed check passed.** Quiet workspace 1.40× slower (p95 43 → 60 ms, p99 45 → 82 ms, 960 reads each). The new check that stops the worker by force broke on a division by zero in the test itself, so the script didn't wait for those 40 runs and three checks that count them failed |

- **Trial 12's 1.40× is not a fix.** Between trials 11 and 12 nothing changed in how pages are read, and they gave 1.70× and 1.40×. The same code differs by about 0.3 from one runner to the next, so a single 3-minute trial can't show that a change helped. **Next:** trial 13 runs the old and the new `backend/app` (API and worker) three times each, with the same script, clock, Redis and settings.
- **Queue waits, measured:** the 95th percentile fell from 4.0 s (trial 10) to 0.12 s in steady work and in the burst (15 and 20 runs of other workspaces), after the change to the idle worker.
- **What trial 12 shows about the wait:** the database asked from outside was no slower in the burst (middle 2.2 → 1.9 ms), and no connection was short. The added time is the API's own Python taking up answers later while it works for others. A chat makes up to 199 database calls, 39% of them exact repeats; all other work makes one and a half times as many as the chats.
- **Largest single cost, from trial 10's profile:** database calls take about a third of the API's processor time, and about 15% of all of it is the HTTP library's work around our own connection: reading each address twice, copying headers, wrapping answers. **Changed, not yet measured in CI:** `app/core/db_request.py` sends the same request without that work. Old and new in turn on one machine, three times each: 272 to 345 µs a call before, 145 to 170 after. Tests compare both ways byte for byte (Review 37, by a separate AI reviewer started by this session: accepted; its two small findings, over-long addresses and one ending in a bare `?`, are fixed with tests). **Limit:** while Sentry is on, calls still go the old way so that its reports stay complete; a server with Sentry gains nothing from this.

- **Trial 11, where a page read's time goes** (mean of 960, alone → beside the burst, ms). All 20.1 → 29.7. Waiting for database answers 11.3 → 16.3, main loop 2.2 → 4.1, waiting for a thread 0.3 → 1.3, getting back to the loop 0.1 → 1.0, computing 7.6 → 8.5, waiting for a connection 0. In the slowest tenth the waiting for answers is 20 of the 35 ms added. A Goal page makes 24 database calls, Approvals 15, Runs 3, Goals 1.
- **What makes the answers slower:** the database asked from outside went from 1.55 to 1.76 ms (p95 2.0 to 2.8). The rest is Python taking up each answer later while it works for others. Machine and connection pool were not short. Chats are the largest other traffic: 126 to 195 database calls each. **Next:** trial 12 lists the calls of each chat and which are exact repeats, to remove work rather than to speed up the reading of it.
- **Long waits in the queue, explained and fixed; trial 12 measures it:** after five seconds of listening to an empty queue the worker slept five more. It now listens again at once, and still rests when it couldn't listen (Review 36, by a separate AI reviewer started by this session: accepted). The agent-job worker rests the same way; there the rest also limits how often it asks the database, so it stays until measured.
- **P27-08, added to every trial:** after the burst the queue's own process is stopped by force just after it took a run, with 39 more waiting. All 40 must finish, charged once, and those that only waited done once. These runs change nothing outside; a stop during a change is the restart test's.

- **Trial 10, what passed:** all 237 queued runs were done by the queue worker, 273 of 273 runs finished, no errors in 300 and 1,560 requests, changes match receipts, each run charged once, no workspace saw another. Approval to first step p95 95 ms, approval to result p95 0.69 s. Waiting in the queue: middle 0.08 s and p95 4.0 s in steady work, 0.14 s and 4.2 s in the burst.
- **M3A, next:** the trial now times each part of every page read (waiting for a thread, for the main loop, for a database connection, for the database's answer, and computing), and watches the database and the machine from outside the server. The slowest part decides the fix.

- **Correction, 2026-12-29: trials 1 to 9 never used the queue.** The test server imports a voice helper that removes the queue's address, and only some settings were put back. With no queue, the product does a "queued" run inside the web request that asked for it. So these trials prove nothing about waiting in the queue, taking turns between workspaces or picking up lost work, and the check "no queued run waited for two from one other workspace" passed without testing anything. What they show about page speed, errors, charges, receipts and separation is of runs done inside requests. Found by reading trial 9's profile and the second rollback run. Now the address is kept, the server must be seen reading the queue before a trial starts, and every queued run must be shown to have been done by the queue worker. The turn-taking tests on real Redis are separate and stand. No restart, crash-billing or deletion run asked for a queue.
- **Trial 10 changes two things at once:** a working queue, and queued runs done in a process of their own (`WORKFLOW_WORKER_PROCESS_ISOLATION_ENABLED`, off by default and off in production). A difference from trial 9 can't be credited to either one alone, and a pass would hold only with both this and `WORKFLOW_QUEUE_FAIL_CLOSED` on.

- **Passed in trial 4:** the schedule was kept (all 2,785 requests sent and answered); no errors; 273 of 273 runs finished; 36 changes with 36 receipts; every run charged once; no workspace saw another; reads within 0.5 / 1.5 s; approval to first step p95 0.09 s.
- **Cause, measured:** the server's one main loop was frozen for 9.4 s in the two-minute burst. 5.6 s of that was saving memories after a chat reply, which waits for an outside call; most of the rest was audit writes during chats.
- **Changed and measured:** those calls now run in the existing I/O threads, and the half million objects loaded at startup are kept out of Python's own memory cleanup. In the burst the loop was held for 9.4 s in trial 4, 3.7 s in trial 5 and 0.04 s in trial 6. The end of the long pauses is consistent with the cleanup having caused them; no trial named it. Audit rows are kept even if the chat is cancelled while they wait. **Watch:** a slow embedding provider now shares those 32 threads with context reads, and the database doesn't itself stop two current memories under one key; today only add-only memories are saved here. The full hour waits for a pass at 1.5×.
- **What trial 7's burst spent the processor on:** the API used 0.58 of the one core Python can use. About half of its time was inside the HTTP library that carries database calls; a chat makes 126 to 195 of them. **Changed; trial 8 measured it (0.58 → 0.42 cores, 2.19× → 1.51×):** a small connection of our own (`app/core/db_transport.py`) with the same timeouts, limits and certificate checks. Old and new run in turn on one machine, three times each: a call costs 264 to 337 µs instead of 559 to 587, and a quiet caller beside constant work waits 29 to 34 ms at p95 instead of 61 to 69. The first version was rejected in review because an answer nobody asked for could reach the next caller; a kept connection is now checked before every use, with a test.
- **What trial 8's burst still spent on overhead:** every audit record started a thread and read the workspace's settings to learn there was no audit export, and every database answer was searched for cookies. **Changed, not yet measured in CI:** "no export" is remembered for up to 10 seconds and forgotten in every server process when the workspace's settings are saved, and the shared database client keeps no cookies (Review 32, by a separate AI reviewer started by this session: accepted). **Limit:** if the news between servers is late or the change is made straight in the database, records of the first 10 seconds after turning an export on may not reach the customer's system; the workspace's own audit trail has them all. Old and new run in turn on one machine, twice each: a call costs 237 to 260 µs instead of 280 to 325, and a quiet caller beside constant work waits 16 to 18 ms at p95 instead of 23 to 24. One narrow pass at 3 minutes only allows the full hour to start; it isn't the result.

### CI on `43c7a7aa` · 2026-12-29

[Full backend regression 52411961178](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52411961178): **PASS**, all ten parts and the MSP stack. The provider sandbox stayed skipped, as recorded in the release order. It doesn't cover the changes above.

### CI on `05aa381a` · 2026-12-29

[Full backend regression 52435404457](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52435404457): **PASS**, all ten parts and the MSP stack; provider sandbox skipped as before. [Static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52435404270) and [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52435404256): **PASS**. Load trial 9 failed; see M3-01.

### CI on `bc615513` · 2026-12-29

[Full backend regression 52444872026](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52444872026): **FAIL**, one test of 24,034, on a list that names pieces of code the audit expects. It still expected the phrase list removed under ECO-011. The entry now names what replaced it. [Static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52444871924), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52444871953), [accessibility](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52444871983), [proposal identity](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52444872031) and [provenance](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52444871936): **PASS**.

### CI on `4d427e7d` · 2026-12-29

[Full backend regression 52437723623](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52437723623), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52437723581), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52437723396) and [web regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52437723408): **PASS**. This covers the alerts and payment-event work below. The rollback drill failed; see M3-11.

### M3-01 / P27-08: queued runs in a process of their own · 2026-12-29

**Implemented, off by default; reviewed by a separate AI reviewer started by this session (Review 35: rejected twice, then accepted). CI: [full backend regression 52440762730](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52440762730), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52440762849) and [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52440762629) **PASS** on `3d99cd16`.**

- **What was wrong before it could be used:** a worker that started while the queue server was down never took work; a lost answer from the queue server could give one run to two workers, also during recovery; the worker could outlive the API. Each has a fix and a test, with real Redis and real processes killed.
- **Limits.** Events that only the API process hears (live notifications, outcome streams) don't come from the separate worker; no page was found that needs them. Its own metrics aren't collected. A run longer than 10 seconds at shutdown is interrupted and recovered as after a crash. Each API server gets a second Python process. While the queue server is down, a request may wait up to a second about every five. A run whose job was never stored stays charged and shown as running until recovery closes it.


### M3-05: signing in with the company, from the first time · 2026-12-29

**Implemented, web and backend; reviewed by a separate AI reviewer started by this session (accepted on the fourth review). CI is still to come. No real provider and no hosted sign-in service has been tried.**

- **How it works.** An owner proves the workspace's email domain with a DNS record and connects the provider (SAML or OpenID Connect). Anyone at that domain can then start from "Sign in with your company" on the login page, also the first time. The workspace they join is the one they open first, and the company directory's entry for them, if there is one, becomes theirs.
- **Who.** Only an owner chooses the provider and the domains, where the workspace has one. An admin can turn it off. Nobody becomes an owner or admin this way. Someone removed comes back only by invitation, also when they were removed while signing in.
- **Accounts that existed before.** If nobody ever proved the address, the old password and sessions end. If the sign-in service doesn't check addresses at sign-up, or won't say, such an account can't join.
- **Tested** on real PostgreSQL and PostgREST with a stand-in provider: signed, unsigned, replayed, misaddressed and foreign answers, another browser, two workspaces, a broken-off try.
- **Migration** `20261230140000_company_sign_in.sql`, on no managed database. Apply it after `20261230090000` and before the backend.
- **Check at release:** that the hosted sign-in service sends a confirmation at sign-up.
- **Limits.** People are matched by address, so a renamed address makes a second account. An access token already issued lasts up to an hour. A person isn't told that an old password was replaced. A domain that changes hands stays proved for up to 30 days, or until its new owner proves it. "Require two factor" isn't enforced for any way of signing in.

### M3-05: two servers, and what the logs hold · 2026-12-29

**PASS, all nine checks: [52444872065](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52444872065) on `bc615513`, [artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52444872065/artifacts/18111834138).** In ten rounds the other server let nobody in after a removal. Neither log (6,289 and 7,450 lines) held a person's words, address, session or password. `scripts/ci/m2/servers.py` runs two API servers on one database. People are removed through one and must be refused by the other at once, also after the messenger between them (Redis) went away and came back. A removal that no server is told about first shows that memory is really used.

- **P27-06, fixed:** the logs held the first words of what people said in Voice, what they searched the web for, an email address, document titles and web addresses. Now they hold only a length, or a web address's host. `backend/tests/lint/test_logs_hold_no_private_text.py` reads every logging call in the app and fails on a new one. It can't see text inside an error's own words. The two-server run also searches both logs for a person's own words, address, session and password.

### ECO-011, DEC-001, DEC-018: wording no longer picks the path · 2026-12-29

A list of phrases ("refund policy", "post a slack message", "plan before tools" and others) sent a message to the older path when the turn was marked as an action. It is gone. The model's own decision is used, and the reason is a fixed name saved with the turn's audit record. The one question still recognised from the message is whether an app is connected, because the connection records answer it. **Still open for closure:** the live share of requests on each path, and rollback.

### ECO-012, DEC-003: a turn handed over is saved as handed over · 2026-12-29

**Defect found and fixed.** When the reply only promised to check ("I'll look into it") and the person had asked for exactly that, the turn was saved as completed and then handed to the older path. The record is now written once it is known who answers. Such a turn is saved as handed over, with its own reason, `promised_read`.

`backend/tests/db/test_live_handoff_audit_pg.py` takes every known reason through a whole typed turn and reads the audit row back from PostgreSQL. Each turn leaves one row that says who answered, and the older path answers. An answered turn, a reworded one, a read that runs at once and a stopped one are the controls. **Not covered:** reads and changes the chat compiles before the live path is asked; they leave no hand-off record, so counts of hand-offs miss them. The model's decision is given in the test. `defer_connector_tool_proposal` can't happen today, so it is forced. **Still open for closure:** a live stop and hand-off check, and rollback.

### M3-09: alerts that reach a person · 2026-12-29

- **Owner.** The founder is the interim owner of held charges and refunds. That names who decides. It moves no money and authorizes no automatic refund.
- **Built.** Every five minutes one server mails the owner about: open billing alerts, runs charged but held or due back, runs waiting over 15 minutes, runs given up after repeated failures, and anything it couldn't check. A problem is told once, and again a day later while it stays open (a slow queue hourly, given-up runs once). An alert that comes back after being closed is told at once.
- **Closing.** The billing page shows open alerts. A platform admin closes one by writing what they found; every closing is kept on the alert. An alert closes by itself once the system can see it was put right.
- **Reviewed** by a separate AI reviewer started by this session: rejected twice (a silent queue server stopped all mail; closing history could be overwritten), then accepted. **Tested** on real PostgreSQL and PostgREST with a stand-in mail server; CI passed on `4d427e7d` and `3d99cd16`. The stand-in proves what is sent, not that it reaches an inbox.
- **Nobody is mailed until `OPERATOR_ALERT_EMAIL` and mail sending are set at release.**
- **Limits.** A database outage can't be mailed from here; that needs a monitor outside. If one of several addresses accepts the mail, it counts as told. A mail server that drops before confirming can cause a second copy. At most 50 problems are named in one mail. Closing a partner-transfer alert ends its reminders. Deleting a workspace deletes its alerts and their closings.

### M3-07: payment events and partner transfers happen once · 2026-12-29

- **Payment events.** Each Stripe event is claimed by one server and marked done only after its work is saved, so an interrupted one can be finished when Stripe sends it again.
- **Partner transfers.** One transfer per purchase, found again by the purchase itself. An unclear answer goes to a person instead of being sent again. A bank payment gives access once it has been paid.
- **Reviewed** by the same kind of reviewer: rejected twice, then accepted. No real money and no call to Stripe.
- **Limits.** An interrupted event waits at least ten minutes and for Stripe's next try. Older transfers left pending need a person, and there is no page yet to settle one. **Before release:** the Stripe endpoint must also send `checkout.session.async_payment_succeeded` and `checkout.session.async_payment_failed`.
- **Migrations** `20261230120000` and `20261230130000` must be applied before the backend that uses them. Not applied to any managed database.

### The 43 findings against evidence we have · 2026-12-29

Matched at `05aa381a` by a separate read-only AI agent of this session. **None can close before a release**, because every one asks for release evidence. The register itself is unchanged, and M1 and M2 were not used as proof of closure.

| State | Count |
|---|---|
| Everything it asks for before a release has evidence, on synthetic data | 13: ECO-001, 005, 010, 013, 015; P27-02, 03, 04, 05; DEC-004, 005, 006, 012 |
| No engineering left; what remains needs a deployment, a device or a real provider | 7: ECO-004, 008, 009; DEC-010, 013, 014, 017 |
| A real gap or an open decision | 23, in the 15 pieces of work below |

| Priority | Findings | What is missing |
|---|---|---|
| P0 | P27-01 | **Drill passed** ([52440762699](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52440762699), 16 checks), to the proposed fallback `20867a4b` only, not to the build in production |
| P0 | ECO-011, DEC-001, DEC-018 | **Done 2026-12-29**, see above; full regression passes on `8df29d46`. Closes only with the release checks |
| P0 | ECO-012, DEC-003 | **Done 2026-12-29**, see above; full regression passes on `8df29d46`. Closes only with the release checks |
| P0 | P27-06 | **Done 2026-12-29:** logs fixed, and the logs of two real servers searched, see above |
| P0 | ECO-002, ECO-003 | Times per routing and context step, from the timers that exist |
| P0 | P27-08 | **Done:** the worker was killed in a load run and its work taken up again, in 19 runs of trials 13 to 16 ([52459324746](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52459324746), [52462460058](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52462460058)) |
| P0 | DEC-015, DEC-016 | The browser's Voice connection against the real test API |
| P0 | P27-07 | First useful audio is 1.68 s p50 with stand-ins; the goal is 500 ms |
| P0 | DEC-002 | A decision to keep or retire the older tool engine, which is in use |
| P1 | ECO-014, DEC-007, DEC-019 | A fresh list of readers of the two run tables, and a comparison |
| P1 | DEC-008 | The same for the two audit stores |
| P1 | DEC-011 | A complete list of memory stores |
| P1 | ECO-006, DEC-020 | Callers beyond the 22 fixed targets |
| P1 | ECO-007 | A current list of the workflow files; CH-68 is the owner's decision |
| P1 | DEC-009 | A privacy decision on message IDs, then a real readback |

### M3A: who owns each stage of a request, and where its time goes · 2026-12-29

One API process answers requests; queued runs go to a separate worker process (`WORKFLOW_WORKER_PROCESS_ISOLATION_ENABLED`). Times are from synthetic runs on CI with stand-ins for the model, speech and apps, on the builds named in M3-01 and M3-04. They say nothing about real providers.

| Stage | Owner and code | What is authoritative | Depends on | Working or waiting |
|---|---|---|---|---|
| Typed input | Front: `apps/web/lib/fetcher.ts`, `app/api/*` | The signed-in session and chosen workspace | Vercel, API | Browser time isn't measured |
| Spoken input and playback | Voice: `services/pipecat_voice` | The committed transcript, never an interim one | Speech services | Simple first useful audio 1.68 s p50, mostly the model. Playback and the 300 ms interruption aren't proven |
| Who may do this | Core: `auth/dependencies.py`, `auth/access_news.py` | `organization_members` | Database, Redis | Remembered 20 s, forgotten in every process when changed |
| Routing, evidence, plan | Nexus: `operators/agent_intelligence.py` | Saved Goal and its revision | Model, connectors, database | Simple text: 1.7 of 2.0 s is the model, five calls. With evidence: 3.0 of 3.5 s, eight calls. Up to 199 database calls a chat |
| Approval | Core: `routers/workflows.py`, `workflows/repository.py` | `approvals` and the frozen revision | A person | Human time kept apart. Approval → first step 95 ms p95 |
| Queue | Core: `workers/workflow_queue.py` | Redis lists, one per workspace, taken in turns | Redis | Waiting 0.12 s p95 (4.0 s before) |
| Doing a run | Core: `workers/workflow_worker_process.py` | `workflow_runs`, `workflow_steps`; one owner per run | Database, connectors | Beside the API, not in it |
| Connector action | Integration: `services/tool_registry.py`, write receipts | The receipt, one per approved change | The app, its rate limit | First action → verified result 2.77 s p50, 6.78 before |
| Verification | Core: outcome checks, `services/stale_run_recovery.py` | The app's own record, read back | The app | A late answer is held or read again, never sent again |
| Telling people | Core: `services/notification_emitter.py`, `notification_live_bus.py` | `notifications` | Database, Redis | See the next entry |
| Reading pages | Core: progress and list routes | Database | Database, API processor | 20.1 ms mean alone, 29.7 beside a burst: more than half is waiting for database answers |

**Dominant delays:** the model for replies; the API's one processor core for pages beside a busy workspace.

### M3A: one notification, the same on every device · 2026-12-29

**Implemented on the existing path. OPEN: no CI yet, and not everything the plan asks for.** `emit_notification` stays the only place that decides; the `notifications` table stays the only record.

- **What was wrong.** News travelled only inside one server process, so a run finished by the separate worker never reached an open page. The website didn't listen anyway; it asked once a minute. Reading or dismissing on one device wasn't told to the others. The table refused three kinds of notice, so nobody was told that a run was cancelled, needs a look, or **isn't confirmed yet**, nor the person a decision was handed to. Someone removed while their run was going would still get its result by email or Slack. The same proactive signal was saved again on every chat.
- **Now.** A saved, read, dismissed or deleted notification is told to the person's open devices through any server process. The message holds only which record changed; each device reads the record where access is checked. Email and Slack go only to people who still belong. An unconfirmed result says so and is never called completed. A signal is saved once a day per person. What ended over a day ago goes to the history under its own date and announces nothing. Slack is never used for an event nobody switched it on for.
- **Tests** (reviewed three times by a separate AI reviewer started by this session; six defects it found are fixed)**:** real Redis and a second process, a real server stopped with a bell open, and 12,000 bells beside one access removal. The two-server journey now also runs a queued run on the separate worker with two devices, a teammate, a removed member and a stranger; **not yet run in CI.**
- **Still open:** a signal shown end to end in the two-server journey; operators' alerts still go by mail only; approval notices have no stable identity of their own, so a repeated request could show twice; spoken notices (M3C). Push, real devices and in-car are not claimed.

**Proved by a real run, 2026-12-29:** [two servers 52452711970](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52452711970) on `1f327ee5`, tree `7810c97f`: **PASS, 17 checks.** A queued run done by the separate worker reached two devices on two servers once each; a teammate, a stranger and a removed member got nothing; reading and dismissing on one showed on the other; a device that was cut off missed nothing and got nothing twice. The devices are simulated, so this says nothing about push, a phone or a car.

### M3A load, trial 13: six runs side by side · 2026-12-29 · STILL OVER THE LIMIT

[Run 52450774581](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52450774581), commit `8df29d46`, tree `e1c7faf5`. Same script, clock, fixtures, Redis, queue fail-closed and separate worker in all six; only `backend/app` differs (before: `06a789e3`). 960 quiet reads per condition, three minutes each.

| Run | Alone p95 / p99 | Beside the busy one p95 / p99 | Ratio (limit 1.50) | API cores in the burst |
|---|---|---|---|---|
| Before 1 | 55 / 63 ms | 100 / 154 ms | 1.82 | 0.52 |
| Before 2 | 43 / 45 ms | 66 / 93 ms | 1.53 | 0.39 |
| Before 3 | 52 / 59 ms | 105 / 164 ms | 2.02 | 0.53 |
| After 1 | 48 / 54 ms | 84 / 116 ms | 1.75 | 0.43 |
| After 2 | 41 / 46 ms | 63 / 103 ms | 1.54 | 0.35 |
| After 3 | 40 / 41 ms | 55 / 78 ms | 1.38 | 0.33 |

Mean 1.79 before, 1.56 after. The idle side got quicker too (50 to 43 ms), so the ratio wasn't bought there. **Every other mark passed in all six**, including every queued run done by the separate worker and work going on after that worker was killed inside a run. One of the three "after" runs is within the limit; that isn't a pass.

**What is left is the wait for the one Python process.** Asked from outside the API, the database answers as quickly in the burst (2.5 ms median both times). Inside the API the same reads wait 1.7 times as long, because the answer is there and the thread has to wait for the interpreter that chats are using. Ruled out here: a shorter thread switch interval (no difference, 0.5 to 5 ms), and reading a chat's repeated settings once (about 17 of 178 calls are safe to share, some 4% of the processor).

**Next, trial 14:** the same commit with one and with two API processes. `GRAVITRE_BACKGROUND_JOBS=off` keeps every background job and the queue's worker out of the second, so nothing scheduled runs twice. It is off nowhere by default, and nothing is deployed. If two processes help, what one process still keeps only in its own memory has to be shared before that can be a release setting.

### CI on `06a789e3` and `8df29d46` · 2026-12-29

[Full backend regression 52447272068](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52447272068) on `06a789e3`: **PASS**; provider sandbox skipped as before. On `8df29d46`: [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52450774583) and [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52450774614) **PASS**.

[Voice to Web journeys 52450774759](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52450774759) on `8df29d46`: **FAIL, 10 of 12.** The test was at fault: since `bc615513` the login page also has "Sign in with your company", so the test's search for "Sign in" found two buttons and no browser got in. It now asks for the exact name, and a change to the login page runs these journeys. **The journeys are unproved on this build until the rerun passes.** The M2 certification stays on `0d95fd0a`.

### M3A, M3B and M3C added to the Master Plan

The founder's directions of 2026-12-29 (`56737d91` to `5190efd7`) are **OPEN / NOT PASSED**. The speed work and load trials above count toward M3A only on their own commits. M3B and M3C build on M3A, and none of them has been scored. The platform-wide audit added in `34723308` (coverage, function and usability, with two passes on one build) is **OPEN, not started**; it will reuse the Playwright suite and the 12 M2 journeys, starting with one Goal journey and one Intelligence journey on the pinned M3A build.

### M3A load, trial 14: a second API process doesn't help · 2026-12-29 · STILL OVER THE LIMIT

[Run 52454349871](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52454349871), commit `7056ca36`, tree `ea33b3a1`. One commit; only the number of API processes differs. Same script, clock, fixtures, Redis, queue fail-closed and separate worker; 960 quiet reads per condition, three minutes each.

| Run | Alone p95 / p99 | Beside the busy one p95 / p99 | Ratio (limit 1.50) | API cores in the burst |
|---|---|---|---|---|
| One process, 1 | 39 / 41 ms | 54 / 77 ms | 1.38 | 0.32 |
| One process, 2 | 51 / 57 ms | 99 / 150 ms | **1.94** | 0.44 |
| One process, 3 | 46 / 50 ms | 63 / 83 ms | 1.37 | 0.34 |
| Two processes, 1 | 50 / 54 ms | 80 / 111 ms | **1.60** | 0.50 |
| Two processes, 2 | not run: setup met the product's own pace limit for one service desk (429) | | | |
| Two processes, 3 | 46 / 52 ms | 71 / 95 ms | **1.54** | 0.45 |

Mean 1.56 with one, 1.57 with two. Every other mark passed in the five that ran. **So a second process isn't a speed fix, and trial 13's explanation (waiting for the one Python process) was at most part of it.** In this trial a quiet workspace happened to stay on one server; requests now go to either by chance.

**Where a quiet read waits**, mean of the slowest page (a Goal's progress), alone → beside the burst, in the worst one-process run and the best:

| Part | Worst (1.94) | Best (1.38) |
|---|---|---|
| Waiting for database answers, 24 calls one after another | 30.9 → 48.1 ms | 23.8 → 29.1 ms |
| Processor work in the thread | 11.5 → 14.0 ms | 9.7 → 10.3 ms |
| On the event loop | 3.9 → 9.1 ms | 2.9 → 3.8 ms |
| Waiting for a thread, and back | 0.5 → 4.4 ms | 0.5 → 1.7 ms |
| Waiting for a free connection | 0.1 → 0.1 ms | 0.1 → 0.1 ms |
| **All** | **46.1 → 75.5 ms** | **36.4 → 44.6 ms** |

The machine used at most 2.1 of its 4 cores, and a single question asked from outside the API took 2.6 → 2.8 ms. So the largest part is a small delay on each database call, paid 24 times in a row. The same page asked for its goal and plan four times and for its environment five times.

**Next, trial 15:** within one Goal page read, the same question is asked once (`core/asked_once.py`); its three later looks, which notice a goal, plan or workspace that changed meanwhile, still ask anew. The reviewer found two of the three missing before anything was pushed; tests now change each one in the middle of a read. Matched before and after, three times each.

### M3A load, trial 15: a Goal page asks each question once · 2026-12-29 · STILL OVER THE LIMIT

[Run 52459324746](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52459324746), commit `5c91bdda`, tree `f3605183`; "before" is the app of `e55d3f35`. One API process, Redis, queue fail-closed, separate worker; 960 quiet reads per condition, three minutes each.

| Run | Alone p95 / p99 | Beside the busy one p95 / p99 | Ratio (limit 1.50) |
|---|---|---|---|
| Before 1 | 42 / 45 ms | 83 / 589 ms | **1.98** |
| Before 2 | 38 / 40 ms | 53 / 75 ms | 1.39 |
| Before 3 | 39 / 42 ms | 65 / 96 ms | **1.67** |
| After 1 | 34 / 37 ms | 47 / 63 ms | 1.38 |
| After 2 | 48 / 52 ms | 93 / 124 ms | **1.94** |
| After 3 | 32 / 36 ms | 54 / 125 ms | **1.69** |

**One of three passed on each side; mean 1.68 before, 1.67 after. So the 60-minute run was not started.** The other 12 marks passed in all six runs, including that the worker did every queued job. The change did what it was meant to: a Goal page makes 18 database calls instead of 24, and takes about 31 ms instead of 37 alone. The ratio didn't move, because both conditions got faster.

**What the slow reads have in common.** The middle read barely changes in the burst; only the slow tail does.
- Of the slowest 15% of Goal reads, 66 to 74% overlap the first 0.4 s of somebody's chat, against about 26% of ordinary ones. A Goal read in a chat's first 0.1 s has a median of 47 to 53 ms, against 32 to 34 ms later (after 1 and 3).
- The database itself isn't slower then: one question asked from outside the API stays at about 2 ms.
- The API's event loop was also held now and then: 22 times in before 1 (1.7 s in all, 0.34 s the longest), 1 to 7 times in the after runs. Most of that time is a database call made directly on the loop; the rest is mostly Python's full memory cleanup. The recorder hid who made the call; it now names them.

**Next, trial 16:** two runs to find a cause, not to score: what a chat does in its first moments, and who holds the loop.

### M3A: safe with two API processes · 2026-12-29 · engineering only, not a release setting

Fixed before anyone relies on a second process, each reviewed by a separate AI reviewer started by this session:

- **Approve and reject at the same moment.** Each now claims the run in the database first; the one that loses is told the run was already decided. A rejection whose server stopped halfway is finished by the recovery sweep, with an audit entry even when who rejected it was never saved.
- **The queue's record** says "approved" only once the run is approved, for every kind of run. If a server stops between the two, the sweep corrects the record, approved or rejected.
- **Connection sign-ins and canvas edits** started on one process can be finished on the other (Redis; canvas proposals are kept two hours).
- **A process that lost Redis** finds it again within about five seconds; before, it could stay without it until restarted.
- **A process with background jobs off** refuses to start without Redis or without `USAGE_ATOMIC_ENABLED`, and the queue then fails closed. Only that process is checked: set `USAGE_ATOMIC_ENABLED` on both.

**Limits:** a voice call that reconnects to the other process may lose a paused write, though an approved one still finishes; deciding while the other process is still setting a run up gives a short wrong "already decided"; if the process with the jobs stops, queued work and recovery wait for it; file ingestion readiness is per process; a source disconnected while Redis is down is known only to that process until it returns.

### CI on `8df29d46` to `7056ca36` · 2026-12-29

- Full backend regression **PASS** on `8df29d46` ([52450774659](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52450774659)) and on `1f327ee5` with the notification change ([52452712087](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52452712087)); provider sandbox skipped as before.
- Static and startup **PASS** on `1f327ee5` ([static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52452711981), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52452711956)) and `7056ca36` ([52454350063](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52454350063), [52454349895](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52454349895)). Accessibility **PASS** on `1f327ee5` ([52452711963](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52452711963)).
- [Voice to Web journeys 52452882390](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52452882390) on `bb90ed52`: **FAIL, 9 of 12.** Denial and reconnect waited for the page to go silent, which it no longer does now that it listens for notifications. Revoked expected Chat to repeat an old "waiting for approval" after the approval; Chat now says "approved", which is right. All three checks are corrected and the Chat check is stricter. **Unproved until the rerun passes.**

- `7056ca36`: full backend regression **PASS** ([52454349851](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52454349851)).
- `5c91bdda`: static ([52459324722](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52459324722)), startup ([52459324608](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52459324608)) and the restart drill ([52459324628](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52459324628)) **PASS**. Full backend ([52459324743](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52459324743)) and Voice to Web, 12 of 12 ([52459324633](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52459324633)): **PASS**. The three corrected journey checks are proved by that run.

**Notification limits:** a person in more than 100 workspaces gets notices only for the first 100; if membership can't be read, that email or Slack message isn't sent later; a removed person's open page still learns record IDs and event types, not content, until its connection ends; the same signal on one day is shown once, and twice across UTC midnight.

### M3A load, trial 16: what a slow Goal read waits for · 2026-12-29 · diagnostic, not a score

[52462460058](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52462460058) on `ea313f4f`, two runs with a recorder on.

| Run | Alone p50 / p95 / p99 | Beside the busy one | Ratio (limit 1.50) | Reads |
|---|---|---|---|---|
| Look 1 | 24 / 34 / 36 ms | 23 / 47 / 63 ms | 1.38 | 960 + 960 |
| Look 2 | 29 / 43 / 49 ms | 35 / 90 / 114 ms | **2.09** | 960 + 960 |

Slowest tenth of Goal reads in look 2: 110 ms, against 23 alone. About 40% is waiting for the API's one event loop, about 40% is slower database round trips (3.2 ms each, against 1.5), little is computing. What other people's chats did to the loop at that moment:
- building new HTTPS clients, each reading the certificate file again: 9.5 ms of processor time, against 0.6 with it shared. The largest single item, 7 to 10% of what was running at a chat's start;
- 9 or 10 of a chat's roughly 160 database calls were made on the loop itself, 10 to 16 ms per chat;
- the memory expiry check, up to 78 ms, and Python's full memory cleanup, about 30 ms.

Monitoring stays on. Sentry was also forcing the slower database path: 0.43 ms of processor time per call, now 0.16.

### M3A load, trial 17: certificates read once · 2026-12-29 · BETTER, NOT PASSED

[52467088436](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52467088436) on `1c76b7f9`, "before" is `488af6f3`. Same workload, limits, Redis, separate worker and recorder; only `backend/app` differs. 3 minutes each, 960 quiet reads alone and 960 in the burst.

| Run | Alone p50 / p95 / p99 | Beside the busy one p50 / p95 / p99 / longest | Ratio (limit 1.50) |
|---|---|---|---|
| Before 1 | 29 / 42 / 48 ms | 32 / 80 / 101 / 152 ms | **1.90** |
| Before 2 | 22 / 32 / 36 ms | 24 / 59 / 94 / 349 ms | **1.84** |
| Before 3 | 23 / 33 / 38 ms | 24 / 56 / 80 / 123 ms | **1.70** |
| After 1 | 20 / 31 / 34 ms | 21 / 44 / 66 / 161 ms | 1.42, all 13 marks pass |
| After 2 | 21 / 33 / 36 ms | 22 / 47 / 66 / 118 ms | 1.42, all 13 marks pass |
| After 3 | 27 / 42 / 48 ms | 36 / 147 / 3,239 / 4,253 ms | **3.50**, and pages over the read limit |

**What it shows:** none of the three "before" runs passed, two of three "after" runs did. **What it doesn't:** After 3 failed, so this is not a pass and the 60-minute run was not started.

**After 3:** for 4 seconds the database's REST server answered nobody, including the probe that asks it from outside the API (3.95 s; normally 2 to 4 ms), and then everybody at once. The API's own clock was not late in those seconds. It is the only such stall in 24 recorded runs, before or after a change. **The cause is not known:** nothing recorded what the database waited for. It counts as a failure. From the next trial the recorder notes the database's sessions and the machine's disk, processor and memory pressure while such a stall lasts.

### CI on `1c76b7f9` · 2026-12-29

- Static ([52467088356](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52467088356)) and startup ([52467088355](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52467088355)) **PASS**.
- Full backend ([52467088585](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52467088585)): **FAIL, 2 tests**, both `test_signed_freshservice_trigger_*`. Their stand-in HTTP client took only `timeout`, and the app now also passes the shared certificates. The product code was right; the stand-in is corrected and all 9 tests of that file pass locally. **Unproved until the full run passes.** Provider sandbox skipped as before.
- `m1-nexus-provenance` ([52467088452](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52467088452)) started by mistake with this push and **FAILED** for the same reason. It ran on synthetic data only, used no paid model, and changes nothing about M1's certified build.
- `qualify_ticket_workflow_takeover.py` and `qualify_sla_lease_transaction.py` fail locally with and without these changes. The first never passed ([50693600605](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50693600605)); the second passed on 2026-12-20 ([50695397025](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50695397025)). No current gate runs them. **Open, Core:** find out whether the second is out of date or shows a fault.

### M3A: approval notices, memories and learning counts · 2026-12-29

- **Approvals:** everyone who may decide on a waiting run is told once, under a fixed ID. That is who the approve route would accept: an owner counts as an admin, and the role must hold the right to approve writes. When the run is decided, cancelled or fails, the notices about it, "past due" included, become read for everybody on every open device; a sweep does this for what ended in the database or on a server that then stopped. A run is past due once, no longer twice. No Slack message goes out while a ticket hand-over holds its lease.
  **Limits:** the sweep looks back 7 days from when the notice was made; no index fits it yet; notices are saved one after another while the run starts, about four calls for each approver.
- **Memories:** a person's decision always wins over the periodic check; a save that fails or stops halfway leaves nothing in use; a correction reaches only the agents still using what it corrects.
- **Learning counts:** two services add to one saved row. They now take turns, so outcomes saved at the same moment all count (one API process; two processes can still overlap).
- Reviewed by a separate AI reviewer started by this session (reviews 42 to 52).
- **Browser Voice check for DEC-015 and DEC-016** (`m3-voice-browser.yml`): a signed-in person talks on the real website to the real API, loses the network, comes back and ends it; the website's own Voice route passes their turn on and refuses others. Simulated microphone and speech. **PASS, 10 of 10, on the second try** ([52475438155](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52475438155), `93569fd6`).

### The 43 findings, one by one · 2026-12-29

"Verified, synthetic" means everything the finding asks for before a release has evidence on synthetic data. **None is closed:** each also asks for release evidence and owner approval. ECO-001's remaining duties are counted under ECO-002, which is why some lists say 29 P0.

**Checked again on `fbcf837f`, tree `75983fc6` (2026-12-30).** Its [backend regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) collected 24,648 cases and ran every one it should with no error: 24,630 in the general part and the 14 partner database cases in theirs. The 4 provider sandbox cases are not run, as designed. The register names backend test files for 38 findings; every case in those files ran and passed there. ECO-008, DEC-013, DEC-015, DEC-016 and DEC-017 name none. A named test passing is not a closure, and **none of the 43 is closed.** The criterion of each finding is in `master-qa-remediation-register.v2.json`; its closure fields are unchanged. ECO-004 and DEC-010 name `test_final_turn_stability.py`, which was replaced earlier and no longer exists; the register keeps it as the previous candidate. Evidence with another commit's name is older and was not repeated on this one.

**P0: 30**

| Finding | Problem | State | Newest evidence | Owner | Missing proof or next action |
|---|---|---|---|---|---|
| ECO-001 | More than one place could decide what to run | Verified, synthetic | 8 of 8 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | Its remaining duties stay under ECO-002 |
| ECO-002 | Routing steps ran one by one; speed never measured | Partial | 200 of 200 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748), [step times 315aa355](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52594620525) | Core | Measured, 25 idle and 25 beside a busy workspace. Two steps take 98% of the 1.06 s: loading context 0.52 s, answering 0.50 s. Next, in M3B: show whether any step may run beside another, or record why not. Release evidence and owner approval |
| ECO-003 | Context loading was serial; speed and workspace limits unproven | Partial | 66 of 66 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748), [step times 315aa355](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52594620525) | Core | Measured. Reading company knowledge takes nearly all of it: p95 0.53 s idle, 0.62 s busy, most of it one stand-in model call. Next, in M3B: the same decision for that call. Release evidence and owner approval |
| ECO-004 | Voice could treat one finished sentence twice | Deferred | 108 of 108 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748), [Voice to Web fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953574) | Voice | At release: real speech provider and phone or computer; saved-turn check; rollback |
| ECO-005 | Connected apps and permissions not proven end to end | Verified, synthetic | 93 of 93 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Integration | At release: live app readback, rollback, owner approval |
| ECO-009 | Voice conversation quality and spoken results were unreliable | Deferred | 48 of 48 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748), [Voice to Web fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953574) | Voice | At release: real-device conversation, interruption 300 ms p95, playback records after reconnect |
| ECO-011 | Certain phrases silently moved a request to the older path | Verified, synthetic | 24 of 24 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | At release: live share of requests on each path; rollback |
| ECO-012 | Hand-offs between paths might report false completion | Verified, synthetic | 57 of 57 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | At release: live stop and hand-off check; rollback |
| ECO-013 | An older reply could overwrite a finished action's result | Verified, synthetic | 253 of 253 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748), [Voice to Web fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953574) | Core | At release: live readback on every surface, rollback, owner approval |
| ECO-015 | An app could look ready for an action it cannot do | Verified, synthetic | 51 of 51 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Integration | At release: live permission check per app, rollback, owner approval |
| P27-01 | Deployed versions, health and rollback were unproven | Verified, synthetic | 16 of 16 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748), [rollback fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953610), to `20867a4b` only | Integration | At release: same commit seen on web, API and worker; rollback rehearsal |
| P27-02 | Agent, Play and workflow never proven as one journey | Verified, synthetic | 32 of 32 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | At release: live app readback, rollback, owner approval |
| P27-03 | Event delivery could be lost or repeated | Verified, synthetic | 241 of 241 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Integration | At release: live delivery readback, rollback, owner approval |
| P27-04 | Refused changes must never happen; approved ones exactly once | Verified, synthetic | 34 of 34 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | At release: zero-change denial and one exact approved change on a test account; rollback |
| P27-05 | A crash mid-change could repeat it or lose it | Verified, synthetic | 144 of 144 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748), [restart fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953564) | Core | At release: live restart and readback; recovery settings on; rollback |
| P27-06 | Workspace separation and private data in traces unproven | Verified, synthetic | 29 of 29 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748), [two servers fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953517) | Core | At release: separation and log check on the deployed build; rollback |
| P27-07 | Voice quality never signed off on real devices | Partial | 11 of 11 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Voice | First useful audio with stand-ins, p50: 1.68 s for a simple question ([`4b6ee229`](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52412003582)); 2.40 s for one that needs documents ([`fbcf837f`](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953881)). Goal 500 ms. M3C |
| P27-08 | A worker crash could take the website's server down | Verified, synthetic | 247 of 247 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748), [restart fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953564), [load ea313f4f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52462460058) | Core | At release: live restart check and rollback |
| DEC-001 | Same phrase-based switch to the older path | Verified, synthetic | 24 of 24 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | At release: live share of requests on each path; rollback |
| DEC-002 | Older tool engine: keep or retire was never decided | Decision | 24 of 24 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Cesar | Keep or retire the older tool engine. Recommendation: keep; chat and agent jobs use it |
| DEC-003 | Hand-off reasons were free text and incompletely tested | Verified, synthetic | 54 of 54 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | At release: live stop and hand-off check; rollback |
| DEC-004 | Which account type wins, and expired access, were unclear | Verified, synthetic | 41 of 41 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Integration | At release: live accounts: connected, expired and removed; rollback |
| DEC-005 | A late plan or Voice reply could replace a finished action | Verified, synthetic | 125 of 125 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748), [Voice to Web fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953574) | Core | At release: live readback on every surface, rollback, owner approval |
| DEC-006 | More than one place might finish a run | Verified, synthetic | 271 of 271 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | At release: live app readback, rollback, owner approval |
| DEC-010 | Voice could keep stale words after a correction or interruption | Deferred | 79 of 79 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748), [Voice to Web fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953574) | Voice | At release: real device and speech provider; interruption 300 ms p95; rollback |
| DEC-012 | Unproven that real entry points reach saved results | Verified, synthetic | 55 of 55 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | At release: live app readback, rollback, owner approval |
| DEC-015 | Browser Voice might connect to the wrong place or workspace | Partial | [browser Voice fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953551) | Voice | Connecting and reconnecting PASS in a real browser with simulated speech; a stranger's direct connection was refused, tested by script. Open: independent review against the closure rules, release and rollback evidence, owner approval |
| DEC-016 | Voice request forwarding was not proven end to end | Partial | [browser Voice fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953551) | Voice | One turn passed on and others refused (401, 403) PASS. The route's audio was not proved. Open: independent review against the closure rules, release and rollback evidence, owner approval |
| DEC-017 | Missing server address could point the website at localhost | Deferred | None on the backend: website tests or a live check | Front | At release: read the configured address; live signed-in request; rollback |
| DEC-018 | Leftover phrase list still influences routing | Verified, synthetic | 24 of 24 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | At release: live share of requests on each path; rollback |

**P1: 13**

| Finding | Problem | State | Newest evidence | Owner | Missing proof or next action |
|---|---|---|---|---|---|
| ECO-006 | No proven list of which code paths are used | Partial | 36 of 36 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | [List written](#eco-006-and-dec-020-which-code-really-runs--2026-12-30--partial-neither-closed), marked with what nine synthetic journeys used. Open: real traffic, database functions, the website's callers, an owner's decision per unused module |
| ECO-007 | Automated checks not inventoried: triggers, secrets, cost | Partial | 2 of 2 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Integration | [All 199 workflows listed](#two-partly-proven-findings-written-inventories--2026-12-30--partial-neither-closed) with triggers, secrets and required checks. Open: an owner per workflow, protected-environment settings; CH-68 is Cesar's decision |
| ECO-008 | Two website hosts existed; need for both unproven | Deferred | None on the backend: website tests or a live check | Integration | At release: DNS, commit, traffic and cost readback; owner decides on the old host; rollback |
| ECO-010 | Final results might not reach every consumer exactly once | Verified, synthetic | 245 of 245 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | At release: live app readback, rollback, owner approval |
| ECO-014 | Two run tables could disagree | Partial | 271 of 271 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | [Compared again](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953572) on `fbcf837f`: 338 of 338 run copies agree. The 100 steps without a copy all belong to runs waiting for approval, and nothing reads that copy. [No change is needed, with the readers](#eco-014-dec-007-and-dec-019-the-copied-run-records-stay--2026-12-30--partial-none-closed). Open: release evidence and owner approval |
| DEC-007 | Mirrored run tables lacked a reader list and undo plan | Partial | 270 of 270 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | [No change is needed, with the readers](#eco-014-dec-007-and-dec-019-the-copied-run-records-stay--2026-12-30--partial-none-closed), and the undo that exists. Open: release evidence and owner approval |
| DEC-008 | Two audit stores might show different histories | Partial | 73 of 73 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | [Compared again](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953572) on `fbcf837f`, all four machines: every act with a person and a resource is in both stores. Only scheduled source checks, which have no person, are in one, by design. Before release: read the hosted `audit_logs` columns; release evidence and owner approval |
| DEC-009 | Speed records lack turn links, cost and privacy approval | Decision | 9 of 9 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Cesar, then Core | May speed records carry a message ID? Then read one turn back from a real database |
| DEC-011 | Several memory stores with unclear owners and deletion rules | Partial | 32 of 32 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Nexus | [List written](#two-partly-proven-findings-written-inventories--2026-12-30--partial-neither-closed) with owner lane, age limit and deletion rule. Open: approved age limits (Cesar), a check on the released database, what real traffic uses |
| DEC-013 | Two website hosts without a named owner | Deferred | None on the backend: website tests or a live check | Integration | At release: DNS, commit, traffic and cost readback; owner decision; rollback |
| DEC-014 | Voice provider settings not matched to the real account | Deferred | 6 of 6 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Voice | At release: read the hosted voice model first, then decide the allowed-model list (CH-43); live provider check |
| DEC-019 | Copying results between run tables lacked reader proof | Partial | 276 of 276 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | Same decision as ECO-014. Open: release evidence and owner approval |
| DEC-020 | Caller list misses calls chosen while running | Partial | 5 of 5 named cases, [backend fbcf837f](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748) | Core | Same work as ECO-006 |

### M3A load, trial 18: chat-time reads off the loop · 2026-12-29 · BETTER, NOT PASSED

[52473970764](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52473970764) on `06b7900303f3682ff3b287cd9ad55c63b29688dc`, "before" is `1c76b7f9`. Same workload, limits, Redis, separate worker and recorder; only `backend/app` differs. 3 minutes each, 960 quiet reads alone and 960 in the burst. No errors, no freeze.

| Run | Alone p50 / p95 / p99 | Beside the busy one p50 / p95 / p99 / longest | Ratio (limit 1.50) |
|---|---|---|---|
| Before 1 | 26 / 38 / 41 ms | 28 / 67 / 89 / 171 ms | **1.76** |
| Before 2 | 25 / 38 / 41 ms | 26 / 57 / 74 / 150 ms | 1.50, at the limit |
| Before 3 | 23 / 34 / 37 ms | 25 / 63 / 87 / 203 ms | **1.85** |
| After 1 | 19 / 29 / 32 ms | 20 / 43 / 60 / 75 ms | 1.48, all 13 marks pass |
| After 2 | 20 / 31 / 33 ms | 21 / 44 / 58 / 94 ms | 1.42, all 13 marks pass |
| After 3 | 21 / 30 / 34 ms | 20 / 46 / 68 / 98 ms | **1.53** |

**Not passed:** one "after" run is over the limit, so trial 19 and the 60-minute run were not started.

**What still makes a read slow** (all 2,880 burst reads of the three "after" runs; slow means over 1.5 times its page's own p95 when alone, 323 reads):

| The read ran beside | Reads | Slow |
|---|---|---|
| A chat, after its opening | 1,437 | 2% |
| A chat's second round of calls, about 0.6 s in | 327 | 5% |
| A chat's first 200 ms | 399 | 21% |
| Another page's read | 597 | 25% |
| Both of these | 120 | 37% |

- **Not the database:** the statements take about 0.06 ms each and the database asked from outside is as quick as before. A slow read waits about 0.7 ms longer for each of its answers, inside the API.
- **Not the event loop any more:** held 30 ms or longer three times in three runs, each time by Python's own memory cleanup.
- **Not the 200 runs a minute:** reads during them are no slower than the rest.
- A chat makes about 68 of its 160 database calls in its first 150 ms, up to 7 at once. **Tried locally and dropped:** limiting how many a chat may have open. With 2 to 4 it changed little, because the time is Python's work around the calls, not the calls.
- The thread sampler used in trial 16 mostly sees threads that wait, so it can't say who uses the processor. **Next:** two diagnostic runs with a processor profile of the burst. Not scored.

**Same build:** static, startup and worker restart ([52473970737](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52473970737)) PASS. **Browser Voice, first try** ([52473970870](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52473970870)): FAIL at its seventh check, after the page had connected, shown the true state, come back after a drop and ended. The website's own Voice route gave the right state in the model's words and the check expected the direct ones. Check corrected; second try [52475438155](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52475438155). DEC-015 and DEC-016 stay open. For M3B: that route asks a model for a state the direct Voice path reads from the record.

### After trial 18: remaining results on `06b79003`, and a broken document search (2026-12-29)

| Check | Build | Result |
|---|---|---|
| [Full backend regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52473970704) | `06b79003` | **PASS**, all 10 parts. The dedicated live-provider job was skipped, as before; it stays open. |
| [Voice-to-Web, 12 journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52473970717) | `06b79003` | **PASS**, 12 of 12 |
| [Browser Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52475438155) | `93569fd6` (`backend/app` as on `06b79003`) | **PASS**, 10 of 10; simulated microphone and speech, not a device result |
| [Speed scorecard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52473970719) | `06b79003` | **FAIL** at `every_step_of_routing_and_context_was_timed`; its later checks did not run |

**What the scorecard failure means.**

1. *The check was wrong.* It expected Chat and Voice answers to go through the 16-step router of ECO-002 and the full context assembly of ECO-003. They don't: only the administrators' question endpoint, one internal caller and one Play use that router. The check now times ten questions to that endpoint instead.
2. *The product was wrong.* 60 of 66 document lookups ended in an error in each half of the run. Chat without a chosen agent works as a stand-in agent whose ID is not a uuid, and the database refuses that ID. The answer then goes out without documents from this search, and only a debug line said so. The cause is read from the code and the run's timers; the run kept no copy of the error text.

**Change, accepted by the independent AI reviewer (reviews 53 and 54); its CI is open.** In the search that was failing, a chat without a chosen agent is limited to documents assigned to no agent and no department. Other searches in a workspace don't all follow this rule yet; see the decision below. Leaving the limit out would have shown documents kept to one agent or department. A failed lookup is now logged as a warning. The rarely used word search that stands in when embeddings don't fit is limited the same way, for real agents too, and skips deleted sources. The scorecard now plants one shared document and one kept to an agent: the first must reach the model at least once in each half and the second never. That doesn't show every answer got it. Paths: `backend/app/rag/department.py`, `backend/app/rag/retrieval.py`, `backend/app/services/rag_service.py`, `backend/app/services/unified_retrieval_service.py`, `scripts/ci/m2/speed.py`, `scripts/ci/m2/stubs.py`.

**Decided (founder, 2026-12-29, confirmed in answer to the question this entry asked):** assigning a document to an agent or department is an access restriction, not a hint. A document for everyone gets an explicit *Workspace shared* setting. Choosing an agent in Chat never gives a person access they didn't have. One rule, enforced on the server in every place documents can be found or read; two clear choices in the product; owners see what would change before rollout; no production permission changes. **OPEN.** First the normal and the fallback search, with a test in which an authorized person does get the restricted document. A product-wide rollout waits until the effect on existing assignments is documented.

**Effect on the load gate:** a working search adds work to each chat. The next matched trial has to include it, and no earlier trial covers it.

**Next:** see the profile below.

### Speed scorecard on `e69acb0f`, with working document search: PASS (2026-12-29)

[Run 52480188290](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52480188290), artifact `18129286229`, tree `319bbf90`: all 7 checks passed. Synthetic, on one CI machine, with stand-in models and apps; not a device, provider, capacity or acceptance result.

| Seconds from the moment due, p50 / p95 | Quiet | Beside a busy workspace | Good |
|---|---|---|---|
| Simple text: useful | 1.47 / 1.72 | 1.47 / 1.81 | 20 of 20, 20 of 20 |
| Simple text: complete | 2.12 / 2.57 | 2.22 / 2.60 | same |
| Evidence text: useful | 2.97 / 3.41 | 3.16 / 3.85 | 20 of 20, 20 of 20 |
| Evidence text: complete | 3.47 / 3.91 | 3.80 / 4.44 | same |
| Voice evidence: useful audio (server time only) | 1.62 / 1.84 | 1.75 / 2.23 | 20 of 20, 20 of 20 |
| Approval → first action (p50, largest) | 0.07, 0.21 | 0.10, 0.44 | 6 of 6, 6 of 6 |
| First action → verified result (p50, largest) | 2.83, 3.41 | 2.82, 3.81 | same |

- Nothing timed out and nothing was sent late. The five seconds of simulated human wait are kept apart.
- Documents: the shared one was in 100 model requests in the quiet phase and 98 beside the busy workspace, with no failed search. The one kept to an agent was in none. The run keeps totals, not a split between Chat and Voice. It covers answers without a chosen agent, not every way into a document, and it doesn't show an authorized person getting the restricted one.
- The administrators' question endpoint (ECO-002, ECO-003) answered 10 of 10, about 1.1 s each; every step of routing and context assembly was timed. Two steps, `knowledge_route` and `unified_retrieval`, take a steady 0.5 s each and make up nearly all of it. They deserve a look.

**A chat's startup, ranked** (354 chats in the profiled runs; median 137 database calls, 52 of them exact repeats, 89 in the first second):

| Group | Calls in the first second | Needed before the first useful text? |
|---|---|---|
| Sign-in, membership, billing gate | about 5 | Yes. Unchanged. |
| The conversation's saved state, read and written again | about 20 | Partly. It also holds pending confirmations, so a shared copy isn't safe as it stands. |
| Workspace settings and model policy | about 13 | Once. The repeats are avoidable but small: trial 13's estimate was 17 of 178 calls safe to share, some 4% of the processor. Not tried in a trial. |
| Tools, connectors, documents, memory, knowledge | about 25 | Mostly. Already side by side. |
| Learned hints, past outcomes, suggestions | about 17 | No, optional. |
| Audit records | about 6 | No, but they must be kept. |

### M3A load: what the processor profile shows, and the next change (2026-12-29) · diagnostic, not a score

[Run 52477363959](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52477363959) on `f1bbd9e2`: two runs with a profiler, which slows the API. Quiet-read p95 went from 42 to 79 ms (1.88×) and from 33 to 42 ms (1.27×); neither counts as a result.

- No single piece of code dominates. Of 9,722 samples, about 38% are the many small database calls themselves, spread over chats, pages and run starts; a chat's own Python is about 19%.
- Most of a slow read's extra time is inside its own database calls, on our side. One process runs one thread's Python at a time, and a page asks 1 to 21 short questions in a row (the Goal page 17 to 21, approvals 15, the run list 3 to 6). After each, it queues behind chats that ask 121 to 201 each, usually up to 8 and at most 12 at once in their first second.
- Tried in the same local replay and dropped: fewer lock hand-offs per call (about 5% better), a cap on one chat's parallel calls (about 20%). Considered and dropped without a trial: one shared copy of settings within a turn (few calls, and it widens a read-then-save race).

**Change (one):** while a page is being waited for, a typed chat holds its next piece of background work back before it takes a thread, for at most 50 ms a piece and 150 ms a turn. Voice doesn't take part. Permission, approval and billing checks are unchanged by this. In the replay, whose chats ask up to 38 things at once and so are harsher than the measured ones, a page's p95 went from about 56 to 44 ms beside one opening chat and from about 195 to 70 ms beside four; the openings changed by a few milliseconds. The first version held threads that pages need; the independent AI reviewer found that (review 55) and it was redesigned. Paths: `backend/app/core/page_first.py`, `io_pool.py`, `backend/app/main.py`, `backend/app/routers/assistant.py`.

**A difference between the tests and production, found while reading the profile:** the CI stack runs with `UNIFIED_TURN_LIVE_ENABLED` unset (off), while `GRAVITRE_3_0_RELEASE_BASELINE.md` records it on in production. So the load and speed trials so far exercise a different Chat path from the documented one. They stay valid as comparisons with each other. Before the 60-minute run, the setting must be chosen for the candidate and the short runs must pass with it.

**Next:** trial 19, a matched comparison of `e69acb0f` and this change, three runs each, now with a shared and a restricted document in every workspace of both, reporting quiet reads and the time a chat's answer takes.

### M3A trial 19 on `1863464d` (2026-12-29) · NOT PASSED, and its ratios don't count

[Run 52485099005](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52485099005), three matched runs each of `e69acb0f` ("before") and `1863464d` ("after"), tree `2e5351b8`, the first with documents in every workspace. All six missed one limit: quiet pages' p99 was 2.9 to 4.4 s against 1.5 s. The other 14 checks passed in each.

| | Recorded slowdown (limit 1.50×) | Recalculated without the stall |
|---|---|---|
| Before 1, 2, 3 | 1.34, 1.50, 1.31 | 1.65, 1.69, 1.41 |
| After 1, 2, 3 | 1.18, 1.11, 1.05 | 1.23, 1.36, 1.19 |

- **Cause, a product fault:** 90 s after start the scheduled source check ran all its database work on the API's event loop and held every page for 4 to 5.5 s, before and after alike. It took each document for a failed connection ("Unknown data source type"), marked it as failing and told the workspace's admins. So it also happens to a real uploaded document, or one synced from Notion, Confluence or HubSpot.
- **Why the ratios don't count:** the stall fell in the quiet phase and raised its p95, which lowers every ratio. The right-hand column leaves out the reads around the stall and uses times taken inside the API; the exclusion was chosen after seeing the data. It suggests the change helps. It is not a result.
- Documents: the shared one was in 112 model requests for 75 chats and 150 for 100 in every run, the restricted one in none, with no failed search. Useful text p95, "after": simple 1.52 to 1.68 s, evidence 3.14 to 3.42 s; "before": 1.42 to 1.58 s and 3.03 to 3.35 s. No errors, and approval to result stayed within 1.2 s.

**Fixed:** the check's database steps run on a worker thread; only sources with saved connection details are checked, because only those have something to connect to; asking to sync a document by hand is refused with the reason instead of marking it as failing. Paths: `backend/app/services/source_sync_service.py`, `backend/app/data/connection_service.py`, `backend/app/routers/sources.py`. Independent AI review 58 accepted the first two; the third and two more tests follow its advice and weren't reviewed again.

**Open from this:** documents already marked as failing keep that label, on Sources and in the weekly summary, until something resets it; that changes stored data, so it needs its own approval. A setting changed while a check runs can still be overwritten by it. The standing investigator and research monitors also ask the database on the event loop (a few calls each).

**Regression on `1863464d`** ([52485099063](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52485099063)): 8 of 10 parts passed, 2 failed on one test each. Not a pass.
- `test_unusable_tts_with_heard_history_never_stores_the_unspoken_reply`: a fault in the stand-in database. Voice writes the full and the "not heard" version of a reply side by side under one id and relies on the database refusing the second. The stand-in checked and added without a lock and kept both, 260 times in 4,000 tries; with a lock, none. The failure also occurs on `e69acb0f`, so it isn't from the speed change. The assertion is unchanged.
- `test_five_slow_stores_take_roughly_one_stores_latency_not_the_sum`: a stopwatch limit of 0.5 s on a shared machine. Passed three times locally; the CI time wasn't kept, so the cause is not proven.
- Startup [52485099078](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52485099078), static [52485099066](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52485099066) and Voice-to-Web [52485099074](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52485099074) passed.

**Chat settings:** production's own health page reports the live Chat path on (read on 2026-12-29, nothing changed). The harness can now run with production's Chat settings (`M2_CHAT=live`); [52485283833](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52485283833) is the first scorecard that does. The same page shows `unified_turn_qa_hooks_enabled` on in production, a testing switch; to be settled at release.

**Next:** trial 20, the same comparison with this fix in both builds, so page-first is again the only difference.

### First scorecard with production's Chat settings (2026-12-29) · NOT PASSED, and its times don't count

**Regressions on `418b4115`, all passed:** full backend [52489376968](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52489376968), 10 of 10 parts, including both tests that failed on `1863464d` (the provider sandbox was skipped, still deferred); Voice-to-Web [52489376860](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52489376860), 12 of 12; startup [52489376894](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52489376894); static [52489376857](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52489376857).

[Run 52485283833](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52485283833) on `3232db9a`: every chat took 14 s or more and no spoken question got its answer. **Test setup, not the product:**
- The stand-in model had no rule for two requests only the live path makes: the check that found documents answer the question, and the main question, which sits behind the context there. It refused 350 of 1,003 calls, so chats fell back to the older path and Voice said the model was unavailable.
- The live path counts words with a file it downloads once. 1,489 packets to one outside address were blocked, consistent with that file being retried and with the 12 s gap in each typed chat. That is a strong inference: the evidence holds no host name, and another 1,441 blocked packets have no address listed.
- No chat appears to have been completed by the live path (the file kept no audit rows to show it directly), so this says nothing about its speed. The earlier 7/7 scorecard remains a result for the older path only.

**A best case, to be read with every live-path time:** the stand-in always answers that the documents found are enough. A real model could disagree, which adds another search and another check. Times for questions that need evidence are therefore not what a real model would take. It is the same in both builds compared.

**Fixed in the harness:** both rules, a third found locally (when the live path loads a tool's details and says to call it again, the stand-in now does), and the word-count file is fetched before the firewall goes up. No product code and no limit changed. Checked locally with the product's own live turn: simple and Goal questions, typed and spoken, none refused.

**The restricted document: open, and it blocks the candidate.** It was in model requests on this path. This scorecard asks as the workspace's owner, and whether owners may read every restricted document isn't recorded as decided (corrected 2026-12-29: this entry had called it agreed). Trial 20 also asks as ordinary members, so there the owner doesn't explain it, and its evidence counts by phase, not by person. The mark stays unchanged. The next run records it by who asked. No candidate qualifies until an ordinary member is shown not to get it, and an authorized person is shown to get it, on the normal and the fallback path.

**Seen, not fixed:** where that file can't be downloaded, each live chat retries it on the API's event loop.

**Trial 20's harness** (independent AI reviews 60, rejected with five must-fixes, and 61, accepted; review 62 accepted the stand-in changes above and corrected this entry): production's Chat settings in both builds; the source fixes of `418b4115` in both; two sources with connection details in every workspace, one that works and one that can't, so the scheduled check has work and an alert to send. It is timed to fall in the steady part, where pages are timed. The run fails unless the check ran then, held the API for no more than 500 ms, and called only the broken source broken; unless chats took the live path; and unless page priority applied in the new build and not in the old. The 1.50× ratio therefore doesn't measure what the check does to a quiet workspace, and can't be set beside trial 19's.

### Trial 20 (2026-12-29) · NOT PASSED: page priority helps every time and isn't enough

[Run 52496348331](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52496348331) on `d4488b7f` / `5d699cd9`, three matched runs each, three-minute profile. Every sample kept. Reading checked by an independent AI reviewer (review 64).

| Run | Slowdown (≤1.50×) | Quiet reads in the burst p95 / p99 ms | All reads in the burst p99 ms | Simple text useful / complete p95 s | Evidence useful / complete p95 s | Approval → verified result p95 s |
|---|---|---|---|---|---|---|
| before 1 | 1.88 | 77 / 97 | 112 | 1.77 / 2.32 | 4.52 / 5.09 | 0.59 |
| before 2 | 2.00 | 82 / 116 | 137 | 1.78 / 2.35 | 4.57 / 5.15 | 0.59 |
| before 3 | 1.75 | 49 / 82 | 108 | 1.66 / 2.19 | 4.13 / 4.62 | 0.50 |
| after 1 | 1.53 | 52 / 107 | 121 | 2.23 / 2.94 | 4.98 / 5.67 | 0.75 |
| after 2 | 1.32 | 37 / 57 | 67 | 1.66 / 2.20 | 4.18 / 4.66 | 0.50 |
| after 3 | 1.60 | 67 / 87 | 114 | 1.88 / 2.48 | 4.62 / 5.20 | 0.59 |

Chat times are from the burst. In every run: no failed request of 1,860, page p99 at most 0.2 s in any part (limit 1.5 s), 313 runs started, kept and completed, 36 approved and 36 changes made.

- **Two of three "after" runs miss 1.50×.** Compared on machines of like speed, priority lowers it: 1.75 → 1.32 and 1.88, 2.00 → 1.60.
- **It costs Chat something in the burst:** roughly 10 to 110 ms, least for simple questions on a fast machine, with no clear cost in the steady part. An estimate from one or two runs a group. A chat gave way for up to 232 ms, so 150 ms is a target, not a strict limit.
- **"After 1" is slow for another reason:** database writes held the API's event loop 3.5 s in the steady part and 2.0 s in the burst, one for 317 ms. It stays in the results.
- **The scheduled source check:** ran in the steady part of all six, 50 checks of 1.5 to 3.4 s. The longest hold while it ran was 74 ms and named other code. Only the broken sources were called broken; all 100 documents stayed connected. The 1.50× comparison leaves the check's own effect out by design.
- **Chat path:** 88 chats completed live and 87 went from there to the older path for a read tool, in every run. Priority applied only in "after".
- **The restricted document was used in all six runs.** The evidence doesn't say for whom. Still open, still blocks the candidate.
- Evidence times are a best case: the stand-in always says the documents found are enough.

**Next, one piece:** a live chat records eight to ten stage timings, each written on the event loop. The write moves to a worker thread (`latency_tracking.py`); the same rows are kept. It isn't promised to be enough: in "after 3" none of these writes held the loop for 30 ms, and nearly half of the extra time in its slowest reads was waiting for the database.

**Test of the restricted document, replaced.** The old mark said nobody may get it, which contradicts the decision: assigned to a department means its people may. Two ordinary members now ask the same question word for word, first one of the document's department and then one outside it, by meaning and, with that made to fail, by word. The first must get it, the second never, and both must get the shared one. **Unconfirmed, for the founder:** whether owners and admins may read every restricted document. The change below assumes yes; no mark relies on it.

The word search needs a setting production doesn't report (`VOYAGE_EMBEDDING_ENABLED`), which the scorecard now turns on; no such provider is called. **Found by review 66, a product gap, not fixed:** without that setting, when embeddings can't be made, Chat gets no documents at all and doesn't say so.

### Document access, part 1: search follows the restriction (2026-12-29) · IMPLEMENTED, search only, not enforced

Chat, Voice and their fallback search, plans, and an agent's Knowledge panel now follow one rule in the database (migration `20261230150000`, on no managed database). Independent AI reviews 59 (rejected), 63 and 65 (accepted). Agent tasks, workflow steps and `/api/search` passages use Workspace shared documents only. `scripts/document_access_preview.sql` shows an owner who gains and loses what, and changes nothing.

**Not done:** global search titles, previews, downloads, direct links, the two choices in the UI, and the owner's preview in the app. The rule can't be relied on, or released, until part 2 is in the same window. 
**First runs, on `98c41727` / `267e36ea`:**
- **Scorecard [52503018391](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52503018391), live Chat settings: NOT PASSED, 3 of 4 marks counted before it stopped.** Searching by meaning, the member of the document's department got the restricted document and the shared one; the member outside it got only the shared one, in three model requests each. **The word search was not exercised:** the harness's voice helper removes the setting it needs. The added words "Keep it brief" also made the product ask what "it" was, so neither of the first two got an answer. Both are the test's faults and are corrected. Times were recorded with every question of both phases answered.
- **Full backend regression [52503018533](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52503018533): NOT PASSED, 8 of 10 parts.** Three tests in two files failed for one reason: their own small databases lacked the new access function, and without its answer the product keeps nothing in its caches, by design. They now have a stand-in for it; no assertion changed.
- Voice-to-Web [52503018581](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52503018581), startup [52503018671](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52503018671) and static [52503018584](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52503018584) passed.

**Second runs, on `d709ee8b` / `b5ced212` (reviews 68 of the fixes: accepted):**
- **Scorecard [52509841078](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52509841078), live Chat settings: PASS, 7 of 7.** Searching by meaning and, with that made to fail, by word, the member of the document's department got the restricted document; the member outside it, asking the same words, did not. Both got the shared one and an answer each time, so nothing passes on an empty search. This proves the two searches for ordinary members on synthetic data. It is not proof of access control in general: see "Not done" above.
- Its times, alone → beside a busy workspace, p95, 20 questions each: simple text useful 1.56 → 1.71 s and complete 2.11 → 2.29; evidence useful 4.06 → 4.27, complete 4.57 → 4.82; first useful audio 3.27 → 3.40. All answered; approved work 6 of 6 in both. Stand-ins for the models, so not live-provider speed.
- **Full backend regression [52509841124](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52509841124): PASS, 10 of 10 parts.** Voice-to-Web [52509840960](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52509840960): PASS, 12 of 12.

### Trial 21 (2026-12-29) · NOT PASSED: lower in all three, but every "before" ran on a slower machine, so the gain isn't established

[Run 52509841021](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52509841021) on `d709ee8b`, three matched runs each, three-minute profile, live Chat settings. "Before" is `98c41727`; "after" differs in one file, `latency_tracking.py`. Every sample kept.

| Run | Slowdown (≤1.50×) | Quiet reads alone → in the burst p95 ms | All reads in the burst p99 ms | Simple text useful / complete p95 s | Evidence useful / complete p95 s | Approval → verified result p95 s |
|---|---|---|---|---|---|---|
| before 1 | 1.69 | 39 → 66 | 127 | 2.55 / 3.15 | 5.27 / 5.83 | 0.62 |
| before 2 | 1.82 | 38 → 69 | 136 | 2.59 / 3.18 | 5.29 / 5.82 | 0.64 |
| before 3 | 1.85 | 39 → 72 | 124 | 2.63 / 3.22 | 5.28 / 5.83 | 0.65 |
| after 1 | 1.47 | 30 → 44 | 105 | 2.36 / 2.93 | 4.95 / 5.51 | 0.60 |
| after 2 | **1.67** | 33 → 55 | 82 | 2.50 / 3.10 | 5.18 / 5.71 | 0.64 |
| after 3 | 1.26 | 31 → 39 | 75 | 2.35 / 2.92 | 4.82 / 5.33 | 0.53 |

In every run: no failed request, 313 runs started, kept and completed, 36 approved and 36 changes made, 88 chats answered live and 87 handed on. Every other limit was met. **The gain is not established (review 69).** With no chat running, a page read took 4.78 ms of processor time in all three "before" runs and 3.68, 3.96 and 3.95 in "after": the "before" machines were slower, which alone raises the ratio. "After" 2 and 3 ran at the same speed and still differ by 0.41. What the traces do show is that these writes no longer hold the event loop. Trial 22 reports that machine speed beside every ratio.

**What is left, from the traces of the run that missed:**
- Slow page reads are spread over a chat's whole life, with more at its start (p95 76 ms in 90 reads as a chat opens, 53 to 61 in the other 522). In "after 2" the extra time of the slowest tenth is about half waiting for the database and half inside the API: mostly waiting for the interpreter or the event loop, partly the read's own work.
- The tool list, the earlier candidate, costs 3 to 5 ms of processor time a chat. Dropped.
- **Work the per-chat count had missed:** before a typed turn, every word of the message was looked up in the workspace's remembered names with a query of its own, about 12 at once on eight threads of their own, which don't give way to pages. That was 2,206 queries in "after 2". A pasted page would send one for each of its words.

**Change (one):** those lookups are now one query for up to 40 different words, fewer when they are long (`entity_resolution_store.py`, `cross_conversation_ledger_memory.py`). On a real database and REST server the matches and their order are the same as asking word by word, except that equal confidences have no fixed order, before or now, and that it can find more where a word has over 30 matches; a full answer is split and asked again, so one common name can't hide another. **Next:** trial 22, `d709ee8b` against this. If its three "after" runs are all within 1.50×, one repeat, then the hour.

### Trial 22 (2026-12-29) · NOT PASSED: one query for the words shows no speed gain; results on one build vary too much to see one

[Run 52516555254](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52516555254) on `6665f8df`, tree `463beffe`, three matched runs each. "Before" is `d709ee8b`; "after" differs in the word lookup only. Every sample kept. On the same commit: full backend regression [52516555366](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52516555366) PASS, startup [52516555238](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52516555238) PASS, static [52516555304](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52516555304) PASS.

| Run | Slowdown (≤1.50×) | Processor ms per page read, nobody else there | Quiet reads alone → in the burst p95 ms | All reads in the burst p99 ms | Simple text useful / complete p95 s | Evidence useful / complete p95 s | Approval → verified result p95 s |
|---|---|---|---|---|---|---|---|
| before 1 | **1.90** | 5.08 | 42 → 80 | 137 | 2.66 / 3.25 | 5.32 / 5.88 | 0.67 |
| before 2 | 1.41 | 3.92 | 32 → 45 | 99 | 2.57 / 3.19 | 5.18 / 5.96 | 0.86 |
| before 3 | 1.39 | 3.88 | 31 → 43 | 77 | 2.39 / 2.96 | 4.89 / 5.42 | 0.55 |
| after 1 | **1.82** | 4.09 | 33 → 60 | 118 | 2.76 / 3.37 | 5.57 / 6.19 | 0.87 |
| after 2 | 1.33 | 3.98 | 33 → 44 | 69 | 2.35 / 2.92 | 4.88 / 5.42 | 0.60 |
| after 3 | **1.84** | 5.27 | 43 → 79 | 138 | 2.62 / 3.25 | 5.35 / 5.89 | 0.69 |

In every run: no failed request, 313 runs started and kept, 36 approved changes made once each, and every other mark met. The change does what it should (over 2,300 word queries a run became none), and it stays as removed waste, but no speed gain is claimed.

**What this shows (review 70 corrected a first reading that blamed the machine).** The same build gave 1.33 and 1.84. The 18 matched runs of trials 20 to 22, by how much processor time a page read takes with nobody else there:

| Machine | Runs | Ratios | Over 1.50 |
|---|---|---|---|
| Slower, over 4.7 ms a read | 8 | 1.60 to 2.00 | 8 of 8 |
| Faster, under 4.2 ms | 10 | 1.26 to 1.82 | 4 of 10 |

Slow machines always miss. Fast ones still miss four times in ten, and among them speed explains nothing (correlation −0.04). **So this build doesn't reliably meet 1.50× on either, and why is not known.** The slow runs had 0.9 to 2.1 of 4 cores in use; trial 14 found that a second API process doesn't help. The page reads already share what they ask twice; what they still ask again is a deliberate check that a plan or workspace hasn't changed, and it stays. Comparing builds on different machines can't show a small gain; the next fix should be compared on one machine, the two builds taking turns.

**Next: trial 23, one question: does the amount of processor work explain it?** One build on four machines. After everything scored, the same reads run twice more: with nothing else, then beside programs that have nothing to do with Gravitre and use as much processor as the burst added. The control is gentler than a burst: it doesn't imitate waiting for the API's own interpreter, the database's queues and locks, memory traffic or uneven load. It is reported and never scored; the limit, the workload and the marks are unchanged.

**Reading rule, set before the run.** G is the scored ratio, C the control's; the share explained is (C − 1) / (G − 1). A machine counts only if the control added within 15% of the cores meant, its reads alone are within 10% of the first ones alone (p95), no source check ran in either half, every read was sent on time and answered, and the host took at most 0.05 cores in each of the four parts. The share is judged only on counted machines with G over 1.50; all four are reported.

| Result | What may be said |
|---|---|
| At least 0.75 on every such machine, and at least two of them | The amount of processor work sharing the machine explains most of the slowdown |
| At most 0.35 on every such machine, and at least two of them | It doesn't. The cause is how the burst's work meets the reads: the shared API process, the database, or something the control doesn't imitate |
| Anything else | Can't tell |

A miss stays a miss and nothing is subtracted from it. The first result wouldn't clear Gravitre either: a busy workspace slowing a quiet one through a shared processor is what the limit is for. It would point to less work for each chat and run, or to separate or larger machines, which is the founder's decision.

### Trial 23 (2026-12-29) · NOT PASSED (three of four runs did) · the control's answer is "can't tell"

[Run 52520892448](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52520892448) on `349fc327`, tree `4966bc6e`; the same product code as `6665f8df`. Four machines, every sample kept.

| Machine | Slowdown G (≤1.50×) | Quiet reads alone → in the burst p95 ms | Control C: alone again → beside unrelated work p95 ms | Share explained | Simple text useful p95 s | Evidence useful p95 s | Approval → verified result p95 s |
|---|---|---|---|---|---|---|---|
| 1, AMD | 1.48 | 33 → 49 | 1.18: 34 → 40 | 0.37 | 2.82 | 5.69 | 1.21 |
| 2, Intel | 1.25 | 32 → 40 | 1.10: 31 → 34 | 0.40 | 2.37 | 4.79 | 0.51 |
| 3, AMD | **1.69** | 32 → 54 | 1.12: 34 → 38 | 0.17 | 2.65 | 5.53 | 0.98 |
| 4, Intel | 1.27 | 33 → 42 | 1.12: 34 → 38 | 0.44 | 2.35 | 4.80 | 0.53 |

No failed request, 313 runs started and kept, 36 approved changes made once each, every other mark met on all four. All four machines count under the rule set before the run, but only one is over 1.50 and the rule asks for two, so: **can't tell**.

**What the traces show about the slowest reads** (not a verdict; read after the run, over the seven runs of this build in trials 22 and 23, 6,720 quiet reads in the burst):
- The typical read hardly changes (23 → 24 ms on machine 3). The ratio is made by the slowest few.
- In those, waiting for database answers doubles (19 → 33 to 41 ms over 18 questions one after another). At the same moments a program outside the API was slowed by a similar amount per question (1.0 ms on average, 116 questions; review 71), so the traces don't say whether the wait is inside the API's process or in what both share: the database, its REST server or the machine.
- A read is slower the more requests other than chats are open when it arrives. Extra time at the 95th percentile: 19 ms with none, 28 with one, 43 with two, 56 with three (33 reads). Another page read costs about as much as a run being started, or slightly more. The number of open chats, mostly three or four, says little. Time within the burst doesn't explain it. Most of these neighbours come from the schedule: both page clocks start together, so their requests keep landing at the same instant.
- Company isn't the main cause: 4,121 of the 6,720 had none, and still lost 19 ms at the 95th percentile, against 3.6 in the idle part.
- In all seven runs the minute in which the busy workspace starts its 200 runs was worse than the other minute (for example 1.72 against 1.47).
- There is no repeated work left to remove in either: a run start asks 19 different questions once each, and a page repeats only its deliberate check that nothing changed.

**Next: trial 24. Do pages need a server of their own?** This is a test, not something the findings above point to. Trial 14 found no gain from a second API process, but it compared different machines, and its quiet workspaces happened to stay on one server. Now each machine first runs the scored profile with one server, unchanged. After the marks it repeats the idle part and the burst four times: pages apart, together, together, apart. A second server of the same build runs throughout and answers every GET when pages are apart. Never scored; no limit, workload or mark changes, and nothing about production.

**What it can't separate.** "Apart" is three changes at once: pages in another process, that process has no background jobs, and chat no longer gives way to pages, because `page_first.py` sees only its own process. The two arrangements' idle parts also run on different processes, so milliseconds are compared as well as ratios. Pages that land together stay together either way.

**Reading rule, set before the run (review 71).** A repeat counts only if no source check ran in it, nothing in either part was sent more than 0.1 s late or failed, every run completed, and every GET went where it should. A machine counts only with all four repeats valid. Every machine is reported.

| Result | What may be said |
|---|---|
| Four machines count, and all of these hold: mean "apart" is below mean "together" on all four, as a ratio and in burst p95 milliseconds; on at least three, "apart" removes at least a third of the slowdown, (together − apart) ÷ (together − 1); at least two "together" bursts on two different machines are over 1.50; all eight "apart" bursts are at most 1.50; and p95 to a useful answer, simple and evidence separately, and to start a run are at most 5% worse on average and 10% on any one machine | Worth proposing. It would change how production runs, so it is the founder's decision |
| Four machines count, and "apart" is lower on at most two, or the mean difference is under 0.05 | No gain worth a second server was shown. Dropped |
| Anything else | Can't tell |

"Worth proposing" is not a pass. The marks with one server stand as scored. Two servers would need scored runs of their own, the full hour, and a check of what each process keeps only in its own memory.

### Trial 24 (2026-12-29) · NOT PASSED (three of four missed) · pages on a server of their own: about half the slowdown gone, still not enough

[Run 52526577365](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52526577365) on `21747ce3`, tree `c4db0762`; the same product code as `6665f8df`. Every sample kept.

**Scored, one server, unchanged profile:**

| Machine | Slowdown (≤1.50×) | Quiet reads alone → in the burst p95 ms | All reads in the burst p99 ms | Simple / evidence text useful p95 s | Approval → verified result p95 s |
|---|---|---|---|---|---|
| 1, AMD 7763 | **1.87** | 39 → 73 | 113 | 2.60 / 5.25 | 0.65 |
| 2, AMD 9V74 | **1.80** | 40 → 72 | 123 | 3.02 / 5.97 | 1.33 |
| 3, Intel | 1.30 | 33 → 43 | 76 | 2.37 / 4.86 | 0.54 |
| 4, AMD 7763 | **1.78** | 41 → 73 | 143 | 2.62 / 5.26 | 0.65 |

No failed request, 313 runs started and kept, 36 approved changes made once each, every other mark met on all four.

**Not scored, four repeats on each machine** (apart, together, together, apart; all 16 count: no source check, nothing late or failed, 240 runs started and completed in each, every GET where it should go):

| Machine | Ratio apart | Ratio together | Mean burst p95 ms apart / together | Slowdown removed | Simple / evidence useful p95, apart ÷ together | Start p95, apart ÷ together: everybody's / the busy workspace's 200 |
|---|---|---|---|---|---|---|
| 1 | 1.42, **1.62** | **2.05**, **1.98** | 66 / 84 | 49% | 0.96 / 0.99 | 1.09 / 0.88 |
| 2 | 1.46, **1.74** | **1.93**, **2.66** | 61 / 93 | 54% | 0.96 / 0.98 | 0.95 / 1.38 |
| 3 | 1.29, 1.19 | 1.41, 1.26 | 40 / 46 | 28% | 0.95 / 0.97 | 0.93 / 0.99 |
| 4 | **1.59**, 1.50 | **1.95**, **2.10** | 64 / 84 | 47% | 0.95 / 0.98 | 1.09 / 0.87 |
| **Mean** | **1.48** | **1.92** | | | 0.96 / 0.98 | 1.01 / 1.03 |

**Under the rule set before the run: can't tell, so not "worth proposing".** "Apart" was better on all four machines, in ratio and milliseconds, and removed over a third on three; three machines missed without it. But three of its eight bursts were over 1.50 (1.62, 1.74, 1.59), and on machine 2 the busy workspace's own starts were 38% slower. That machine was drifting: those starts rose in every repeat (p95 0.23, 0.38, 0.48, 0.95 s) and Chat was slowest in the last too, so this neither blames nor clears "apart". The rule means both lanes of starts.

**What stands:** within one machine, pages apart removes about half of the slowdown where there is one, and Chat was not slower on average on any machine (0.95 to 0.99). It is the first change measured to do so. It doesn't bring the slower machines within 1.50× by itself. With one server the build misses on most of them: over trials 23 and 24 it passed 4 of 8 scored runs, 3 of 3 on Intel and 1 of 5 on AMD. Repeating until a fast machine comes up would be choosing the result, so the hour isn't started.

**Where the rest is (review 72).** With pages apart, a program outside the API was slowed as much as before, and the slowest pages no longer waited longer per question than it did. So the half that went was waiting inside the API's process. Most of what remains is waiting for database answers, in something both share: the database, its REST server or the machine; which one isn't known.

**What the rig adds.** In the scored burst on the AMD machines 1.37 to 1.48 of 4 cores were busy: the API's programs 0.50 to 0.55, the database side (Postgres, its REST server, the gateway, Docker) about 0.7, the load generator 0.04, the stand-ins at most 0.02. So what the API really shares its processors with is the database side; moving the load generator away would change almost nothing. In use, the API and its database run on different hosts. How much that sharing adds isn't known: trial 23's control couldn't settle it.

**Next: trial 25, which layer slows down.** The same run, plus one more reporter during the four unscored repeats. Every tenth of a second it asks for one row straight from Postgres, from its REST server and through the gateway, in changing order, makes an 8 KB write to disk, and notes how many wait for one of the REST server's connections. **Read as set now:** for each layer, how much later its answers come (p95) in the bursts with pages apart than in those repeats' idle parts, on the machines whose "apart" ratio is highest. The first layer, from the disk up, that carries at least half of the gateway's delay on at least three machines is the one to work on. If none does, that is what is written.

### Trial 25 (2026-12-29) · NOT PASSED (two of four missed) · every layer of the database side slows a little; none is the cause

[Run 52534326320](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52534326320) on `26115045`, tree `4afa4d4d`; the same product code as `6665f8df`. Every sample kept.

| Machine | Scored, one server (≤1.50×) | Quiet reads alone → in the burst p95 ms | Repeats, one server | Repeats, pages apart | Slowdown removed |
|---|---|---|---|---|---|
| 1, AMD 9V45 | 1.39 | 28 → 39 | 1.39, 1.45 | 1.28, 1.46 | 12% |
| 2, AMD 9V45 | **1.54** | 24 → 37 | 1.46, **1.54** | 1.44, 1.44 | 12% |
| 3, Intel | 1.45 | 31 → 45 | **1.59**, **1.62** | 1.35, 1.31 | 45% |
| 4, AMD 7763 | **1.78** | 45 → 80 | **1.98**, **1.89** | 1.45, **1.66** | 41% |

No failed request in any part, 313 runs started and kept, 36 approved changes made once each, every other mark met. All 16 repeats are complete and free of a source check. Chat's p95 to a useful answer with pages apart was 0.96 to 1.00 of that with one server; the busy workspace's starts were 0.98 to 1.15.

**Which layer.** How much later answers came at the 95th percentile in the bursts with pages apart than in the idle parts, in ms, and as a share of the gateway's delay. These are each way's whole delay, not a layer's own: roughly, each includes the ones before it, the disk aside (Postgres is reached through a published port, the REST server at its container's address):

| Machine | Disk write | Straight from Postgres | Through its REST server | Through the gateway |
|---|---|---|---|---|
| 1 | 0.23 (29%) | 0.29 (36%) | 0.49 (61%) | 0.80 |
| 2 | 0.35 (29%) | 0.48 (39%) | 0.81 (66%) | 1.22 |
| 3 | 0.15 (19%) | 0.35 (43%) | 0.43 (53%) | 0.81 |
| 4 | 0.93 (45%) | 0.85 (41%) | 1.52 (73%) | 2.07 |

The rule set before the run names the REST server: it is the first to pass half, on all four. **It isn't followed, because the rule was flawed: those shares are cumulative, so the REST server's includes Postgres.** Nor can one 95th percentile be subtracted from another to get a layer's own delay (review 73). Averages can be. For the outside questions that overlapped the slowest tenth of `/progress` reads with pages apart (140 rounds, all four machines):

| Way | Extra, mean ms | Added by this part |
|---|---|---|
| Straight from Postgres | 0.81 | 0.81 (40%) |
| Through its REST server | 1.45 | 0.64 (32%) |
| Through the gateway | 2.01 | 0.56 (28%) |

So no one layer to fix. The disk isn't it either (median extra 0.10 ms). A page that asks 18 questions one after another has 18 chances to meet a slow moment. Even a bare Postgres question slows, which would fit sharing one machine; not tested. The REST server's ten connections never ran out (at least two free at every look, no timeouts), but its "waiting" count was above zero in 19 to 36% of looks in those bursts, up to 5; whether that includes requests being served wasn't checked.

**Trials 24 and 25 together, within 1.50×:** one server 5 of 16 repeats; pages apart 12 of 16. Scored runs with one server, trials 23 to 25: 6 of 12. Neither arrangement is reliably within the limit on this rig.

**What that says about pages apart (review 73).** Its average was better on all eight machines, but by only 12% of the slowdown on the two newest AMD ones, against 28 to 54% on the others, and all four of its misses were on the older AMD types. It wouldn't have met trial 24's rule here either. It is the best change measured, not a fix by itself. It changes how production would run, so building it waits for the founder's answer. The hour isn't started: with 6 of 12 scored runs passing, the result would depend on which machine came up.

### A process that only answers page reads, built and off by default (2026-12-29) · access removal PROVEN on synthetic people before any scoring

The founder approved this as one bounded experiment on development (M3A step 1). Not a decision to run two processes in production.

**What it is.** The same build started with `GRAVITRE_SERVES=pages` (`backend/app/core/pages_only.py`). It answers seven listed reads (goals, goal progress, runs, approvals, notifications, their count, and the open notification connection) and says 421 to everything else. It uses the same routes, sign-in, access checks and database. It runs no background job, needs Redis and the setting that saves usage and charges together, and its database connection refuses every change in code. If a read carries on without a change it was refused, that partial answer isn't sent. Without the setting there is one kind of process, as before.

**A gap closed for the ordinary server too.** An open notification connection used to check access only when it opened. It now ends when its person loses access or their session is over, asks again before saying anything, and ends when access can't be confirmed.

| Check | Commit | Result |
|---|---|---|
| [Two servers and the page process](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52563422823) (artifact 18164335013) | `dc71ca4e`, tree `93f68061` | PASS, 28 of 28 |
| [Complete backend regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52561233768) | `9d3f0b99`, tree `14cb358b`; same product code | PASS |
| [Startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52561233743), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52561233901) | `9d3f0b99` | PASS |
| [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52561233730) | `9d3f0b99` | PASS |
| [First try of the two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52561233719) | `9d3f0b99` | FAIL, kept: an older step tried to close a removed teammate's page, which had already been ended. That step now checks that it has ended |

**What the proof shows.** Six pages gave the same values from both processes. Ten people, each removed through the main server, were refused on all six pages of the page process on the first try afterwards, and their open connections had ended in both by then, with nothing said on them. With Redis away, a removed person was refused at once and their open connection ended after 21.7 s. Someone let in meanwhile and then removed without either process being told was refused as soon as it was back in touch. Approve, start, chat, delete and unlisted reads got 421, and the waiting approval still waited. It ran no job and no read tried to change anything. Memory: 370 MB beside the main one's 1,307 MB.

**What it doesn't show.** One host, synthetic people. If the process that removes somebody can't write to Redis while the other is still in touch, the other isn't told: they could go on reading for up to 20 s, and an open connection would stay open but silent. A fallback after a payment event that clears remembered plan state isn't told to other processes (up to 30 s, there before). A failed lookup can end a platform administrator's connection. The website doesn't use this process: sending page reads to it, and to the main server when it is away, isn't built.

Reviews 74 and 75 (independent AI reviewer): rejected first, three faults fixed, then accepted.

### Trial 26, rule set before the run (2026-12-29) · the page server, as built, against one server

The founder asked for one bounded experiment. The process is built (`GRAVITRE_SERVES=pages`, off unless set) and access removal was proven on it first (above). Nothing about the product's default or production changes.

**What runs.** Four machines. Each runs the scored profile once **with the page server beside the main one**: page reads on the product's own list go to it, everything else to the main one. Then four repeats of the idle part and the burst on that same machine and data: page server, one server, one server, page server. Same build, data, documents, live Chat path, queue, worker, monitoring and load in both. The repeats are the matched comparison. The steady part and the recovery tests have no one-server counterpart on the same machine, so they are judged only against the fixed limits. How long the page process's own event loop was held isn't recorded. Both processes run throughout, so "one server" here also carries an idle second process. The product code differs from trials 23 to 25, so their results aren't pooled with these.

**What changes with it, stated beforehand.** Chat no longer gives way to pages, since they are in another process. The page process runs no jobs, never warms up AI or Voice, and has the setting on that saves usage and charges together, which a second process requires.

**What counts.** All eight repeats must be complete on every machine: no source check inside one, nothing sent over 0.1 s late, no failed request in its idle part or its burst, every run finished. An incomplete one, in either arm, means "not consistent". Only a job that stops before its first idle read may be replaced, and that is recorded with the reason. `scripts/ci/m2/page_server_verdict.py`, committed before the run, applies all of this and the points below.

**Consistent (go to the full hour) only if all hold:**
1. All four scored runs meet every mark, 1.50× and page p99 1.5 s included.
2. All eight repeats with the page server are within 1.50×, with page p99 at most 1.5 s (idle, quiet and everyone's reads), and every approved change was verified, and received by the app exactly once.
3. It does something: on every machine its mean ratio and its mean quiet p95 in the burst, in ms, are below one server's, and its mean idle p95 is at most 10% above one server's.
4. It was tested where it matters: at least two machines have a one-server repeat over 1.50×. If not, the result is "not tested where it matters" and the hour isn't started.
5. Nothing else pays for it. p95 over both bursts' samples together, page server over one server, per machine: first useful Chat reply (simple, evidence), answer to a start (busy workspace, others), a queued run's wait to begin (busy, others), approval to first step. For each, the mean of the four machines is at most 1.05 and none is above 1.10. Where the two differ by less than 20 ms (50 ms for Chat) it counts as 1.00.
6. The page server got every page read when it should and none when it shouldn't, was refused no change, ran no job and was asked nothing off its list, after the repeats too.

**Anything else is a miss**, one failing machine included, and a miss comes before "not tested where it matters". Then tuning this setup stops, and the next step is an environment where the API and the database are on separate hosts, as in production. Every run is reported. The short run doesn't qualify M3A either way. **A miss is the likelier outcome:** in trials 24 and 25 a second server for pages was within 1.50× in 12 of 16 repeats, and this asks for 8 of 8.

**Also measured, not judged:** at the very end the page process is killed and started again, to see how long page reads fail. Nothing sends them to the main server meanwhile; that isn't built.

Reviews 76 and 77 (independent AI reviewer): the harness and the first version of this rule were rejected, tightened, then accepted.

### M3A step 5: what only the platform's people can settle now shows in their notifications (2026-12-29) · code TESTED in CI; delivery to a real inbox and real devices OPEN

Held charges, refunds due, billing alerts and queue trouble went by email only. Each open one is now also saved through `emit_notification` for every platform administrator (`backend/app/services/operator_bell.py`), so it is told to their open devices, read and dismissed like any other notification. One notice per problem and person each time it opens; read when settled; dismissed ones stay dismissed; deleted when the person loses the role. The email goes first and is unchanged. Nobody else can read them: the routes and the table's rule both go by person.

**Limits.** It shows in the administrator's default workspace only; one without a workspace gets the email only. The wording isn't updated while it stays open. After losing the role a person can see theirs until the next check, five minutes later while that schedule runs. Clients are simulated; no email reached a real inbox.

**Correction:** the entry "one notification, the same on every device" lists approval notices without a stable identity as open. They have had one since "approval notices, memories and learning counts". Still open from that list: a proactive signal shown end to end on the full stack, and spoken notices (M3C).

Reviews 78 and 79 (independent AI reviewer): rejected twice, four faults fixed; the last fix was accepted in advance on condition of its test, which passes.

On `5028a522` (tree `222bbc8a`): [complete backend regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52566627602), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52566627614) and [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52566627600) PASS.

### Trial 26, result (2026-12-29) · NOT CONSISTENT, tuning this setup stops, no full hour

[Run 52565414937](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52565414937) on `8fdd1dc0`, tree `1c6dea0c`. Artifacts, machines 1 to 4: 18165328175, 18165288397, 18166776344, 18165828291. The job is green because the four scored runs met every mark; the rule above was applied afterwards with `page_server_verdict.py`.

**Every run, quiet p95 in the burst over idle (limit 1.50×), with the p95s in ms:**

| Machine | Scored, page server | Repeat 1, page server | Repeat 2, one server | Repeat 3, one server | Repeat 4, page server |
|---|---|---|---|---|---|
| 1, AMD EPYC 9V74 | 1.44 (39→56) | **1.55** (40→62) | **1.83** (41→75) | **1.78** (41→73) | **1.60** (40→64) |
| 2, Intel Xeon 8573C | 1.33 (43→57) | 1.45 (44→64) | **1.76** (45→79) | **1.89** (45→85) | 1.44 (45→65) |
| 3, AMD EPYC 9V74 | 1.40 (35→49) | 1.38 (37→51) | **1.78** (36→64) | **1.72** (36→62) | **1.57** (37→58) |
| 4, AMD EPYC 9V74 | 1.39 (33→46) | 1.44 (32→46) | **1.71** (34→58) | **1.69** (35→59) | **1.56** (34→53) |

Within the limit: scored 4 of 4, page server repeats 4 of 8, one server 0 of 8. Page p99 was at most 0.158 s anywhere (limit 1.5 s). The same arrangement passed all four scored runs and only half its repeats, so one short pass isn't proof of consistency.

**The rest, scored runs, machines 1 to 4.** Useful Chat reply p95: simple 2.42, 2.44, 2.77, 2.50 s; evidence 5.12, 5.16, 5.63, 5.35 s. Queued run begins p95: busy workspace 0.14, 0.15, 0.37, 0.25 s; others 0.23, 0.17, 0.24, 0.24 s. Approval to verified result p95 0.64, 0.63, 1.13, 1.00 s. No failed request in the steady part or the burst. All 20 approved changes in each repeat were verified and received exactly once. With the worker killed, its run finished in 60 s. With the page process killed, page reads failed for 12.7 to 16.6 s until it was back, while the main server went on answering. It was started again at once, so that is start-up time only; a real host must notice first.

**What the page server cost, p95 over one server's, machines 1 to 4** (at most 1.05 on average, 1.10 on any):

| | 1 | 2 | 3 | 4 |
|---|---|---|---|---|
| Useful Chat, simple | 0.95 | 0.95 | **1.13** | **1.16** |
| Useful Chat, evidence | 0.98 | 0.98 | 1.04 | **1.12** |
| Start answered, busy | 1.00 | 1.00 | **1.78** | **2.48** |
| Start answered, others | 1.00 | 1.00 | **1.17** | **1.93** |
| Queued run begins, busy | 1.00 | 1.00 | **2.02** | **2.00** |
| Queued run begins, others | 1.00 | **1.23** | **1.80** | **1.31** |
| Approval to first step | **1.23** | 1.00 | **2.09** | **1.63** |

**What it says.** The page server made page reads less slow on every machine, by 13 to 21% in ms (rounded p95s, mean of two repeats), and didn't slow the idle part. It didn't keep them within the limit, and on two machines Chat and job starts were slower with it. On those two the last repeat, with the page server, carries most of that cost; the first one, also with it, was close to one server on Chat and most delays but already slower on a few (machine 4: approval to first step 0.190 s against 0.110 and 0.137, start answered for the busy workspace 0.129 s against 0.098 and 0.082; machine 3: queued run begins for others 0.306 s against 0.220 and 0.228). So part of it may be something that happened late on those machines rather than the page server. The rule counts it either way, and it isn't being rerun.

**Decision by the rule.** The page server stays in the code, off by default, and isn't adopted. No more tuning or trials on this setup. M3A stays NOT QUALIFIED.

### The next step for speed: the API and the database on separate machines · DEFERRED / NOT PASSED, not rented (founder, 2026-12-29)

**Is there one already? No.** The delivery records name one hosted test project, Acceptance, which mustn't be repurposed. The founder's earlier direction was no paid staging environment, so this needs a new decision.

**What it answers.** Every trial so far ran the API, the database, the worker and the load on one shared four-core machine. Production runs the API and the database on separate hosts. Whether the slowdown comes from sharing isn't known. The test asks two things: does today's single server meet the limits when laid out like production, and is that because of the layout.

**Smallest test.** Today's single API server only; the page server isn't part of it. Same build, data, workload, limits and evidence as trial 26.
- *Apart:* four fresh sets of three rented machines in one region: database (the same local Supabase stack), API with Redis and worker, and load. Each runs the scored profile once, then four repeats of the idle part and the burst.
- *Control:* the same on **one** rented machine of the same type, four times. Without it a better result could be the processor and not the layout.
- *Beside every ratio:* the added ms (burst p95 less idle p95) and the measured round trip between the machines. A page asks about 18 questions one after another, so distance to the database slows the idle part too, and the ratio can fall while the burst adds just as much. A ratio that improves only that way isn't called a fix.

**Rule, set now.** *Pass:* on all four sets apart, the scored run meets every mark, and all four repeats are complete as in trial 26, within 1.50× and with page p99 at most 1.5 s. Then the approved full hour runs on the same layout. *Anything else* is a miss: no hour, no tuning there, and the founder gets every run. The control decides nothing by itself; it says how much the layout explains. A pass is for this layout; production's API size and region aren't matched, and the hosts differ.

**Before anything is rented:** splitting the test across machines is written and checked here first, since it now assumes one machine throughout. A dry run of the split comes first on the machines, before any counted run.

| Option | About | For | Against |
|---|---|---|---|
| **A. AWS virtual machines** (c7i.xlarge, 4 vCPU, not burstable, listed at $0.1785 an hour each) | $0.54 an hour for three. About 4 hours for the sets, 3 for the control, 2 for the hour, and retries: $5 to $8 plus disks and traffic. Limit proposed: $25 | Same stack as the trials, gone afterwards | Not the hosts production uses; needs an AWS account and limited access |
| **B. A temporary Supabase project and Railway service** | Supabase XL listed at $0.2877 an hour, Railway $20 per vCPU and $10 per GB a month, and a machine for the load: about $12 without any plan fee. Limit proposed: $50 | The same providers as production | More work, every migration applied to a new hosted project, sits beside production in the same accounts |

**Terms for A.** One region (us-east-1 unless the founder prefers another), a private network between the three with nothing open to the public beyond the access the test needs, the founder holding the account and giving time-limited access that can only make and delete these machines, no secrets in this repository, synthetic data only, and a listing afterwards showing nothing is left. A budget alert doesn't stop spending, so every machine shuts down and deletes itself after four hours whatever happens, and no more than three run at once: $25 can't be reached by forgetting one.

Recommended: A. Prices are from search results on 2026-12-29 (AWS from a third-party list), not from a bill, and are confirmed before anything is rented.

Review 80 (independent AI reviewer): trial 26's numbers recomputed from the raw evidence and accepted, one sentence corrected; the first version of this plan rejected, and the control, the added ms, the single arm, the rule and the spending limit come from that.

### M3A step 5: a source that stops working, one notice for its admins (2026-12-29) · PROVEN on two servers with simulated devices

**Found while tracing it.** The "Source needs attention" notice in Chat's guidance could never be made: it needed a signal of a kind nothing produces. It is removed; the suggestion in Chat stays. The one that does run is `notify_source_attention`, told by the source check to owners and admins. It is now the only one.

**What changed.** One ID per source, person and time it fails, so two servers or a check cut short tell nobody twice. Told at the second failed check in a row, before the state is saved, and tried again if nobody could be told. Marked read on every good check and when the source is deleted. Sources already failing when this is released aren't told again.

**Two faults in the check itself.** A source where nothing answers stayed on "syncing" with no notice, and one that answered with an error (HTTP 5xx, a refused key) was saved as connected. Both are now failing. A fault in our own database while looking up a linked connector leaves the source as it was. After release, sources that were wrongly shown as connected will show as failing at their next check; no stored state is changed by a migration.

**Limits.** If a good check lands between two overlapping failed ones, an admin can hear twice. If a slow failed check saves after another server's good one, a failure that then goes on isn't told until a good check; the Sources page still shows it. If one admin's notice can't be saved and another's can, the first isn't tried again. A source checked rarely is told about one interval later. A person who switched the bell off for this gets no live message, but the notice is still saved in their list.

Reviews 81 and 82 (independent AI reviewer): rejected with three faults, all fixed, then accepted.

**Result on `bb7ae3bb`, tree `0470dd4e`:** [two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52574885246) PASS, 33 of 33 (artifact 18169321168); [complete backend regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52574885104), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52574884832), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52574884781) PASS. A working source said nothing. Failing, it was told once to the owner's two devices and saved once for each admin, also when both servers told it at the same moment after a simulated stop. A member, another workspace and an admin with the bell off for it heard nothing live. Working again, it was read on both devices; the second failure was told anew, and deleting the source settled it. The run also repeats the page process's access proof on this commit.

**Still open in step 5:** a notice on real Web, Desktop and phone devices, speech (M3C), email in a real inbox, and an operator problem shown on the full stack (tested on stand-ins and a real local database so far).

### M3 without spending: load gate deferred, engineering goes on (2026-12-29)

**Founder's decision** (`bf30bb58`, Master Plan): M3 can be certified for synthetic engineering at zero added cost. The split-host test isn't rented, the page server stays off and trial 26 stays NOT CONSISTENT.

**Is there an environment that could run the load test for free? No.** Checked: this session's cloud environments (two, one container each); the workflows (every one uses GitHub's shared runners, except one for Voice hardware); the hosting accounts' database projects (production, Acceptance and one paused project of the same paid account). Nothing isolated has the API and the database on separate hosts. A free runner's job is one machine, and two jobs can't reach each other.

| Gate | State | Criteria, unchanged | Owner | How to run it |
|---|---|---|---|---|
| API and database on separate hosts, four sets | **DEFERRED / NOT PASSED** | The rule under "The next step for speed", above | Integration; Cesar approves the place | That plan, after a separately approved deployment or budget |
| Full 60 minutes at the launch load, quiet p95 at most 1.50× | **DEFERRED / NOT PASSED**, never started | All approved marks | Integration | `run.sh launch 60`, once the short runs are consistent |

### M3A: is the engine faster than where M3 started? Rule set before the run (2026-12-29)

**What is compared.** `0d95fd0a`, the build M2 was certified on, against this commit's API, on the same machine with the same database, queue, separate worker, documents, clock and stand-in delays (`scripts/ci/m2/before_after.py`, workflow `m3-before-after.yml`). Four free CI machines; on each the builds take turns, twice each, in the order after-before-before-after or the reverse. Each turn restarts the API, warms it, and times two minutes of pages alone, two of steady work and two of the burst (200 runs of one workspace, 50 people's work doubled). Twenty-four changes in each of the last two are followed from the moment the approval is sent until the first person's session can read the verified result (asked ten times a second; no browser).

**Rule.** For each time a person waits for, p95 of the build's turn over p95 of the turn beside it: eight pairs. *Faster* is seven of eight pairs lower and the median at most 0.90. *Slower* is the reverse. *The gain passes* if page reads beside the busy workspace and approval to result shown in the burst are both faster, no listed time is slower or has under 20 good samples, and this commit's turns have no error over the approved rates, no unanswered chat, no lost or extra run, change or charge. The rule is applied by `before_after.py` to the four evidence files; a green CI job is not a pass. Everything else is reported as it comes, Chat included.

**Known limits.** The older build runs on today's database changes. Without a chosen agent its Chat doesn't find shared documents, so this commit does more work there; both counts are in the evidence. The older build's scheduled source check is known to hold every page for 4 to 5.5 seconds, once in five minutes (trial 19); this one's doesn't. The turns are timed so that check falls in the steady part and never in the burst or the pages alone, where it would decide the result by itself; a turn where it does is a fault. So the older build's steady times carry that known fault. A gain here is no capacity result and doesn't touch the 1.50× gate, which each machine's scored profile still judges.

### Two free checks on `315aa355`, tree `86fceb51` · 2026-12-29 · both PASS

Harness only; the product code is still `bb7ae3bb`.

| Check | Result | What it shows | What it doesn't |
|---|---|---|---|
| [Speed scorecard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52594620525) | PASS, 7 of 7 | Routed questions: p50 1.056 s and p95 1.078 s alone; 1.096 s and 1.173 s beside a busy workspace. No step failed | Stand-in providers; 25 questions per case |
| [Two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52594620281) | PASS, 37 of 37 | An operator's problem is told once on each of their devices, on both servers. No customer or workspace admin hears of it. Settled, it asks for nothing; opened again it is news, and it follows the role | Simulated devices. No real inbox, phone or signed Desktop |

**Before and after:** [52596402862](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52596402862) on `0d93752f`, tree `35715215`, ran; the result is below.

### M3A before and after, first run · 2026-12-29 · THE RULE PASSES; the 1.50× limit doesn't

[52596402862](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52596402862) on `0d93752f`, tree `35715215`, against `0d95fd0a`. Four machines, 16 turns, eight pairs. All 18 listed times are faster in the median by a tenth or more, and none is slower. This commit's turns have no fault. The four jobs are red, for the two reasons below; the comparison's rule doesn't depend on them.

p95 in seconds, lowest to highest of the eight turns, stand-in providers:

| What a person waits for | Before | After | Median ratio |
|---|---|---|---|
| Page read, others busy | 0.19 to 4.49 | 0.05 to 0.09 | 0.11 |
| First useful reply, simple, burst | 3.16 to 27.98 | 2.34 to 3.32 | 0.41 |
| First useful reply, evidence, burst | 6.16 to 46.91 | 4.91 to 6.92 | 0.46 |
| First useful reply, simple / evidence, steady | 2.37 to 3.38 / 5.31 to 8.29 | 2.24 to 2.81 / 4.71 to 5.54 | 0.89 / 0.83 |
| Approval to first action, burst | 0.18 to 2.72 | 0.12 to 0.44 | 0.32 |
| First action to verified result, burst | 3.17 to 3.81 | 0.49 to 1.13 | 0.17 |
| Approval to result shown, burst | 3.09 to 7.86 | 0.66 to 1.46 | 0.20 |
| Other workspaces' queued job starts, burst | 4.20 to 4.74 | 0.15 to 0.39 | 0.05 |
| Busy workspace's own job starts, burst | 0.14 to 1.29 | 0.12 to 0.94 | 0.79 |
| Page read, idle | 0.044 to 0.055 | 0.032 to 0.040 | 0.74 |
| Complete reply, simple / evidence, burst | 3.83 to 33.24 / 7.03 to 52.83 | 2.90 to 4.22 / 5.44 to 7.84 | 0.42 / 0.44 |
| Complete reply, simple / evidence, steady | 3.04 to 4.58 / 6.24 to 8.98 | 2.81 to 3.59 / 5.21 to 6.24 | 0.85 / 0.82 |

**What didn't improve, or only a little.** A Chat reply without load is about a tenth to a sixth quicker: most of it is the model's own time, which M3B looks at. One of eight pairs had a slower approval to first action in the steady part (0.17 to 0.22 s). Database statements are about the same (120,000 in a burst); the API uses 30 to 40% less processor time in the burst.

**Same work?** Both builds answered every chat (150 a turn), with the same number of model calls, and made every approved change once: 78 of 78 a turn, 308 runs a turn, none lost or extra. The older build keyed its run charges at random, so they can't be tied to their run; M3 fixed that in `20867a4b`, and this commit's turns have none like it. Documents: both builds find shared ones; this commit carried them in more of its model requests (350 a burst, against 250) and applies the access rule. The "Known limits" above say the older build doesn't find them without a chosen agent. That was wrong; the rule itself is unchanged.

**The 1.50× limit is still NOT PASSED.** In each machine's scored short profile the slowdown was 1.88, 1.36, 2.00 and 1.24. In the comparison's heavier burst it was 1.54 to 2.21 for this commit and 4.3 to 101 for the older one.

**The other red check was the test's.** It expected admins to hear of a broken source at its first failed check; since `bb7ae3bb` they hear at the second, and the short run holds only one. It now expects nobody after one and every admin after two. The [two-server test](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52594620281) shows the notice itself.

**Two copies of runs and of the audit trail (ECO-014, DEC-007, DEC-008, DEC-019), compared on all four machines after the scored part.** Runs: 338 of 338 have their copy, and status, approval, end and error agree. Steps: 313 of 413 have theirs and agree; 100 had none, which would be four in each of the 25 workspaces. No code in the API or the website reads the step copy. Next run says which runs they belong to. Audit: every entry with a person and a resource is in both, except `goal.inputs_confirmed`, 25 of 25. The database function writes it to `audit_events` only, and the Audit page and its export read `audit_logs`, so **a person confirming a Goal's inputs never showed there**. Eight such acts exist: seven the database records, and a waived Nexus review. Fixed for new acts by the migration `20261230155000_audit_copy_of_database_acts.sql`, tested on a real Postgres; older acts aren't added after the fact. Left out on purpose: `voice.acoustic.*`, unvalidated signals from a person's voice; showing them is a privacy decision. Copied acts aren't sent to a customer's security log export, and never were. Before release: read the hosted `audit_logs` columns, because a failed copy also undoes the act. Scheduled source checks have no person, so they are in `audit_logs` only, by design.

**What this may be used to claim.** Typed Chat, page reads, approved changes and queued jobs, in tests, against the build M3 started from. Not Voice and not the time to a ready plan: those are measured on the new build only. Stage times are the new build's only. An independent AI reviewer applied the rule to the evidence and got the same result (review 94).

**Next.** One pinned candidate, with the same rule and every other M3A proof on it: regression, startup, static, website, accessibility, Voice to Web, browser Voice, scorecard, two servers, restart and crash billing, deletion and restore, rollback to `20867a4b`, and this comparison. Then the 43 findings against that commit and the independent review. The 1.50× limit stays NOT PASSED on it unless every short run meets it; whether M3A's engineering part can be accepted with that open is Cesar's decision. Rollback is proven to `20867a4b` only.

### M3A candidate `7ef02673` · 2026-12-29 · NOT PASSED: one of four machines misses the 1.50× limit

Commit `7ef0267373a5d71519c01681a05e219c7df4831a`, tree `f0f13a98249d9c750d96d06aede6a47eb27aaa5e`. Two results, kept apart.

**1. The short load limit: NOT PASSED.** [52615818857](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52615818857). A quiet workspace's page reads, alone and beside the burst. Every machine must be at or under 1.50×.

| Machine | Processor | Idle p95 | Burst p95 | Slowdown | p99, idle → burst | |
|---|---|---|---|---|---|---|
| 1 | Xeon 6975P-C | 29 ms | 41 ms | 1.414 | 31 → 69 ms | met |
| 2 | Xeon 6975P-C | 27 ms | 39 ms | 1.444 | 30 → 71 ms | met |
| 3 | EPYC 9V45 | 31 ms | 41 ms | 1.323 | 37 → 55 ms | met |
| 4 | Xeon Platinum 8573C | 41 ms | 72 ms | 1.756 | 46 → 107 ms | **missed** |

Every other check passed on all four. The candidate before it, `b7967c42`, missed on all four (1.54 to 1.87). Both sets stay in the record. The 60-minute run was not started. M3A stays open.

**2. Faster than where M3 started: the rule PASSES.** Against `0d95fd0a`, eight pairs. 16 of 18 times are clearly faster and none is slower. Two show no clear difference: the first useful reply to a simple question under steady work (0.92), and the busy workspace's own job starts (0.91). p95 in seconds, lowest to highest turn:

| What a person waits for | Before | After | Median ratio |
|---|---|---|---|
| Page read, others busy | 0.17 to 1.01 | 0.04 to 0.09 | 0.22 |
| First useful reply, simple / evidence, burst | 2.84 to 9.48 / 5.72 to 18.23 | 2.29 to 2.61 / 4.79 to 5.28 | 0.75 / 0.79 |
| Approval to first action, burst | 0.15 to 0.76 | 0.10 to 0.18 | 0.58 |
| First action to verified result, burst | 3.10 to 3.78 | 0.46 to 0.63 | 0.15 |
| Approval to result shown, burst | 2.58 to 4.87 | 0.64 to 0.85 | 0.20 |
| Other workspaces' queued job starts, burst | 4.14 to 4.26 | 0.14 to 0.21 | 0.04 |

These are times at the API, with stand-in providers. They are not a rendered page, not spoken audio, and not real model time. Same questions, model calls and changes: every chat answered, 900 model calls a burst in both builds, 78 of 78 approved changes made once a turn, no charge fault on this commit (the older build's are explained above). In this commit's Chat turns, the restricted test document went only into requests for people allowed to read it. Other ways to open a document were not measured here.

**Safety and recovery on the same commit, all passed:** [two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52615818801) 37 of 37, [restart and crash billing](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52615818832) 16 of 16, [deletion and restore](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52615818915) 15 of 15, [rollback](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52615818918) 16 of 16 (to `20867a4b` only), [browser Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52615818993) 10 of 10, [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52615819011) 12 of 12 journeys, [accessibility](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52615818935) in 4 of 4 browsers, [speed scorecard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52615818994) 7 of 7, [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52615818954), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52615818951), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52615818891) and [web regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52615818927). The backend run says `ENGINEERING_QUALIFIED`, and its overall `passed` stays false because the four provider sandbox cases wait for production.

### M3A candidate `fbcf837f` · 2026-12-30 · NOT PASSED: two of four machines miss the 1.50× limit

Commit `fbcf837fb7a2200388937f33eb0bcb499e0ed268`, tree `75983fc6c175f5efc8dbdf1ff04e32ba0b968a5b`. Code reviewed before the push (reviews 100, 102 and 103, by an AI reviewer started by this session; 100 was a rejection, corrected before the push). Three results, kept apart.

**1. The short load limit: NOT PASSED.** [52635953572](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953572). Every machine must be at or under 1.50×.

| Machine | Processor | Idle p95 | Burst p95 | Slowdown | p99, idle → burst | |
|---|---|---|---|---|---|---|
| 1 | Xeon 6975P-C | 34 ms | 41 ms | 1.21 | 35 → 61 ms | met |
| 2 | EPYC 9V74 | 33 ms | 42 ms | 1.27 | 37 → 59 ms | met |
| 3 | EPYC 7763 | 38 ms | 63 ms | 1.66 | 41 → 106 ms | **missed** |
| 4 | Xeon Platinum 8573C | 41 ms | 66 ms | 1.61 | 45 → 108 ms | **missed** |

It is the only one of 20 checks that failed, on machines 3 and 4. The 60-minute and split-host tests were not started: **DEFERRED / NOT PASSED.** M3A stays open.

**2. Faster than where M3 started: the rule PASSES.** Against `0d95fd0a`, eight pairs: 18 of 18 times clearly faster, none slower, no fault on this commit. (The older build's turns show the charge faults explained above.) p95 in seconds, lowest to highest turn:

| What a person waits for | Before | After | Median ratio |
|---|---|---|---|
| Page read, others busy | 0.18 to 1.20 | 0.05 to 0.09 | 0.10 |
| First useful reply, simple / evidence, burst | 2.92 to 10.95 / 5.86 to 20.64 | 2.33 to 2.65 / 4.06 to 4.72 | 0.40 / 0.37 |
| First useful reply, simple / evidence, steady | 2.35 to 3.02 / 5.50 to 6.33 | 2.28 to 2.40 / 3.93 to 4.16 | 0.87 / 0.68 |
| Approval to first action, burst | 0.16 to 0.86 | 0.12 to 0.22 | 0.29 |
| First action to verified result, burst | 3.18 to 3.63 | 0.49 to 0.77 | 0.18 |
| Approval to result shown, burst | 2.80 to 5.43 | 0.68 to 0.99 | 0.22 |
| Other workspaces' queued job starts, burst | 4.14 to 4.38 | 0.15 to 0.25 | 0.05 |

Times at the API with stand-in providers: not a rendered page, not spoken audio, not real model time. Every chat was answered and 78 of 78 approved changes were made once a turn, in both builds. A burst took 800 model calls, against 900: that is the work saved, not work skipped. In the scored runs, on each machine: 313 of 313 runs kept, 36 approved changes with one receipt each, no charge fault, nothing seen from another workspace. In this commit's Chat turns, the restricted test document went only into requests for people allowed to read it; other ways to open a document were not measured here.

**3. The speed scorecard, against `7ef02673`.** [52635953881](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953881), 7 of 7. Medians, nobody else busy; 20 questions each, 6 approved goals. One machine each, not taking turns, so small differences prove nothing.

| | `7ef02673` | `fbcf837f` | Reading |
|---|---|---|---|
| Useful text that needs documents | 4.01 s, 11 model calls | 3.24 s, 9 model calls | **Faster**; the calls explain it |
| Useful Voice audio that needs documents | 3.20 s, 7 model calls | 2.40 s, 5 model calls | **Faster**; the calls explain it |
| Useful simple text | 1.53 s, 5 model calls | 1.58 s, 5 model calls | **Not faster** |
| First action to verified result | 2.49 s | 2.60 s | **Not faster** |

In both, the number of model calls is the same. For simple text the database calls are nearly the same too (126 and 125), and each took about 30% longer; approved work has no database figures. That fits a slower machine, but isn't proof. Part of the gain in the first two comes from six reads of Gravitre's own records whose definitions are now sent whole; a workspace asking mostly about connected apps would gain less.

**Why machines 3 and 4 miss.** In the slowest tenth of page reads on machine 3, 33 ms are added, and 21 of them are waits for database answers: 1.2 ms a call becomes 2.6, about 17 times in a row. Asked from outside the API, the database's median hardly moves (2.2 to 2.4 ms), but its p95 rises from 2.8 to 4.0. Two causes fit: a page waiting for its turn in the one Python process that Chat is using, and the database being slower at the same moments. How much is each isn't measured; trial 14 found the first is at most part of it. Machine 4 shows the same pattern, and full memory cleanups also stopped it for 177 ms in its burst, 71 ms at the longest. Compared with earlier builds on the same processor, EPYC 7763 went from 1.81 to 1.88 down to 1.66, and Xeon 8573C from 1.76 to 1.61, one run each on this build. Machine 1's better ratio comes mainly from a slower idle part, not a faster burst.

**What was considered next, and not run.** In one 90-second recording of the burst (local, build `7ef02673`), no one thing dominates: the database client is on the stack in about a third of the samples, spread over many small calls. A chat makes about 39 or 83 exactly repeated database calls. By our reading, about 9 or 12 can be shared without touching permission, billing, model-policy or conversation-state reads. We estimate that at 1 to 2% of the processor work (their share of the calls times the client's share of the samples); it wasn't measured. Tried earlier and not repeated: a shorter thread switch (no difference), a second API process (no gain in trial 14, which compared different machines), and a server for pages (reads 13 to 21% less slow, but 4 of 8 repeats within the limit, and Chat and job starts slower on two machines; not adopted). **None of the small corrections looked at is expected to bring the slower machines under 1.50×.** That is a judgement; none was run on this build.

**Memory, because full cleanups now run less often.** On the two slower processors the API used more after the scored run than earlier builds did: 1,498 against 1,396 to 1,432 on EPYC 7763 (66 to 102 MB), and 1,506 against 1,439 on Xeon 8573C (67 MB, one earlier run), and no more on the other two. A local test, five two-minute bursts in a row for each setting, every chat answered:

| Rounds between full cleanups | Peak in bursts 1 to 5, MB | Stopped by full cleanups, ms a burst |
|---|---|---|
| 10, Python's own | 1161, 1178, 1218, 1235, 1246 | 590 to 1184 |
| 50, this commit | 1190, 1209, 1249, 1262, 1271 | 152 to 321 |
| 25 | 1177, 1201, 1245, 1251, 1256 | 271 to 547 |

The rarer cleanup costs 25 to 31 MB here and the gap doesn't widen; it started 7 MB higher, and each setting ran once, in order, on a growing database. Memory grows by about 80 to 85 MB over the five bursts with **every** setting, less each time from the third on, and doesn't fall in the minute after. The objects Python's collector tracks rise once, from about 53,000 to 86,000 in the third burst with 10 or 50, and then stay level, so a steady pile-up of those doesn't explain it. Strings, buffers, caches and memory the allocator keeps aren't counted and aren't ruled out; what it is isn't known, and ten minutes can't show an hour. The comment in `memory_cleanup.py` says "a few megabytes" and is wrong. The next code change uses 25, which ended 10 MB above Python's own setting and stops the server for about half as long, and corrects the comment.

**Safety and recovery on the same commit, all passed.** These ran with the default Chat settings, live path off; the load run and the scorecard had it on. [two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953517) 37 of 37, [restart and crash billing](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953564) 16 of 16, [deletion and restore](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953522) 15 of 15, [rollback](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953610) 16 of 16 (to `20867a4b` only), [browser Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953551) 10 of 10, [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953574) 12 of 12 journeys, [accessibility](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953658) in 4 of 4 browsers, [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953748), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953721), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953772) and [web regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52635953659). The backend run says `ENGINEERING_QUALIFIED`; its overall `passed` stays false because the four provider sandbox cases wait for production. Both audit stores agree on all four machines, except the 50 scheduled source checks kept in one by design. The two-server run includes the shared notifications, with simulated devices.

### M3A candidate `f0cc196a` · 2026-12-30 · NOT PASSED: one of four machines misses the 1.50× limit

Commit `f0cc196abc1f469eefbfdcaa4704d8bd084b6c6e`, tree `14f54485b1bc5ab60029e717aaf7df46e02d1fd2`. Two changes together, so their effects can't be told apart in the four-machine run: Goal and Approvals ask related questions as one (17 to 11 and 15 to 8 database calls on one local database, identical answers), and full memory cleanups come every 25 rounds, not 50.

**1. The four machines.** [52661693593](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693593), artifacts 18206772581, 18207735641, 18206988249, 18206039067. Read p95 in milliseconds, original workload and limits.

| Machine | Processor | Quiet to burst p95 | Ratio, limit 1.50 | p99 quiet / burst | API memory, MB |
|---|---|---|---|---|---|
| 1 | EPYC 9V74 | 26 to 33 | 1.27 | 28 / 54 | 1,423 |
| 2 | Xeon 6975P | 27 to 33 | 1.22 | 29 / 47 | 1,336 |
| 3 | EPYC 9V74 | 26 to 43 | **1.65, missed** | 30 / 65 | 1,440 |
| 4 | EPYC 9V45 | 24 to 33 | 1.38 | 36 / 46 | 1,441 |

Machine 3 missed a second limit: one of 15 approved runs took 3.72 s to begin (limit 2 s; typical 0.06 s). Every other check passed on all four machines, and the separate before-and-after comparison was faster on 18 of 18 measures. Three passes don't cancel a miss: the short gate stays **open**. Load testing stopped here, as directed.

**What is known about machine 3.** The baseline build was far slower there too, so the machine was slower that hour. The whole machine used 1.15 of 4 cores, the API 0.43. Memory cleanups held the API five times, 69 ms at most, much as on machine 4, which passed, so they don't explain the difference by themselves. Database writes weren't timed one by one, so a slow disk fits the late run start but isn't proved.

**2. The other checks on the same commit: 11 of 12 passed.** [Backend regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693684) 24,672 cases and 14 partner-billing cases, none skipped (four live-provider cases stay deferred); [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693552), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693572), [web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693563), [accessibility](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693589), [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693678), [deletion and restore](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693633), [restart](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693599), [rollback](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693719) (to `20867a4b` only), [browser Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693607), [speed scorecard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693574).

**Failed: [two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693714).** 15 steps passed, then `a_working_source_says_nothing`; the steps after it never ran. Cause: the test marks a connector active without signing it in, and the product's own once-a-minute watch rightly marked it down between the test's two lines. Reproduced locally; with the test corrected, its five source checks pass even when the watch is made to run at that moment. The correction isn't on this commit, so the check stays **failed** here until it runs again.

**Still open.** Restart, rollback, deletion, two servers, browser Voice and Voice to Web ran with Chat's live path off; production has it on, so they are owed with it on before any M3A certification. API memory grew by 79 to 85 MB over five local bursts with every cleanup setting and the cause isn't known; it matters for the deferred 60-minute test. The 43 findings keep the dispositions recorded for `fbcf837f`; none is closed by this run.

**3. What came next: Chat's repeated reads, checked locally only.** The change isn't on this commit. Within one question, a record already read is reused; permission, approval and billing checks still ask every time, and the change itself keeps nothing for the next question. On one local database a simple question went from 94 and 97 database reads to 78 and 81, and one that needs documents from 175 and 179 to 133 and 139. With writes, which didn't change, that is 146 and 149 calls to 130 and 133, and 256 and 259 to 213 and 220. Answers are the same.

The same burst, builds taking turns on one local machine, every chat answered:

| Turn | Build | Quiet to burst p95, ms | Ratio | p99 burst, ms | Useful reply p50, simple / documents, s |
|---|---|---|---|---|---|
| 1 | with the change | 38 to 44 | 1.158 | 55 | 2.279 / 4.145 |
| 2 | `f0cc196a` | 40 to 51 | 1.275 | 66 | 2.280 / 4.115 |
| 3 | with the change | 48 to 49 | 1.021 | 62 | 2.237 / 4.065 |
| 4 | `f0cc196a` | 42 to 48 | 1.143 | 60 | 2.261 / 4.074 |
| 5 | with the change | 37 to 44 | 1.189 | 54 | 2.215 / 4.001 |
| 6 | `f0cc196a` | not finished: the script's 30-minute limit ended it | | | |

Fewer database calls is proved. Faster isn't: the ranges overlap, turn 3's low ratio comes from a slower quiet period, and Chat itself is no quicker. Memory is about the same (1,173 to 1,199 MB). Nothing here says whether machine 3 would now pass.

**Decision, 2026-12-30.** The founder directed M3B and M3C engineering to start while M3A stays **open**. The 1.50× limit isn't waived. M3 can't be certified until one exact final commit passes the short gate on all four machines, the two-server check, the recovery and safety checks with live Chat on, the full regression and independent review.

### M3B and M3C, first build `e62b16d6` · 2026-12-30 · INTEGRATED and TESTED, phases still OPEN

Commit `e62b16d64f67a08dfcd4a05a02ab9f613a00369f`, tree `5cb98c62c2c202422d149e51245b7e25234b9e8d`. All nine checks passed on it:

| Check | Run |
|---|---|
| Backend regression (12 parts) | 52681130822 |
| Backend static, startup | 52681130741, 52681130703 |
| Web regression and build | 52681130687 |
| Accessibility | 52681130712 |
| Voice to Web journeys (12) | 52681130834 |
| Voice in the browser | 52681130719 |
| Two servers (37 checks) | 52681130796 |
| Speed scorecard (7 checks) | 52681130821 |

What it adds: a plain question about a Goal is answered from its saved record; Chat repeats fewer database reads; Voice can open
with one update for people who turn that on; Chat's progress words follow the saved state.

Scorecard, synthetic, one machine, live Chat on, 20 tries of each question, none lost. Median / p95 in seconds; calls are medians:

| Question | First useful, alone | Complete, alone | First useful, beside a busy workspace | Model calls | Database calls |
|---|---|---|---|---|---|
| How is my Goal doing? | 0.061 / 0.067 | 0.509 / 0.515 | 0.099 / 0.105 | 1 | 47 |
| Simple | 1.533 / 1.552 | 2.056 / 2.075 | 1.576 / 1.618 | 5 | 124 |
| Needs documents | 3.621 / 3.637 | 4.092 / 4.114 | 3.722 / 3.746 | 10 | 204 |
| Voice, needs documents (useful audio, server side) | 2.281 / 2.301 | 3.635 / 3.655 | 2.304 / 2.407 | 5 | |

The document question in this scorecard is a new one, so its row isn't comparable with earlier scorecards. The Goal question used to
take the document route. Beside a busy workspace it is 1.6 times slower, by 0.04 s; this lane has no agreed limit and isn't the
quiet-workspace check, which stays where `f0cc196a` left it: NOT PASSED.

Still open for M3B and M3C: the joined ticket journey, the simple and document questions' remaining model calls, a measured business
signal for the Voice opening, real microphone, speaker and device results. These runs cover this commit only, not anything after it. Nothing here closes a finding or certifies a phase.

### M3B and M3C, second build: one joined ticket journey · 2026-12-30 · IMPLEMENTED, PROVED WITH A REAL BROWSER on the third build

Result on `2fd93da9` (tree `21368207`): static 52695667747, startup 52695667746, browser Voice 52695667656, web 52695667715,
accessibility 52695667755 and backend 52695667671 passed. In Voice to Web 52695667669 the `joined` row FAILED: its eight Voice and
typed checks passed, then the browser found no website, because `run.sh` starts it only for the rows it names and `joined` was not
one. A setup fault, corrected in the third build. The website half of this journey has not yet passed in a real browser.

The commit that adds this entry. New journey `joined` in `m2-voice-web-recovery.yml`, live Chat on: ask by Voice for the wrong Goal,
correct it, lose the connection, hear the question again, say yes, carry on typing, approve on the Web while the ticket app is slow,
and read the same finished run everywhere. Before the push it passed 15 of 15 locally with live Chat on and off, with a script in
place of the web pages; the real browser result will be recorded here when its run ends.

Faults the journey and the reviews found, fixed here:

- The guard against made-up numbers hid Gravitre's own approval questions when they held a figure.
- "No, start the other one" repeated the old question or got stuck; a refused or replaced Goal kept waiting.
- A spoken yes now needs the exact question it answers. A typed yes with nothing waiting is asked first, so it can't create what was cancelled.
- Work that is running, or may have run, is never offered again, so a later yes can't start it twice.
- A question repeated after reconnecting is now saved and ended like any other turn.
- Four more small switches got a full-size touch area on phones; not yet looked at on a phone-sized screen.

Reviews 110 to 116, by a separate AI reviewer started by this session: 110 to 115 rejected, 116 accepted with one line to change,
applied as given.

Limits recorded, none of which runs anything without another yes: an unrelated figure equal to one in the waiting action can pass;
old details can carry into a new request; "Did you create the assignment?" can offer one; a second run of the same workflow, or a new
workflow described without quotes, waits for the first; a workflow goal reworded by the model can be asked about again; an apostrophe
can be read as a quote.

### M3B, third build: two fewer waits before a document answer · 2026-12-30 · IMPLEMENTED, checks passed

Each model call is now labelled in the stand-in, which showed what a document question waits for. Two calls added nothing:

| Removed | Why it is safe |
|---|---|
| Restating a long message's goal before every reply | Nothing routed on it; the model that answers reads the message itself. Voice already skipped it. |
| Asking the model again only to copy a Goal's ID out of a list | When the message names exactly one readable Goal in full, that Goal is read at once by the same tool, with the same checks. Anything less certain goes to the model as before. |

Kept on purpose: the check that the evidence is enough, and the check that the answer matches it.

Local, stand-in provider, live Chat, one question at a time (3 after, 2 before): first useful text 3.80-3.83 s to 2.87-2.88 s, complete
4.31-4.34 s to 3.37-3.39 s, model calls 10 to 8, database calls 204 to 191, same answer. The simple question is unchanged (1.6 s).
Real-provider speed and answer quality are not measured by this. No load run was made: the M3A 1.50x gate stays NOT PASSED.

Tests: 141 affected backend files, 3,631 passed; static check clean; the joined journey 15 of 15 locally with live Chat on, with a
script in place of the web pages. Reviews 117 (rejected: it could pick one Goal when several were meant, and no test covered its use)
and 118 (accepted, plus one suggested safeguard applied), by a separate AI reviewer started by this session.

**Shared checks on `b94a3487`** (tree `5fbf812a`): the joined journey passed 15 of 15 with the real website and browser and live Chat on
([run 52699710452](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52699710452), job 163095876698): asked by Voice,
corrected, reconnected, approved once on Web by the reviewer, and the same verified result by Voice, Chat and Web, with one change, one
receipt and one charge. Approval to first step 0.07 s; to finished 10.5 s, of which the test held the app for 5.2 s. All twelve
other journeys passed, and so did the [full backend tests](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52699710591),
startup and static checks. On `2fd93da9`, `timeout`, `timing` and `outsider` had passed too.

[Speed scorecard 52699710305](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52699710305), same questions and stand-in
pace as on `e62b16d6`, 20 tries each, none lost. Median / p95 in seconds, not a load or capacity result:

| Question | First useful, `e62b16d6` | First useful, `b94a3487` | Beside a busy workspace | Model calls |
|---|---|---|---|---|
| How is my Goal doing? | 0.061 / 0.067 | 0.064 / 0.077 | 0.082 / 0.160 | 1, unchanged |
| Simple | 1.533 / 1.552 | 1.563 / 1.729 | 1.655 / 1.855 | 5, unchanged |
| Needs documents | 3.621 / 3.637 | 2.752 / 2.993 | 3.001 / 3.300 | 10 to 8 |
| Voice, needs documents (useful audio, server side) | 2.281 / 2.301 | 1.872 / 2.134 | 1.965 / 2.139 | 5 to 4 |

Voice's first meaningful audio is still far above the 500 ms target: NOT PASSED. Real model time isn't measured here.

This proves synthetic behaviour only. No real microphone, speaker, phone or live provider was involved.

### Two partly proven findings: written inventories · 2026-12-30 · PARTIAL, neither closed

**ECO-007, automated checks.** All 199 workflow files are listed in
[`eco-007-workflow-inventory-2026-12-30.json`](eco-007-workflow-inventory-2026-12-30.json) with what starts them, the names of the
secrets they use, their machines, how often they ran and when they last did. Read from the files and from GitHub, not from memory:

- Five checks are required on `main`, all in `ci.yml`: Backend (pytest), Dependency audit, Integration Smoke Test, Shared runtime
  text/voice gate, Web (lint + typecheck + build).
- 198 are switched on. `railway-backend-production.yml` is switched off by hand, which matters for the release steps that name it.
- 16 run on a schedule and use stored secrets. One of them, `catalog-enrichment-nl-variance.yml`, uses the paid model key.
- 28 haven't run since October or earlier, and 2 have never run. None is removed here: retirement needs an owner's decision.

Still missing: an owner per workflow, the settings of the protected environments, and CH-68 (Cesar).

**DEC-011, places that remember things.** Read from the database built by this repository's migrations and from the code that uses each table:

| What is remembered | Table | Lane | Age limit | When the workspace is deleted |
|---|---|---|---|---|
| Facts an agent or the workspace keeps | `agent_memories` | Nexus | Expiry date when one is set; facts promoted automatically get 90 days, renewed if used | Removed |
| Earlier versions of those facts | `agent_memory_history` | Nexus | None | Removed |
| Suggested facts, and who promoted them | `memory_promotion_candidates`, `agent_memory_promotion_audit` | Nexus | None | Removed |
| Company terms, frequent questions, links between records | `org_glossary_terms`, `org_query_clusters`, `org_entity_relationships` | Nexus | None | Removed |
| Document passages for search | `rag_embeddings` | Nexus | Follows its document | Removed |
| Matching codes for people and companies | `org_memory_entity_embeddings` | Nexus | Expiry date | Removed |
| Chat and Voice conversations | `conversations`, `conversation_messages` | Core | None | Removed; messages go with their conversation |
| Phone call sessions | `voice_pstn_sessions` | Voice | None | Removed |
| Personal choices | `user_preferences`, `meson_user_preferences`, `notification_preferences`, `user_ui_preferences` | Front | None | Removed |
| What worked and what didn't | `intelligence_learning_signals` | Nexus | None | Not linked to the workspace, so only the new deletion rule removes it |
| What is still to be erased from caches | `memory_cache_generations`, `memory_cache_erasure_obligations` | Core | Until done | Kept on purpose; holds no content |

The new rule is migration `20261229160000`, which isn't on any managed database yet. The deletion check covered it on synthetic data.

Still missing: an approved age limit wherever the table says None (Cesar's decision, with the 90-day audit policy), a check of the
same list on the released database, and proof of which stores real traffic uses.

### M3C, a Goal that falls behind is said, once and only if true · 2026-12-30 · IMPLEMENTED, one journey's test corrected in the fifth build

Until now Voice's opt-in opening had runs, approvals and sources to talk about, but no measured business news. The Goal engine already
measures verified progress against a confirmed, dated target; nobody was told when it fell short.

- Owners and admins now get one notice per person, target and period, in the existing inbox. Voice can say it when opened, if the person
  turned that on. There is no second feed and no recommendation engine. Nothing is planned, approved or started.
- It gives the verified figure, the target and what an even pace would have been by the end of yesterday. It names no cause and says it
  isn't a forecast.
- Nothing is said when evidence is missing, stale, contradictory, from another workspace, or for an unconfirmed target. Before speaking,
  the Goal is measured again and the notice must still match that target and period.
- It is marked read everywhere when the Goal catches up, stops, its period ends or its target changes.
- Chosen here, open to change: at least 3 whole days and a quarter of the period have passed, and at least a tenth of an even pace is missing.

Tests: 27 on the measurement rules, 38 on a real database through the real inbox. Nine planted faults were each caught. Review 119 rejected
it (it could call a Goal behind when it was exactly on pace, and notices could stay unread for good); review 120 confirmed those fixes and
asked for one more (Voice's count of updates could be too low), applied as given with its test. Both by a separate AI reviewer started by this session.

Limits: this counts only results from the Goal's own work that Gravitre checked. **A drop in a company's overall sales is still not
measured, so the Master Plan's sales-decline example isn't met.** Nothing more is said in a period after a pause, a recovery or a target
changed and changed back. The link can say "not found" if the person has another environment open.

**Cesar's decision:** the notice in the app is on by default, like the others. The Master Plan says "opt-in". Speaking it, email and Slack are off
until someone turns them on.

Same push: all 13 Voice to Web journeys now answer with live Chat, as production does. Until now only the joined one did.

### ECO-006 and DEC-020: which code really runs · 2026-12-30 · PARTIAL, neither closed

[`eco-006-caller-inventory-2026-12-30.json`](eco-006-caller-inventory-2026-12-30.json) lists all 1,608 backend modules and what ran in nine
synthetic ticket journeys with live Chat on. The November list only read the source.

- 978 modules had something run, 308 were loaded without anything in them running, and 322 weren't loaded. The last two are **unknown**, not unused.
- 16 places can call the one shared executor for connected apps. The journeys used two: the workflow step and the sealed read. Nothing else called it.
- 74 modules are imported by nothing else in the app. They are the ones to look at first; none is removed and no removal is approved.

Two of the nine journeys ran to the end. The others stopped early because the website was simulated locally, not because of a fault in the product.
Still missing: what real traffic uses, database functions, the website's own callers, and an owner's decision per unused module.

### ECO-014, DEC-007 and DEC-019: the copied run records stay · 2026-12-30 · PARTIAL, none closed

`workflow_runs` and `workflow_steps` are the record. `runs` and `run_steps` are copies for the website's older pages. **Engineering decision: change nothing.**

| Who | What it does |
|---|---|
| `refresh_workflow_run_projection` (migration `20261116164627`) | Rewrites a run's copy and its steps. It locks the original first and copies from it, refuses a step from another workspace, and takes no status from its caller. A run's ending and its copy are saved together |
| `trg_mirror_workflow_run_status` on `workflow_runs` | Copies a run's status the moment the original changes |
| Agent performance, workflow health, sessions, connector health (website routes) | The only readers of the run copy: five reads in four files |
| Nobody | Reads the step copy. The backend reads `workflow_steps` |
| `approvals`, `council_sessions` | Point at `runs`, so it can't simply be removed |
| `marketplace_sandbox_service.py`, `org_seed_service.py`, `demo-bootstrap.ts` | Add sample runs to demo workspaces. They write only their own samples |
| `historical_projection_reconciliations` (migration `20261117060000`) | Repair and undo for one run at a time. Service only, previews unless told otherwise, needs an approval reference |

Why nothing changes: 338 of 338 copies matched their originals on `fbcf837f`, both writers copy
from the original and neither takes a status from its caller, and removing the copy would break four pages and two links for no gain. The copy is coarser on purpose: an outcome that couldn't be confirmed is
stored there as failed, never as completed.

Still missing for closure: the same comparison on the released database, rollback evidence and owner approval.

### M3C, a fall in won sales is said, once and only if measured · 2026-12-30 · IMPLEMENTED, shared checks pending

This is the Master Plan's sales example. When a Goal's approved research has compared won sales in two equal periods, owners and admins
now get one notice in the existing inbox if they fell, and Voice can open with it for people who turned that on: "HubSpot showed won
sales down 35% in the 31 days to 29 December, compared with the 31 days before. Want to talk about what you could do next?" The notice
adds both amounts and all dates.

- It reads the research Core already keeps, and asks no provider and no model. There is no second feed, planner or recommendation engine.
- It gives no cause and says it isn't a forecast. A "yes" starts nothing; acting on it is an ordinary Goal with the ordinary approval.
- Nothing is said when sales held up, fell by less than a tenth, covered fewer than 7 days, weren't fully read, had no single currency,
  or were measured over a week ago. Nor when one record holds two readings that disagree, or for another workspace, someone removed, a
  Goal no longer pursued, or a source disconnected (or connected again) since.
- The same fall measured again another day isn't news, even after it was read: it is told again only after a whole period, when it
  differs by 10 points, or when the figures for the same days were corrected.
- Only a measurement of the same environment, system and length of period replaces a notice. A recovery marks it read everywhere.

Limits: **that research runs only in the staging qualification set-up, so production customers would not get this notice yet.** Renewals
aren't measured. In workspaces with strict privacy the figures are removed from the record, so nothing is said. A connection switched to
another account without being made anew isn't noticed. After a recovery, a similar fall within the same period isn't told again. The
journey from the spoken line to an approved, finished action has not been run as one; each half has its own tests.

### M3C, requests understood as they were meant · 2026-12-30 · IMPLEMENTED, shared checks pending

The limits recorded with the second build, tried one by one on the real code. Two were worse than recorded:

| Said | Before | Now |
|---|---|---|
| "No" to a new agent, then "What's the weather like?" | Offered the refused agent again | Nothing is offered; what was refused is forgotten |
| "Create an agent named Bob", after an agent Ada for triage was made | Offered Bob "for triage" | Bob only; asks what it is for |
| "Did you create the assignment?" | Offered an assignment called that | Answered as a question. "If not, create an assignment to call Bob" still asks |
| `Create an agent named "Ada" for triage` | Name: `Create an agent named "Ada` | Name: Ada |
| "Create an agent called Bob's helper" | The apostrophe could be read as a quote | Read as part of the name |
| "Create another workflow that chases invoices" while one runs | Waited for the first | Asked about on its own. The running one, said in other words, is not offered again |
| "When a deal was won, create a workflow …" | Understood | Still understood: only a question about the past is left out |
| "Your revenue is 20 million" while "Win 20 deals" waits for a yes | Could pass as part of the question | Held back |

Every one of these still needs a yes before anything is made. Still limits: a new workflow whose main words are mostly those of the running
one waits for it, and so does one asked for without "new", "another" or a quoted name; asking to run the same installed workflow again while it is
running waits for it, on purpose; a workflow goal the model rewords can be asked about again; an unrelated figure can pass when it equals
a value of the waiting action that has no words of its own.

### M3C, the retiring default voices · 2026-12-30 · IMPLEMENTED in development; production configured later the same day, see the last entry

The provider's help page, read through search results because its site can't be reached from here, says its Default voices stop being
available after 31 December 2026, and suggests Talia for Sarah and Eddie for Eric. They aren't strict replacements.

- The settings `ELEVENLABS_VOICE_SARAH` and `ELEVENLABS_VOICE_ERIC` already replace those voices by name. They now also cover agents that
  saved the old voice's id. The saved choice isn't changed, and every other voice is used exactly as chosen.
- No replacement is chosen in code: nobody has heard them, and whether our account can use them hasn't been checked. With nothing set,
  the behaviour is the same as before.
- **Not done:** choosing a voice, checking it on the account, and the production setting. If nothing is set, Voice replies with Sarah or
  Eric can fail once the provider removes them. The build now in production uses these settings for a voice chosen by name or by default. An agent that
  saved Sarah's or Eric's own id keeps asking for the old voice there until a build with this change is released. Rachel, Adam and Josh are older voices whose status wasn't confirmed.

### Live Chat in every Voice to Web journey: one failure, explained · 2026-12-30

On `8ead8832` (tree `2b719994`), with live Chat on for the first time in all of them, 12 of 13 journeys passed in
[run 52702698600](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52702698600), as did the
[full backend tests](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52702698574), startup, static and accessibility.

`unavailable` FAILED at "it stopped at the write". When the ticket app goes down, the live path rightly leaves that app's tools out of the
optional analysis. The stand-in model knew the analysis only by those tools, so it refused to answer. It now knows it by its task. Nothing
had been sent, and Voice, Chat and the Goal said the right thing. The failure also showed a real fault: the run page said "Stopped when SLA
Rescue analysis failed", although the run carries on past that step and stopped at the change. The page now names the step that stopped it.

**Fifth build, tests and review.** Here: what Voice says first and Goal pace 98 on a real database, Goal start and figures 145, 76 other affected
backend files 1,238 passed (9 need a real database, which CI has), run page 13, type and static checks clean. `unavailable` ran locally without real pages: every
check that doesn't need a page passed, including "it stopped at the write". CI then proved it with the real pages (below). Reviews 121 to 123 by a separate AI reviewer started by this session
rejected it with eleven valid faults in all; review 124 accepted the fixes. Known limits from it: a condition with "did" and no comma ("When a
customer didn't pay create …") isn't heard; a past question that lists several things without a question mark can still offer work; at
2,000 or more research records in seven days, sales notices aren't settled automatically. Nothing is created without a yes.

**Fifth build in CI** (`0c50a5c2`, tree `5a406736`): full backend, startup, static, web and accessibility passed, and 12 of 13 journeys in
[run 52711435735](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52711435735), with `unavailable` now among them. `timeout`
FAILED on a test fault: while a page streams in, a hidden copy of it exists for a moment, and the test looked at both. Its first two cases had
passed. The tests now look only at what a person can see; a page really shown twice still fails.

### M3C, what Voice says first, on the real website · 2026-12-30 · PASSED in CI (sixth build)

The new journey `opening` signs in on the real website, chooses "What Voice says first" in Settings, and opens Voice six times. It passed 11 of 11 locally with live Chat on:

| Session | Must happen |
|---|---|
| The network drops at the first sound | Nothing counts as heard. The page comes back by itself and stays quiet |
| The next one | Voice says it. They type halfway, Voice stops, and only the words they heard stay in the chat, also after a reload |
| One more | Silence: it was told |
| After clearing a notice in the bell | Silence |
| After the request was answered, notice still unread | Silence |
| After losing access to the workspace | Refused, nothing said |

None of it started, approved or changed anything. It found four product faults, all fixed here:

1. A link to a conversation (`/ai?c=…`) opened after a full page load left people on Home with the chat closed.
2. A conversation begun by Voice was dropped as "missing" before anything was stored, so what they typed next landed in another one,
   without what they had just heard.
3. Typing didn't stop Voice. It now does, as speaking does.
4. A question and its answer were stored with the same time and could come back in either order: the answer above its question, and the turn stored twice.

**Limits.** The speech is a tone and the browser simulated: this isn't proof on a real device. Playback reports, which this feature needs, are
turned on for the journey and off by default. Typing over Voice also stops approved work that hasn't been sent yet, as speaking does by default; work already
sent finishes. It acts only while Voice is speaking: an answer Voice is still working on can start over a typed one. Only this journey, not a
unit test, covers the page's side of faults 2 and 3.

Review 125 by a separate AI reviewer started by this session accepted the build. Its one small gap (a link to a chat that doesn't exist, with Voice opened
before the page knew) and two weaknesses in the harness are fixed here.

### M3A, the 3.719 s approval start, explained as far as the evidence goes · 2026-12-30 · OPEN

`f0cc196a`, [run 52661693593](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52661693593), machine 3 only, steady phase. In the same stretch
reads stayed fast (database read probe at most 15.7 ms, pages 45 ms), the API was never late and no CPU was taken by the host. But
single calls on `conversations` took 3.5 s and 1.9 s, Chat's state saves up to 222 ms, runs waited 2.8 s in the queue (p95), and the
slowest simple question took 5.9 s. The other three machines showed none of this.

So writes waited while reads didn't, which fits commits waiting for that machine's disk. **It isn't proved:** commits weren't timed. The load
harness now times one small commit a second and records what the database waits for when it is slow. No limit changes, and a miss is still a miss.

### Live Chat in the remaining M3 checks · 2026-12-30

Restart, rollback, deletion and restore, two servers and browser Voice ran with live Chat off until now. From the sixth build they run with it
on, as production answers. They must pass again on the final M3A candidate.

**Sixth build in CI** (`a3773c17`, tree `794e6ae0`): everything it triggered passed.

| What | Run |
|---|---|
| All 13 Voice to Web journeys, with `timeout` and `unavailable`, live Chat on | [52720336114](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52720336114) |
| Browser Voice: `talk`, and `opening` on the real website | [52720336183](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52720336183) |
| Restart under load, live Chat on | [52720336118](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52720336118) |
| Rollback, live Chat on | [52720336120](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52720336120) |
| Deletion and restore, live Chat on | [52720336105](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52720336105) |
| Two servers, live Chat on | [52720336081](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52720336081) |
| Complete backend tests | [52720336151](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52720336151) |
| Startup, static, accessibility | 52720336122, 52720336144, 52720336101 |

The timeout page and the joined notice-to-conversation proof are closed as engineering checks. These safety checks must pass again on the final
M3A candidate. None of this is a physical device.

### The usability walk: every page, signed in, phone and desktop · 2026-12-30 · IMPLEMENTED (seventh build; its CI is in the next entry)

A test workspace on the built website, 84 pages at phone size and the same list at desktop size. Checked on each: one heading, no
sideways scrolling, every field and button named, no thrown errors, and whether what it says matches what is stored.

**Fixed, because a page said something untrue or offered something that couldn't work:**

| Where | Was | Now |
|---|---|---|
| Lite tasks | A run waiting for approval said "Queued"; runs that ended unconfirmed did too; a percentage was made up | The run's own state, in the same words as the run page. No percentage |
| Lite "Assign work" | Failed with an error | Uses the same start as everywhere else: approval, one run at a time, one charge |
| Lite "Cancel" | Its own way of stopping | The same stop as everywhere else, and never on a run that has ended |
| Lite results | "0%" success and "0 hours" with nothing finished | "Not available"; the rate counts only finished work |
| Schedules | Runs waiting for approval said "Scheduled"; cancelled and refused ones counted as failed | "Needs you", or left out if stopped |
| Workflows | "0%" success when runs were only waiting or stopped | "Not available"; the rate counts only finished runs |
| Enterprise health | Points for things never measured (75 for workflows that never ran) | "Not measured", and the score uses only what was. Workspaces with nothing to measure get no saved score and no longer hold up others |
| Run performance | "0 ms" average and "+0%" with no runs | "Not available", no change shown |
| Multi-agent, Models, Partners | Offered things the plan refuses | Says it isn't in the plan |
| Trial banner | Sent people to plans in a workspace their partner pays for | Not shown there |
| Agent and step setup | A Temperature slider connected to nothing | Removed |
| Platform intelligence | A staff-only link shown to customers | Staff only |

Also: labels tied to 37 fields, names for icon-only buttons (a new test keeps both), and checkboxes no longer stretched on phones. The four
phone switches enlarged earlier measure 44 by 44 points or more to touch.

**Changed numbers.** Enterprise health scores and workflow success rates can move, because unmeasured parts and unfinished runs no longer
count. Saved history isn't rewritten.

**Lite, proved on a local stack** with a synthetic workspace and no ticket app call: starting SLA Rescue from Lite waited for approval with all four
steps unstarted and one charge; a second start of a workflow already waiting was refused; cancelling left it cancelled and reversed the charge
once; cancelling again was refused.

**Not covered:** a real phone, Safari, a screen reader or signed Desktop. Those keep their approved schedule.

**Tests and review.** Here: 3,442 web tests, 1,400 or so affected backend tests, type and static checks clean; tests that need a real database run in CI. Review 126 by a
separate AI reviewer started by this session rejected it: filling in missing health scores counted workspaces with nothing to measure as
done and could keep older ones waiting. Review 127 accepted the fix. Known limits: that job re-measures empty workspaces each time and would be slow with
several hundred of them; and if a Lite task finishes in the moment someone cancels it, the page still says cancelled, though the run is safe.

### Slow sign-in checks, Voice that never connects, and talking over the reply · 2026-12-30 · IMPLEMENTED, CI pending (eighth build)

**Seventh build in CI** (`9eec5ed5`, tree `ffb9d2c4`): **not all passed.**

| What | Result | Run |
|---|---|---|
| Voice to Web journeys | **FAILED: 11 of 13 passed** | [52729328411](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52729328411) |
| Complete backend tests | Passed | [52729328373](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52729328373) |
| Web tests and build | Passed | [52729328319](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52729328319) |
| Startup, static, accessibility | Passed | 52729328421, 52729328409, 52729328381 |

* `timing` never ran: one downloaded package didn't match its locked checksum, so the install stopped, as it should. The other 12 jobs
  installed the same list. NOT RUN, neither a pass nor a product failure.
* `unavailable` passed its first two cases, then waited seven minutes in the third for a run nobody had approved.

**Likely cause of the second, found and fixed.** A page asks at the start whether the person is still signed in. If the answer took more than
five seconds, the page treated them as signed out and sent them to the sign-in page, in the middle of what they were doing. Measured here with
that answer held for eight seconds: the approver lost the run page and couldn't approve, three times of three; with the fix they stayed and
the one approval was sent, three times of three. CI's website builds pages as they're asked for, so slow answers happen there. That run kept
nothing from the browser, so it isn't proved to be the same fault. The journey now keeps what the page showed. This was there before the
seventh build.

**Changed**

* A slow or lost sign-in answer no longer signs anyone out while their stored session is still current. If it has expired and can't be renewed
  in time, they still go to the sign-in page, as before. The page goes by the stored session until the answer comes, and an answer that says
  the session isn't valid still signs them out. Nothing opens because of this: the API checks the session on every request, as before.
* When Voice couldn't get its status, it quietly started on an older path that then heard nothing. It now tries again if the check failed
  quickly, and otherwise says it couldn't connect.
* Voice no longer waits without end for a device's sound to start (iPhones can leave that pending). It connects and offers "Enable sound".

**Talking over the reply, on the website** (new journey `overtalk`: 30 interruptions, 10 dropped connections, live Chat, stand-in speech and model).
All three runs here, in milliseconds. "Silence" is from speech being reported to the last sound leaving the browser. Silence and useful sound include the machine's 40 ms buffer:

| | First | Second | Third |
|---|---|---|---|
| Silence, p95 (worst) | 227 (258) | **312 (316)** | 222 (248) |
| Final words to first text, p50 / p95 | 190 / 324 | 204 / 377 | 209 / 315 |
| Final words to first useful sound, p50 / p95 | 581 / 768 | 604 / 821 | 600 / 712 |
| Connection lost to session ready again, worst of 10 | 815 | 1,047 | 865 |

* The first two runs were checked without the buffer, which is added here. With it, the second is over 300 ms. The checks now count it.
* The first run's raw file wasn't kept, so its figures can't be rechecked.
* **Useful sound misses its 500 ms p50 target in all three.** In the first run one answer opened with "Give me a moment", which was counted as sound, so its figures are a floor;
  fillers no longer count. The journey records this target but doesn't fail on it, so a green job isn't a pass for it.
* Nothing of a cut reply was heard afterwards, and no run, write or receipt changed.
* Not included: a real recogniser, model or voice, a loudspeaker or a microphone. The 300 ms check on a real device stays **NOT PASSED**. Speech
  to text accuracy is **NOT RUN**: it needs a paid recogniser.

**Tests.** 3,453 web tests, types and static checks clean here. No backend code changed. Review 128 by a separate AI reviewer started by this session
accepted it and corrected this entry's wording. Its other notes: signing in again within seconds of a stalled check can, rarely, sign the page out
once more; and the Voice start has no test of the whole component.

**CI on `904d269e` (tree `83065a24`): all passed.** M2 Voice to Web 52743467218 (13 of 13, so the browser failure of the seventh build did not
come back), M2 accessibility 52743467285, M3 voice in the browser 52743467277 (talk, opening, overtalk). Overtalk there, in milliseconds, 30
interruptions: speech reported to silence p50 125, p95 166, worst 242; final words to first text p50 186, p95 252; final words to useful sound
p50 579, p95 675; connection lost to listening again worst 794 (10 samples). A green job here is not a pass for the 500 ms p50 useful-sound
target, which this **misses**. The 300 ms p95 physical-device interruption check stays **NOT PASSED** (deferred).

### The same words for each progress state · 2026-12-30 · IMPLEMENTED, CI passed (ninth build)

M3B asks for truthful progress in every state, on every surface. Three gaps were found and closed.

* **Queued and checking couldn't be told from running.** Both are stored as `running`. An existing rule recognised "checking" only for a plan
  with an approval step inside it, never for a run approved before it starts, which is the usual path. One read-only rule (`run_stage`) now
  tells them apart from what is already stored. Queued: no step has begun. Checking: the connected app accepted the change made by the step under way
  after that step began, and the step hasn't finished. When that can't be read, or two steps are under way, the run is only said to be running.
  The Goal page, Run page, Chat and Voice all use it. The stored status, and every rule about who may do what, are unchanged.
* **Chat and Voice left some states out.** Their shared sentence said nothing when a run was being checked, couldn't be confirmed or needed a
  person's review. A test covers every state the database allows for a run.
* **Web pages used different words.** The Run, Goal, Workflows, Schedules and Activity pages and the workflow builder's run notices now agree:

| State | Words |
|---|---|
| Queued | Queued |
| Waiting for a decision | Waiting for approval (a Goal's list of runs says who it waits on: Waiting on you, for an approver or for a decision) |
| Executing | Running |
| Sent, result not yet verified | Checking the result |
| Needs a person's review | Flagged for review (Goal's list of runs: Held for review) |
| Couldn't be verified | Couldn’t confirm (Goal page: Change not confirmed) |
| Unable to finish | Failed, Cancelled, Rejected or Partly done (Goal page: Declined, Stopped partway) |

**Proof here.** The joined journey now also holds back the app's answer when asked whether the change is there. Meanwhile Chat, Voice, the Goal's
data and the approver's Run page, already open and not reloaded, all said the result was being checked, and the stored status was still `running`. The
run then finished with one change, one receipt and one charge. Queued is proved from stored rows in a real database, **not** with a run
held in a real queue.

**Still open** (the tenth build below closes the lists). Workflows, Schedules and Activity lists show the stored status, so a queued or checking run reads "Running" there. Whether a queued run
waits on a busy app or on other work isn't told apart. If the worker stops mid-step, the last state stays shown until recovery acts on the
run. "Gathering evidence" is a stage of a Chat turn, not of a run, and wasn't changed. No percentage or estimate was added.

**NOT RUN on this build.** The change went up in two pushes, the first marked `[skip ci]`, so these workflows, which its files would start, did not:
`ch67-isolated-postgrest`, `m1-isolated-research-qualification`, `m1-s2-scenario`, `m1-signed-goal-browser`, and `m1-unattended-adaptive` (held).
The first commit isn't usable alone.

**Tests.** 3,467 web tests, 391 affected backend tests, 53 real-database tests, types and static checks clean here. Review 129, by a separate AI
reviewer started by this session, rejected the first version because it claimed these states from words alone; review 130
accepted this one. After it, as it suggested, the stage read stopped loading step output, the test app sets its read hold before releasing
the write, and this entry was corrected.

**CI on `a7adb9d3` (tree `e424f000`): all six passed.** M2 Voice to Web 52751724136 (13 of 13; the joined job says "checking" in Chat, Voice, the
Goal's data and the open Run page), backend regression 52751723969, web regression and build 52751724008, M2 accessibility 52751724061, static
52751724098, startup 52751724053.

### Queued and checking in the lists too · 2026-12-30 · IMPLEMENTED, CI passed (tenth build)

Closes the lists the ninth build left open. Schedules, Activity, a workflow's own page and Chat's live activity list now use the same two stages, from
the same rule. It is asked once for a whole list, in at most two reads, only when a listed run is running, and for at most 100 running runs with fewer than 1,000 steps
between them; beyond that a run is only called running.
The stage only changes what a run is called. It is still counted, grouped and filtered as running everywhere, so a queued run is found under "Running".
The joined journey checks what the runs, Activity and Schedules pages are sent while the app's answer is held back; the pages' own wording is
held by unit tests.

**Web checks now start for far more web changes.** The web regression and build started only for some folders, so a change to Activity, Chat or the shared
schedule rules could be pushed without it. It now starts for any change to the pages, components, hooks, shared rules, types or their tests, or the site's
build settings.

**Still open.** The small run bars on Workflows name the stored status in their tooltips. Queued isn't proved with a run held in a real queue.

**Tests.** 3,468 web tests, 225 affected backend tests, 54 real-database tests, all 17 checks of the joined journey, types and static checks clean here.
Review 131, by a separate AI reviewer started by this session, rejected the first version: on Schedules a queued run left "Running now", and no web
regression would have run. Review 132 accepted this one.
**CI on `f131c3b9ddf4fc14f620fefd9c3ba2c43571a581`, tree `4d4bb299ffb27c764bbfb4cbc699fc33d4555719`: all six passed.** Voice to Web 52759738282, backend regression
52759738407, web 52759738348, accessibility 52759738333, static 52759738325, startup 52759738317.
**NOT RUN on this build**, for the same reason as the ninth: `ch67-isolated-postgrest`, `m1-isolated-research-qualification`, `m1-s2-scenario`,
`m1-unattended-adaptive` (held).

### Voice starts its reply without waiting to fill a reserve · 2026-12-30 · IMPLEMENTED, one CI job failed (eleventh build)

**The cause.** The page holds 260 ms of speech before it plays a reply, so late audio leaves no gap. The server sent speech exactly as fast as it plays, so
every reply waited those 260 ms on top of making the answer and the speech.

**The fix.** The server sends the first 300 ms of each reply at once and the rest at the usual pace. The page starts as soon as it holds the same
260 ms, or after today's wait if the audio is slower to come. The reserve isn't smaller. Speech made no faster than it plays gains nothing.
No model, prompt or approval rule changed.
**A limit that was there before and is slightly larger now.** The server counts a reply as over once its last audio is sent. That was 0.26 s before the page
finished it and is now 0.30 s (0.42 s, from 0.12, in a browser without audio worklets). Words said in that last moment are taken as a new turn, not as an
interruption.

**Measured here, before and after,** same machine and journey, 30 interruptions each, every sample kept, stand-in model and speech (ms):

| | Before | After | Target |
|---|---|---|---|
| Final words to first useful sound, p50 / p95 / worst | 560 / 672 / 868 | 329 / 461 / 516 | p50 500 |
| Speech reported to silence, p50 / p95 / worst | 134 / 222 / 248 | 146 / 269 / 295 | p95 300 |
| Connection lost to listening again (10), p50 / worst | 790 / 865 | 790 / 1,597 | none set |

An earlier "before" run gave 564 / 781 / 792 and 94 / 272 / 276, so the interruption p95 is within what this machine already varied by;
its worst case, 295, is higher than either. Reconnecting doesn't use this code, but its worst case rose from 865 (1,047 in the earlier run) and is recorded as it came.
In 60 simulated networks with audio up to 300 ms late there was no gap, before or after.
**This is not a pass of the audible-response target.** The recogniser, model and speech are stand-ins, and nothing was measured on a physical device.
The other two browser Voice journeys passed here too: talking and coming back after a drop, 10 of 10; what Voice says first, 11 of 11.
Four other tries, two of this journey and two of talking, stopped before Voice connected and measured nothing: the page had no Voice status yet, on a
local development site that was still building its routes. The same journeys passed once it had settled.

**Also.** Changes to the page's audio player files now start the web regression and build, and changes to how speech is sent start the Voice to Web journeys.
Review 133, by the same separate AI reviewer, accepted this after correcting the limit above, which the first draft had wrong.

**CI on `24d1a4b37d58d8ef339eb1ea0575dccc9c4c18a0`, tree `081aa2363d4870db1917bff2c8d715fbf5999602`: six passed, one FAILED.** Failed: M3 voice in the browser
52766833975, on the interruption limit: silence p50 / p95 / worst 183 / 312 / 373 ms against 300 at p95, 30 of 30 interruptions kept. Its other two journeys, talking
and what Voice says first, passed. Also there: first useful sound 675 / 931 / 1,064, reconnect worst 1,322. The eighth build had 125 / 166 for the silence. Passed: Voice to Web 52766833957, backend
52766833931, web 52766833778, accessibility 52766833772, static 52766833841, startup 52766833971. The cause and the fix are in the next entry.

### Voice redrew the whole conversation with every frame · 2026-12-30 · IMPLEMENTED, CI passed (twelfth build)

**What failed.** The eleventh build's CI missed the interruption limit (312 ms at p95, limit 300). To tell its change from the machine, the journey now sends every other reply
the way it was sent before, and reports the two apart; the product's own way alone is held to the limit. Both ways got slower with every turn: here the page was told to stop 31 to 157 ms after speech in the first
eight turns and 177 to 384 ms in the last eight, with the worst, 457, just before them. The new way was worse at p95 (427 ms against 254).

**The cause was older than that build.** The page kept the microphone's level as state of the whole Chat page and set it on every frame, up to sixty times a second. Each time, the
whole conversation was drawn again, and every message added to it. In the profile the page was never idle, so the order to stop waited its turn, and samples of the server at each interruption
found it waiting. Those profiles weren't kept.

**The fix.** The level is kept outside the page's state, and only the wave, the orb and the open microphone panel follow it. The exact date of every message is written by one
formatter instead of a new one each time. What is shown, the interruption rule and the audio are unchanged. (What Voice says first passed 11 of 11 twice, and talking 10 of 10.)

**Measured here,** same machine and journey, 30 interruptions for each way of sending, every sample kept, stand-in model and speech (ms, p50 / p95 / worst):

| | Before the fix | After, 1st run | After, 2nd | After, 3rd | Target |
|---|---|---|---|---|---|
| Speech reported to silence | 198 / 427 / 513 | 68 / 87 / 88 | 68 / 88 / 89 | 68 / 88 / 98 | p95 300 |
| The same, replies sent the old way | 199 / 254 / 341 | 69 / 85 / 87 | 68 / 89 / 112 | 68 / 79 / 95 | |
| Final words to first useful sound | 490 / 668 / 743 | 389 / 699 / 825 | 389 / 704 / 720 | 317 / 496 / 529 | p50 500 |
| The same, replies sent the old way | 709 / 977 / 1,010 | 667 / 773 / 779 | 558 / 702 / 720 | 527 / 656 / 707 | |
| Connection lost to listening again (10) | 1,239 / 1,539 / 1,539 | 852 / 999 / 999 | 879 / 968 / 968 | 746 / 998 / 998 | none set |

One more run, with the page's profiler on and before the date change, isn't counted: 67 / 83 / 86 for the silence, and one of its 30 stops sent the old way took 376 ms, cause not
found. The profiler showed the page at work all the time before the fix and 53% to 69% of the time in that run. So sending the start of a reply at once saves 170 to 280 ms at p50 and
no longer slows an interruption. In two of the three runs a few first sounds still took about 700 ms; why wasn't looked into. **Still not a pass of the audible-response or the interruption target:** nothing here was measured on a physical device.

**Queued, now with a real queue.** The rollback journey holds the only worker on a change and starts six more runs. The list of runs, Activity, Schedules and the run's own page all called a waiting
run queued, in two workspaces. The journey passed here with all 17 checks. In CI it runs only with the final candidate. An earlier try stopped because the test server
had begun to load a file the older build doesn't have; it now loads it only for the journey that needs it.

**The journey itself.** Several tries stopped with "Voice couldn't connect" and measured nothing. The page was still loading: its requests wait for the six connections a browser allows, on a site
that builds each route when first asked, and Voice's check of its own status waited behind them until its 15 seconds ran out. The browser Voice journeys now wait for that queue before starting.
**Open limit of the product:** "Start voice" can be pressed while the page is still loading, and its check then waits behind that loading. A very slow load could show a person the
same message, with a tap to try again. These journeys no longer catch that.
**Tests.** 3,472 web tests, types and lint clean here. Review 134, by a separate AI reviewer started by this session, accepted the code and corrected this entry: it found that a first claim that the rollback
journey had passed rested on an unfinished run. The test server's fix and the
rollback run that passed came after that review.
**CI on `0a91759292ab7388296602eca6973242c594c19f`, tree `14879e7f8ef7f0c989b1c949b3addf42eb05e1ff`: all four passed.** M3 voice in the browser 52790610840 (three journeys), Voice to Web
52790610942, web 52790610868, accessibility 52790610950. No backend file changed, so the backend checks weren't started. Times there, ms, p50 / p95 / worst: speech reported to silence
70 / 82 / 99; first useful sound 558 / 825 / 886, **over the p50 target of 500 on that machine**, against 690 / 801 / 853 sent the old way.

### Final M3A candidate `b8a2892c`, the rule before the run · 2026-12-30 · RUN, NOT PASSED (result below)

The commit that adds this entry is the candidate. Its product code is the twelfth build's, apart from comments that start every check on one commit. One run, no selective reporting.

- **Short load:** each of four machines runs the original short profile. Every machine must be at or under 1.50 times, with every other mark met. A miss on one is a miss.
- **Before and after** against `0d95fd0a`, by the comparator's existing rule.
- **Safety, live Chat on:** restart, rollback (17 checks), deletion and restore, two servers, the three browser Voice journeys and all 13 Voice to Web journeys.
- **Regression:** complete backend, startup, static, web and accessibility.
- **Then** an independent review of this exact commit.

A miss is kept and M3A stays open. The full hour and split hosts stay deferred, not passed. The run uses standard public-repository runners, at no extra cost.

### Final M3A candidate `b8a2892c` · 2026-12-30 · NOT PASSED: one of four machines misses the 1.50× limit

Commit `b8a2892c34e0765b830edc765edf411ae949ef38`, tree `59ac10ea80573702d3f6a51e3f61c2e5297c8514`. Live Chat on, original workload and limits, one run, nothing rerun.

**1. The four machines.** [52814955047](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52814955047), artifacts 18271502992, 18271189503, 18270713730, 18272430756. The quiet workspace's page reads, p95 in ms.

| Machine | Processor | Idle to burst p95 | Ratio, limit 1.50 | p99 idle / burst | Slowest approval to first step | API memory, MB |
|---|---|---|---|---|---|---|
| 1 | EPYC 9V74 | 27 to 35 | 1.30 | 30 / 54 | 0.29 s | 1,478 |
| 2 | Xeon 6973P | 31 to 40 | 1.29 | 33 / 66 | 0.16 s | 1,438 |
| 3 | EPYC 7763 | 33 to 54 | **1.64, missed** | 36 / 77 | 0.18 s | 1,394 |
| 4 | Xeon 6975P | 26 to 33 | 1.27 | 29 / 63 | 0.14 s | 1,330 |

The saved ratios are rounded to two places. The API's own timings, which start later, give 1.3016, 1.2766, 1.6062 and 1.2327. The other 19 checks passed on machine 3
and all 20 on the others. Three passes don't cancel a miss: the short gate stays **open**.

**2. Before and after, against `0d95fd0a`: passed.** 18 of 18 measures faster on the comparator's rule. It lists charge faults for the older build on all four machines and none for this one.

**3. The other 11 workflows on this commit: jobs passed.** Backend 52814955264, engineering part only: 25,035 general and 14 partner-billing cases, none skipped; four live-provider cases stay deferred, `production_accepted` is false.
Startup 52814955066, static 52814955172, web 52814955116, accessibility 52814955035, Voice to Web 52814955079 (13 of 13), browser Voice 52814955096 (3 of 3), restart 52814955123, rollback 52814955037 (17 checks),
deletion and restore 52814955155, two servers 52814955081. The M3 ones ran with live Chat on.
Voice there, ms, p50 / p95 / worst: silence 71 / 80 / 124; first useful sound 609 / 797 / 830, **over the 500 p50 target**. These are stand-ins, not a device.

**4. What the evidence says about the miss.** With the busy workspace active, the slowest tenth of reads waits longer at every layer, on every machine. Machine 3 has the same pattern, larger.

| Slowest tenth of reads | Machine 1 | Machine 2 | Machine 3 | Machine 4 |
|---|---|---|---|---|
| Mean total, ms | 27 to 38 | 30 to 42 | 33 to 56 | 26 to 37 |
| Growth | 1.43 | 1.37 | **1.73** | 1.43 |
| Database wait per call, ms | 1.2 to 1.8 | 1.4 to 2.1 | 1.5 to 2.8 | 1.1 to 1.8 |
| The comparator's own turns, burst over idle p95 (not the scored measure) | 1.56, 1.66 | 1.42, 1.47 | 2.07, 2.07 | 1.43, 1.42 |

So machine 3's miss wasn't a fluke, and machine 1's 1.30 isn't a comfortable pass. On machine 3 the database's own processor time barely moved (1.66 to 1.74 ms), which fits short bursts of waiting across the API and the path to the database. It doesn't show which one starts it.
Commits stayed quick there (1.4 ms p95), so a slow disk doesn't explain it. The earlier 3.72 s approval start didn't recur. Machine 1's commits took up to 202 ms in its burst with a slowest start of 0.29 s; that doesn't prove the earlier cause.

*By processor*, 36 scored machines: trials 23 to 25 and commits `0d93752f`, `b7967c42`, `7ef02673`, `fbcf837f`, `f0cc196a`, `b8a2892c`. Trial 26 is left out: its scored runs used the rejected page server.

| Processor | Met 1.50 | Missed | Range |
|---|---|---|---|
| EPYC 7763 | 0 | 9 | 1.64 to 1.88 |
| EPYC 9V74 | 5 | 4 | 1.27 to 2.00 |
| EPYC 9V45 | 3 | 1 | 1.32 to 1.54 |
| Xeon 6975P | 10 | 0 | 1.21 to 1.45 |
| Xeon 6973P | 1 | 1 | 1.29 and 1.54 |
| Xeon 8573C | 0 | 2 | 1.61 and 1.76 |

Missing the limit is associated with the processor. These are different builds, only two of the nine 7763 misses are on recent ones, and the 9V74 has both passed and missed, so the processor alone doesn't decide it. The runner's processor can't be chosen.
**This doesn't excuse the miss** and nothing is subtracted: a busy workspace slowing a quiet one is what the limit is for.

**5. Independent verdicts (review 135, an AI reviewer started by this session), on this commit.** The rule was applied as written; its corrections to this entry are made.

- **M3A NOT PASSED:** the 1.50 limit; the 43 findings, whose evidence is for `fbcf837f` and none of which is closed; independent acceptance. The hour, split hosts and real delivery stay deferred, not passed.
- **M3B NOT PASSED:** needs a qualified M3A baseline, a matched comparison against it, and acceptance of all its criteria on one commit.
- **M3C NOT PASSED:** first useful sound over target; one joined, matched speech and typing qualification, loaded and unloaded, isn't done; qualified M3A and M3B. Device and live-voice checks stay deferred.

**6. Next.** Load testing stops here. No change for this limit until the owner has seen this.

### The retiring default voices, production · 2026-12-30 · CONFIGURED by the owner; spoken result not checked

The owner reports that production now uses Talia for Sarah and Eddie for Eric, both ids verified, the ElevenLabs model unchanged, no paid voice test and no M3 code promoted. Checked from here, read-only: the public health page answers `ok` on
`922630c6bf7695f976b39eec12ce94452cf7cc99`, whose only difference from `557be844` is one line of `backend/Dockerfile`. `main` and `development` didn't move.

**Still open.** That build applies the settings to a voice chosen by name or by default, not to an agent that saved the old voice's own id; `development` covers those but isn't released. Whether any such agent exists hasn't been counted. Nobody has confirmed how the new voices sound in Gravitre.

### Voice took longer to answer with every turn · 2026-12-30 · IMPLEMENTED, CI pending (thirteenth build)

**What was found.** In all five saved runs of the talking-over journey, the time to the first text grew over its 60 turns; on `b8a2892c` from 213 to 394 ms (medians of the first and last ten). It helps explain the late first sounds near 700 ms recorded as unexplained.

**Cause.** Before each reply, and each time one is prepared while the person is still speaking, Voice joins the stored conversation to what was said on this connection. Every comparison put both messages into spoken form again, and a reply that was cut off matches nothing, so it was compared with every stored one. This ran on the event loop, so it also held up everybody else.
**Fix** (`llm_context_utils.py`): each message is put into spoken form once. The rules and the result are the same; a test compares 300 random conversations with the one-by-one rule.

| | Before | After |
|---|---|---|
| The joining step alone, 60 made-up turns that never match | 230 ms | 8.5 ms |
| Server, words final to first sound ready, median of each fifth of the run | 114, 127, 158, 158, 155 ms (that log wasn't kept) | 112, 109, 105, 100, 98 ms |
| First useful sound, p50 / p95 / worst, one local run each | 361 / 617 / 708 ms | 319 / 446 / 459 ms |
| Reply to silence, p95 (three earlier runs: 87 to 88) | 105 ms | 78 ms |

One run each way, and earlier runs gave p50s of 317 to 389, so the p50 alone proves nothing; that it no longer grows is the stronger evidence. One machine, stand-in speech and model, no device: not a pass of the 500 ms target. CI's machines are slower and were over it.

**Also fixed: permission checks held up everybody.** `require_admin`, `require_org_member`, `require_capability` and `require_platform_admin`, used by several hundred routes, asked the database on the event loop, up to 77 ms at a time in the saved traces. They now ask on a worker thread. They still ask every time and nothing is remembered; tests cover each accepted and refused case, and that a database error is never a yes.
A guarded request now waits if the default pool of threads is full, where before it stopped the whole server for as long as the database took.
None of these calls fell inside the measured burst, so **this isn't expected to change the 1.50 result**.

**Checked here:** Voice suite 2,101 passed, 1 skipped, 3 failed; auth 94 passed; the routes' refusal tests 135 passed; static checks clean; the talking-over journey 5 of 5. The three failures (`test_conversation_tier_speculative_parity.py`) come only when `test_cognitive_llm_barge_in_and_seed.py` runs just before it. They fail the same way without these changes and pass alone: something left behind between tests, not found yet, open.
**Independent review 136: both code changes accepted**; 20,000 random conversations joined the same by the old and new code. Its corrections to these entries and its two extra tests are in.

### M3A's slowdown limit: what the saved traces say, and one proposal · 2026-12-30 · FOR THE OWNER

No new run. On each of the four machines the slowest 48 reads of the burst are spread over 34 to 40 different seconds, 45 or 46 of the 48 with the ordinary two or three chats answering. A database probe outside the API took at most 9.3 ms near those reads. No single event explains them. This fits the shared process and the path to the database both slowing under ordinary chat traffic; the share of each isn't measured.

What is left to reduce is the work each chat does. In machine 3's last 90 chats a chat made 161 database calls on average, about 50 of them separate record-keeping writes: 23 audit rows, 9 stage timings, 7 model-call records, 5 to 6 usage charges, 4 guardrail records and 2 traces, each its own request.
**Proposal, NOT TAKEN (owner, 2026-12-30: no batching of model-usage records that a cancelled turn or a crash could lose):** send a chat's stage timings and model-call records as one request each at the end of the turn, about 14 calls fewer, a little under a tenth. Charges, permission, approval and audit writes stay as they are. 
- **Gain:** not known. An earlier change of similar size wasn't shown to improve the ratio, so this alone isn't expected to bring all four machines to 1.50.
- **Cost:** each record is saved at once today. Sent together at the end, they could be lost if the server stops first. Model-call records feed cost and usage reports, so they would have to survive a cancelled turn and an interrupted answer.
- The stage timing file also starts a held M1 workflow, so it needs its own push.

### CI on the thirteenth build `a4d069ae` · 2026-12-30 · ALL FIVE PASSED

[Backend regression 52831407958](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52831407958), [static 52831408031](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52831408031), [startup 52831408154](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52831408154), [Voice to Web 52831407887](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52831407887), [browser Voice 52831407968](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52831407968). In browser Voice (simulated audio, software only, 30 turns): speech reported to silence p50 70 / p95 79 / worst 91 ms; final words to first useful sound **p50 348 / p95 487 / worst 514 ms**. The final M3A candidate `b8a2892c` had 609 / 797 / 830 ms in the same test. That is inside the 500 ms median here; it is not a device measurement, uses stand-in models and speech, and doesn't pass M3C.

### M3A's 1.50 limit can't be met here at no cost: the exact gap · 2026-12-30 · NOT PASSED

Machine 3 of run 52814955047 stays at 1.64 (33 to 54 ms p95); the other three are 1.27 to 1.30. Already measured and not repeated: page queries (the Goals list makes one call and still slows), a shorter thread switch (no difference), a second API process (trial 14, no help), a separate page server (trial 26, not consistent, stopped), and reading a chat's settings once. The database's median is steady when asked from outside, but its p95 rises (2.8 to 4.0 ms on an earlier build). What is left fits the shared process and the path to the database both slowing, most on the slowest processor; the share of each isn't measured. The one saving still named would drop usage records if a turn were cut short, so it isn't taken.
**What could settle it:** the same workload on the machine Gravitre will really run on (the deferred paid split-host test), or an owner's decision on what the limit means for a quiet page that stays under 60 ms. Either could still miss or be refused, and neither is taken here. The limit, workload and scoring are unchanged.

### Pages and forms that said the wrong thing, and queries for columns that don't exist (fourteenth build) · 2026-12-30

Found by using the pages signed in, in the local synthetic workspace (master usability audit). Requirement: M3 usability audit; Front, with Core and Nexus reads.

**Fixed:**
- **Creating an agent failed at the last step** on a database made from this repository's migrations: the website wrote a `description` column that no current migration makes. It now writes the purpose. Created for real in the browser afterwards.
- **Data sources that Gravitre can't contact passed their test and showed "connected".** 29 of 56 types have no way to be contacted, and Snowflake has none where its driver isn't installed. They now can't be added, are listed last as "Not available yet", and a saved one shows "Can't connect yet". Nothing stored is changed.
- **The add-source window** says what's missing before Continue, shows why a test failed, and says when its list didn't load. The agent form says which step is unfinished. Marketplace no longer shows "0 of 0" while loading; New workflow no longer says "Sign in" while still checking.
- **Signing out other sessions** now goes through the sign-in service and reports a failure. When only this device can be listed, the page says so and still offers it. *Proof is by unit test: the local sign-in stand-in has no sign-out, so a real one is not proved.*
- **21 server queries named columns that don't exist** (27 names), and each failed whole and quietly: connected apps always "needs attention" on an agent, no agents known to the Intelligence roster or departments, no failed runs in search, no earlier messages in a follow-up, no goal name beside account work, no step failures on the canvas, no process, approval or tool timings. Each corrected query was accepted by a real database.
- **A new test compares the columns the server's queries name with the migrations** and agrees with the real migrated database. It doesn't see queries built from variables.

**Still open, listed in that test:** eight queries that need a decision or a held file: `billing/seat_context.py`, `marketplace/support.py`, `ml/retrieval_learning.py`, `agent_memory_service.py`, `agent_selector.py`, `intelligence_evaluation_service.py`, `execution_engine_runtime.py`, `workflows/repository.py`. Also 13 calls to five tables that only an old migration folder makes, or none does (`sessions`, `session_messages`, `task_executions`, `operator_prompts`, `usage_events`): the old operator pages use most of them. Whether the hosted database still has these columns or tables is not known.

**Checks:** 5,191 affected backend tests and 7 on a real database; 3,476 website tests; types, lint and static checks clean. Reviewed by a separate AI reviewer started by this session (review 137): code accepted, and this entry corrected as it asked.

**CI on `1b64f846eb26a3eb18d379c742b0181468a31434` (tree `ff40ec28308657db8abc824481d8f3e0801ddfa1`): all five passed**: [backend regression 52838109405](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52838109405), [static 52838109671](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52838109671), [startup 52838109374](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52838109374), [web code health 52838109391](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52838109391), [accessibility 52838109357](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52838109357).

### Typing while Voice is open, one question timed three ways, and Talia and Eddie by default (fifteenth build) · 2026-12-30

Requirement: M3C matched speech and typing (Master Plan M3C proof), voice consistency. Voice, Front and Core. Not an M3A candidate.

**Fixed:**
- **A question typed while Voice was open got a silent answer from Chat.** It now goes to the open Voice session and is answered aloud and as text. Voice and Chat share one engine, sign-in and approval rules, but **a Voice turn doesn't use everything chosen in Chat.** So Chat still answers, silently and as before, when there is an attachment; when Agent mode, a department, a response style other than the standard one or a selected item is in use; when Voice isn't ready or was opened for another agent; and while Voice is still answering the last question.
- **During a Voice turn the page showed neither the words heard nor the answer until the turn ended.** Both now show as they come, and move to the conversation when the turn ends.
- **A typed question in Voice waited a fixed half second** meant for speech still being recognised. Typed words are complete when they arrive. What is said keeps that wait.
- **A line typed beside another, or while speaking, gets its own answer** (found by independent reviews 138 and 139, before anything was pushed). Two lines typed together, or a line typed while speaking, could lose a question, answer one twice, or show an answer under the wrong question. Each turn now carries the words it was started for, and a finished answer says which question it answers. A typed "yes" or "okay" is never taken for a murmur, nor typed words for the bot's own voice. A question that is refused, for a limit say, is shown with its refusal, and the page stops waiting. "Stop, cancel it" said across a typed line stops the running work at once.
- **A chat started by typing while Voice was connecting** left Voice in a different, empty chat. Voice now joins the one on the screen.
- **A stray "yes" by voice** was answered with "I haven't read you that draft yet" when there was no draft. It now gets the answer Chat gives.
- **A hesitation inside a request** ("um, start my goal", "start start my goal") no longer hides that it's a request to start a goal. Numbers are left exactly as said: 5.5% isn't 5%. It still asks before starting anything.
- **Talia and Eddie are now the built-in voices** where Sarah and Eric were, as the owner chose. People's saved choices aren't rewritten: the names `sarah` and `eric` and the two removed ids now speak with the replacement, including in a preview, and the owner's setting still wins. The two removed voices are no longer offered. Neither new voice has been heard from here (no paid voice test).

**Measured:** `run.sh matched` asks the same question by speaking, by typing with Voice open, and by typing with Voice closed, alone and beside a busy workspace, in the real page built as production builds it. A development site draws several times slower: the same typed answer was readable after about 1,000 ms there and 150 to 170 ms on a production build, so page timings from a development site aren't used for this. Local rehearsal, six of each, every sample kept, milliseconds to the useful answer:

| Asked by | Readable, alone | Heard, alone | Readable, beside busy | Heard, beside busy |
|---|---|---|---|---|
| Speaking, from the final words | 165 to 199 | 279 to 328 | 201 to 269 | 387 to 579 |
| Typing, Voice open | 213 to 273 | 343 to 406 | 324 to 514 | 519 to 750 |
| Typing, Voice closed | 293 to 351 | - | 452 to 783 | - |

Other tests ran on the same machine during the busy part, which makes those slower than in an earlier rehearsal of the same journey (heard in 278 to 381 spoken and 359 to 788 typed). CI measures it on a machine of its own.

Before the change a question typed with Voice open was heard after 965 to 1,009 ms on the development site and 343 to 406 on the production build after it. **Those two sites aren't a matched comparison;** the server's own hold went from about 500 ms to none.

**One request, asked three ways** (`run.sh same`, 14 of 14 locally): spoken, typed with Voice open, and typed in Chat, in three identical workspaces. Each hesitates, is asked first, says no, says a stray yes, asks again, says yes, and a second person approves. The same three times: the stored run and its plan, each step and how it ended, the approval, the change sent to the app, the receipt's outcome, the charge for the run, who did what in the audit trail, and the person's own messages, with one run, one write and one charge each. Not compared: the wording of the answers (only that each asks first and the last says what happened), what each step returned, and Voice minutes. Left out of the comparison: ids and the digests made from them, times, and the timing events only one of the two records. It is now one of the recovery workflow's journeys.

**Known limits:** Voice chooses how deeply to work from the question, so it may use more tools than Chat's Fast mode, and it doesn't get Chat's cross-department choice; a second question spoken while the first is being worked on isn't shown until a reload if its words are contained in the first, and the end of the first answer can show under it for a moment; a line typed just before the connection drops isn't sent again; an answer cut off by speaking shows after a reload; a yes typed in Voice to an approval seen only on the screen is read back first, which is stricter than Chat; turns typed in Voice are stored as Voice turns; an agent picked for Voice also answers what is typed; an owner setting that is itself a removed voice id is used as it is; the spoken times above leave out recognition.

**Not measured:** recognising speech and its accuracy, a real model, a real voice, and any device: all are stand-ins here.

**Needs the owner:** other sources say more of the voices Gravitre offers are removed on 2026-12-31 or were already changed by the provider: Adam has no suggested replacement, and Rachel and Josh may already speak with another voice. George, Daniel, Bill, Matilda and Jessica are in the same family. The provider's own table couldn't be opened from here. An agent saved with one of them may go silent, and no replacement is chosen for them.

**Limits from review 140:** `VOICE_INTERRUPT_INTENTS_V1` is off by default; before it is turned on, "stop talking" over a reply must also tell the page not to wait for an answer. A murmur that ends after a typed line was answered can leave the page waiting in the same way: until the next Voice turn, typed questions go to Chat. A correction spoken across a typed line stops what is running, which may be that typed question. A refusal isn't stored, so it's gone after a reload.

**Checks:** independent AI reviews 138 and 139 rejected earlier versions; review 140 accepted this one. 2,792 Voice tests and 585 on approvals and starting a goal; 3,489 website tests; types, lint and static checks clean. Journeys locally: the same request three ways 14 of 14, the timed question 7 of 7. The opening journey (11 of 11) and talking over a reply (5 of 5) ran before the last fixes and run again in CI. CI below.

**CI on `6e3d7221e8e990765d9e04420929681c69256c12` (tree `e0e90475f735545129a300e4b9264662a337ea07`): all seven passed**: [backend regression 52854075960](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52854075960), [static 52854075948](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52854075948), [startup 52854075811](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52854075811), [web code health 52854075759](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52854075759), [accessibility 52854075719](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52854075719), [Voice to Web, 14 journeys 52854075667](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52854075667) with `same` and `joined`, and [browser Voice 52854075761](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52854075761): talk, opening, talking over a reply, and the matched question.

Matched question in CI, on a machine of its own, 15 of each, every sample kept, p50 / p95 in milliseconds. The busy workspace kept its schedule: 5,250 page reads and 2,100 run starts, none failed or late.

| Asked by | Readable, alone | Heard, alone | Readable, beside busy | Heard, beside busy |
|---|---|---|---|---|
| Speaking, from the final words | 144 / 268 | 281 / 452 | 201 / 269 | 419 / 552 |
| Typing, Voice open | 216 / 238 | 360 / 434 | 368 / 468 | 575 / 714 |
| Typing, Voice closed | 405 / 520 | - | 1,033 / 1,158 | - |

Talking over a reply, 30 times: the reply went silent after 71 / 108 ms (worst 128), and the new question was usefully answered aloud after 489 / 775 ms. Reconnecting took 946 / 1,134 ms. Speech recognition, the model and the voice are stand-ins, and sound is measured where the page hands it to the machine: **not a device or provider result.** With 15 samples, p95 is the slowest one. A question typed beside a busy workspace with Voice open is heard after 575 ms at the median, over the 500 ms goal for spoken turns.

### Voice cut-ins, record numbers, sources and plain words · 2026-12-31 · sixteenth build

Synthetic only. M3 isn't certified by this.

**Voice fixed:**
- **Cutting in with a few words could leave the turn open for good.** The final words cut the reply off, and that threw away the "they have finished" signal right behind them. The answer waited an extra half second, the next cut-in didn't stop the reply, and the next words were added to the last ones: "Yes start it" and "Use Tuesday" became one request. The signal now survives. **The first fix alone was wrong:** the new turn then started before the old reply had been ended, and the stop ended the new turn instead, so a spoken "Yes" was lost. The matched journey caught it. A new turn now waits for the old reply to end, half a second at most. If that comes later still, the stop ends only the old turn. If they speak again during the wait, what they said goes with their next words, unless it was a stop, a cancel, a murmur or an echo. Each has a test.
- **A go-ahead that followed one that was cut off could skip the check of which draft the person had heard** (found by independent review 144, before this was pushed; an older path had the same gap). If the draft had been changed on another device in between, it could be approved unheard. Any words the approval rules accept as a go-ahead, "yes, send the email" included, are now tied to the draft that was read back.
- **Spoken record numbers.** "Ticket four two one one" is now read as 4211. "Ticket" and "incident" name a record by themselves; anything else needs "number", "no.", "ID" or "#". Where it isn't clear, the words are left as said.
- **A voice the provider has removed** no longer means silence in Voice: it speaks with the default voice and says so in the log. A preview never plays another voice in its place; it says the voice isn't available any more.

**Faster (ECO-002, ECO-003):** a workspace with no saved relationships no longer pays for a model call to look for names in them. The administrators' question endpoint went from 1.11 s to about 0.10 s, 15 tries each, same machine, stand-in model with a fixed 0.5 s; model calls went from 2 to 0, and from 8 to 7 for a Chat question that needs documents. An empty lookup also no longer counts as evidence from the relationship graph. This helps only workspaces without relationships.

**Pages and sources fixed:**
- Testing a data source now sends its saved sign-in, for five kinds that ignored it. A wrong key used to pass. A saved source with a wrong key will show an error at its next check.
- The workflow builder explains what is wrong when saving, previewing or running fails, says "Add a step first" for an empty workflow, and doesn't say a preview failed when the save did.
- Onboarding links to all apps; adding a source says where to upload a file; outcome pages show plain status words.

**Where a Voice turn's time goes** is now part of the matched journey's evidence, from the record the app keeps of every turn. **Its clock starts at the last word still being recognised,** so a spoken turn includes about 740 ms of the stand-in recogniser's own delay. A real recogniser's delay isn't known.

**Known limits:** the provider's real message for a missing voice is unconfirmed, and what was sent before it refused is lost once an hour for each server process; the expressive voice model has no such fallback; a restored voice can take an hour to return; a relationship added to an empty workspace may be missed for up to 30 seconds for the same question; two single digits before some words are still joined ("ticket seven one is enough" gives 71); longer runs of digits outside a record phrase can take in the next number word, as before; a REST or Elasticsearch source that answers 403 is shown as connected with a note that its sign-in couldn't be checked. With Voice still answering, a second typed line is answered in Chat, as text only. If the server takes over half a second to stop a reply, the next answer can be silent and its change can be refused. When two spoken lines are answered as one, the page is told only about the second, so it can go on waiting for the first. A cancel cut off by a murmur stays open until the next spoken request, so a newer draft made in Chat meanwhile can be dropped too; nothing is sent. With `VOICE_INTERRUPT_INTENTS_V1` off, "cancel the 3pm meeting", cut off within half a second, counts as a cancel. Reporting a cancel can add up to 1.5 s to the next answer. If they talk over that report, it isn't repeated; the draft is already withdrawn. The short pause that catches "yes… wait" covers plain go-aheads only, not "yes, send the email".

**Measured locally** (four of each, every sample kept, p50 / p95 ms to the useful answer heard; stand-in recogniser, model and voice; not a device or provider result):

| Asked by | Alone | Beside a busy workspace |
|---|---|---|
| Speaking, from the final words | 257 / 308 | 338 / 400 |
| Typing, Voice open | 298 / 314 | 400 / 499 |

Talking over a reply, 4 times on a development site: silent after 68 / 77 ms. CI measures more of each on a machine of its own.

**Checks:** 2,794 Voice tests, then 984 around the last Voice changes; 3,497 website tests, then 964 around the last page fixes; 588 on approvals and starting a goal; types, lint and static checks clean; journeys `matched` 8 of 8, `overtalk` and `talk` passed locally. Independent AI reviews 141 and 142 rejected earlier versions, 143 accepted, 144 rejected a later Voice change, 145 accepted its fix, and 146 accepted the longer go-aheads. CI below.

### A cancel that was talked over, and the consolidated candidate · 2026-12-31 · seventeenth build

The sixteenth build is `cbc1c5f9`, tree `397df7b9`; its first part is `c0b9e9bc`, pushed without CI because it would start held runs. On `cbc1c5f9`: [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52872485190), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52872484998), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52872485003) and [accessibility](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52872485027) passed. The [website check](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52872485012) **FAILED**: an older spoken journey still expected "ticket forty two" where Voice now passes on "ticket 42". It now expects exactly that; 6 of 6 pass locally on a real Postgres.

- **"Cancel it", talked over before it was answered, was lost.** The running work stopped, but a draft waiting for approval stayed, so a later "yes" could approve it, and nobody said what had already been sent. It is now kept until it is answered: the next reply withdraws the draft first and says what had gone out, also after a reconnect. The words never join the next request.
- **Checks:** 986 Voice tests, static check. Independent AI review 147 rejected the first version; 148 accepted.
- **This commit is the consolidated M3 candidate.** Restart, rollback, deletion and restore, two servers, browser Voice, Voice to Web, website, backend and the speed scorecard run on it. The four-machine load comparison doesn't: nothing here changes the page reads it measures, and M3A stays NOT PASSED on `b8a2892c` (1.64 against 1.50 on machine 3).

**CI on `73fca98809e411d80b7d263686afc4dbc3c6fa75` (tree `94c6412f`): all twelve passed.** [Backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52875001122), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52875001057), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52875001106), [website](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52875000939), [signed Voice Play](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52875000987), [restart](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52875000968), [rollback, 17 checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52875000979), [deletion and restore](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52875001067), [two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52875001042), [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52875001011), [browser Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52875000989), [speed scorecard, 7 checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52875001155).

Matched question, 15 of each, every sample kept, p50 / p95 ms. Stand-in recogniser, model and voice; browser, server and database share one machine.

| Asked by | Readable, alone | Heard, alone | Readable, beside busy | Heard, beside busy |
|---|---|---|---|---|
| Speaking, from the final words | 181 / 200 | 340 / 379 | 293 / 379 | **589 / 686** |
| Typing, Voice open | 267 / 306 | 431 / 544 | 486 / 546 | **772 / 944** |
| Typing, Voice closed | 450 / 526 | - | 1,201 / 1,416 | - |

The 500 ms goal for the first useful sound (p50) is met alone and **missed beside a busy workspace** on this shared machine. The extra time is spread: before the model 55 to 107 ms, moderation 15 to 32, first sound from the voice 82 to 114, the page starting to play 90 to 187. Talking over a reply, 30 times: silent after 69 / 87 ms (worst 101), next useful sound after 291 / 419 (worst 577); reconnect 627 / 830.

Scorecard, seconds, p50 / p95:

| Request | First useful, alone | Complete, alone | First useful, beside busy | Complete, beside busy |
|---|---|---|---|---|
| Simple text | 1.58 / 1.61 | 2.12 / 2.14 | 1.68 / 1.78 | 2.24 / 2.34 |
| Needs documents | 2.75 / 2.78 | 3.22 / 3.26 | 2.96 / 3.02 | 3.45 / 3.52 |
| Status of a goal | 0.08 / 0.10 | 0.54 | 0.12 / 0.13 | - |
| Voice, needs documents | 1.45 / 1.51 | 2.86 | 1.59 / 1.65 | 3.08 |
| Approved work: approval to first action | 0.08 | first action to verified 2.59 | 0.09 | 2.80 |

Simple and document text are no faster than before the change for workspaces without relationships: that change removed a call these two don't make. Of the 1.58 s for simple text, 0.68 s is the model call that judges whether the documents found answer the question. It stays: any request of six words or more is checked against the workspace's documents, and this check is what stops an unrelated one shaping the answer. A rule that skipped it for this wording would only speed up the test question.

### New knowledge at once, truthful sign-ins, and retired voices · 2026-12-31 · eighteenth build

`92f54eb89318b83f25ab696d08aaae944faf6949` (tree `cbe7c430`, no CI: it would start held runs) and `a8e2f9fdca4e800da8a8ba41788eb02e76c8ccb8` (tree `e1621489d9faddbee328e2d5a8e92612c35d30d5`).

- **Knowledge added to an empty workspace is found by the next question.** Only what the model named is reused for a moment; what the workspace has saved is read every time.
- **Seven retired voices** speak and show their approved replacements (Sarah as Talia, Eric as Eddie, George as Eldrin, Daniel as Finley, Bill as Wyatt, Matilda as Maisie, Jessica as Jade), also where an old ID is still saved or set by an override. A preview that plays a replacement says so. The voice model and other choices are unchanged. This carries production's isolated repair into development. How they sound wasn't heard.
- **"Cancel" withdraws only the draft it was said about,** never a newer one.
- **A REST or Elasticsearch source whose sign-in couldn't be checked says "Sign-in not checked",** not connected.
- **Spoken record numbers** survive hesitations and corrections.
- **ECO-002, ECO-003, decision:** each routing step uses the one before, and what could run side by side is about 2% of the time. No change there is justified; the slow name lookup was removed for workspaces without relationships (1.11 to 0.10 s). Not measured for workspaces that have them.

**Limits:** a draft that arrives just after "cancel" is answered is neither withdrawn nor mentioned, though a later "yes" still has it read back first; an edit made while a source is being checked can keep the old check's result; a server that accepts any sign-in looks checked; "move the ticket, uh, ten thirty" may be read as record 1030.

**Checks:** 2,826 Voice tests, 588 on approvals, 139 on voices, 247 on knowledge, 3,499 website tests; reviews 149 and 150 rejected, 151 accepted. CI: [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52879587382), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52879587458), [website](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52879587309), [accessibility](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52879587320) and [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52879587317) passed. [Backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52879587563) **FAILED**, one case of 4,515 in one part: a real, small fault, fixed below.

### Pages that say what is true, and the final M3 candidate · 2026-12-31 · nineteenth build

- **Work a Chat turn holds back for a page now always starts in the order it was handed over.** On a slow machine, a turn that had used up its waiting time let its next piece overtake the held ones. CI caught it; a test now shows it every time without the fix.
- **Six pages no longer say "none yet" before they have asked** (Agents, Connectors, Goals, Plays, Sources, Workflows). When no workspace is found, Connectors, Goals and Workflows say so and offer to try again.
- **A run that hasn't finished a step no longer says it reported a result.** One with an unconfirmed change still warns.
- **New workflow:** the outcome someone typed was lost; it is now the workflow's goal. In the builder the step library's tabs are named, new steps land in free space and scroll into view, and nothing covers the library or its legend.
- Agent and department names read as people write them.

Walked in a real browser on the local stand-in stack: Goals, Plays, Workflows (create, add, connect, save, run, approve, run page), Sources, Connectors, Marketplace, Schedules, Intelligence, Notifications, agent creation and settings.

**Checks:** 3,510 website tests, 4,515 cases of the failed backend part locally (one needs a package that isn't here), types, lint and static checks. Reviews (independent, AI) 152 rejected, 153 and 154 accepted.

**This is the final M3 candidate.** Every free check runs on it, with one four-machine load comparison. **Set before the run:** same workload, same limits (each machine's slowdown at most 1.50, approval to start at most 2 s, all errors counted); all four must pass; nothing is averaged; it isn't repeated. If any machine misses, M3A stays NOT PASSED and goes to the owner with the numbers. The saved traces show no single cause left: the extra time is spread over the database, the shared Python process and thread hand-overs while Chats run beside the page.


### M3 candidate `b9f45171`: twelve of thirteen checks pass, the load limit doesn't · 2026-12-31

Commit `b9f45171f1109d46d05d16937bdebfbc8ef4ea1d`, tree `06af8482546fd95ada743029c470863b95d39fcd`. Synthetic only: stand-in models, speech and apps. No paid call, no hosted service.

**1. The four-machine load run: NOT PASSED.** [52887068817](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068817), artifacts 18300825969, 18299394703, 18300761269, 18301215930. Scored by the rule set before it. The quiet workspace's page reads, ms:

| Machine | Processor | p95 idle / burst | Ratio, limit 1.50 | p99 idle / burst | Slowest approval to first step, limit 2 s | Errors | API memory, MB |
|---|---|---|---|---|---|---|---|
| 1 | EPYC 9V45 | 26 / 35 | 1.3462 | 32 / 49 | 0.12 s | 0 | 1,435 |
| 2 | EPYC 7763 | 30 / 47 | **1.5667, missed** | 34 / 62 | 0.18 s | 0 | 1,392 |
| 3 | Xeon 6973P | 32 / 43 | 1.3437 | 35 / 70 | 0.14 s | 0 | 1,442 |
| 4 | Xeon 8370C | 31 / 43 | 1.3871 | 33 / 68 | 0.18 s | 0 | 1,411 |

- The other 19 checks passed on machine 2, and all 20 on the others. Every read stayed under the 500 ms p95 and 1.5 s p99 limits.
- The miss is on the same processor type as the last one (1.64 on `b8a2892c`).
- **Not scored, but it matters:** later in the same run, this build took two more turns on each machine beside the old one. Its ratios there were 1.52 to 1.97, over 1.50 on all four machines (1.42 to 2.07 last time). So this isn't one unlucky machine.
- The slowest tenth of reads waits longer everywhere at once: database 18 to 25 ms on machine 2, the API's own loop 4 to 8, waiting for a thread 0.5 to 4. The machine-by-machine records point at run starts: 7 to 12% of the quiet workspace's reads went over the limit while a run was starting beside them, and about 2% or less with nothing beside them. Starting a run asks the database 36 things in one thread, and pages wait for the same processor core. The next build cuts that to 29.
- The limit, workload and scoring are unchanged. Cesar's directive of 2026-12-31 allows one targeted fix, then one final four-machine run on the final candidate.

**2. Against the build M3 started from (`0d95fd0a`): faster on all 18 measures.** Same machines, eight pairs of turns; ranges of the eight p95s, in seconds:

| Measure | Before | Now |
|---|---|---|
| Page read beside a busy workspace | 0.218 to 1.113 | 0.042 to 0.059 |
| First useful reply, simple, busy | 2.94 to 9.97 | 1.80 to 2.09 |
| First useful reply, with evidence, busy | 6.42 to 18.96 | 2.99 to 3.23 |
| Whole reply, with evidence, busy | 7.46 to 22.02 | 3.46 to 3.75 |
| Approval to first action, busy | 0.179 to 0.888 | 0.111 to 0.185 |
| First action to verified result, busy | 3.16 to 3.90 | 0.50 to 0.59 |
| Another workspace's queued job starts, busy | 4.17 to 4.41 | 0.12 to 0.20 |

The older build had charge faults on all four machines; this one had none.

**3. Speed scorecard: passed on the second attempt.** [52887068763](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068763). **Attempt 1 FAILED:** 24 of 25 timing lines were in the log when the script read it. All 50 questions had been answered. The likely cause is the script reading before the last line was written; it now waits up to 10 s for it, with the same check. The four checks after that point ran for the first time in attempt 2. Seconds, p50 / p95, 20 of each:

| | Alone, attempt 1 | Alone, attempt 2 | Busy, attempt 1 | Busy, attempt 2 |
|---|---|---|---|---|
| Simple: first useful | 1.597 / 1.613 | 1.533 / 1.547 | 1.691 / 1.773 | 1.571 / 1.586 |
| Simple: whole reply | 2.137 / 2.155 | 2.054 / 2.067 | 2.243 / 2.338 | 2.089 / 2.104 |
| With evidence: first useful | 2.756 / 2.808 | 2.652 / 2.666 | 2.972 / 2.996 | 2.715 / 2.717 |
| With evidence: whole reply | 3.236 / 3.292 | 3.120 / 3.135 | 3.476 / 3.514 | 3.185 / 3.196 |
| Status question | 0.083 / 0.097 | 0.061 / 0.069 | 0.112 / 0.122 | 0.067 / 0.073 |
| Voice, with evidence: first useful sound | 1.468 / 1.498 | 1.351 / 1.387 | 1.648 / 1.791 | 1.406 / 1.425 |
| Plan ready (6 of each, p50) | 0.268 | 0.241 | 0.314 | 0.240 |
| Approval to first action (6, p50) | 0.083 | 0.063 | 0.129 | 0.066 |

These are two runs on two machines, not an improvement. Stand-in models answer at a fixed pace, so real times will differ.

**4. Voice in a real browser,** stand-in speech, 15 of each, ms from the last word to the first useful sound, p50 / p95: spoken 240 / 271 alone and 341 / 404 busy; typed with Voice open 299 / 343 alone and 460 / 550 busy. The 500 ms median goal is met. The build before had 340, 589, 431 and 772 at the median in another run on another machine. Interruption within 300 ms on a real device stays **NOT PASSED**.

**5. The rest passed:** [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) (25,349 general and 14 partner-billing cases, none skipped; four live-provider cases deferred; `ENGINEERING_QUALIFIED`), [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068729), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068807), [website](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068713), [accessibility](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068822), [Voice to Web, 14 journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836), [browser Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068796), [restart](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068912), [rollback, 17 checks](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068847), [deletion and restore](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068815), [two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068879).


### Runs waiting partway, plain access messages, and the four written lists · 2026-12-31 · twentieth build

- **A run that stops partway for approval is now shown and announced everywhere:** Approvals, the sidebar and top-bar counts, Home, the Goals rail and the notice to approvers. Before, only runs waiting to start were. Each stop has its own ID, so a second stop is announced too.
- **The run page follows the server's approval rule.** It told members only admins can approve, though the server and the Approvals page let them. It now follows a run's own approver list, offers the decision to whoever may make it, and says plainly when a role can't.
- **Pages no longer show a false "none" or a stuck loader when no workspace is found:** Plays, Marketplace, Metrics, agent instructions and the start screen now say so.
- **"Waiting on the connected app" is now its own state.** Once a change is sent and until the app answers, Web, Chat, Voice, Goals, Runs and Schedules say so. They said "running".
- **A run cancelled after its change was sent now says so.** Cancelling can't take back a sent change, but every surface said only "cancelled". Now they say the change had already been made, or that it wasn't confirmed, and the run page doesn't offer to run it again.
- **An agent can go back to the standard voice.** The plan asked for it and there was no way to do it.
- **A question about a Goal that also asks for more is answered in two parts, at once and then the rest (M3B, M3C).** Asked "How is my goal doing? Check our documents too.", Chat and Voice first asked a model which lookup to make, then wrote one answer, and the verified status waited for both. Now the status is read from the Goal's record with the same fresh permission check as before, said first, and the model is told what was said and answers the rest. One path for Chat and Voice. It isn't used when the rest corrects the question, names another Goal or asks for an action, or when something waits for the person's answer. The scorecard's rule for "useful" is unchanged; when the documents' part arrives is now reported beside it.
- **Starting a run asks the database 29 things instead of 36 (M3A).** The seven were asked again moments after they had been asked or written: what may be approved is now saved in the same insert as the run, not in a second write; the workflow's name and the approver list aren't read back; workspace rules and each person's notification choices are read once per notice. Permission, approval policy, plan, allowance and usage are asked fresh, as before.
- **News about the business on two devices (M3A):** the two-server test now also measures a fall in won sales, checks at the same moment from two processes, leaves one device away for a second fall, and dismisses it on one device. Local result: 42 of 42 checks.
- **A change that may already have been made is sent once (M3A).** The plan asks that uncertain writes be reconciled, not reissued. The shared action layer already did that. Below it, nine connector helpers (HubSpot, Jira, LinkedIn, Marketo, NetSuite, PagerDuty, QuickBooks, Salesforce, Segment), Slack, webhooks and mail could still send the same change again by themselves after a server error, a timeout or a dropped connection. Now one rule (`connectors/resend.py`) covers all of them: a read is asked again; a change is sent again only if the app refused it (429) or it never left. Otherwise it is reported once and reconciled. A webhook's retry setting still applies, for deliveries that never left. Mail counts as sent once the server took it, even if the connection then ends badly, and a notice whose mail may have gone out isn't also sent through the workspace's own mail. Found by reading the code; no real duplicate is known.
- **Bounded waiting (M3A):** the run queue's calls to Redis now fail after 5 s instead of waiting without end; one slow answer no longer ends a run's claim; a job whose answer was lost is added again only if it isn't there, and is never also run elsewhere; repeated tries are spread a little apart so they don't return together; and one answer runs at most six reads at a time.
- **Two faults the new browser journeys found, fixed here:** the Goal page still said "Waiting for a decision" after its waiting run was cancelled, while Chat, Voice and the run page said cancelled. After the first part of a two-part answer, the page dropped its working status, so the answer looked finished while the documents were still being read; it now says "Reviewing context and memory" until the rest arrives. That second one came from this build's own change and was never pushed.
- **New journey, `cancel`:** the requester cancels a waiting run, then one whose change is already on its way; then the app answers "too many requests" while the change is checked, twice and then every time. Local result: 21 of 21 checks.
- **The proactive-update journey** now also asks "Why?", changes topic, turns updates off, chooses another voice and goes back to the standard one, and watches a two-part answer. Local result: 15 of 15 checks.
- **DEC-017:** a hosted website whose API address points at the machine itself is refused, and its build fails.
- **The speed script** now also times a plan asked for aloud, and checks that the wait for the documents is shown. It waits up to 10 s for the last log line before counting. What it checks is unchanged.
- **Written lists:** [who calls what](eco-006-edge-inventory-2026-12-31.json) (ECO-006, DEC-020), made by `backend/scripts/master_qa_edge_inventory.py` from the source and the [calls seen in synthetic journeys](eco-006-observed-calls-2026-12-31.json); [every workflow](eco-007-workflow-inventory-2026-12-30.json) with callers, run time and cost basis (ECO-007); [the older agent engine](dec-002-agent-engine-record-2026-12-31.md) (DEC-002); [every memory store](dec-011-memory-stores-2026-12-31.json) (DEC-011).
- **[Checks after deployment](PRIVATE_PILOT_CHECKLIST.md)**, section 7, corrected: what must pass before the pilot opens, and what stays not passed.

Walked in a real browser as an ordinary member on synthetic data: Approvals, the run page, Settings, Connectors and the data upload window.

**Limits:** several Slack notices go out one after another; Approvals' priority and type filters don't apply to runs waiting partway; a preview site with no API address set uses the production API today, as before (Cesar's call).

#### The missed machine

Machine 2 of run 52887068817 missed 1.50× (1.5667). From the stage records that run saved, for the 960 quiet reads during the busy part on each machine:

- **Not the cause:** database time inside the database barely moves (1.6 to 1.9 ms a Goal page), waiting for a connection is 0, no database call ran on the event loop, the host took no processor time away, and reads beside an approval missed no more often than reads beside nothing.
- **The cause:** the API's threads share one interpreter, and a page meets work in the same process that never gives way. While runs were being started, reads beside a start went over the limit in 11 of 120, 9 of 129, 2 of 93 and 7 of 113 cases on machines 2, 3, 1 and 4, against 6 of 280, 3 of 274, 1 of 299 and 5 of 277 beside nothing. A start asks the database 36 things in a row in one thread. Reads beside another page were slower too; pages can't give way to each other.
- **The fix:** fewer questions per start, listed above. Locally, under the same busy load, one run each: a start takes 87 / 105 ms (p50 / p95), 114 / 141 on `f0cc196a`; the Goal page 29 / 61 ms, 33 / 66 before.
- **Tried and dropped:** a shorter interval for handing the interpreter over (1 ms instead of 5 ms). Locally: 49 ms in the burst with and without it. Stopped after one run of each because it moved nothing.
- **Tried first and removed: a start that steps aside for pages,** 0.1 s at most. It moved the bottleneck. One workspace's starts go one at a time, so at four a second the longer ones piled up: p95 from asking to answer was 8.0 s and 29 s in two half-hour runs, against 0.6 s on `f0cc196a`. The first of those runs still passed every check, because all the work finished; the second failed one. It was never pushed.
- One final four-machine run on this build decides the gate. The limit, workload and scoring are unchanged, and every machine must pass.

#### Checked before pushing

Local, synthetic. CI on the pushed commit is recorded separately and decides.

- Backend: 1,663 affected tests, then 116 more with a real Redis (the queue tests need it); 77 against a real Postgres. Static check of 1,619 files, 0 findings. Website: type-check clean, lint 0 errors.
- Three database tests were corrected, none loosened. The SLA Rescue test expected one approval notice for the reviewer; since this build a stop inside a run is announced too, so it now names both, with the exact link and read state. Its query helper kept only the last ordering; it now keeps them all, as the real client does.
- Browser journeys on this build with tracing on, all passed: Goal partly done 17, app unavailable 22, uncertain result 30, access removed 35, customer 17, outsider 17, sync 10, same action in every place 14, voice 10. One earlier traced try of "Goal partly done" failed at its third check; the same journey passed 17 of 17 traced now and untraced before.
- Independent AI reviews 159 and 160 (started by this session, read-only): 159 rejected twice for uncertain queue and mail answers, then the last point was fixed; 160 accepted the code, including the seven removed calls.
- **Two limits named in the first version of this entry are fixed in the follow-up below:** a plain error when the queue's answer is lost while a person starts a run, and a Reject button the server would refuse.


#### The plan's performance requirements of 2026-12-30, against the code

Read from the code at this build by an AI agent this session started, then checked for the rows acted on. "Exists" means the mechanism and its tests are there. Nothing here is a claim about production settings.

| Requirement | Where it lives | What was missing | Now |
| --- | --- | --- | --- |
| Workspaces take fair turns | `workers/workflow_queue.py`; the load test's "at most one run of each other workspace ahead"; `20261230180000_workspaces_take_turns.sql` | Agent jobs and document ingestion were first come, first served across workspaces | **Needed for M3, fixed.** The workspace worked on longest ago goes first, then its oldest job |
| Pages kept apart from background work | `core/page_first.py`, `core/io_pool.py`, the separate run worker | A run start asked the database seven things twice while pages waited beside it | 36 calls to 29 |
| Bounded connector use | Rate limit for each connection (`connectors/dispatch.py`) | One answer could run any number of reads at once | **Needed for M3, fixed.** Six at a time |
| Backpressure | 429 with a retry time; the worker takes one run at a time; the queue refuses when Redis is gone | An earlier version of this table said nothing limits how many runs a workspace may have waiting. That was wrong: the database allows one unfinished run per workflow (`idx_workflow_runs_active_unique`), so the limit is the number of its workflows | **Already met.** A limit per workspace would be a plan rule for Cesar. Recommended: none until real use shows a need, since turns already stop one workspace holding up another |
| Explicit time limits | Database 120 s, model 20 to 60 s, each connector its own | The run queue's Redis calls had none | 5 s |
| Who retries, how often, how spread | Three tries for a tool call, three for a model call, five deliveries of a run, then set aside | Connectors repeated changes below the layer that forbids it; no spreading anywhere | Fixed in this build |
| Uncertain writes reconciled | `tool_service.write_retry_is_safe`, `write_recovery_service.py` | As above | Fixed in this build |
| Known answers without a model | Goal status and connector status | "Did it send?" and "is it approved?" still go through a model, which reads the same records | **Not needed for M3:** no listed limit or matched measure depends on it. For the shared foundation work |
| Model size by need | Tool-loop answers move up a size when a change is involved | The live answer always uses the medium size | Unchanged: a smaller one needs a paid quality comparison |
| Cache-friendly instructions | `prompt_prefix_cache.py` | Text that varies with the question sits before some fixed rules on the live answer | **Later:** its effect shows only on a paid provider |
| Safe reuse of context | `org_state_cache.py`, `asked_once.py`, `tier0_cache.py`, each cleared when access or sources change | "May start work" and the billing gate are remembered for 30 s, membership 20 s, and cleared at once by a change made in Gravitre. A change made directly in the database waits that long | Unchanged. Approval is checked again under the run's lock at dispatch |
| Prepare while speech settles | `pipecat_voice/speculative_prefetch.py`, cancelled when the words change | Nothing for a listed limit | Unchanged |
| First complete grounded phrase | `cognitive_llm.py` speaks phrase by phrase | The verified Goal status waited for the documents | Fixed in this build |
| Voice stages measured apart | `voice_turn_trace.py` | How often a transcript changes before it is final isn't recorded | **Post-production:** the stand-in recogniser sends set text, so a count here would say nothing |
| Warm connections | Database pool; one client for each model provider; the voice is warmed when it opens | Connector and queue calls open a new connection each time | **Later:** a real app's connection time can't be measured with stand-ins, and approval to first action is under 0.2 s at p95 against a limit of 2 s |


### All 43 findings, one by one · 2026-12-31 · replaces the table of 2026-12-29

**38 of 43 have complete engineering evidence.** Three can only be proved after deployment (P27-01, ECO-008, DEC-013), ECO-001 is carried under ECO-002, and DEC-009 is open for Cesar's privacy decision. **None of the 43 is closed.** Links are to runs on `b9f45171`; findings touched since are owed again on the build that is finally pinned.

**How to read it.**
- *Engineering complete* means the code and its synthetic proof meet the finding's engineering criteria. **It doesn't close the finding.** Every finding also asks for the same evidence on the released build, a rollback and Cesar's approval, so the register's closure fields all stay false.
- *Named cases* are the finding's own tests, counted by name in the backend run's results. A few findings share tests.
- An older commit is cited only where the relevant code hasn't changed since.
- Physical, live and human checks are in [the pilot checklist](PRIVATE_PILOT_CHECKLIST.md), section 7, NOT RUN.
- Since Cesar's note of December 30, closing all 43 is a release obligation, not a blanket M3 gate.
- Checked row by row by a separate AI reviewer started by this session, which rejected eight rows of the first draft. Those gaps were fixed or the wording corrected.

**Release blockers: 29, and ECO-001 under ECO-002**

| Finding | What it asks for | Main code; tests added in | Evidence on `b9f45171` | Effect seen downstream | Engineering | Engineering gap | Still needed live |
|---|---|---|---|---|---|---|---|
| ECO-001 | One authority decides each request | `operators/agent_intelligence.py`; `a6e318fe`, `ed54d7d6` | 8 of 8 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | Counted under ECO-002, not a separate fix | Under ECO-002 | — | — |
| ECO-002 | One authority decides each request, from every way in; step times and order recorded | `operators/agent_intelligence.py`; `3af27908`, `43c4b916`, `35dbc5bb` | 200 of 200 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836); [scorecard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068763) | A joined chat request ends in one approved change, one receipt and one charge, read back separately; refusal, cancel, removed access and replay change nothing. Each routing step uses the one before; about 2% of the time could overlap, so no change | **Engineering complete** | None | Live app readback |
| ECO-003 | Context reads measured, run side by side, kept to the workspace | `services/unified_retrieval_service.py`; `43c4b916`, `ef12f3fe`, `6c352423` | 66 of 66 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [scorecard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068763) | Chat's answer uses the measured read; another workspace's text is never returned. Beside a busy workspace, finding documents takes 42 of 45 ms at the median and company context 3, and vector and keyword search already run side by side, so more concurrency saves at most 3 ms. Workspaces with saved relationships weren't measured | **Engineering complete** | None | Same check on the released database |
| ECO-004 | One finished sentence is one turn | `services/pipecat_voice/transcript_relay.py`; `43c4b916`, `63016431`, `38c26f39` | 109 of 109 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [browser Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068796); [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836) | One turn saved and one reply after repeated finals, a reconnect and an interruption | **Engineering complete** | None | Real speech provider on a phone and a computer |
| ECO-005 | Connected, limited and missing apps each behave correctly | `connectors/connector_availability_service.py`; `43c4b916`, `59053b36`, `ed54d7d6` | 93 of 93 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836) | A change on the stand-in ticket system read back separately; no change without permission or connection | **Engineering complete** | None | Live app readback for each app |
| ECO-009 | Voice talks and listens properly | `services/pipecat_voice/transcript_relay.py`; `43c4b916` | 48 of 48 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [browser Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068796); [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836) | Joined Voice, Chat and Web journey ends in one verified change; interruption, overlap and reconnect lose no turn | **Engineering complete** | None. First useful sound at the median: spoken 240 ms alone, 341 busy; typed with Voice open 299 and 460. Stand-in speech | Conversation on real devices; interruption within 300 ms p95; sound quality |
| ECO-011 | No silent switch of path because of wording | `services/unified_turn_classical_fallback.py`; `43c4b916` | 24 of 24 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | Each hand-off carries a typed reason; tool events match on both paths | **Engineering complete** | None | Live share of requests on each path |
| ECO-012 | Each hand-off reason is known and never claims success | `services/unified_turn_fallthrough.py`; `ed54d7d6`, `43c4b916`, `69caf2fd` | 57 of 57 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | Every reason tested; none reports a change that didn't happen | **Engineering complete** | None | Live stop and hand-off check |
| ECO-013 | A finished result can't be overwritten | `services/execution_plan_authority.py`; `59053b36`, `3874e8bf`, `a6e318fe` | 253 of 253 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836) | Saved result stays after a late reply, cancel or removed access | **Engineering complete** | None | Live readback on every surface |
| ECO-015 | An app is only ready for what it can do | `connectors/connector_availability_service.py`; `43c4b916`, `4fdb58fb`, `bbe2c1ee` | 51 of 51 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | Each caller is refused what the account wasn't granted | **Engineering complete** | None | Live permission check per app |
| P27-01 | Deployed version, health and rollback | —; `925aad7c` | 16 of 16 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [rollback](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068847) | Rollback to `20867a4b` keeps finished work and adds no second change; no deployed commit was looked at | **Engineering complete** | None | Same commit on web, API and worker; live rollback rehearsal |
| P27-02 | Agent, Play and workflow as one journey | `workflows/execution_engine_runtime.py`; `a6e318fe`, `59053b36`, `6c352423` | 32 of 32 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836) | Saved run read back from the stand-in app with workspace-safe links | **Engineering complete** | None | Live app readback |
| P27-03 | Events claimed, sent and settled once | `services/execution_outcome.py`; `59053b36`, `e47ef19b`, `73cb4ea2` | 241 of 241 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [restart](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068912) | Retries on real Postgres deliver once | **Engineering complete** | None | Live delivery readback |
| P27-04 | Refused means nothing changes; approved means exactly that change | `workflows/execution_engine_runtime.py`; `59053b36`, `a6e318fe`, `6c352423` | 34 of 34 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836) | Zero writes after refusal; one exact write after approval | **Engineering complete** | None | The same on one live test account |
| P27-05 | A crash mid-change neither repeats nor loses it | `services/execution_outcome.py`; `59053b36`, `c4510a4d`, `43c4b916` | 144 of 144 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [restart](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068912); [two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068879) | The API was killed during a sent change and restarted: no repeat; unstarted work reversed once; unclear charges held for a person | **Engineering complete** | None | Live restart; recovery settings on at release |
| P27-06 | Workspaces stay apart; no private text in traces | `workflows/execution_engine_runtime.py`; `59053b36`, `ed54d7d6`, `6c352423` | 29 of 29 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068879); [deletion and restore](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068815) | Another workspace is refused on both servers; traces carry no raw text | **Engineering complete** | None | Same check, and logs, on the released build |
| P27-07 | Voice quality signed off | `services/pipecat_voice/transcript_relay.py`; `43c4b916` | 11 of 11 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [browser Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068796) | First useful sound measured in a real browser with stand-in speech | **Engineering complete** | None. First useful sound met 500 ms at the median, alone and busy; the build before it missed once beside a busy workspace (589 ms) | Sign-off on real devices, by a person |
| P27-08 | A worker crash leaves the website's server up | `workers/isolated_workflow_supervisor.py`; `e47ef19b`, `59053b36`, `ed54d7d6` | 247 of 247 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [restart](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068912) | The API answers while its worker is killed and restarted | **Engineering complete** | None | Live restart |
| DEC-001 | No ungoverned switch because of a phrase | `services/unified_turn_classical_fallback.py`; `43c4b916` | 24 of 24 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | Same as ECO-011 | **Engineering complete** | None | Live share of requests on each path |
| DEC-002 | Callers, matching abilities, approvals and rollback known before retiring the older engine | `operators/react_engine.py`; `43c4b916` | 24 of 24 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836) | Nothing retired: the [record](dec-002-agent-engine-record-2026-12-31.md) recommends keeping it | **Engineering complete** | None | Cesar may still choose to retire it |
| DEC-003 | Typed hand-off reasons, each tested | `services/unified_turn_fallthrough.py`; `43c4b916`, `69caf2fd` | 54 of 54 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | Same as ECO-012 | **Engineering complete** | None | Live stop and hand-off check |
| DEC-004 | Which account wins; expired and disconnected accounts | `connectors/connector_availability_service.py`; `43c4b916`, `ed54d7d6` | 41 of 41 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | The right account is used; expired and disconnected ones are refused | **Engineering complete** | None | Live accounts in each state |
| DEC-005 | A late plan or Voice reply can't replace a finished action | `services/execution_plan_authority.py`; `3874e8bf`, `a6e318fe`, `59053b36` | 125 of 125 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836) | Same as ECO-013 | **Engineering complete** | None | Live readback on every surface |
| DEC-006 | Only one place finishes a run | `services/execution_outcome.py`; `73cb4ea2`, `59053b36`, `e47ef19b` | 271 of 271 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [restart](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068912) | One finish and one set of notices under a race | **Engineering complete** | None | Live readback |
| DEC-010 | No stale words after a correction or interruption | `services/pipecat_voice/transcript_relay.py`; `43c4b916`, `38c26f39` | 79 of 79 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [browser Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068796); [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836) | Corrected Goal replaces the first; old sound stops and isn't replayed | **Engineering complete** | None | Real device and speech provider; 300 ms p95 |
| DEC-012 | Real entry points reach saved results | `lib/backend-proxy.ts`; `46e71319`, `59053b36`, `43c4b916` | 55 of 55 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836) | A request from the website ends in a saved run and its notice | **Engineering complete** | None | Live readback |
| DEC-015 | Browser Voice connects to the right place and workspace, and reconnects | `lib/pipecat-voice-client.ts`; `46e71319` | [browser Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068796); [website](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068713) | Connected and reconnected in a real browser; another person's connection refused in a scripted check | **Engineering complete** | None | The released address, from a real browser |
| DEC-016 | Voice requests forwarded with identity and workspace to the right server | `app/api/voice/session/turn/route.ts`; `46e71319` | [browser Voice](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068796); [website](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068713) | One turn passed on as sent; 401 and 403 returned as such (8 cases in `dec016-voice-turn-stream.test.ts`) | **Engineering complete** | None | The released address; this route's sound |
| DEC-017 | A missing address can't point the website at localhost | `lib/public-urls.ts`; `46e71319` | [website](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068713) | On a hosted site a localhost address is refused, and the build fails; a missing one uses the fixed production API | **Engineering complete** | None | Read the released address; one signed-in request |
| DEC-018 | No leftover phrase list decides the path | `services/unified_turn_classical_fallback.py`; `43c4b916` | 24 of 24 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | Same as ECO-011 | **Engineering complete** | None | Live share of requests on each path |

**The other 13**

| Finding | What it asks for | Main code; tests added in | Evidence on `b9f45171` | Effect seen downstream | Engineering | Engineering gap | Still needed live |
|---|---|---|---|---|---|---|---|
| ECO-006 | Who calls what, marked active, inactive or unknown | `../scripts/master_qa_edge_inventory.py`; `43c4b916`, `73cb4ea2`, `603a4ce7` | 36 of 36 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836) | 9 of 9 list tests; 14 of 14 synthetic journeys traced on the twentieth build | **Engineering complete** | None. Unknowns are listed as unknown, and nothing was removed | What real traffic uses; an owner for each unused module |
| ECO-007 | Every workflow's triggers, callers, secret names, required checks and cost | —; `4bf53872` | 2 of 2 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | All 199 listed with a lane, callers, recent run time and outside keys; runner cost is nil for a public repository | **Engineering complete** | None | Protected-environment settings; CH-68, retiring workflows, is Cesar's decision |
| ECO-008 | Compare the two website hosts | `lib/public-urls.ts`; `925aad7c` | — | — | **Post-production only** | None: only live facts are asked for | DNS, commit, traffic and cost of both hosts; Cesar decides on the old one |
| ECO-010 | A final result reaches each consumer once | `services/execution_outcome.py`; `73cb4ea2`, `e47ef19b`, `a6e318fe` | 245 of 245 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [restart](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068912) | One outcome, one notice and one charge after a crash or a repeat | **Engineering complete** | None | Live readback |
| ECO-014 | Two run tables agree, or fail closed | `services/execution_outcome.py`; `73cb4ea2`, `59053b36`, `e47ef19b` | 271 of 271 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | 338 of 338 copies agreed on `fbcf837f`, and that code is unchanged since; the steps without a copy belong to runs waiting for approval and nothing reads that copy | **Engineering complete** | None | Same comparison on the released database |
| DEC-007 | Readers and undo listed before merging tables | `services/execution_outcome.py`; `73cb4ea2`, `59053b36`, `e47ef19b` | 270 of 270 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | No merge; readers and undo written down | **Engineering complete** | None | None beyond the two above |
| DEC-008 | Two audit stores show the same history | `audit/query.py`; `fe4cfe50`, `565de8a2` | 73 of 73 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | Every act with a person and a resource is in both, except voice sound events on purpose and Goal acts from before; compared on four machines of `fbcf837f`, that code unchanged since | **Engineering complete** | None | Read the hosted table's columns first |
| DEC-009 | Speed records linked to a turn, with cost and privacy approval | `services/unified_turn_pipeline_bridge.py`; `cbe45a75` | 9 of 9 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | Stage times and model cost are saved; the link to a message is off | **Engineering open** | Cesar's privacy decision: may a speed record carry a message ID? Then one turn read back | — |
| DEC-011 | Every memory store: owner, callers, age and deletion | `services/context_assembler.py`; `6c307ceb` | 32 of 32 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [deletion and restore](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068815) | [62 stores listed](dec-011-memory-stores-2026-12-31.json); workspace separation and deletion tested | **Engineering complete** | None | Age limits Cesar approves; same check on the released database |
| DEC-013 | A named owner for each website host | `lib/public-urls.ts`; `925aad7c` | — | — | **Post-production only** | None: only live facts are asked for | Same as ECO-008 |
| DEC-014 | Voice settings match the real account | `services/pipecat_voice/stt_factory.py`; `7bde23a2` | 6 of 6 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | Retired voice IDs are replaced wherever they were saved; the voice model is unchanged | **Post-production only** | None: the rest needs the real account | Read the hosted voice model; live provider check; hear the new voices |
| DEC-019 | Readers agree before changing copies | `services/execution_outcome.py`; `73cb4ea2`, `59053b36`, `e47ef19b` | 276 of 276 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752) | No change made; same comparison as ECO-014 | **Engineering complete** | None | Same comparison on the released database |
| DEC-020 | Calls from website, database and workers included in the list | `../scripts/master_qa_edge_inventory.py`; `73cb4ea2` | 5 of 5 named cases; [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752); [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068836) | Same list as ECO-006 | **Engineering complete** | None. Unknowns are listed as unknown | What real traffic uses |

## 2026-12-31 — M3: what the checks on `44334de0` found, and three gaps closed before the scored run

Follows the entry for `44334de0dfb65c5d36b60905729a19cd3467e2da` (tree `1bbfeba1e6384b7ca2be09fa128cf661d218e49e`). M3A, M3B and M3C stay **OPEN**. The scored four-machine comparison has not run on this code.

**Three checks failed on `44334de0`. None was a product fault, and all three are kept here as failures.**

| Check | What failed | Cause | Fix |
|---|---|---|---|
| Phone approvals, run 52936523234 | Five cases on two screen sizes | The sample runs didn't say whether the viewer may approve, which the server now sends, and expected the old wording | Samples and wording corrected in `b9d94c74ddfa3f50683a73bad4c1dec3c00cc417`. Run 52938755602 passed |
| Backend tests, run 52936523623 | `test_tier_0_cache_still_hits_before_router` | The chat turn now has a wrapper, and the test read the wrapper's file | It reads the function inside. Two more tests that guard against an old crash were reading the wrapper as well: they passed, but could no longer fail. They are corrected too |
| Voice to Web, run 52936523303 | The new `cancel` journey; the other 14 passed | `run.sh` didn't start the website for it | Added. No other journey has the gap |

**Closed in the code**

- **Workspaces take turns for agent jobs and document ingestion.** Both were first come, first served, so one workspace's backlog held up the rest. `20261230180000_workspaces_take_turns.sql` changes only the order. Proof on real PostgreSQL: `tests/db/test_workspaces_take_turns_pg.py`. Not applied to any managed database.
- **A start by hand whose queue never answers.** The person got a plain error, which invited a second start. They now get the run, marked as not confirmed, and are told to check it before starting another. It is not run a second time. If it never reached the queue, nothing starts it: an admin cancels it, or stale-run recovery closes it when that is switched on. Both take its charge back (`20261229150000`). The Workflows list, workflow page and builder show this; Lite, operator actions and recommendations don't yet.
- **The builder no longer says "Run failed" about a run still going after two minutes.** It says to check the run and gives its last status.
- **Reject on the run page.** The person who asked for a Goal's run is no longer offered a rejection the server would refuse, and is told why. The server's rule is unchanged.

**Browser coverage.** 36 journeys in `e2e/front-journey` were run by no check. `phone-approvals.yml` now runs them on desktop and phone sizes. They are simulated browsers, not devices.

**DEC-009: a private way to follow one answer's timings, for Cesar to decide. Nothing is switched on.**

The live answer path saves how long each stage took to `ai_pipeline_latency`: workspace, stage, milliseconds. Those rows can't be joined into one answer, because the path passes `message_id=None`. Document search and the older answer path can already save a message ID with their own timings; this note changes neither.

- **Recommended:** a random ID made at the start of each turn and saved only on that turn's timing rows, in a column of its own. It is never derived from the message, person or conversation, and is not saved on any of them or written to logs. A row must never hold both this ID and a message ID, or the two would link. No text, name or conversation ID is added.
- **How long:** 30 days, the shortest the cleanup allows for this table (`services/data_retention.py`). Today's setting is 365 days and covers several tables at once, so this table would need a setting of its own.
- **What it can't do:** answer "why was this person's reply slow?" A message ID could, but it ties the timings to a stored conversation. That is the part that needs a privacy decision, so the live path keeps it empty.
- **What remains:** a very precise time of day could still suggest which message a row belongs to. Saving the hour instead would remove that.

**Independent review 161**, by a separate AI reviewer started by this session: first **REJECT**, because the new message promised that Gravitre would continue a run nothing continues; then **ACCEPT** once the words were corrected.

**Speed on `44334de0`** (scorecard run 52936523328, stand-in models, one hosted machine; 164 of 164 answers good, none timed out). Medians, quiet then beside a busy workspace: useful first audio 0.071 and 0.101 s; the spoken plan's first words 2.303 and 2.409 s; approval to first action 0.074 and 0.086 s; first useful words of a Goal's status 0.077 and 0.122 s. For a question about a Goal and documents, the first words are the Goal's status; the part from the documents follows and finishes at 2.077 and 2.189 s.

## 2026-12-31 — M3: the final candidate, and the one scored four-machine run (every machine under 1.50×)

**Candidate:** `0cfd142b5dbbd48864a1f479f4e465442b475a77`, tree `198beee899fa784257bbfeef4e966e210889a6b3`. The scored run is on `5f8856d5a1d99e737d6b197ea4beea9a8211bf30`, which changes one comment line in the workflow; `backend/app`, `apps/web`, `supabase` and `scripts` are identical. Synthetic only. **M3A, M3B and M3C are not certified:** independent review of this evidence, then Algo's acceptance, are owed.

**The 13 checks on `0cfd142b` all passed:** [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52942117590), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52942117610), [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52942117697), [website](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52942117558), [accessibility](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52942117583), [approvals and the 36 added browser journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52942117699), [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52942117641), [Voice in a browser](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52942117740), [restart](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52942117617), [rollback](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52942117670), [two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52942117714), [deletion and restore](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52942117778), [scorecard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52942117850).

### The scored run, [52947279770](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52947279770): PASS on each machine

A quiet workspace's page reads, alone and beside a busy one; 960 reads each, none dropped. The ratio is the two p95 values as saved, to the millisecond, not rounded.

| Machine | Processor | Alone p95 | Beside busy p95 | Slowdown, limit 1.50 | Beside busy p99 | Approval to first step p95, limit 2 s: sustained / burst |
|---|---|---|---|---|---|---|
| 1 | Intel Xeon Platinum 8573C | 34 ms | 47 ms | **1.3824** | 70 ms | 146 / 168 ms |
| 2 | Intel Xeon 6975P-C | 23 ms | 29 ms | **1.2609** | 51 ms | 95 / 117 ms |
| 3 | Intel Xeon 6975P-C | 27 ms | 34 ms | **1.2593** | 55 ms | 103 / 117 ms |
| 4 | AMD EPYC 9V74 | 25 ms | 34 ms | **1.3600** | 54 ms | 165 / 100 ms |

On every machine: 20 of 20 checks passed; no errors in 1,860 requests; 313 of 313 runs finished, with a worker killed mid-run; 36 approved changes, each sent once with one receipt; no charge faults; nothing seen from another workspace; at most one run of another workspace ahead.

**Faster than the build M3 started from (`0d95fd0a`): PASS** by the rule set beforehand, with no faults on this build. Median of eight pairs, this build's p95 as a share of the old one's: page read beside a busy workspace 0.14, idle 0.58; approval to result shown in the burst 0.21; first useful reply 0.45 to 0.73; another workspace's queued job starting in the burst 0.04.

**What the pass does not show**

- **The unscored turns are still over 1.50 on all four machines.** Later in the same run each build takes two longer turns, which also start, approve and follow a change every five seconds. This build's ratios there: 2.02 and 2.11; 1.58 and 1.59; 1.55 and 1.68; 1.75 and 1.80. The last candidate's were 1.52 to 1.97, so these are no better. In milliseconds the busy p95 was 37 to 75, against 175 to 1,329 for the old build. They were never the gate, but they say the margin depends on how much other work there is.
- **The processor that missed last time, an AMD EPYC 7763, wasn't among these four.** The pass is for the machines drawn.
- Both earlier scored misses stay recorded: they are not replaced by this pass.
- An hour-long load, split hosts and real devices stay **DEFERRED / NOT PASSED**.

### M3B and M3C: matched comparison with the M3A baseline `f0cc196a`

Same machine, documents, load and stand-in delays, in the order new, old, old, new. The new code was `44334de0`; what changed after it touches an unanswered start, one field on the run page and the order of queued agent jobs and ingestion, none of them on these timed paths. Medians in seconds, both runs of each; 20 attempts each, 6 for plans and approved work. No attempt was left out.

| Measured | Old, alone | New, alone | Old, busy | New, busy |
|---|---|---|---|---|
| Goal status: first useful words | 4.375, 4.927 | 0.097, 0.080 | 9.702, 7.641 | 0.082, 0.179 |
| Goal and documents: first useful words | 3.820, 3.884 | 0.098, 0.080 | 4.309, 4.227 | 0.147, 0.118 |
| Goal and documents: whole answer | 4.344, 4.423 | 2.222, 2.141 | 4.941, 4.854 | 2.246, 2.461 |
| Same, spoken: first useful audio | 2.475, 2.543 | 0.093, 0.090 | 2.543, 2.649 | 0.099, 0.143 |
| Same, spoken: finished | 3.925, 4.004 | 1.761, 1.748 | 4.146, 4.234 | 1.801, 1.876 |
| Simple question: first useful words | 1.619, 1.609 | 1.663, 1.594 | 1.787, 1.757 | 1.663, 1.851 |
| Plan, spoken | never said | 2.335, 2.446 | never said | 2.435, 2.514 |
| Approval to first action | 0.132, 0.107 | 0.100, 0.131 | 0.137, 0.092 | 0.145, 0.131 |
| First action to verified result | 2.988, 2.874 | 2.726, 2.967 | 2.928, 2.817 | 3.026, 2.840 |

- **Better:** Goal status, Goal and documents, typed and spoken; the plan is now said aloud.
- **No faster:** a simple question, approval to first action, and first action to verified result. For these the wait is mostly the stand-in model and app.
- **Not like for like:** the new build's first words are the Goal's status; the documents part starts later (1.58 to 1.64 s alone). Compare the whole answer for that question.
- Both old runs ended with a failed check, only because that build never says its plan (0 of 12 each).

### Stage times on the final build, as a first latency budget

Scorecard on `0cfd142b`, 164 of 164 answers good. p50 / p95 in seconds; six attempts give no p95. The stand-in model and app delays are included and fixed. **These are measurements to budget from. Cesar hasn't approved them as limits.**

| Stage | Alone | Beside a busy workspace |
|---|---|---|
| First byte, simple question | 0.042 / 0.059 | 0.051 / 0.060 |
| Simple question: useful, complete | 1.604 / 1.630, 2.149 / 2.175 | 1.690 / 1.712, 2.247 / 2.396 |
| Goal and documents: status, documents part, complete | 0.088 / 0.107, 1.575 / 1.596, 2.115 / 2.143 | 0.132 / 0.151, 1.649 / 1.716, 2.199 / 2.293 |
| Spoken: first useful audio, finished | 0.075 / 0.083, 1.686 / 1.755 | 0.130 / 0.150, 1.809 / 1.904 |
| Spoken plan | 2.363 / — | 2.473 / — |
| Database, whole simple question | 119 calls, 0.207 / 0.232 | 119 calls, 0.213 / 0.255 |
| Plan ready | 0.272 / — | 0.306 / — |
| Approval to first action | 0.086 / — | 0.089 / — |
| First action to verified result | 2.645 / — | 2.861 / — |
| Queued run starts, burst, slowest machine | — | 0.101 / 0.186 |

The 500 ms goal for first useful audio and 5 s for a spoken plan are met here with stand-ins and no speaker. The stand-in speech recogniser's own delay and a real speaker are not in them. The 300 ms interruption on a real device stays **NOT RUN / NOT PASSED**, and so does 200 ms to the first word of a simple typed answer, which stays a recorded miss.

## 2026-12-31 — M3: recorded speech, two faults it found, and the current candidate

**Candidate now:** `5c6839c16724d2244a68a889b75b5d95cc307a3c`, tree `0aab43272865a87d671f137d9a86df00e87dc274`. It replaces `0cfd142b`. The app differs in two backend files; the website and database are identical. `7708b7abca1ae8b7bf90653d81f6ffd63a21dbc6` adds one test and no app change. Synthetic only. **M3A, M3B and M3C are not certified: Algo's acceptance is owed.** A separate AI evidence reviewer started by this session first accepted the M3A and M3B evidence and rejected M3C, because recorded and noisy speech had never been turned into text. After reading this entry and the raw evidence it **accepts all three as synthetic engineering**, with the limits below.

**The ten checks the change affects passed on `5c6839c1`:** [static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52962721432), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52962721433), [backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52962721513), [scorecard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52962721469), [Voice in a browser and recorded speech](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52962721410), [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52962721421), [restart](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52962721408), [two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52962721488), [rollback](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52962721514), [deletion and restore](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52962721405). The website, accessibility and phone checks passed on `0cfd142b`, whose website is the same.

**The four-machine result was measured on `0cfd142b`, not on this build.** One of the two changed files is on a path that run times. For all eight timed questions, the old and new code make the same decision at the same cost (independent review 162). It wasn't run again. Whether that is enough for the final gate is for Algo and Cesar.

### What the recordings found

- **Fixed:** a recogniser writes "How is my goal, X, doing?" The punctuation sent the question to the model: 3.6 s to the first sound instead of 0.1 s, with the same answer. It is now answered from the record. The name must still be a saved Goal's, exactly.
- **Fixed:** an unclear yes was answered "Assistant Start Goal is still waiting". It now says "Start goal".
- **Known limit, left alone:** the consent rule doesn't take "Yes," with a trailing comma as a yes. It asks again. It is the most common failure in these recordings: the clear speaker repeated themselves in several runs, and sometimes ended up typing it. The rule already takes a bare "Yes" with no punctuation, so taking "Yes," as well adds little risk. It is still a change to consent, so it is Cesar's decision. Recommended: yes.

### What the test shows

Fixed recordings are heard by a free recogniser on the runner. The speakers are a voice model. The marks were set before the first run: 36 of 40 clean, 32 of 40 with other people talking 10 dB quieter.

| Forty recordings, ten speakers, to the recogniser only | Clean | Noisy |
|---|---|---|
| Names, numbers, dates and negations right | 38 of 40 | 35 of 40 |
| Words wrong | 5.6% | 6.9% |

The first run scored 36 and 33 with "Fresh Service" counted as wrong; it is only a spelling. **Misses, clean:** "HubSpot" twice. **Misses, noisy:** "HubSpot" twice, "Lopez" heard as "Lotus", ticket 58213 as 58230, and "refund" as "fund". Every negation came through.

**The same conversation, through the real Voice connection and by typing:** a hesitation, a no, a stray yes, a pause mid-sentence, a yes. Every way ended with the same run, approval, one change, one receipt, charges and governed audit entries. Self-approval was refused each time. What was saved in the conversation is what was heard.

**A question waiting under loud talk (5 dB, 0 dB, −5 dB):** something started only on a turn where a plain yes was heard. That was the third turn in the first run on the runner and the first turn in the second; locally none was heard, and a typed yes then started exactly one run. At −5 dB nothing was heard at all.

**What it doesn't show:** how well production's recogniser hears (**live provider, NOT RUN**), any microphone or speaker, how the production model would judge "Yeah, that's" (the stand-in gives no judgement, so Core starts nothing), or what the product does when a recogniser says it is unsure. Results vary between runs: the noisy speaker's yes was understood on the runner and in some local runs, and misheard three times in others.

### Corrections to the entry before this one

**Time to first useful sound in a real browser** was left out, and it is slower than the scorecard's figure, which stops at the server. Milliseconds from the final words, p50 / p95, 15 each:

| Build and machine | Spoken, alone | Spoken, busy | Typed with Voice open, alone | Typed with Voice open, busy |
|---|---|---|---|---|
| `44334de0` | 362 / 389 | **691** / 768 | 469 | **945** |
| `0cfd142b` | 301 / 346 | 491 / 575 | 394 / 548 | **711** / 822 |
| `5c6839c1` | 399 / 450 | **629** / 880 | **502** / 660 | **1,015** / 1,216 |

- The Voice code barely differs between these builds; the machines do. **Bold is over 500 ms.** A spoken question stays under it in a quiet workspace. Beside a busy one, with everything on one four-core machine, two of three builds went over. No approved limit covers that case.
- **The 500 ms goal is a live, real-device gate and stays NOT PASSED.** Its [recorded definition](voice-browser-timing-20261213/README.md) is "end of user speech, real providers and devices", so the recogniser's wait counts and this evidence can neither pass nor fail it. It is at risk: Gravitre's own part already uses about 390 of the 500 ms.
- **From the end of speech, with stand-ins:** 1,132 ms alone and 1,346 ms busy on `5c6839c1`. Of that, 742 ms is the stand-in recogniser's fixed wait, and about 390 and 600 ms are Gravitre's. Of Gravitre's part, 108 and 188 ms is the page's deliberate buffer against stutter.
- **A question about documents alone isn't under 500 ms.** The documents part starts at about 1.5 to 1.6 s, mostly fixed stand-in model time. The quick first words are a Goal's status. Whether the goal covers such questions, and whether to set a limit beside a busy workspace, are for Cesar.
- An interruption silenced the page in 69 ms (p95 79, 30 tries), simulated client. On a real device it stays **NOT RUN / NOT PASSED**.

**Phone coverage:** in the approvals and 36-journey job, 97 of 252 phone cases are skipped and 8 of 42 test files don't run at phone size, by design.

**Scorecard on `5c6839c1`:** no slower than on `0cfd142b`. Medians alone / busy: Goal status first words 0.066 / 0.073 s; Goal and documents complete 2.036 / 2.125 s; spoken plan 2.244 / 2.255 s; approval to first action 0.064 / 0.059 s.

**The same conversation over a slow, uneven connection** ([run 52967840137](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52967840137), recorded job, 30 checks, on `7708b7ab`): speech arrived up to 0.4 s late, 0.18 s typically, in bursts. The stored results match the typed conversation. **On this line the spoken yes never got through:** it was heard as "Yes,", asked again three times, and then typed, so here the approval of the start came from typing. The final words came about 0.16 s later. Only speech on its way in was delayed; there were no lost packets or long stalls. Dropped connections are covered by the reconnect tests.

### For acceptance: one page

| Gate | Evidence for it | Doesn't cover | AI reviewer | Algo |
|---|---|---|---|---|
| M3A | [Four machines](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52947279770), each at or under 1.50 (1.38, 1.26, 1.26, 1.36) with no errors; [scorecard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52983216820); [restart](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52987448666), [two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52987448760), [rollback](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52987448686), [restore](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52987448602) | The four machines ran `0cfd142b`, not this build, which has since changed how documents are searched. AMD EPYC 7763 wasn't drawn. Hour-long and split-host load | Accept, on `40c404dd` | Owed |
| M3B | [Ticket journey, Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52983216749); [Chat finds documents saved as the app saves them](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52983216820); matched comparison with `f0cc196a`, medians in a quiet workspace: Goal status first words 4.4–4.9 to 0.08–0.10 s; Goal and documents, whole answer 4.3–4.4 to 2.1–2.2 s, spoken 3.9–4.0 to 1.7–1.8 s | Simple questions and approved work are no faster. The comparison ran `44334de0`, not this exact build. | Accept, on `40c404dd` | Owed |
| M3C | [Browser Voice, recorded speech and a slow connection](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52987448671) | First-audio and 300 ms interruption goals on real devices; production's recogniser. Speakers are a voice model | Accept, on `40c404dd` | Owed |

### 148 of 150 pages opened, and what that found

**These fixes are now in the M3 candidate, `40c404dd` ([below](#the-candidate-with-that-fix-40c404dd)).** When this was written the candidate was `5c6839c1`, and they came after it, on `development`, and carry their own checks.

148 of the web app's 150 pages were opened locally with synthetic data ([page by page](m3-page-check-2026-12-31.json)). 146 were opened four ways: as an owner and as a member, on a desktop and a phone. The two data source pages were opened two ways. All 148 answered, and none was wider than its screen. The first owner desktop pass ran `5c6839c1` itself; the others ran it with these fixes, some still uncommitted. Not opened: `/docs/[...slug]` and `/models/[id]`, which need a record this data doesn't have. Test-only and developer pages are left out, and the two files behind `/` count as one page.

This shows that pages open and read correctly. It doesn't show that every button works: 51 of the 150 pages are named in a browser test file, which doesn't by itself prove their actions either.

| Found | Now |
|---|---|
| Members were told "Nothing here yet" on Knowledge, and "Try again" on Memory and Platform intelligence, when only admins may read them | "Only workspace admins can see this" |
| Run performance and Home showed "+100%" with no earlier period to compare | No percentage without an earlier period; runs that weren't timed no longer count as zero |
| Home dropped the minus sign when run time fell | Shown |
| A customer's database that was down or refused its password gave a server error on Test connection, Tables and Ask your data | A plain reason, without the driver's own words |
| Asking for archived links could hide the current ones if it failed, and a failed refresh could hide loaded memories | What was loaded stays |
| "Msp Service Coordinator" | "MSP Service Coordinator" on Home, Assignments, Knowledge, Memory and Training, in the agent's own chat, the workflow builder, the Goal wizard, connector usage, Lite and the multi-agent, handoff and delegated task dialogs. A few enterprise and report tables weren't traced |
| On a phone, the chat button covered what's still needed to add an agent | Clear of it |
| Profile and Careers without a main heading, unnamed icon buttons, and the privacy page showing `**` | Fixed. No words of the policy changed |

**Still open, small:** fifteen of the pages opened don't have exactly one main heading, mostly admin-only refusals. The data source pages were checked against a database that doesn't exist, so a working one's tables weren't seen here.

AI code reviews 164 to 167 covered these changes. 164 and 166 found faults, which were fixed and accepted on a second look; 167 corrected this entry's wording. That isn't Algo's acceptance.

### Chat looked for documents in the wrong place

**This affects the M3 candidate `5c6839c1`, and it was in earlier builds too.** Documents uploaded or synced through the app are saved under `production`. Chat, Voice, workspace search and the assistant's knowledge tool searched under `default`, the old name for the same thing, so they missed them. So did an agent's and Settings' trial searches. The search route `/api/rag/retrieve` was right. The rule on who may read a document wasn't at fault and hasn't changed. Someone working in Staging was shown older production documents (saved as `default`) that they were allowed to read.

The speed scorecard didn't catch it because it saved its test documents under both names. Its document timings and its access checks still describe the search itself, but they don't show that a document saved in the app reaches Chat.

| Changed | Proof |
|---|---|
| Search treats `production` and `default` as one place, by meaning and by words. `staging` still finds only its own | Real PostgreSQL, with the app's own search code. The old code finds only the older document in the same test |
| Typed Chat, workspace search, the knowledge tool, an agent's department search and both trial searches use the environment the person is in | Each is asked from Staging and from Production, Chat from the step that gathers its context. Breaking any one of six hand-offs on purpose fails its test |
| A kept instant answer isn't given in another environment | A test that asks from Production, Staging and `default` |
| The scorecard saves its documents only where the app does | [Passed](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52983216820) |

Who may read a document is decided by the same rule as before; what its tests expect is unchanged, though their fixtures now follow the new rule. New migration: `20261230190000_document_search_environment.sql`, not applied to any managed database; it goes in before this backend. It changes no rows.

**Still open:** Voice always works in Production, whatever the environment switch says, so someone in Staging who speaks gets production documents they may read. The same goes for research, decision support, the older answer route and the comparison turn that's off by default. Passing the environment through Voice also decides where its actions run, so it's separate work.

**What this means for M3:** M3B shouldn't be accepted on `5c6839c1` alone. The candidate should move to a build with this fix once its checks and the scorecard pass. The four-machine result isn't being run again.

AI code review 169 rejected the first version, for the shared instant answers, the missing hand-offs, tests that didn't prove them, and this entry's wording. Review 170 accepted the corrected one. That isn't Algo's acceptance.

### The candidate with that fix: `40c404dd`

**Candidate now:** `40c404dd94801bcbd78bd9f235833eb19e782599`, tree `0cd2b5abdb43f6b45221028368ea24ab52420638`. It replaces `5c6839c1`. Its application code and migrations are the same as `f210f492` and `76034a1c`; those three differ only in one server test, one browser test and the first line of six workflows. Synthetic only. **M3A, M3B and M3C are not certified: Algo's acceptance is owed**, and the AI evidence reviewer's acceptance above was for `5c6839c1`.

| Check | Ran on | Result |
|---|---|---|
| [Static](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52983216791), [startup](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52983216844), [website](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52983216830), [Voice to Web](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52983216749), [scorecard](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52983216820) | `f210f492` | Passed |
| [Backend](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52987448688) | `76034a1c` | Passed. [On `f210f492`](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52983216893) it failed because a new test skipped a case that can't exist, which that gate forbids; the case was taken out of the list |
| [Restart](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52987448666), [two servers](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52987448760), [rollback](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52987448686), [deletion and restore](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52987448602), [Voice in a browser](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52987448671) | `76034a1c` | Passed |
| [Phone approvals and journeys](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52990146992) | `40c404dd` | Passed. [On `76034a1c`](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52987448623) two cases failed: the Goal page's loading message was in the page twice for a moment. The failed page's accessibility snapshot has it once, so a screen reader wasn't given two. The test now looks in the page's main part, requires one copy for screen readers, and requires that no second copy is left |
| [Accessibility](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52990146930) | `40c404dd` | **Failed once, then passed on a rerun with nothing changed.** On the first try the test waited two minutes on the Security page for all background traffic to stop, so its accessibility scan never ran there. What was still open isn't known. The page was on screen, saying "Loading security settings"; it always does in this test, whose stand-in data leaves those settings out and answers without the network. It passed on `f210f492`, whose website is the same |

**Documents reach Chat.** The scorecard now saves its documents only under `production`, as the app does. They were found by meaning and by words, and the restricted one only by the person allowed to read it.

**Speed against `5c6839c1`** (medians in seconds, stand-ins, one machine each):

| | `44334de0` | `5c6839c1` | `f210f492`, same application code as the candidate |
|---|---|---|---|
| Goal status, first words | 0.077 / 0.122 | 0.066 / 0.073 | 0.083 / 0.125 |
| Goal and documents, complete | 2.077 / 2.189 | 2.036 / 2.125 | 2.085 / 2.263 |
| Simple question, complete | 2.106 / 2.242 | 2.046 / 2.089 | 2.109 / 2.240 |
| Spoken Goal question, first sound | 0.071 / 0.101 | 0.052 / 0.051 | 0.073 / 0.106 |
| Spoken plan | 2.303 / 2.409 | 2.244 / 2.255 | 2.315 / 2.436 |
| Approval to first action | 0.074 / 0.086 | 0.064 / 0.059 | 0.075 / 0.111 |
| The busy workspace's own page reads, p95 | 0.073 | 0.052 | 0.076 |

A slower machine is the likely reason. The rows that search no documents slowed as much, each question makes the same number of database and model calls, and the older `44334de0` was as slow, so `5c6839c1` looks like the fast one. The runs don't record their processor, so that isn't proven.

**Against the proposed limits, which aren't approved:** every time limit holds; approved work had six tries, so it was checked on medians. **The proposed "1.5 times alone beside a busy workspace" doesn't, for first words and sound (p95):** a Goal question with documents 0.101 to 0.183 s (1.81 times), Goal status 0.089 to 0.136 s (1.53), spoken first sound 0.084 to 0.201 s (2.39). These are still under a quarter of a second, and earlier builds were over 1.5 too: on `44334de0`, Goal status 1.67 and spoken first sound 1.69. The approved 1.50 limit is a separate measure, on pages.

**The four-machine test** ran before the document fix and isn't being run again. The four pages it scores use no file that changed since. The chats running beside them do search documents, and found them, because that load saves them under both names; the fix adds no database call. So the result carries over by reading the code, not by measuring this build. Whether that's enough is for Algo and Cesar.

**What else changed since `5c6839c1`:** 94 files, mostly the website fixes, metrics and data source errors listed above. **In the candidate, and fixed after it:** a reply that starts and never finishes leaves its page loading, and Security settings says "Off" before the settings are read.

**The AI evidence reviewer accepts M3A, M3B and M3C on `40c404dd` as synthetic engineering** (fourth look), after correcting this entry. That isn't Algo's acceptance.

**Voice on `76034a1c`:** the same Goal question by voice reached sound in 258 ms alone (p95 281) and 396 ms beside a busy workspace (p95 460), counted from the final words, with stand-ins and a simulated microphone. Typed with Voice open it took 312 ms and 519 ms, the second over the 500 ms goal. In the noisy recording, "Yes, uh" and "Yeah, so" were sent to a model the stand-in has no answer for: nothing started, Gravitre asked again, and a plain "Yes" started one run. What a real model would decide there isn't shown. An interruption silenced the page in 70 ms (p95 81, 30 tries), simulated client. On a real device both goals stay **NOT RUN / NOT PASSED**.

### Glean and Workato benchmark: criteria, and where Gravitre is today

**OPEN / NOT PASSED. No parity is claimed.** Scoring comes after M3 is accepted. This sets the criteria first, from what each vendor publishes, and records what reading Gravitre's code shows now. Nothing was run against either product. The vendor column is taken from search results for the linked pages, which can't be opened from here, so each must be confirmed before scoring. A row without a link is Gravitre's own requirement. "Missing" and "Partly" come from reading code; "Has it" means the code does it, not that the matched test has passed.

**Knowledge and search (Nexus), against Glean**

| # | Published behaviour | Matched synthetic test | Gravitre now |
|---|---|---|---|
| K1 | [Full and incremental crawls, and webhooks](https://docs.glean.com/connectors/key-terms) | A new record and a changed one are found by Chat; time from change to found is recorded | Partly. Scheduled sync stops after a connector's first finished sync, because it only picks connectors marked `active`. Whether it should repeat is Cesar's decision |
| K2 | [Deletions follow, in minutes to hours when notified, otherwise at the next full crawl](https://docs.glean.com/connectors/crawling-deletion) | A deleted record stops being found, and an answer no longer cites it | Partly. A source deleted in Gravitre stops at once. Deletions at the provider are off, or reported without acting |
| K3 | [Results follow each source's own permissions](https://docs.glean.com/connectors/connectors-power-glean), though [not for every connector](https://docs.glean.com/connectors/native/notion/about) | Two people with different access ask the same question | Partly. Workspace, department and agent rules apply. The provider's own permissions aren't read |
| K4 | [Search by phrase, field, exclusion and date](https://docs.glean.com/user-guide/advanced/advanced-search-filter) | A labelled set of questions with the right document for each, including dates | Partly. By meaning and by words, and by date: "changed in the last 24 hours, 7, 30, 90 or 365 days", built, to be scored. No exact phrase, field or exclusion |
| K5 | Answers cite their sources | Every citation opens the passage it came from | Partly. A passage found only by its words now keeps its document and source. Whether every citation opens its passage hasn't been scored |
| K6 | Sync state is visible | Queued, indexing, searchable and failed are told apart | Partly. The Knowledge sync list now tells syncing, indexing, indexed and partly failed apart, by each page's latest try. A failed page that never became a document and is then deleted at its source can stay listed, and so does any with deletion propagation off. A page archived after its newest version failed, then restored, can read as fine until it's indexed again. The sync history now says how many of each sync's pages are waiting or failed, built, to be scored; its `status` still says "completed" once pages are read. A failed search now says so instead of "No matches found". Without embeddings, documents are found by their words, and Chat doesn't say that's all it did. Search by words misses two-letter words such as HR, languages written without spaces, and splits accented words |
| K7 | Many sources | The sources each department test needs | Partly. Notion, Confluence, HubSpot notes and emails, solved Zendesk tickets and Workday HR policies |

**Connectors and workflows (Core), against Workato**

| # | Published behaviour | Matched synthetic test | Gravitre now |
|---|---|---|---|
| W1 | [Each save is a version; an old one can be restored](https://docs.workato.com/recipes/version-management.html) | Save twice, restore the first, compare what runs | Partly. Versions exist. Restoring from the page isn't there |
| W2 | [A paused job finishes with the version it began with](https://docs.workato.com/recipes/start-and-stop.html) | Save v2 while v1 waits for approval; v1's steps, fields and permissions don't change | Partly. A run keeps its own copy of the steps, and a new test shows it doesn't ask for another version when it continues. An agent step still reads the agent's current settings |
| W3 | Triggers run the published version | Save without publishing, then send the event | Fixed in this change, not yet scored. Event triggers ran the last save, so restoring an older version left events on the newer one. They now run the published version and record it. An empty published version starts nothing; a version that can't be read starts nothing, and the sender is asked to retry. If versions exist but none is published in Production (or `default`, its old name), nothing starts: a save in Staging alone, or versions never activated. That's new for events and matches a manual run. (A version published only under `default` runs on events, but by hand or on a schedule it's still refused.) Before release, count the live event workflows it would stop. A workflow with no versions at all still runs its last save |
| W4 | [Each event is handled once, in order, and polling catches up after a stop](https://docs.workato.com/recipes/triggers.html) | Send duplicates, and events while a run is waiting | Built after the M3 candidate, not yet scored. One run of a workflow may be open at a time, running or waiting for approval. An event that arrives then is saved, with or without an id, and the sender gets a normal answer. Saved events start in the order they were saved, and the published version, policy, plan and accountable person are looked up at that moment. An event's run has one fixed id, so the database refuses a second run of it even if an answer was lost. An event isn't started, and is closed with its reason in the audit log, if by then the workflow is switched off, nothing is published for it, policy forbids it, or nobody is accountable for it. Any other failure is tried five times first, about half an hour in all, holding up the events behind it. The workflow page shows how many wait, and an admin can discard them. It needs migration `20261230200000`; without it, senders are asked to try again as before |
| W5 | Loops over a list | A list of three gives three verified results | Missing. The step passed through once and said nothing. The builder no longer offers it, and one already in a workflow says it doesn't repeat yet |
| W6 | [Up to three retries, by choice](https://docs.workato.com/recipes/best-practices-error-handling.html); [a rerun may duplicate records](https://docs.workato.com/recipes/rerun-job.html) | An uncertain write is looked up and never sent twice | An uncertain write is looked up and not repeated. If it can't be confirmed, it stays unknown |
| W7 | [Custom fields are read from the app](https://docs.workato.com/en/connectors/salesforce/troubleshoot-runtime.html) | Add a custom field, map it, write it, read it back | Missing. Fields come from the built-in list |
| W8 | [Move from test to production, with optional review](https://docs.workato.com/features/environments/deployment.html) | Promote, then check who may and what changed | Partly. The route exists, without a page or its own tests. Saving in the builder publishes at once |
| W9 | [A record of who changed what](https://docs.workato.com/features/activity-audit-log-reference.html) | Each step above leaves a record | To be checked in the scoring run |

**Speed.** Where a vendor publishes a figure, it's the mark: K2's hours. Otherwise Gravitre's own limits apply. Side-by-side speed is NOT RUN.

**Order of work (owner: Integration).** 1. W4: held events, built, to be scored. 2. K6's sync history and K4's dates, built, to be scored. 3. W2's agent settings. 4. W7. 5. Loops that repeat, if a department test needs one. 6. K2 and K3, which need each provider's own rules. K1 waits for Cesar.

AI code review 171 accepted the event and loop changes and rejected this section's first wording. It also found that events for a busy workflow were lost, which is now fixed as far as W4 says. Review 172 found that versions published under `default` would have stopped; they now run, and review 173 accepted it. None of these is Algo's acceptance.

**W4's limits.** A run started by hand or on a schedule can go ahead of waiting events, and an event that arrives in the moment between another's refusal and its saving can too. A run can be left open with nobody working on it, because its server stopped or the answer to its creation was lost. It holds its workflow's events until it's closed, while senders get a normal answer; the job that closes such runs is off by default. In the second case its own event then counts as started, though nothing ran. An event without an id whose saving can't be confirmed isn't asked for again, so it could be lost. One with an id is asked for again, and could still be lost in two cases, because its second delivery then looks like a repeat: the note that it was received can't be removed either, or the server stops right after writing that note. If one delivery mixes events and any of them has to be asked for again, the ones in it without ids can start twice. A trigger or connection switched off after an event was saved isn't checked again before it starts; the workflow is. If `workflow_held_events_interval_seconds` is set to 0 while events wait, they stay, with their content, and start late if it's set back; discard them first. There's no limit on how many may wait or for how long. Closed events keep no content and are deleted after 30 days. Polling an app for missed events isn't built.

AI code review 181 rejected the first version: a lost answer could start one event twice or close it as not started when its run existed, a brief database fault could drop an event on its first try, and a long line of waiting events made the check for the next one too slow. Each run now has the fixed id above, only the reasons listed close an event at once, and 50,000 waiting events no longer slow the check past 3 seconds. Review 182 found that an event was still lost if starting it and saving it both failed; it's now asked for again. Review 183 accepted the result. None of these is Algo's acceptance.

The full backend check on `96bb6e09` (run 52993982384), the build before this, failed: three cases in `test_phase2_phrase_bank_audit.py` ended in errors. They passed here alone and in that part's order, so the cause isn't known and the run isn't counted as passed. The next push ran it again.

On `04630499` (tree `ad79fd2b`) static, startup, website and accessibility passed. The backend check (run 52998058288) failed in part 4: the list of what calls what (ECO-006) didn't have W4's background loop, routes and database functions. The list has been made again from the source; nothing in W4's behaviour changed. The three cases of `test_phase2_phrase_bank_audit.py` failed again, in part 3, so this time the cause was looked for and found: since `160f6534`, a search without embeddings looks documents up by their words, in the workspace's own database, and these tests' stand-in for that database didn't cover the read, so it counted as a call outside. The stand-in now covers it; the test still allows no outside call. It hadn't shown here because local runs used a local address for the database; they now run as the check does, without a network.

**K4's dates.** Search takes `24h`, `7d`, `30d`, `90d` or `365d` and refuses anything else, where it used to accept any date and ignore it. A document's date is when it last changed where it lives, for Notion, Confluence, HubSpot and Zendesk pages; a full sync doesn't make an old page new. An uploaded document has the day it was saved here. With `rag_ingest_checksum_skip_enabled` on (off by default), a page read again with the same text keeps its earlier date. Workflows, agents, connections and sources go by when they last changed in any way, runs by when they were created. The date is applied inside the database search. Up to 5,000 passages from that time are all compared, so a recent page behind many older ones is found. Above that, the 400 nearest passages of any date are taken and the older ones dropped; if too few are left, the search says it couldn't finish. On a local database with 40,000 passages, eight searches of each range took 0.12 to 0.55 seconds, against about 0.33 for the same search without a date. Not measured: a workspace that holds a small part of a much larger shared table. With more than 5,000 passages from the time asked for, the 400 nearest there may be mostly other workspaces', and the search would often say it couldn't finish. AI code review 185 accepted the second version. The rule for who may read what is repeated in the new database function `rag_search_since`; a test compares the two for each kind of person. Workspace memories have no date to go by, so a dated search leaves them out. The database change `20261230210000` must be applied first; until then a dated search says it couldn't finish. There's no "before" or exact date, and Chat doesn't use dates yet.

AI code review 184 rejected the first version of the search: it judged a passage by its document's source and not its own, and compared every passage from the time asked for, which took 6.5 seconds for 40,000. Both are fixed. Timing the fix showed another fault: after five searches on one connection the database changed its plan and took 14 seconds; it now plans each search.

**K6's history.** A page belongs to the last sync that started before it was queued, so if two syncs of one connection overlap, pages can be counted under the later one. When the count can't be read, or more than 10,000 pages are unfinished, the screen says "Pages read", not "Indexed". A page that failed and was indexed by a later sync still shows as failed in the earlier one.

Found on the way: workspace search never found runs, because it asked for a column that doesn't exist and the error read as no results. A reply that started and never finished left a page loading with no end; pages that read through the shared `fetcher` now stop at the request's own limit. Calls in `lib/api.ts` that read replies themselves still have no such limit. Security settings said "Off" and "Never" before the settings had been read. All three are fixed, after the M3 candidate.
