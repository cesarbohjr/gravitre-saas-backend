"""Diagnostic output cannot change the verdict or export fixture data."""
import json
from pathlib import Path
import runpy
import unittest

trace = runpy.run_path(str(Path(__file__).with_name("trace.py")))


class CreateTraceTests(unittest.TestCase):
    def test_output_is_bounded(self):
        result = trace["report"](137, [
            "S2_CREATE_LIFECYCLE gate", "S2_CREATE_LIFECYCLE private", "private",
            '  File "/private/s2_unattended.py", line 1450, in private',
            '  File "/private/unknown.py", line 555, in private',
            "subprocess.TimeoutExpired: private", "PrivateError: private",
        ])
        self.assertEqual(result["driver_exit"], 137)
        self.assertEqual(result["exception_class"], "TimeoutExpired")
        self.assertEqual(result["fixture_sites"], [("driver", 1450)])
        self.assertEqual([k for k, v in result["reached"].items() if v], ["gate"])
        self.assertNotIn("private", json.dumps(result).lower())

    def test_only_two_observers_added(self):
        original = (trace["HARNESS"] / "run.sh").read_text()
        generated = trace["runner"](original)
        kept = [line for line in generated.splitlines() if "m1-create-crash/trace.py" not in line]
        self.assertEqual(original.splitlines(), kept)
        self.assertEqual(len(generated.splitlines()), len(kept) + 2)
        with self.assertRaises(ValueError):
            trace["runner"](original + "\nphase=reduce_unattended\n")
        with self.assertRaises(ValueError):
            trace["instrument"]("pass\n")
