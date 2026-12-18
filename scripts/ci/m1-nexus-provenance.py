"""Read-only provenance audit. Historical artifacts are not exact-head product evidence."""
from __future__ import annotations
import hashlib
import importlib.util
from importlib import metadata
import json
from pathlib import Path
import sys
import time
from collections import defaultdict

candidate, fixture, output = map(Path, sys.argv[1:4])
product_commit, product_tree, migration_tree, migration_count = sys.argv[4:]
migration_count = int(migration_count)
candidate, fixture = candidate.resolve(), fixture.resolve()
module_dir = fixture / "app/ml"
spec = importlib.util.spec_from_file_location("m1_coverage", module_dir / "genome_coverage.py")
coverage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(coverage)
coverage.BACKEND_ROOT = candidate

# Only immutable historical report/test files may be resolved in the other checkout.
# Source modules, runtime callers and candidate-owned evidence always resolve on the candidate.
HISTORY = {
    "app/ml/ablation/intelligence_result.json": "6a8db80c01f746a8e302370eebf12b97b06271a4",
    "app/ml/ablation/intelligence_result_v2.json": "142a289f4b56abfd0d8a3e57fa801c254ccf9740",
    "app/ml/ablation/intelligence_result_v3.json": "7ad74ef13a6e4d973a053506a5120e0cc25301b6",
    "tests/ml/test_nexus_ablation.py": "fb7f135d8151cfcf306127361827f8f7edb84203",
}
def blob(path):
    if not path.is_file():
        return None
    data = path.read_bytes()
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()

manifest_digest = hashlib.sha256(coverage.MANIFEST_PATH.read_bytes()).hexdigest()
if manifest_digest != "5f43e4db509fd1cc056569568c9aec7c7a0adb6ae36fd02ca87ec5a3feef0f6b":
    raise SystemExit("historical manifest digest mismatch")
manifest = coverage.load_manifest()
entries = manifest["capabilities"]
callers = {p for e in entries for p in e["runtime_callers"]}
sources = {e["source"].replace(".", "/") + ".py" for e in entries if e["source"]}
assert not ((callers | sources) & HISTORY.keys())
verified = {name: blob(fixture / name) == digest for name, digest in HISTORY.items()}
if not all(verified.values()):
    raise SystemExit("historical evidence blob verification failed")
native = coverage._exists
def scoped_exists(name):
    return native(name) or (name in HISTORY and verified[name])
coverage._exists = scoped_exists

registries = coverage.live_registries()
errors = coverage.validate(manifest, registries=registries)
summary = coverage.summary(manifest)
# Do not infer exact-head quality from a historical report or manipulate its gate.
reports = {}
for name in HISTORY:
    if not name.endswith(".json"):
        continue
    report = json.loads((fixture / name).read_text())
    arms = report.get("arms") or {}
    control = arms.get("control_identical_input") or {}
    valid = report.get("complete") is True and report.get("synthetic") is True and control.get("verdict") == "no_value"
    checks = {
        "synthetic": report.get("synthetic") is True,
        "no_gate_closure_claim": report.get("gateClosure") is False,
        "case_counts_consistent": bool(arms) and all(
            type(x.get("cases")) is int and x["cases"] > 0 and x["cases"] ==
            sum(x.get(key, -1) for key in ("full_wins","ablated_wins","ties")) for x in arms.values()),
        "intervals_finite_ordered": all(len(x.get("ci95", [])) == 2 and
             -1 <= x["ci95"][0] <= x["ci95"][1] <= 1 and -1 <= x["net_preference"] <= 1
             and 0 <= x["influence_rate"] <= 1 for x in arms.values()),
    }
    reports[name] = {"historical_integrity": all(checks.values()), "checks": checks,
                     "negative_control_valid_and_complete": valid, "control":control.get("verdict"),
                     "capability_verdicts": {k:v.get("verdict") for k,v in arms.items() if k!="control_identical_input"},
                     "exact_head_influence_certified": False}


