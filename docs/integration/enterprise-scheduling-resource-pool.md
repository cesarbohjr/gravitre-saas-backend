# Enterprise scheduling and autonomous resource allocation

Development integration only. The two `20261216*enterprise*` migrations require database qualification and named approval before production application. No production configuration is changed by this batch.

## Scheduling

The existing scheduler uses deterministic workflow-run identity per organization, environment, schedule, and canonical UTC fire time. Acknowledged run rows are the dispatch receipt, including pending approval. Missing/ambiguous receipts defer the window; confirmed receipts advance it with a compare-and-set against the original schedule revision. A disabled or edited schedule is not overwritten. The existing graph/receipt recovery workers, not the scheduler, own interrupted run execution. This does not guarantee automatic recovery for every incomplete run or independently verify business outcomes.

Optional organization `settings.enterprise.workflowScheduling` policy:

- `maxActiveScheduledRuns`: integer concurrent scheduled-run ceiling across environments, including pending approval, verifying and paused work. Omit to preserve existing capacity policy. Zero prevents new scheduled admissions. Manual, event and agent-job queues are not covered by this ceiling.
- `sameWindowDependencies`: mapping of downstream schedule UUID to prerequisite schedule UUID array (up to 50). Each predecessor must have a completed run for the exact same UTC window in the same organization/environment. Missing/malformed/cyclic dependencies defer; a completion is not evidence of business outcome. Cross-window dependencies are not implemented.

The database insert trigger is the admission authority after migration. Do not enable new scheduling policy before migration qualification. The worker scans due pages in stable order and interleaves tenants; this does not guarantee cluster-wide priority or weighted fairness. Existing recurring cadence coalesces missed windows after an acknowledged fire rather than replaying every missed interval.

## Resource allocation

Optional `settings.enterprise.autonomousResourcePool` object uses the same names as per-operator defaults (`maxActionsPerDay`, `maxTokensPerDay`, `maxSpendUsdPerDay`), but caps combined autonomous operator usage by UTC day. Unset properties are unlimited; zero is a strict limit. Operator defaults and overrides remain additional constraints. This is for resource reservations on the existing autonomous operator model/tool paths, not all workflow or organization spend. Actual provider spend can exceed estimates; already incurred overage is recorded rather than hidden.

The migration backfills the aggregate ledger and tracks positive increments independently of operator deletion. A configured pool routes through one service-role-only transactional RPC that locks the organization, validates operator and pool caps, and debits the existing ledger. An unknown response is never retried or bypassed. No refunds are introduced. Activate policy only after migrations and compatible workers are qualified; existing backlog and policy changes should be reviewed before activation. There is no new customer-facing configuration UI in this batch.
