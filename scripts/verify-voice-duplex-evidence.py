"""Validate Core's provider-free duplex baseline. Not live Voice certification."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

BROWSER_CASES = {
    "mic open streams PCM and completes a session turn",
    "mic PCM reaches the server pipeline and the spoken reply plays back",
}
SUITES = ("cancellation", "pcm", "browser")


def read_cases(path: Path) -> set[str]:
    report = ET.parse(path)
    cases = list(report.iter("testcase"))
    identities = set()
    names = set()
    if not cases:
        raise ValueError(f"{path.name}: no executed cases")
    for case in cases:
        name = case.get("name")
        key = (case.get("classname"), name)
        if not name or key in identities:
            raise ValueError(f"{path.name}: missing or duplicate case identity")
        if any(case.find(tag) is not None for tag in ("failure", "error", "skipped")):
            raise ValueError(f"{path.name}: unsuccessful case {name}")
        identities.add(key)
        names.add(name.rsplit(" › ", 1)[-1])
    if len(identities) != len(names) and path.stem == "browser":
        raise ValueError(f"{path.name}: duplicate browser scenario")
    return names


def manifest(
    root: Path, expected_sha: str, checked_sha: str, results: dict[str, str],
    run_id: str, run_attempt: str,
) -> dict:
    evidence = tuple(["source-sha.txt", *(f"{name}.xml" for name in SUITES)])
    result = {
        "scope": "Core provider-free browser and PCM baseline",
        "live_certification": "NOT RUN",
        "full_voice_matrix": "NOT RUN",
        "expected_sha": expected_sha,
        "source_sha": checked_sha,
        "run_id": run_id,
        "run_attempt": run_attempt,
        "steps": results,
        "sha256": {
            name: hashlib.sha256((root / name).read_bytes()).hexdigest()
            for name in evidence if (root / name).is_file()
        },
        "passed": False,
    }
    try:
        if not re.fullmatch(r"[0-9a-f]{40}", expected_sha) or checked_sha != expected_sha:
            raise ValueError("checkout does not match expected source commit")
        if (root / "source-sha.txt").read_text(encoding="utf-8").strip() != expected_sha:
            raise ValueError("recorded source does not match expected commit")
        if set(results) != set(SUITES) or any(results[name] != "success" for name in SUITES):
            raise ValueError("required runner step missing, failed or skipped")
        cases = {name: read_cases(root / f"{name}.xml") for name in SUITES}
        if cases["browser"] != BROWSER_CASES:
            raise ValueError("Core browser scenario list differs from the expected baseline")
        result["cases"] = {name: sorted(titles) for name, titles in cases.items()}
        result["passed"] = True
    except (ValueError, OSError, ET.ParseError) as exc:
        result["reason"] = str(exc)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    for arg in ("expected-sha", "checked-sha", "run-id", "run-attempt", *SUITES):
        parser.add_argument(f"--{arg}", required=True)
    args = parser.parse_args()
    args.root.mkdir(parents=True, exist_ok=True)
    record = manifest(
        args.root, args.expected_sha, args.checked_sha, {s: getattr(args, s) for s in SUITES},
        args.run_id, args.run_attempt,
    )
    (args.root / "manifest.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    if not record["passed"]:
        print(record["reason"])
    return 0 if record["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
