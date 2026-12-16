# Objective capital-allocation scenario — development contract

POST `/api/goals/objectives/portfolio/capital-allocation/scenario` (read-only
computation despite POST, authenticated organization and active workspace).
Optional page cursor and limit use the existing portfolio bounds. Example:

```json
{
  "range": "30d",
  "modelCostEnvelopeCents": 1000,
  "reserveBasisPoints": 2000,
  "maxTrials": 2,
  "options": [
    {"objectiveId": "00000000-0000-0000-0000-000000000001", "playKey": "example-a", "priority": 20, "inBaseline": true},
    {"objectiveId": "00000000-0000-0000-0000-000000000001", "playKey": "example-b", "priority": 20}
  ]
}
```

Each option means one hypothetical Play attempt with one canonical workflow
run. Priorities (1–100) are explicit preferences per objective, not financial
value, optimization of customer goals by proxy, or automated goal weighting.
One option per objective can be selected. Maximum twelve options allow exact
enumeration over at most 4096 subsets. Cost estimates round up to cents, capacity
rounds down after reserve. Optimize sum of priority times historical Wilson
lower bound in basis points, then minimize modeled cost, then stable identity.
Compare mean-recorded-cost and historical maximum-cost stress selections.
Baseline is the explicitly marked set, not the actual current resource allocation.
Opportunity-cost score is a comparison against that baseline, not dollars.

Only candidates with at least five independent, current-contract, independently
verified decisive outcomes, one terminal canonical workflow per attempt, positive
recorded model costs on every run, matching success quantities, confirmed
definition and ready Play qualify. Mixed successes/failures are accounted for
in the observed interval. Unknown costs, holds, incomparable alternatives,
conflicting targets, missing page scope, and a saved met target inhibit advice.
An incomplete baseline is unknown, not an empty allocation.

The org-wide daily reservation pool is contextual only, never a workspace
balance or an estimate of free capital. A scenario cannot certify policy
compliance, provider availability, real cost upper bounds, return, risk
probabilities, or forecast business outcome. No actions, model calls, quotas,
schedules or allocations are changed.

For governed review submit the server-provided opportunity ID and exact
`capitalScenario` via the existing admin-only strategic review route (mutually
exclusive with `economicRange` and `performanceRange`). Reconciliation repeats
the scenario against current evidence; changed or missing evidence cannot close
a review as realized value. Review receipts require the separately governed
existing review table. No new migration.

Hosted acceptance, full CI, PostgreSQL-backed checks and production deployment
are not represented by offline fixture results.
