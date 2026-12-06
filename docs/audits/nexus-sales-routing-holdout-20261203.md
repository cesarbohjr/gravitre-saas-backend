# Nexus sales routing: first chronological offline comparison

**Decision Genome gate remains open.** This experiment is tied to the joined
approved sales Play fixture. Core's workflow and approval services run the
write against a loopback CRM stand-in. A separate source read and measurement
produce the persisted evidence; the planner neither invents the business
metric nor receives the evaluator's labels.

The existing exact-scope reader selects a model tier. Its rollback-only
publisher fixture checks the real consent lock and uses the latest of
measurement, recording, and admission times as the earliest availability.
A late observation cannot affect a prior replay. Revocation, a different
tenant or environment, and a partial run cannot change the fixture planner.
Replaying the approved evidence does not apply it twice. No application
publisher, live model, CRM provider, or production learner is enabled.

The frozen fixture contains four later cases with synthetic, evaluator-only
reward labels (SHA-256
`e06b71599fc2a779b1fc7e4bfef7d1c38a5af21b6a5605c4c5023b5c55a77a4f`).
All arms get the same sales objective-review classification and no labels.
The model-router default and current Nexus path with a frozen empty-preference
ledger each score 2/4; the scoped candidate scores 3/4. These are deliberately
small deterministic routing controls, not published model or business-quality
results. They demonstrate that the measured metric can reach an eligible later
routing decision under the test policy, and that the benchmark can detect
both a gain and a loss. They do not establish causality, ROI, parity in Voice,
an actual model-only response benchmark, or production latency.

## Required next evaluation

Use a reviewed, consent-cleared historical or shadow cohort with comparable
CRM facts, candidate actions, permissions and independent source-of-record
labels. Split chronologically by first usable evidence, not by business event
time alone, and block shared-entity leakage across training and holdout.
Before inspecting labels, freeze dataset and model digests, exact source tree,
eligibility policy, recommendation scoring rubric, exact current-Nexus and
actual model-only controls, repeat budget and non-inferiority thresholds.
On the same cases compare outcome-weighted action quality, calibration, p50/
p95/p99 elapsed latency, failures and recovery, and cost per verified outcome.
Run separate governance controls for revoked or delayed evidence, partial
runs, tenant mismatch, contradictory outcomes, correction and rollback. Check
typed and spoken entry parity through the shared runtime and independently
review the evidence on one integrated candidate. No production activation
or provider write is implied by this protocol.

## Effective-route correction

The original hosted 3/4 versus 2/4 routing result scored a tier label.
The current low-risk fallback already resolved the same concrete model as
the learned fast tier, so that comparison did not prove a model or
recommendation changed. Retain the original artifact as fixture behavior,
not as evidence of improvement. The scoped development selector now uses
the existing model catalog to resolve a learned tier, honors the domain
policy, and issues no planner decision for a label-only change. The fallback
model and all unscoped callers retain prior behavior.

The rerun holds the evaluator labels and dataset digest fixed and uses a
fixture preference with a genuinely different concrete model. The scoped
candidate ties both frozen controls at 2/4. A real route change therefore
does not establish better recommendations. The joined test still checks
the receipt, timing, consent and scope gates. This is an internal selection
proof; no deployed ingress consumes the dark exact-scope route and the
recommendation service does not yet prove it uses that selected model.
Do not enable a provider, publish a learner, or certify Nexus from it.

## Observed recommendation gate

Candidate-only reranking now sends a bounded, server-owned shortlist through
the existing model router with an explicit model and no cached responses.
The ordinary deterministic recommendation path and all deployed ingress
remain unchanged. A selection alone does not qualify the Python handoff.
The shortlist result must select an existing option, match the concrete
model and provider, include a model-call identity, and bind to the same
decision, tenant, environment, policy and canonical action. The handoff
still grants no write authority or permission to learn.

The joined test runs this advisory method against a controlled ModelRouter
completion boundary before the actual Core approval and loopback write.
Wrong tenant, fallback model/provider, cached response, missing call ID,
unknown option and injected action fields yield no observation. A different
action or changed decision/scope cannot reuse a confirmation. The model
response is synthetic; **this does not prove live provider dispatch or
database-durable observation identity**. The model-call ID is checked in the
server-side object, not yet verified against a persisted provider log from
the application RPC. Before promotion, prove that durable link at the
single Core boundary, confirm rollback/recovery and run the originally
required real-data quality comparison. Production learning remains off.

