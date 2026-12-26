import asyncio
import base64
import datetime
import json
import os
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).parent
records = runpy.run_path(str(HERE / "m1_full_records.py"))
adapter = runpy.run_path(str(HERE / "m1_full_records_adapter.py"))
observe = runpy.run_path(str(HERE / "m1_full_records_observe.py"))
CONFIG = {"API_URL": "http://127.0.0.1:54321", "DB_URL": "postgresql://postgres:pw@127.0.0.1:54322/postgres",
          "SERVICE_ROLE_KEY": "service-role-value", "JWT_SECRET": "jwt-secret-value"}


def rows(sql):
    if "query_to_xml" in sql:
        return {"goals": 1, "session_messages": 0}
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

    def test_nested_and_json_text_secrets_go(self):
        # Assembled at run time so secret scanning does not flag the file.
        aws, hook = "AK" + "IA" + "A1B2C3D4E5F6G7H8", "wh" + "sec_" + "abcdefghijklmnop"
        out = self.run_export(driver={
            "credentials": {"username": "u-1", "expires": 5, "more": [{"value": "v-1"}]},
            "body": json.dumps({"password": "p-1", "id": "keep"}), "plain": "[not json", "log": f"{aws} {hook}"})
        case = out["driver"]["case.json"]
        self.assertEqual(case["credentials"],
                         {"username": "[redacted]", "expires": 5, "more": [{"value": "[redacted]"}]})
        self.assertEqual(json.loads(case["body"]), {"password": "[redacted]", "id": "keep"})
        self.assertEqual((case["plain"], case["log"]), ("[not json", "[key] [key]"))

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
            self.assertEqual(text.count("m1_full_records_observe.py"), int(kind == "s2"))
            self.assertEqual(subprocess.run(["bash", "-n"], input=text, text=True).returncode, 0)
            with self.assertRaises(SystemExit):
                adapter["adapt"](source.replace(adapter["ANCHOR"], ""), kind)

    def test_requests_ticks_and_provider_log_reach_the_record(self):
        def bearer(user):
            return "Bearer h." + base64.urlsafe_b64encode(json.dumps({"sub": user}).encode()).decode().rstrip("=") + ".s"

        class Client:
            def send(self, request, **_kwargs):
                return SimpleNamespace(status_code=201 if request.method == "POST" else 200)

        async def tick(**_kwargs):
            return {"loop_completed": True}

        with tempfile.TemporaryDirectory() as home:
            evidence = Path(home) / "p-control" / "case.json"
            with patch.dict(os.environ, {"HOME": home, "S2_EVIDENCE": str(evidence)}):
                observe["log_requests"](Client)
                for user, method, path in (("asker", "POST", "/api/goals/objectives"), ("asker", "GET", "/api/goals"),
                                           ("approver", "POST", "/api/approve"), ("asker", "POST", "/api/chat")):
                    Client().send(SimpleNamespace(method=method, url=SimpleNamespace(path=path),
                                                  headers={"authorization": bearer(user)}))
                asyncio.run(observe["log_ticks"](tick)(clock=datetime.datetime(2027, 1, 1), client="never logged"))
                observe["save"](evidence, {"s2": {"s2_pass": False}}, {"requests": [1], "writes": []}, {"truth": "P1"})
            files = sorted(Path(home).glob("raw-*"))
            self.assertNotIn("never logged", "".join(f.read_text() for f in files))
            out = json.loads(records["export"](rows, CONFIG, files, {"journey": "crash"}))
        [case] = out["requests_after_objective"]
        self.assertEqual([r["path"] for r in case["by_submitter"]], ["/api/chat"])
        self.assertEqual([r["path"] for r in case["by_others"]], ["/api/approve"])
        self.assertEqual(out["driver"]["raw-ticks.jsonl"][0]["result"], {"loop_completed": True})
        saved = out["driver"]["raw-p-control-case.json"]
        self.assertEqual((saved["planted_truth"], saved["evidence"]["s2"]["s2_pass"]), ({"truth": "P1"}, False))
        self.assertEqual(out["all_table_counts"]["goals"], 1)
        self.assertIn("connectors", out["absent_tables"])


if __name__ == "__main__":
    unittest.main()
