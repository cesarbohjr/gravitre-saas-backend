# Nexus N5: outbox claim fairness benchmark, result (2026-12-13)

- **Preregistration:** `backend/benchmarks/nexus_n5/prereg.json`, committed in `154452cb7` before any run.
- **Runner:** `backend/benchmarks/nexus_n5/run_claim_benchmark.py`.
- **Result file:** `backend/benchmarks/nexus_n5/result.json`.
- **Spend:** none.
- **What it ran on:** throwaway local PostgreSQL 16 clusters only. Nothing was applied to any managed database.

## Question

May the review-only migration `20261213140100_nexus_n5_fair_outbox_claim.sql` be put to the owner for approval?

The migration makes the claim round-robin across tenants. To qualify, it must remove tenant starvation with:
- no material throughput or latency cost;
- no duplicate or missing effects.

## Setup

- **Workers:** 4 concurrent relay workers, each claiming 50 events with a 60 s lease, then completing every claimed event.
- **Trials:** 5 per variant per scenario. Medians are reported.
- **Scenarios:**
  - **burst:** one tenant writes 6,000 events, then 9 small tenants write 40 each.
  - **steady:** 20 tenants with 300 events each, interleaved.
  - **crash:** the burst workload, but one worker dies holding its first batch. Its lease is then expired and the batch is reclaimed.
- **Limits:** absolute numbers come from a single node with fsync off and a unix socket. Only the matched current-versus-fair comparison counts.

## Result: **PASS** (every preregistered threshold holds)

| Scenario | Variant | Throughput (ev/s) | P50 | P99 | Small-tenant P99 |
|---|---|---|---|---|---|
| burst | current | 6,301 | 0.49 s | 0.96 s | **0.99 s** |
| burst | fair | 6,672 | 0.49 s | 0.92 s | **0.10 s** |
| steady | current | 6,054 | 0.47 s | 0.94 s | n/a |
| steady | fair | 5,296 | 0.58 s | 1.11 s | n/a |
| crash | current | 6,946 | 0.45 s | 0.86 s | 0.86 s |
| crash | fair | 6,719 | 0.47 s | 0.90 s | 0.11 s |

| Threshold | Result |
|---|---|
| 0 missing and 0 duplicate effects, every trial of both variants | **holds**: 0 / 0, and 0 rejected completions |
| Starvation removed: fair small-tenant P99 ≤ 0.25 × current (burst, crash) | **holds**: 0.10 s vs 0.99 s (burst); 0.11 s vs 0.86 s (crash) |
| Throughput cost: fair ≥ 0.80 × current, every scenario | **holds**: burst 1.06×, steady 0.87×, crash 0.97× |
| Tail-latency cost (steady): fair P99 ≤ 1.25 × current | **holds**: 1.17× |

## Reading

- **Starvation is gone.** Under the current claim, small tenants behind a burst are delivered last, at about the same time as the overall P99. Under the fair claim, they are delivered in about a tenth of that time.
- **The cost is real but inside the preregistered bounds.** With many equal tenants (steady), the fair claim has about 13% less throughput and about 17% higher P99, because of its per-tenant scan. It costs nothing with one dominant tenant.
- **Crash caveat (observed, not a threshold failure).** The fair claim mixes small tenants into every batch. A worker that dies therefore holds some small-tenant events, and they wait for the lease to expire before another worker reclaims them.
  - This happened in 2 of the 5 crash trials (small-tenant P99 1.00 s and 0.86 s), where the benchmark expires the lease immediately.
  - In production they would wait for the relay's real lease: `DomainEventRelay` defaults to 120 s, with batches of 50 (`backend/app/services/domain_events.py:168-169`). A graceful shutdown releases claimed events early (`release_domain_event`), so only a hard crash strands them.
  - The current claim behaves the same way for whichever events sit in the dead worker's batch. The fair claim simply makes small tenants more likely to be among them.
  - A shorter lease or a heartbeat would bound this. That is not part of this proposal.

## What this does and does not establish

- It **qualifies the proposal to be put to the owner**. It does not apply it. Applying it to a managed database needs explicit owner approval through the migration runbook.
- **NOT RUN:**
  - the architecture's tuned Kafka reference;
  - replication, network and disk-durability cost;
  - production volumes.

  No claim is made about Nexus versus Kafka.
- N5 stays **NOT CERTIFIED** until it has exact-head runtime proof on the integrated build.
