"""Negative controls for private Case P observations. No fixture verdict is published here."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import journey
import prepare_journey

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "m1-unattended"), *sys.path]):
    import registered_oracle as schema


class JourneyTests(unittest.TestCase):
    def test_no_cross_build_or_duplicated_control(self):
        identity = dict(backend_sha="build", manifest_sha256={"a": "digest"},
                        dataset_sha256="data", stack_config="stack")
        outcome = dict(run_id="recovered", status="completed", engine_finalized=True, error_message="",
                       reasons=["summary"], receipts=["completed"], provider_writes=1)
        baseline = dict(outcome, run_id="control")
        control = dict(identity=identity, gated_run_outcome=baseline,
                       auto={"criteria": {"seal": {"status": "PASS"}}},
                       positive_arm={"arm": "approve", "pass": True, "recovery": {"passed": True},
                                     "killed_after_one_create": False},
                       egress=dict(verified=True, denied_egress_attempts=0))

        def match(data, build=identity):
            return journey.paired(data, build, outcome, ["seal"])[1]
        self.assertTrue(match(control))
        self.assertFalse(match({}))
        for key in identity:
            self.assertFalse(match(control, {**identity, key: "other"}))
        for key, value in (("reasons", []), ("run_id", "recovered"), ("receipts", []),
                           ("provider_writes", 2), ("engine_finalized", False)):
            with patch.dict(baseline, {key: value}):
                self.assertFalse(match(control))
        self.assertFalse(match(dict(control, restart={"resumed": True})))

    def test_exact_primary_verdict_and_receipt(self):
        ref = dict(receiptId="original", resultId="measured")
        progress = dict(evidenceFingerprint="fp", evidenceRefs=[ref])
        verdict = dict(scope="receipted_objective_contribution", contributionStatus="missed",
                       evidence=dict(progress, status="missed", measured=0), recordedAt="close",
                       verdict="inconclusive", evidenceFingerprint="fp")
        end = dict(reason="dated_outcome_verdict", verdict=verdict)
        before = dict(dated_progress=progress)
        self.assertTrue(journey.linked_verdict(end, before, ref))
        for key in ref:
            self.assertFalse(journey.linked_verdict(end, before, {**ref, key: "other"}))
        for change in (dict(evidenceRefs=[]), dict(evidenceFingerprint="other"), dict(measured=10)):
            with patch.dict(verdict["evidence"], change):
                self.assertFalse(journey.linked_verdict(end, before, ref))

    def test_missing_observation_and_ranking_cannot_pass(self):
        report = dict(complete=True, reported_gate3_pass=False, first_unmet_step=None,
                      manifest_sha256=schema.MANIFEST_SHA256, dataset_sha256=schema.DATASET_SHA256,
                      steps=dict.fromkeys(schema.STEPS, "done"),
                      criteria={k: "SUPERSEDED" if k == schema.SUPERSEDED else
                                "NOT_RUN" if k.startswith("AUTO-3") else "PASS" for k in schema.CRITERIA})
        raw = dict(ticks=[dict(kind="schedule", outcome=p, **dict.fromkeys(journey.TICK_KEYS, True))
                          for p in journey.PHASES],
                   control_run="private-control", gated_run_outcome={"run_id": "private"}, learning={"candidate_id": "private",
                   "version": "verified-play-ranking/v1"}, verdict={"evidence_ids": ["private"],
                   "value": "inconclusive"}, create_checks={k: k != "ranking_used" for k in journey.CHECKS})
        def check():
            evidence = journey.summary(raw)
            self.assertNotIn("private", json.dumps(evidence))
            prepare_journey.require({"registered_oracle": report}, evidence, vars(schema), vars(journey))
        check()
        for key in journey.CHECKS:
            with patch.dict(raw["create_checks"], {key: key == "ranking_used"}), self.assertRaises(ValueError):
                check()
        for tick in raw["ticks"]:
            with patch.dict(tick, {"measurement_completed_once": False}), self.assertRaises(ValueError):
                check()
        with patch.dict(report["criteria"], {"AUTO-5b_resumed_after_restart": "NOT_RUN"}), self.assertRaises(ValueError):
            check()
        raw["ticks"].pop()
        with self.assertRaises(ValueError):
            check()
