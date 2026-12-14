# development cf2170f5a: backend suite verification (S1 landing)

LOCAL DISPOSABLE STACK. Full backend pytest, DB tests included (PG 16 + PostgREST), run on the development tip.

- development fast-forwarded 78f555694 -> cf2170f5aba40e0311f9f0ce2c1527f605fe2379 (tree 0d2f73770b53c86bd24149a8ac871191fa88bb13).
- Full run: 21 failed, 17569 passed, 46 skipped (1295 s).
- The 21 failures were rerun in isolation on cf2170f5a and on base 78f555694.
  - 20 fail on both trees with the same ids, so they are baseline, not introduced by S1.
  - 1 (tests/routers/test_assistant.py::test_stream_emits_stopped_when_cancel_flag_set) passes on both in isolation, so it is flaky.
- Introduced by the S1 landing: 0.

Baseline failures (fail identically on 78f555694):
- tests/connectors/test_managed_health.py::test_frontend_catalog_matches_canonical_registry
- tests/db/test_nexus_attestor_rpc_pg.py::test_mapped_attestor_only
- tests/db/test_nexus_portable_goal.py::test_goal_binding[cancelled]
- tests/db/test_nexus_portable_goal.py::test_goal_binding[sibling]
- tests/db/test_nexus_portable_goal.py::test_goal_binding[valid]
- tests/db/test_nexus_portable_goal.py::test_multi_step_play_binds_only_the_selected_write[multi_absent]
- tests/db/test_nexus_portable_goal.py::test_multi_step_play_binds_only_the_selected_write[multi_sibling]
- tests/db/test_nexus_portable_goal.py::test_multi_step_play_binds_only_the_selected_write[multi_valid]
- tests/db/test_nexus_portable_goal.py::test_multi_step_play_without_a_reviewer_registers_nothing
- tests/db/test_retention_postgrest_pg.py::test_retention_audit_matches_committed_deletions[competing_workers]
- tests/db/test_retention_postgrest_pg.py::test_retention_audit_matches_committed_deletions[refresh]
- tests/integration/test_msp_owner_create.py::test_owner_creates_first_client
- tests/scenarios/test_email_conversation_scenarios.py::test_email_conversation_end_to_end[text]
- tests/scenarios/test_email_conversation_scenarios.py::test_email_conversation_end_to_end[voice]
- tests/scenarios/test_pending_write_revision_scenarios.py::test_a_changed_subject_is_what_gets_sent[text]
- tests/scenarios/test_pending_write_revision_scenarios.py::test_a_changed_subject_is_what_gets_sent[voice]
- tests/services/test_connector_output_contract.py::test_verified_engagebay_contact_create_summary_is_non_empty
- tests/services/test_connector_output_contract.py::test_verified_slack_post_message_summary_is_non_empty
- tests/services/test_platform_execution_2_0_automated_acceptance.py::test_k_tool_success_then_business_outcome_biases_plan
- tests/services/test_platform_execution_2_0_klm_invariants.py::test_outcome_bias_ignores_tool_success
