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

class UpdateControlTests(unittest.TestCase):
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
