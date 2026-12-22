"""Offline integrity controls for the Gate 4 evidence overlay."""
import json

import pytest

from m1_learning_evidence import INDEX, coverage, reconcile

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
    path = "backend/app/services/verified_play_learning.py"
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
