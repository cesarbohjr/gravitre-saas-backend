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
| CH-06 | `backend/scripts/retention_purge.py`; `scripts/smoke-auth-expired-clarify-chip.py:49`; `scripts/smoke-routing-trace-d-force.py:192` | Syntax errors; the scripts cannot run | Not traced | OPEN (not repaired: one is a retention purge and two call deployed services, so making them runnable is the owner's call). GUARDED 2026-12-18: `backend/tests/lint/test_python_sources_compile.py` fails on any new unparseable file under `backend/app`, `backend/scripts` or `scripts`, and on a listed file that is fixed but left in the list | Scope-aware lint run, 2026-12-18 |
| CH-07 | Analytics, unified pending replies and connector inference | All seven previously failing annotations now resolve via typing.get_type_hints. | Offline introspection and app-wide undefined-name ratchet | FIXED | Ratchet has zero exceptions. |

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
| CH-24 | Order-dependent tests: `tests/services/pipecat_voice/test_speculative_bounds_and_revisions.py` (two cases in one parallel grouping) and `tests/e2e/test_stt_liveness_harness.py::test_unusable_tts_with_heard_history_never_stores_the_unspoken_reply` (two local parallel runs and hosted regression run 50343755043 on `5c7d7194d`; passes alone) | PARTIAL (Voice, 2026-12-18). Speculative-revisions module: FIXED. Cause: the two wiring tests built the real system prompt and only saw "no prompt" because the build failed without a database; in a process where an earlier test left a client behind it succeeded and the prompt version differed. The helper now pins the prompt input. Reproduced in the 69-file register grouping (2 failed), and directly: with a succeeding prompt builder 2 failed before, 3 passed after. STT liveness case: NOT REPRODUCED in 12 loaded local runs (up to 7x CPU oversubscription); cause not established. Its failure-path time limits were raised (they end early when healthy); stays OPEN until hosted runs show it stable |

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
| CH-40 | Provider-turn identity for speculative adoption (`services/pipecat_voice/flux_stt.py`, `speculative_generation.py`, `speculative_prefetch.py`, `cognitive_llm.py`, `pipeline.py`) | Stamps frames with the provider turn and adopts a speculative run only when that provider turn was committed; turns off interim cache warming in live sessions. Interacts with the speculation tuning already on development | DECIDED, NOT ADOPTED (Voice owner, 2026-12-18). Development already drops provider replays at the source and adopts by text plus revision versions; no failure is observed, and turning off interim cache warming would cost latency. Reopen on an observed wrong adoption |
| CH-41 | Hard-final stabilisation (`final_turn_stability.py`) | New processor behind `VOICE_FINAL_STABILITY_V2` (default off) with 400 ms and 1200 ms windows and 12 tests; adds config fields | DECIDED, NOT ADOPTED (Voice owner, 2026-12-18). It would add a second hold next to the confirmation hold and the turn-stop strategy (Voice ledger, VS04 trace); the pause, correction and duplicate-final browser controls pass without it |
| CH-42 | Transcript relay de-duplication | Suppresses an exact retransmission (same user, timestamp and text) of a provider final in the client caption mirror; development mirrors it twice | ADOPTED, TESTED, INTEGRATED (Voice owner, 2026-12-18). Exact retransmission (same user, timestamp, text) is mirrored once; the frame itself still passes. Historical test ported; fails without the change |
| CH-43 | Speech-model allowlist (`tts_factory.py`) | Refuses an unknown live speech model; on development anything not starting with `eleven_v3` goes to the streaming adapter. Confirm every configured model is on the list before adopting | DECIDED, NOT ADOPTED YET (Voice owner, 2026-12-18). Refusing an unknown model would end Talk for any hosted override this lane cannot see; the only model in source defaults is `eleven_flash_v2_5`. Adopt after V0 reads the hosted configuration |
| CH-44 | Voice identity and catalogue (`resolve_effective_voice`, `exact_voice_id`, `VOICE_3_APPROVED_VOICE_IDS`, `selected_key`, cache keyed by exact voice id) | Absent on development, while the web client already references `exact_voice_id` in two files | OWNER DECISION (product): which voices are approved is not an engineering choice. Unchanged. The web client's `exact_voice_id` references have no backend counterpart |
| CH-45 | Playback telemetry filtering (`voice_turn_trace.py`) | Ignores boolean or out-of-range playback telemetry instead of recording a receipt with a null delta | ADOPTED, TESTED, INTEGRATED (Voice owner, 2026-12-18). Boolean, non-numeric, negative, out-of-range, NaN and infinite reports are ignored and leave the slot open for a valid report or the grace timeout. The development test asserted the old behaviour and was replaced by the historical one |
| CH-46 | Model settings (`cognitive_llm.py`) | Initialises the Pipecat model settings explicitly; development leaves them unset. Depends on the pinned Pipecat version | DECIDED, NOT ADOPTED (Voice owner, 2026-12-18). No failure on the pinned Pipecat version (Voice suite passes with settings unset); revisit at the next Pipecat upgrade |
| CH-47 | Spoken registers prompt | Adds Professional, Casual, Social and Expressive register rules to `spoken_prompt_v2_section` | DEFERRED (Voice owner, 2026-12-18): not adopted without a behavioural evaluation, which needs model calls that are not authorised |
| CH-48 | Few-shot library (`runtime_fewshots.json`) | Grows by about 4,100 lines and raises the test minimums. The file was not reviewed | DEFERRED (Voice owner, 2026-12-18): unreviewed 4,100-line prompt data; not adopted without review and a behavioural evaluation, which needs model calls that are not authorised |

Related items from the same review, also not applied:

| ID | Item | Note | Status |
|---|---|---|---|
| CH-49 | Cached speech before authorisation on `POST /session/turn` (`routers/voice.py`) | The PR removes the pre-authorisation audio and the startup speech warm-up. On development the cached draft is retired (empty), so nothing is spoken there today; the code path remains | OWNER DECISION |
| CH-50 | `test_cancelled_voice_approval_replay_cannot_claim_execution_or_completion` fails on development | A spoken "yes" on an `awaiting_confirm` email is invoke-allowed; which PR change makes the test pass was not established. Resolved 2026-12-18: the spoken-approval classifier is identical in PR #610 and on development, so the PR test fails in both. Its first assertion denied a "yes" on an action still awaiting confirmation, which is the approval path itself and is asserted allowed by existing development tests. Ported with that line corrected; the replay-after-cancellation assertions pass unchanged | RESOLVED (test defect), TESTED, INTEGRATED |
| CH-51 | Objectives as operator tasks (`operator_task_intent.py`) | The PR treats any objective-shaped text as an operator task; development does not. Spoken routing already reaches the agent path, so low urgency | OWNER DECISION (Core) |
| CH-52 | Not reviewed in PR #610 | 69 end-to-end harness files and 27 workflow bodies were bucketed by name only; web changes were checked by symbol presence, no web tests run. Workflows, one Playwright config, migration `20261127010000_voice3_preference_journal.sql` and six live-provider scripts were listed, not added. Reviewed 2026-12-19 (Nexus): 74 of the 76 absent end-to-end files belong to retired experiment lanes (no development consumer; development keeps only the reduced synthetic native lane, `c8cb6c565`), one is superseded, one offline gate test is ported; the 4 differing harness files and the web files are superseded on development; same-named tests gained PR assertions in 5 files; the 30 workflows were read and their requirements listed in the consolidation ledger. Remaining items are CH-73 to CH-78 | REVIEWED |

## Work on historical PR #611 not on development

Found by the 2026-12-18 review of PR #611 head `e2e6c84fdf762afc8cabf809428452259be0c589` against development. None is applied. Paths are under `backend/app/` unless stated.

Seen by reading the diff only; no test proves the gap on development:

| ID | Item | What the PR does | Status |
|---|---|---|---|
| CH-60 | Tenant-scoped seek pagination for audit consumers and truthful scan-limit reporting | Development `565de8a2`; disposable PostgreSQL/PostgREST audit-reader suite 31/31, neighboring tests 29/29. | Focused engineering verified |
| CH-61 | Queue-approved write classification (`tool_service.invoke_tool`) | `assert_queue_write_ledger_classified` refuses a queue-approved action that is not registered as a write; development has no such check. Four pre-provider rejection and cancellation tests from the PR also fail, with harness drift not ruled out | OPEN; unproven, needs a targeted review |
| CH-62 | Recipient change may keep the old approval (`pending_write_revision.py`, `execution_plan_adapters.py`) | Clears the pending action on every recipient change and invalidates a pending action whose plan id differs; development uses a different bridge | OPEN; unproven, needs a focused test first |
| CH-63 | Smaller differences | Native pre-review capture retry and bounded diagnostics integrated at `1ba1f5f9` (five historical failures reproduced, 64 affected tests passed); parallel model-selection read pair compared with synthetic delays ([measurements](branch-consolidation-20261216/README.md#ch-63-parallel-model-selection-read-comparison)); [full-router controls and synthetic load measured](branch-consolidation-20261216/README.md#ch-63-full-router-scheduling-comparison); [overview-error ordering resolved](branch-consolidation-20261216/README.md#ch-63-overview-policy-and-clarification), serial reads after clarification; [disposable service comparison](branch-consolidation-20261216/README.md#ch-63-disposable-postgrest-scheduling-decision) showed inconsistent p95 benefit; retain serial reads, representative traffic pending; inherited Play routing metadata fixed in development params_for_step (746e7959); approved static invoke and cancellation verified, source-only dispatch verified after exact in-run approval (one write and one receipt across repeated approval); changed target and values refused; worker redelivery confirmed with disposable PostgreSQL for every canonical terminal status, including verification_inconclusive. Canvas write authority aligned with the same terminal statuses (02e33d5d) | OPEN; unproven |

Left out by rule or pending a decision:

| ID | Item | Note | Status |
|---|---|---|---|
| CH-64 | Always-on write ledger | The PR claims the ledger for every catalog write; development stages it behind `_write_takes_claim` with would-claim logging. A flag and policy change | OWNER DECISION (rollout) |
| CH-65 | Managed OAuth connector family (BambooHR, Greenhouse, Ahrefs, Linear, GitLab, Shopify, PayPal, Meta, Sentry host allow-list; 13 files) | Absent on development; includes Finance and HR connectors, which are on hold. **2026-12-19 (Nexus, founder-approved scope):** Ahrefs, Linear, GitLab and Meta Marketing added as opt-in managed OAuth in the fallback registry only (native picker entries and existing native accounts unchanged); a managed row is admitted only with this vendor's confirmed connection for the exact integration; a managed GitLab token goes only to GitLab.com; Linear managed tokens use the Bearer scheme; Sentry managed setup requires one of four Sentry hosts. BambooHR, Greenhouse, PayPal and Shopify stay out (Finance/HR hold) and a managed marker on them is still refused. The web reconnect list (`MANAGED_OAUTH_FALLBACK_VENDOR_KEYS`) is unchanged, so the route is API-only | PARTIAL: four connectors and Sentry INTEGRATED, not certified; four held |
| CH-66 | Register-named joined Chat HTTP and Agent worker PostgreSQL/receiver tests | Both fixtures integrated at `a6e318fe`; seven disposable journeys passed. [Evidence and boundaries](branch-consolidation-20261216/README.md#ch-66-joined-chat-and-agent-write-fixtures). | Hosted seven-case qualification passed at `2464e9db`; zero skips |
| CH-67 | Five PostgREST suites, three runners and three script tests | All five suites replayed locally. CH-60 capped audit-reader coverage passed on `565de8a2`. | Hosted runner and script qualification verified at `a9fa95fa`; 48 database cases and 25 script tests, zero skips |
| CH-68 | Twelve consolidated QA workflows (`qa-01` to `qa-12`) and the PR's deletion of 93 existing workflows | Not added and nothing deleted; the register references `qa-12-independent-acceptance.yml` | OWNER DECISION |
| CH-69 | P27 HubSpot sandbox acceptance scripts | Tied to PR 611 and a live portal; they write to a live provider when run | OWNER DECISION (live provider) |
| CH-70 | Not reviewed in PR #611 | 24 other differing files (scripts, native workers, web, lockfiles), 16 documents, and `services/goal_service.py` at function-name level only. Goal metric validation and the persisted sales diagnosis caller reviewed below. Remaining Goal behaviors and file inventory require case-by-case review. Reviewed 2026-12-19 (Nexus): of the 24 other files, 8 superseded, 5 obsolete (consolidated QA workflow family, CH-68), the rest listed as CH-75 to CH-78 or carried with CH-65; of the 16 documents, 3 newer on development, 1 obsolete, 7 ported, 6 travel with CH-65; four skipped PR test functions ported. The earlier inference that Goal and from-goal were redesigned on development was wrong for `/api/workflows/from-goal` (CH-74) | REVIEWED |
| CH-71 | Approved chat write key stable across replayed turns (`services/write_invoke_idempotency.build_write_idempotency_key`) | PR #611 drops the turn id from the key when a pending-approval id is present, and inverts development's standing `test_build_key_differs_by_turn_id`. Left out by founder decision 2026-12-18: no production caller passes a pending-approval id in the invoke parameters today and queued approvals already use a stable id, while the change would merge two deliberate identical writes on different turns unless a nonce is supplied. The PR test is `test_approved_write_key_stable_across_replayed_turns` | OWNER DECISION (Core) |
| CH-72 | High-stakes debate provenance, option handling and malformed confidence | Core findings 5 and 6 corrected. Full router controls cover long primary answers, revision votes, invalid options, invalid synthesis and malformed confidence. Integration Lead accepts the scoped correction under founder-delegated authority. Core re-review 2026-12-19: findings 5 and 6 closed; finding 7 reproduced and corrected in the full router (see evidence below). | Findings 5–7 reviewed (Core re-review of finding 7, 2026-12-19); low note 8 (plurality/tie endorsement) open, non-blocking; not certified |


## CH-66 hosted qualification and CH-67 PostgREST replay

CH-66 hosted qualification passed on `2464e9dbe58cbeec482a66e495fd54b5df504a3c` (tree `7d1c5c9e934ac48a417e3019240a0687add68170`). The isolated job checks all seven named Chat HTTP and Agent worker cases in JUnit and rejects errors, failures and skips. [Hosted step 5](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50419655948/job/155566496845).

CH-67 advanced on `708980687f4e27ff498a71c1d1a38cfe645b5bac` (tree `ae1cb47bf2eeca5e18ddcb16b0661227846ad3a3`). Disposable PostgreSQL 16.2 and PostgREST 16.6 replayed 13 ECO-013 and 9 DEC-011 cases with zero skips. The corrected writer test exercises revision-checked PATCH with the legacy RPC installed. The fifth suite exposed 11 capped audit-reader failures (20 passed). A private CH-60 pagination trial passed all 31, but neighboring metrics and audit filter tests stopped after 3 failures and 22 passes. Reconcile the query fixtures and verify filtered totals before integrating pagination. CH-67 runner coverage, live-provider acceptance and M1 certification remain open.


## CH-60 audit pagination qualification

Development `565de8a2d75a474fef824a4c6383bcb7f7349d18`, tree `449c90a65d8c3ba5865ca7ad3695e5f0a9611a43`. Disposable PostgreSQL 16.2 and PostgREST 16.6 audit-reader replay passed all 31 cases. The neighboring metrics, weekly throughput and audit filter suites passed all 29 cases in the same invocation (60 passed, zero skipped, two warnings). The metrics fixtures now support ordered, limited reads. The registered audit HTTP filter test uses capped two-row fixture pages with UUIDs and validates the timestamp/ID seek predicate. Four source rows yielded two error matches; limit one, offset one returned the second match with total two and hasMore false. Real transport covered capped scans, tenant scope, legacy timestamps and truncation separately. CH-67 runner/script qualification and M1 certification remain open.


## CH-67 disposable runner qualification

Development `ef8b9c997ab03de1baf4e1074994743707789b39`, tree `78c378d4a1a5ded63d45ac00606cd8a70c0f5de1`. All three backend runner entry points completed on a clean tracked checkout with the expected SHA. Their evidence reports recorded DEC-008 audit reader 31/31, DEC-011 department memory 9/9 and ECO-013 plan authority 8/8, each with zero skips. The three script-test modules passed 25 tests and 19 subtests with zero skips, errors or failures. Their workflow assertions use the retained historical job definition (source blob `e74ee621ca298ffb3412ba5a8d21881cd83516d2`).

The disposable runtime used PostgreSQL 16.2 and PostgREST 16.6; the PostgREST archive SHA-256 was `335ea29f00145705fb569b1268b9c8e53d062f8f6f9188192e92ea3781d2dca1`. DEC-011 validated 48 distinct committed generations across 12 four-writer rounds and 100 authority reads (p50 1.447 ms, p95 2.811 ms, p99 3.272 ms). Hosted execution with the historical PostgreSQL 18.7 pin, live-provider acceptance and M1 certification remain unverified.


## CH-67 hosted runner qualification

[Hosted job 155574074045](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50421918251/job/155574074045) succeeded on development `a9fa95fad85d2a0265fcb6d05c505f9d1565382b`, tree `de27f232f0c7fb22c15865c29fbff6d83099dc17`. On isolated loopback with PostgreSQL 18.7 and PostgREST 16.6, DEC-008 passed 31 cases, DEC-011 passed 9 and ECO-013 passed 8. The three script-test modules passed 25 tests and 19 subtests. All four inventories completed with zero skips, failures or errors. Each database suite reported one warning. [Evidence artifact 17281159170](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50421918251/artifacts/17281159170), SHA-256 `8d4f6d834ec3b22edaa3951631ce848a646d582b998c0abb40b1b824cac5a603`. This completes the CH-67 hosted runner qualification. Live-provider acceptance and M1 certification remain open.


## CH-70 Goal evidence validation

Development `ce44033b6e345b0cbb72f642982ea217ae30f6b3`, tree `dad9dc1d47729c37b211d120aa5cc657048061e0`. CH-68 workflow consolidation and CH-69 live-provider execution remain owner decisions. For CH-70, comparison with PR 611 source `e2e6c84` found the finite-value constraint missing on BusinessMetricEvidence. Tracing the active caller also found that persisted sales census coverage accepted Boolean or floating-point returned counts through numeric equality. Six synthetic regressions failed before the correction. Non-finite observations now fail model validation. The registered sales diagnosis HTTP route reports invalid coverage and emits no observation or measured outcome for malformed counts.

Six local Goal service, sales compiler, diagnosis and opportunity acceptance suites passed on disposable PostgreSQL 16.2 loopback: 92 passed, zero skipped, two warnings. The first database attempt had 25 fixture setup errors starting PostgreSQL on Unix sockets. CH-70 remains open for remaining historical Goal behaviors (including tenant connector normalization and evidence assessment), other files and documents. Hosted qualification, live-provider acceptance and M1 certification remain open for this change.


## CH-70 Goal draft connector availability

Development `f2364118939053c58e3c110771e70423082729d1`, tree `d0465e21f8fe70c6c4f464dcf28228f1db59814c`. The workflow-from-goal route formerly passed caller-supplied connector names as available in the model prompt and recipe hints. Both registered draft entry points now derive availability from the existing org/environment connector registry. Explicit workflow request systems and model-inferred requirements are preserved separately; missing systems are computed on the server. The Goal plan fallback persists the snapshot in estimated impact. The measurable objective route retains its separate capability planner.

Local synthetic HTTP cases checked the same Zendesk goal with two inventories, a Slack-only workflow draft under model failure, and the scope passed to the registry. Five suites including existing connector readiness checks passed: 53 passed, zero skipped, two warnings. HTTP tests supplied auth dependencies and fixture inventories. Full identity/database integration, hosted qualification, broader CH-70 equivalence and M1 certification remain open.


## CH-70 signed Goal draft route qualification

[Isolated hosted job 155587015300](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50425824400/job/155587015300) passed on development `589c3419e9b89a06c9ce28c2930e90de2e0f8a61`, tree `51f37a25ab15d440c0411cdb4863d37858ae2de6`, with PostgreSQL 18.7 and PostgREST 16.6. Six registered HTTP cases passed, zero skipped, one warning. Each draft route used signed disposable identities, database membership, and the application’s connector availability lookup. Tenant A had NVD in staging and World Bank in production; tenant B had CISA KEV in staging. All required NVD, and only A/staging reported it available. Anonymous and cross-tenant selections returned 401 and 403 respectively with unchanged SQL draft counts. Independent SQL readback confirmed the Goal plan scope/impact or workflow draft actor/owner/status. The test uses synthetic schema and model output; workflow mirror and audit emission are stubbed. [JUnit evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50425824400/artifacts/17283798424), digest `sha256:60e5e737e821cf6ba4a4e9e1be3eda40272ad680eeaeac66acf39c3a59685f6b`. Broader CH-70 parity, live-provider acceptance and M1 certification remain open.


## CH-70 signed draft persistence and audit readback

Development `b86c5fbcdc55160af46b924a5484f5badbc4d3ee`, tree `41c6ccd1315d9cabf76e8554db4367c63a2fdb47`. [Hosted isolated job 155597210174](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50428918699/job/155597210174) passed the six signed Goal draft cases with zero skips on PostgreSQL 18.7 and PostgREST 16.6. The workflow route now exercises the production mirror and audit writers in this test. Independent SQL verified the canonical workflow ID, actor, tenant, environment, draft status and node IDs; both audit stores contained the corresponding workflow creation action, resource, actor and environment. Counts verified exactly one mirror and one entry per audit store for each successful workflow draft. Anonymous and rival-tenant refusals changed none of the five table counts. Local replay also passed six cases. [Hosted evidence artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50428918699/artifacts/17285581661), digest `sha256:4421e8ade903eeaa6b744c8861386a84656e9319179c5044fdeb46061c77472c`. Model output and schema remain synthetic. Partial-write recovery, remaining CH-70 parity, live-provider acceptance and M1 certification remain open.


## CH-70 committed Goal draft recovery

[Hosted isolated job 155605906181](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50431513336/job/155605906181) succeeded on `44d857d55800af60dcb408a43c65ea3aec684acb`, tree `f7e18fd564565e2b359d105a805660d459637727`, with PostgreSQL 18.7 and PostgREST 16.6. All 15 signed draft cases passed with zero skips and one warning. Nine cases rejected the mirror, audit_events or audit_logs insert after the original draft committed, across three tenant/environment combinations. Each 503 returned the draft and request IDs. Identical scoped retry completed only the missing row; SQL counts and xmin verified existing rows survived unchanged. Changed arguments returned 409; repeated recovery returned the identical result without regenerating the draft. Local draft and route tests: 19 passed; neighboring schema-sync and audit tests: 39 passed. [Evidence artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50431513336/artifacts/17287155238), SHA-256 `778999ae1a2b3f0b58999d7ec2640cf6c443293da71597a2573ecc3aa6497bbf`.

Recovery is explicit for new drafts. Supply a UUID requestId before the first POST if the caller must recover after losing that response. No historical backfill or automatic client retry was tested. Broader CH-70 parity, live-provider acceptance and M1 certification remain open.

## Found by the 2026-12-19 review of the unread parts of PRs #610 and #611

| ID | Item | Evidence | Status |
|---|---|---|---|
| CH-73 | An approved agent write cannot execute (`operators/react_engine.py`) | After approval the preflight re-reads the task prompt and injects text into the write arguments (observed `body: knowledge_assignments`); the sealed approval-scope check then refuses with `approval_scope_args_mismatch`. Fails closed (no wrong write), but the approved write never happens. PR #611 passes `args_approved=True` to `compile_write_for_context` after the scope check. Proven by test: the `approved` case of `test_dec012_agent_write_to_durable_outcome` fails on development and is omitted from the port with a comment | OPEN (Core); fix proposed |
| CH-74 | `/api/workflows/from-goal` (`routers/workflows.py`) is the pre-PR version | Uses the client-supplied connector list in the prompt, falls back to an invented generic analysis, and validates drafts only for start, end and edge references (cycle, entry and reachability are checked later at execution). PR #611 grounds it in organization data and validates the draft fully; 47 PR tests fail on API shape. Reading plus failing tests | OWNER DECISION (Core, product) |
| CH-75 | `cross-spawn` override 7.1.0 absent (`package.json`, `apps/web/package.json`, lockfiles) | Reading only; needs a checkout with dependencies installed | OPEN |
| CH-76 | `backend/Dockerfile` lacks `libatomic1` that PR #611 added | Reading only; deploy image change | OWNER DECISION (deploy) |
| CH-77 | Native-worker TLS fixture and failure diagnostics (`broker_process_contract.py`, `browser_adapter_benchmark.py`, `runtime_contract.py`, `tenant_worker_contract.py`, absent `private_https_fixture.py`) | Reading only; needs Docker/gVisor | OPEN |
| CH-78 | No workflow enforces playback continuity (`scripts/voice-playback-continuity/run.mjs --quick --enforce`), the adaptive-buffer shards or the promotion gate | Reading of PR #610 `voice-duplex-guard.yml` against development's guard | OWNER DECISION (Voice) |
| CH-79 | `tests/test_audit_trail.py` fails 6 of 12 on development (HTTP 500 "Audit retrieval incomplete") | Reproduced on `cffec9deb` with no local change; appears after the audit pagination change `565de8a2d` (the router now refuses an unverified total, and these tests' mocks give none). Either the mocks need the verified total or the router is too strict for the list and export routes; not yet determined | OPEN (Nexus checking) |

Also noted, not separate items: `org_context_service` at depth "minimal" submits all six loaders where PR #611 submits two (performance only); `pending_write_revision.execution_plan_with_revised_args` does not update a step with empty arguments (2 PR cases fail; with CH-62); `verify-billing-sandbox-payment.py` change not ported (live Stripe).



## CH-72 finding 7 — review endorsement

Development `5419f6c1a8e39dff7a053d50f2a410a8799649f2`, tree `12dfb48ebb82eb32a2c96d6e3281eccbffe51b90`. The original router reported a completed high-stakes review in three reproduced cases: the council selected revision, the stance vote was oppose, or the stance vote was revise. The conversational council now requires selection of the primary option, and the high-stakes engine also requires the aggregated stance vote to support it. All three rejection paths preserve the full primary answer and omit completed-review wording and consensus metadata. The endorsed control retains high-stakes mode, the vote breakdown and the full answer. The full router used synthetic model and council responses. Three local suites passed 107 tests with zero skips and one deprecation warning. Hosted qualification and M1 certification remain open.


## CH-72 finding 7 hosted qualification

[Hosted job 155617038503](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50434892887/job/155617038503) succeeded on development `b3c7709b6fba9c3eb2f3719d66a63db620e9da7e`, tree `99d914e318253ea1186b4cd810ae8a1fc302c737`. The network-isolated full router passed all 13 named cases with zero skips, failures or errors and one warning. Council revision, stance revision and stance opposition each preserved the original answer with consensus unused and no completed-review claim. Endorsement retained the high-stakes debate mode, vote breakdown and full answer. Reviewer responses were synthetic. [JUnit and revision artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/50434892887/artifacts/17287064779), digest `sha256:236e5afcb391ee17bff10392075098c5a1fef8e43bdc12c6358d48eb20fb557d`. No application correction was needed. Live-provider acceptance and M1 certification remain open.
