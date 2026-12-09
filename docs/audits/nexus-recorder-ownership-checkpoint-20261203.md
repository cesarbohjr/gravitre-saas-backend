# Nexus recorder ownership and consent checkpoint

**Not certified. No production learning, deployment or writer activation.**
Applies to the receipt-backed experiment following the Phase A audit; it does
not change draft PR #632 or the authoritative Master Plan.

## Recorder ownership: gate failed in an explicit dual-call control

The normal terminal fan-out can invoke the generic Play ACTIONED writer. The
receipt-backed Nexus writer is not wired to that fan-out or to the live relay.
One experiment groups the two calls around the same governed write (same
persisted run, action and normalized source key) in disposable PostgreSQL.
Invoking the generic writer after the receipt-backed writer creates a second
ACTIONED row. This demonstrates coexistence is unsafe without selection; it
does **not** demonstrate that production currently calls both. The verified
admission table still retains only the original receipt-backed candidate.
No third writer or consumer was added. No provider was called.

## Minimum cutover contract to implement with the Core owner

1. Seal one authoritative recorder owner per exact governed Core write
   identity. Derive it from persisted tenant, environment, run, step and
   dispatch identity; never infer the owner from an outcome record's external
   entity ID, or a caller supplied field.
2. Split eligible receipt-owned writes away from legacy projection when
   accessing the established terminal path. Unlinked legacy writes keep the
   existing reporting behavior. A known receipt-owned write with missing,
   revoked, expired or inconclusive evidence must defer; it must not fall back
   to a second writer. Mixed or multi-write runs need proof per write, not a
   run-wide switch. Idempotency must hold across persisted retries and
   rollbacks, including pre-existing legacy rows.
3. Preserve one recorded result, typed outbox and established relay. Test
   both entry orderings and simultaneous attempts, failure/retry, missing and
   stale bindings, same real source across two valid distinct writes, and the
   default-off configuration with no loss of accepted legacy reporting.
   Require exact integrated evidence and explicit authorization before rollout.

## Consent at apply time

The test reuses the existing private guard with a dummy temporary-table
mutation in the same database transaction. The control writes while the
pinned grant is valid. A separate transaction cannot change consent past the
held row lock. A deliberately shortened fixture grant then expires between
the initial successful check and the attempted effect; rechecking inside the
effect statement prevents the write. The fixture rolls back and never writes
planner state. This is not a production publisher or a measured decision
improvement. Rollout still requires exclusive writer ownership, expiry and
revocation at the actual apply boundary, retraction and verified later reuse.
