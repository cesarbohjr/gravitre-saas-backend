"""Materialize the current five-registry audit with explicitly historical observations.

From backend with PYTHONPATH=. run python ../scripts/ci/m1_learning_evidence.py OUTPUT.json.
No training, scoring, network or production data access. Only the canonical
manifest owns a gate verdict. Historical matches never promote a row.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from collections import Counter

from app.ml import genome_coverage as coverage

ROOT = coverage.BACKEND_ROOT.parent
INDEX = ROOT / "docs/delivery/m1-learning-evidence.json"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def module(name):
    return name.split(":")[0].replace(".", "/") + ".py"


def declared_paths(row):
    paths = set(row["runtime_callers"])
    paths.update(item.split(":")[0] for item in row["wiring_evidence"])
    for key in ("source", "learner", "decision_adapter"):
        if row[key]:
            paths.add(module(row[key]))
    return paths


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def run_drift(proof, blobs):
    """A matching individual model says nothing about the rest of its journey."""
    expected = proof["declared_files"]
    require(expected and proof["harness"] not in expected and
            all(re.fullmatch("[0-9a-f]{40}", sha) for sha in expected.values()),
            "invalid declared dependencies")
    pins = {**expected, proof["harness"]: proof["harness_blob"]}
    return sorted(path for path, sha in pins.items() if blobs.get(path) != sha)


def changed_capabilities(rows):
    """Report any changed declared input, including upstream and shared harnesses."""
    return sorted(k for k, row in rows.items() if any(
        o["run_dependency_drift"] or o["changed_declared_sources"] or o["harness_changed"]
        for o in row["observations"]
    ))


# Canonical JSON of the historical run record checked against both ZIPs. This pins
# which capability each job, ZIP, test list and source belongs to. Add a pin
# only after checking the original archive digest and assigned/executed IDs.
SHARD_RECEIPTS = {
    (51126216455, 1): "3afa070e76e28eba811976fe57e898a8bf5a948ecb5366e904a22ecb64693096",
    (50999826421, 1): "e860a657cefa2c50ccc88a541e4c627e009151463151f35a67509086e2930b6a",
}


def validate_shards(proof, linked):
    # One backend run can have separate archives for different caller fixtures.
    # The reviewer checks the archive bytes and executed IDs independently.
    # Check the complete reviewed record before resolving either archive layout.
    verified = SHARD_RECEIPTS.get((proof["run"], proof["attempt"]))
    payload = json.dumps(proof, sort_keys=True, separators=(",", ":")).encode()
    require(verified == hashlib.sha256(payload).hexdigest(), "unreviewed shard binding")
    if "shared_shard" in proof:
        shared = proof["shared_shard"]
        modules = shared["modules"]
        require("shards" not in proof and set(modules) == linked, "shared archive binding")
        nodes = []
        for module_case in modules.values():
            path = module_case["harness"]
            require(path in {proof["harness"], *proof["declared_files"]}, "unbound module")
            nodes.extend(f"{path.removeprefix('backend/')}::{name}" for name in module_case["cases"])
        encoded = ("\n".join(sorted(nodes)) + "\n").encode()
        require(len(nodes) == len(set(nodes)) and
                hashlib.sha256(encoded).hexdigest() == shared["node_ids_sha256"],
                "shared archive test identity")
        return

    shards = proof.get("shards")
    require(isinstance(shards, dict) and set(shards) == linked, "missing shard binding")
    harnesses = set()
    for shard in shards.values():
        require(set(shard) == {"job", "artifact", "digest", "harness", "cases"}
                and all(type(shard[k]) is int and shard[k] > 0 for k in ("job", "artifact"))
                and re.fullmatch("sha256:[0-9a-f]{64}", shard["digest"])
                and shard["harness"].startswith("backend/tests/")
                and shard["harness"] in {proof["harness"], *proof["declared_files"]}
                and isinstance(shard["cases"], list) and shard["cases"]
                and all(re.fullmatch(r"test_\w+", name) for name in shard["cases"])
                and len(shard["cases"]) == len(set(shard["cases"])), "invalid shard provenance")
        harnesses.add((shard["harness"], shard["artifact"], shard["digest"]))
    for key in ("job", "artifact", "harness", "digest"):
        require(len({s[key] for s in shards.values()}) == len(shards), f"duplicate shard {key}")
    require((proof["harness"], proof["artifact"], proof["digest"]) in harnesses,
            "primary archive mismatch")


def archive_for(proof, ident):
    if "shared_shard" in proof:
        shared = proof["shared_shard"]
        return {"job": shared["job"], "artifact": proof["artifact"], "digest": proof["digest"],
                **shared["modules"][ident]}
    return proof["shards"][ident]


def review_basis(item, scope, observations):
    # Keep caller evidence separate from the historical deployment assessment.
    if not scope:
        return "manifest_only"
    if item["wiring"] == "unwired":
        return "reconcile_fixture_with_unwired_source"
    if any(o["run_dependency_drift"] for o in observations):
        return "historical_observation_with_drift"
    return "historical_observation_only"


def reconcile(manifest, index, blobs):
    require(index["schema"] == "gravitre.m1.learning-evidence/v1", "unsupported evidence schema")
    require(index["source"] == str(coverage.MANIFEST_PATH.relative_to(ROOT))
            and index["source_blob"] == blobs[index["source"]], "reconcile manifest revision")
    runs = index["runs"]
    scopes = index["scopes"]
    entries = {f'{c["registry"]}:{c["id"]}': c for c in manifest["capabilities"]}
    require(len(entries) == len(manifest["capabilities"]), "duplicate capability")
    require(scopes.keys() <= entries.keys(), "unregistered capability")
    require({name for link in scopes.values() for name in link["runs"]} == set(runs), "unbound run")
    require(len({p["run"] for p in runs.values()}) == len(runs), "duplicate run")
    changes = {key: run_drift(p, blobs) for key, p in runs.items()}
    for run_name, p in runs.items():
        require(p["branch"] == "development" and p["conclusion"] == "success" and
                all(type(p[k]) is int and p[k] > 0 for k in ("run", "attempt", "artifact")) and
                all(re.fullmatch("[0-9a-f]{40}", p[k]) for k in ("commit", "tree", "harness_blob")) and
                re.fullmatch("sha256:[0-9a-f]{64}", p["digest"]) and
                all(p[k].strip() for k in ("observed", "limits", "dataset")), f"incomplete provenance {run_name}")
        if ((p["run"], p["attempt"]) in SHARD_RECEIPTS or "shards" in p or "shared_shard" in p
                or p.get("job_group") == ".github/workflows/m1-backend-sharded-health.yml"):
            validate_shards(p, {key for key, s in scopes.items() if run_name in s["runs"]})
    rows = {}
    for ident, item in entries.items():
        paths = declared_paths(item)
        scope = scopes.get(ident)
        observations = []
        if scope is not None:
            require(set(scope) == {"runs", "adapter", "condition", "disposition", "missing"}
                    and all(scope.values()), f"incomplete or overriding scope {ident}")
            paths.add(scope["adapter"])
            for name in scope["runs"]:
                p = runs[name]
                bound = {"backend/" + path for path in (scope["adapter"], module(item["source"]))}
                require(bound <= p["declared_files"].keys(), f"missing observed file for {ident} {name}")
                changed = sorted(path for path in bound if blobs.get(path) != p["declared_files"][path])
                observations.append({"reference": name, "changed_declared_sources": changed,
                                     **({"archive": archive_for(p, ident)} if "shards" in p or "shared_shard" in p else {}),
                                     "run_dependency_drift": changes[name],
                                     "harness_changed": blobs.get(p["harness"]) != p["harness_blob"]})
        missing = sorted("backend/" + path for path in paths if "backend/" + path not in blobs)
        require(not missing, f"missing current capability source for {ident} {missing}")
        rows[ident] = {
            "audit_owner": index["owner"], "registry_custodian": manifest["custodian"],
            "historical": item, "gate": item["gate"],
            "review_basis": review_basis(item, scope, observations),
            "versions": {"backend/" + path: blobs["backend/" + path] for path in sorted(paths)},
            "scoped_evidence": scope, "observations": observations,
            "missing_for_acceptance": [coverage.WIRING[item["wiring"]], "runtime_owner_confirmation",
                                       "per_outcome_cost_and_latency", "integrated_review"]
            + ([] if item["source"] else ["implementation"])
            + ([] if item["decision_adapter"] else ["registered_decision_adapter"])
            + (["learning_disposition"] if item["learning_disposition"] == "unverified" else [])
            + ([scope["missing"]] if scope else ["current_eligibility_scope_and_outcome_review"]),
        }
    return rows


def main():
    require(not git("diff", "--name-only", "HEAD"), "tracked working tree differs from HEAD")
    blobs = {line.split("\t", 1)[1]: line.split()[2] for line in
             git("ls-tree", "-r", "HEAD", "--", "backend", "scripts/ci").splitlines()}
    manifest = coverage.load_manifest()
    errors = coverage.validate(manifest)
    require(not errors, errors)
    index = json.loads(INDEX.read_text())
    rows = reconcile(manifest, index, blobs)
    counts = {
        "registry": dict(Counter(c["historical"]["registry"] for c in rows.values())),
        "registered_adapters": sum(bool(c["historical"]["decision_adapter"]) for c in rows.values()),
        "learning_declared": sum(c["historical"]["learning_disposition"] != "unverified" for c in rows.values()),
        "observed": sum(bool(c["observations"]) for c in rows.values()),
        "changed_since_observation": changed_capabilities(rows),
        "review_basis": dict(Counter(c["review_basis"] for c in rows.values())),
        "run_dependency_drift": {k: run_drift(v, blobs) for k, v in index["runs"].items()},
        "gate": dict(Counter(c["gate"] for c in rows.values())),
    }
    report = {"schema": "gravitre.m1.learning-inventory/v1", "commit": git("rev-parse", "HEAD"),
              "tree": git("rev-parse", "HEAD^{tree}"), "backend": git("rev-parse", "HEAD:backend"),
              "requirements": {p: v for p, v in blobs.items() if p.startswith("backend/requirements")
                               and p.endswith(".txt")},
              "manifest": index["source_blob"], "counts": counts, "references": index["runs"],
              "capabilities": rows, "m1_certified": False, "historical_results_only": True,
              "scope": "Declared dependencies only. Neither matching files nor archive metadata "
                       "establish exact-build execution. ZIP bytes are not verified by this collector."}
    print(json.dumps(counts, sort_keys=True), file=sys.stderr)
    Path(sys.argv[1]).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
