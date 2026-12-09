# Gravitre Nexus — master plan architecture decision (2026-12-01)

**Status: OWNER-DIRECTED DESIGN / BUILD INCREMENTALLY / NOT CERTIFIED.**
Nexus is Gravitre's proprietary intelligent event-streaming and coordination
runtime. It is a new forward architecture workstream inside the existing
Master Plan, not a replacement for the 43-finding historical audit, a third
competing execution authority, a new QA workflow number, or release approval.
The existing PR #610 (Track A) and PR #611 (Track B) ownership boundaries,
release blockers, legacy retirement rules and twelve-QA program remain intact.

## Architecture and product mandate

Voice / Chat / Workspace / API -> unified interaction lifecycle ->
CognitiveTurnKernel and existing objective/capability owners -> Nexus
coordination -> existing governed Agent / Play / Workflow execution ->
independent outcome verification -> organizational learning -> Intelligence Core.

Nexus owns event delivery and coordination contracts, not business reasoning,
approval, provider execution, audio transport, or authoritative domain state.
Reuse the existing PostgreSQL domain_event_outbox, domain_events service,
domain_event_relay_scheduler, canonical run/approval/receipt owners, and
DEC-011 durable erasure ledger. Existing outcome_event_bus and
notification_live_bus are bounded best-effort presentation projections, never
proof of durable delivery. Do not route real-time PCM through the durable event
journal. Voice media identity and interruption remain Track A responsibilities.
Do not duplicate existing journal, scheduler, or execution authorities.
Inventory active producers/consumers, persisted compatibility, and failure
semantics before adding or retiring paths.

## How Nexus should outperform Kafka for Gravitre

Kafka is a mature distributed log, with partition ordering, retention and
replay, consumer groups, high throughput and ecosystem support. Nexus must
match the delivery, ordering (where required), replay, recovery, observability
and scale guarantees its workloads actually need; superiority is a measured
goal, not an existing fact. Optimize for end-to-end business outcomes rather
than broker throughput alone.

| Dimension | Gravitre-specific target |
|---|---|
| Event delivery | Durable scoped identity, replay and independent consumer progress |
| Semantic routing | Tenant-aware capability and objective context through existing intelligence |
| Priority | Bounded deterministic safety lanes plus evidence-based optimization |
| Causality | Correlate event, turn, objective, run, action, receipt and outcome |
| Governance | Revalidate current authority at dispatch; replay never implies approval |
| Learning | Feed independently verified outcomes to existing ML/learning owners |
| Cost and speed | Lower useful-outcome cost and tail latency at matched guarantees |

Benchmark against a tuned Kafka reference and the current PostgreSQL/Redis
baseline using matched payloads, event rates, durability, replication,
consumer counts, retention, fault schedules, warmup and hardware budgets.
Record throughput, P50/P95/P99 latency, CPU, memory, storage, network bytes,
recovery time, duplicate/missing effects, cost per verified outcome and
tenant fairness. Pre-register thresholds and repeat trials. Do not claim
general Kafka superiority from synthetic or single-sample results.
Use the existing 2,720-operation DEC-011 benchmark as a continuity control,
not a substitute for a streaming benchmark.

## Eight proprietary capabilities

1. **Semantic event intelligence:** interpret business relevance using existing
   objective and capability owners; low confidence abstains rather than invents.
2. **Causal event graph:** correlate dependencies and evidence, preserve causal
   ordering where needed without global ordering or false causal claims.
3. **Adaptive priority engine:** deterministic safety and per-tenant quotas
   precede learned urgency/impact ranking; prevent starvation.
4. **Autonomous event composition:** correlate multiple signals and invoke
   existing play/agent/workflow selection or builder, not a duplicate planner.
5. **Governed event execution:** existing run/approval/tenant/environment scope,
   consent and revocation revalidated before any external effect.
6. **Self-healing recovery:** durable obligations, bounded leases/backoff,
   deduplication, missed hints, reconnect/restart, dead-letter and redrive controls.
7. **Predictive resource allocation:** measured workload forecasts, admission
   control, backpressure, bounded queues, fair budgets and safe fallback.
8. **Outcome-driven learning:** independently verified results, consent and
   provenance, calibrated confidence, comparison with baseline, no unverified
   self-reinforcement.

## Required practical business outcome (mandatory acceptance, not a demo)

Given a spoken or typed objective "I want to increase sales by 15% this month",
the same canonical engine must identify the metric and period or ask for
clarification, discover actually authorized systems (e.g. CRM, billing,
marketing, support), retrieve evidence, establish baseline or report unknown,
identify cross-source opportunities and recommend an evidence-ranked plan.
Correlate declining conversion, recurring revenue, acquisition efficiency and
support issues only when actually supported. Select existing plays/agents/
workflows or compose a governed executable graph, surface missing connections,
and obtain required approval. Execute only authorized sandbox effects; persist
receipts and independently read back provider results, reconcile unknown
outcomes rather than repeat writes, track the monthly metric and verified
incremental outcome. A 15% target is not a promise. Demonstrate measurable
improvement against a declared baseline in a controlled fixture and separately
prove real provider readback where authorized. Report partial/blocked outcomes
honestly. Voice interruption/revision must preserve completed effects and
prevent superseded pending effects. Repeat with churn/revenue leakage.
Passing event delivery or generating a plan is not business-outcome acceptance.

## Incremental implementation and exit gates

