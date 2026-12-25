"""Offline adapter regressions against the pinned harness. Synthetic inputs certify nothing."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
import m1_pinned_shared_path as adapter

CANDIDATE = Path(os.environ.get("M1_CANDIDATE_ROOT") or Path(__file__).resolve().parents[2])
UNATTENDED = CANDIDATE / adapter.UNATTENDED


def git(ref):
    return subprocess.check_output(["git", "-C", str(CANDIDATE), "rev-parse", ref], text=True).strip()


class SharedPathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spine = adapter.load_spine(CANDIDATE)
        cls.commit, cls.tree = git("HEAD"), git("HEAD^{tree}")
        cls.paired = subprocess.check_output(
            [sys.executable, "-I", str(CANDIDATE / "scripts/ci/m1-create-crash/trace.py"), "runner"],
            text=True, env={**os.environ, "UNATTENDED_ARM": "crash"})
        cls.source = (UNATTENDED / "spine_trace.py").read_text()

    def test_runner_moves_only_tracing_to_the_crash_arm(self):
        changed = adapter.runner(self.paired)
        before, after = self.paired.splitlines(), changed.splitlines()
        self.assertEqual(len(before), len(after))
        self.assertEqual(sum(a != b for a, b in zip(before, after)), 5)
        subprocess.run(["bash", "-n"], input=changed, text=True, check=True)
        with self.assertRaises(ValueError):
            adapter.runner(changed)

    def test_tracer_changes_only_action_scenario_and_credit_caller(self):
        changed = adapter.tracer(self.source)
        before, after = self.source.splitlines(), changed.splitlines()
        self.assertEqual(len(before), len(after))
        self.assertEqual(sum(a != b for a, b in zip(before, after)), 3)
        self.assertNotIn("hubspot.deals.update", changed)
        with self.assertRaises(ValueError):
            adapter.tracer(changed)

    def test_harness_credit_call_is_not_product_evidence(self):
        objective, org, run = (f"00000000-0000-0000-0000-00000000000{i}" for i in (1, 2, 3))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            backend, hook, traces = root / "backend", root / "hook", root / "traces"
            services = backend / "app/services"
            for path in (services, hook, traces):
                path.mkdir(parents=True)
            (hook / "sitecustomize.py").write_text(adapter.tracer(self.source))
            (services / "objective_outcome_receipts.py").write_text(
                "def credit_objective_results(rows, objective_id):\n    return {}\n")
            (services / "objective_capability_composer.py").write_text(
                "from app.services.objective_outcome_receipts import credit_objective_results\n"
                "def progress(rows, objective_id):\n    return credit_objective_results(rows, objective_id)\n")
            row = {"org_id": org, "workflow_run_id": run, "metadata": {"objective_id": objective}}
            for module, call, seen in (("objective_outcome_receipts", "credit_objective_results", False),
                                       ("objective_capability_composer", "progress", True)):
                with self.subTest(caller=module):
                    subprocess.run([sys.executable, "-c",
                        f"from app.services.{module} import {call}\n{call}([{row!r}], {objective!r})\n"],
                        check=True, env={"PATH": os.environ["PATH"], "PYTHONPATH": f"{hook}:{backend}",
                                         "M1_SPINE_BACKEND": str(backend), "M1_SPINE_TRACE_DIR": str(traces)})
                    events = [json.loads(line) for f in traces.iterdir() for line in f.read_text().splitlines()]
                    self.assertFalse(any("error" in event for event in events))
                    self.assertEqual(any(e["stage"] == "objective_credit" for e in events), seen)

    def grade(self, mutate=lambda reports, available: None):
        digests = self.spine.pinned_sources(self.commit, self.tree)
        reports = {name: dict(schema=1, scenario=scenario, candidate=self.commit, tree=self.tree,
                              checks=dict.fromkeys(self.spine.SITES, True), all_stages=True,
                              source_digests={k: digests[v[0]] for k, v in self.spine.SITES.items()})
                   for name, scenario in adapter.PROOFS}
        available = dict(scope="freshservice-create-only", candidate=self.commit, tree=self.tree,
                         run_id="9", attempt="1", checks={"same_attempt": True})
        mutate(reports, available)
        with tempfile.TemporaryDirectory() as root:
            for name, report in reports.items():
                (Path(root) / name).mkdir()
                (Path(root) / name / "spine-proof.json").write_text(json.dumps(report))
            return adapter.compare(self.spine, root, available, self.commit, self.tree, "9", "1")

    def test_complete_pair_passes_without_certification(self):
        report = self.grade()
        self.assertTrue(report["shared_runtime_path_observed"])
        self.assertFalse(any(v for k, v in report.items() if k.endswith("_certified")))

    def test_missing_foreign_or_mismatched_evidence_fails(self):
        def missing_stage(reports, _):
            report = reports["m1-unattended-crash"]
            report["checks"]["committed_receipt"] = report["all_stages"] = False
            del report["source_digests"]["committed_receipt"]
        for name, mutate in {
            "missing stage": missing_stage,
            "missing journey": lambda r, a: r.pop("m1-signed-in-clean"),
            "held scenario": lambda r, a: r["m1-unattended-crash"].update(scenario="s2-dated"),
            "other build": lambda r, a: r["m1-signed-in-clean"].update(candidate="0" * 40),
            "other source": lambda r, a: r["m1-unattended-crash"]["source_digests"].update(plan="0" * 64),
            "other run": lambda r, a: a.update(run_id="8"),
            "other attempt": lambda r, a: a.update(attempt="2"),
            "failed journey": lambda r, a: a.update(checks={"same_attempt": False}),
            "no journeys": lambda r, a: a.clear(),
        }.items():
            with self.subTest(name):
                self.assertFalse(self.grade(mutate)["shared_runtime_path_observed"])


if __name__ == "__main__":
    unittest.main()
