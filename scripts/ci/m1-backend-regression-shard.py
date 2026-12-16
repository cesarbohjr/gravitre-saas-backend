"""Run one deterministic module shard of the pinned backend regression."""
import hashlib
import json
import os
import sys
from pathlib import Path
import xml.etree.ElementTree as ET

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class RegressionShard:
    def __init__(self, index, total):
        self.index = index
        self.total = total
        self.inventory = []
        self.selected = []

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


def run(root, index, total):
    import pytest

    plugin = RegressionShard(index, total)
    xml = root / "private-regression.xml"
    result = int(pytest.main(["-q", f"--junitxml={xml}"], plugins=[plugin]))
    cases = list(ET.parse(xml).iter("testcase")) if xml.exists() else []
    errors = [{"class": case.get("classname"), "test": case.get("name")}
              for case in cases if any(case.find(kind) is not None for kind in ("failure", "error"))]
    skipped_cases = [{"class": case.get("classname"), "test": case.get("name")}
                     for case in cases if case.find("skipped") is not None]
    evidence = {
        "checkout": os.environ["M1_CANDIDATE"], "tree": os.environ["M1_TREE"],
        "index": index, "total": total, "collected": len(plugin.inventory),
        "collection_hash": digest("\n".join(sorted(plugin.inventory))),
        "assigned": sorted(plugin.selected), "executed": len(cases), "errors": errors,
        "skipped": len(skipped_cases), "skipped_cases": skipped_cases, "exit": result,
    }
    (root / "backend-shard.json").write_text(json.dumps(evidence))
    print(json.dumps({key: value for key, value in evidence.items() if key != "assigned"}))
    return int(result != 0 or not cases or bool(errors) or bool(skipped_cases) or len(cases) != len(plugin.selected))


def verify(directory, checkout, tree, count):
    evidence = [json.loads(path.read_text()) for path in directory.glob("*/backend-shard.json")]
    assigned = [item for shard in evidence for item in shard["assigned"]]
    inventories = {(shard["collected"], shard["collection_hash"]) for shard in evidence}
    passed = (
        len(evidence) == count and {shard["index"] for shard in evidence} == set(range(count))
        and all((shard["checkout"], shard["tree"], shard["total"]) == (checkout, tree, count) for shard in evidence)
        and len(inventories) == 1 and inventories.pop() == (len(assigned), digest("\n".join(sorted(assigned))))
        and len(set(assigned)) == len(assigned) and bool(assigned)
        and all(shard["executed"] == len(shard["assigned"]) and not shard["errors"] and shard["skipped"] == 0 and shard["exit"] == 0
                for shard in evidence)
    )
    print(json.dumps({"checkout": checkout, "tree": tree, "tests": len(assigned),
                      "skipped": sum(shard["skipped"] for shard in evidence),
                      "skipped_cases": [case for shard in evidence for case in shard.get("skipped_cases", [])],
                      "passed": passed,
                      "m1_certified": False}, sort_keys=True))
    return int(not passed)


if __name__ == "__main__":
    command, *args = sys.argv[1:]
    if command == "run":
        sys.exit(run(Path(args[0]), int(args[1]), int(args[2])))
    if command == "verify":
        sys.exit(verify(Path(args[0]), args[1], args[2], int(args[3])))
    raise SystemExit(2)
