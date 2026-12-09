# Nexus exact-scope reader candidate

Master Plan: NEXUS-LEARN-001 and DEC-012. Branch from Core receipt-link candidate
`fd7dc3a791ae1571df60d89f30bbef5f4520b6c8` without changing that source.

The canonical router can exercise an explicitly supplied server-owned scope
via the actual ModelSelector and application PostgreSQL reader. The candidate
is restricted to explicitly low-risk objective review and LLM tiers. It
requires an active canonical environment matching exact ID, name and tenant,
the model selector consumer, exact policy and segment, and unexpired state.
It honors existing sample/decision thresholds, requires enough baseline
evidence, and returns deterministic selection for missing or malformed state.
It does not read the old profile, ranks, provider or cluster fallback.

Disposable PostgreSQL verifies two environments can make different selections
with otherwise equal evidence. Mismatched tenant/environment combinations,
case, whitespace, versions and segments cannot read the first environment's
data. Ineligible requests do not access the state reader at all. Expiry,
inactive environments and unavailable storage return deterministic choices.
The database grants no direct insert or update and no public RPC access.

This is a read-only contract. The test supplies the scope and test-only
synthetic statistics. No deployed call sites construct the scope, there is no
state publisher, activation, legacy backfill, or migration to any deployed
database. Keep production learning disabled. Before widening: establish the
trusted planner-to-Core decision handoff, prove an atomic verified receipt to
evidence/state publisher with exact scope and retention/rollback, and prove
improved subsequent decisions rather than reporting fixtures as live evidence.
