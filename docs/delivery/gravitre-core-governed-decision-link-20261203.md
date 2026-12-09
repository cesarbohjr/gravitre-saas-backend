# Core-owned governed decision lineage candidate

Master Plan: DEC-012 and NEXUS-LEARN-001. Extends the isolated Core-record proof
at `16ce548d58a3b133cb0c85292412db7a04c2193d`, not the shared preview.

Core accepts a server-owned decision before reservation, stores the exact
tenant/environment, immutable workflow version, run hash, step row and
canonical write key, and seals the ledger receipt ID and claim generation in
the DEC-012 dispatch transaction. Reservation, approval, dispatch and
independent verification remain separate authorities. No link is inferred
from a run alone, event metadata, payload, or time. The SQL reader returns
only an exact scoped link on a completed receipt of the same generation and
an unchanged completed run/step. The browser and unprivileged roles get no
table or RPC access. Scoped service-role RPCs are the only application
interface; service role does not have direct table write privileges.

Verification drives the existing Agent → Play → durable write with disposable
PostgreSQL and an independent local provider fixture. It registers a known
original decision before the real claim, exercises the Core dispatch seal,
and reads it through the application repository. Cross-tenant,
cross-environment, case/whitespace differences, other consumer, policy,
segment, key, receipt, generation and restaging with changes are denied.

Limits: The kickoff decision is still supplied by the test rather than by a
shipping planner-to-Core handoff. The actual planner is exercised downstream
with an isolated learning store; its shipping learning-state reader is not
wired to this link or certified environment-scoped. No automatic registration,
backfill, learning eligibility grant, activation, merge, or production
migration. Production learning stays off. Before wider integration, review
retention and plan lineage, connect a trusted decision producer, prove the
shipping learning-state reader and writes use the same scope, and demonstrate
later decision improvements from independent evidence. No live acceptance or
milestone closure is conveyed by this candidate.
