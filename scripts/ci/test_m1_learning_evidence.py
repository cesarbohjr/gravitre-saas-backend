"""Offline integrity controls for the Gate 4 evidence overlay."""
import json

import pytest

from m1_learning_evidence import INDEX, changed_capabilities, coverage, declared_paths, reconcile, validate_shards

KEY = "learning_layer:strategy_performance_ledger"


@pytest.fixture
def case():
    index = json.loads(INDEX.read_text())
    manifest = coverage.load_manifest()
    # Unit-level binding controls use one actual row. The CLI checks the entire live catalog.
    manifest["capabilities"] = [c for c in manifest["capabilities"] if c["id"] == "strategy_performance_ledger"]
    index["scopes"] = {KEY: index["scopes"][KEY]}
    index["runs"] = {k: index["runs"][k] for k in index["scopes"][KEY]["runs"]}
    observed = index["runs"]["withdraw"]
    blobs = {index["source"]: index["source_blob"], observed["harness"]: observed["harness_blob"],
             **observed["declared_files"]}
    for citation in manifest["capabilities"][0]["wiring_evidence"]:
        blobs.setdefault("backend/" + citation.split(":")[0], "a" * 40)
    return manifest, index, blobs


def test_source_match_never_certifies_and_drift_is_visible(case):
    before = reconcile(*case)[KEY]
    assert before["gate"] == "BLOCKED"
    result = next(o for o in before["observations"] if o["reference"] == "withdraw")
    assert not result["harness_changed"] and not result["changed_declared_sources"]
    path = "backend/app/services/strategy_performance_ledger.py"
    case[2][path] = "b" * 40
    after = reconcile(*case)[KEY]
    assert all(path in o["changed_declared_sources"] for o in after["observations"])


@pytest.mark.parametrize("fault", ["manifest", "orphan", "verdict", "artifact", "binding"])
def test_evidence_must_be_scoped(case, fault):
    _, index, blobs = case
    if fault == "manifest":
        blobs[index["source"]] = "0" * 40
    elif fault == "orphan":
        index["scopes"]["unknown"] = index["scopes"][KEY]
    elif fault == "verdict":
        index["scopes"][KEY]["gate"] = "PASS"
    elif fault == "artifact":
        index["runs"]["withdraw"]["digest"] = ""
    else:
        index["runs"]["withdraw"]["declared_files"] = {}
    with pytest.raises(ValueError):
        reconcile(*case)


@pytest.mark.parametrize("change", ["different", "missing"])
def test_run_drift_is_visible_even_with_unchanged_individual_sources(case, change):
    manifest, index, blobs = case
    ref = "withdraw"
    # Exercise a dependency of the journey outside the individual capability.
    # The delivery writer itself now also has a mandatory current source pin.
    path = "backend/app/routers/goals.py"
    assert path.removeprefix("backend/") not in declared_paths(manifest["capabilities"][0])
    assert blobs[path] == index["runs"][ref]["declared_files"][path]
    if change == "different":
        blobs[path] = "c" * 40
    else:
        del blobs[path]
    row = reconcile(manifest, index, blobs)[KEY]
    observed = next(o for o in row["observations"] if o["reference"] == ref)
    assert not observed["changed_declared_sources"] and not observed["harness_changed"]
    assert observed["run_dependency_drift"] == [path]
    assert row["gate"] == "BLOCKED"
    assert changed_capabilities({KEY: row}) == [KEY]
    assert row["review_basis"] == "historical_observation_with_drift"


def test_current_learner_identity_is_mandatory(case):
    manifest, index, blobs = case
    path = "backend/app/services/verified_play_learning.py"
    assert manifest["capabilities"][0]["learner"] == "app.services.verified_play_learning"
    assert blobs[path] == index["runs"]["withdraw"]["declared_files"][path]
    blobs[path] = "c" * 40
    row = reconcile(*case)[KEY]
    record = next(o for o in row["observations"] if o["reference"] == "withdraw")
    assert record["run_dependency_drift"] == [path]
    assert row["versions"][path] == blobs[path]
    assert row["review_basis"] == "historical_observation_with_drift"
    assert row["gate"] == "BLOCKED"
    del blobs[path]
    with pytest.raises(ValueError, match="missing current capability source.*verified_play_learning"):
        reconcile(*case)


