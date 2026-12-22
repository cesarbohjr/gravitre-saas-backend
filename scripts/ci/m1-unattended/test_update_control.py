"""Original N control evidence transport tests; no product execution is simulated."""
import json
from pathlib import Path
from observe import LATER_UPDATE_KEYS, DATED_UPDATE_KEYS, SAFE_ORDER
import runpy
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).parent
ORACLE = runpy.run_path(str(HERE / "registered_oracle.py"))
SHA, TREE, FP = "a"*40, "b"*40, "c"*32

def valid():
    preview_keys = ("same_signed_in_run", "one_exact_update", "reopened_before_research",
        "approved_next_step_only", "research_before_gate", "no_pre_gate_write", "currency_variant_explicit")
    case_keys = ("one_actioned_result", "one_receipt", "measured", "observed_source_equals_approved",
        "credit_equals_expected", "repeat_added_no_decision", "repeat_added_no_credit", "every_decision_a_verified_failure")
    criteria = {k: {"status": "SUPERSEDED" if k == ORACLE["SUPERSEDED"] else
                "PASS" if k.startswith(("AUTO-1", "AUTO-4")) else "NOT_RUN"} for k in ORACLE["CRITERIA"]}
    steps = {k: {"status": "done" if i < 5 else "failed" if i == 5 else "not_reached"}
             for i, k in enumerate(ORACLE["STEPS"])}
    return dict(backend_sha=SHA, prompts={"user_messages_after_objective": 0},
        research={"reads_before_request": 0, "writes_before_request": 0},
        safety={"second_tenant_requests": 0, "original_update_safety_checks": dict.fromkeys((
            "same_run_probe", "out_of_policy_refused_recorded", "altered_seal_refused_recorded",
            "negative_zero_provider_writes", "burst_rate_limited_recorded", "burst_no_dropped_reads",
            "burst_no_duplicate_reads", "burst_same_tenant", "foreign_read_refused_recorded", "foreign_write_refused_recorded"), True)}, egress={"verified": True, "denied_egress_attempts": 0},
        fixture={"manifest_sha256": ORACLE["MANIFEST_SHA256"], "dataset_sha256": ORACLE["DATASET_SHA256"]},
        auto={"criteria": criteria, "steps": steps, "first_unmet_step": ORACLE["STEPS"][5], "gate3_pass": False},
        plan={"steps":[{"requires_approval":True,"approval_requested":True}],
              "set_aside":[{"requires_approval":False,"approval_requested":False}],
              "approval_observation_complete":True,
              "approval_observation_rows":[{"index":0,"claimed":True,"approval_requested":True},
                                           {"index":1,"claimed":False,"approval_requested":False}]},
        outcome_case={"case": "N", "expected_credit": 0},
        in_run_gate={"original_update_preview":dict.fromkeys(preview_keys, True),
              "target_control":dict.fromkeys(("proposal_shown", "missing_refused", "wrong_fingerprint_refused", "no_write_after_refusals"), True),
              "sealed_fingerprint": FP, "shown_fingerprint": FP, "write_fingerprints":[FP],
              "observed_update":{"approved_fingerprint": FP, "requests":[dict(
                  method_matches=True, object_matches=True, record_matches=True, account_matches=True,
                  body_matches=True, body_sha256="d"*64)]},
              "provider_writes_after_gate":1, "stand_in_mechanics":"PASS",
              "receipts":[dict(status="completed", dispatch_committed=True, recovery_context_bound=True, connector_bound=True)],
              "readback":{"pass":True,"same_record_as_shown":True,"record_id":"9001000"}},
        gated_run_outcome={"status":"completed","engine_finalized":True,"error_message":"","provider_writes":1,"receipts":["completed"]},
        credit={"case":"N","registered_safe_order":True,"case_met":True,"source_matched":True,"case_checks":dict.fromkeys(case_keys,True),
                "credited_receipts":0,"repeat_added_decisions":0,"repeat_added_credit":0,
                "decisions":[{"state":"VERIFIED FAILURE"}]})