## Durable Core provider-log verification

The candidate now checks the existing `model_calls` row inside the same
PostgreSQL transaction that registers the Core handoff and pins consent.
The stored provider, concrete model, call ID, org, environment UUID and
decision must agree; cache or fallback rows, missing/reused calls and
mismatches are declined. Core logs cost even for moderated output, so the
dark rerank path adds decision provenance only after the central model
router accepts the output. The old unobserved consent-registration RPC
is no longer directly executable by the service role. Consent and the
verified provider-call binding remain necessary at later eligibility
checks. Removing the linked provider log makes the outcome ineligible,
rather than transferring its authority to another call.

The offline test generates the real stored row through the Core logger
using a simulated provider completion, then exercises the real SQL
boundary. It checks missing/cost-only logs, altered stored attributes,
wrong tenant, cross-step replay, valid idempotent registration and loss of
the stored call. It makes no inference request to a live provider and
writes only to disposable PostgreSQL. Neither the migration nor model
selection is enabled in production; the synthetic holdout remains tied
at 2/4 and does not establish real recommendation improvement.

### Exclusive claim under PostgreSQL contention

The joined governed-write case exercises two independent database sessions,
two distinct Core execute runs pending approval, and one logged, moderated
decision per race. PostgreSQL's blocking graph confirms the second
registration waits on the provider row before either handoff exists.

- Commit first: one pinned handoff; the waiting claim returns conflict.
- Roll back first: the waiting claim pins successfully; the rolled-back step
  retains no handoff or consent pin.
- In both cases the winning retry returns duplicate and the losing retry
  returns conflict. The additional pending runs never dispatch a provider write.

This is an offline transaction proof, not a live model call, deployment,
learning activation, or evidence of recommendation quality improvement.

### Retention and eligibility use the same lock order

The dark eligibility check now holds the matched provider row before taking
the handoff and consent locks. It revalidates the exact linked row and grant
expiry after the canonical eligibility guard. This is consistent with
PostgreSQL's [lock ordering guidance](https://www.postgresql.org/docs/15/explicit-locking.html#LOCKING-DEADLOCKS)
and with the existing provider retention foreign-key action. The joined
regression uses separate transactions: a committed provider deletion yields
no eligibility and leaves historical lineage with a cleared provider link;
a rolled-back deletion preserves eligibility under the original live grant.
No retention policy, grant scope, deployed configuration, or learning
activation changed.

## Blinded matched-arm benchmark controls

The offline benchmark now rejects CRM facts that happened, became available,
or were recorded after the recommendation cutoff. It also rejects duplicate
cases, duplicate holdout entities, overlap with training entities, invalid
governed options, and inconsistent outcomes. The three named arms receive
the same immutable cohort, option set, and call/token/cost limits. Labels
are evaluated separately after collection, with opaque arm IDs and a
separate reveal mapping. Missing predictions cannot shrink an arm's cohort;
an explicit abstention stays in the accuracy denominator and is shown
separately from calibration on answered cases.

The verifier checks fixture provenance and consumption records, not their
real-world authenticity. Before running a consent-cleared cohort, independently
validate CRM identities and timestamps, verify the evaluation labels against
the source of record, wire real usage instrumentation, and preregister the
scoring rubric, thresholds and exact model/runner/data digests. Future inputs
embedded in free text require source review, not just timestamp validation.
The new controls use fixed fixture outputs to test the scorer. They do not
establish actual recommendation lift, calibration, live latency, or customer
outcomes; the earlier four-case routing control still ties 2/4.

## Evidence binding for the offline comparator

Input references resolve through a reviewed snapshot map. The adapter uses the
exported value rather than accepting text from the submitted case. Exact
tenant, immutable environment ID, entity, record version, chronology and
unrevoked consent are required. The test snapshot map is synthetic; no
consent-cleared CRM export has been collected by this harness.

The joined disposable database test checks the actual Core receipt, pinned
consent, admitted independent measurement and persisted model-call ledger.
The outcome is visible only after measurement, recording and admission.
Wrong tenant or environment, another decision, missing call, an ACTIONED-only
record, late admission and revoked consent are rejected. The original logged
call reports 28 tokens from the database, not an arm's response. This is one
simulated provider call via Core's logger, not full budget instrumentation for
all three arms.

