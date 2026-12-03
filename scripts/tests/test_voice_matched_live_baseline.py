"""Offline guard for the isolated browser acceptance model selection."""
import ast
from pathlib import Path
import subprocess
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
        self.assertEqual(self.job["if"], "${{ github.event_name == 'workflow_dispatch' && "
                         "(inputs.matched_live || inputs.live_candidate != '') }}")
        self.assertEqual(self.job["environment"], "acceptance")
        self.assertNotIn("github.event.head_commit", (ROOT / ".github/workflows/voice-duplex-guard.yml").read_text())
        self.assertEqual(self.workflow["on"]["workflow_dispatch"]["inputs"]["matched_live"]["default"], "false")


    def test_preflight_applies_to_every_live_attempt_without_echoing_configuration(self):
        step = next(s for s in self.job["steps"] if s.get("name") == "Check isolated provider configuration")
        self.assertNotIn("if", step)
        self.assertEqual(step["env"]["MATCHED_LIVE"], "${{ inputs.matched_live && '1' || '0' }}")
        base = {"MATCHED_LIVE": "1", "ACCEPTANCE_VOICE": "fixture-voice-sentinel",
                "ACCEPTANCE_EL": "fixture-eleven-sentinel", "ACCEPTANCE_DG": "fixture-flux-sentinel"}
        for matched, missing, expected in [
            ("1", None, None),
            ("0", "ACCEPTANCE_DG", None),
            ("1", "ACCEPTANCE_DG", "ACCEPTANCE_DEEPGRAM_API_KEY"),
            ("0", "ACCEPTANCE_EL", "ACCEPTANCE_ELEVENLABS_API_KEY"),
            ("1", "ACCEPTANCE_EL", "ACCEPTANCE_ELEVENLABS_API_KEY"),
            ("0", "ACCEPTANCE_VOICE", "ACCEPTANCE_ELEVENLABS_VOICE_ID"),
            ("1", "ACCEPTANCE_VOICE", "ACCEPTANCE_ELEVENLABS_VOICE_ID"),
        ]:
            with self.subTest(matched=matched, missing=missing):
                env = base | {"MATCHED_LIVE": matched}
                if missing:
                    env[missing] = ""
                out = subprocess.run(["/bin/bash", "-e", "-c", step["run"]],
                                     env=env, capture_output=True, text=True, check=False)
                self.assertEqual(out.returncode, int(expected is not None))
                if expected:
                    self.assertIn(expected, out.stdout)
                self.assertNotIn("sentinel", out.stdout + out.stderr)

    def test_matched_runner_uses_the_native_reference_requirements_before_browser(self):
        install = next(s for s in self.job["steps"] if s.get("name") == "Install isolated harness dependencies")
        self.assertIn('install_voice_acceptance_dependencies.sh "$MATCHED_LIVE"', install["run"])
        selector = (ROOT / "backend/tests/e2e/install_voice_acceptance_dependencies.sh").read_text()
        self.assertIn("1) reqs+=(-r backend/requirements-voice-reference.txt)", selector)
        self.assertIn('0) ;;', selector)
        browser = next(s for s in self.job["steps"] if s.get("name") == "Verify actual candidate browser journey")
        run = browser["run"]
        self.assertLess(run.index("generate_matched_voice_fixtures"), run.index("check_matched_voice_runtime"))
        self.assertLess(run.index("check_matched_voice_runtime"), run.index("npx playwright test"))
