# Nexus original planner decision to Core handoff candidate

Master Plan: DEC-012 and NEXUS-LEARN-001. Builds on the exact-scope reader and
Core receipt seal, without changing their schema or activation status.

The real scoped model selector issues an internal ID once, after a non-default
scoped choice survives current model policy. Missing or ineligible scope and
unchanged choices do not produce attributable decisions. A trusted server
invocation can bind this immutable envelope to one resolved Core run, database
step, and action. Core checks tenant, active canonical environment identity,
and run/step before staging at the actual write-reservation boundary. The
existing approval, atomic claim, dispatch fencing, independent verification
and provider dedup remain authoritative. The envelope is not threaded through
public API parameters, outcome payloads, provider metadata, or result snapshots.

The joined disposable PostgreSQL case seeds synthetic model selection state
and uses the application model selector to issue the decision before the Play
and approval exist. The server test orchestrator, not a public route, explicitly
carries it into normal Core execution. The authoritative receipt is checked for
the same issued ID after a source readback from the independent local fixture.
Wrong environment, stale ID and off-target calls do not attach lineage.

Not a shipping integration: no deployed caller constructs the handoff and the
handoff does not survive a process boundary or queue restart. Core still stores
the environment name on the existing seal; the active UUID check is a
pre-stage check, not atomic with staging. Durable queue-safe producer binding,
an atomic UUID fence, an exact verified receipt-to-state publisher and live
proof remain open. Production learning stays off. No deployments or migrations
to hosted app databases.
