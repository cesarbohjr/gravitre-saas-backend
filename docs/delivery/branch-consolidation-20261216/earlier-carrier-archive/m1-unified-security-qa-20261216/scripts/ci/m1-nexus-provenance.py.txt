"""Read-only provenance audit. Historical artifacts are not exact-head product evidence."""
from __future__ import annotations
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

candidate, fixture, output = map(Path, sys.argv[1:])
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
result = {"product_commit":"bf814825c136be85072b31c2d99e414f64db644f","product_tree":"c7d0dcc87418045aa260685ce27f4543ce51bb5f",
          "fixture_commit":"9f7a131bd59bab422c4872bd1dba73972775c613","manifest_sha256":manifest_digest,
          "registry_structurally_consistent":not errors,"errors":errors,
          "historical_blobs_verified":verified,"historical_reports":reports,
          "historical_summary":summary,"catalog_source_drift":drift,
          "capabilities_with_changed_declared_sources":sum(bool(x["changed_paths"]) for x in drift.values()),
          "historical_evidence_reference_only":True,"gate_closed":False,"m1_certified":False}
output.write_text(json.dumps(result,indent=2,sort_keys=True))
print(json.dumps({k:v for k,v in result.items() if k not in {"catalog_source_drift","historical_summary"}},sort_keys=True))
print("Historical registry:",summary["total"],"capabilities;",summary["gates"],"gate_closed:",summary["gate_closed"])
raise SystemExit(0 if not errors and all(x["historical_integrity"] for x in reports.values()) else 1)
