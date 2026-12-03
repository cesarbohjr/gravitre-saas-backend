# Nexus Phase A audit checkpoint, 2026-12-03 UTC

**Open. Not integrated, not certified, no production activation.** This is a
reproducible seed for the historical audit in draft PR #632, not a new plan.
Inventory base: `0ed04872d8af00be229ee50c5a68cf23aac9d61e`. Canonical reference:
`ad0549bf0f35a8588286f44ddadfb4f30306580b`. Read the existing
[learning and intelligence audit](GRAVITRE_LEARNING_INTELLIGENCE_AUDIT.md)
alongside this evidence; it contains earlier findings, not current runtime
proof. The separate restart experiment `e455039866f94ff6565fb40a10a55390ee40321a`
and run 47025992906 provide focused governed-write/measurement evidence, not
coverage of this draft or its new acceptance gates.

## What was compared

The [registry seed](nexus-phase-a-registry-seed-20261203.json) pins the draft,
canonical reference, and five representative September trees (shared runtime,
context compiler, Intelligence Hub, learning/predictions, Model Studio). Literal
top-level Python dictionaries were enumerated without importing full services;
the manifest records entry names, declared module paths when applicable,
literal labels and snapshot deltas. Dynamic registrations, every historic
commit, duplicates across registries, deployed flags, model artifacts, data
eligibility, runtime and decision influence still need proof.

| Existing source | Draft entries |
|---|---:|
| Orchestration registry | 33 |
| AI architecture registry | 33 |
| Learning layer registry | 18 |
| Operational intelligence pattern declarations | 16 |
| ML model catalog | 26 |
| Total **entries**, not distinct capabilities | 126 |

No September keys in these five sampled trees were absent from the draft.
That does not imply the behaviors or artifacts behind them survived. No static
registry label is treated as evidence of deployment or quality.

## First caller and ownership mapping

| Area | Direct source/caller evidence on the draft | Open proof |
|---|---|---|
| Shared turn path | `agent_intelligence` and `cognitive_loop_controller` call `CognitiveTurnKernel`; context adapters and `ContextCompiler` also import the kernel. | Trace matching typed/spoken turns and record which ingress actually reached each stage, including the fast path. |
| Eligibility and selection | `IntelligenceRouter` exposes graph/retrieval/adaptive/predictive/causal enrichment routes; callers include agent, turn kernel and chat facade. `ModelSelector` reads readiness and existing ledger preferences; model router, router and evaluation service call it. | Pin eligible model artifacts/config and measure decision influence under equal budgets. Separate causal estimates from correlational fallback. |
| Registries and pattern layer | `AIArchitectureStatusService` consumes architecture metadata. `OperationalIntelligenceLayer` uses pattern definitions and is called by AgentIntelligence and the existing orchestration facade. A static name/import search did not establish an application consumer for the orchestration registry itself. | Check dynamic loaders and exposure before treating any declaration or controller as active, duplicated or dead. |
| Outcome and feedback | `OutcomeTracker` calls `IntelligenceOutcomeCoordinator` asynchronously. Coordinator calls `LearningFeedbackLoop`, which routes to signal aggregation, memory promotion and retrieval outcomes. `OutcomeLearningService` separately handles provenance-bearing events and is used by the coordinator and other consumers. | Distinguish advisory signals from authoritative verified writes. Trace which writes are receipts, which are best-effort telemetry, and whether required observations survive restart, retraction and replay. No duplicate producer. |
| Relay and learning eligibility | Scheduler imports the existing `outcome_learning_handler`; the code default for its enable flag is false. Separate restart experiment proves a fixture-controlled receipt-to-measurement path. | Test canonical finalizer selection, single emission, relay acknowledgement recovery and atomic consent/expiry at learner update; do not activate to obtain evidence. |
| Existing product surfaces | Learning and Model Studio routes are present; graph builder and knowledge graph service exist. | Reconcile Intelligence Core, Living Intelligence Map, Intelligence Hub and Model Studio labels to exact handlers, real artifacts and observed transitions. A UI route does not prove a runtime model or learning behavior. |

## First verified test gap

With the offline network guard enabled, the existing insufficient-training-data
test still attempted the placeholder Supabase host from the collaborative
filtering data reader. The guard blocked it and recorded an error. This also
reproduced on the canonical source, so it is not a regression introduced by
the Nexus draft. The seven SOCKS client-construction failures in the first
draft run disappeared after clearing inherited proxy variables; those were
environment noise, not application regressions.

The companion test-only fix provides an empty local fixture at the service
database boundary, leaves the actual readiness logic enabled, and asserts
that the collaborative-filtering model remains below its existing threshold.
No production code, migrations, model artifacts, flags or provider access
changed. Targeted run with proxy variables cleared and the offline guard still
enabled: 87 passed, zero skips. Remaining async lifecycle warnings require
classification before extrapolating this focused result. Hosted verification
and the full NEXUS-LEARN-001 audit are separate.

## Next investigation

Develop per-capability runtime traces and dispositions, starting with the
existing kernel, selector and receipt-to-feedback path. Capture an independently
verified action through finalizer and relay acknowledgement, show exactly one
eligible learner signal under replay, then prove expiry/revocation and
environment isolation before a pinned later-decision comparison. Do not
delete or consolidate apparent duplicates, start a competing runtime, enable
production learning, or certify either acceptance gate from this seed.
