# Exact recorder ownership prototype (disposable only)

Engineering authority: Gravitre Master Plan at `c91eaa3c07d9e05e17561dff1e35dac54b0dc9a4`,
NEXUS-LEARN-001 and NEXUS-DG-001. This is a follow-up to the
[collision checkpoint](nexus-recorder-ownership-checkpoint-20261203.md). It
does not alter PR #632, runtime code, application flags, or product migrations.

The candidate pins one recorder on the existing Core write link before the
dispatch transaction seals its receipt. Each guard uses exact tenant,
environment UUID/name, run, step and receipt, and checks source-of-record
verification against the recorded write. A competing owner is excluded;
ambiguous or withdrawn evidence is deferred, not sent to the other recorder.
There is no new router, ledger, or authority. The database functions are
private fixture functions, not callable by app service roles.

The joined test stages actual Core records in disposable PostgreSQL. It checks
conflicting and repeated owner pins against an uncommitted write, both read
orders after seal, wrong tenant/environment/run/step/receipt, lost readback,
post-seal unbound state, a legacy-owned control, revoked consent and the absence
of fallback. The fixture applies the candidate policy to receipt-backed
recorder replay in real subprocesses, and refuses legacy invocation for the
owned write both before and after replay. The intentionally unguarded
dual-call characterization remains to show the consequence of bypassing this
test routing adapter.

**Cutover still blocked.** The fixture guard and recipient callback are not
the production transaction boundary. Both call sites must pass the same
Core-resolved identity and atomically enforce the owner with recording in the
real terminal/relay path. Prove distinct and mixed writes within a run,
historical and default-off compatibility, exact legacy replay, competing
attempts, crash recovery, and no fallback when identity is absent. No product
backfill, writer activation, planner update or certification follows from this
prototype.

## Transaction-bound receipt-writer verification

A follow-up extends the disposable proof to keep the owner guard and the
existing receipt-backed recorder RPC inside one transaction. The adapter
takes an exclusive lock on the exact settled receipt **before** the guard's
shared locks to avoid a lock-upgrade deadlock. The real SQL insert still runs
as the service-role operation; the guard stays private and the SQL changes
remain fixture-only.

The joined test rolls back an actual attempted insert and verifies that
neither the link nor ACTIONED row survives, races two initially fresh workers
against that receipt, and then retries with another process. Both workers and
the retry resolve the same one persisted row. The legacy callback is excluded
before and after that sequence. This strengthens the receipt-owned path, not
the still-unwired production terminal path or legacy writer idempotence.
Legacy and mixed-write acceptance must use exact step/write keys, not a
workflow-run-wide or external-entity dedupe key.

For the later held-out decision test, freeze an independent availability
clock in addition to event time. Include an outcome that occurred before a
decision but became independently verified and usable afterward. The original
decision replay must exclude it after backfill; only a later new decision may
consume the verified update. Keep evaluator-only payoff labels out of planner
inputs. This is a required negative-control design, not evidence of a current
planner leak or an executed benchmark.

### Resolve ownership from the persisted workflow step

Core's terminal path projects persisted steps through `collect_connector_output_refs`
before `_play_writes` generates legacy ACTIONED candidates. That projection is for
display and evidence, and does not carry a step row ID or durable receipt ID. In the
joined Agent → Play approval regression, the same CRM record and action appear in
two projected refs from distinct steps of one run. Only the first initially has an
authoritative link. The fixture never borrows that link for the second write.
After seeding a second distinct sealed receipt in the synthetic case, the
read-only proof resolves receipt-owned and legacy-owned writes separately by
tenant, exact active environment ID/name, run, persisted step row, sealed write
key and dispatch generation. Wrong scope or missing exact identity returns no
resolution. Revocation preserves ownership, defers the receipt recorder, and does
not give the legacy recorder permission to fall back or block its independently
owned neighboring write.

This covers the real terminal projection and SQL rows in an offline exercise.
It does not change the active terminal fanout or publish a product migration.
The integration must resolve inside the route's transaction from Core's persisted
steps, never from user metadata. Define an explicit defer outcome for missing or
ambiguous attribution on receipt-owned paths, and prove historical/default-off
legacy parity separately before wiring the guard into the active writer.

### Legacy-owned write acknowledgement in the transaction

The existing Core legacy ACTIONED builder runs against the already resolved
persisted step only, in the same disposable PostgreSQL transaction as the
step's immutable ownership check and acknowledgement. The fixture acquires the
receipt lock first and revalidates resolution under that lock. A rollback
removes the new ACTIONED row as well as its acknowledgement; repeating the
same receipt after success returns the saved row rather than creating another.
The synthetic mixed run still defers an unbound step and excludes the legacy
writer for a receipt-owned write. The legacy result has no Nexus outcome link,
and an action observed by Core is not thereby independently verified learning.

