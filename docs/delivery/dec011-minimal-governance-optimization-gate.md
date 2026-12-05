# DEC-011 Track B: minimal governance, measured scheduler optimization

Status: EXPERIMENTAL / NOT CERTIFIED. Source baseline: PR #611 commit ccc7b10eba89cdd0d20fb30bb58fe228a0a8e0e3. Experimental PR #626 is not authorized for production.

## Decision and non-goals

Keep PostgreSQL's existing memory-cache erasure obligation ledger as the **only durable retirement authority**. Preserve per-replica local cache eviction, indexed Redis deletion, and periodic ledger replay. Do not introduce a second policy engine, another approval step, a separate durable queue, or a coordinator that becomes an authorization authority. Avoid making governance improvements dependent on unrelated architecture changes.

## Measured bottleneck

The 2,720-operation paired benchmark on the experimental lane showed treatment-minus-control Redis network output of approximately 1,884,765 and 1,884,751 bytes per 34-second treatment phase, with two replicas and no retired writes. This is **not** proof that the network overhead is entirely avoidable: reconcile scans, fixture traffic, and instrumentation share the process. The first optimization target is duplicated Redis reconciliation, not durable ledger replay or local eviction.

## Smallest acceptable implementation experiment

1. Compare current independent periodic reconciliation (A), event-hinted wake with mandatory periodic fallback (B), and event-hinted wake plus one **non-authoritative** bounded shared-scan lease (C). Retain the existing code path as rollback.
2. Publish event hints **only after** the authoritative PostgreSQL transaction commits. A missing, duplicated, reordered, or forged hint must never create, cancel, or authorize an erasure obligation. The hint is a latency optimization, not an execution permit.
3. Every replica continues its own local eviction and indexed sweep. Shared reconciliation may be de-duplicated only if lease expiration, crashed owner, and scan-cursor recovery are verified. Never skip an obligation based solely on a Redis lock or notification.
4. Compare A/B/C using identical two-replica fixture traffic, a 10,000-key control population, raw per-request latencies, Redis CPU/network, and actual retirement convergence. Include post-commit loss, duplicate hints, restart, Redis outage, unindexed late write, unrelated tenant preservation, and process crash.
5. Reject C if coordination overhead or cursor recovery complexity outweighs the measured improvement. A simple periodic fallback is preferable to a distributed leader-election subsystem.

## Acceptance gate

Exact-SHA QA01, QA04, and QA10 must pass. Inspect actual executed cases, not just workflow conclusions. Recalculate raw benchmark totals and paired P95 deltas. No unexpected cross-tenant deletion; no lost late-write recovery; no unbounded scan; no reliance on event delivery for correctness. Record convergence P50/P95 and incremental Redis network/CPU before declaring a win. Do not relax an existing acceptance threshold to achieve a pass.

## 43-finding closure discipline

The source register contains 43 records. Distinguish **administrative consolidation** from remediation (for example, ECO-001 is consolidated into ECO-002 but explicitly not remediated). Do not add a governance loop merely to change a status. A finding closes only with its existing required source-to-runtime proof, negative and positive regression evidence, exact-SHA CI, and production/provider evidence where required. Do not manufacture approvals or certify undeployed code. Bundle related gaps under their existing owner; fix the runtime failure first, then attach evidence to the canonical register.

## Immediate disposition

Track B exact-head CI for ccc7b10 was in progress at the latest observation. This record defines the experimental acceptance boundary; it does not claim that A/B/C have been implemented or tested. No migration, deployment, or merge is authorized.
