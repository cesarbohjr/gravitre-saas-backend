# Decision-facing graph explanations and traversal (NEXUS-LEARN-001)

Baseline 1e21ada100445616cefcfc54cd05ca28fa7489a6.

Automatic router enrichment and Retrieval-Augmented Decision Service (RADS)
both call the same one-hop explanation service. RADS attaches graph context to
the recommendation's evidence; it does not pass that context into the
recommendation call itself. The explicit explanation endpoint also uses this
reader and passes the graph to its explanation generator. Business-question
and graph recommendation paths can instead traverse multiple hops; a cluster
node could serve as a bridge, not just an output label.

The candidate applies the existing one-hop exclusion before neighbor ranking
and before any serving hop can visit an unscoped cluster. A cluster cannot be
a serving root, including when the entity resolver returns a cached match.
No new query or provider invocation was added. Eligibility for other edge
types and their existing evidence caps are unchanged. The raw admin traversal
explicitly retains historical cluster inspection under its existing admin
guard. Stored edges, one-hop admin history and graph builders are unchanged.

Local controls exercise real router enrichment and RADS response assembly
with simulated supporting services, then test allowed graph evidence, blocked
cluster roots, traversal through a would-be cluster bridge and admin history.
They do not prove live use or recommendation improvement.

Remaining: preassembled graph payloads and independent dependency-impact
readers, knowledge-gap advisory generation, provenance of other edge types,
and a live integrated proof. No deployment, feature activation, migration,
or production learning.