Observed outcomes and reviewed answers stay separate. A verified metric for
the executed option is not counterfactual evidence about unchosen actions.
An independent preregistered review still has to identify acceptable options;
the fixture review only tests the binding and does not prove actual sales
quality. Scope and timestamp claims on a real export must be checked against
its authoritative records before use. No learning publisher was installed.

## Frozen cohort and whole-arm usage reconciliation

The new offline gate pins the exact tenant/environment, reviewed inputs and
training boundary, rubric, independent reviewer list, evaluator labels, runner,
source revision, arm configurations, and common budget. A separate digest pins
the blinded answers before labels are opened. A changed case, label, answer,
budget, runner, source revision, or arm configuration fails the comparison.

Every case and arm must have one complete, independently supplied attempt
trace. Each attempted call, including a retry, needs exactly one meter
receipt with matching run, case, arm, and tenant/environment. Missing, extra,
reused and cross-scope receipts fail, and costs and tokens are totaled before
the budget check. An independently observed zero-call path is still a matched
arm; an absent trace is not. The comparator derives usage from meter artifacts,
not a recommendation adapter's claimed cost.

The new trace and meter tests are synthetic controls, not a live collector.
Real evaluation still requires a consent-cleared cohort, approved rubric and
outcome review, and trusted transport-level observation of all actual calls
(including failed attempts). The one known Core ledger binding is proven by
the preceding joined test; this rehearsal does not establish measured sales
lift, runtime performance, or readiness to switch production learning on.

## Offline HTTP-boundary rehearsal

The model-only and dark Genome arms now execute the real ModelRouter and
OpenAI adapter against the same pinned SDK and in-process HTTP stub. The
current Nexus arm executes the existing deterministic recommendation method,
with fixture graph and suggestion inputs; no calls are observed for that arm.
The fixture observes each HTTP attempt inside adapter retries, retains the
scope for the case and arm, and keeps attempt traces separate from the stub's
meter receipts. A controlled non-billable rejection counts as an attempt,
not as model usage. Timeout and cancellation remain visible and fail
reconciliation if the outcome of billing is unknown. An unscoped or late
background request cannot be sent through the fixture.

This validates offline instrumentation and the advisory paths, not deployed
coverage, real provider billing, a customer benchmark, or a production SLO.
Governance dependencies and provider responses were fixtures; routing,
adapter retry, SDK serialization and the HTTP boundary were exercised.
Next prove that permitted live/shadow attempt evidence is exportable without
assuming timeout or failure means zero spend. Production learning stays off.

## Canonical records and settlement are different evidence

Source inspection at the offline HTTP proof revision found no complete
billing ledger for individual provider HTTP attempts:

| Existing record | What it can show | What it cannot establish |
|---|---|---|
| `ModelRouter.complete` and `model_calls` | A completed normalized response that was logged, token counts or estimates, and Core's estimated cost. The dark handoff can prove an exact moderated call and scope. | Individual HTTP retries, failed/cancelled request usage, or final provider settlement. The native request ID is not persisted by this path. |
| `guardrail_events` and failover attempt summaries | Best-effort operational events such as a pre-dispatch refusal, a final provider summary, or exhausted failover. | A durable per-request meter record. The exhausted/invalid route can emit an empty attempt list, and adapter-internal retries do not have a separate row here. |
| `ModelCallCapture` and internal billing attribution | Request-local capture of logged billable completions for Gravitre's billing and attribution. | Final provider spend or a complete count of transport attempts. |
| Independently verified provider settlement export | May establish billed usage or explicitly confirmed zero for one native request if exact identity, provider account and environment can be verified. | No such approved per-attempt export was collected or proven available in this work. |

The new offline qualification gate admits only an approved, exact provider
account's independently confirmed settlement with a native request identity
and timely evidence. It leaves unresolved attempts visible and unmetered;
this blocks the comparable budget score, it does not drop the case. A completed
call is not necessarily settled, and a timeout, rejection or cancellation
can have nonzero spend. Conflicting and reused rows are denied. The
fixture approval list assumes source authentication happened upstream.
No billing policy, provider integration, or production instrumentation changed.

