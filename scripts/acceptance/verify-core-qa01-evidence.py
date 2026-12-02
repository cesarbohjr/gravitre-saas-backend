"""Verify downloaded QA01 evidence before recording a comprehensive result.

Supply metadata obtained directly from GitHub, not from the artifact ZIP.
This checks only the isolated QA01 run; it cannot certify an integrated release.
"""
import argparse
import hashlib
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

MEMBER = "qa01-backend-pytest.xml"
MAX_XML_BYTES = 64 * 1024 * 1024
REQUIRED_JOBS = ("Backend (pytest)", "Web (lint + typecheck + build)",
                 "Integration Smoke Test", "Shared runtime text/voice gate", "Dependency audit")
REQUIRED_BACKEND_STEPS = (
    "DEC-012 and recipient approval regressions (ten cases, zero skips)",
    "DEC-012 durable Agent write outcome (three cases, zero skips)",
    "Run offline Voice SDK contracts in an isolated environment",
    "Run tests", "Upload exact-source comprehensive pytest evidence",
    "Scripted voice external-source isolation (offline)",
    "Cognitive regression suite (structural + targeted pytest)",
    "Marketplace QA (schemas, install, RLS)",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(rows, name):
    matches = [r for r in rows if r.get("name") == name]
    require(len(matches) == 1, "missing or duplicate: " + name)
    return matches[0]


def passed(item):
    return item.get("status") == "completed" and item.get("conclusion") == "success"


def verify(run, jobs, artifact, archive, *, sha):
    require(re.fullmatch(r"[0-9a-f]{40}", sha), "expected full source SHA")
    require(run.get("head_sha") == sha and passed(run), "stale or incomplete workflow")
    attempt, run_id = run.get("run_attempt"), run.get("id")
    require(type(attempt) is int and attempt > 0 and type(run_id) is int and run_id > 0,
            "missing run provenance")
    artifact_run = artifact.get("workflow_run") or {}
    require(artifact.get("expired") is False and artifact_run.get("id") == run_id
            and artifact_run.get("head_sha") == sha
            and artifact.get("name") == f"qa01-backend-pytest-{sha}-{attempt}", "artifact identity mismatch")
    require(len(archive) <= MAX_XML_BYTES
            and artifact.get("digest") == "sha256:" + hashlib.sha256(archive).hexdigest(),
            "artifact checksum mismatch")
    for name in REQUIRED_JOBS:
        job = unique(jobs.get("jobs") or [], name)
        require(job.get("run_id") == run_id and passed(job), "job not verified: " + name)
        if name == REQUIRED_JOBS[0]:
            for step_name in REQUIRED_BACKEND_STEPS:
                require(passed(unique(job.get("steps") or [], step_name)), "step not verified: " + step_name)

    from io import BytesIO
    with zipfile.ZipFile(BytesIO(archive)) as z:
        require(z.namelist() == [MEMBER], "unexpected ZIP contents")
        require(z.getinfo(MEMBER).file_size <= MAX_XML_BYTES, "oversized JUnit evidence")
        raw = z.read(MEMBER)
    require(b"<!DOCTYPE" not in raw.upper() and b"<!ENTITY" not in raw.upper(), "unsafe JUnit XML")
    xml = ET.fromstring(raw)
    require(xml.tag in {"testsuite", "testsuites"}, "invalid JUnit root")
    cases = list(xml.iter("testcase"))
    require(bool(cases), "empty JUnit report")
    counts, skips = Counter(), Counter()
    for case in cases:
        if case.find("failure") is not None:
            counts["failures"] += 1
        elif case.find("error") is not None:
            counts["errors"] += 1
        elif (skip := case.find("skipped")) is not None:
            counts["skipped"] += 1
            skips[(skip.get("message") or "no reason provided")[:250]] += 1
        else:
            counts["passed"] += 1
    require(not counts["errors"] and not counts["failures"] and counts["passed"] > 0,
            "JUnit contradicts successful workflow")
    return {"sourceSha": sha, "runId": run_id, "attempt": attempt, "counts": dict(counts),
            "skipReasons": dict(skips), "releaseCertification": False,
            "scope": "comprehensive QA01 artifact and mandatory job/step statuses; review skips separately"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("sha")
    for key in ("run", "jobs", "artifact", "archive"):
        p.add_argument(key, type=Path)
    a = p.parse_args()
    try:
        require(a.archive.stat().st_size <= MAX_XML_BYTES, "oversized ZIP")
        print(json.dumps(verify(*(json.loads(q.read_text()) for q in (a.run, a.jobs, a.artifact)),
                                a.archive.read_bytes(), sha=a.sha), indent=2))
    except (OSError, ValueError, AttributeError, zipfile.BadZipFile, ET.ParseError) as error:
        p.exit(1, f"QA01 evidence not verified: {error}\n")


if __name__ == "__main__":
    main()