def test_one_run_two_observations_not_two_benchmarks():
    index = json.loads(INDEX.read_text())
    manifest = coverage.load_manifest()
    blobs = {index["source"]: index["source_blob"]}
    for proof in index["runs"].values():
        blobs.update(proof["declared_files"])
        blobs[proof["harness"]] = proof["harness_blob"]
    for item in manifest["capabilities"]:
        for path in declared_paths(item):
            blobs.setdefault("backend/" + path, "a" * 40)
    rows = reconcile(manifest, index, blobs)
    observed = [rows["ml_catalog:" + k]["observations"][0] for k in
                ("retrieval_ranker", "workflow_anomaly_detector")]
    assert {o["reference"] for o in observed} == {"backend_ablation"}
    assert [o["archive"]["artifact"] for o in observed] == [17521529332, 17523495503]
    assert [len(o["archive"]["cases"]) for o in observed] == [1, 3]
    sla = rows["ml_catalog:sla_breach_predictor"]
    assert sla["historical"]["wiring"] == "gated"
    assert sla["gate"] == "BLOCKED"
    assert sla["scoped_evidence"]["adapter"] == "app/services/ticket_sla_warning.py"
    assert sla["review_basis"] == "historical_observation_only"
    # Preserve the former unwired-source control independently of current wiring.
    from copy import deepcopy
    unwired = deepcopy(manifest)
    entry = next(row for row in unwired["capabilities"] if row["id"] == "sla_breach_predictor")
    entry.update(wiring="unwired", audited_state="dormant")
    prior = reconcile(unwired, index, blobs)["ml_catalog:sla_breach_predictor"]
    assert prior["review_basis"] == "reconcile_fixture_with_unwired_source"
    assert prior["gate"] == "BLOCKED"
    cluster = [rows[k]["observations"][0] for k in
               ("ml_catalog:query_clusterer", "architecture_registry:tabular_bandit_v3")]
    assert {o["archive"]["artifact"] for o in cluster} == {17575614327}
    assert [len(o["archive"]["cases"]) for o in cluster] == [6, 7]
    assert all(rows[k]["gate"] == rows[k]["historical"]["gate"] for k in rows)


@pytest.mark.parametrize("fault", ["binding", "harness", "cases", "digest", "primary", "duplicate"])
def test_backend_observation_cannot_lose_archive_identity(fault):
    index = json.loads(INDEX.read_text())
    proof = index["runs"]["backend_ablation"]
    linked = set(proof["shards"])
    shard = proof["shards"]["ml_catalog:retrieval_ranker"]
    if fault == "binding":
        linked.remove("ml_catalog:workflow_anomaly_detector")
    elif fault == "harness":
        shard["harness"] = "backend/tests/other.py"
    elif fault == "cases":
        shard["cases"] *= 2
    elif fault == "duplicate":
        proof["shards"]["ml_catalog:workflow_anomaly_detector"] = dict(shard)
    elif fault == "digest":
        shard["digest"] = "unknown"
    else:
        proof["artifact"] += 1
    with pytest.raises(ValueError):
        validate_shards(proof, linked)


@pytest.mark.parametrize("fault", ["swap", "artifact", "job", "digest", "cases", "source"])
def test_observations_reject_crossed_or_reassigned_shards(fault):
    proof = json.loads(INDEX.read_text())["runs"]["backend_ablation"]
    shards = proof["shards"]
    a, b = "ml_catalog:retrieval_ranker", "ml_catalog:workflow_anomaly_detector"
    if fault == "swap":
        shards[a], shards[b] = shards[b], shards[a]
    elif fault == "source":
        proof["tree"] = "b" * 40
    else:
        shards[b][fault] = shards[a][fault]
    with pytest.raises(ValueError):
        validate_shards(proof, set(shards))


def test_two_reviewed_modules_share_one_job_without_double_counting():
    index = json.loads(INDEX.read_text())
    proof = index["runs"]["cluster_selection"]
    keys = {"ml_catalog:query_clusterer", "architecture_registry:tabular_bandit_v3"}
    validate_shards(proof, keys)
    assert proof["artifact"] == 17575614327
    assert proof["shared_shard"]["job"] == 157884583980
    assert sorted(len(m["cases"]) for m in proof["shared_shard"]["modules"].values()) == [6, 7]


@pytest.mark.parametrize("fault", ["lost", "renamed", "job", "archive", "both", "claim"])
def test_shared_job_requires_exact_reviewed_mapping(fault):
    proof = json.loads(INDEX.read_text())["runs"]["cluster_selection"]
    shared = proof["shared_shard"]
    keys = set(shared["modules"])
    module = shared["modules"]["ml_catalog:query_clusterer"]
    if fault == "lost":
        module["cases"].pop()
    elif fault == "renamed":
        module["harness"] = "backend/tests/unrelated.py"
    elif fault == "job":
        shared["job"] += 1
    elif fault == "archive":
        proof["artifact"] += 1
    elif fault == "both":
        proof["shards"] = {}
    else:
        keys.remove("architecture_registry:tabular_bandit_v3")
    with pytest.raises(ValueError):
        validate_shards(proof, keys)