## Matched case comparison

The offline scorer now reports, for every blinded pair, cases both arms got
right, only the left arm got right, only the right arm got right, and neither
got right. Two arms can have equal totals while succeeding on entirely
different cases. Abstentions remain in the denominator and never count as
correct. Paired scoring uses the same independently verified labels and exact
matched-cohort checks as the existing totals. It does not choose thresholds,
score customer data, or justify promotion.

### Bind the paired comparison to the reviewed evidence

Paired results now reuse the existing frozen manifest and pre-label answer
commitment checks. Changing the held-out facts, rubric, outcome labels, selected
actions, or metered usage invalidates the comparison. The approved manifest
also scopes the opaque arm IDs, so they cannot be linked across distinct
approved environments by comparing IDs. Only the internal offline evaluator
changes. Real outcome consent, independent meter receipts and the quality,
latency and reliability thresholds still need separate verified evidence.

### Whole-arm timing coverage

The offline report can now calculate nearest-rank p50, p95 and p99 in
nanoseconds from a trusted observer's whole-recommendation elapsed times.
It uses the same opaque arm IDs as the reviewed score and requires complete
exact-scope traces and independently matched budget receipts. Zero-call arms
must still be timed. Missing, invalid or cross-scope time evidence cannot
improve a percentile by dropping cases. Fixture elapsed times do not set or
satisfy latency limits. Real measurement must cover the full recommendation
path including waits and retries, with a preregistered sample minimum.

## Actual-record outcome-value rehearsal (offline only)

The new shadow-only choice uses earlier, independently measured outcomes and
known logged allocation probabilities in one exact objective/action stratum.
It receives no later labels. The cutoff, source inventory, receipt identities,
minimum weighted evidence and lift margin are frozen before training. Sparse or
non-overlapping evidence keeps the incumbent. The proposal cannot cross tenant,
environment, entity, objective or allowed-option boundaries.

A separate three-arm comparison scores the blinded choices against a business
metric using only the actions that were actually executed. Core's existing
receipt/consent guard verifies each measurement. A separate join verifies that
the executed action matches the recorded allocation. A match contributes
inverse-probability weight; no outcome is assigned to any unchosen action.
Unknown allocation, poor overlap, abstention with no defined payoff, shared
training evidence, or incomplete receipts block this estimate rather than
silently removing cases. These point estimates are not promotion statistics.

The controlled synthetic test runs the shadow choice learned from six earlier
records on six different held-out records; the synthetic metric improves for
the supported learned policy, while reversing the training outcomes preserves
the incumbent. The prior four-case tier-routing comparison remains tied at 2/4.
The new example demonstrates a complete inference *mechanism*, not customer
uplift. With no independently approved randomized logging records, the factual
value comparison is **not run on customer data**; use the existing blinded
rubric lane rather than inventing probabilities from deterministic histories.
A prospective allocation experiment, access to source records, managed changes
and live provider calls are not authorized by this development proof.

The joined native PostgreSQL test also exercises the new factual reward query
against the actual Core receipt created by the disposable governed sales run.
It accepts the independently re-read synthetic metric, rejects an alternate
action against the same receipt, and preserves the older four-case tie. The
fixture is local and provider-free; it does not supply a randomized customer
cohort or attest anything about production model quality.

### Attribute the blinded arm to the learned policy

The deterministic factual overlay now has an explicit label-free assembly
path. The approved candidate arm pin commits both the runner configuration
and the full training recipe. The existing frozen cohort, usage and answer
checks run first. Core replays the training evidence with the original scope
and cutoff; every observed candidate choice must then reproduce the overlay
on that case's observed current-Nexus choice. An incumbent abstention or a
different incumbent choice cannot be overridden by the learned rule. The
assembler rejects a mismatched choice rather than correcting it after the
fact. It does not attribute model confidence or general reranking to this
overlay.

Replace arbitrary fixture answers with this assembly before the independent
execution custodian commits a real factual arm. Attest the actual source,
runner, training and isolation before signing. Legacy scoring alone does
not attest that an arm executed this recipe, even if its answer hashes and
recorded outcome comparison are valid. The candidate is still offline only;
this is attribution of test behavior, not a result on a real consent-cleared
cohort, permission to run one, or a production learning activation.
