"""Run and reconcile deterministic, exact-pin backend qualification partitions."""
import hashlib
import json
import os
import re
import runpy
import sys
import time
from pathlib import Path
import xml.etree.ElementTree as ET

# These original tests require the disposable authenticated Supabase stack.
# They remain in the FULL collection and must be executed by the existing
# MSP qualification job on the same commit/tree; none is waived or inferred.
MSP_STACK_MODULES = frozenset({
    "tests/integration/test_msp_owner_create.py",
    "tests/integration/test_workspace_creation_registered.py",
    "tests/integration/test_voice_assignment_registered.py",
    "tests/integration/test_msp_database_security.py",
    "tests/integration/test_msp_rest_isolation.py",
    "tests/integration/test_msp_live_acceptance.py",
})
MSP_QUALIFICATION_MODULES = MSP_STACK_MODULES | {
    "tests/db/test_atomic_workspace_creation_pg.py",
    "tests/integration/test_msp_local_config.py",
}
SHARD_COUNT = 10
SANDBOX = runpy.run_path(str(Path(__file__).with_name("m1-provider-sandbox-readonly.py")))
PROVIDER_NODES = {SANDBOX["FILE"] + "::" + name for name in SANDBOX["TESTS"]}


def verify_provider(directory, checkout, tree):
    path = directory / "m1-dedicated-provider-sandbox-proof/result.json"
    if not path.is_file():
        return False
    report = json.loads(path.read_text())
    required = {
        "candidate": checkout, "tree": tree, "sandbox_tests": "PASS",
        "required_variables": 19, "missing_variable_names": [], "blockers": [],
        "pytest_exit": 0, "blocked_outbound_attempts": 0, "exact_census": True,
        "collected": 4, "skips": 0, "failures": 0, "passed": sorted(SANDBOX["TESTS"]),
        "m1_certified": False,
    }
    return len(PROVIDER_NODES) == 4 and all(
        type(report.get(k)) is type(v) and report[k] == v for k, v in required.items()
    )

_HASH = re.compile(r"[0-9a-f]{64}")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def module_shard(module):
    """Preserve six completed bucket assignments; split the two timed-out buckets."""
    value = int(digest(module)[:8], 16)
    bucket = value % 8
    if bucket in (2, 6) and (value // 8) % 2:
        return {2: 8, 6: 9}[bucket]
    return bucket


def atomic_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, sort_keys=True))
    temporary.replace(path)


class RegressionShard:
    def __init__(self, index, total, progress):
        if total != SHARD_COUNT or not 0 <= index < total:
            raise ValueError("invalid registered shard")
        self.index = index
        self.total = total
        self.inventory = []
        self.selected = []
        self.msp_assigned = {module: [] for module in sorted(MSP_STACK_MODULES)}
        self.executed = []
        self.progress = progress
        self.started = time.monotonic()
        self._progress("collecting")

    def _progress(self, phase, nodeid=None):
        module = nodeid.split("::", 1)[0] if nodeid else None
        # Report identity and counts only; never captured stderr, parameter
        # values, URLs, credentials, templates or assertion bodies.
        if module is not None and not re.fullmatch(r"tests/[A-Za-z0-9_./-]+\.py", module):
            module = None
        atomic_json(self.progress, {
            "checkout": os.environ["M1_CANDIDATE"], "tree": os.environ["M1_TREE"],
            "index": self.index, "total": self.total, "phase": phase,
            "assigned": len(self.selected), "completed": len(self.executed),
            "case_id": digest(nodeid) if nodeid else None, "module": module,
            "elapsed_seconds": int(time.monotonic() - self.started),
        })

    def pytest_collection_modifyitems(self, config, items):
        kept, other = [], []
        for item in items:
            case_id = digest(item.nodeid)
            self.inventory.append(case_id)
            module = item.nodeid.split("::", 1)[0]
            if item.nodeid in PROVIDER_NODES:
                # Keep the exact IDs in the full collection. Only the protected
                # environment can run these four, with its own required proof.
                other.append(item)
            elif module in self.msp_assigned:
                self.msp_assigned[module].append(case_id)
                other.append(item)
            elif module_shard(module) == self.index:
                kept.append(item)
                self.selected.append(case_id)
            else:
                other.append(item)
        config.hook.pytest_deselected(items=other)
        items[:] = kept
        self._progress("collected")

    def pytest_runtest_logstart(self, nodeid, location):
        self._progress("running", nodeid)

    def pytest_runtest_logfinish(self, nodeid, location):
        self.executed.append(digest(nodeid))
        self._progress("finished", nodeid)


def run(root, index, total):
    import pytest

    plugin = RegressionShard(index, total, root / "backend-progress.json")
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
        "assigned": sorted(plugin.selected), "executed": len(cases),
        "executed_ids": sorted(plugin.executed),
        "msp_assigned": {module: sorted(ids) for module, ids in plugin.msp_assigned.items()},
        "errors": errors, "skipped": len(skipped_cases), "skipped_cases": skipped_cases, "exit": result,
    }
    atomic_json(root / "backend-shard.json", evidence)
    plugin._progress("complete")
    print(json.dumps({key: value for key, value in evidence.items()
                      if key not in {"assigned", "executed_ids", "msp_assigned"}}))
    return int(result != 0 or not cases or bool(errors) or bool(skipped_cases)
               or len(cases) != len(plugin.selected) or sorted(plugin.executed) != sorted(plugin.selected))


