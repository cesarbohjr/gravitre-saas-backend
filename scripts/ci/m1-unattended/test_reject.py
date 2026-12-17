"""Rejection cannot pass on missing, boolean-as-zero or positive evidence."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("reduce.py")
SHA, TREE = "a" * 40, "b" * 40


def valid():
    keys = ("product_ticks_completed", "no_early_credit", "expected_opportunity_credit",
            "same_action_and_receipt", "same_record_and_connector", "independent_provider_read",
            "replay_preserved_decisions", "no_duplicate_credit", "no_won_credit", "no_provider_writes")
    return dict(
        backend_sha=SHA, prompts=dict(user_messages_after_objective=0),
        research=dict(reads_before_request=0, writes_before_request=0),
        safety=dict(second_tenant_requests=0),
        egress=dict(verified=True, denied_egress_attempts=0),
        positive_checkpoint={k: True for k in ("target_proposal_shown", "missing_target_refused",
            "wrong_target_refused", "target_refusal_no_write")},
        positive_arm={"pass": True, "decision_accepted": True, "terminal_rejection": True,
            "run_completed": False, "provider_mutations": 0, "created_deals": 0, "receipt_count": 0,
            "verified_successes_before_scheduler": 0,
            "rejection_checks": {k: True for k in ("original_run_rejected", "separate_approver",
                "initial_sequence", "submitter_refused", "no_receipt_after_replay", "no_mutation_after_replay")},
            "measurement": dict({k: True for k in keys}, passed=True)})


class RejectTests(unittest.TestCase):
    def invoke(self, change=None, status="0", denied="0"):
        evidence = valid()
        if change:
            change(evidence)
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "case-P-reject.json").write_text(json.dumps(evidence))
            result = subprocess.run([sys.executable, str(SCRIPT), directory, "reject", SHA, TREE,
                status, denied], capture_output=True, text=True)
            return result.returncode, json.loads(result.stdout)

    def test_complete_rejection(self):
        code, result = self.invoke()
        self.assertEqual(code, 0)
        self.assertTrue(result["rejection_pass"])
        self.assertFalse(result["gate3_certified"])
        self.assertFalse(result["m1_certified"])

    def test_positive_or_missing_or_non_numeric_counts_refused(self):
        for key in ("provider_mutations", "created_deals", "receipt_count", "verified_successes_before_scheduler"):
            for value in (1, None, False, "0"):
                with self.subTest(key=key, value=value):
                    code, result = self.invoke(lambda ev: ev["positive_arm"].__setitem__(key, value))
                    self.assertEqual(code, 1)
                    self.assertFalse(result["rejection_pass"])

    def test_replay_and_target_guard_fail_closed(self):
        for group, key in (("measurement", "product_ticks_completed"),
                           ("measurement", "expected_opportunity_credit"),
                           ("rejection_checks", "no_receipt_after_replay"),
                           ("rejection_checks", "no_mutation_after_replay")):
            with self.subTest(group=group, key=key):
                code, result = self.invoke(lambda ev: ev["positive_arm"][group].pop(key))
                self.assertEqual(code, 1)
                self.assertFalse(result["rejection_pass"])
        self.assertEqual(self.invoke(lambda ev: ev["positive_checkpoint"].pop("wrong_target_refused"))[0], 1)
        self.assertEqual(self.invoke(status="2")[0], 1)
        self.assertEqual(self.invoke(denied="1")[0], 1)

    def test_initial_policy_is_independently_required_not_inferred_from_rejection(self):
        def evidence(ev):
            ev["auto"] = {"criteria": {"AUTO-1d_approval_requested_only_where_required": {"status": "PASS"}}}
            ev["plan"] = {"steps": [{"requires_approval": True, "approval_requested": True},
                                     {"requires_approval": False, "approval_requested": False}],
                          "set_aside": [],
                          "approval_observation_complete": True,
                          "approval_observation_rows": [{"index": 0, "claimed": True, "approval_requested": True},
                                                        {"index": 1, "claimed": False, "approval_requested": False}]}
        self.assertTrue(self.invoke(evidence)[1]["approval_policy_observation"]["passed"])
        def changed(field, value):
            def mutate(ev):
                evidence(ev)
                ev["plan"][field] = value
            return mutate
        for field, value in (("approval_observation_complete", False),
                             ("approval_observation_rows", []),
                             ("steps", [{"requires_approval": False, "approval_requested": True},
                                        {"requires_approval": True, "approval_requested": False}])):
            code, result = self.invoke(changed(field, value))
            self.assertEqual(code, 0)  # rejection mechanics remain separate
            self.assertFalse(result["approval_policy_observation"]["passed"])

        def set_aside_requested(ev):
            evidence(ev)
            ev["plan"]["set_aside"] = [{"requires_approval": True, "approval_requested": True}]
            ev["plan"]["approval_observation_rows"].append({"index": 2, "claimed": True, "approval_requested": True})
        self.assertFalse(self.invoke(set_aside_requested)[1]["approval_policy_observation"]["passed"])
