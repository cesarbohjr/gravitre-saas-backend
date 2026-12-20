"""CH-20. Run from backend/ with the CI-only tool pins. Never import the application."""
import json
from pathlib import Path
import subprocess
import sys

RUFF = ["ruff", "check", "--isolated", "--target-version=py311", "--no-cache",
        "--ignore-noqa", "--select=F821,F822,F823", "--output-format=json"]
MYPY = [sys.executable, "-m", "mypy", "--strict", "--python-version=3.11",
        "--no-incremental", "--cache-dir=/dev/null", "--no-site-packages"]
CONTRACTS = ["app/services/objective_decision_lineage.py", "app/services/objective_target_window.py"]


def check_tools() -> None:
    # The module-wide AST ratchet cannot see a binding local to a different
    # function or an outer name used before its local assignment.
    probe = '''__all__ = ["missing_export"]

def producer():
    record_id = "synthetic"
    return record_id

def consumer():
    return record_id

status = "pending"

def transition():
    previous = status
    status = "ready"
    return previous
'''
    lint = subprocess.run([*RUFF, "-"], input=probe, text=True, stdout=subprocess.PIPE)
    if lint.returncode != 1 or sorted(d["code"] for d in json.loads(lint.stdout)) != ["F821", "F822", "F823"]:
        raise SystemExit("Expected undefined name, undefined export and unbound local")
    bad_calls = '''
from app.services.objective_decision_lineage import plan_decision_resolves
from app.services.objective_target_window import explicit_calendar_window
plan_decision_resolves(org_id="o", objective_id="g", revision_id="r", step_key="p", decision_id=None)
explicit_calendar_window("this week", "yesterday")
'''
    types = subprocess.run([*MYPY, "-c", bad_calls], text=True, stdout=subprocess.PIPE)
    errors = [line for line in types.stdout.splitlines() if "error:" in line]
    if (types.returncode != 1 or len(errors) != 2
            or not all("[arg-type]" in line for line in errors)
            or not all(any(name in line for line in errors)
                       for name in ("plan_decision_resolves", "explicit_calendar_window"))):
        print(types.stdout)
        raise SystemExit("Expected both invalid Goal calls to fail type checking")
    print("Rejected F821, F822, F823 and both invalid Goal calls", flush=True)


def main() -> None:
    check_tools()
    tracked = subprocess.check_output(["git", "ls-files", "-z", "--", "app/*.py"], text=True)
    paths = [p for p in tracked.split("\0") if p]
    if not set(CONTRACTS).issubset(paths) or any(Path(p).is_symlink() or not Path(p).is_file() for p in paths):
        raise SystemExit("Incomplete backend checkout")
    # Pass tracked files explicitly so ignore files cannot silently reduce coverage.
    findings = []
    for start in range(0, len(paths), 300):
        result = subprocess.run([*RUFF, *paths[start:start+300]], text=True, stdout=subprocess.PIPE)
        if result.returncode not in (0, 1):
            raise SystemExit("Ruff did not complete")
        batch = json.loads(result.stdout)
        if not isinstance(batch, list) or bool(batch) != bool(result.returncode):
            raise SystemExit("Inconsistent lint report")
        findings.extend(batch)
    for d in findings:
        print(f"{d['filename']}:{d['location']['row']} {d['code']} {d['message']}")
    print(f"{len(paths)} tracked app Python files, {len(findings)} lint findings", flush=True)
    subprocess.run([*MYPY, *CONTRACTS], check=True)
    if findings:
        raise SystemExit("Unresolved backend name errors")


if __name__ == "__main__":
    main()
