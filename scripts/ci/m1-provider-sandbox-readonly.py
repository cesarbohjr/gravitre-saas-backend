"""Exact-build, credential-scoped provider sandbox test intake.

The existing integration tests own every provider state and account guard.
This carrier adds all-record preflight, strict execution census, safe log
redaction and a GET-only httpx boundary. It never touches a database or model.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

REQUIRED = (
    "SANDBOX_CONFLUENCE_TOKEN", "SANDBOX_CONFLUENCE_CLOUD_ID",
    "SANDBOX_CONFLUENCE_LIVE_PAGE_ID", "SANDBOX_CONFLUENCE_ARCHIVED_PAGE_ID",
    "SANDBOX_CONFLUENCE_TRASHED_PAGE_ID", "SANDBOX_CONFLUENCE_PURGED_PAGE_ID",
    "SANDBOX_HUBSPOT_TOKEN", "SANDBOX_HUBSPOT_LIVE_NOTE_ID",
    "SANDBOX_HUBSPOT_ARCHIVED_NOTE_ID", "SANDBOX_HUBSPOT_DELETED_NOTE_ID",
    "SANDBOX_ZENDESK_SUBDOMAIN", "SANDBOX_ZENDESK_EMAIL", "SANDBOX_ZENDESK_API_TOKEN",
    "SANDBOX_ZENDESK_LIVE_TICKET_ID", "SANDBOX_ZENDESK_SOFT_DELETED_TICKET_ID",
    "SANDBOX_NOTION_TOKEN", "SANDBOX_NOTION_LIVE_PAGE_ID",
    "SANDBOX_NOTION_TRASHED_PAGE_ID", "SANDBOX_NOTION_DELETED_PAGE_ID",
)
TESTS = frozenset((
    "test_confluence_sandbox_statuses_map_to_exclude_and_purge",
    "test_hubspot_sandbox_archived_is_not_deleted",
    "test_zendesk_sandbox_soft_deleted_ticket_is_excluded_not_purged",
    "test_notion_sandbox_trash_is_excluded_and_only_404_purges",
))
FILE = "tests/integration/test_provider_deletion_sandbox.py"
HEX40 = re.compile(r"[0-9a-f]{40}\Z")


def preflight(env):
    missing = [name for name in REQUIRED if not env.get(name, "").strip()]
    blockers = []
    if missing:
        blockers.append("required_dedicated_variables_missing")
    if any(env.get(var, "").strip().lower() in {"prod", "production"}
           for var in ("APP_ENV", "ENVIRONMENT", "RAILWAY_ENVIRONMENT_NAME")):
        blockers.append("production_runtime_refused")
    subdomain = env.get("SANDBOX_ZENDESK_SUBDOMAIN", "").strip().lower()
    if subdomain and (not re.fullmatch(r"[a-z0-9-]{1,63}", subdomain) or "sandbox" not in subdomain):
        blockers.append("zendesk_sandbox_identity_invalid")
    return missing, blockers


def allowed_request(request, domain):
    url = request.url
    return (request.method == "GET" and url.scheme == "https" and url.port in (None, 443)
            and url.host in {"api.atlassian.com", "api.hubapi.com", "api.notion.com", domain})


def strict_census(path):
    root = ET.parse(path).getroot()
    cases = list(root.iter("testcase"))
    names = [c.get("name") for c in cases]
    passed = sorted(c.get("name") for c in cases if c.get("name") in TESTS
                    and all(c.find(t) is None for t in ("skipped", "failure", "error")))
    return {"passed": passed, "collected": len(cases),
            "exact_census": len(names) == len(TESTS) and set(names) == TESTS,
            "skips": sum(c.find("skipped") is not None for c in cases),
            "failures": sum(c.find("failure") is not None or c.find("error") is not None for c in cases)}


def run_tests(env):
    # No model/provider secrets other than the explicit 19 test inputs are
    # added by the workflow. Keep the original account guards and assertions.
    # Match python -m pytest from the candidate backend directory.
    sys.path.insert(0, str(Path.cwd()))
    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    import httpx
    import pytest
    from unittest.mock import patch

    domain = env["SANDBOX_ZENDESK_SUBDOMAIN"].strip().lower() + ".zendesk.com"
    original = httpx.Client.send
    original_async = httpx.AsyncClient.send
    blocked_calls = [0]

    def check(request):
        if not allowed_request(request, domain):
            blocked_calls[0] += 1
            raise RuntimeError("sandbox carrier refused non-read/non-allowlisted request")

    def guarded(self, request, **kwargs):
        check(request)
        kwargs["follow_redirects"] = False
        return original(self, request, **kwargs)

    async def guarded_async(self, request, **kwargs):
        check(request)
        kwargs["follow_redirects"] = False
        return await original_async(self, request, **kwargs)

    with tempfile.TemporaryDirectory(prefix="m1-sandbox-private-") as tmp:
        junit = Path(tmp) / "junit.xml"
        # Assert every test but never publish raw provider response, record ID,
        # token, URL, stack trace, stdout, stderr or the private JUnit XML.
        with (Path(tmp) / "private.log").open("w") as log, redirect_stdout(log), redirect_stderr(log), \
                patch.object(httpx.Client, "send", guarded), patch.object(httpx.AsyncClient, "send", guarded_async):
            status = int(pytest.main(["-q", "--confcutdir=tests/integration", FILE, f"--junitxml={junit}"]))
        census = strict_census(junit) if junit.is_file() else {"passed": [], "exact_census": False}
    return {"pytest_exit": status, "blocked_outbound_attempts": blocked_calls[0], **census}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--tree", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args(argv)
    missing, blockers = preflight(os.environ)
    if not HEX40.fullmatch(args.candidate) or not HEX40.fullmatch(args.tree):
        blockers.append("invalid_git_pin")
    report = {"candidate": args.candidate, "tree": args.tree,
              "required_variables": len(REQUIRED), "missing_variable_names": missing,
              "blockers": blockers, "sandbox_tests": "NOT_RUN", "m1_certified": False}
    if not blockers and not args.preflight_only:
        try:
            result = run_tests(os.environ)
            report.update(result)
            if (result["pytest_exit"] == 0 and result["exact_census"]
                    and not result["blocked_outbound_attempts"] and set(result["passed"]) == TESTS
                    and not result["skips"] and not result["failures"]):
                report["sandbox_tests"] = "PASS"
            else:
                report["sandbox_tests"] = "FAIL"
        except Exception:
            report["sandbox_tests"] = "FAIL"
            report["blockers"].append("sandbox_runner_could_not_complete")
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return int(bool(blockers) or (not args.preflight_only and report["sandbox_tests"] != "PASS"))


if __name__ == "__main__":
    raise SystemExit(main())
