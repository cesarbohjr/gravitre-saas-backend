# Nexus trusted outcome and consent boundary

DEC-012 / NEXUS-LEARN-001, isolated and inactive. The recorder accepts only
server-resolved org, environment UUID/name and Core receipt ID. It derives
eligible source candidates using existing Outcome Pack recipes. A transaction
revalidates the settled receipt, sealed decision, exact active environment
and independent observation before inserting one canonical Play ACTIONED row.
Receipt-level deduplication and the ACTIONED linkage are atomic. ACTIONED is
not business evidence. The existing source-verified Play writer remains the
only producer of the separate measured result in the joined proof.

Before any future publisher mutation, use the private eligibility guard in
the same transaction, hold its row locks, and fence the mutation itself with
the returned expiry against the database clock. It requires an admitted,
current and unambiguous trusted result and exact-scope explicit consent valid
at dispatch, measurement and application; missing, revoked, retrospective,
expired or ambiguous consent does not authorize learning. It grants no
execution authority. No consent grants are inferred, seeded, or accepted
from a frontend, worker payload or legacy settings. A trusted administration
path must author non-backdated, non-overlapping grants; pin the exact version
in the original decision handoff before integrating a publisher. Include
revocation, expiry-at-mutation, outcome retraction and rolled-back replay in
that transaction proof.

The joined disposable Postgres test uses the real recorder rather than
injecting metadata at append time. It validates concurrent replay, isolation,
independent measurement, and consent negatives with unchanged planner state.
There is no automatic caller, publisher, reads of newly learned state, or
live deployment. Before worker attachment, use a single canonical Play
emission path for these steps instead of running two projection paths;
prove delivery/restart and no double business counting with the existing
measurement recipe path.
