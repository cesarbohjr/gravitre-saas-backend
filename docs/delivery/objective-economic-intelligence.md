# Objective economic intelligence — development contract

GET `/api/goals/objectives/portfolio/economics?range=30d` (7d/30d/90d,
same page/cursor and authenticated org/workspace as portfolio performance).
Use the canonical Objective Play claim, saved plan and bound workflow runs.
The cohort is Play reservation start time, not just successful outcomes.
Failed, pending and unverified executions with proven links incur recorded
model estimates; missing/malformed charges and broken links are unknown.
Reverse linkage detects a child omitted from the Play's recorded run list.
The API separates observed receipt-backed quantities by metric/unit/currency.
It does not claim billed or total execution expense, causal value or profit.

Cost per verified success is withheld without complete linked model rows,
terminal workflow states, one independent current-contract primary decision
per run and a clean verification cohort. Recorded coverage is not proof that
all usage was metered. Historical investment review requires at least five
distinct all-success runs per ready Play, equal observed outcome quantities,
strictly disjoint positive model cost ranges, no overridden metric, confirmed
inputs and no audience or currency mismatch. This is descriptive, not a
prediction or resource allocation instruction.

Submit a returned strategy ID through the existing admin-only strategic
review endpoint with `economicRange` (mutually exclusive with
`performanceRange`). Reviews preserve the exact evidence snapshot and
reconcile against fresh observations. They cannot execute a workflow, change
budget policy, allocate funds, or automatically close an opportunity.

No new migration. The review endpoint requires the separately governed
strategic opportunity review table; missing storage must fail closed.
Production/hosted acceptance and full CI are NOT RUN in offline integration.
