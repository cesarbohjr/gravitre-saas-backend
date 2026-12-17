"""Recover archived Nexus audit evidence without turning history into current gate credit.

Run the frozen instrument against the pinned product, not the historical runtime.
Report archive-only references separately from current candidate references.
This runner is provider-free, and never changes the audited manifest's statuses.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text())


def pin(root: Path, commit: str, tree: str) -> None:
    def git(ref: str) -> str:
        return subprocess.check_output(["git", "-C", str(root), "rev-parse", ref], text=True).strip()
    if (git("HEAD"), git("HEAD^{tree}")) != (commit, tree):
        raise RuntimeError("checkout pin mismatch")


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def archive_record(path: Path, fixture: Path) -> dict:
    result = read_json(path)
    prereg_id = result.get("preregistration")
    # Match historical run records to the immutable preregistration and cohort
    # rather than accepting arbitrary JSON bearing a verdict.
    preregs = [read_json(p) for p in (fixture / "app/ml/ablation").glob("intelligence_prereg*.json")]
    matches = [p for p in preregs if p.get("id") == prereg_id]
    if len(matches) != 1:
        raise RuntimeError(f"unknown historical preregistration: {path.name}")
    prereg = matches[0]
    cohort = fixture / "app/ml/ablation" / prereg["cohort"]
    if sha256(cohort) != prereg["cohort_sha256"] or result.get("cohort_sha256") != prereg["cohort_sha256"]:
        raise RuntimeError(f"historical cohort hash mismatch: {path.name}")
    if result.get("gateClosure") is not False or result.get("synthetic") is not True:
        raise RuntimeError(f"unexpected historical gate claim: {path.name}")
    return {
        "path": str(path.relative_to(fixture)),
        "sha256": sha256(path),
        "preregistration": prereg_id,
        "cohort_sha256": prereg["cohort_sha256"],
        "complete": result.get("complete"),
        "arms": {name: {"verdict": arm.get("verdict"), "cases": arm.get("cases")}
                 for name, arm in result["arms"].items()},
        "current_gate_credit": False,
    }


def run(candidate: Path, fixture: Path, output: Path) -> int:
    import app.ml
    import pytest

    # Only the archived instrument is loaded; all product services come from
    # the actual candidate tree (never append the historical app search path).
    fixture_ml = fixture / "app/ml"
    for name in ("nexus_ablation", "plan_ranking_ablation", "intelligence_ablation", "genome_coverage"):
        module = load_module(f"app.ml.{name}", fixture_ml / f"{name}.py")
        setattr(app.ml, name, module)
    from app.services import intelligence_router, objective_capability_composer

    for module in (intelligence_router, objective_capability_composer):
        if not Path(module.__file__).resolve().is_relative_to(candidate):
            raise RuntimeError("historical product code imported")

    report_path = output.with_name("historical-instrument-private.xml")
    tests = [fixture / "tests/ml/test_nexus_ablation.py", fixture / "tests/ml/test_intelligence_ablation.py"]
    rc = int(pytest.main(["-q", "--noconftest", "--import-mode=importlib", f"--junitxml={report_path}",
                          *(str(p) for p in tests)]))
    cases = list(ET.parse(report_path).iter("testcase")) if report_path.exists() else []
    passed = rc == 0 and len(cases) == 16 and not any(
        c.find(t) is not None for c in cases for t in ("failure", "error", "skipped"))
    coverage = app.ml.genome_coverage
    coverage.BACKEND_ROOT = candidate
    manifest = coverage.load_manifest()
    errors = coverage.validate(manifest)
    registries = coverage.live_registries()
    current, historical, unresolved = [], [], []
    for e in manifest["capabilities"]:
        cap = f'{e["registry"]}:{e["id"]}'
        for path in e["influence_evidence"]:
            if (candidate / path).is_file():
                current.append({"capability": cap, "path": path, "sha256": sha256(candidate / path)})
            elif (fixture / path).is_file() and (
                path == "tests/ml/test_nexus_ablation.py" or
                path.startswith("app/ml/ablation/intelligence_result") and path.endswith(".json")
            ):
                historical.append({"capability": cap, "path": path,
                                   "sha256": sha256(fixture / path), "current_gate_credit": False,
                                   "fresh_instrument_replay": passed if path.endswith(".py") else False})
            else:
                unresolved.append({"capability": cap, "path": path})
    # Match exact reference diagnostics only. Never suppress registry, caller,
    # source, status or gate-claim failures.
    archived_diagnostics = {f'{e["capability"]}: evidence {e["path"]} not found' for e in historical}
    other_errors = [e for e in errors if e not in archived_diagnostics]
    adapter_errors = []
    for e in manifest["capabilities"]:
        if e["registry"] == "ml_catalog":
            key = intelligence_router.CATALOG_CAPABILITIES.get(e["id"])
            expected = f"app.services.intelligence_router:{key}" if key else None
        elif e["registry"] == "router_capability":
            expected = f'app.services.intelligence_router:{e["id"]}'
        else:
            continue
        if e["decision_adapter"] != expected:
            adapter_errors.append(f'{e["registry"]}:{e["id"]}')
    records = [
        archive_record(fixture / rel, fixture)
        for rel in sorted({e["path"] for e in historical if e["path"].endswith(".json")})
    ]
    rank = app.ml.plan_ranking_ablation.run()
    summary = coverage.summary(manifest)
    result = {
        "candidate": os.environ["M1_CANDIDATE"], "tree": os.environ["M1_TREE"],
        "historical_commit": os.environ["NEXUS_FIXTURE"], "historical_tree": os.environ["NEXUS_FIXTURE_TREE"],
        "manifest_sha256": sha256(coverage.MANIFEST_PATH),
        "registry_counts": {k: len(v) for k, v in registries.items()},
        "manifest_summary": summary,
        "original_candidate_reference_errors": errors,
        "archive_only_references": historical, "current_reference_locations": current,
        "unresolved_references": unresolved, "nonarchive_validation_errors": other_errors,
        "adapter_drift": adapter_errors,
        "historical_model_reports": records,
        "offline_instrument": {"executed": len(cases), "passed": passed},
        "fresh_matched_ranking": rank,
        "registry_and_archive_reconciliation_pass": passed and not unresolved and not other_errors and not adapter_errors,
        "live_provider": False, "m1_certified": False,
    }
    output.write_text(json.dumps(result, indent=2, sort_keys=True))
    print(json.dumps({k: result[k] for k in ("candidate", "tree", "registry_counts", "manifest_summary",
        "offline_instrument", "adapter_drift", "unresolved_references", "nonarchive_validation_errors",
        "registry_and_archive_reconciliation_pass", "m1_certified")}, sort_keys=True))
    return int(not result["registry_and_archive_reconciliation_pass"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("candidate")
    parser.add_argument("fixture")
    parser.add_argument("output")
    args = parser.parse_args()
    candidate, fixture, output = map(lambda p: Path(p).resolve(), (args.candidate, args.fixture, args.output))
    pin(candidate.parent, os.environ["M1_CANDIDATE"], os.environ["M1_TREE"])
    pin(fixture.parent, os.environ["NEXUS_FIXTURE"], os.environ["NEXUS_FIXTURE_TREE"])
    sys.exit(run(candidate, fixture, output))
