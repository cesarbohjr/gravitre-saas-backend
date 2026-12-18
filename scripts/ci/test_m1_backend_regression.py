"""No-network tests of the full-inventory reducer and MSP identity contract."""
import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HERE = Path(__file__).resolve().parent
SHARD = load_module("m1_backend_regression", HERE / "m1-backend-regression-shard.py")
PLUGIN = load_module("msp_nodeids",
                     HERE.parent.parent / "backend/tests/integration/msp_qualification_nodeids.py")
COMMIT, TREE, MIGRATION = "a" * 40, "b" * 40, "c" * 40
COUNT = 361


class FullInventoryTests(unittest.TestCase):
    def setUp(self):
        self.expected = {module: [SHARD.digest(f"{module}::test_real")]
                         for module in sorted(SHARD.MSP_STACK_MODULES)}
        self.cases = [{"file": module, "case_id": ids[0], "status": "passed"}
                      for module, ids in self.expected.items()]
        # The dedicated job also runs these original unit and PG modules.
        for module in ("tests/db/test_atomic_workspace_creation_pg.py",
                       "tests/integration/test_msp_local_config.py"):
            self.cases.append({"file": module, "case_id": SHARD.digest(f"{module}::test_original"),
                               "status": "passed"})
        self.msp = {
            "candidate": COMMIT, "tree": TREE, "migration_tree": MIGRATION, "migration_count": COUNT,
            "seed_exit": 0, "pytest_exit": 0, "denied_ipv4_packets": 0, "denied_ipv6_packets": 0,
            "passed": True, "unexpected_tests": False, "cases": self.cases,
            "per_file": {case["file"]: {"passed": 1, "nonpassing": 0} for case in self.cases},
        }
        self.assigned = [[SHARD.digest(f"test:shard:{n}")] for n in range(SHARD.SHARD_COUNT)]
        all_ids = [i for ids in self.assigned + list(self.expected.values()) for i in ids]
        all_ids.extend(map(SHARD.digest, SHARD.PROVIDER_NODES))
        self.provider = dict(candidate=COMMIT, tree=TREE, sandbox_tests="PASS",
                             required_variables=19, missing_variable_names=[], blockers=[],
                             pytest_exit=0, blocked_outbound_attempts=0, exact_census=True,
                             collected=4, skips=0, failures=0, passed=sorted(SHARD.SANDBOX["TESTS"]),
                             m1_certified=False)
        self.shards = [{
            "checkout": COMMIT, "tree": TREE, "index": i, "total": SHARD.SHARD_COUNT,
            "collected": len(all_ids), "collection_hash": SHARD.digest("\n".join(sorted(all_ids))),
            "assigned": ids, "executed": len(ids), "executed_ids": ids[:], "msp_assigned": copy.deepcopy(self.expected),
            "errors": [], "skipped": 0, "skipped_cases": [], "exit": 0,
        } for i, ids in enumerate(self.assigned)]

    def verify(self, shards=None, msp=True, deferred=False):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for n, shard in enumerate(self.shards if shards is None else shards):
                p = root / str(n) / "backend-shard.json"
                p.parent.mkdir()
                p.write_text(json.dumps(shard))
            if msp:
                p = root / "msp-qualification-result/msp-qualification-result.json"
                p.parent.mkdir()
                p.write_text(json.dumps(self.msp))
            if self.provider:
                p = root / "m1-dedicated-provider-sandbox-proof/result.json"
                p.parent.mkdir()
                p.write_text(json.dumps(self.provider))
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                rc = SHARD.verify(root, COMMIT, TREE, SHARD.SHARD_COUNT, MIGRATION, COUNT, provider_deferred=deferred)
            return rc, json.loads(stream.getvalue())

    def test_exact_union_passes_but_never_certifies_m1(self):
        rc, result = self.verify()
        self.assertEqual(rc, 0)
        self.assertEqual(result["tests"], 19)
        self.assertEqual(result["msp_assigned"], 5)
        self.assertTrue(result["passed"])
        self.assertFalse(result["m1_certified"])

    def test_requires_exact_same_build_provider_proof(self):
        for k, v in dict(candidate=TREE, tree=COMMIT, sandbox_tests="NOT_RUN",
                         blocked_outbound_attempts=1, pytest_exit=1, skips=1,
                         passed=["wrong"] * 4, exact_census=False, failures=1).items():
            with self.subTest(key=k), patch.dict(self.provider, {k: v}):
                self.assertEqual(self.verify()[0], 1)
        self.provider = None
        self.assertEqual(self.verify()[0], 1)

    def test_explicit_deferral_qualifies_only_engineering(self):
        self.provider = None
        with TemporaryDirectory() as tmp:
            summary = Path(tmp) / "summary"
            with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}):
                rc, report = self.verify(deferred=True)
            self.assertIn("M1 certification: OPEN", summary.read_text())
        self.assertEqual(rc, 0)
        self.assertEqual(report["engineering_inventory_status"], "ENGINEERING_QUALIFIED")
        self.assertEqual(report["provider_status"], "DEFERRED")
        self.assertEqual(report["provider_cases"], sorted(SHARD.PROVIDER_NODES))
        for key in ("passed", "provider_exact_passed", "production_accepted", "m1_certified"):
            self.assertFalse(report[key])
        self.assertEqual(self.verify(msp=False, deferred=True)[0], 1)
        self.shards[0]["skipped"] = 1
        self.assertEqual(self.verify(deferred=True)[0], 1)

    def test_deferred_mode_refuses_unexpected_provider_artifact(self):
        rc, report = self.verify(deferred=True)
        self.assertEqual((rc, report["provider_status"]), (1, "CONFLICT"))
        self.provider["skips"] = 1
        self.assertEqual(self.verify(deferred=True)[0], 1)

    def test_missing_msp_or_shard_is_failure(self):
        self.assertEqual(self.verify(msp=False)[0], 1)
        rc, result = self.verify(self.shards[:-1])
        self.assertEqual(rc, 1)
        self.assertEqual(result["missing_shards"], [9])

    def test_prior_pin_migration_and_egress_rejected(self):
        for key, value in (("candidate", "d" * 40), ("tree", "d" * 40),
                           ("migration_tree", "d" * 40), ("migration_count", COUNT - 1),
                           ("seed_exit", 1), ("pytest_exit", 5), ("denied_ipv4_packets", 1),
                           ("denied_ipv6_packets", 1), ("passed", False), ("unexpected_tests", True)):
            with self.subTest(key=key):
                old = self.msp[key]
                self.msp[key] = value
                self.assertEqual(self.verify()[0], 1)
                self.msp[key] = old

    def test_same_count_substituted_or_duplicate_id_is_not_evidence(self):
        original = self.cases[0]["case_id"]
        for cid in (SHARD.digest("another test"), self.cases[1]["case_id"], None):
            with self.subTest(cid=cid):
                self.cases[0]["case_id"] = cid
                self.assertEqual(self.verify()[0], 1)
        self.cases[0]["case_id"] = original
        self.cases[0]["status"] = "skipped"
        self.assertEqual(self.verify()[0], 1)

    def test_msp_extra_or_missing_case_rejected(self):
        case = self.cases.pop(0)
        self.assertEqual(self.verify()[0], 1)
        self.cases.insert(0, case)
        self.cases.append({"file": case["file"], "case_id": SHARD.digest("extra"), "status": "passed"})
        self.msp["per_file"][case["file"]]["passed"] += 1
        self.assertEqual(self.verify()[0], 1)

    def test_missing_additional_registered_msp_module_rejected(self):
        case = self.cases.pop()
        del self.msp["per_file"][case["file"]]
        self.assertEqual(self.verify()[0], 1)

    def test_general_identity_and_skip_not_waived(self):
        for key, value in (("executed_ids", [SHARD.digest("substituted")]), ("skipped", 1),
                           ("errors", [{"test": "failure"}]), ("tree", "d" * 40),
                           ("msp_assigned", {})):
            with self.subTest(key=key):
                shards = copy.deepcopy(self.shards)
                shards[1][key] = value
                self.assertEqual(self.verify(shards)[0], 1)

    def test_duplicate_assignment_across_partitions_rejected(self):
        shards = copy.deepcopy(self.shards)
        ids = [self.assigned[0][0]]
        shards[1]["assigned"] = ids
        shards[1]["executed_ids"] = ids
        self.assertEqual(self.verify(shards)[0], 1)

    def test_only_prior_timed_out_buckets_split(self):
        covered = set()
        for i in range(1000):
            module = f"tests/test_synthetic_{i}.py"
            old = int(SHARD.digest(module)[:8], 16) % 8
            new = SHARD.module_shard(module)
            self.assertIn(new, {old, 8} if old == 2 else {old, 9} if old == 6 else {old})
            covered.add(new)
        self.assertEqual(covered, set(range(10)))

    def test_full_collection_keeps_msp_ids_in_inventory_and_not_general(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {"M1_CANDIDATE": COMMIT, "M1_TREE": TREE}):
            msp = next(iter(self.expected))
            ordinary = "tests/test_synthetic.py"
            plugin = SHARD.RegressionShard(SHARD.module_shard(ordinary), SHARD.SHARD_COUNT,
                                           Path(directory) / "progress.json")
            items = [SimpleNamespace(nodeid=f"{module}::test_real") for module in (msp, ordinary)]
            items.extend(SimpleNamespace(nodeid=n) for n in SHARD.PROVIDER_NODES)
            discarded = []
            config = SimpleNamespace(hook=SimpleNamespace(pytest_deselected=lambda items: discarded.extend(items)))
            plugin.pytest_collection_modifyitems(config, items)
            self.assertEqual(len(plugin.inventory), 6)
            self.assertEqual(plugin.msp_assigned[msp], self.expected[msp])
            self.assertEqual(plugin.selected, [SHARD.digest(f"{ordinary}::test_real")])
            self.assertEqual(len(discarded), 5)
            item = items[0]
            plugin.pytest_runtest_logstart(item.nodeid, None)
            progress = json.loads(plugin.progress.read_text())
            self.assertEqual(progress["case_id"], plugin.selected[0])
            self.assertEqual(progress["phase"], "running")
            plugin.pytest_runtest_logfinish(item.nodeid, None)
            self.assertEqual(plugin.executed, plugin.selected)
            self.assertEqual(json.loads(plugin.progress.read_text())["completed"], 1)

    def test_msp_plugin_records_exact_nodeid_not_junit_name(self):
        item = SimpleNamespace(nodeid="tests/integration/test_msp.py::TestGroup::test_case[tenant-a]",
                               user_properties=[])
        PLUGIN.pytest_collection_modifyitems([item])
        self.assertEqual(item.user_properties, [("m1_nodeid_sha256", SHARD.digest(item.nodeid))])


if __name__ == "__main__":
    unittest.main()
