# Nexus planner decision reuse

This isolated acceptance amendment tests the actual IntelligenceRouter model-selection stage and canonical ModelSelector, using real disposable PostgreSQL and synthetic verified outcome evidence. It does not change shipping routing, promote models or call providers. The full action and planner flow remains open.

The two controls have the same source, strategy, tier samples and stage. Only evidence scope differs:

- **Department-only `sales`:** the outcome is recorded, but the later `sales:objective_review` selector correctly does not consume a broader departmental signal.
- **Exact `sales:objective_review`:** the verified outcome selects the `fast` tier over `standard` and raises a predeclared synthetic holdout from 1/3 to 3/3. Neither a different tenant nor a different intent inherits that choice. After audited rollback, the selector returns to `standard`.

The test supplies the exact strategy and scope itself. It does not establish that a real approved run emits those fields. A production recommendation projection currently persists the Play result and workflow run identity in metadata; the learning aggregator keys that pathway by department. The next implementation should recover the eligible strategy and scope from an immutable, tenant-bound record of the actual decision that produced the governed action. It should not trust a free-form payload to widen scope or make a department-wide fallback. Preserve replay protection, rollback, consent, and the separate independent outcome-verification gate.

The existing locked acceptance cases remain required; the two new cases have their own exact-count, zero-skip entry.