def verify_msp(report, expected, checkout, tree, migration_tree, migration_count):
    """Require actual same-pin MSP executions with exact original pytest identities."""
    if not isinstance(report, dict):
        return False
    if ((report.get("candidate"), report.get("tree"), report.get("migration_tree"), report.get("migration_count"))
            != (checkout, tree, migration_tree, migration_count)
            or report.get("passed") is not True or report.get("unexpected_tests") is not False
            or any(type(report.get(k)) is not int or report[k] != 0 for k in
                   ("seed_exit", "pytest_exit", "denied_ipv4_packets", "denied_ipv6_packets"))):
        return False
    cases = report.get("cases")
    per_file = report.get("per_file")
    if not isinstance(cases, list) or not cases or not isinstance(per_file, dict):
        return False
    by_file = {}
    seen = set()
    for case in cases:
        if not isinstance(case, dict):
            return False
        key = case.get("file")
        cid = case.get("case_id")
        if (not isinstance(key, str) or not isinstance(cid, str) or not _HASH.fullmatch(cid)
                or cid in seen or case.get("status") != "passed"):
            return False
        seen.add(cid)
        by_file.setdefault(key, []).append(cid)
    if set(by_file) != MSP_QUALIFICATION_MODULES or set(by_file) != set(per_file) or any(
        per_file[module] != {"passed": len(ids), "nonpassing": 0} for module, ids in by_file.items()
    ):
        return False
    return (set(expected) == MSP_STACK_MODULES
            and all(expected[module] and sorted(by_file.get(module, [])) == expected[module]
                    for module in MSP_STACK_MODULES))


def verify(directory, checkout, tree, count, migration_tree, migration_count, *, provider_deferred=False):
    evidence = [json.loads(path.read_text()) for path in directory.glob("*/backend-shard.json")]
    assigned = [item for shard in evidence for item in shard["assigned"]]
    inventories = {(shard["collected"], shard["collection_hash"]) for shard in evidence}
    expected_msp = evidence[0].get("msp_assigned", {}) if evidence else {}
    msp_ids = [item for ids in expected_msp.values() for item in ids]
    combined = assigned + msp_ids + [digest(node) for node in PROVIDER_NODES]
    provider_passed = verify_provider(directory, checkout, tree)
    msp_path = directory / "msp-qualification-result" / "msp-qualification-result.json"
    msp_report = json.loads(msp_path.read_text()) if msp_path.is_file() else None
    msp_passed = verify_msp(msp_report, expected_msp, checkout, tree, migration_tree, migration_count)
    inventory_passed = (
        count == SHARD_COUNT and len(evidence) == count
        and {shard["index"] for shard in evidence} == set(range(count))
        and all((shard["checkout"], shard["tree"], shard["total"]) == (checkout, tree, count) for shard in evidence)
        and all(shard.get("msp_assigned") == expected_msp for shard in evidence)
        and len(inventories) == 1 and inventories.pop() == (len(combined), digest("\n".join(sorted(combined))))
        and len(set(combined)) == len(combined) and bool(combined)
        and all(_HASH.fullmatch(item) for item in combined)
        and all(shard["assigned"] == shard.get("executed_ids")
                and shard["executed"] == len(shard["assigned"]) and not shard["errors"]
                and shard["skipped"] == 0 and shard["exit"] == 0 for shard in evidence)
    )
    engineering_passed = inventory_passed and msp_passed
    passed = engineering_passed and provider_passed
    proof_dir = directory / "m1-dedicated-provider-sandbox-proof"
    deferred = provider_deferred and not proof_dir.exists()
    provider_status = "PASS" if provider_passed else "OPEN"
    if provider_deferred:
        provider_status = "DEFERRED" if deferred else "CONFLICT"
    report_ok = engineering_passed and (deferred if provider_deferred else provider_passed)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as stream:
            print("### Backend regression inventory", file=stream)
            print(f"- Engineering inventory: {'ENGINEERING_QUALIFIED' if engineering_passed else 'OPEN'} "
                  f"(general: {len(assigned)} assigned, MSP: {len(msp_ids)} assigned).", file=stream)
            print(f"- Dedicated provider cases ({len(PROVIDER_NODES)}): {provider_status}.", file=stream)
            print("- Production acceptance: OPEN. M1 certification: OPEN.", file=stream)
    print(json.dumps({
        "checkout": checkout, "tree": tree, "migration_tree": migration_tree,
        "migration_count": migration_count, "tests": len(combined),
        "engineering_inventory_status": "ENGINEERING_QUALIFIED" if engineering_passed else "OPEN",
        "provider_status": provider_status, "production_accepted": False,
        "provider_cases": sorted(PROVIDER_NODES),
        "provider_assigned": len(PROVIDER_NODES), "provider_exact_passed": provider_passed,
        "general_assigned": len(assigned), "msp_assigned": len(msp_ids),
        "msp_exact_passed": msp_passed, "general_inventory_passed": inventory_passed,
        "missing_shards": sorted(set(range(count)) - {shard["index"] for shard in evidence}),
        "skipped": sum(shard["skipped"] for shard in evidence),
        "skipped_cases": [case for shard in evidence for case in shard.get("skipped_cases", [])],
        "passed": passed, "m1_certified": False,
    }, sort_keys=True))
    return int(not report_ok)


if __name__ == "__main__":
    command, *args = sys.argv[1:]
    if command == "run":
        sys.exit(run(Path(args[0]), int(args[1]), int(args[2])))
    if command in {"verify", "verify-engineering-deferred"}:
        sys.exit(verify(Path(args[0]), args[1], args[2], int(args[3]), args[4], int(args[5]),
                        provider_deferred=command == "verify-engineering-deferred"))
    raise SystemExit(2)
