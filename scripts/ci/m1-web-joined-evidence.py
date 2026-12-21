"""Fail closed if full Web qualification loses any signed journey inputs or tests."""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from uuid import UUID

REQUIRED = (
    ("business-outcome-core-proof.test.tsx",
     "shows the same run as unverified before approval and verified only after Core readback"),
    ("m1-consumer-view.test.ts", "holds every M1 rule on the same run's Core answers"),
    ("voice-core-business-outcome-proof.test.tsx",
     "renders the same actual run as verified only after independent Core readback"),
    ("voice-play-pending-front.test.tsx",
     "renders one canonical Play run as pending approval and never verified"),
    ("voice-play-pending-front.test.tsx",
     "renders the same Play run as verified only after separate approval and readback"),
)


def passed(xml):
    cases = ET.fromstring(xml).findall(".//testcase")
    if not cases or any(case.find(tag) is not None for case in cases
                        for tag in ("skipped", "failure", "error")):
        raise ValueError("empty or non-passing test report")
    return cases


def check_inputs(read, sha, tree):
    if read("source.txt").decode().splitlines() != [sha, tree]:
        raise ValueError("checkout mismatch")
    cases = passed(read("core.xml"))
    if len(cases) < 6 or sum(c.get("name") == "test_signed_pcm_to_separately_verified_play" for c in cases) != 1:
        raise ValueError("incomplete signed producer suite")
    pending, final, voice, step, goal = (
        json.loads(read(name + ".json"))
        for name in ("pending", "final", "voice", "core-step", "continuity")
    )
    if not (sha == pending["sourceSha"] == final["sourceSha"] == voice["sourceSha"]
            == step["source_sha"] == goal["source"]):
        raise ValueError("mixed source")
    if not (pending["pendingOutcome"] == final["pending"] == step["pending"]
            and final["completed"] == voice["completed"] == step["completed"]):
        raise ValueError("different original responses")
    run = pending["pendingOutcome"]["id"]
    if not (str(UUID(run)) == run == voice["pending"]["id"] == final["completed"]["id"]):
        raise ValueError("different Voice runs")
    if [s["label"] for s in goal["stages"]] != [
        "before_measurement", "after_attestation", "after_replay"
    ]:
        raise ValueError("incomplete Goal journey")
    for stage in goal["stages"]:
        record, = stage["goals"][stage["originatingGoalId"]]["linkedRecords"]["runs"]
        if not (run == stage["runId"] == stage["voiceOutcome"]["runId"] == record["runId"]):
            raise ValueError("different Goal run")
    print(f"Signed producer passed {len(cases)} cases on {sha} / {tree}. Five inputs share one run.")


def check_web(xml):
    cases = passed(xml)
    for file, title in REQUIRED:
        matches = [c for c in cases if c.get("classname") == "__tests__/gravitre/" + file
                   and c.get("name", "").split(" > ")[-1] == title]
        if len(matches) != 1:
            raise ValueError(f"expected one execution of {file} / {title}")
        print("Joined PASS", title)
    print(f"Web passed {len(cases)} cases including all five joined checks, zero skipped.")


if __name__ == "__main__":
    directory, commit, source_tree, phase = sys.argv[1:]
    folder = Path(directory)
    check_inputs(lambda name: (folder / name).read_bytes(), commit, source_tree)
    if phase == "after":
        check_web((folder / "web.xml").read_bytes())
    elif phase != "before":
        raise ValueError("unknown verification phase")