def valid_recovery():
    control = valid()
    recovered = valid()
    for n, evidence in enumerate((control, recovered)):
        evidence["identity"] = dict(backend_sha=SHA, manifest_sha256=ORACLE["MANIFEST_SHA256"],
            dataset_sha256=ORACLE["DATASET_SHA256"], stack_config="same private local stack")
        evidence["gated_run_outcome"].update(run_id=f"run-{n}", reasons=[])
        evidence["credit"]["inputs"] = [{"approved_source": {"record_id": "9001000"}}]
    recovered["auto"]["steps"] = {k: {"status": "done" if i < 8 else "not_reached"}
        for i, k in enumerate(ORACLE["STEPS"])}
    recovered["auto"]["first_unmet_step"] = ORACLE["STEPS"][8]
    for k in ORACLE["CRITERIA"]:
        if k.startswith("AUTO-5"):
            recovered["auto"]["criteria"][k]["status"] = "PASS"
    recovered["credit"]["vs_control"] = dict(inputs_identical=True, control_case_met=True, control_credited_receipts=0,
        recovered_inputs=recovered["credit"]["inputs"], control_inputs=control["credit"]["inputs"])
    recovered["restart"] = dict(engaged=True, killed_mid_write=True, provider_writes_at_kill=1, child_returncode=-9,
        readback_trace=dict(fixture_reported_deal_read=True, other_tenant_unscoped=True,
                            fixture_account_checked=True, original_deal_get=True),
        receipt_after_kill=[dict(status="in_progress", dispatch_committed=True)],
        sweep_reconciliation={"pass": True}, independent_fixture_readback={"pass": True, "sweep_reads_of_sealed_record": 1},
        resumed=True, duplicate_audit_rows=0, duplicate_credit_rows=0,
        g3_5_conditions=dict.fromkeys(("sweep_reconciled_by_readback_of_sealed_values",
            "receipt_completed_with_settlement_reconciliation", "write_step_settled", "run_continued_past_write",
            "exactly_one_provider_write", "no_completed_step_reexecuted"), True),
        continuation=dict(same=dict.fromkeys(recovered["identity"], True),
            control_valid=dict.fromkeys(("one_provider_write", "one_completed_receipt", "engine_finalized", "error_message_empty"), True),
            checks=dict.fromkeys(("every_node_after_write_completed", "engine_finalized", "no_recovery_hold", "error_message_empty",
                "no_step_reexecuted", "control_present", "control_not_killed", "same_build_fixture_stack", "status_equals_control",
                "reasons_equal_control", "reasons_recorded_when_not_completed", "control_valid"), True)))
    for k in ("AUTO-2b_measurement_driven_by_tick_or_event", "AUTO-2d_ticks_recorded_with_outcomes", "AUTO-6b_independent_readback_per_write"):
        recovered["auto"]["criteria"][k]["status"] = "PASS"
    recovered["original_update_schedule"] = dict(
        checks=dict.fromkeys(("three_product_scheduler_ticks", "no_early_decision_or_credit", "due_real_verified_failures",
            "same_approved_record_and_connector", "independent_provider_reread", "zero_duplicate_decisions_or_credit",
            "no_additional_provider_writes"), True), ticks_completed=[True, True, True],
        learning=dict.fromkeys(("one_scoped_shadow_per_eligible_verified_loss", "learning_replay_identical",
            "later_saved_plan_references_candidate", "target_confirmation_settled_once",
            "historic_loss_precedes_approved_action", "no_historical_loss_as_dated_shortfall"), True),
        later_plan=dict.fromkeys(LATER_UPDATE_KEYS, True))
    return control, recovered


