"""Offline guard for the isolated browser acceptance model selection."""
import ast
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]


class MatchedVoiceBaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workflow = ROOT / ".github/workflows/voice-duplex-guard.yml"
        cls.workflow = yaml.load(workflow.read_text(), Loader=yaml.BaseLoader)
        cls.input = cls.workflow["on"]["workflow_dispatch"]["inputs"]["live_model"]
        cls.job = cls.workflow["jobs"]["live-candidate-browser"]

    def test_dispatch_default_matches_conversational_product_baseline(self):
        source = (ROOT / "backend/app/services/pipecat_voice/pipeline.py").read_text()
        assignments = [node for node in ast.parse(source).body if isinstance(node, ast.Assign)]
        product_baseline = next(
            ast.literal_eval(node.value) for node in assignments
            if any(isinstance(t, ast.Name) and t.id == "SAFE_LIVE_CONVERSATIONAL_TTS_MODEL" for t in node.targets)
        )
        self.assertEqual(self.input["default"], product_baseline)
        steps = self.job["steps"]
        model = next(step["env"]["VOICE_BROWSER_MODEL"] for step in steps if "VOICE_BROWSER_MODEL" in step.get("env", {}))
        self.assertEqual(model, "${{ inputs.live_model || '" + product_baseline + "' }}")

    def test_dialogue_experiment_remains_explicit_and_live_job_opt_in(self):
        self.assertIn("eleven_v3", self.input["options"])
        self.assertNotEqual(self.input["default"], "eleven_v3")
        self.assertIn("inputs.matched_live", self.job["if"])
        self.assertIn("[voice-matched-live]", self.job["if"])
        self.assertEqual(self.workflow["on"]["workflow_dispatch"]["inputs"]["matched_live"]["default"], "false")
