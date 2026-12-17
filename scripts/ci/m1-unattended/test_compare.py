"""Offline registration and artifact matching checks, not product acceptance."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("compare.py")
COMMIT, TREE, MIGRATION = "a"*40, "b"*40, "c"*40
INVENTORY = b"candidate inventory\n"
HASH = hashlib.sha256(INVENTORY).hexdigest()
NAMES = ("m1-unattended-approve", "m1-unattended-crash",
         "m1-signed-in-clean", "m1-signed-in-restart_reinstall", "m1-unattended-reject")


class PairTests(unittest.TestCase):
    def setup(self, root):
        for name in NAMES:
            directory = root / name
            directory.mkdir()
            (directory / "migration-tree.txt").write_text(f"040000 tree {MIGRATION}\tsupabase/migrations\n")
            (directory / "migration-inventory.txt").write_bytes(INVENTORY)
            if name == "m1-unattended-reject":
                result = dict(checkout=COMMIT, tree=TREE, arm="reject", rejection_pass=True)
            elif name.startswith("m1-unattended-"):
                result = dict(checkout=COMMIT, tree=TREE, arm=name.removeprefix("m1-unattended-"),
                              mechanics_pass=True, adaptive_observed=True, terminal_status="completed",
                              terminal_reason_digest="d"*64)
            else:
                result = dict(candidate=COMMIT, tree=TREE, scenario=name.removeprefix("m1-signed-in-"),
                              migration_tree=MIGRATION, migration_inventory_sha256=HASH,
                              scenario_pass=True, denied_egress_attempts=0)
            if name.startswith("m1-unattended-"):
                result["approval_policy_observation"] = {"passed": True}
                result["original_policy_criteria"] = {"AUTO-1d_approval_requested_only_where_required": "PASS"}
            (directory / "result.json").write_text(json.dumps(result))

    def run_case(self, mutator=None):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.setup(root)
            if mutator:
                mutator(root)
            process = subprocess.run([sys.executable, str(SCRIPT), str(root), COMMIT, TREE, MIGRATION, HASH],
                                     capture_output=True, text=True)
            return process.returncode, json.loads(process.stdout)

    def test_four_same_pin_arms_do_not_certify_m1(self):
        code, result = self.run_case()
        self.assertEqual(code, 0)
        self.assertTrue(result["registered_journeys_same_pin"])
        self.assertTrue(result["registered_rejection_same_pin"])
        for field in ("same_engine_certified", "gate3_certified", "m1_certified"):
            self.assertFalse(result[field])

    def test_missing_receipt_or_inventory_fails_closed(self):
        for name in NAMES:
            for file in ("result.json", "migration-inventory.txt", "migration-tree.txt"):
                with self.subTest(name=name, file=file):
                    code, result = self.run_case(lambda root: (root / name / file).unlink())
                    self.assertEqual(code, 1)
                    self.assertFalse(result["registered_rejection_same_pin" if name == NAMES[-1] else "registered_journeys_same_pin"])

    def test_wrong_sha_tree_or_measurement_fails(self):
        for name, field, value in ((NAMES[0], "checkout", "e"*40), (NAMES[1], "tree", "e"*40),
                                   (NAMES[2], "migration_inventory_sha256", "e"*64),
                                   (NAMES[3], "scenario_pass", False), (NAMES[0], "adaptive_observed", False),
                                   (NAMES[2], "denied_egress_attempts", False)):
            with self.subTest(name=name, field=field):
                def mutate(root):
                    path = root / name / "result.json"
                    result = json.loads(path.read_text()); result[field] = value
                    path.write_text(json.dumps(result))
                code, result = self.run_case(mutate)
                self.assertEqual(code, 1)
                self.assertFalse(result["registered_journeys_same_pin"])

    def test_mismatched_inventory(self):
        code, result = self.run_case(lambda root: (root / NAMES[2] / "migration-inventory.txt").write_bytes(b"other"))
        self.assertEqual(code, 1)
        self.assertFalse(result["s1_checks"]["both_migration_inventories_exact"])

    def test_rejected_arm_must_not_report_unverified_zero_credit(self):
        def mutate(root):
            path = root / NAMES[-1] / "result.json"
            result = json.loads(path.read_text())
            result["rejection_pass"] = False
            path.write_text(json.dumps(result))
        code, result = self.run_case(mutate)
        self.assertEqual(code, 1)
        self.assertTrue(result["registered_journeys_same_pin"])
        self.assertFalse(result["registered_rejection_same_pin"])

    def test_policy_failure_or_missing_evidence_rejects_composite(self):
        for arm in (NAMES[0], NAMES[1], NAMES[-1]):
            for field, value in (("original_policy_criteria", {"AUTO-1d_approval_requested_only_where_required": "FAIL"}),
                                 ("approval_policy_observation", {})):
                def mutate(root):
                    path = root / arm / "result.json"
                    result = json.loads(path.read_text())
                    result[field] = value
                    path.write_text(json.dumps(result))
                code, result = self.run_case(mutate)
                self.assertEqual(code, 1)
                self.assertFalse(result["approval_policy_same_pin"])
                self.assertTrue(result["registered_journeys_same_pin"])
