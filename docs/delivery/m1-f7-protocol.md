# F7 registered ticket warnings for the M1 candidate

Integration · NEXUS-LEARN-001 F7 · synthetic engineering only. [Acceptance](M1_ACCEPTANCE_CHECKLIST.md#mandatory-m1-task-pre-breach-sla-decision-verification) and [prior registered protocol](m1-registered-ticket-sla.md). The v1 failure, v2 disposable result and [previous registered run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50765168498) stand. All evaluation and control rows through 384 are spent. Never reuse them for scoring.

## Frozen before evaluation

Use the original generator unchanged. Historical rows 0–119, chronological 96/24 split, calibration and history digest `c8caeebee9a4377758469911df04e5ee5c0ecff99b87063a2cbe854c04b418af` are fixed. The next ranges are consecutive, chosen by index without a seed or outcome search. Digests below cover only the ordered snapshot vector using the generator's canonical encoding. No outcome function was used to compute them.

| Use | Tickets | Excluded controls | Snapshot SHA-256 |
| --- | --- | --- | --- |
| Scratch transport and replay only | 385–464 | 465–477 | `8b761ee3374b746391e688bc8056293d2844f27848136973373adf8ae02175f0` |
| Reserved single chronological evaluation, 2025-04-23 through 2025-07-11 UTC | 478–557 | 558–570 | `9198f570c61c4a78e5f099cb4f3267ce257d3e742af2e44d924c20ca27011969` |

The signed administrator POST to `/api/admin/intelligence/predictive-ops/support/tickets/{id}/warning` reads server-side inputs. Use only isolated disposable storage, synthetic identity, fixture clock and mocked model artifact transport. Check organization, workspace, environment, source reference, ticket, original deadline, observation, feature availability, consent, model version and artifact identity. Preserve the existing disagreement and refusal controls. Missing, malformed, late or foreign evidence cannot earn a warning. A new client and store must replay each original decision. Require an independent read-only SQL match of all 80 decisions and 80 distinct prediction traces with no duplicates. Archive the source pin, input and model seals, decisions, trace IDs, replay counts and JUnit reports.

## Fixed scoring and stop rules

The baseline warns once when remaining minutes are positive and at most 60. The candidate always keeps that warning. Earlier warning requires risk ≥0.65 and the shortest historical duration among the ten closest queue sizes to exceed the time left by more than ten minutes. Break distance ties chronologically. Check every decision against the original policy before scoring.

Scratch stops before any evaluation outcome or score. For the final cohort only, seal all decisions and complete replay, refusal and SQL checks before opening labels once. The independent synthetic lifecycle computes the later resolution from historical inputs and its named future-work stream, without predictor outputs. Join by original ticket and source. A resolution strictly later than the original deadline is a breach. Require both outcome classes, all 80 decisions and zero skipped tests. Compare unique-ticket misses, false alerts among on-time tickets and mean minutes of lead across all breaches with zero for misses. Require no extra misses or false alerts and at least one strict improvement in misses, false-alert rate or mean lead. Equality alone fails. Retain failure and partial evidence. No retuning, relabeling, substitution or second opening.

## Run control

Only the initial addition of one marker bound to the immediate parent and this manifest can select a mode on development. The [original scratch run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50939141471) and its `docs/delivery/m1-f7-scratch.lock` stay immutable. [CH-23](https://github.com/cesarbohjr/gravitre-saas-backend/commit/925e6f04cac78e8c0fa9148e3cac7dbd9af23efe) moved one ensemble import in the pinned predictor. Recheck only the existing unlabeled scratch partition under `docs/delivery/m1-f7-scratch-ch23.lock`. The final trigger requires this reconciled scratch digest. The original cohort ranges, controls, generator, training, policy and scoring are unchanged. The reserved marker must be absent until the approved, reviewed integrated candidate is assembled. On that parent only, include the resulting file with the same exact candidate commit as the required qualification triggers. From the repository root with the verified parent checked out, prepare it once with

```bash
test ! -e docs/delivery/m1-f7-final.lock && printf '%s %s\n' "$(git rev-parse HEAD)" "$(sha256sum docs/delivery/m1-f7-protocol.md | cut -d' ' -f1)" > docs/delivery/m1-f7-final.lock
```

Never remove and re-add a marker. If any frozen input changes, stop before evaluation for reconciliation. Require independent review of the exact SHA/tree, input and source hashes, label reconstruction, traces, controls and score. No production activation, externally delivered warnings or real-world effectiveness evidence. Real-ticket evaluation remains deferred.

## Pinned files

```text
24246711a6752eda326c28a1c5ad7c0843f9d96c0c46ab53d5c6be3eee3e864c  backend/app/routers/admin_intelligence.py
c5177cdf48e419f5e88b39faf3e705d13b4840d1aa8c8c25b2058f3c50acaec9  backend/app/services/ticket_sla_warning.py
9c7d139c7704e4c6bdf505b5ca650251a137d116d5e2fb53e2f91b7f644cda50  backend/app/services/predictive_operations_engine.py
1fdb378583b4d1b4e4a03001aed7221db67fa7dc1f0afc9764c1ccffeb0136e7  backend/app/ml/predictive_ops_models.py
52d86aa0dca82dfdc527ce0627dc195c9a9c4fc169b85cde74d7ab3f8c5eeebb  backend/app/ml/model_catalog.py
12a2e153f07ab31c24ac9b6d2e4282f5822a3230e9c6640cdea04e6324f28003  backend/app/ml/bound_risk_training.py
332429f1689bddd665d08d96648c3e33baa7571cbf064e25e93ed48dca331b47  backend/app/ml/training_consent.py
8370e4fe534cf24000ca983579d1c49e198d5d0f592eaff47d80bbe8ba6510b2  backend/tests/db/test_workflow_forecasts_signed_pg.py
13d0fae65b4865fee00f09b2b56adf14fd348d5770bba2a5c192ce7e31d0fc90  scripts/ci/qualify_registered_ticket_sla.py
1113457a736110d8db5b9cfb1df39b7009522bec3b82b381d1ec8418a1e55162  scripts/ci/synthetic_sla_cohort.py
fd7b1229b0bbd9cc66fc1f4922b9e10ab5aab909c6a4fcfaf8f124b0a313eb86  scripts/ci/qualify_synthetic_sla.py
4dc6d1e0f627cad3f483c997346186f0eff3a9afc70d87eaf68136b9c15077c3  scripts/ci/qualify_deadline_sla.py
a5d3a11b7878d07d41c4220556bc32306edaf95dd69f9c5eabbd635732244071  .github/workflows/m1-registered-ticket-sla.yml
```
