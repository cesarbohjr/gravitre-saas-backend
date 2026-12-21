"""Diagnostic output cannot change the verdict or export fixture data."""
import ast
import json
import shutil
import sys
import tempfile
from types import SimpleNamespace
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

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

    def test_original_guards_and_reduction_preserved(self):
        original = (trace["HARNESS"] / "run.sh").read_text()
        generated = trace["runner"](original)
        kept = [line for line in generated.splitlines() if "m1-create-crash/trace.py" not in line
                and "m1_create_journey.py" not in line and line != 'driver="$fixdir/s2_restart_graded.py"']
        self.assertEqual(original.splitlines(), kept)
        self.assertEqual(len(generated.splitlines()), len(kept) + 4)
        with self.assertRaises(ValueError):
            trace["runner"](original + "\nphase=reduce_unattended\n")
        with self.assertRaises(ValueError):
            trace["instrument"]("pass\n")

    def test_create_sweep_does_not_consume_update_diagnostics(self):
        # Exercise the generated code, since a valid overlay can still have a
        # dedented comprehension referencing an UPDATE-only module at runtime.
        harness = trace["HARNESS"]
        fixture = Path("fixture/docs/delivery/m1-scenario-s2/fixture")
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("s2_unattended", "s2_stand_in_model", "s2_child", "s2_case_p_scheduler"):
                shutil.copyfile(fixture / (name + ".py"), Path(tmp) / (name + ".py"))
            helper = str(harness.parent / "m1-targeted-crm")
            with patch.object(sys, "path", [helper, *sys.path]), patch.object(sys, "argv", ["prepare.py", tmp]):
                runpy.run_path(str(harness / "prepare.py"))
            driver = (Path(tmp) / "s2_unattended.py").read_text()

        fn, = [n for n in ast.parse(driver).body if isinstance(n, ast.FunctionDef)
               and n.name == "_kill_mid_write_then_sweep"]
        begin = next(i for i, n in enumerate(fn.body)
                     if isinstance(n, ast.If) and ast.unparse(n.test) == "N_CONTROL")
        end = next(i for i, n in enumerate(fn.body)
                   if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "line")
        self.assertLess(begin, end)
        block = ast.Module(body=fn.body[begin:end], type_ignores=[])
        source = SimpleNamespace(scopes=[], snapshot=lambda: {"requests": [
            {"method": "GET", "tenant": "acme", "object_type": "deals", "record_ids": ["synthetic"]},
        ]})
        restart = {}
        exec(compile(block, "s2_unattended.py", "exec"), {
            "N_CONTROL": False, "RESTART": restart, "state": source, "reads_before_sweep": 0, "out": "",
        })
        self.assertEqual(restart, {})
