# Query-cluster consumption audit (NEXUS-LEARN-001)

Reviewed against isolated exact source 6ff99dcd6f706ef4b688175a377afc4c1fcf05ab.

| Consumer | Actual use | Disposition |
|---|---|---|
| Cache warming | The application lifecycle starts an optional periodic task. It read stored representative text and invoked normal RAG with environment `default` despite having no source environment or current authorization. This could consume provider and cache resources; the presence of the path is not production invocation evidence. | Candidate pauses only background warming at its entry point. Demand-driven RAG is untouched. Live effect on cold-cache latency remains unmeasured. Restore warming only with a trusted eligible query source and matched performance measurements. |
| Hybrid memory | Shared kernel recall takes episodic and graph buckets; unified retrieval ranks episodic, graph and vocabulary. Neither ranks the raw cluster bucket. However, the redundant cluster fetch could cause the whole bundle to fail when that store is unavailable. | Candidate removes the unused read, preserves the empty response field for compatibility, and tests that other evidence still ranks with one independent store unavailable. This does not close graph-derived provenance. |
| Graph construction and prompt assembly | The rebuild joins representatives to glossary terms and writes cluster-to-glossary edges. The shared prompt builder can resolve those neighbors' labels from the organization-wide cluster table. Other graph traversals have their own selection contracts. | Open: test persisted prior edges as well as current rebuilds, and verify which graph/context surfaces can admit them. Keep administrative history distinct from decision evidence. Do not delete rows or block unrelated graph evidence. |
| Knowledge gaps | The company intelligence pipeline can pass newly generated cluster rows to an advisory suggestion call, then insert open knowledge-gap rows. The admin snapshot reads knowledge gaps and clusters. | Open: verify restrictions on provider invocation, live consent/expiry and environment authority for both the advisory builder and its readers. This audit is not evidence of current exposure or deployment. |

No deployments, provider calls, database migrations, live access, retirement, or production learning.
