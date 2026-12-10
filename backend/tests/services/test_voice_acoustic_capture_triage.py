"""Pure offline analysis contracts for explicit browser acoustic captures."""
import hashlib
import importlib.util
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
        "started_monotonic_ms": 0,
        "duration_ms": 2000,
        "audio_sha256": hashlib.sha256(b"fixture").hexdigest(),
        "observations": [
            {"event": kind, "monotonic_ms": when, "audio_context_s": when / 1000, "reply_id": 1,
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
            ("unduck", 360, None),
            ("context_state", 375, "suspended"),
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

    def test_audio_evidence_requires_matching_bytes(self):
        capture = manifest([])
        self.assertEqual(module.analyze(capture)["audio_pairing"], "timeline_only")
        self.assertEqual(module.analyze(capture, audio=b"fixture")["audio_pairing"], "checksum_matched")
        for audio in (b"", b"other"):
            with self.subTest(audio=audio), self.assertRaises(ValueError):
                module.analyze(capture, audio=audio)
        del capture["audio_sha256"]
        self.assertEqual(module.analyze(capture, audio=b"legacy")["audio_pairing"], "unbound_audio")

    def test_attribution_requires_identity_window_and_context_clock(self):
        for first, last, key in (("duck", "unduck", "maximum_duck_interval_ms"),
                                 ("pcm_enqueue", "pcm_enqueue", "maximum_pcm_arrival_gap_ms")):
            for case in ("valid", "later_reply", "missing_reply", "missing_clock", "backward_clock",
                         "before_start", "after_end", "unknown_window"):
                with self.subTest(metric=key, case=case):
                    capture = manifest([(first, 10, None), (last, 400, None)])
                    end = capture["observations"][-1]
                    if case == "later_reply":
                        end["reply_id"] = 2
                    elif case == "missing_reply":
                        del end["reply_id"]
                    elif case == "missing_clock":
                        del end["audio_context_s"]
                    elif case == "backward_clock":
                        end["audio_context_s"] = 0
                    elif case == "before_start":
                        capture["started_monotonic_ms"] = 20
                    elif case == "after_end":
                        capture["duration_ms"] = 399
                    elif case == "unknown_window":
                        del capture["duration_ms"]
                    self.assertEqual(module.analyze(capture)[key], 390 if case == "valid" else None)

    def test_duck_needs_explicit_same_playback_unduck(self):
        for boundary in ("flush", "server_reply_announced", "context_state"):
            capture = manifest([("duck", 10, None), (boundary, 100, "suspended"), ("unduck", 400, None)])
            if boundary == "server_reply_announced":
                capture["observations"][1]["reply_id"] = 2
            with self.subTest(boundary=boundary):
                self.assertIsNone(module.analyze(capture)["maximum_duck_interval_ms"])
        capture = manifest([("duck", 10, None), ("playback_started", 400, None)])
        self.assertIsNone(module.analyze(capture)["maximum_duck_interval_ms"])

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
