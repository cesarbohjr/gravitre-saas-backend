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

## Voice work on historical PR #610 not on development (Voice owner)

Found by the 2026-12-18 review of PR #610 head `a2fd2540276f4e6b71d046ebcaa9d2084913498f` against development. Each is a product behaviour that the PR has and development lacks. None is applied; each needs the Voice owner's decision, and the prompt change needs a behavioural evaluation first. Paths are under `backend/app/`.

| ID | Item | What the PR does | Status |
|---|---|---|---|
| CH-40 | Provider-turn identity for speculative adoption (`services/pipecat_voice/flux_stt.py`, `speculative_generation.py`, `speculative_prefetch.py`, `cognitive_llm.py`, `pipeline.py`) | Stamps frames with the provider turn and adopts a speculative run only when that provider turn was committed; turns off interim cache warming in live sessions. Interacts with the speculation tuning already on development | OWNER DECISION |
| CH-41 | Hard-final stabilisation (`final_turn_stability.py`) | New processor behind `VOICE_FINAL_STABILITY_V2` (default off) with 400 ms and 1200 ms windows and 12 tests; adds config fields | OWNER DECISION |
| CH-42 | Transcript relay de-duplication | Suppresses an exact retransmission (same user, timestamp and text) of a provider final in the client caption mirror; development mirrors it twice | OWNER DECISION |
| CH-43 | Speech-model allowlist (`tts_factory.py`) | Refuses an unknown live speech model; on development anything not starting with `eleven_v3` goes to the streaming adapter. Confirm every configured model is on the list before adopting | OWNER DECISION |
| CH-44 | Voice identity and catalogue (`resolve_effective_voice`, `exact_voice_id`, `VOICE_3_APPROVED_VOICE_IDS`, `selected_key`, cache keyed by exact voice id) | Absent on development, while the web client already references `exact_voice_id` in two files | OWNER DECISION (Voice and product) |
| CH-45 | Playback telemetry filtering (`voice_turn_trace.py`) | Ignores boolean or out-of-range playback telemetry instead of recording a receipt with a null delta | OWNER DECISION |
| CH-46 | Model settings (`cognitive_llm.py`) | Initialises the Pipecat model settings explicitly; development leaves them unset. Depends on the pinned Pipecat version | OWNER DECISION |
| CH-47 | Spoken registers prompt | Adds Professional, Casual, Social and Expressive register rules to `spoken_prompt_v2_section` | OWNER DECISION; needs a behavioural evaluation |
| CH-48 | Few-shot library (`runtime_fewshots.json`) | Grows by about 4,100 lines and raises the test minimums. The file was not reviewed | OWNER DECISION; needs a behavioural evaluation |

Related items from the same review, also not applied:

| ID | Item | Note | Status |
|---|---|---|---|
| CH-49 | Cached speech before authorisation on `POST /session/turn` (`routers/voice.py`) | The PR removes the pre-authorisation audio and the startup speech warm-up. On development the cached draft is retired (empty), so nothing is spoken there today; the code path remains | OWNER DECISION |
| CH-50 | `test_cancelled_voice_approval_replay_cannot_claim_execution_or_completion` fails on development | A spoken "yes" on an `awaiting_confirm` email is invoke-allowed; which PR change makes the test pass was not established | OPEN |
| CH-51 | Objectives as operator tasks (`operator_task_intent.py`) | The PR treats any objective-shaped text as an operator task; development does not. Spoken routing already reaches the agent path, so low urgency | OWNER DECISION (Core) |
| CH-52 | Not reviewed in PR #610 | 69 end-to-end harness files and 27 workflow bodies were bucketed by name only; web changes were checked by symbol presence, no web tests run. Workflows, one Playwright config, migration `20261127010000_voice3_preference_journal.sql` and six live-provider scripts were listed, not added | OPEN |
