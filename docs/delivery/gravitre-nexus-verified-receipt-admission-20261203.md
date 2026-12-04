# Exact verified receipt admission for Nexus

NEXUS-LEARN-001 and DEC-012. This isolated candidate extends the restart-safe
Core handoff at `032d4dc4a7be146f5a63ecbc968fd34bac2a2cbf`.

A service-only PostgreSQL admission transaction joins the exact environment,
finalized Core receipt, recorded planner decision, explicitly linked ACTIONED
event, and separately verified business measurement. It rejects an
environment alias, an unverified result, a write-only result, mismatched
source record, and inferred receipt links. The review row records opaque IDs and
exact scope, not provider data. One receipt and one measured event can only be
admitted once; concurrent retries report duplicate without changing the state.

The joined disposable test uses the existing Core dispatch and independent
local fixture readback. A server-owned test producer stamps the explicit Core
link on the first ACTIONED append, because the real producer is still not
wired. It calls the application admission interface using the actual
persisted measured row and verifies the planner state stays byte-identical.

Not a learning publisher: no runtime callers, writes to the adaptive state,
consent inference, scheduler, activation, or data backfill. Next are the
trusted production-path source emitter, consent/lifecycle/expiry gate,
atomic scoped publication and rollback, and subsequent-decision evidence.
Nothing deployed and production learning remains disabled.
