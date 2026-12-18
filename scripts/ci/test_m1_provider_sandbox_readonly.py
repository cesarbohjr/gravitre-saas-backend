"""No network: all-record preflight, exact census, and method/host admission."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
import xml.etree.ElementTree as ET

spec = importlib.util.spec_from_file_location("sandbox", Path(__file__).with_name("m1-provider-sandbox-readonly.py"))
sandbox=importlib.util.module_from_spec(spec)
spec.loader.exec_module(sandbox)


class CarrierTests(unittest.TestCase):
    def env(self):
        return {**dict.fromkeys(sandbox.REQUIRED, "fixture"), "SANDBOX_ZENDESK_SUBDOMAIN": "demo-sandbox",
                "APP_ENV": "test"}

    def test_all_record_states_required(self):
        env=self.env()
        self.assertEqual(sandbox.preflight(env), ([],[]))
        del env["SANDBOX_NOTION_DELETED_PAGE_ID"]
        self.assertEqual(sandbox.preflight(env)[0], ["SANDBOX_NOTION_DELETED_PAGE_ID"])

    def test_production_or_unsafe_host_refused(self):
        env=self.env()
        env.update(APP_ENV="production", SANDBOX_ZENDESK_SUBDOMAIN="sandbox.evil.example")
        self.assertEqual(len(sandbox.preflight(env)[1]),2)

    def test_get_and_exact_hosts_only(self):
        def request(method,host,scheme="https",port=None):
            return SimpleNamespace(method=method,url=SimpleNamespace(scheme=scheme,host=host,port=port))
        for method,host,scheme,port,expected in (
            ("GET","api.hubapi.com","https",None,True),
            ("GET","demo-sandbox.zendesk.com","https",443,True),
            ("POST","api.hubapi.com","https",None,False),
            ("GET","api.hubapi.com.evil.invalid","https",None,False),
            ("GET","api.notion.com","http",None,False),
            ("GET","api.atlassian.com","https",444,False),
            ("GET","api.openai.com","https",None,False),
        ):
            self.assertEqual(sandbox.allowed_request(request(method,host,scheme,port),"demo-sandbox.zendesk.com"),expected)

    def test_all_four_and_no_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"result.xml"
            root=ET.Element("testsuite")
            for name in sandbox.TESTS:
                ET.SubElement(root,"testcase",name=name)
            ET.ElementTree(root).write(path)
            self.assertEqual(set(sandbox.strict_census(path)["passed"]), sandbox.TESTS)
            self.assertTrue(sandbox.strict_census(path)["exact_census"])
            ET.SubElement(root[0],"skipped")
            ET.ElementTree(root).write(path)
            self.assertEqual(sandbox.strict_census(path)["skips"],1)
            self.assertEqual(len(sandbox.strict_census(path)["passed"]),3)

if __name__ == "__main__":
    unittest.main()
