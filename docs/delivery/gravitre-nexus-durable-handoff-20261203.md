# Restart-safe planner decision and atomic environment identity

Master Plan: DEC-012 and NEXUS-LEARN-001. This isolated candidate extends the
in-process proof at `d7ebd7bfab2fdc17b5cc84e3847360748c4b043f`.

The trusted producer registers one immutable UUID-scoped decision against a
pending approval's existing run, version, hash, and exact step and action.
The service-only worker RPC reloads that row from PostgreSQL using canonical
execution identity. It locks the matching active environment row in the same
transaction as receipt-lineage staging. The dispatch transaction fences the
same UUID again before its existing approval-controlled seal. The reader
requires the stored UUID and exact namespace; a name-only read cannot obtain
this lineage. A reused environment name cannot recover its predecessor's
attribution. Neither registration nor staging reserves or authorizes a write.

The isolated joined test uses an actual planner-issued ID, durable registration,
two fresh worker subprocesses that receive execution identity without the
planner decision, and the normal Core claim and receipt. The first subprocess
stages; the next sees the same durable link. The canonical dispatch RPC rejects
the same-name replacement environment before provider I/O. Existing approval
and independent readback still apply, with one fixture provider effect.

No deployed producer or publisher. The scoped read state is still test-seeded.
The candidate flag is off by default and separate from production learning; no
production migration, activation, or release. This tests fresh worker processes
at the persisted handoff boundary, not a live queue worker crash after provider
dispatch. The verified receipt-to-state publisher and live gates remain open.
