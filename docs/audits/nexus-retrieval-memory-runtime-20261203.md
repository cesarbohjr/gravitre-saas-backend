# Retrieval-memory runtime evidence

Master Plan: NEXUS-LEARN-001. Compared against the canonical Master Plan
revision `5fb76af23e17aacc0c977765798195e9a0f9bc0e`. The training/catalog,
ranker, cluster lookup and review-service files used for this crosswalk
matched that revision before the candidate change. The evidence branch
adds dark selector methods and versioned ledger reads; the paired selector
fixture uses the ordinary selector and supplies an empty versioned store.
No integrated certification is implied.

The retrieval-memory catalog entry is a composition, not a fourth learner
in the serving path. The unified training command calls the three component
trainers only after checking all four training permissions. The generic
catalog inference alias resolves the ranker registry entry, not a composite
of the three serving paths.

| Component | Current consumer | Paired fixture result | Remaining evidence |
|---|---|---|---|
| Retrieval ranker | `RAGService.retrieve_hybrid_rows` loads a consented org ranker weight, then adjusts chunk ordering using source reliability after reranking. | The same candidate chunks rank B then A under the learned fixture coefficient; after permission is revoked they rank A then B under the fixed coefficient, even with a previously warm learned cache. Default-weight cache remains a hit without another permission or registry lookup. | Live artifact, real outcome lift, and learned-cache p95 unaffected claim are all unverified. |
| Query clusterer | v3 training can persist tenant cluster rows; live query matching reads those rows, which can select a cluster-specific score history in the existing model selector. | With a matching cluster and controlled ledger history, the same task uses the reasoning tier preference. Without the matching cluster, it uses the base segment and does not select that tier. No concrete model or customer recommendation was compared. | The persisted cluster reader does not load the trained cluster artifact directly. A tenant-filtered row is not artifact provenance, and current consent, expiry and environment treatment on this persisted path need a separate review. |
| Memory promotion scorer | Admin candidate review uses the shared catalog inference gate to display an advisory score. | Authorized fixture adds a score without changing candidate order or status. Denied consent leaves the same queue unchanged and does not load or invoke the model. | No promotion or human decision changed in this fixture. The admin review is not runtime learning or automatic approval. |

## Warm-cache permission repair

Previously the full cached retrieval result returned before the ranker
permission, registry and federation checks. Cached results with a non-default
reliability coefficient now revalidate that effective coefficient through the
same scoped loader as a fresh retrieval. If it is no longer permitted or
changed, the service recomputes from the ordinary ranking inputs and reuses
the checked weight exactly once. Unexplained legacy cache entries are treated
as misses. Retrieval and rerank storage, tenant and environment cache keys,
and existing score thresholds are unchanged.

The test uses a serialized fixture artifact and local dependencies only. No
customer data, inference provider, consent changes, deployment, or production
learning are involved. These are bounded decision-path controls, not evidence
that the composition is deployed or improves customer decisions.
