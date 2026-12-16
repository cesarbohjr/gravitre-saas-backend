# Strategic intervention admission and isolated qualification candidate

Base: 18726b1efb2545a16aef7ff01ed8bce65ab5ca19, tree 4625ff8075d5abc348a060e603726e50f03270bc.

- Research-confirmed objectives reserve one stable Play intervention identity per confirmed target/Play across plan revisions, actor changes and ranking order. Reuse the canonical play_runs primary-key claim; no new claim table, migration, or write path. Exact same-revision replay remains the existing claim protocol. A competing revision/actor is held, not presented as an accepted retry. Receipt lineage verifies the stable slot against the saved confirmation; archived v1 claims without a slot retain their original identity.
- Conservatively hold prior unslotted claims of the same objective/Play, including failures or cancellations, and fail closed on ambiguous/incomplete history. The new slot prevents concurrent new-code claims; migration from an old concurrently running build is not proven. Existing approval and provider write receipts remain authoritative.
- Read-only intervention review on shared progress identifies ready primary Plays not previously claimed and flags unresolved prior Play run IDs for reconciliation. Below-pace observations support review, not an estimated lift or autonomous dispatch. Closed targets require member review; the module cannot change targets or retry/cancel existing approvals.
- Deliberately postpone confirmed-target amendment persistence and automatic recovery dispatch until migration and shared execution gates have evidence. Existing graph/write recovery services are not replaced. No new SQL migration or production flag change.

Local standalone research suite: 28 methods passed (25 retained and 3 added, including subcases); modified Python files compile and diff whitespace checks pass. Registered PostgreSQL intervention test requires actual PostgreSQL and is not runnable in this workspace.

The qualification workflow is scoped to this checkpoint branch and workflow-file change, runs one isolated Ubuntu job with the exact checked-out commit/tree, installs dependencies, then runs PostgreSQL and shared-safeguard tests inside a network-disabled namespace with only synthetic environment settings. JUnit is retained; failures, errors or skips do not qualify. No real cloud/provider database, model, credentials, deploy workflow, or production migration is used. User authorized these synthetic GitHub Actions runner minutes. Hosted result is separate and must be read from the actual run before a PASS claim.

Remaining M1 acceptance gates, full regression, UI/signed-in journeys and independent certification remain mandatory. No feature activation follows from a limited SQL/safeguard suite alone.

## Qualification attempt 1 — HOLD

Run 49819386418 on e24b644be36435ba6bfd4f799b65bc0cd5804da0 (tree 0f89969da0e38f13568dcdba544514b924b3cd98): checkout, dependency setup, network-isolated execution and artifact upload succeeded; pytest stopped at 10 failures after 77 passes. Evidence artifact 17011465611. Not a release pass.

First-failure remediation is restricted to test fidelity and qualification coverage:
- Workspace handoff fixture used 'planned', a status outside the real goals constraint (draft/active/paused/completed/cancelled); use draft and preserve the no-start/no-status-change assertions.
- Receipt race fixture permanently replaced the receipt lookup with False, even on the post-conflict verification; force only the initial miss, then require an actual SQL read and one ACTIONED row.
- Scheduled recovery fixture now provides the original durable environment seal and validates the correct readback environment.
- Restart fixture now asserts missing and substituted recovery keys fail, supplies the exact original claim key, and requires unknown rather than applied while the claim remains in progress or already settled; still requires one real settlement and one provider write.
- Remove the ten-failure cap so every selected test is attempted. Do not change product behavior, remove tests, allow skips, activate features or apply production migrations.

These fixture corrections are hypotheses until the second isolated run completes. Full migration-chain rehearsal (not only selected migration SQL), signed-in acceptance, consolidated regression and independent M1 certification remain required. Freeze further autonomy changes.

## Consolidated replay gate

Static inventory: 355 nonempty SQL files, 355 distinct valid versions; 41 added relative to main 3e489a3d709c3dd3b9482183b60c6b322bc3af8d, no historical SQL modifications in that comparison. Static validation is not SQL execution.

Register a separate migration-only mode of the existing disposable MSP qualification (pinned CLI 2.121.0 and Docker 28.5.1, explicit checkpoint ref). It reuses the historical prerequisite transactions, compares every staged SQL file byte for byte, checks the entire resulting migration ledger for missing/extra/duplicate versions, verifies prerequisite access/RLS, then exits before local auth or provider fixtures. No production credentials, remote project, or deployment. Separate job records candidate tree and inventory; bootstrap prerequisites mean this is not a proof of raw empty-schema replay or production migration history parity.

## Qualification attempt 2 — full replay PASS, shared safeguards HOLD

- Consolidated migration replay run 49823920882 on 9b6bd2ca00224323090d602f6e4a7715a5575588, tree dc804858c17a0e4e6d49fce4052a598982f8d9f1: PostgreSQL 17, source=355, installed=355, missing=0, extra=0, source_duplicates=0, ledger_duplicates=0. Final prerequisite access checks passed. This is isolated replay with declared historical prerequisites, not a production parity or M1 certification claim.
- Shared safeguard run 49823606722 on dd951dd769b3b4206948b98c028076c5679000d5: 221 passed, 3 failed, 83 subtests passed; all remaining failures in receipt finalization restart variants due to a fixture response lacking connector identity. The fixture now independently supplies source identity and explicitly proves the wrong account cannot settle an identical record, before requiring the correct source to settle the same receipt once. No production code, SQL, or approval policy changed. Re-run the full selected suite, not just the three failures.
- Prior M1 mandatory gates in m1-development-reconciliation-2026-12-16.md remain binding; synthetic tests and migration replay cannot replace registered signed-in acceptance or independent review. No new autonomy work.
