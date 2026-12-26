import json
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).parent
records = runpy.run_path(str(HERE / "m1_full_records.py"))
adapter = runpy.run_path(str(HERE / "m1_full_records_adapter.py"))
CONFIG = {"API_URL": "http://127.0.0.1:54321", "DB_URL": "postgresql://postgres:pw@127.0.0.1:54322/postgres",
          "SERVICE_ROLE_KEY": "service-role-value", "JWT_SECRET": "jwt-secret-value"}


def rows(sql):
    if "information_schema" in sql:
        return list(records["REQUIRED"])
    if "workflow_runs" in sql:
        return [{"id": "run-1", "parameters": {"access_token": "abc", "tokens_used": 7, "note": "ask a.b@example.com"}}]
    return [{"id": "e-1", "message": "Bearer abcdefghijk"}] if "audit_events" in sql else []


class FullRecords(unittest.TestCase):
    def run_export(self, query=rows, driver=None):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "case.json"
            path.write_text(json.dumps(driver or {"receipt": "r-1"}))
            return json.loads(records["export"](query, CONFIG, [path], {"journey": "clean"}))

    def test_identifiers_stay_and_credentials_go(self):
        out = self.run_export()
        self.assertEqual(out["tables"]["workflow_runs"][0], {
            "id": "run-1", "parameters": {"access_token": "[redacted]", "tokens_used": 7, "note": "ask [address]"}})
        self.assertEqual(out["tables"]["audit_events"][0]["message"], "[bearer]")
        self.assertEqual(out["driver"]["case.json"]["receipt"], "r-1")
        self.assertIs(out["m1_certified"], False)

    def test_surviving_secret_refuses(self):
        with self.assertRaises(SystemExit):
            self.run_export(driver={"note": "value service-role-value here"})

    def test_missing_table_and_empty_journey_refuse(self):
        with self.assertRaises(SystemExit):
            self.run_export(lambda sql: ["goals"])
        with self.assertRaises(SystemExit):
            self.run_export(lambda sql: rows(sql) if "information_schema" in sql else [])

    def test_adapter_adds_one_step_to_each_registered_script(self):
        for kind, name in (("s1", "m1-isolated-registered.sh"), ("s2", "m1-unattended/run.sh")):
            source = (HERE / name).read_text()
            text = adapter["adapt"](source, kind)
            self.assertEqual(text.count("m1_full_records.py"), 1)
            self.assertEqual(subprocess.run(["bash", "-n"], input=text, text=True).returncode, 0)
            with self.assertRaises(SystemExit):
                adapter["adapt"](source.replace(adapter["ANCHOR"], ""), kind)


if __name__ == "__main__":
    unittest.main()
