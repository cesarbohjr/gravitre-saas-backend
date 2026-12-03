"""The canonical manual Voice route must use the conversational baseline."""
import ast
import json
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "voice-duplex-guard"
PREFIX = "voice_duplex_guard__"


class MatchedVoiceBaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        code = (ROOT / "backend/app/services/pipecat_voice/pipeline.py").read_text()
        cls.baseline = next(
            ast.literal_eval(node.value)
            for node in ast.parse(code).body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name)
                    and target.id == "SAFE_LIVE_CONVERSATIONAL_TTS_MODEL"
                    for target in node.targets)
        )
        cls.source = json.loads(
            (ROOT / "docs/delivery/master-qa-workflow-source-contracts.json").read_text()
        )[SOURCE]
        cls.workflow = yaml.load(
            (ROOT / ".github/workflows/qa-06-voice.yml").read_text(), Loader=yaml.BaseLoader
        )
        cls.inputs = cls.workflow["on"]["workflow_dispatch"]["inputs"]
        cls.job = cls.workflow["jobs"][PREFIX + "live-candidate-browser"]

    def test_manual_dispatch_and_runtime_fallback_match_product(self):
        self.assertEqual(self.source["on"]["workflow_dispatch"]["inputs"]["live_model"]["default"],
                         self.baseline)
        model = self.inputs[PREFIX + "live_model"]
        self.assertEqual(model["default"], self.baseline)
        self.assertIn("eleven_v3", model["options"])
        self.assertNotEqual(model["default"], "eleven_v3")
        env = next(s["env"] for s in self.job["steps"]
                   if "VOICE_BROWSER_MODEL" in s.get("env", {}))
        self.assertEqual(env["VOICE_BROWSER_MODEL"],
                         "${{ inputs." + PREFIX + "live_model || '" + self.baseline + "' }}")

    def test_live_route_still_requires_manual_selection_and_explicit_candidate(self):
        condition = self.job["if"]
        self.assertIn("github.event_name == 'workflow_dispatch'", condition)
        self.assertIn("needs.dispatch_contract.result == 'success'", condition)
        self.assertIn("fromJSON(needs.dispatch_contract.outputs.selected)", condition)
        self.assertIn(SOURCE, condition)
        self.assertIn("inputs." + PREFIX + "live_candidate != ''", condition)
        self.assertNotIn("default", self.inputs[PREFIX + "live_candidate"])
