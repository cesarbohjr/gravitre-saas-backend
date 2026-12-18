"""Intake contract only: fake labels must never confer physical certification."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import voice_v7_ci_evidence as evidence
import voice_v7_physical as physical

SHA, TREE = "a"*40, "b"*40


def labels(offset=0, barge=0.2):
    out = []
    for kind, count, start, end, duration in (
        ("B", 20, "user_onset", "audible_stop", barge),
        ("R", 5, "user_end", "first_audible", 0.4),
        ("P", 5, "request_end", "plan_audible", 4.0),
    ):
        for i in range(1, count+1):
            t = offset + i*10 + {"B":0,"R":300,"P":600}[kind]
            out.extend((f"{t}\t{t}\t{kind}{i} {start}",
                        f"{t+duration}\t{t+duration}\t{kind}{i} {end}"))
    return "\n".join(out) + "\n"


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.checklist = {**dict.fromkeys(physical.CHECKLIST_ITEMS, True),
                          "independent_reviewer": "fixture-reviewer", "notes": "synthetic unit only"}
        self.manifest = {"schema": evidence.PACKET_SCHEMA, "candidate": SHA, "tree": TREE,
                         "capture_kind": "independent_acoustic_recording", "operator": "fixture-operator",
                         "devices": {}}
        for i,(dev,name) in enumerate(evidence.DEVICE_LABELS.items()):
            data = labels(offset=i*2).encode()
            (self.root/name).write_bytes(data)
            self.manifest["devices"][dev] = {
                "health_sha": SHA, "browser":"Safari", "device_model":"fixture",
                "independent_recorder":True, "speaker_audible":True,
                "sample_width_bits":16, "sample_rate_hz":16000, "recording_duration_seconds":1200,
                "recording_sha256": hashlib.sha256(str(i).encode()).hexdigest(),
                "labels_sha256": hashlib.sha256(data).hexdigest(),
            }
        self.save()

    def save(self):
        (self.root/"capture-manifest.json").write_text(json.dumps(self.manifest))
        (self.root/"checklist.json").write_text(json.dumps(self.checklist))

    def run_packet(self):
        return evidence.evaluate(self.root,candidate=SHA,tree=TREE)

    def test_arithmetic_pass_is_not_physical_certification(self):
        report=self.run_packet()
        self.assertEqual(report["v7_score"], "PASS")
        self.assertFalse(report["m1_certified"])
        self.assertFalse(report["physical_certified"])
        self.assertNotIn("fixture-operator",json.dumps(report))

    def test_wrong_sha_rejected(self):
        self.manifest["devices"]["ios-safari"]["health_sha"]="c"*40
        self.save()
        with self.assertRaisesRegex(evidence.EvidenceError,"device_health_pin_mismatch"):
            self.run_packet()

    def test_same_operator_rejected(self):
        self.checklist["independent_reviewer"]="fixture-operator"
        self.save()
        with self.assertRaisesRegex(evidence.EvidenceError,"operator_or_distinct_reviewer_missing"):
            self.run_packet()

    def test_missing_device_or_reused_recording_rejected(self):
        self.manifest["devices"]["desktop"]["recording_sha256"]=self.manifest["devices"]["ios-safari"]["recording_sha256"]
        self.save()
        with self.assertRaisesRegex(evidence.EvidenceError,"recording_reused_across_devices"):
            self.run_packet()
        self.manifest["devices"].pop("desktop")
        self.save()
        with self.assertRaisesRegex(evidence.EvidenceError,"required_device_classes_missing"):
            self.run_packet()

    def test_modified_labels_rejected(self):
        (self.root/"ios.labels.txt").write_text(labels(offset=5))
        with self.assertRaisesRegex(evidence.EvidenceError,"label_digest_mismatch"):
            self.run_packet()

    def test_genuine_scorer_threshold_not_relaxed(self):
        data=labels(barge=.310).encode()
        (self.root/"ios.labels.txt").write_bytes(data)
        self.manifest["devices"]["ios-safari"]["labels_sha256"]=hashlib.sha256(data).hexdigest()
        self.save()
        report=self.run_packet()
        self.assertEqual(report["v7_score"],"NOT_MET")
        self.assertEqual(report["measurements"]["ios-safari"]["barge_in_stop"]["verdict"],"FAIL")

if __name__ == "__main__":
    unittest.main()
