# Stored cluster edges in shared prompt context (NEXUS-LEARN-001)

Baseline: a00fc9fcfde213c91478a78163ddd153c654dce6.

The existing entity builder links terms from stored representative queries into
a persisted query-cluster/glossary edge, with heuristic confidence. In
`build_entity_context_section`, Glossary → one-hop lookup → label resolution
could admit that edge and load its cluster label into the prompt. It could also
displace an eligible neighbor under the five-edge cap. This source path is
shared by the agent and cognitive-context builders; it is not proof of live use.

The candidate excludes both incoming and outgoing legacy cluster edges in this
prompt lookup before sorting, truncation or label reads. It preserves the five
eligible neighbors in existing order and the department-glossary fallback.
Administrative one-hop history remains available; no row is deleted or changed.
No database operation was added to the prompt path.

Still open: direct edge selection in CognitiveKnowledgeLayer and HybridMemory,
and distinguish explicit advisory explain/multi-hop tools and dependency impact
from automatic prompt assembly. Those lanes have separate readers; this patch
does not establish graph-wide isolation. Independently audit the data lineage of
non-cluster edges and the knowledge-gap provider/suggestion path. Do not assume
that excluding one edge type proves all other graph evidence has valid consent.

Only local/hosted synthetic verification. No deployed changes, provider sends,
feature retirement, or production learning.
