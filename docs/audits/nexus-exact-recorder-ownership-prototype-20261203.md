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
