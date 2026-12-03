# Nexus Phase A: runtime disposition for weak source traces

**NEXUS-LEARN-001 remains open.** This pass follows the 126-entry registry
crosswalk on canonical Master Plan source
`5fb76af23e17aacc0c977765798195e9a0f9bc0e`. It classifies all 13 weak
source traces; neither a stored entry nor a factory binding proves deployment.
The checks use local stand-ins for external services and do not activate or
retire any capability.

| Entry | Current route and evidence | Disposition |
|---|---|---|
| agent_protocols | The historical `AgentHandoffProtocol` has no external application reference in the source scan. `handoff_service` implements the scoped agent lookup and briefing for internal and B2B handoff paths. | Functional overlap; do not infer feature parity or retirement. |
| multi_agent_swarms | `/api/agent-swarm` invokes the durable `swarm_coordinator_service`; its tests cover task creation, use of Core and Council aggregation. The older `SwarmOrchestrator` factory has no external application reference in the scan. | Current coordinator covers the observed orchestration path. |
| rads | `UnifiedRetrievalService` is consumed by ContextAssembler, search, knowledge, and workflow handlers. Existing tests cover constraints and source ordering. The RADS factory had no application caller in the scan. | Shared retrieval/context path overlaps; end-to-end equivalence not proved. |
| digital_twin | The old service describes itself as declared process inventory. Current intelligence surfaces call SimulationService for simulations; that isn't process inventory. | Related capability, no equivalent current path proved. |
| business_digital_twin | The engine describes bounded scenario comparisons. Current simulations have route coverage, but the old engine factory has no application reference and the forecasting catalog fallback text is not a caller. | Unmapped; no equivalence asserted. |
| cognitive_architecture | Umbrella description/admin read endpoint. The shared kernel is wired to current Agent/Council entry points and has scoped/disabled-path controls. | No separate executable implementation claimed. |
| active_learning, neuro_symbolic | Catalog PLANNED; admin-only, on-demand implementations, no customer activation or manual training inferred. | Keep separate from automatically eligible runtime paths. |
| agentic_planning, graph_neural_network, meta_learning, self_supervised_embeddings | Catalog PLANNED; admin-only; any automatic training is consent-managed. Versioned or on-demand factory access does not prove a deployed artifact or decision contribution. | Await per-org artifact and eligibility evidence; no live effect claimed. |
| retrieval_memory_learner | Catalog TRAINED and an explicit composition of the ranker, clustering and memory-promotion components. That classification does not prove its artifact loaded or produced a verified lift. | Map the three actual consumers and run a matched scoped ablation before counting independent influence. |

## Concrete decision-path repair

The newer Council workflow branch evaluated confidence directly. Non-finite
numbers could fall through the threshold comparison as though the lead were
confident, skipping the Council branch. The same sales input now preserves
the ordinary `enroll` decision when confidence is valid at 92%, but routes
uncertain evidence through the existing Council path. The controlled test
uses a fixed Council recommendation of `nurture` to show the difference
without external inference or a provider write. Valid fractional and percentage
scores retain the configured threshold; malformed confidences or thresholds
cannot silently use the fast path. Core execution approval remains unchanged.

Local focused suite: 86 pass, zero skips across Council routing, swarm,
shared retrieval, kernel and the seven catalog bindings. This proves current
decision mechanics and negative controls, not business outcome improvement.
Production activation, a consent-cleared matched decision benchmark, and
independent integrated acceptance remain separate.
