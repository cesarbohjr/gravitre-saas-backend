# Dependency impact and preassembled graph context (NEXUS-LEARN-001)

Baseline c8fd999666c3fe3b9c11d5f9ea11487ab48d1aa3.

The ordinary shared router's preassembled graph is assembled in-process by
ContextAssembler from UnifiedRetrievalService. The graph branch calls the
already-filtered KnowledgeGraphService.answer_business_question and attaches
provenance. No separate graph-package cache or request-supplied graph producer
was found at these entry points. AgentIntelligence supplies understanding,
sentiment and the deferral flag to its enrichment facade, not arbitrary graph
context. This does not prove every other transport or evidence type is safe.

DependencyImpactService reads graph links independently when estimating the
effect of removing a connector or an agent. That lane could present the
unscoped cluster endpoint as a declared dependency. Existing indirect lookup
already ignores unsupported types, so no claim that it traversed a cluster.
The candidate uses the existing cluster filter before the 100-row cap and
checks tenant, exact target and endpoints before converting rows to evidence.
It keeps qualifying graph traces and existing foreign-key and workflow-local
reference checks. No schema or admin-history change.

Both connector and agent tests execute the real assistant dependency tool,
with disposable fixtures for the repository and separate schedule/log reads.
The qualifying graph record survives historical-cluster saturation. Unexpected
cluster rows, different-tenant rows and wrong-target rows stay out.

Next: the company-intelligence knowledge-gap writer can summarize raw
representatives and persist advisory copy; DomainOptimizationEngine reads open
gaps and can create add_missing_source recommendations. Ensure a serving
boundary for both new and already-persisted recommendations and preserve
unrelated optimization inputs. This source audit is not live proof. Nothing
was deployed or activated; production learning remains off.
