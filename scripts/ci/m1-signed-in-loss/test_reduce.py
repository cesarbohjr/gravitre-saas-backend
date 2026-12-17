"""Ensure update receipts cannot be graded as creates or waived."""
import ast
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REDUCE = HERE / "reduce.py"
DRIVER = HERE / "positive_execution.py"

class ReducerTests(unittest.TestCase):
    def test_actual_execution_assertions_are_exported(self):
        execution = ast.parse(DRIVER.read_text())
        exports = ast.parse(REDUCE.read_text())
        emitted = {n.args[0].value for n in ast.walk(execution)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "required"
            and n.args and isinstance(n.args[0], ast.Constant)}
        recognized = {n.value for n in ast.walk(exports) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        self.assertFalse(emitted - recognized)
        self.assertNotIn("receipt_bound_to_created_record", recognized)
        self.assertIn("receipt_bound_to_approved_update", recognized)
        self.assertIn("receipt_bound_to_exact_action_source", recognized)

    def test_both_update_source_checks_are_required(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def run(doc):
                (root/"research-consent.json").write_text(json.dumps(doc))
                proc = subprocess.run([sys.executable, str(REDUCE), folder, "explicit", "product", "tree", "0", "0"],
                    capture_output=True, text=True)
                return proc.returncode, json.loads(proc.stdout)
            doc = {"backend_sha":"product","currency_mode":"explicit","checks":{}}
            _, first = run(doc)
            doc["checks"] = {k: True for k in first["checks"]}
            rc, passed = run(doc)
            self.assertEqual(rc, 0)
            self.assertTrue(passed["passed"])
            for k in ("receipt_bound_to_approved_update", "receipt_bound_to_exact_action_source"):
                doc["checks"][k] = False
                rc, failed = run(doc)
                self.assertNotEqual(rc, 0)
                self.assertFalse(failed["passed"])
                doc["checks"][k] = True

if __name__ == "__main__":
    unittest.main()