N0 — inventory existing event and authority owners, source-to-runtime traces,
active callers, compatibility and invariants; freeze no new competing runtime.
N1 — canonical versioned event contract, tenant/environment, stable identity,
correlation/causation, schema, classification, idempotency scope and provenance;
reuse current outbox and receipt contracts before schema changes.
N2 — durable journal/outbox and replay: certify actual SQL transactions,
rollback, duplicate delivery, lease fencing, consumer offsets/retention,
missed hints, reconnect, restart, dead-letter and tenant isolation.
N3 — semantic routing and causal graph: existing reasoning, evidence and
capability selection; bounded nonblocking routing and deterministic policy.
N4 — governed coordination: actual chat/voice/agent/play/workflow paths, fresh
approval, cancellation/revocation, ambiguous commits, idempotency and verified
provider outcome. No duplicate dispatcher.
N5 — adaptive scheduling and ML optimization: budgets, backpressure, fairness,
calibration, safe degradation, observable deterministic fallback.
N6 — proprietary distributed log/storage/transport only after evidence that
current storage cannot meet agreed SLOs; design partitions, replication,
durability, failover, retention, migration and rollback before adoption.
N7 — matched comparative load/fault benchmarks and integrated customer
journeys; final existing 12-QA acceptance, owner sign-off and controlled rollout.
All phases remain NOT CERTIFIED until their own exact-head and runtime proof.

## Revised proprietary technology portfolio

| Logical technology | Ownership |
|---|---|
| Intelligence Core | Business reasoning, objective and strategy |
| Nexus | Intelligent event delivery, replay and coordination |
| Voice 3.0 | Natural duplex interaction and media lifecycle |
| Knowledge Architecture | Tenant-scoped context, memory and provenance |
| Execution Engine | Canonical agent, play and workflow runtime |
| Governance Engine | Deterministic authorization and policy |
| Learning Engine | Verified outcome measurement and ML optimization |

These are logical responsibilities, not seven mandatory microservices.

## Architectural non-negotiables

- PostgreSQL durable domain authority; notifications only accelerate recovery;
  Redis remains replaceable acceleration, never the only committed obligation.
- Stable tenant/environment-bound event and effect identities; typed versioned
  schemas, minimal payloads and no secrets; retention/redaction/deletion policy.
- At-least-once delivery with idempotent effects, explicit ambiguous external
  commit handling and fenced leases; no blanket exactly-once provider claim.
- No AI-controlled safety guarantees; deterministic auth, scope, approval,
  cancellation, resource limits and validation fail closed.
- Per-aggregate ordering where needed; no reliance on identity sequence as
  global commit order; independently recoverable consumer progress.
- Bounded retries, backpressure, fairness, fault isolation and observability;
  no missing committed obligation or silent critical event loss.
- One semantic owner and one execution authority across modalities; no parallel
  voice planner, event broker or approval store. Retire only with proven parity.
- Real DB/provider/consumer evidence, negative/fault tests, exact SHA,
  rollback, privacy and owner review; no production mutation or deployment
  from a design amendment. Do not weaken existing acceptance thresholds.

## Track alignment and current gates (2026-12-01)

Track A (PR #610, feat/qa-master-voice-parity-gates):
- Baseline e3097ef; objective regression run 46720143147: 40 pass, 1 fail,
  abbreviated "Increase sales by 15% this month" not recognized. Repair
  canonical metric/intent semantics, preserve ambiguity honesty, rerun exact
  targeted and neighboring regressions. Then run isolated actual-audio
  objective acceptance; correlate turn/objective/run/receipt, do not persist
  raw media in Nexus. No promotion of uncertified codec/transport candidates.
- Maintain single brain and generation fencing; test cancellation and
  superseded approvals across real audio and typed surfaces. N1/N4 consume
  shared identity and outcome contracts, not another voice runtime.

Track B (PR #611, feat/master-qa-tranche27-orchestration):
- DEC-011 experiment/dec011-event-wakeup 3c10d43: nine observed workflows
  passed; run 46748870054: four real PostgreSQL/Redis tests passed, 0.159 ms
  wake, 10.981 ms erasure, 1.008 ms reconnected wake. Single observations,
  simulated obligation RPC, accelerated fallback test; not production or P95.
- Next certify real migration-backed SQL ledger with actual retirement,
  trigger, service-role RPC, rollback, missed/restart/reconnect and tenant
  isolation. Then PR #627 controlled integration and existing QA gates.
- N0 inventory existing domain outbox producers, relay, handlers, receipt
  consumers, in-process projections and erasure ledger. Extend existing
  owners rather than create duplicate tables, brokers or schedulers.
- Advance DEC-012 governed Agent -> write -> durable outcome on satisfied
  prerequisites. Existing 43 historical findings keep IDs and closure rules;
  no denominator inflation or closure inferred from Nexus work.

Shared gate: PR #611 governs this document and cross-surface contracts; PR #610
owns Voice 3.0 implementation. Each independently publishable change carries
expected-head safety check, exact-SHA tests, explicit failures and evidence.
Nexus is the shared architecture, not a third implementation track.


## Umbrella plan and resume authority

[Gravitre Master Plan — Voice, Core and Nexus](GRAVITRE_MASTER_PLAN.md) is the canonical cross-project entry point and resume checkpoint. Follow its dependency-first sequence and refresh live branch/CI evidence. This document retains its detailed scope and acceptance obligations.