This is a rollback-only test bridge using the actual legacy builder, not
production terminal/recovery wiring. The current run-wide finalization receipt
does not include ACTIONED as a durable channel. Do not use a run-complete flag
as proof that a per-write obligation was delivered. For promotion, wire an
atomic per-write obligation into the existing Core terminal/recovery boundary
and prove the crash windows with real re-entry, including explicit historical
default-off behavior. Partial success must be evaluated based on the exact
step and its proof, not promoted from the run status alone. No new worker,
publisher, planner write, or deployment is introduced here.

### Recovery from the original Core terminal event

The joined Agent → governed Play fixture now sends the trigger-created
`execution.outcome_finalized` event to an offline recovery consumer **on its
first claim**, without first editing or requeuing it. Even though the run-level
fanout reports complete, the event stays pending when no handler is registered.
The worker derives the exact environment, persisted step and receipt from
Core's scoped records, commits the existing guarded receipt-backed ACTIONED
operation, and exits before acknowledgement. A standby cannot take a live
lease. After the disposable lease is expired, a fresh worker sees the same
event and outcome ID, rejects the previous worker's stale acknowledgement, and
settles the event. No pending learning evidence is created at this boundary.
Independent business measurement and consented admission remain separate.

Only the disposable fixture registers a consumer. Subsequent test-only replays
for the previous evidence admission and generic Core consumer are kept separate
from the first-claim proof. The hosted fixture remains an offline test, not a
product subscription or a change to the live acknowledgement contract. Before
integrating, explicitly settle the contract for multiple steps, partial success,
deferred owned writes and historical default-off delivery without overloading
the run-level completed flag.

### Core runtime candidate for partially successful Plays

The candidate routes newly finalized, approved partial Play runs in the opted-in
development cohort through Core's persisted steps. A successful step needs its
own recognized outbound mutation and independently read matching provider
record; failed, unverified, inconsistent, and no-op steps do not count. An
append-once identity uses the persisted step row rather than a provider record
or the terminal summary, so two legitimate writes to the same record remain
separate. First terminal persistence pins the writer mode. A Core retry or its
handler on the existing terminal outbox can resume missing rows without
replacing acknowledged outcomes. The legacy generic writer remains unchanged
for default-off and already finalized historical runs.

The flag remains off and cannot opt in a production app or coexist with the
Nexus durable handoff. No database migration, new queue, provider write,
deployment, or learning switch was added. These rows report ACTIONED only,
with no Nexus receipt link or learning/measurement candidates. The existing
exact-scope learner continues to require completed-run provenance; there is
no implicit promotion for partially successful runs. Shared deployment and
cutover, exact environment-UUID ownership on the future receipt-backed route,
and integrated release acceptance remain separate gates.

### Original environment binding on Core recovery

New opted-in development Play runs now use the existing
`workflow_runs.environment_id` foreign key from creation. Only the
server-discovered active row for the exact tenant and environment label can
supply that UUID. Outcome projection verifies the existing binding again and
stores the original UUID on the audit outcome; it does not infer or update
it during retry. Deletion clears the run FK, and rename, inactivation or an
organization mismatch defer recovery. A same-name replacement cannot receive
the old run's outcomes. The legacy/default-off route does not require any
backfill. Application read checks and the FK do not constitute an atomic
active-environment/write fence; that is still required before promotion.

The joined PostgreSQL fixture separately confirms that even a previously
verified metric with an intact settled receipt cannot enter the existing
learning admission route when the enclosing status is partial. The exact
receipt and environment policy is unchanged. This candidate creates no
production migration, receipt links or learned state.

### Atomic environment validation and Core audit append

Core's opt-in partial Play path now calls a service-role-only, security-invoker
function. The function locks the exact environment first, then the bound
approved run and the successful persisted step. It rechecks scope and
independent readback and appends an ACTIONED row in that same transaction.
An existing step acknowledgement can be returned after deactivation, but
an inactive, replaced or mismatched environment cannot authorize a new row.
The step lock prevents a second inserted outcome for the same step, including
a retry with a different proposed ID. The runtime retains its original stable ID.

Separate PostgreSQL connections prove both orders and observe the actual blocking
PID before release: deactivation first leaves no row; write first returns the
same row on retry without admitting a new step; a rolled-back write does not
survive the waiting deactivation. The same mixed-run and outbox recovery cases
remain covered. This is a candidate migration exercised only in disposable
PostgreSQL. It is not applied to any shared or production database. The partial
row contains neither measurement candidates nor a Nexus learning receipt.
