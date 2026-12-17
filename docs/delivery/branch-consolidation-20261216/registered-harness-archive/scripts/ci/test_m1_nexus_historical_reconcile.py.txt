import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "reconcile", Path(__file__).with_name("m1-nexus-historical-reconcile.py"))
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


@pytest.fixture
def archive(tmp_path):
    root = tmp_path / "app/ml/ablation"
    root.mkdir(parents=True)
    cohort = root / "cohort.json"
    cohort.write_text('{"cases":[]}')
    digest = hashlib.sha256(cohort.read_bytes()).hexdigest()
    prereg = {"id": "frozen", "cohort": cohort.name, "cohort_sha256": digest}
    (root / "intelligence_prereg.json").write_text(json.dumps(prereg))
    result = root / "intelligence_result.json"
    result.write_text(json.dumps({
        "preregistration": "frozen", "cohort_sha256": digest, "complete": False,
        "gateClosure": False, "synthetic": True,
        "arms": {"control": {"verdict": "inconclusive", "cases": 2}},
    }))
    return tmp_path, result, cohort


def test_archived_inconclusive_evidence_never_grants_current_credit(archive):
    root, result, _ = archive
    row = runner.archive_record(result, root)
    assert row["current_gate_credit"] is False
    assert row["complete"] is False
    assert row["arms"]["control"]["verdict"] == "inconclusive"
    assert row["sha256"] == hashlib.sha256(result.read_bytes()).hexdigest()


@pytest.mark.parametrize("mutation", [
    {"preregistration": "unknown"},
    {"cohort_sha256": "invalid"},
    {"gateClosure": True},
    {"synthetic": False},
])
def test_archive_rejects_unattributed_or_gate_claiming_result(archive, mutation):
    root, result, _ = archive
    result.write_text(json.dumps({**json.loads(result.read_text()), **mutation}))
    with pytest.raises(RuntimeError):
        runner.archive_record(result, root)


def test_changed_frozen_cohort_rejected(archive):
    root, result, cohort = archive
    cohort.write_text('{"cases":[1]}')
    with pytest.raises(RuntimeError, match="cohort hash mismatch"):
        runner.archive_record(result, root)
