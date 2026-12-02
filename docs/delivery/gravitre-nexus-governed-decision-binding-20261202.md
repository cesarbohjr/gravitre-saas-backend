# Binding a Nexus outcome to the governed decision

**Status:** source trace and proposed acceptance contract, not an implementation. Traced on the Nexus planner-reuse candidate `8ce09855ad5c7d4fa78618d832a622159dba8a43`. No scope, production policy, or provider behavior changed.

## What exists

1. The [canonical router](../../backend/app/services/intelligence_router.py) computes the task segment and strategy; the [model selector](../../backend/app/services/model_selector.py) evaluates its own eligible keys (for example `llm:fast`) in that segment. The composite `route:…` strategy recorded for routing is not automatically an eligible model-selector key. The department is not the selector's task segment.
2. [DEC-012 dispatch](../../supabase/migrations/20261128150000_run_write_dispatch_commit.sql) binds the service-owned write ledger entry to its authority run and claim generation, and atomically records dispatch against the approved run. A prepared, failed, or uncertain record does not establish a successful write. Dispatch or provider acceptance alone does not establish a business result.
3. [Play ACTIONED recording](../../backend/app/services/execution_outcome.py) emits one event per consequential write, with the run, Play and source-record candidates. [Source-of-record verification](../../backend/app/plays/verification.py) loads the existing tenant-scoped ACTIONED record and ties the independently measured result back with `verified_from_actioned_outcome_id`. The recommendation projection in the [quality engine](../../backend/app/services/recommendation_quality_engine.py) carries the result and run IDs, not an immutable decision ID or exact consumer scope.
4. [Learning ingestion](../../backend/app/services/learning_signal_aggregator.py) independently validates business evidence but obtains the strategy from event fields and obtains its bucket from department. That is not the authority for a new scoped selector preference. The [learning state and history](../../supabase/migrations/20261202091000_nexus_versioned_strategy_learning.sql) are tenant/segment/strategy scoped; they do not have a separate environment dimension. The [existing insert and mirror path](../../backend/app/services/outcome_learning_service.py) persists before its best-effort mirror, while the projector can skip an already-recorded projection. Replays must not leave this work silently unattempted, or execute a provider again.

## Proposed binding

Capture an immutable server-generated decision reference at the point the chosen plan revision is persisted and bound to its run. Reuse the authoritative Core run, plan/step, and write-claim owner. Add only the missing attribution link, not a second authorization or execution ledger. The decision record needs authenticated tenant and environment, owning run, plan revision and step, consumer/policy version, exact selector-produced segment and the actual selected eligible strategy. Replanning creates a new revision; never rewrite old credit. Keep the snapshot minimal, without prompts, secrets or raw customer records.

Resolve backward from the verified business result:

```text
verified result → ACTIONED write event → exact finalized write receipt
                → authority run / plan revision / step → immutable decision
```

Require a unique match on the server-resolved tenant, environment, run and write identity, with the same action/connector and independent record lineage. A run ID alone is not sufficient for a multi-write run. Use the existing logical action/ledger identity as the write reference and persist it at the ACTIONED boundary if it is not already available. Do not join by approximate time, department, entity name, or inferred tool order. Deduplicate the canonical business evidence across projection forms, retain the original decision for replay and rollback, and use the existing durable event/receipt owner for retries rather than the best-effort mirror alone. Keep unbound legacy business results and diagnostic observations available for reporting only; never backfill decision authority by inference.

The selector may learn only the originally chosen eligible key, in the same exact task/consumer/policy and tenant/environment scope, with consent and current lifecycle eligibility. Do not expand a cluster outcome to a base segment or a department, or substitute an adjacent intent, another model, an override, or a confidence label. Keep the already-existing fallback semantics separate: they must not expose this new scoped evidence outside its exact namespace. Require environment isolation on **both** update and subsequent read before enabling the bridge; it cannot be supplied only as metadata on the output event. None of these data grant execution or approval authority.

## Acceptance slice

Use one existing Agent → Play governed-write journey with a successful atomic claim and verified write, then a separately measured logical outcome. Assert credit with no skips across the exact selector and a later decision, plus deduplicated replay and rollback to its original preference. In the same fixture, confirm that provider acceptance with no independent result, missing/ambiguous or stale binding, a different tenant/environment/intent, an unapproved strategy, revocation before dispatch, or withdrawn consent produce zero preference update. If the projection was persisted before its learning attempt, durable retry applies exactly one update; retries after a successful update apply none. Cover two legitimate steps against the same entity so the run-level ID cannot pick the wrong decision. Then extend to negative outcomes and held-out decision quality without equating the test fixture with customer uplift.

## Inert resolver proof

[`resolve_attribution`](../../backend/app/services/nexus_governed_decision_binding.py)
tests the join and eligibility contract over normalized immutable records. It is
not called by runtime code, and it does not read or write any learning ledger.
In particular, the positive flags supplied to this function represent proofs
that a future authoritative storage adapter must establish; request metadata
cannot be used to construct those inputs. The test compares two writes to the
same record and requires the exact receipt, claim generation, action, connector,
plan revision and step before using the original selection. Missing, duplicate,
uncertain, cross-environment, broader-segment and ineligible evidence produce no
attribution. Repeated resolution returns stable canonical evidence identity but
does not provide persistent deduplication.

Run from `backend`:
`python -m unittest tests.services.test_nexus_governed_decision_binding`.

Before activation, join the real Core-owned records, prove environment-scoped
learning updates and reads, and run the joined rollback/approval acceptance
slice above. No existing data is migrated or backfilled by this proof.