# Restore the original deterministic, preregistered plan-ranking instrument
# byte-for-byte. Its historical result is a comparison baseline, not the
# successor's result; the following run imports ONLY the successor planner.
PLAN_RANKING_ORIGINALS = {
    "app/ml/nexus_ablation.py": "ff54a47f448398f794e15b90c3ca9e41ab7d48ae",
    "app/ml/plan_ranking_ablation.py": "a1d8c7f02254e8d10b0cad249d36fb8d6f183fc1",
    "app/ml/ablation/plan_ranking_cohort.json": "2d402ca2b5a09b9ea874a08564bd7319cddfc894",
    "app/ml/ablation/plan_ranking_prereg.json": "ed03d078daddb1860ff5ad47e3958611bb1258fa",
    "app/ml/ablation/plan_ranking_result.json": "1e0232a08caeb8f8ed9ef7d69ab14bc385cdca89",
    "tests/ml/test_nexus_ablation.py": "fb7f135d8151cfcf306127361827f8f7edb84203",
    "scripts/generate_plan_ranking_cohort.py": "a837b1f7d33400501a221c9771caed37021794c2",
}
plan_originals_verified = {
    name: blob(fixture / name) == digest == blob(candidate / name)
    for name, digest in PLAN_RANKING_ORIGINALS.items()
}
if not all(plan_originals_verified.values()):
    raise SystemExit("plan-ranking original blob verification failed")

from app.ml import nexus_ablation, plan_ranking_ablation
from app.services import objective_capability_composer, strategy_performance_ledger

for module in (nexus_ablation, plan_ranking_ablation, objective_capability_composer, strategy_performance_ledger):
    if not Path(module.__file__).resolve().is_relative_to(candidate):
        raise SystemExit("plan-ranking source not on successor tree")

prereg = nexus_ablation.load_preregistration(plan_ranking_ablation.PREREGISTRATION)
cases = nexus_ablation.load_frozen_cohort(prereg, plan_ranking_ablation.ABLATION_DIR)
durations = defaultdict(list)

def observed_decision(case, disabled):
    arm = next(iter(disabled)) if disabled else "full"
    start = time.perf_counter_ns()
    decision = plan_ranking_ablation.decide(case, disabled)
    durations[arm].append(time.perf_counter_ns() - start)
    return decision

plan_report = nexus_ablation.run_ablation(prereg, cases, observed_decision)
historical_plan = json.loads((fixture / "app/ml/ablation/plan_ranking_result.json").read_text())
plan_checks = {
    "synthetic_cohort": prereg.get("synthetic") is True,
    "original_result_reproduced": plan_report == historical_plan,
    "positive_component_contributes": plan_report["components"]["strategy_ledger"]["verdict"] == "contributes",
    "negative_control_null": plan_report["components"]["control_unused_input"]["verdict"] == "no_value",
    "no_certification_claim": plan_report["gateClosure"] is False,
    "all_arms_measured": set(durations) == {"full", *prereg["components"]}
        and all(len(samples) == len(cases) for samples in durations.values()),
}

