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


class StackIdentityTests(unittest.TestCase):
    """Actual command construction and strict result parsing; no Docker or DB in this unit suite."""
    def probe(self, *, responses=None, override=None, config=None, artifact="m1-unattended-crash"):
        import os
        import subprocess
        from unittest.mock import patch
        from types import SimpleNamespace
        fn = runpy.run_path(str(Path(__file__).with_name("m1-isolated-evidence.py")))["stack_identity"]
        identity = "c"*64
        environment = {"RUNNER_ENVIRONMENT": "github-hosted", "GITHUB_REF": "refs/heads/development",
                       "GITHUB_SHA": SHA, "GITHUB_RUN_ID": "123456", "GITHUB_RUN_ATTEMPT": "2"}
        environment.update(override or {})
        data = {"API_URL": "http://127.0.0.1:54321", "DB_URL": "postgresql://local@127.0.0.1:54322/postgres"}
        data.update(config or {})
        values = responses if responses is not None else [identity+" true", "7546827486428201045", identity+" true"]
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "config.json"
            path.write_text(json.dumps(data))
            output = io.StringIO()
            with patch.dict(os.environ, environment, clear=True), patch.object(
                subprocess, "run", side_effect=[x if isinstance(x, Exception) else SimpleNamespace(stdout=x+"\n") for x in values]
            ) as mocked, contextlib.redirect_stdout(output):
                fn(path, SHA, TREE, artifact)
            return json.loads(output.getvalue()), mocked.call_args_list

    def test_actual_read_only_inspection_and_redaction(self):
        row, calls = self.probe()
        self.assertEqual(row["schema"], 1)
        self.assertEqual(row["candidate"], SHA)
        self.assertEqual(row["tree"], TREE)
        self.assertEqual(row["run_id"], "123456")
        self.assertEqual(row["attempt"], 2)
        self.assertEqual(row["artifact"], "m1-unattended-crash")
        self.assertNotEqual(row["container_digest"], "c"*64)
        self.assertNotIn("7546827486428201045", json.dumps(row))
        self.assertNotEqual(row["cluster_digest"], row["container_digest"])
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0].args[0], calls[2].args[0])
        self.assertEqual(calls[1].args[0][:5], ["docker","exec","-e","PGOPTIONS=-cdefault_transaction_read_only=on","c"*64])
        self.assertEqual(calls[1].args[0][-1], "SELECT system_identifier::text FROM pg_control_system()")
        self.assertTrue(all(c.kwargs["check"] and c.kwargs["capture_output"] and c.kwargs["timeout"] == 20 for c in calls))

    def test_original_update_control_has_same_strict_stack_proof(self):
        row, calls = self.probe(artifact="m1-unattended-update-approve")
        self.assertEqual(row["artifact"], "m1-unattended-update-approve")
        self.assertEqual(row["candidate"], SHA)
        self.assertEqual(len(calls), 3)
        with self.assertRaises(SystemExit):
            self.probe(artifact="m1-unattended-update-approve", override={"GITHUB_REF":"refs/heads/main"}, responses=[])
        with self.assertRaises(SystemExit):
            self.probe(artifact="m1-unattended-update-crash", responses=[])

    def test_original_update_recover_has_same_strict_stack_proof(self):
        row, calls = self.probe(artifact="m1-unattended-update-recover")
        self.assertEqual(row["artifact"], "m1-unattended-update-recover")
        self.assertEqual(row["candidate"], SHA)
        self.assertEqual(len(calls), 3)
        with self.assertRaises(SystemExit):
            self.probe(artifact="m1-unattended-update-recover", override={"GITHUB_REF":"refs/heads/main"}, responses=[])

    def test_dated_update_has_explicit_strict_stack_identity(self):
        row, calls = self.probe(artifact="m1-unattended-update-dated")
        self.assertEqual(row["artifact"], "m1-unattended-update-dated")
        self.assertEqual(row["candidate"], SHA)
        self.assertEqual(len(calls), 3)
        with self.assertRaises(SystemExit):
            self.probe(artifact="m1-unattended-update-dated", override={"GITHUB_REF":"refs/heads/main"}, responses=[])
        with self.assertRaises(SystemExit):
            self.probe(artifact="m1-unattended-update-dated-extra", responses=[])

    def test_stability_and_independent_identity(self):
        first, _ = self.probe()
        again, _ = self.probe()
        self.assertEqual(first, again)
        new_container, _ = self.probe(responses=["d"*64+" true", "7546827486428201045", "d"*64+" true"])
        self.assertNotEqual(first["container_digest"], new_container["container_digest"])
        self.assertEqual(first["cluster_digest"], new_container["cluster_digest"])
        new_cluster, _ = self.probe(responses=["c"*64+" true", "7546827486428201046", "c"*64+" true"])
        self.assertNotEqual(first["cluster_digest"], new_cluster["cluster_digest"])

    def test_refuses_non_hosted_or_nondisposable_context(self):
        for override in ({"RUNNER_ENVIRONMENT":"self-hosted"}, {"GITHUB_REF":"refs/heads/main"},
                         {"GITHUB_SHA":"e"*40}, {"GITHUB_RUN_ID":""}, {"GITHUB_RUN_ATTEMPT":"0"}):
            with self.subTest(override=override), self.assertRaises(SystemExit):
                self.probe(override=override, responses=[])
        with self.assertRaises(SystemExit):
            self.probe(config={"API_URL":"https://example.invalid"}, responses=[])
        with self.assertRaises(SystemExit):
            self.probe(artifact="unregistered", responses=[])

    def test_refuses_container_not_running_replaced_or_invalid_cluster(self):
        import subprocess
        for responses in (
            ["c"*64+" false"],
            ["invalid true"],
            ["c"*64+" true", "0"],
            ["c"*64+" true", "18446744073709551616"],
            ["c"*64+" true", "123\n456"],
            ["c"*64+" true", "7546827486428201045", "d"*64+" true"],
            [subprocess.CalledProcessError(1, "docker")],
        ):
            with self.subTest(responses=responses), self.assertRaises(SystemExit):
                self.probe(responses=responses)

