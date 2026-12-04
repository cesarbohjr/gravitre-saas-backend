# Direct graph context admission (NEXUS-LEARN-001)

Baseline: 9fb3c814574d8efc2fb8a4a06fbbdae4c6fa489c, which already guards
historical cluster labels in the shared one-hop entity prompt.

Two independent reads bypass that function. CognitiveKnowledgeLayer emits edge
endpoints into the shared KNOWLEDGE package and prompt. HybridMemory can match
edge types and use the graph rows in ranked retrieval and cognitive recall.
In both readers, filter legacy query-cluster endpoints in the same tenant query
before the existing row limit, then check returned tenant and endpoints again
before assembly or ranking. Both endpoint columns are nonnull in the existing
v6 migration. No broader graph access, extra network round trips, data change,
or migration. Unrelated graph capacity, normal memory and glossary paths,
and administrative history are retained.

The paired fixtures call the actual knowledge pack and ranked recall services.
They seed more legacy edges than the query budget, then preserve an eligible
edge beyond them. Both endpoint directions and nonmatching tenant rows stay
out of the result. Deliberately incomplete reads cannot admit extra invalid
rows. The test transport is local, not evidence of live query plans or latency.

Still open: automatic graph explain enrichment and Rads, explicit graph tools
and bounded multi-hop paths, dependency impact and knowledge-gap advice. None
are covered by these two direct readers. Other graph edge types still require
their own source and consent audit. No production learning or deployment.
