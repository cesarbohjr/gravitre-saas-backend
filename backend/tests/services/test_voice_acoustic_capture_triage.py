"""Pure offline analysis contracts for explicit browser acoustic captures."""
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[3] / "scripts/analyze_voice_acoustic_capture.py"
spec = importlib.util.spec_from_file_location("acoustic_capture_triage", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def manifest(events):
    return {
        "schema": "gravitre.acoustic-acceptance.v1",
        "captured_audio_kind": "post_duck_browser_stream",
        "observations": [
            {"event": kind, "monotonic_ms": when,
             **({"state": state} if state is not None else {})}
            for kind, when, state in events
        ],
        "limits": {"observations_truncated": False},
    }


class AcousticTriageContracts(unittest.TestCase):
    def test_detects_distinct_candidate_signatures_not_quality_claims(self):
        rows = [
            ("context_state", 0, "running"),
            ("pcm_enqueue", 10, None),
            ("duck", 50, None),
            ("pcm_enqueue", 230, None),
            ("context_state", 275, "suspended"),
            ("unduck", 360, None),
            ("flush", 400, None),
        ]
        result = module.analyze(manifest(rows), audio=b"fixture")
        self.assertIn("long_client_pcm_arrival_gap__cause_unverified", result["candidate_signatures"])
        self.assertIn("sustained_duck__check_overlap_classification", result["candidate_signatures"])
        self.assertIn("audio_context_not_running__check_browser_output", result["candidate_signatures"])
        self.assertIn("flush_observed__correlate_stop_or_barge_in", result["candidate_signatures"])
        self.assertEqual(result["physical_speaker_quality"], "NOT_VERIFIED")
        self.assertEqual(result["independent_listening"], "NOT_RUN")
        self.assertEqual(len(result["audio_sha256"]), 64)

    def test_clean_stream_has_no_suspected_gap(self):
        result = module.analyze(manifest([
            ("pcm_enqueue", 0, None),
            ("pcm_enqueue", 40, None),
            ("pcm_enqueue", 80, None),
        ]))
        self.assertEqual(result["candidate_signatures"], [])
        self.assertEqual(result["maximum_pcm_arrival_gap_ms"], 40)
        self.assertIsNone(result["audio_sha256"])

    def test_flush_breaks_cross_reply_arrival_gap(self):
        result = module.analyze(manifest([
            ("pcm_enqueue", 10, None),
            ("flush", 25, None),
            ("pcm_enqueue", 1000, None),
        ]))
        self.assertNotIn("long_client_pcm_arrival_gap__cause_unverified", result["candidate_signatures"])

    def test_manifest_digest_binds_the_recording_to_its_timeline(self):
        sample = b"post-duck synthetic recording"
        capture = manifest([("pcm_enqueue", 0, None)])
        capture["audio_sha256"] = hashlib.sha256(sample).hexdigest()
        paired = module.analyze(capture, audio=sample)
        self.assertEqual(paired["audio_link_status"], "SHA256_MATCHED")
        self.assertEqual(paired["physical_speaker_quality"], "NOT_VERIFIED")
        self.assertEqual(module.analyze(capture)["audio_link_status"], "NOT_PROVIDED")
        with self.assertRaisesRegex(ValueError, "does not match"):
            module.analyze(capture, audio=b"wrong recording")

    def test_invalid_commitment_and_legacy_diagnostic_are_distinct(self):
        capture = manifest([("pcm_enqueue", 0, None)])
        self.assertEqual(module.analyze(capture, audio=b"legacy")["audio_link_status"],
                         "UNVERIFIED_LEGACY")
        for bad in (None, [], "abc", "G" * 64):
            capture["audio_sha256"] = bad
            with self.assertRaisesRegex(ValueError, "invalid capture audio digest"):
                module.analyze(capture)

    def test_cli_reports_truncated_prefix_without_full_session_maxima(self):
        capture = manifest([
            ("pcm_enqueue", 10, None), ("duck", 50, None),
            ("pcm_enqueue", 210, None), ("unduck", 360, None),
            ("duck", 370, None), ("context_state", 450, "running"),
        ])
        audio = b"local synthetic recording"
        capture.update(started_monotonic_ms=0, duration_ms=900,
                       audio_sha256=hashlib.sha256(audio).hexdigest())
        capture["limits"]["observations_truncated"] = True
        with tempfile.TemporaryDirectory() as tmp:
            timeline, recording, output = [
                Path(tmp) / name for name in ("capture.json", "capture.webm", "triage.json")
            ]
            timeline.write_text(json.dumps(capture))
            recording.write_bytes(audio)
            subprocess.run([sys.executable, str(SCRIPT), str(timeline),
                            "--audio", str(recording), "--output", str(output)],
                           check=True, capture_output=True, timeout=10)
            result = json.loads(output.read_text())
        self.assertEqual(result["audio_link_status"], "SHA256_MATCHED")
        self.assertEqual(result["observation_coverage"], "TRUNCATED_PREFIX")
        self.assertIsNone(result["maximum_pcm_arrival_gap_ms"])
        self.assertIsNone(result["maximum_duck_interval_ms"])
        self.assertEqual(result["observed_prefix_maximum_pcm_arrival_gap_ms"], 200)
        self.assertEqual(result["observed_prefix_maximum_closed_duck_interval_ms"], 310)
        self.assertEqual(result["open_duck_minimum_observed_ms"], 80)
        self.assertEqual(result["physical_speaker_quality"], "NOT_VERIFIED")

    def test_open_duck_uses_capture_stop_only_with_complete_timeline(self):
        capture = manifest([("duck", 120, None)])
        capture.update(started_monotonic_ms=100, duration_ms=400)
        result = module.analyze(capture)
        self.assertEqual(result["observation_coverage"], "COMPLETE_OBSERVATION_LOG")
        self.assertIsNone(result["maximum_duck_interval_ms"])
        self.assertEqual(result["open_duck_minimum_observed_ms"], 380)
        self.assertIn("sustained_duck__check_overlap_classification", result["candidate_signatures"])
        self.assertEqual(module.analyze(manifest([]))["observation_coverage"], "NO_OBSERVATIONS")

    def test_capture_window_and_audio_clock_are_validated(self):
        capture = manifest([("pcm_enqueue", 20, None), ("pcm_enqueue", 30, None)])
        capture.update(started_monotonic_ms=10, duration_ms=20)
        capture["observations"][0]["audio_context_s"] = 1
        capture["observations"][1]["audio_context_s"] = 1
        self.assertEqual(module.analyze(capture)["maximum_pcm_arrival_gap_ms"], 10)
        capture["observations"][1]["audio_context_s"] = 0.9
        with self.assertRaisesRegex(ValueError, "regressing AudioContext"):
            module.analyze(capture)
        capture["observations"][1]["audio_context_s"] = 1
        capture["duration_ms"] = 19
        with self.assertRaisesRegex(ValueError, "outside capture window"):
            module.analyze(capture)
        for bad in (None, True, -1, float("nan"), float("inf")):
            capture["duration_ms"] = bad
            with self.assertRaisesRegex(ValueError, "invalid capture window"):
                module.analyze(capture)

    def test_bad_limits_and_nonfinite_rebuffer_measurements_are_rejected(self):
        capture = manifest([("rebuffer", 10, None)])
        capture["observations"][0].update(rebuffer_events=1, rebuffer_ms=20)
        for bad in (None, [], {"observations_truncated": "false"}):
            capture["limits"] = bad
            with self.assertRaisesRegex(ValueError, "invalid observation limits"):
                module.analyze(capture)
        capture["limits"] = {"observations_truncated": False}
        for bad in (True, float("nan"), float("inf")):
            capture["observations"][0]["rebuffer_ms"] = bad
            with self.assertRaisesRegex(ValueError, "invalid rebuffer"):
                module.analyze(capture)

    def test_does_not_allow_bad_or_unbounded_manifest(self):
        with self.assertRaises(ValueError):
            module.analyze({"schema": "bad", "observations": []})
        with self.assertRaises(ValueError):
            module.analyze(manifest([("pcm_enqueue", 100, None), ("pcm_enqueue", 0, None)]))
        too_large = manifest([("pcm_enqueue", i, None) for i in range(12001)])
        with self.assertRaises(ValueError):
            module.analyze(too_large)


if __name__ == "__main__":
    unittest.main()
