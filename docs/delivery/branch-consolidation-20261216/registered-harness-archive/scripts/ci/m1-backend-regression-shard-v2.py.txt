"""Deterministic M1 inventory and actual pytest-node accounting.

JUnit entries may represent auxiliary subtests, rather than collected nodes.
Retain raw JUnit for forensic diagnostics, but prove coverage independently
using the selected node IDs and each node's setup/call/teardown reports.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import pytest


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class RegressionShard:
    def __init__(self, index: int, total: int):
        if not 0 <= index < total:
            raise ValueError("invalid shard identity")
        self.index = index
        self.total = total
        self.inventory: list[str] = []
        self.selected: list[str] = []
        self.final_selection: list[str] = []
        self.reports: dict[str, list[tuple[str, str]]] = {}
        self.auxiliary: Counter[str] = Counter()
        self.errors: list[dict] = []

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(self, config, items):
        kept, other = [], []
        for item in items:
            case_id = digest(item.nodeid)
            self.inventory.append(case_id)
            module = item.nodeid.split("::", 1)[0]
            if int(digest(module)[:8], 16) % self.total == self.index:
                kept.append(item)
                self.selected.append(case_id)
            else:
                other.append(item)
        config.hook.pytest_deselected(items=other)
        items[:] = kept

    def pytest_collection_finish(self, session):
        self.final_selection = [digest(item.nodeid) for item in session.items]

    def pytest_runtest_logreport(self, report):
        node = digest(report.nodeid)
        # Pytest 9 built-in subtests and earlier pytest-subtests emit a
        # SubtestReport/SubTestReport sharing the parent's nodeid.
        aux = type(report).__name__.lower() == "subtestreport"
        if aux:
            self.auxiliary[report.outcome] += 1
        else:
            self.reports.setdefault(node, []).append((report.when, report.outcome))
        if report.failed:
            self.errors.append({"node": node, "phase": report.when, "auxiliary": aux})
        if node not in self.selected:
            self.errors.append({"node": node, "phase": "unexpected_report", "auxiliary": aux})

    def summarize(self):
        assigned = set(self.selected)
        completed = []
        skipped = []
        invalid = []
        for node, phases in self.reports.items():
            counts = Counter(phase for phase, _ in phases)
            statuses = dict(phases)
            # A skipped/failing setup legitimately prevents the call phase,
            # but a completed teardown report is still required.
            if (counts["setup"] != 1 or counts["teardown"] != 1
                or counts["call"] != (1 if statuses.get("setup") == "passed" else 0)
                or any(p not in {"setup", "call", "teardown"} for p in counts)
                or any(s not in {"passed", "failed", "skipped"} for _, s in phases)):
                invalid.append(node)
                continue
            completed.append(node)
            if "skipped" in statuses.values():
                skipped.append(node)
        return {
            "assigned": sorted(self.selected),
            "executed_ids": sorted(completed),
            "executed": len(completed),
            "missing": sorted(assigned - set(completed)),
            "unexpected": sorted(set(self.reports) - assigned),
            "invalid_phases": sorted(invalid),
            "selection_changed": sorted(self.final_selection) != sorted(self.selected),
            "errors": self.errors,
            "skipped": len(skipped),
            "skipped_ids": sorted(skipped),
            "auxiliary_reports": dict(self.auxiliary),
        }


def shard_pass(evidence: dict) -> bool:
    assigned = evidence["assigned"]
    executed = evidence["executed_ids"]
    return (
        evidence["exit"] == 0 and bool(assigned)
        and len(assigned) == len(set(assigned))
        and sorted(assigned) == sorted(executed)
        and evidence["executed"] == len(executed)
        and not any(evidence[k] for k in (
            "missing", "unexpected", "invalid_phases", "selection_changed", "errors"))
        and evidence["auxiliary_reports"].get("failed", 0) == 0
    )


def run(root: Path, index: int, total: int):
    plugin = RegressionShard(index, total)
    xml = root / "private-regression.xml"
    result = int(pytest.main(["-q", f"--junitxml={xml}"], plugins=[plugin]))
    cases = list(ET.parse(xml).iter("testcase")) if xml.exists() else []
    evidence = {
        "schema": 2, "checkout": os.environ["M1_CANDIDATE"], "tree": os.environ["M1_TREE"],
        "index": index, "total": total, "collected": len(plugin.inventory),
        "collection_hash": digest("\n".join(sorted(plugin.inventory))),
        "junit_records": len(cases), "exit": result, **plugin.summarize(),
    }
    # The XML remains a separate fail-closed check, not the coverage counter.
    evidence["junit_errors"] = sum(
        any(c.find(kind) is not None for kind in ("failure", "error")) for c in cases)
    evidence["passed"] = bool(cases) and shard_pass(evidence) and evidence["junit_errors"] == 0
    (root / "backend-shard.json").write_text(json.dumps(evidence))
    print(json.dumps({k: v for k, v in evidence.items() if k not in ("assigned", "executed_ids", "skipped_ids")}))
    return int(not evidence["passed"])


def verify(directory: Path, checkout: str, tree: str, count: int):
    evidence = [json.loads(path.read_text()) for path in directory.glob("*/backend-shard.json")]
    assigned = [item for shard in evidence for item in shard["assigned"]]
    inventories = {(shard["collected"], shard["collection_hash"]) for shard in evidence}
    passed = (
        len(evidence) == count and {shard["index"] for shard in evidence} == set(range(count))
        and all((s["checkout"], s["tree"], s["total"]) == (checkout, tree, count) for s in evidence)
        and inventories == {(len(assigned), digest("\n".join(sorted(assigned))))}
        and len(set(assigned)) == len(assigned) and bool(assigned)
        and all(s.get("schema") == 2 and s.get("passed") and s.get("junit_records", 0) > 0
                and s["junit_errors"] == 0 and shard_pass(s) for s in evidence)
    )
    print(json.dumps({"checkout": checkout, "tree": tree, "tests": len(assigned),
                      "skipped": sum(s["skipped"] for s in evidence), "passed": passed,
                      "m1_certified": False}, sort_keys=True))
    return int(not passed)


if __name__ == "__main__":
    command, *args = sys.argv[1:]
    if command == "run":
        sys.exit(run(Path(args[0]), int(args[1]), int(args[2])))
    if command == "verify":
        sys.exit(verify(Path(args[0]), args[1], args[2], int(args[3])))
    raise SystemExit(2)
