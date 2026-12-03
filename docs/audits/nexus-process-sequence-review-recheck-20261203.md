# Nexus: process-sequence review rechecks actual executions

Master Plan: `5fb76af23e17aacc0c977765798195e9a0f9bc0e`. Base: `133f6bdf097ba6e747dee719a3a9d9151eb26334`. NEXUS-LEARN-001 and NEXUS-DG-001 remain open.

Both admin acceptance routes call the same service. Previously the service could write a pending historical process suggestion into manual inventory using its stored text alone. After the change, explicit admin acceptance remains necessary, and the service also rechecks at least three recent, distinct completed actual executions in the selected environment for the exact ordered step prefix. It scopes step and run to the organization before the limit, rejects duplicate or missing positions, and omits the last run if the ordered page reaches its cap. No proof means no inventory write. Older records remain readable; no backfill, deletion, or activation.

This is fresh corroboration for an advisory manual inventory entry, not reconstruction of the original training cohort, an immutable environment-ID binding, an atomic promotion, or a verified business outcome. The repository records environment names in these workflow traces; do not reuse this rule as Decision Genome evidence. The slow-step one-click mutation path is separate and still needs an exact target/evidence binding review.

A 37-case local regression includes a disposable PostgreSQL/PostgREST check that excludes simulated and other-environment records and recovers ordered rows from storage. No linked environment, customer data, provider call, migration or production write.
