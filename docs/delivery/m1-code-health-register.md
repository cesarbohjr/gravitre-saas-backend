# M1 code-health register

Required by the Master Plan code-health gate (`GRAVITRE_MASTER_PLAN.md` lines 52–54). Opened 2026-12-18 by Claude Nexus from the Gate 4 assessment on `development` `0983acf2d` and later commits. **The gate is NOT MET.** An entry is closed only with call-path proof, a test, and the owner's sign-off where code is removed. Nothing here is certified.

Status values: OPEN, FIXED (test on `development`), HELD (kept explicit by owner decision), OWNER DECISION, REMOVED.

## Defects found by static check

| ID | Path | Class | Call-path proof | Status | Evidence |
|---|---|---|---|---|---|
| CH-01 | `backend/app/routers/metrics.py` `runs` | Local shadows the `status` module; request with no organization crashed | Registered route | FIXED | `tests/routers/test_metrics_runs_org_required.py` |
| CH-02 | `backend/app/connectors/google_analytics_oauth.py` second sign-in completion | Undefined helper; duplicate of the registered shared completion | No caller in `app/` | REMOVED (founder decision 2026-12-18) | `tests/connectors/test_google_analytics_oauth.py` drives the registered path |
| CH-03 | `backend/app/operators/generative_agent_coordinator.py` | Undefined `org_id` before a model call | Reached from `ml_upgrade_service.upgrade_generative_review_gate` | FIXED and HELD: model call only when `generative_review_draft_model_enabled` is true (default false) | `tests/services/test_generative_review_draft_switch.py` |
| CH-04 | `backend/app/routers/connectors.py` connector update, PHI flag | `client` read before assignment; would have let a non-admin set the flag | Registered route | FIXED: refused with 409; admin compliance route is the one authority | `tests/routers/test_connector_update_phi_flag_refused.py` |
| CH-05 | `backend/app/services/hipaa_service.set_connector_phi_capable` | Removing a PHI tag removes the connector's block | Admin route | HELD: refused unless `phi_connector_untag_allowed` is true (default false) | `tests/routers/test_connector_phi_untag_hold.py` |
| CH-06 | `backend/scripts/retention_purge.py`; `scripts/smoke-auth-expired-clarify-chip.py:49`; `scripts/smoke-routing-trace-d-force.py:192` | Syntax errors; the scripts cannot run | Not traced | OPEN | Scope-aware lint run, 2026-12-18 |
| CH-07 | `services/analytics_traffic_overview_service.py`, `services/unified_turn_pending_live.py`, `services/connector_parameter_inference.py` | Names used only in annotations and never imported | Annotation-only under postponed annotations | OPEN, low | `tests/lint/test_no_undefined_names.py` lists the one it can see |

## Duplicate authority and code with no caller

| ID | Item | Proof so far | Status |
|---|---|---|---|
| CH-10 | Planners beside the canonical objective composer: `cognitive_planner.py`, `capability_router.py`, `reasoning_planner_service.py` | Listed in `m1-spine-compliance-audit.md` (traced at `44cff6193`, not redone) | OWNER DECISION: critical or not; retire or keep with a named owner and sunset |
| CH-11 | `compare_options`, `queue_training_if_threshold_met`, `plan_prospect_research` | No caller found (NEXUS-LEARN-001 phase A/B) | OWNER DECISION |
| CH-12 | `intelligence_router.py:479` reads `catalog_model_inputs`, which nothing sets | Source read | OPEN |
| CH-13 | `LEARNING_LAYER_REGISTRY` has no reader in `app/` | Source read | OPEN |
| CH-14 | Connector PHI tagging is automatic only for type `fhir` and the healthcare vertical service | Source read | OWNER DECISION (compliance) |

## Missing gate instruments

| ID | Item | Status |
|---|---|---|
| CH-20 | No backend linter or type checker is pinned or run in any workflow. A scope-aware lint run on 2026-12-18 reported 724 findings in `app` (16 hard errors before the fixes above) | OPEN |
| CH-21 | No paired baselines for cold start, latency percentiles, CPU or memory, query and model-call counts | OPEN |
| CH-22 | Compatibility paths have no named owner or sunset criteria | OPEN |
| CH-23 | No guard for heavyweight initialization or for retired imports | OPEN |
| CH-24 | Order-dependent tests: `tests/services/pipecat_voice/test_speculative_bounds_and_revisions.py` (two cases in one parallel grouping) and `tests/e2e/test_stt_liveness_harness.py::test_unusable_tts_with_heard_history_never_stores_the_unspoken_reply` (two local parallel runs and hosted regression run 50343755043 on `5c7d7194d`; passes alone) | OPEN, Voice owner |

## Learning-path gaps (Decision Genome)

Opened as `test_recorded_gap_*` tests; closed by founder decision 2026-12-18. No `test_recorded_gap_*` test remains for these entries. Test paths are under `backend/`.

| ID | Gap | Status | Evidence |
|---|---|---|---|
| CH-30 | The catalog trainer read outcome rows with no verified-receipt filter (consent-gated only) | FIXED: `advanced_training._measured_revenue` admits a row only when its run and record hold a VERIFIED, receipt-bound decision whose receipt is still committed; nothing trains when that cannot be established. Covers `agentic_planning` and `world_model` | `tests/ml/test_catalog_trainer_verified_outcomes_only.py` |
| CH-31 | One receipt can produce failure votes on some metrics and a later success vote on another | PINNED RULE (founder decision 2026-12-18), no application change: each metric is measured and decided separately; within any one cohort a plan reads there is exactly one vote per receipt | `tests/services/test_nexus_dg_learning_adversarial_matrix.py::test_a_pinned_rule_each_metric_of_one_receipt_is_measured_and_decided_separately`; `docs/delivery/nexus-dg-001-evaluation-custody.md` §2 |
| CH-32 | A learning vote delivered late was dated at measurement time, so replaying an earlier decision instant could return a different plan from the one made | FIXED: the vote records `metadata.delivered_at`; the ranker admits it only to decisions at or after that instant. Measurement time stays in `created_at`. Votes stored before the field existed fall back to `created_at` | `tests/services/test_nexus_dg_learning_adversarial_matrix.py::test_b_late_delivered_vote_is_not_backdated_into_earlier_decision_replays`, `::test_b_votes_stored_before_the_delivery_instant_existed_are_still_bounded_by_created_at` |
| CH-33 | No erasure path existed for Play-learning inputs, and reconciliation re-created a vote removed at storage level | FIXED: `verified_play_learning.erase_play_learning_inputs` (function only, not wired to any route or schedule) removes an organization's, or one receipt's, delivered learning rows and leaves a marker that delivery and reconciliation respect | `tests/services/test_nexus_dg_learning_adversarial_matrix.py` (`test_d_*`); `tests/db/test_nexus_dg_play_learning_erasure_pg.py` |
