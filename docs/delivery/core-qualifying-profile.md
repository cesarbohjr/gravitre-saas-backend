# Core qualifying profile (D11)

The governed-write recovery path is opt-in per deployment. The global defaults stay off; no default changes. A deployment that qualifies M1 sets these three settings in its own environment:

| Setting | Value | Effect |
|---|---|---|
| `WRITE_AUTHORITY_MODE` | `enforce` | Writes need a declared, checked authority. |
| `WRITE_INVOKE_IDEMPOTENCY_ENABLED` | `true` | Every write invoke claims a durable idempotency row before dispatch. Reruns and restarts replay rather than resend. |
| `NEXUS_DURABLE_CORE_HANDOFF_ENABLED` | `true` | A governed run write stages its Nexus handoff (`stage_durable_core_handoff`) before the dispatch commit. A prepared Objective write refuses without it (`prepared_lineage_required`). |

## Required migrations

These must already be applied wherever the profile is turned on:

- `20261016032018_write_invoke_idempotency.sql`
- `20261016032029_write_invoke_idempotency_grants.sql`
- `20261102095000_autonomous_atomic_write_claim.sql`
- `20261128150000_run_write_dispatch_commit.sql`
- `20261210005000_stage_observed_core_handoff.sql`

## Proofs on this exact profile

These run on real Postgres in `tests/db`, with the profile's flags on:

- `test_step_claim_restart_pg.py`: a killed claim's receipt is reconciled exactly once after restart. Incomplete readback cannot settle it, and a generic refusal neither reconciles nor dispatches.
- `test_receipt_finalization_restart_pg.py`: an unsettled receipt survives a restart and settles exactly once.
- `test_objective_freshservice_receipt_pg.py`: a prepared Objective write produces a durable receipt, then independent credit.
- `test_autonomous_full_dispatcher_pg.py`:
  - a real worker killed and restarted cannot dispatch twice;
  - a run revoked before the atomic claim, or after the prepared approval read, never dispatches.

`tests/services/test_qualifying_profile_d11.py` pins four facts:
- the defaults stay off;
- the three settings resolve from the environment;
- the migrations and proofs above are in the repo;
- a prepared Objective write refuses without the durable handoff.

## Notes

- A connector-neutral (D08, binding version 2) prepared write needs a staged Nexus handoff to dispatch on this profile. The single-write exemption stays limited to the frozen SLA binding (version 1).
- Rate limits and F1b are unchanged by the profile.
- Changing a hosted environment's settings is a managed configuration change. It is made by the environment's owner, not by this document.
