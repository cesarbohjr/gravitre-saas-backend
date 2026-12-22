"""Carry the registered paired CREATE reports inside the crash job's result.json."""
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import sys

HERE = Path(__file__).resolve().parent
PAIR = HERE.parent / "m1-create-crash"
APPROVAL = runpy.run_path(str(PAIR / "approval.py"))
JOURNEY = runpy.run_path(str(PAIR / "journey.py"))
REQUIRE = runpy.run_path(str(PAIR / "prepare_journey.py"))["require"]
ORACLE = runpy.run_path(str(HERE / "registered_oracle.py"))
SITES = set(runpy.run_path(str(PAIR / "trace.py"))["SITES"].values())


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def bind(result, stack, driver, journey):
    return {"binding_sha256": digest([stack, result, driver, journey]),
            "create-exit.json": driver, "create-journey.json": journey}


def verify(result, stack, commit, tree, run_id, attempt):
    """Check the original graders at collection and again on the downloaded artifact."""
    if (not stack or stack["artifact"] != "m1-unattended-crash"
            or stack["candidate"] != commit or stack["tree"] != tree
            or not run_id or stack["run_id"] != run_id
            or type(stack["attempt"]) is not int or str(stack["attempt"]) != attempt):
        raise ValueError("Wrong CREATE stack or Actions identity")
    original = result.copy()
    pair = original.pop("paired_create")
    driver, journey = pair["create-exit.json"], pair["create-journey.json"]
    if pair != bind(original, stack, driver, journey):
        raise ValueError("Mismatched CREATE result or stack")
    if (type(driver["driver_exit"]) is not int or driver["driver_exit"] != 0
            or set(driver["reached"]) != SITES
            or any(driver["reached"][site] is not True for site in SITES - {"continuation"})):
        raise ValueError("Incomplete CREATE driver")
    for key in ("control_digest", "run_digest", "candidate_digest", "verdict_refs_digest"):
        if not re.fullmatch("[0-9a-f]{64}", journey[key]):
            raise ValueError("Invalid CREATE identity")
    if (journey["policy"] != "verified-play-ranking/v1"
            or set(journey["checks"]) != set(JOURNEY["CHECKS"])
            or set(journey["ticks"]) != set(JOURNEY["PHASES"])):
        raise ValueError("Unexpected CREATE journey")
    APPROVAL["require_grade"](original, ORACLE, commit, tree)
    REQUIRE(original, journey, ORACLE, JOURNEY)
    return digest(pair)


def collect(directory):
    def read(name):
        return json.loads((directory / name).read_bytes())

    stack = read("stack-proof.json")
    if stack != read("stack-proof-start.json"):
        raise ValueError("CREATE stack changed")
    result = read("result.json")
    if "paired_create" in result:
        raise ValueError("Repeated CREATE collection")
    result["paired_create"] = bind(result, stack, read("create-exit.json"), read("create-journey.json"))
    fingerprint = verify(result, stack, os.environ["GITHUB_SHA"], os.environ["M1_TREE"],
                         os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"])
    path = directory / "result.json"
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(result, sort_keys=True) + "\n")
    pending.replace(path)
    print("Registered paired CREATE passed", *APPROVAL["CHECKS"], fingerprint)


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
