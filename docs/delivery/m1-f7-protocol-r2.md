# F7 synthetic ticket qualification · second registration

**Registered before scoring on 2026-12-22. Final evaluation NOT RUN.** Integration owns collection. The existing independent reviewer owns adjudication. This registration applies only to a future eligible M1 build on development. Retain the [original registration](m1-f7-protocol.md) and [independent result](m1-gap-ledger.md#m1-independent-review-on-dfb12c0f) on `dfb12c0f569f64659ff0af22bce1c16ef05f1577` / `8b8355b5febadaf2bfc6a6913410d0bc89674039`. All evaluation and refusal indices through 570 are spent.

## Locked chronological inputs

Keep the original generator, feature clock, history rows 0–119, 96/24 split, calibration and history digest `c8caeebee9a4377758469911df04e5ee5c0ecff99b87063a2cbe854c04b418af`. Continue consecutively from 571 without choosing a seed or inspecting outcomes. The snapshot digests cover the ordered 80 pre-decision inputs only. Labels, forecasts and scores were excluded from allocation.

| Purpose | Synthetic ticket indices and dates (UTC) | Excluded controls | Snapshot SHA-256 |
| --- | --- | --- | --- |
| Unscored transport, SQL and replay | 571–650 · 2025-07-25 to 2025-10-12 | 651–663 | `86b03db8ce4b222370f322940436298f91bca842abbef256461fa2a65dfd8c5e` |
| Single final holdout | 664–743 · 2025-10-26 to 2026-01-13 | 744–756 | `446f3095a50a49c5d652224707b05dc8afc5fae99d8c678748fd4c52786db790` |

The signed administrator POST to `/api/admin/intelligence/predictive-ops/support/tickets/{id}/warning` reads server-side inputs. Use only isolated disposable storage, synthetic identity, fixture clock and mocked model artifact transport. Check organization, workspace, environment, source reference, ticket, original deadline, observation, feature availability, consent, model version and artifact identity. Preserve the existing disagreement and refusal controls. Missing, malformed, late or foreign evidence cannot earn a warning. A new client and store must replay each original decision. Require an independent read-only SQL match of all 80 decisions and 80 distinct prediction traces with no duplicates. Archive the source pin, input and model seals, decisions, trace IDs, replay counts and JUnit reports.

## Fixed scoring and stop rules

The baseline warns once when remaining minutes are positive and at most 60. The candidate always keeps that warning. Earlier warning requires risk ≥0.65 and the shortest historical duration among the ten closest queue sizes to exceed the time left by more than ten minutes. Break distance ties chronologically. Check every decision against the original policy before scoring.

Scratch stops before any evaluation outcome or score. For the final cohort only, seal all decisions and complete replay, refusal and SQL checks before opening labels once. The independent synthetic lifecycle computes the later resolution from historical inputs and its named future-work stream, without predictor outputs. Join by original ticket and source. A resolution strictly later than the original deadline is a breach. Require both outcome classes, all 80 decisions and zero skipped tests. Compare unique-ticket misses, false alerts among on-time tickets and mean minutes of lead across all breaches with zero for misses. Require no extra misses or false alerts and at least one strict improvement in misses, false-alert rate or mean lead. Equality alone fails. Retain failure and partial evidence. No retuning, relabeling, substitution or second opening.

## Admission and independent review

Preserve the original protocol and all three old markers byte for byte. Only the first addition of `docs/delivery/m1-f7-r2-scratch.lock` or `docs/delivery/m1-f7-r2-final.lock` can select the respective mode. Each new marker contains the immediate parent commit, one ASCII space, this file’s SHA-256 and one newline. The parent must contain this protocol and all 13 pinned inputs. Never delete or re-add a marker. The scratch lane must pass with no held-out outcomes or scores. Any changed pin or failed precondition stops evaluation for review.

Reserve the final marker for the approved common build only, after the scratch result has been checked and the trigger scope is eligible. Require independent review of the parent, exact SHA/tree, input versions, frozen source and time joins, label reconstruction, trace and decision identities, exclusions, replays and score. Preserve the first verdict, including failure. No production learning, provider calls or customer data. Real-world efficacy stays deferred.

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
089c974d9b96460ec7fd02f233572f26f35628a0219639b4974f87b226d9b413  scripts/ci/qualify_registered_ticket_sla.py
1113457a736110d8db5b9cfb1df39b7009522bec3b82b381d1ec8418a1e55162  scripts/ci/synthetic_sla_cohort.py
fd7b1229b0bbd9cc66fc1f4922b9e10ab5aab909c6a4fcfaf8f124b0a313eb86  scripts/ci/qualify_synthetic_sla.py
4dc6d1e0f627cad3f483c997346186f0eff3a9afc70d87eaf68136b9c15077c3  scripts/ci/qualify_deadline_sla.py
3449fc603561eafe3f8284ba0e0387d91e0a3d24be2c7a7f48b90fc139e1b317  .github/workflows/m1-registered-ticket-sla.yml
```
