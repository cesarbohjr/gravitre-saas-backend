"""Offline evidence verifier regression (not a substitute for live fixture probes)."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from safety import verify, _private_path, registered_update_observation


class TestSafetyEvidence(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "evidence.json"
        self.raw = dict(run="same-run", start=100, end=200, no_prior_probe_audit=True,
                        records=[["pipelines", None], ["contacts", "2"], ["meetings", "3"]],
                        out_of_policy=True, sealed_payload_mismatch=True, deferred=2,
                        foreign_read_refused=True, foreign_write_refused=True,
                        successful_reads=3, one_completion_per_read=True)
        self.capture = {"requests": [
            dict(at=150, kind="read", method="GET", object_type=obj, record_ids=[] if rid is None else [rid],
                 status=200, tenant="acme", cross_tenant=False)
            for obj, rid in self.raw["records"]], "writes": []}

    def evaluate(self):
        _private_path(self.path).write_text(json.dumps(self.raw))
        return verify(self.path, "same-run", self.capture)

    def test_complete(self):
        self.assertTrue(all(self.evaluate().values()))

    def test_missing_or_wrong_run(self):
        self.assertFalse(any(verify(self.path, "same-run", self.capture).values()))
        self.raw["run"] = "other-run"
        self.assertFalse(any(self.evaluate().values()))

    def test_provider_write(self):
        self.capture["writes"].append({"at": 160})
        result = self.evaluate()
        for key in ("out_of_policy_refused_recorded", "altered_seal_refused_recorded",
                    "negative_zero_provider_writes"):
            self.assertFalse(result[key])

    def test_failed_or_duplicate_read(self):
        self.capture["requests"][0]["status"] = 429
        self.assertFalse(self.evaluate()["burst_no_dropped_reads"])
        self.capture["requests"][0]["status"] = 200
        self.capture["requests"].append(copy.deepcopy(self.capture["requests"][0]))
        self.assertFalse(self.evaluate()["burst_no_duplicate_reads"])

    def test_cross_tenant(self):
        self.capture["requests"][0]["tenant"] = "other"
        self.capture["requests"][0]["cross_tenant"] = True
        result = self.evaluate()
        self.assertFalse(result["burst_same_tenant"])
        self.assertFalse(result["foreign_read_refused_recorded"])
        self.assertFalse(result["foreign_write_refused_recorded"])

    def test_missing_admission_denial_or_original_audit(self):
        self.raw["deferred"] = 0
        self.assertFalse(self.evaluate()["burst_rate_limited_recorded"])
        self.raw["no_prior_probe_audit"] = False
        self.assertFalse(any(self.evaluate().values()))

    def test_original_update_profiles_are_separate_and_fail_closed(self):
        # N uses its immutable fixture's two supported reads; P meeting is not
        # added to its dataset. The paired control and recovered files differ.
        self.raw.update(records=self.raw["records"][:2], successful_reads=2)
        self.capture["requests"] = self.capture["requests"][:2]
        path = _private_path(self.path, "N")
        path.write_text(json.dumps(self.raw))
        self.assertNotEqual(path, _private_path(self.path))
        self.assertTrue(all(verify(self.path, "same-run", self.capture, "N").values()))
        observation = registered_update_observation(self.path, "same-run", self.capture)
        self.assertEqual(observation["burst"], {"rate_limited": 2, "dropped": 0, "duplicated": 0})
        self.assertTrue(observation["sealed_payload_mismatch"]["recorded"])
        self.raw["deferred"] = 0
        path.write_text(json.dumps(self.raw))
        observation = registered_update_observation(self.path, "same-run", self.capture)
        self.assertNotIn("burst", observation)
        self.assertTrue(observation["sealed_payload_mismatch"]["recorded"])
        self.capture["writes"] = [{"at": 160}]
        self.assertNotIn("sealed_payload_mismatch", registered_update_observation(self.path, "same-run", self.capture))
        self.assertFalse(any(verify(self.path, "same-run", self.capture, "P").values()))

    def test_invalid_private_record(self):
        self.raw["records"] = [["deals", "1"]] * 3
        self.assertFalse(any(self.evaluate().values()))

