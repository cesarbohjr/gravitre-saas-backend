"""Qualification grader negative controls; no provider or database required."""
from pathlib import Path
import runpy
import unittest

grade = runpy.run_path(str(Path(__file__).with_name("m1-registered-measurement.py")))["burst_accounted_for"]


class BurstGradingTests(unittest.TestCase):
    def test_actual_throttle_or_deferral_is_accounted_and_missing_evidence_fails(self):
        admitted = (True, None, 1, 0)
        deferred = (True, None, 1, 2)
        throttled = (False, "rate_limited", 0, 3)
        for rows, reads, unchanged, expected in (
            ([admitted, deferred], 2, True, True),
            ([admitted, throttled], 1, True, True),
            ([admitted, admitted], 2, True, False),
            ([admitted, (False, "auth_expired", 0, 1)], 1, True, False),
            ([admitted, (True, None, 2, 1)], 2, True, False),
            ([admitted, deferred], 3, True, False),
            ([admitted, deferred], 2, False, False),
            ([admitted, (False, "rate_limited", 0, 0)], 1, True, False),
            ([throttled], 0, True, False),
        ):
            with self.subTest(rows=rows, reads=reads, unchanged=unchanged):
                self.assertIs(grade(rows, reads, unchanged)["connector_burst_accounted_for"], expected)


if __name__ == "__main__":
    unittest.main()
