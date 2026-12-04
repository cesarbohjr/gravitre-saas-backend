import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET


SCRIPT = Path(__file__).resolve().parents[1] / "verify-voice-duplex-evidence.py"
spec = importlib.util.spec_from_file_location("voice_evidence", SCRIPT)
voice = importlib.util.module_from_spec(spec)
spec.loader.exec_module(voice)


class EvidenceContract(unittest.TestCase):
    SHA = "0123456789abcdef" * 2 + "01234567"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "source-sha.txt").write_text(self.SHA + "\n")
        self.write_suite("cancellation", ["shadow"])
        self.write_suite("pcm", ["queue"])
        self.write_suite("browser", sorted(voice.BROWSER_CASES))
        self.results = dict.fromkeys(voice.SUITES, "success")

    def write_suite(self, suite, names, problem=None):
        tests = ET.Element("testsuite")
        for name in names:
            case = ET.SubElement(tests, "testcase", classname="spec", name=name)
            if problem:
                ET.SubElement(case, problem)
        ET.ElementTree(tests).write(self.root / f"{suite}.xml")

    def evidence(self, checked_sha=None):
        return voice.manifest(self.root, self.SHA, checked_sha or self.SHA, self.results, "1", "1")

    def test_exact_complete_baseline(self):
        data = self.evidence()
        self.assertTrue(data["passed"])
        self.assertEqual(len(data["sha256"]), 4)
        self.assertEqual(data["live_certification"], "NOT RUN")
        self.assertEqual(data["full_voice_matrix"], "NOT RUN")

    def test_rejects_wrong_checkout_and_wrong_recorded_source(self):
        self.assertFalse(self.evidence("b" * 40)["passed"])
        (self.root / "source-sha.txt").write_text("b" * 40)
        self.assertFalse(self.evidence()["passed"])

    def test_rejects_missing_wrong_or_duplicate_browser_scenario(self):
        for titles in ([], ["other"], [min(voice.BROWSER_CASES)] * 2):
            with self.subTest(titles=titles):
                self.write_suite("browser", titles)
                self.assertFalse(self.evidence()["passed"])

    def test_rejects_skip_error_failure_and_incomplete_artifacts(self):
        for item in ("error", "failure", "skipped"):
            self.write_suite("pcm", ["queue"], item)
            self.assertFalse(self.evidence()["passed"])
        (self.root / "pcm.xml").unlink()
        self.assertFalse(self.evidence()["passed"])

    def test_rejects_skipped_step_even_with_passing_reports(self):
        self.results["browser"] = "skipped"
        self.assertFalse(self.evidence()["passed"])


    def test_canonical_job_has_no_secret_or_paid_path(self):
        contracts = SCRIPT.parents[1] / "docs/delivery/master-qa-workflow-source-contracts.json"
        job = json.loads(contracts.read_text())["voice-duplex-guard"]["jobs"]["voice-duplex"]
        self.assertNotIn("secrets.", json.dumps(job))
        self.assertNotIn("environment", job)
        env = job["env"]
        for flag in ("VOICE_MATCHED_LIVE", "VOICE_BROWSER_LIVE_PROVIDER", "VOICE_BROWSER_LIVE_FLUX"):
            self.assertEqual(env[flag], "0")
        for key in ("ELEVENLABS_API_KEY", "DEEPGRAM_API_KEY"):
            self.assertEqual(env[key], "")
        self.assertFalse(job["steps"][0]["with"]["persist-credentials"])
        steps = {step.get("id"): step for step in job["steps"]}
        self.assertIn("matched live playback evidence", steps["browser"]["run"])
