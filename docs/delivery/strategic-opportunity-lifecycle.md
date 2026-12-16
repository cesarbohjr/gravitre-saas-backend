# Strategic opportunity lifecycle (development contract)

The canonical strategic intelligence portfolio is the source of candidates.
An opportunity ID identifies the exact revision and evidence snapshot; a family
ID groups the same kind of opportunity and objective set as evidence changes.

## API

All calls use authenticated organization and active workspace context.

- `GET /api/goals/objectives/portfolio/intelligence`: recent verified observations
  and advisory opportunity IDs. No storage migration is necessary for this read.
- `POST /api/goals/objectives/portfolio/reviews`: owner/admin only, request
  `opportunityId`, `decision` (prioritize_for_review, defer, dismiss), and the
  original page's optional after/limit. Recomputes the candidate server-side.
  No evidence, scope, execution parameters or approval can be supplied by a caller.
  One immutable review per exact opportunity; identical actor/decision retries
  read the existing receipt, competing reviews receive a conflict. The decision
  is about the historical snapshot, not approval of a current revision.
- `GET /api/goals/objectives/portfolio/reviews`: bounded historical receipt list.
- `GET /api/goals/objectives/portfolio/reviews/{review_id}`: recomputes the original
  bounded portfolio page. An exact match remains current; a changed family
  needs review; a comparable fresh measured target can be observed met.
  A missing candidate is not proof of completion.

No review changes a goal, plan, schedule, connector, policy or execution gate.
The normal Objective/Play runtime and verified learning paths remain authoritative.
All value comparisons are workspace-level observations, not causal or attributed
returns, and are never summed across objectives. Fresh measurements after the
reviewed assessment, identical target and actual aggregation fingerprints, and
finite compatible units are required. Overlapping rolling windows are explicitly
identified. Currency targets without a declared currency and audience-specific
objectives are not comparable. The existing adaptive ranking qualification flag
is unchanged.

## Migration and verification

`20261216040000_strategic_opportunity_reviews.sql` introduces service-role-only
insert/select storage, active workspace insert fence and immutable unique review
slots. No production migration is authorized by this batch. If storage is
unavailable the review API must return an error, not a fabricated receipt.
PostgreSQL tests cover tenant isolation, service-role privileges and competing
reviews. The review history is scoped to the original workspace identity;
org/workspace deletion cascades the associated history.

Offline fixtures cover the canonical ledger-to-assessment-to-review-to-new
measurement path. Hosted authenticated route/UI acceptance and migration
execution require consolidated qualification before production use. No
production release or deployment is asserted by this documentation.
