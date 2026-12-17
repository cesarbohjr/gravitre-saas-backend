"""Offline proof that the registered S1 evidence reducer refuses missing or mismatched claims."""
import contextlib
import io
import json
import runpy
import tempfile
import unittest
from pathlib import Path

summary = runpy.run_path(str(Path(__file__).with_name("m1-isolated-evidence.py")))["summary"]
SHA, TREE, MIGRATIONS, INVENTORY = "a"*40, "b"*40, "c"*40, "d"*64
BASE = {
    "A0_frozen_sla_scope", "A1_one_run_separately_approved", "A2_one_confirmed_effect",
    "A3_one_durable_receipt", "A4_actioned_bound_to_receipt_action", "A4_frozen_sla_no_nexus",
    "A5_independent_measurement_bound", "A6_no_duplicate_credit", "A7_no_unbound_credit",
    "A8_recovery_scenario", "A8_replay_identical", "A8_replay_evidence", "A9_measurement_source_matches_write",
}
RESTART = {"A8_restart_evidence", "A8_install_retry_evidence", "A8_reinstall_evidence"}


class S1ReducerTests(unittest.TestCase):
    def reduce(self, scenario="clean", *, missing=None, failed=None, readback=None, substitutes=None,
               sha=SHA, migration_tree=MIGRATIONS, inventory_hash=INVENTORY, denied="0", code="0"):
        names = BASE | (RESTART if scenario == "restart_reinstall" else set())
        gates = {name: {"pass": name != failed} for name in names if name != missing}
        data = {"recovery": {"scenario": scenario}, "nexus": {"model_calls": 0, "attestations": 0},
                "selftest_switches": []}
        data.update(readback or {})
        verdict = {"assertions_pass": True, "assertions": gates,
                   "diagnostic_substitutes": {"parts": substitutes if substitutes is not None else []}}
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            (root / "journey.json").write_text(json.dumps([{"checkpoint_9b_sla_verdict": verdict}]))
            (root / "readback.json").write_text(json.dumps(data))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                summary(root, scenario, sha, TREE, code, denied, None, migration_tree, inventory_hash)
            return json.loads(out.getvalue())

    def test_both_original_scenarios(self):
        for scenario in ("clean", "restart_reinstall"):
            with self.subTest(scenario=scenario):
                result = self.reduce(scenario)
                self.assertTrue(result["scenario_pass"])
                self.assertFalse(result["m1_certified"])

    def test_every_required_gate_is_mandatory(self):
        for gate in BASE | RESTART:
            with self.subTest(gate=gate):
                self.assertFalse(self.reduce("restart_reinstall", missing=gate)["scenario_pass"])
                self.assertFalse(self.reduce("restart_reinstall", failed=gate)["scenario_pass"])

    def test_other_invariants_fail_closed(self):
        for kw in ({"sha": "stale"}, {"migration_tree": None}, {"inventory_hash": "bad"},
                   {"denied": "1"}, {"code": "1"}, {"substitutes": ["verification"]},
                   {"readback": {"nexus": {"model_calls": False, "attestations": 0}}},
                   {"readback": {"nexus": {"model_calls": 0}}},
                   {"readback": {"selftest_switches": None}}, {"readback": {"recovery": {"scenario": "restart"}}}):
            with self.subTest(kw=kw):
                self.assertFalse(self.reduce(**kw)["scenario_pass"])
