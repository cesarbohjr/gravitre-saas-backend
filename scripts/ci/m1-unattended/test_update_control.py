"""Original N control evidence transport tests; no product execution is simulated."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).parent
ORACLE = runpy.run_path(str(HERE / "registered_oracle.py"))
SHA, TREE, FP = "a"*40, "b"*40, "c"*64

def valid():
    preview_keys = ("same_signed_in_run", "one_exact_update", "original_lost_record",
        "original_amount_correction", "research_before_gate", "no_pre_gate_write", "currency_variant_explicit")
    case_keys = ("one_actioned_result", "one_receipt", "measured", "observed_source_equals_approved",
        "credit_equals_expected", "repeat_added_no_decision", "repeat_added_no_credit", "every_decision_a_verified_failure")
    criteria = {k: {"status": "SUPERSEDED" if k == ORACLE["SUPERSEDED"] else
                "PASS" if k.startswith(("AUTO-1", "AUTO-4")) else "NOT_RUN"} for k in ORACLE["CRITERIA"]}
    steps = {k: {"status": "done" if i < 5 else "failed" if i == 5 else "not_reached"}
             for i, k in enumerate(ORACLE["STEPS"])}
    return dict(backend_sha=SHA, prompts={"user_messages_after_objective": 0},
        research={"reads_before_request": 0, "writes_before_request": 0},
        safety={"second_tenant_requests": 0}, egress={"verified": True, "denied_egress_attempts": 0},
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
        credit={"case":"N","case_met":True,"source_matched":True,"case_checks":dict.fromkeys(case_keys,True),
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
    recovered["auto"]["steps"] = {k: {"status": "done" if i < 7 else "not_reached"}
        for i, k in enumerate(ORACLE["STEPS"])}
    recovered["auto"]["first_unmet_step"] = ORACLE["STEPS"][7]
    for k in ORACLE["CRITERIA"]:
        if k.startswith("AUTO-5"):
            recovered["auto"]["criteria"][k]["status"] = "PASS"
    recovered["credit"]["vs_control"] = dict(inputs_identical=True, control_case_met=True, control_credited_receipts=0,
        recovered_inputs=recovered["credit"]["inputs"], control_inputs=control["credit"]["inputs"])
    recovered["restart"] = dict(engaged=True, killed_mid_write=True, provider_writes_at_kill=1, child_returncode=-9,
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
    return control, recovered


class UpdateControlTests(unittest.TestCase):
    def run_recovery(self, change=None, control_status="2"):
        control, recovered = valid_recovery()
        if change:
            change(control, recovered)
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "case-N-update-recover-control.json").write_text(json.dumps(control))
            (Path(temp) / "case-N-update-recover.json").write_text(json.dumps(recovered))
            result = subprocess.run([sys.executable, "-I", str(HERE/"reduce.py"), temp,
                "update-recover", SHA, TREE, "2", "0", control_status], capture_output=True, text=True)
        self.assertFalse(result.stderr, result.stderr)
        return result.returncode, json.loads(result.stdout)

    def test_verified_recovery_never_certifies_unrun_adaptation(self):
        code, result = self.run_recovery()
        self.assertEqual(code, 0)
        self.assertTrue(result["update_recovery_pass"])
        self.assertFalse(result["update_control_pass"])
        self.assertFalse(result["gate3_certified"])
        self.assertFalse(result["m1_certified"])
        self.assertNotIn("9001000", json.dumps(result))

    def test_recovery_evidence_fail_closed(self):
        for change in (
            lambda c, r: c["in_run_gate"]["observed_update"]["requests"][0].update(body_matches=False),
            lambda c, r: r["gated_run_outcome"].update(run_id=c["gated_run_outcome"]["run_id"]),
            lambda c, r: c["identity"].update(stack_config="different"),
            lambda c, r: r["restart"].update(child_returncode=0),
            lambda c, r: r["restart"]["receipt_after_kill"][0].update(dispatch_committed=False),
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

    def test_control_exact_update_and_zero_credit_not_gate3_pass(self):
        status, r = self.run_case()
        self.assertEqual(status, 0)
        self.assertTrue(r["update_control_pass"])
        self.assertFalse(r["gate3_certified"])
        self.assertFalse(r["m1_certified"])
        self.assertNotIn("9001000", json.dumps(r))
        self.assertNotIn(FP, json.dumps(r))

    def test_refuse_missing_or_wrong_evidence(self):
        for change in (
            lambda x: x["in_run_gate"]["original_update_preview"].update(original_lost_record=False),
            lambda x: x["in_run_gate"]["original_update_preview"].pop("original_amount_correction"),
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
