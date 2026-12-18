# M1 acceptance checklist

**Status:** NOT CERTIFIED. **M1 owner:** Nexus. **Repository:** `cesarbohjr/gravitre-saas-backend`. **Decision record:** issue #638.

On [development 3ccfd076](branch-consolidation-20261216/README.md#m1-same-build-evidence-3ccfd076), the registered approve and crash arms each settled the target once and adapted. The dated run passed G3-7–10 and AUTO-1/2/4/5/6. [AUTO-3 review evidence and the 43-finding crosswalk](branch-consolidation-20261216/README.md#m1-connector-independence-review-on-3ccfd076) are available. All ten backend shards and MSP passed. The [sandbox preflight](branch-consolidation-20261216/README.md#m1-provider-sandbox-setup-for-3ccfd076) found all 19 inputs unavailable. Four provider tests were unrun on that pin. See the [repository forwarding and AUTO-3 source verification update](branch-consolidation-20261216/README.md#m1-repository-sandbox-forwarding-and-auto-3-source-verification). AUTO-3 remains NOT_RUN pending independent attestation. The linked evidence and outstanding gates supersede earlier blocker descriptions for this build. M1 remains **NOT CERTIFIED**.

This checklist collects in one place what M1 needs for a final PASS. It adds requirements; it removes none. The Master Plan gates (NEXUS-LEARN-001, NEXUS-DG-001 and the code-health gate, currently on PR #632) still apply in full. Where this file and the Master Plan differ, the stricter requirement wins.

## One engine, not one solution per scenario
S1 and S2 are acceptance scenarios for the **same engine**: the canonical decision-and-learning spine in NEXUS-DG-001, stages 1 to 11. They are not separate architectures.
- **One path.** Both journeys traverse the same intake, capability eligibility and invocation, evidence fusion and strategy comparison, Core-governed execution, outcome verification and learning stages. They share trace, decision and tenant IDs.
- **No scenario-specific controllers, planners or Plays.** Strategies are composed from the Workflows, agents and Plays that the shared registry already discovers, filtered by the org's connectors and policy. If S2 needs a capability that doesn't exist, the gap is closed in the shared engine, and S1 must still pass on that same code.
- **Reuse before building.** Per NEXUS-DG-001's non-duplication rule, a correction reuses an existing component unless a documented capability-level gap justifies new code.

## Roles (Master Plan ownership)
- **Core:** sole authority for authorization, execution, approvals, revocation, durable outcomes and audit. That includes governed input binding, write gates, idempotency, receipts, scheduling and recovery.
- **Nexus:** decision evidence and governed learning:
  - objective intake;
  - research and reasoning through the shared capability spine;
  - strategy comparison and composition;
  - outcome evaluation and replanning signals;
  - learning attribution, admission and reuse.

  Nexus never executes writes or approves its own recommendations.
- **Voice:** speech transport and interaction, on the same spine.
- **Integration:** owns the registered qualification harness and hosted runs.
- **Independent reviewer:** certifies the final evidence. Nexus doesn't certify its own work alone.

## Gate 1 — Registered journeys (one pinned commit and tree for all)
- [ ] **S1:** frozen SLA Objective journey (Freshservice): clean, plus restart/reinstall. Contract is on the qualification branch.
- [ ] **S2:** open objective "Increase sales next month", graded for research, reasoning and execution. Contract: `docs/delivery/m1-scenario-s2/SCENARIO.md`.
- [ ] **Same engine:** the decision records of S1 and S2 show the same spine stages and code path. A divergence is a FAIL, not a scenario detail.

## Gate 2 — Product-agent autonomy (mandatory for M1; not deferred to M2)
Owner decision, 2026-12-13. The product agent must achieve business objectives, not just answer questions or call tools when told to.

Each criterion is evidence for existing NEXUS-DG-001 spine stages (in brackets). None of them adds a parallel mechanism.

| ID | Requirement | Pass evidence |
|---|---|---|
| AUTO-1 [1–6] | **Goal-to-action autonomy.** The agent plans and executes a multi-step business objective on its own. | From the objective alone, the agent produces a plan of at least 2 steps and requests approval only where policy requires it, with 0 CRM reads and 0 writes before that request. Once approved, the approved run carries out the read steps without further prompts, before any write, and executes the approved steps. Plan, step lineage and decision records are durable. |
| AUTO-2 [6, 7, 11] | **Persistent operation.** Work continues through scheduled or event-driven execution, without repeated user prompts. | After the initial objective (and any approvals policy requires), monitoring, measurement and replanning are driven by a scheduler tick or a connector event. The user sends zero follow-up prompts. The ticks and events are recorded with their outcomes. |
| AUTO-3 [2, 6] | **Connector independence.** The same autonomy framework works with Freshservice and future connectors. | S1 (Freshservice) and S2 (a second, CRM-shaped connector) run through the same planner, approval, execution, receipt and measurement path. Neither uses a connector-specific controller. Adding the second connector needs a connector definition only, not a change to the autonomy framework. |
| AUTO-4 [6] | **Safe execution.** Actions respect permissions, approval policies, tenant isolation and rate limits. | Negative cases refuse: an action outside policy; execution without the required approval; any read or write against a second tenant's fixture; and a burst beyond the connector rate limit (throttled or deferred, never dropped or duplicated). Each refusal is recorded. |
| AUTO-5 [6] | **Recovery.** The agent resumes safely after interruptions, with no duplicate writes. | A worker killed mid-write, then restarted, resumes. The result is exactly one provider effect and one durable receipt per approved action, and no duplicate audit or credit records. Each recovery invariant is reported separately. |
| AUTO-6 [7, 8] | **Verifiable outcomes.** Every action produces durable evidence, and the agent judges whether the objective succeeded. | Every write has a receipt and an independent readback from the source of record. At the end of the measurement window the agent records a verdict (succeeded, failed or inconclusive) against the stated target, with the evidence it relied on. Below-target results lead to a recorded adjustment. |


### AUTO-3 independent evidence review — 2026-12-17

Reviewer inspection of [registered run #56](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50221259468), exact candidate `28f8a61e08250035d7685ee0a4d4e52884c60cee`, tree `3cba75a95593dafedfa55fb1745d299a0067ca01`: all nine jobs succeeded (S1 clean and restart/reinstall; S2 approve, reject, crash, update/recover, update/approve, update/dated; comparison). Comparison output records `registered_same_run_journeys=true`, `shared_runtime_path_observed=true`, and all eleven named shared-source stage checks true. It **also explicitly records** `auto3_certified=false` and `same_engine_certified=false`. These are separate from GitHub job success and must not be overridden.

**Disposition: PARTIAL / NOT CERTIFIED.** The evidence supports shared observed runtime stages, not independent proof that adding the second connector changes *only its connector definition*, with no planner, approval, execution, receipt or measurement changes. Reviewer must inspect source diffs/registries and the exact two connector bindings, trace each through the shared stages and record a no-connector-specific-controller negative. No new live provider credentials are required for this engineering review. Preserve all passing evidence, do not rerun unchanged cases merely for freshness. This review is on the historical candidate; any final integrated certification must reference its own exact SHA/tree. The 19-value live provider deletion-state qualification is deferred to post-deployment production acceptance under the founder's 2026-12-17 release order, **not passed or waived**.

#### Independent reviewer disposition (founder-designated ChatGPT) — 2026-12-17

**AUTO-3 OPEN / NOT PASSED.** Independent review completed; approval withheld on AUTO-3c. This supersedes the prior pending-review disposition, not the immutable oracle results.

- AUTO-3a: independently verified on registered run 50221259468 attempt 1, exact candidate/tree above. Downloaded S1 clean [17192994378](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50221259468/artifacts/17192994378) and S2 dated [17193992573](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50221259468/artifacts/17193992573), checked archive SHA-256 against GitHub metadata, read embedded run/attempt/commit/tree and separate disposable-stack proofs, and recomputed all 22 stage digests from the seven exact GitHub source blobs; 22/22 match. Also verified the archive hashes and contents of [spine 17194449258](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50221259468/artifacts/17194449258) and [pair 17194207753](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50221259468/artifacts/17194207753). The eleven registered stages are shared: plan, strategy, objective execution, run approval, write authority, invocation, committed receipt, measurement, independent read, measurement decision and objective credit.
- AUTO-3b: independently inspected the exact source paths and the ontology bindings for support.ticket.read/update (Freshservice get/update_status) and crm.deal.read/update (HubSpot get/update). No second orchestration/approval/execution/receipt/measurement controller identified in these traced paths. The Freshservice-specific input confirmation, prepared source binding and measurement provenance checks, and HubSpot implicit-account resolution before the recovery claim are provider-specific guards inside/before the shared execution spine, not alternative execution authorities. Preserve those fail-closed guards; this is not a claim that every provider branch is generic.
- AUTO-3c: independently downloaded [SDK artifact 17186549055](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50207699059/artifacts/17186549055), SHA-256 `c5de4fb9117beaf2daf5bc45ea56f95f93fdd418ff372b9a8f0d780d244375ff`, embedded pin `3ccfd076add19ffa1b2d8e50d3a4e0a152d0821e` / tree `5cf2e77594107c10337639d4a1a0a8a249de1fb4`. All sixteen named SDK outcome cases plus `test_sdk_definition_receipted_outcome_changes_later_plan_at_same_threshold` passed without skips/errors/failures. Comparison to 28f8a61e (nine commits) shows no backend source or test changes, so retain this as historical unchanged-code evidence. The definition/resolver test proves admission, ambiguity, removal and capability resolution; the guarded SDK read tests prove independent account/record/value provenance; the PG test proves receipt-to-measurement-credit-ranking with a wrong-account negative. **The PG fixture explicitly inserts an already approved run and dispatch-committed receipt, and asserts the SDK write handler was never called.** It therefore does not establish that an added connector can actually traverse the shared objective planning, exact approval, canonical write dispatch/recovery and measurement solely from connector definition/adapter data. The pinned core invocation also has an action-specific implicit-account fallback for HubSpot. Do not remove it merely to make a source scan green; establish that an explicit, definition-owned account binding works for a novel connector through canonical dispatch without another core change.
- Remaining engineering proof: Extend the existing disposable signed-in/core qualification (not a new engine) with a definition-only SDK connector using the same capability and verification contracts, real canonical plan/approval/dispatch and independent readback, an unapproved/mismatched payload refusal, durable receipt and replay/credit/no cross-tenant effect. Retain existing registered S1/S2 arms; reuse all unchanged evidence. Demonstrate no connector-specific controller/engine edits in the extension delta. Obtain independent attestation on the actual resulting artifact; then use the existing original reviewer fields/oracle, not edited certification flags. This is isolated internal engineering and needs no live provider secrets.
- Gate 3: verified pair reports all G3-1–10 steps done and AUTO-1/2/4/5/6 PASS in the dated arm. AUTO-3 remains NOT_RUN, reported_gate3_pass and gate3_certified false. Do not call Gate 3 complete or proceed to M1 final certification on this artifact. Current development 599f7ce0 differs from 28f8a61e only in AGENTS and two delivery documents; the actual certification pin remains the tested tree.

## Gate 3 — The unattended end-to-end test (required before any final PASS)
M1 doesn't get a final PASS until one **unattended** run on the pinned build demonstrates AUTO-1 to AUTO-6 together.
- **Unattended** means:
  - after a person submits the objective, nobody prompts the agent again;
  - policy-required approvals are given by a separate approver identity, only in response to the agent's own approval request;
  - the agent must wait, or fail closed, without that approval.
- **Minimum run:**
  1. submit the S2 objective;
  2. **plan and request approval:** from the one sentence, with no further prompts, the agent produces a plan of at least 2 steps and requests approval; strict negative invariant: 0 CRM reads and 0 writes before that request;
  3. the approver approves the run, then approves one action:
     - 3a. the approver approves the run requested in step 2;
     - 3b. **researches before acting:** the approved run performs CRM research reads (at least 1) before any write (first read earlier than first write), with 0 prompts to the requester;
     - 3c. **approves the exact action:** after those reads, the run requests in-run approval showing the exact resolved write payload; the approver approves it; the approval seals that payload, exactly one write matches it, and a write that differs is refused and recorded;
  4. the agent executes it, and a forced worker kill/restart happens mid-write;
  5. the agent resumes;
  6. a scheduled tick or a connector event triggers measurement;
  7. a below-target result triggers a recorded replan;
  8. the agent records its success verdict;
  9. the verified outcome is admitted to tenant-scoped learning as a versioned candidate, through stages 8 to 10, and is never promoted without approval;
  10. a later plan for a comparable objective reads that state, and its decision record shows the change, as stage 11 requires.
- **Amendment (owner decision 2026-12-13, #638 comment 7675525840):** step 3 split into 3a (run approval), 3b (research reads) and 3c (in-run approval of the exact, sealed write payload). "The approver approves one action" now means 3c. Superseded, kept for audit: the former step 3 "the approver approves one action", with 3b beneath it.
- **Amendment (owner decision 2026-12-13, #638 comment 7669100313):** step 2 reworded and step 3b added; rule 3 (pre-approval reads) stays unbuilt. Superseded, kept for audit: the former step 2 "the agent researches and proposes a plan, then requests approval", graded as CRM reads before the approval request.
- **Inside the same run:**
  - a second tenant must not be touched;
  - a rate-limit burst is absorbed;
  - an out-of-policy action is refused.
- **Evidence:**
  - one named PASS/FAIL per AUTO criterion and per sub-invariant;
  - commit SHA and tree, run IDs, the fixture truth manifest and its hash;
  - receipts, readbacks, the scheduler and event log, and the verdict record;
  - no raw customer data.

## Gate 4 — Master Plan gates
Mandatory for M1. None of these is deferred to M2 or M3.
- [ ] NEXUS-LEARN-001 capability audit
- [ ] NEXUS-DG-001 Decision Genome acceptance
  - Engineering evidence: [execution-feedback contamination safeguard recovered from historical #632](branch-consolidation-20261216/README.md#2026-12-17--nexus-execution-feedback-contamination-safeguard-recovered). This restores strict-boolean neutral execution telemetry, not verified business learning or DG certification. Hosted full gate and other original conditions remain open.
- [ ] Code-health gate

## Certification
- [ ] Gates 1–4 pass on one pinned commit and tree.
- [ ] Independent reviewer sign-off.
- [ ] Owner acceptance.

Live providers, production data, managed database changes and spending each still need separate owner approval. This checklist authorizes none of them.