def timing(samples):
    ranked = sorted(samples)
    return {"cases": len(samples), **{
        f"p{p}_ms": round(ranked[(len(ranked) * p + 99) // 100 - 1] / 1_000_000, 6)
        for p in (50, 95, 99)
    }}

dependency_versions = sorted({(d.metadata["Name"], d.version) for d in metadata.distributions() if d.metadata["Name"]})
plan_evaluation = {
    "candidate_commit": product_commit,
    "candidate_tree": product_tree,
    "migration_tree": migration_tree,
    "migration_count": migration_count,
    "python_version": sys.version.split()[0],
    "dependency_versions": dependency_versions,
    "dependency_versions_sha256": hashlib.sha256(json.dumps(dependency_versions).encode()).hexdigest(),
    "model_versions": [],  # deterministic planner; no model or provider invocation
    "evaluation_id": prereg["id"],
    "matched_registry_entries": ["architecture_registry:reinforcement_learning", "learning_layer:strategy_performance_ledger"],
    "shared_evaluation_not_two_independent_runs": True,
    "source_blobs": {
        str(Path(module.__file__).resolve().relative_to(candidate)): blob(Path(module.__file__))
        for module in (nexus_ablation, plan_ranking_ablation, objective_capability_composer, strategy_performance_ledger)
    },
    "original_blobs_verified": plan_originals_verified,
    "preregistration_sha256": nexus_ablation.cohort_sha256(plan_ranking_ablation.PREREGISTRATION),
    "checks": plan_checks,
    "report": plan_report,
    "timings": {arm: timing(samples) for arm, samples in durations.items()},
    "timing_scope": "descriptive planner-call wall time, including cold imports; no registered latency gate",
    "provider_calls": 0,
    "synthetic": True,
    "business_outcome_or_live_learning_certified": False,
    "gate_closed": False,
}

# Recover the original pairwise instrument and all three frozen synthetic cohorts.
# A paid generator/judge is NOT instantiated. Replay only actual candidate-owned
# evidence serialization for each preregistered eligible arm and null control;
# negative-control equality here is input parity, NOT model-judgment quality.
PAIRWISE_ORIGINALS = {
    "app/ml/intelligence_ablation.py": "6cb09879f1f55526dee816eb8372fe9e442b995b",
    "app/ml/ablation/intelligence_prereg.json": "c9e61349878515f2c24e622042f46f4e9f8c84a5",
    "app/ml/ablation/intelligence_cohort.json": "f327c90a01e57e2ea31f2bd91d0091f44bbb43de",
    "app/ml/ablation/intelligence_prereg_v2.json": "d2994f1ee8c8210c0217565b8a7dd7e6e8433063",
    "app/ml/ablation/intelligence_cohort_v2.json": "1d8ed63726833537b7cfcf5bde985da7957961d6",
    "app/ml/ablation/intelligence_prereg_v3.json": "b7def5c73020571cc92212ba533a9de6884c6e06",
    "app/ml/ablation/intelligence_cohort_v3.json": "eb84667bc6d1156417430137ce09e6e52c092df0",
    "tests/ml/test_intelligence_ablation.py": "86e97f16f9a66f96af80e686e4171077ce2e9632",
    "scripts/generate_intelligence_ablation_cohort.py": "c317b360a1c40fff4601e23a64fe864a77f6ae7b",
}
pairwise_originals_verified = {
    name: blob(fixture / name) == digest == blob(candidate / name)
    for name, digest in PAIRWISE_ORIGINALS.items()
}
if not all(pairwise_originals_verified.values()):
    raise SystemExit("pairwise original blob verification failed")

from app.ml import intelligence_ablation
from app.services import intelligence_router

for module in (intelligence_ablation, intelligence_router):
    if not Path(module.__file__).resolve().is_relative_to(candidate):
        raise SystemExit("pairwise evidence source not on successor tree")

def parse_evidence(text):
    start, end = "<intelligence_evidence>", "</intelligence_evidence>"
    if text.count(start) != 1 or text.count(end) != 1:
        raise ValueError("pairwise evidence envelope missing or ambiguous")
    return json.loads(text.split(start, 1)[1].split(end, 1)[0])

pairwise_input_runs = []
for suffix, path in (
    ("", intelligence_ablation.PREREG_PATH),
    ("_v2", intelligence_ablation.PREREG_V2_PATH),
    ("_v3", intelligence_ablation.PREREG_V3_PATH),
):
    registered = nexus_ablation.load_preregistration(path)
    cohort = nexus_ablation.load_frozen_cohort(registered, intelligence_ablation.ABLATION_DIR)
    checks = {"synthetic_cohort": registered.get("synthetic") is True,
              "unique_cases": len({case["id"] for case in cohort}) == len(cohort),
              "exact_single_slot_removal": True, "identical_control_input": True}
    counts = {arm: 0 for arm in registered["components"]}
    status_only = {arm: 0 for arm in registered["components"] if arm != intelligence_ablation.CONTROL}
    for case in cohort:
        full_text = intelligence_ablation.evidence_block(case)
        full = parse_evidence(full_text)
        for arm in registered["components"]:
            if arm == intelligence_ablation.CONTROL:
                checks["identical_control_input"] &= (
                    intelligence_ablation.evidence_block(case, None) == full_text)
            else:
                if not intelligence_ablation.informative(case, arm):
                    continue
                slot = full.get(arm, {})
                if not isinstance(slot, dict) or slot.get("status") in intelligence_router._STATUS_ONLY_EVIDENCE:
                    status_only[arm] += 1
                dropped = parse_evidence(intelligence_ablation.evidence_block(case, arm))
                checks["exact_single_slot_removal"] &= (
                    arm in full and dropped == {key: value for key, value in full.items() if key != arm})
            counts[arm] += 1
    historic = json.loads((fixture / ("app/ml/ablation/intelligence_result" + suffix + ".json")).read_text())
    historical_counts = {arm: data["cases"] for arm, data in historic["arms"].items()}
    checks["original_preregistration_and_matched_input_denominator"] = (
        historic["preregistration"] == registered["id"]
        and historic["cohort_sha256"] == registered["cohort_sha256"]
        and set(counts) == set(historical_counts)
        and all(0 < n <= counts[arm] for arm, n in historical_counts.items())
        and (not historic["complete"] or counts == historical_counts))
    pairwise_input_runs.append({
        "evaluation_id": registered["id"], "cohort_sha256": registered["cohort_sha256"],
        "preregistration_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "synthetic_cases": len(cohort), "registered_input_pairs": counts,
        "status_only_on_current_router": status_only,
        "historical_scored_pairs": historical_counts,
        "historical_complete": historic["complete"],
        "checks": checks, "model_calls": 0, "actual_model_quality_reexecuted": False,
        "gate_closed": False,
    })
pairwise_input_evaluation = {
    "candidate_commit": product_commit, "candidate_tree": product_tree,
    "migration_tree": migration_tree, "original_blobs_verified": pairwise_originals_verified,
    "candidate_router_blob": blob(Path(intelligence_router.__file__)),
    "matched_input_runs": pairwise_input_runs,
    "provider_calls": 0, "paid_execution_authorized": False,
    "scope": "candidate-owned frozen-cohort evidence input isolation only; no generated or judged answer comparison",
    "gate_closed": False,
}
pairwise_checks_pass = all(all(run["checks"].values()) for run in pairwise_input_runs)

# SHA comparison covers declared source, adapter and caller paths, not a whole transitive dependency graph.
drift = {}
for e in entries:
    ident = e["registry"] + ":" + e["id"]
    paths = set(e["runtime_callers"])
    if e["source"]:
        paths.add(e["source"].replace(".", "/") + ".py")
    adapter = e.get("decision_adapter")
    if isinstance(adapter,str):
        paths.add(adapter.split(":")[0].replace(".", "/") + ".py")
    changed = sorted(p for p in paths if blob(candidate / p) != blob(fixture / p))
    drift[ident] = {"declared_paths":len(paths),"changed_paths":changed,
                    "historical_gate":e["gate"],"audited_state":e["audited_state"]}
result = {"product_commit":product_commit,"product_tree":product_tree,
          "fixture_commit":"9f7a131bd59bab422c4872bd1dba73972775c613","manifest_sha256":manifest_digest,
          "migration_tree":migration_tree,"migration_count":migration_count,
          "registry_structurally_consistent":not errors,"errors":errors,
          "historical_blobs_verified":verified,"historical_reports":reports,
          "historical_summary":summary,"catalog_source_drift":drift,
          "capabilities_with_changed_declared_sources":sum(bool(x["changed_paths"]) for x in drift.values()),
          "historical_evidence_reference_only":True,"exact_head_plan_ranking_evaluation":plan_evaluation,
          "exact_head_pairwise_input_evaluation":pairwise_input_evaluation,
          "gate_closed":False,"m1_certified":False}
output.write_text(json.dumps(result,indent=2,sort_keys=True))
print(json.dumps({k:v for k,v in result.items() if k not in {"catalog_source_drift","historical_summary","exact_head_plan_ranking_evaluation","exact_head_pairwise_input_evaluation"}},sort_keys=True))
print("Exact-pin synthetic plan ranking:", json.dumps(plan_report, sort_keys=True), "checks:", json.dumps(plan_checks, sort_keys=True))
print("Pairwise input requalification:", json.dumps(pairwise_input_evaluation, sort_keys=True))
print("Historical registry:",summary["total"],"capabilities;",summary["gates"],"gate_closed:",summary["gate_closed"])
raise SystemExit(0 if not errors and all(x["historical_integrity"] for x in reports.values()) and all(plan_checks.values()) and pairwise_checks_pass else 1)
