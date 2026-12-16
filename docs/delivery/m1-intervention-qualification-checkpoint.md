# Strategic intervention admission and isolated qualification candidate

Base: 18726b1efb2545a16aef7ff01ed8bce65ab5ca19, tree 4625ff8075d5abc348a060e603726e50f03270bc.

- Research-confirmed objectives reserve one stable Play intervention identity per confirmed target/Play across plan revisions, actor changes and ranking order. Reuse the canonical play_runs primary-key claim; no new claim table, migration, or write path. Exact same-revision replay remains the existing claim protocol. A competing revision/actor is held, not presented as an accepted retry. Receipt lineage verifies the stable slot against the saved confirmation; archived v1 claims without a slot retain their original identity.
- Conservatively hold prior unslotted claims of the same objective/Play, including failures or cancellations, and fail closed on ambiguous/incomplete history. The new slot prevents concurrent new-code claims; migration from an old concurrently running build is not proven. Existing approval and provider write receipts remain authoritative.
- Read-only intervention review on shared progress identifies ready primary Plays not previously claimed and flags unresolved prior Play run IDs for reconciliation. Below-pace observations support review, not an estimated lift or autonomous dispatch. Closed targets require member review; the module cannot change targets or retry/cancel existing approvals.
- Deliberately postpone confirmed-target amendment persistence and automatic recovery dispatch until migration and shared execution gates have evidence. Existing graph/write recovery services are not replaced. No new SQL migration or production flag change.

Local standalone research suite: 28 methods passed (25 retained and 3 added, including subcases); modified Python files compile and diff whitespace checks pass. Registered PostgreSQL intervention test requires actual PostgreSQL and is not runnable in this workspace.

The qualification workflow is scoped to this checkpoint branch and workflow-file change, runs one isolated Ubuntu job with the exact checked-out commit/tree, installs dependencies, then runs PostgreSQL and shared-safeguard tests inside a network-disabled namespace with only synthetic environment settings. JUnit is retained; failures, errors or skips do not qualify. No real cloud/provider database, model, credentials, deploy workflow, or production migration is used. User authorized these synthetic GitHub Actions runner minutes. Hosted result is separate and must be read from the actual run before a PASS claim.

Remaining M1 acceptance gates, full regression, UI/signed-in journeys and independent certification remain mandatory. No feature activation follows from a limited SQL/safeguard suite alone.
