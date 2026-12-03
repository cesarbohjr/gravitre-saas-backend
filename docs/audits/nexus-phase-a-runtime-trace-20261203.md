# NEXUS-LEARN-001: Phase A runtime trace checkpoint

**Open, not certified.** Engineering authority: Master Plan
`5fb76af23e17aacc0c977765798195e9a0f9bc0e`, owning draft PR #632 at
`0ed04872d8af00be229ee50c5a68cf23aac9d61e`. Extends the Phase A inventory
`80b660fcfbf4003ba3510e769c08af2b3cf3fa1a` (126 registry declarations,
not 126 distinct capabilities). This is sampled source reachability, not a
deployed feature audit or measured decision influence.

| Area | Source trace and boundary | Remaining evidence |
|---|---|---|
| CognitiveTurnKernel | Agent ingress calls the kernel from `operators/agent_intelligence.py:1496,3988`; `cognitive_loop_controller.py:429` invokes learn handling. Kernel disabled path reports a skip instead of simulating work. | Matched typed/spoken invocation, ablation and cost are unverified. |
| IntelligenceRouter and graph | `routers/intelligence_engine.py:72–80` calls the shared router. Enrichment at `services/intelligence_router.py:368–405` defers optional work and checks graph entity scope; predictive missing-data, adaptive opt-in and causal delegation are distinct branches. | Measure actual capability influence, privacy negatives and latency. |
| ModelSelector | `services/model_selector.py:44–112` rejects PLANNED/DISABLED ML entries, gates internal ML on deployment, loaded artifact and managed consent, and falls back to a configured LLM route. | Reconcile artifacts, segmented usage and measured decision contribution. |
| Feedback and learning | `outcome_tracker.py:53–55` calls the outcome coordinator and feedback loop. `outcome_learning_handler.py:398–407` registers with the existing relay only when enabled. Relay and outcome learning default off. | Check the exact new ledger/handler source, live activation and verified receipt → eligible planner update, not telemetry. |
| Intelligence Core | `gravitre-intelligence-core-live.tsx:34` uses the Intelligence Core state reader, backed by the membership-gated `routers/intelligence_engine.py:456`. | UI counters and presentation are not evidence of planner influence. |
| Intelligence Hub and Living Intelligence Map | September I3 documented `OverviewLivingMap` as shipped in code. The sampled current browser page now uses `useIntelligenceSnapshot` at line 185; no current literal `OverviewLivingMap` match was found in the sampled web source. KnowledgeGraphService remains separately reachable as a scoped enrichment. | Classify the historical UI as replaced/unmapped, not retired. Recover owner-approved disposition, product parity and actual graph use. |
| Model Studio | Its stage requests models, training jobs and datasets by segment; `routers/ml_models.py:45,145,167,193` exposes list/deploy/predict/train operations. | UI and route wiring are not proof of a usable trained artifact, consent or retraction. |

The source audit compared 23 pinned blobs with the local audit comparison
tree `5f9293b9043095798c8861e917a15799f9097a5b`: 19 matched. Four did
not: Pipecat `cognitive_llm`, `strategy_performance_ledger`,
`outcome_learning_handler` and `intelligence_outcome_coordinator`. Do not
transfer older runtime proof for those four to the current plan head. Three
focused comparisons passed on the local audit tree (kernel off, single hot
path, and missing outcomes do not invent dollar impact); that is not hosted
acceptance on the integrated head.

Next: complete the capability-to-registry caller crosswalk and the September
experience disposition; add pinned eligibility and ablation evidence with
quality, cost, latency, isolation, and reviewed outcome/learning disposition.
Do not enable dormant capabilities or certify the historical gate from this
checkpoint.

A further 12 focused local checks passed on the comparison checkout: seven
scope, latency-path, connector-reuse, disabled-routing/federation and
persisted-trace controls; five isolated policy cases (four model
artifact/consent combinations and one connector-ranking preference case).
The latter ran with outbound sockets and DNS denied. This brings the sampled
audit to 15 local control passes. Artifact availability and consent affected
model selection in the fixture; domain preferences affected connector
ordering. Neither result proves real customer uplift, current deployed
behavior, or closure of a capability whose current file hash differs. Two
additional older ledger checks are comparison-only and are not in the 15.
