# Objective performance intelligence — development contract

The performance read joins existing durable Core and Nexus evidence. It creates
no new execution path or learning writer and requires no new migration.

## Read API and interpretation

`GET /api/goals/objectives/portfolio/performance?range=30d&limit=20`
uses authenticated organization membership and active workspace identity.
Ranges: 7d/30d/90d; the cursor is the existing objective portfolio cursor.
The response is bounded to that page, not a whole-enterprise report.
A complete 5,000-row ledger window and at most 250 committed receipt reads are
admitted; exceeding a bound returns unavailable rather than a partial total.
Parent ACTIONED rows predating the window are read by exact identity.

Evidence must join the original source verification to its ACTIONED event, a
completed committed write receipt (same generation and approved source),
an approved workflow run, the deterministic Play claim and its exact saved
Objective plan. Independent distinct approval records must predate the write.
An unsupported, copied, conflicting or malformed result earns no receipt-backed
credit. Counted successes and decisive losses stay separate; assisted successes
do not count, transport duplicates cannot add credit, and conflicting claims
are withheld. Row and receipt references are bounded in the response; raw
provider arguments and source records are not returned.

Per-revision and per-department metric groups and portfolio-page groups report
receipt-backed observed successful deltas for additive metrics, or mean
successful measured result for averages. Derived ratios are not summed.
Currencies are kept separate; no cross-metric total, cost, ROI, or causal
effect is inferred. A verified failure is not fabricated as numeric zero.
If some evidence fails provenance validation, totals refer only to the
verified subset and no comparative intervention advice is emitted.

## Strategic interventions

Future plan revisions seal a fingerprint of the confirmed target contract,
metric and verification recipe. Legacy plans can contribute to historical
value reporting when their original claim and receipt are verified, but not
to intervention comparison without the frozen contract identity.
Organization-specific metric overrides, held inputs, audience constraints,
currency targets and incompatible definitions prohibit comparisons.

Compare only primary Plays marked ready in the current saved revision (not a live readiness assertion), for the same objective, metric,
unit and frozen contract, each with at least five distinct source observations.
Repeated source records are not treated as independent trials. A review
candidate requires non-overlapping descriptive Wilson intervals for observed
success proportions; these are not forecasts or causal confidence claims.
Existing planner qualification flags and all execution approvals are unchanged.

Intervention candidates expose the same immutable opportunity identity contract
as the prior strategic intelligence read. An owner/admin can submit the existing
review endpoint with the opportunity ID, `performanceRange`, original cursor
and limit, and decision. The server recomputes it before saving; the existing
review receipt storage (prior unapplied migration) and reconciliation logic
remain authoritative. New evidence or revision requires a fresh review.
Review never triggers execution or changes a plan.

## Verification boundary

Local fixture tests use stored canonical-source verification rows, real
receipt readback, deterministic Play claims and the existing review path.
Production deployment, authenticated hosted acceptance and independent
database tests for the prior unapplied migrations are deferred.
