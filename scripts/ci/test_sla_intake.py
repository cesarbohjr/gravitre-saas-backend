"""Fictional controls only. Nothing from this module is eligible for training or scoring."""
import csv
import io
import unittest
from datetime import datetime, timezone
from pathlib import Path

from check_sla_intake import FEATURES, FIELDS, check

HEADER = Path(__file__).resolve().parents[2] / "docs/delivery/m1-sla-review.csv"


def fixture(i):
    day = "2000-01-01" if i < 60 else "2000-02-01"
    row = dict.fromkeys(FIELDS, "test")
    for field in ("entity_id", "source_ref", "deadline_ref", "outcome_ref", "snapshot_ref"):
        row[field] = f"fictional-{field}-{i}"
    row.update(synthetic="true", reviewer_ref="test-independent", label_source="human_reviewed",
               cutoff_at="2000-02-01T00:00:00Z", attached_at=day+"T00:00:00Z",
               deadline_available_at=day+"T00:00:00Z", observed_at=day+"T01:00:00Z", original_deadline_at=day+"T03:00:00Z",
               resolved_at=day+("T04:00:00Z" if i % 2 else "T02:00:00Z"),
               outcome_observed_at=day+"T05:00:00Z", reviewed_at="2000-03-02T00:00:00Z",
               expected_output=str(i % 2))
    for name in FEATURES:
        row[name] = "1"
        row[name+"_available_at"] = day+"T00:30:00Z"
    return row


class Intake(unittest.TestCase):
    def refusal(self, code, count=62, **changes):
        data = io.StringIO(HEADER.read_text(encoding="utf-8"))
        data.seek(0, 2)
        writer = csv.DictWriter(data, fieldnames=FIELDS)
        for i in range(count):
            row = fixture(i)
            if i == 1:
                row.update(changes)
            writer.writerow(row)
        data.seek(0)
        with self.assertRaisesRegex(ValueError, "^" + code + "$"):
            check(data, datetime(2001, 1, 1, tzinfo=timezone.utc))

    def test_empty_template(self):
        self.assertEqual(HEADER.read_text(encoding="utf-8").splitlines(), [",".join(FIELDS)])
        self.refusal("insufficient_history", count=0)

    def test_complete_simulation_still_excluded(self):
        self.refusal("synthetic_excluded")

    def test_historical_label_must_be_known_before_cutoff(self):
        self.refusal("history_outcome_leaks", outcome_observed_at="2000-02-01T00:00:00Z")

    def test_holdout_must_cover_both_labels(self):
        self.refusal("class_or_holdout_coverage", count=61)

    def test_missing_original(self):
        self.refusal("missing_or_extra", original_deadline_at="")

    def test_retroactive_deadline(self):
        self.refusal("not_pre_breach", deadline_available_at="2000-01-01T01:00:01Z")

    def test_wrong_label(self):
        self.refusal("label_conflict", expected_output="0")

    def test_late_decision(self):
        self.refusal("not_pre_breach", observed_at="2000-01-01T03:00:00Z")

    def test_known_by_decision_for_each_feature(self):
        for key in FEATURES:
            with self.subTest(key=key):
                self.refusal("future_feature", **{key+"_available_at": "2000-01-01T01:00:01Z"})

    def test_missing_consent(self):
        self.refusal("missing_or_extra", consent_ref="")

    def test_other_workspace(self):
        self.refusal("mixed_scope_or_protocol", workspace_id="another")

    def test_independent_review(self):
        self.refusal("self_review", reviewer_ref="test")

    def test_duplicate_ticket(self):
        self.refusal("reused_ticket_or_evidence", entity_id=fixture(0)["entity_id"])

    def test_unsourced(self):
        self.refusal("missing_or_extra", outcome_ref="")

    def test_nonfinite(self):
        self.refusal("feature", escalation_rate="NaN")


if __name__ == "__main__":
    unittest.main(verbosity=2)
