import importlib.util
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

SCRIPT = Path(__file__).resolve().parents[1] / "qa01-compat-preflight.py"
spec = importlib.util.spec_from_file_location("qa01_compat_preflight", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ReportVerification(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.report = Path(self.temp.name) / "preflight.xml"
        self.root = ET.Element("testsuite")
        for case in module.CASES:
            path, name = case.split("::")
            ET.SubElement(self.root, "testcase", classname=path.removesuffix(".py").replace("/", "."), name=name)

    def validate(self):
        ET.ElementTree(self.root).write(self.report)
        module.validate_report(self.report)

    def test_accepts_only_complete_exact_report(self):
        self.validate()

    def test_fails_closed_on_each_non_passing_status(self):
        for tag in ("failure", "error", "skipped"):
            with self.subTest(tag=tag):
                node = ET.SubElement(self.root[0], tag)
                with self.assertRaisesRegex(ValueError, "error, failure or skip"):
                    self.validate()
                self.root[0].remove(node)

    def test_rejects_count_preserving_case_substitution(self):
        self.root[0].set("name", "unexpected_case")
        with self.assertRaisesRegex(ValueError, "exact case inventory"):
            self.validate()

    def test_rejects_missing_report(self):
        with self.assertRaises(FileNotFoundError):
            module.validate_report(self.report)
