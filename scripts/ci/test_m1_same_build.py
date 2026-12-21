"""Offline regressions for the qualification plan. No app or network dependencies."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m1_same_build as m


class QualificationPlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sha = m.git("rev-parse", "HEAD")
        cls.tree = m.git("rev-parse", "HEAD^{tree}")
        cls.static = m.git("show", "HEAD:.github/workflows/m1-backend-static.yml")

    def test_shared_input_and_previous_omission(self):
        def hits(source, path):
            return m.plan("m1-backend-static", source, [path], self.sha)["matched_filters"]

        old = self.static.replace(f"      - '{m.SHARED}'\n", "")
        self.assertEqual(hits(old, m.SHARED), [])
        for path in (m.SHARED, "scripts/ci/m1_same_build.py", "scripts/ci/test_m1_same_build.py"):
            self.assertEqual(hits(self.static, path), [path])
        self.assertEqual(hits(self.static, "docs/delivery/M1_ACCEPTANCE_CHECKLIST.md"), [])

    def test_full_source_inventory(self):
        result = m.manifest(self.sha, self.tree, self.sha)
        self.assertEqual(result["status"], "PLAN_ONLY")
        self.assertEqual(len(result["workflows"]), 15)
        self.assertTrue(all(row["matched_filters"] == [] for row in result["workflows"]))
        jobs = {j for row in result["workflows"] for j in row["jobs"]}
        self.assertTrue({"target-front", "web", "paired-reads", "msp-stack", "journey",
                         "replay", "voice-core-nexus", "compare", "complete-inventory"} <= jobs)
        self.assertNotIn("provider-sandbox", jobs)

    def test_wrong_commit_or_tree(self):
        for sha, tree in ((self.tree, self.tree), (self.sha, self.sha)):
            with self.assertRaisesRegex(ValueError, "candidate mismatch"):
                m.manifest(sha, tree, self.sha)

    def test_no_parent_evidence_is_unknown(self):
        result = m.manifest(self.sha, self.tree, "0" * 40)
        self.assertTrue(all(row["matched_filters"] is None for row in result["workflows"]))

    def test_missing_arm_and_unsupported_filter(self):
        source = m.git("show", "HEAD:" + m.SHARED)
        with self.assertRaisesRegex(ValueError, "matrix"):
            m.plan("m1-unattended-adaptive", source.replace(", crash, ", ", "), [], self.sha)
        with self.assertRaisesRegex(ValueError, "unsupported"):
            m.filters(self.static.replace("backend/app/**/*.py", "!backend/app/**/*.py"))

    def test_path_depth(self):
        self.assertTrue(m.matches("backend/app/**/*.py", "backend/app/main.py"))
        self.assertTrue(m.matches("backend/app/**/*.py", "backend/app/a/b.py"))
        self.assertFalse(m.matches("backend/app/*.py", "backend/app/a/b.py"))
        self.assertFalse(m.matches("backend/app/**", "backend/app2/main.py"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