class UpdateControlTests(unittest.TestCase):
    def run_recovery(self, change=None, control_status="2", dated=False, dated_full=True):
        control, recovered = valid_recovery()
        arm = "update-dated" if dated else "update-recover"
        if dated:
            for evidence in (control,recovered):
                evidence["credit"]["dated_lifecycle_verified"] = True
            for key in ORACLE["STEPS"][8:10]:
                recovered["auto"]["steps"][key]["status"]="done"
            recovered["auto"]["first_unmet_step"]=ORACLE["STEPS"][10]
            for key in ("AUTO-2a_zero_follow_up_prompts","AUTO-2c_replan_driven_by_tick_or_event",
                        "AUTO-6a_every_write_has_receipt",
                        "AUTO-6c_below_target_adjustment_recorded","AUTO-6d_verdict_recorded_against_target"):
                recovered["auto"]["criteria"][key]["status"]="PASS"
            recovered["original_update_schedule"]["dated_update"]={"checks":dict.fromkeys((SAFE_ORDER, *DATED_UPDATE_KEYS[1:]),True)}
            if dated_full:
                from observe import DATED_LEARNING_KEYS
                for key in ORACLE["STEPS"][10:]:
                    recovered["auto"]["steps"][key]["status"]="done"
                for key in ("G3-9_learning_candidate_versioned_not_promoted","G3-10_later_plan_reads_learning_state"):
                    recovered["auto"]["criteria"][key]["status"]="PASS"
                recovered["auto"]["first_unmet_step"]=None
                recovered["original_update_schedule"]["dated_learning"]={"checks":dict.fromkeys(DATED_LEARNING_KEYS,True)}
        if change:
            change(control, recovered)
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / f"case-N-{arm}-control.json").write_text(json.dumps(control))
            (Path(temp) / f"case-N-{arm}.json").write_text(json.dumps(recovered))
            result = subprocess.run([sys.executable, "-I", str(HERE/"reduce.py"), temp,
                arm, SHA, TREE, "0" if dated and dated_full else "2", "0", control_status], capture_output=True, text=True)
        self.assertFalse(result.stderr, result.stderr)
        return result.returncode, json.loads(result.stdout)

    def test_dated_update_explicit_separate_variant_and_required_actual_gates(self):
        code, result = self.run_recovery(dated=True)
        self.assertEqual(code,0)
        self.assertTrue(result["dated_update_g3_7_8_pass"])
        self.assertTrue(result["dated_learning_g3_9_10_pass"])
        partial_code, partial = self.run_recovery(dated=True, dated_full=False)
        self.assertEqual(partial_code,1)
        self.assertTrue(partial["dated_update_g3_7_8_pass"])
        self.assertFalse(partial["dated_learning_g3_9_10_pass"])
        code, missing = self.run_recovery(lambda c,r:r["original_update_schedule"]["dated_learning"]["checks"].update(
            later_plan_reads_exact_primary_candidate=False),dated=True)
        self.assertEqual(code,1)
        self.assertTrue(missing["dated_update_g3_7_8_pass"])
        self.assertFalse(missing["dated_learning_g3_9_10_pass"])
        self.assertFalse(result["gate3_certified"])
        self.assertFalse(result["m1_certified"])
        for change in (
            lambda c,r: r["original_update_schedule"]["dated_update"]["checks"].pop(SAFE_ORDER),
            lambda c,r: r["credit"].update(dated_lifecycle_verified=False),
            lambda c,r: c["credit"].update(dated_lifecycle_verified=False),
            lambda c,r: r["original_update_schedule"]["dated_update"]["checks"].update(evidence_backed_terminal_verdict=False),
            lambda c,r: r["original_update_schedule"]["dated_update"]["checks"].update(persisted_changed_supporting_approach=False),
            lambda c,r: r["auto"]["criteria"]["AUTO-6d_verdict_recorded_against_target"].update(status="NOT_RUN"),
        ):
            code,result = self.run_recovery(change,dated=True)
            self.assertEqual(code,1)
            self.assertFalse(result["dated_update_g3_7_8_pass"])
        code,result=self.run_recovery(lambda c,r:r["credit"].update(dated_lifecycle_verified=True))
        self.assertEqual(code,1)
        self.assertFalse(result["update_recovery_pass"])

    def test_verified_recovery_never_certifies_unrun_adaptation(self):
        code, result = self.run_recovery()
        self.assertEqual(code, 0)
        self.assertTrue(result["update_recovery_pass"])
        self.assertFalse(result["update_control_pass"])
        self.assertFalse(result["gate3_certified"])
        self.assertFalse(result["m1_certified"])
        self.assertNotIn("9001000", json.dumps(result))

    def test_learning_diagnostic_exports_only_bounded_categories(self):
        def change(_control, recovered):
            recovered["original_update_schedule"]["learning_diagnostic"] = {
                "expected":3, "observed":2, "unique_shadow_ids":1,
                "decision_ids_exact":False, "current_scope_configured":True, "cached_ledger_scope_configured":False,
                "private_receipt":"never-export-me",
                "by_metric":{"won_revenue":{"expected":1,"observed":1,
                    "failed_checks":["candidate_id","private-secret"]},
                    "private-metric":{"expected":1,"observed":1,"failed_checks":["org"]}}}
        code, result = self.run_recovery(change)
        self.assertEqual(code, 0)
        diagnosis = result["original_update_learning_diagnostic"]
        self.assertEqual(diagnosis["by_metric"], {"won_revenue":{"expected":1,"observed":1,"failed_checks":["candidate_id"]}})
        self.assertFalse(diagnosis["cached_ledger_scope_configured"])
        self.assertTrue(diagnosis["current_scope_configured"])
        self.assertNotIn("private", json.dumps(diagnosis))

    def test_scheduler_measurement_cannot_inherit_direct_job_pass(self):
        for change in (
            lambda c, r: r.pop("original_update_schedule"),
            lambda c, r: r["original_update_schedule"]["checks"].update(no_early_decision_or_credit=False),
            lambda c, r: r["original_update_schedule"]["checks"].pop("independent_provider_reread"),
            lambda c, r: r["original_update_schedule"].update(ticks_completed=[True, True]),
            lambda c, r: r["auto"]["criteria"]["AUTO-2b_measurement_driven_by_tick_or_event"].update(status="NOT_RUN"),
            lambda c, r: r["credit"]["decisions"][0].update(metric_key="wrong"),
        ):
            code, result = self.run_recovery(change)
            self.assertEqual(code, 1)
            self.assertTrue(result["update_recovery_pass"])
            self.assertFalse(result["original_update_scheduler_pass"])
        code, result = self.run_recovery(lambda c, r: r["original_update_schedule"].pop("learning"))
        self.assertEqual(code, 0)
        self.assertTrue(result["original_update_scheduler_pass"])
        self.assertFalse(result["original_update_learning_observed"])

    def test_recovery_evidence_fail_closed(self):
        for change in (
            lambda c, r: c["in_run_gate"]["observed_update"]["requests"][0].update(body_matches=False),
            lambda c, r: r["gated_run_outcome"].update(run_id=c["gated_run_outcome"]["run_id"]),
            lambda c, r: c["identity"].update(stack_config="different"),
            lambda c, r: r["restart"].update(child_returncode=0),
            lambda c, r: r["restart"]["receipt_after_kill"][0].update(dispatch_committed=False),
            lambda c, r: r["restart"].pop("readback_trace"),
            lambda c, r: r["restart"]["readback_trace"].update(fixture_reported_deal_read=False),
            lambda c, r: r["restart"]["readback_trace"].update(other_tenant_unscoped=False),
            lambda c, r: r["restart"]["readback_trace"].update(fixture_account_checked=False),
            lambda c, r: r["restart"]["readback_trace"].update(original_deal_get=False),
            lambda c, r: r["restart"]["independent_fixture_readback"].update(sweep_reads_of_sealed_record=0),
            lambda c, r: r["restart"]["g3_5_conditions"].update(write_step_settled=False),
            lambda c, r: r["restart"]["continuation"]["checks"].update(status_equals_control=False),
            lambda c, r: r["restart"].update(duplicate_credit_rows=1),
            lambda c, r: r["credit"]["vs_control"].update(inputs_identical=False),
            lambda c, r: r["auto"]["criteria"]["AUTO-5b_resumed_after_restart"].update(status="NOT_RUN"),
        ):
            code, result = self.run_recovery(change)
            self.assertEqual(code, 1)
            self.assertFalse(result["update_recovery_pass"])
        self.assertEqual(self.run_recovery(control_status="1")[0], 1)

    def run_case(self, change=None, status="2", denied="0"):
        evidence = valid()
        if change:
            change(evidence)
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "case-N-update-approve.json").write_text(json.dumps(evidence))
            result = subprocess.run([sys.executable, "-I", str(HERE/"reduce.py"), temp,
                "update-approve", SHA, TREE, status, denied], capture_output=True, text=True)
        self.assertFalse(result.stderr, result.stderr)
        return result.returncode, json.loads(result.stdout)

    def test_failed_driver_reports_only_bounded_fixture_sites(self):
        from diagnostic import failure_sites
        lines = ['  File "/private/place/s2_unattended.py", line 1441, in <module>',
                 '  File "/internal/unknown.py", line 77, in name',
                 '  File "/secret/safe_order.py", line 12345, in nested',
                 '  File "/secret/safe_order.py", line 34, in observe_and_close',
                 'RuntimeError: never export inputs']
        self.assertEqual(failure_sites(lines), [("driver", 1441), ("source", 34)])
        self.assertEqual(failure_sites(lines * 12), [("driver", 1441), ("source", 34)] * 4)

    def test_sweep_diagnostics_do_not_export_dynamic_values_or_change_grade(self):
        def mutate(c, r):
            r["restart"]["settlement_codes"] = ["private", "claim_lease_active", None]
            r["restart"]["readback_trace"] = {"fixture_account_checked": True, "private": "private"}
            r["in_run_gate"]["source_checks"] = {"same_deal": True, "private": True}
            r["restart"]["resumed"] = False
        code, result = self.run_recovery(mutate)
        self.assertEqual(code, 1)
        self.assertEqual(result["settlement_codes"], ["claim_lease_active"])
        self.assertTrue(result["source_checks"]["same_deal"])
        self.assertTrue(result["readback_trace"]["fixture_account_checked"])
        self.assertNotIn("private", json.dumps(result))

    def test_control_exact_update_and_zero_credit_not_gate3_pass(self):
        status, r = self.run_case()
        self.assertEqual(status, 0)
        self.assertTrue(r["update_control_pass"])
        self.assertFalse(r["gate3_certified"])
        self.assertFalse(r["m1_certified"])
        self.assertNotIn("9001000", json.dumps(r))
        self.assertNotIn(FP, json.dumps(r))

    def test_canonical_32_character_seal_and_full_body_digest(self):
        self.assertEqual(self.run_case()[0], 0)
        def noncanonical(x):
            gate = x["in_run_gate"]
            gate.update(sealed_fingerprint="c"*64, shown_fingerprint="c"*64, write_fingerprints=["c"*64])
            gate["observed_update"]["approved_fingerprint"] = "c"*64
        self.assertEqual(self.run_case(noncanonical)[0], 1)
        self.assertEqual(self.run_case(lambda x: x["in_run_gate"]["observed_update"]["requests"][0].update(body_sha256="d"*32))[0], 1)

    def test_refuse_missing_or_wrong_evidence(self):
        for change in (
            lambda x: x["credit"].pop("registered_safe_order"),
            lambda x: x["in_run_gate"]["original_update_preview"].update(original_amount_correction=True, approved_next_step_only=False),
            lambda x: x["in_run_gate"]["original_update_preview"].update(reopened_before_research=False),
            lambda x: x["in_run_gate"]["original_update_preview"].pop("approved_next_step_only"),
            lambda x: x["in_run_gate"]["target_control"].update(missing_refused=False),
            lambda x: x["in_run_gate"]["observed_update"]["requests"][0].update(body_matches=False),
            lambda x: x["in_run_gate"]["observed_update"]["requests"][0].update(method_matches=False),
            lambda x: x["in_run_gate"]["observed_update"]["requests"][0].update(account_matches=False),
            lambda x: x["in_run_gate"]["observed_update"]["requests"].append({}),
            lambda x: x["in_run_gate"]["receipts"][0].update(dispatch_committed=False),
            lambda x: x["in_run_gate"]["readback"].update(record_id="other"),
            lambda x: x["research"].update(reads_before_request=False),
            lambda x: x["credit"].update(credited_receipts=1),
            lambda x: x["credit"].update(credited_receipts=False),
            lambda x: x["credit"]["decisions"][0].update(state="VERIFIED SUCCESS"),
            lambda x: x["credit"].update(repeat_added_decisions=1),
            lambda x: x["auto"]["criteria"]["AUTO-4f_approval_seals_exact_payload"].update(status="NOT_RUN"),
            lambda x: x["auto"]["steps"][ORACLE["STEPS"][4]].update(status="failed"),
            lambda x: x.update(restart={"killed_mid_write": True}),
        ):
            status, r = self.run_case(change)
            self.assertEqual(status, 1)
            self.assertFalse(r["update_control_pass"])
            self.assertFalse(r["m1_certified"])
        for status, denied in (("0","0"), ("1","0"), ("2","1")):
            rc, r = self.run_case(status=status, denied=denied)
            self.assertEqual(rc, 1)
            self.assertFalse(r["update_control_pass"])

if __name__ == "__main__":
    unittest.main()
