"""Qualification grader negative controls; no provider or database required."""
from pathlib import Path
import runpy
import unittest

instrument = runpy.run_path(str(Path(__file__).with_name("m1-registered-measurement.py")))
grade = instrument["burst_accounted_for"]
trace = instrument["burst_provider_observations"]


class BurstGradingTests(unittest.TestCase):
    def test_oauth_validation_is_exactly_one_per_admitted_read(self):
        read = dict(tenant="acme", cross_tenant=False, method="GET", status=200,
                    kind="read", object_type="deals", record_ids=["42"], path="/crm/v3/objects/deals/42")
        auth = dict(tenant="acme", cross_tenant=False, method="GET", status=200,
                    kind="oauth_introspect", object_type=None, record_ids=[], path="/oauth/v1/access-tokens/fixture")
        for rows, expected in (
            ([auth, read], True), ([auth, read, auth, read], True),
            ([read], False), ([auth, auth, read], False),
            ([auth, read, {**read, "tenant": "other"}], False),
            ([auth, read, {**read, "path": "/crm/v3/objects/deals/43"}], False),
            ([auth, read, {**auth, "status": 401}], False),
            ([auth, read, {**read, "method": "PATCH", "kind": "write"}], False),
        ):
            self.assertIs(trace(rows, "42")["connector_burst_provider_trace_pass"], expected)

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
