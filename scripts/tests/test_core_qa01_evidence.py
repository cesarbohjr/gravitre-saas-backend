import copy
import hashlib
import importlib.util
import io
from pathlib import Path
import unittest
import zipfile

path = Path(__file__).resolve().parents[1] / "acceptance/verify-core-qa01-evidence.py"
spec = importlib.util.spec_from_file_location("verifier", path)
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)
SHA = "a" * 40


def evidence(xml='<testsuite><testcase/><testcase><skipped message="fixture"/></testcase></testsuite>'):
    stamp = dict(status="completed", conclusion="success")
    run = dict(head_sha=SHA, id=10, run_attempt=1, **stamp)
    jobs = {"jobs": [dict(name=n, run_id=10, **stamp) for n in verifier.REQUIRED_JOBS]}
    jobs["jobs"][0]["steps"] = [dict(name=n, **stamp) for n in verifier.REQUIRED_BACKEND_STEPS]
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w") as archive:
        archive.writestr(verifier.MEMBER, xml)
    raw = target.getvalue()
    artifact = dict(name=f"qa01-backend-pytest-{SHA}-1", expired=False, workflow_run=dict(id=10, head_sha=SHA),
                    digest="sha256:" + hashlib.sha256(raw).hexdigest())
    return run, jobs, artifact, raw


class Qa01EvidenceTests(unittest.TestCase):
    def test_reports_pass_and_skip_without_certifying_release(self):
        result = verifier.verify(*evidence(), sha=SHA)
        self.assertEqual(result["counts"], {"passed": 1, "skipped": 1})
        self.assertEqual(result["skipReasons"], {"fixture": 1})
        self.assertFalse(result["releaseCertification"])

    def test_cancelled_job_stale_commit_artifact_and_tampering_fail(self):
        run, jobs, artifact, raw = evidence()
        candidates = [
            (dict(run, head_sha="b" * 40), jobs, artifact, raw),
            (run, jobs, dict(artifact, name=artifact["name"][:-1] + "2"), raw),
            (run, jobs, artifact, raw + b"modified"),
        ]
        cancelled = copy.deepcopy(jobs)
        cancelled["jobs"][0]["conclusion"] = "cancelled"
        candidates.append((run, cancelled, artifact, raw))
        for args in candidates:
            with self.subTest(), self.assertRaises(ValueError):
                verifier.verify(*args, sha=SHA)

    def test_missing_gate_and_contradictory_report_fail(self):
        run, jobs, artifact, raw = evidence()
        jobs["jobs"][0]["steps"].pop()
        with self.assertRaisesRegex(ValueError, "missing or duplicate"):
            verifier.verify(run, jobs, artifact, raw, sha=SHA)
        for xml in ("<testsuite/>", "<testsuite><testcase><failure/></testcase></testsuite>"):
            with self.subTest(xml=xml), self.assertRaises(ValueError):
                verifier.verify(*evidence(xml), sha=SHA)
