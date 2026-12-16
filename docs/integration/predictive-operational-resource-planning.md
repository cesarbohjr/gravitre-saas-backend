# Predictive operational intelligence — development contract

The admin-only `GET /api/admin/intelligence/predictive-ops/resource-plan` consumes the existing organization and environment context (`X-Environment`). The existing `PredictiveOperationsEngine` owns the endpoint. It makes no connector calls, model inference calls, training requests, resource writes, or approval changes.

## Evidence and forecasting

- The 24-hour nominal schedule calendar includes one coalesced overdue fire per enabled schedule. It uses existing recurrence calculation; actual dispatch is not guaranteed. Schedule scan is bounded at 200 and calendar expansion at 241 occurrences per schedule; truncated, incomplete or malformed coverage never becomes a complete demand total.
- Historical slot occupancy is `completed_at - created_at` for distinct completed scheduled execute-runs in the same organization, environment and workflow, within the prior 30 days, from the latest 500 rows. At least five samples are required. It may include approval waits and older workflow versions; failed, unresolved and unobserved runs are excluded. Historical median and p90 are descriptive, not calibrated prediction bounds. No claim of verified business outcome is made.
- Active scheduled runs and configured admission capacity are organization-wide; the demand forecast is environment-specific. The prior batch's migration must be qualified for database enforcement of capacity settings. An absent aggregate resource ledger returns unavailable, not zero.
- Today’s UTC allocated resource counts come from the existing organization daily ledger. Prior seven complete calendar days must all have measured ledger rows before a typical-day or historical-p90 estimate is returned. Missing rows stay unknown, and reservations are not invoices. Review-pressure flags and evidence-backed bottleneck recommendations are advisory, not changes to limits.

## Optional governed scheduling order

`organizations.settings.enterprise.workflowScheduling.adaptiveOrdering` must be explicitly `true`. Optional `schedulePriorities` maps schedule UUIDs to integers 0–3 (default 0). One-hour age buckets take precedence over explicit priorities, so newer arrivals cannot overtake older age buckets; within one age and priority bucket, historical p90 occupancy breaks ties only when every competing item has sufficient history. Otherwise FIFO is retained. Tenant round-robin order, per-window execution receipts, existing approval and capacity admission remain authoritative. No schedule is added, dropped, retried, or rescheduled by this policy. No settings have been enabled or changed in production.

## Catalog capacity model integrity

The `capacity_forecaster` now requires a fresh consecutive organization-level daily ticket-volume series ending yesterday (UTC). Repeated identical observations count once; conflicting, missing, unscoped, nonfinite or negative values do not create training examples. These are attributed measurements, not independent proofs of source coverage or causal outcomes; the existing measurement path must actually supply the metric before this model is useful. Training requires current scope-specific consent. Validation uses rolling-origin one-day error against persistence, refusing a worse challenger. Old undated or stale artifacts are rejected and require approved retraining. The forecast reports dated demand estimates and one-day validation error, not an arbitrary confidence interval or capacity breach probability. The revised consent disclosure invalidates approval under the earlier, less specific data contract. No models were trained on customer data or deployed by this batch.

The existing predictive-operations wrapper no longer substitutes model confidence for a missing risk score. No new customer-facing UI is introduced. Production qualification, live data adequacy, multi-environment demand aggregation, and independently calibrated future forecasts remain separate work.
