# Nexus pre-dispatch consent and recorder restart

DEC-012 / NEXUS-LEARN-001. Isolated candidate; no writer, scheduling,
backfill, consent administration endpoint, or feature activation.

The trusted registration wraps the existing Core handoff in one transaction,
using its locked pending run and exact environment UUID. It pins the one
pre-existing, active, in-scope consent version or records an unconsented
handoff. A later grant cannot retrofit that decision. Neither state confers
approval, dispatch, or provider authority. The owner-only eligibility guard
resolves the pinned version from the settled receipt and original step;
there is no grant parameter. It rejects missing, expired, revoked, replaced
or nonmatching consent and revalidates the measured outcome; the planner is
not changed. The separate publisher, if later implemented, must fence its
mutation against the returned expiry in the same transaction.

The joined test runs the real Core and Play proof against disposable
PostgreSQL and an isolated provider fixture. An initial recorder process
commits then exits without returning the outcome ID. Two fresh processes
recover the same canonical ACTIONED ID from durable state, using only
org/environment/receipt identity, with one persisted event and receipt link.
ACTIONED is not independently measured business success; the separate
verified result and admission retain the existing proof. This does not
attach the dark recorder to the live scheduler or prove coexistence with a
second projection writer. Keep a single canonical production emission path
and verify durable safe delivery, measurement deduplication, atomic
publication/retraction and later decision quality before activation.
