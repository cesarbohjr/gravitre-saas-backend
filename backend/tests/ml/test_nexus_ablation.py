"""NEXUS-DG-001: the preregistered, matched, frozen-cohort ablation instrument and its first run."""
from __future__ import annotations

import json
import shutil
import socket
from pathlib import Path

import pytest

from app.ml import plan_ranking_ablation
from app.ml.nexus_ablation import AblationRefused, load_frozen_cohort, load_preregistration, run_ablation

ABLATION = Path(plan_ranking_ablation.__file__).with_name("ablation")


def _prereg(**thresholds):
    t = {"min_cases": 2, "min_influence_rate": 0.1, "min_quality_gain": 0.05, "max_regression": 0.0, **thresholds}
    return {"id": "t", "decision": "d", "components": ["good", "bad", "idle"], "metric": "top1_accuracy",
            "cohort": "c.json", "cohort_sha256": "x", "thresholds": t}


def _decide(case, disabled):
    if "good" in disabled:
        return "wrong"
    if "bad" in disabled:
        return case["truth"] if case["id"] != "c0" else "wrong-but-different"
    return case["truth"] if case["id"] != "c0" else "miss"


def test_verdicts_separate_contribution_regression_and_no_value():
    cases = [{"id": f"c{i}", "truth": "t"} for i in range(4)]
    report = run_ablation(_prereg(), cases, _decide)
    v = {k: c["verdict"] for k, c in report["components"].items()}
    assert v == {"good": "contributes", "bad": "inconclusive", "idle": "no_value"}
    assert report["gateClosure"] is False and report["fullQuality"] == 0.75


def test_a_component_whose_removal_helps_is_flagged_as_regressing():
    cases = [{"id": f"c{i}", "truth": "t"} for i in range(4)]
    harmful = lambda case, disabled: "t" if "harm" in disabled else "x"  # noqa: E731
    p = _prereg()
    p["components"] = ["harm"]
    assert run_ablation(p, cases, harmful)["components"]["harm"]["verdict"] == "regresses"


def test_a_changed_cohort_is_refused(tmp_path):
    shutil.copy(ABLATION / "plan_ranking_prereg.json", tmp_path / "p.json")
    shutil.copy(ABLATION / "plan_ranking_cohort.json", tmp_path / "plan_ranking_cohort.json")
    prereg = load_preregistration(tmp_path / "p.json")
    assert len(load_frozen_cohort(prereg, tmp_path)) == 200
    data = json.loads((tmp_path / "plan_ranking_cohort.json").read_text())
    data["cases"][0]["truth"] = "play_echo"
    (tmp_path / "plan_ranking_cohort.json").write_text(json.dumps(data))
    with pytest.raises(AblationRefused, match="cohort_changed"):
        load_frozen_cohort(prereg, tmp_path)


def test_missing_thresholds_or_unknown_metric_are_refused(tmp_path):
    prereg = json.loads((ABLATION / "plan_ranking_prereg.json").read_text())
    del prereg["thresholds"]["min_quality_gain"]
    (tmp_path / "p.json").write_text(json.dumps(prereg))
    with pytest.raises(AblationRefused, match="thresholds_missing"):
        load_preregistration(tmp_path / "p.json")
    with pytest.raises(AblationRefused, match="unknown_metric"):
        run_ablation({**_prereg(), "metric": "vibes"}, [{"id": "a", "truth": "t"}], _decide)


def test_cohort_is_reproducible_from_its_generator():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "gen", Path(__file__).resolve().parents[2] / "scripts" / "generate_plan_ranking_cohort.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    expected = json.dumps(gen.build(), indent=1, sort_keys=True) + "\n"
    assert (ABLATION / "plan_ranking_cohort.json").read_text() == expected


def test_preregistered_run_reproduces_the_recorded_result_offline(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("the ablation must not open network connections")
    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    report = plan_ranking_ablation.run()
    assert report == json.loads((ABLATION / "plan_ranking_result.json").read_text())
    assert report["components"]["strategy_ledger"]["verdict"] == "contributes"
    assert report["components"]["control_unused_input"]["verdict"] == "no_value"
