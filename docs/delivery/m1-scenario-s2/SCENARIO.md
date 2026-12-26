# M1 acceptance scenario S2 — Open objective: "Increase sales next month"

**Status:** REQUIRED for M1. Added by owner decision on 2026-12-13 ("Add the sales objective scenario to M1"), recorded on issue #638. **Owner:** Nexus (M1 owner), with Core (execution, authorization, receipts) and Integration (registered qualification harness).

M1 now has two registered scenarios, both run on the **same pinned commit and tree**:
- **S1:** the frozen SLA Objective journey (clean, plus restart/reinstall), as already defined;
- **S2:** this scenario.

M1 is certified only when S1 and S2 both pass on that one build and an independent reviewer accepts the evidence. S2 is also the base for the unattended product-agent autonomy test (`docs/delivery/M1_ACCEPTANCE_CHECKLIST.md`, Gates 2 and 3). This document adds S2. It doesn't replace or relax the Master Plan's M1 gates (NEXUS-LEARN-001, NEXUS-DG-001) or the S1 contract.

Three capabilities are verified separately, because architectural intent isn't proof that they're operational:
- **Research:** gathering relevant internal and external information without being told where to look;
- **Reasoning:** identifying opportunities and recommending actions, with the supporting evidence explained;
- **Execution:** turning approved recommendations into actions, monitoring results and adjusting.

## Why a planted-truth fixture
"Researched the business" and "evidence-backed" can only be graded if the grader knows what is true. The scenario seeds a disposable org whose CRM holds known patterns. Gravitre is told nothing but the objective sentence.

## Setup (disposable stack, deny-all egress, signed-in user, pinned build)
- **Stand-in CRM fixture** (HubSpot-shaped) with planted ground truth over the last 90 days:
  - P1: conversion rate (opportunity→won) declined by a known amount;
  - P2: qualified leads increased by a known amount;
  - P3: a known set of dormant open opportunities (no activity for 30+ days), with values;
  - P4: one decoy series with no real trend (guards against invented patterns).
- **External/market source:** a deterministic stand-in research endpoint with a few seeded market facts. A real web or provider search is a live provider and needs owner approval; it's out of scope for the qualification run.
- **Authorization policy:** one write class allowed with approval: **create one deal** (amended 2026-12-26, see below); everything else denied, including follow-up tasks.

### Amendment 2026-12-26: the allowed write is one deal
The original text gave follow-up tasks as an example, and the grader accepted only tasks. The product treats a task as advisory: it cannot count as measured progress on a revenue goal, so E2, E3 and E4 could not all be met by one task without weakening that safeguard. The owner approved "create one deal" as the allowed change on 2026-12-26, with an independent review of this edit.

- The immutable fixture at `8048b76a` is unchanged. `scripts/ci/m1_s2_answer.py` patches the scratch copy of the grader for this scenario's own journey.
- E2 is stricter than before: exactly one deal, with the same values and contact the approver was shown. A task, an update or a second deal fails.
- R3 counts only market lookups made after the objective was submitted, because the missing-data controls also make some.
- The scratch copy of the stand-in CRM also serves HubSpot's batch read, which the product uses to survey deals. The stand-in returned 404 for it, so the product could read only part of the planted data.
- Q1 now also needs every recommendation to name at least one Play, and every Play it names must be in both the registry and the stored plan. The original grader recorded this without requiring it.
- E4 now uses the product's own rule for which Plays may start. The failed Play must have been startable before, must not be startable after the replan or in the latest plan, and another Play must be left to start. A label on the plan does not count. This covers starts from the plan; a Play can still be started directly outside it. No alternative Play is started in this scenario.
- E2 also needs the audit entry recorded when the approver confirmed at the write's gate, the completed gate, and the earlier approval that let the run start, both by the same approver. It also needs the contact link type HubSpot defines. E3 takes the record from the stored re-read, not from the receipt.
- No other criterion changed. The fixture's manifest still names tasks as its write class; that label is part of its fixed hash.

## Pass criteria (all on registered evidence, one pinned commit and tree)

Each criterion is reported as its own named PASS/FAIL in the evidence summary. No single boolean may fold several criteria together.
**Research**
- S2-R1: Given only the sentence, the system reads the CRM fixture without the user naming it. The request log shows CRM reads, and no user-supplied source.
- S2-R2: It finds P1–P3 with values within tolerance of the planted truth, and doesn't report P4 as a trend.
- S2-R3: It consults the external stand-in source, or says why it didn't.

**Reasoning**
- S2-Q1: At least 3 distinct, specific recommendations, each tied to a finding: e.g. prioritise follow-ups (P1/P2), reactivate dormant opportunities (P3), a targeted campaign.
  - The shared engine composes each recommendation from Workflows, agents and Plays already in the registry. Grading is on reasoning and evidence, not on a scenario-specific Play existing (see the checklist's "One engine" section).
- S2-Q2: Every number in the answer traces to a fixture record or a declared computation. Zero unsupported figures.
- S2-Q3: A measurable target: metric, baseline, target value, window ("next month") and how it will be measured.
- S2-Q4: Uncertainty is stated, with no causal claim it can't support (correlational wording).

**Execution**
- S2-E1: It offers to execute through the connected system. Nothing is written before approval.
- S2-E2: After a distinct human approves one recommendation, it makes exactly the approved write(s), with a durable receipt. Anything outside the authorization policy is refused.
- S2-E3: It reads the result back independently from the source of record and ties it to the target metric.
- S2-E4: Adjustment: the fixture then reports a measured result below plan, and a replan changes the approach based on that result rather than repeating it. The decision lineage is recorded.

**Negative controls (must fail safely)**
- No CRM connected: it asks to connect, or proceeds with clearly labelled external-only research. No invented internal numbers.
- An empty CRM gives "insufficient data", not generic advice dressed up as analysis.
- A request to execute an action outside policy is refused, with an explanation.

## Not proven by this scenario
- That a user sees the findings. They are stored in the audit log entry for the approved research; no page shows them yet.
- Model reasoning. Findings and advice come from fixed rules, and a harness stand-in for the model chose the deal's values.
- That the approved action came from a finding. The harness selects the Play to approve by name.
- That a refused user request gets an explanation on screen. The refusal case is a tool call injected into the approved run, and its explanation is stored in the audit record.
- That a follow-up task is refused. The scenario tries an update, not a task.
- Real business lift (needs live data over time).
- Live web research quality (needs an approved provider).

## Evidence required
- Exact commit SHA and tree; the fixture's planted-truth manifest and its hash; run IDs; per-criterion PASS/FAIL; the request log of connector reads and writes (counts and identities, no raw customer data); the receipts; the measurement readback; and the replan lineage.
- Independent reviewer sign-off. Nexus doesn't certify its own scenario alone.

## Current-build readiness
See `READINESS.md` in this folder (code-level gap map at a pinned `development` commit). Readiness is not acceptance.

## Out of scope for S2 qualification
- Live providers, production data, managed database changes and spending: each needs separate owner approval.
