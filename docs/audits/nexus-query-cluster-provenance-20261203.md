# Query-cluster provenance: NEXUS-LEARN-001

Audit baseline: canonical 5fb76af23e17aacc0c977765798195e9a0f9bc0e;
paired influence evidence: c9283a3b695c39f7a8c9f0a8ff4a3a8a0a3bba67.
Disposition: **live routing evidence blocked**; historical capability retained.

- The collector reads organization-scoped logged query text with a date window. Neither
  the collection fields nor the stored cluster rows carry concrete environment identity,
  source-level membership or consent snapshots. The reader does not enforce the
  collector's age window. `computed_at` is generation time, not a source expiration.
- Both Company Intelligence and the model-training path can run clustering. The
  former checks training approval and publishes clusters separately from registry
  registration; the latter separately re-clusters if persistence is requested.
  Both paths use the same org-wide replacement writer. The writer supplies no
  `model_id`; even an optional model reference alone could not prove source scope.
  Org RLS is necessary but not evidence of consent, source lineage, or environment.
- The legacy router could identify exact representative matches or embed current
  and stored text before tier selection. It also preserved an existing cluster
  ID without rechecking anything. A synthetic ablation of the real selector and
  ledger demonstrates tier preference, not recommendation quality or live use.
- The development candidate keeps the existing base strategy segment in the
  canonical router and chat facade. An unproven classification is stripped of
  all four cluster match fields; a plain classification is passed through, and
  neither path reads the cluster table or sends representatives for embeddings.
  The historical matcher and segment implementation remain available for local
  characterization; no records, producers or non-routing consumers were changed.
- Do not restore decision influence until a trusted publisher can attest exact
  environment UUID, source lineage, consent and expiry; then validate current
  eligibility before any text leaves the process or enters a decision. Reuse one
  Core/Nexus scope authority rather than retrofitting an environment name or
  trusting generated timestamps. Review the other consumers (cache warming,
  hybrid memory, entity graph, gaps/analytics) separately before concluding
  platform-wide isolation. No deployment, production learning or retirement.
