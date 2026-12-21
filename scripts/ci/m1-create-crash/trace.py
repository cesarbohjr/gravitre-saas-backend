"""Observe the existing isolated P crash harness without publishing its private log."""
import json
from pathlib import Path
import re
import runpy
import sys

HARNESS = Path(__file__).resolve().parents[1] / "m1-unattended"
MARK = "S2_CREATE_LIFECYCLE "
# Insert lines only in the prepared scratch fixture. Use fixed labels, never arguments.
SITES = {
    'OBJECTIVE["submitted_at"] = time.time()': "submit",
    '    if P_ARM == "crash":': "gate",
    '    engaged = HOLD["engaged"].wait(180)': "await_effect",
    '    proc.wait(60)': "kill_sent",
    '    RESTART["receipt_after_kill"] = [': "receipt_check",
    '    time.sleep(RESTART["waited_s"])': "stale_wait",
    '    w.wait(600)': "sweep",
    '        q.wait(600)': "continuation",
    '    receipts = _receipts(gate_run["id"])': "readback",
    '        P_RESULT["recovery"] = observe_recovery(': "recovery_check",
    '        P_RESULT["measurement"] = measure(': "measurement",
    '    finish("Case P disposable signed-in arm"': "grading",
    '    out.write_text(json.dumps(evidence,': "persist_result",
}


def instrument(source):
    for anchor, label in SITES.items():
        prefix = "\n" + anchor
        if source.count(prefix) != 1:
            raise ValueError("CREATE fixture site changed: " + label)
        spaces = anchor[:len(anchor) - len(anchor.lstrip())]
        source = source.replace(prefix, f'\n{spaces}print("{MARK}{label}", flush=True)' + prefix)
    compile(source, "s2_unattended.py", "exec")
    return source


def runner(source):
    # Preserve all original shell lines including every guard, reduction and exit.
    additions = {
        'PYTHONPATH="$helper" python "$work/scripts/ci/m1-unattended/prepare.py" "$fixdir"':
            'python -I "$work/scripts/ci/m1-create-crash/trace.py" instrument "$fixdir/s2_unattended.py"',
        'phase=run_driver': 'driver="$fixdir/s2_restart_graded.py"',
        'phase=reduce_unattended':
            'python -I "$work/scripts/ci/m1-create-crash/trace.py" report "$status" '
            '"$scratch/private-run-$arm.log" > "$out/create-exit.json"\n'
            'if as_fixture test -s "$scratch/home/case-P-crash.json"; then as_fixture "$scratch/venv/bin/python" -I '
            '"$fixdir/m1_create_journey.py" "$scratch/home/case-P-crash.json" > "$out/create-journey.json"; fi',
    }
    for anchor, command in additions.items():
        if source.splitlines().count(anchor) != 1:
            raise ValueError("CREATE runner site changed")
        source = source.replace("\n" + anchor + "\n", "\n" + anchor + "\n" + command + "\n")
    return source


def report(status, lines):
    if not 0 <= status <= 255:
        raise ValueError("invalid exit status")
    observed = {line.removeprefix(MARK) for line in lines if line.startswith(MARK)}
    sites = runpy.run_path(str(HARNESS / "diagnostic.py"))["failure_sites"](lines)
    # No dynamic exception names, paths, values, message text or child arguments.
    types = {"AssertionError", "AttributeError", "ConnectionError", "KeyError", "IndexError",
             "TypeError", "NameError", "ValueError", "RuntimeError", "TimeoutError",
             "ReadTimeout", "TimeoutExpired", "APIError", "UnboundLocalError", "OSError"}
    kind = next((m[1] for line in reversed(lines)
                 if (m := re.match(r"^(?:\w+\.)*(\w+)(?::|$)", line)) and m[1] in types), None)
    return {"driver_exit": status, "fixture_sites": sites, "exception_class": kind,
            "reached": {label: label in observed for label in SITES.values()}}


if __name__ == "__main__":
    import os

    if os.environ.get("UNATTENDED_ARM") != "crash":
        raise SystemExit("CREATE crash only")
    if sys.argv[1] == "runner":
        print(runner((HARNESS / "run.sh").read_text()), end="")
    elif sys.argv[1] == "instrument":
        driver = Path(sys.argv[2])
        helper = Path(__file__).with_name("approval.py")
        prepared, grader = runpy.run_path(str(helper))["prepare"](
            driver.read_text(), driver.with_name("auto_acceptance.py").read_bytes())
        driver.with_name("m1_create_approval.py").write_bytes(helper.read_bytes())
        driver.with_name("auto_acceptance_create.py").write_text(grader)
        prepared = runpy.run_path(str(helper.with_name("prepare_journey.py")))["install"](driver, prepared)
        driver.write_text(instrument(prepared))
    elif sys.argv[1] == "report":
        print(json.dumps(report(int(sys.argv[2]), Path(sys.argv[3]).read_text(errors="replace").splitlines())))
    else:
        raise SystemExit("unknown CREATE diagnostic operation")
