"""Offline checks of the live intelligence ablation harness (no network, no spend)."""
from __future__ import annotations

import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from app.ml import intelligence_ablation as ia
from app.ml.nexus_ablation import AblationRefused, load_preregistration

ROOT = Path(__file__).resolve().parents[2]


class FakeClient:
    """Generator echoes the capabilities it saw; judge prefers the answer that saw ``favored``."""

    def __init__(self, favored: str | None = None) -> None:
        self.favored = favored
        self.calls = 0

    def complete(self, *, model, system, user, params):
        self.calls += 1
        if system == ia.GENERATOR_SYSTEM:
            evidence = json.loads(user.split("<intelligence_evidence>")[1].split("</intelligence_evidence>")[0])
            return "saw:" + ",".join(sorted(evidence)), {"input_tokens": 100, "output_tokens": 50}
        a = user.split("ANSWER A:\n")[1].split("\n\nANSWER B:")[0]
        b = user.split("ANSWER B:\n")[1]
        if self.favored and (self.favored in a) != (self.favored in b):
            return json.dumps({"winner": "A" if self.favored in a else "B"}), {"input_tokens": 200, "output_tokens": 5}
        return '{"winner": "tie"}', {"input_tokens": 200, "output_tokens": 5}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("network used")
    monkeypatch.setattr(socket.socket, "connect", refuse)


def test_preregistration_and_cohort_are_frozen():
    prereg = load_preregistration(ia.PREREG_PATH)
    assert prereg["gateClosure"] is False and prereg["synthetic"] is True
    assert "sentiment" not in prereg["components"] and "sentiment" in prereg["not_measured"]
    out = subprocess.run([sys.executable, "scripts/generate_intelligence_ablation_cohort.py"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == json.loads((ia.ABLATION_DIR / prereg["cohort"]).read_text())


def test_changed_cohort_is_refused():
    prereg = {**load_preregistration(ia.PREREG_PATH), "cohort_sha256": "0" * 64}
    with pytest.raises(AblationRefused, match="cohort_changed"):
        ia.run(FakeClient(), prereg)


def test_ablation_removes_only_that_slot_through_the_real_block():
    case = json.loads((ia.ABLATION_DIR / "intelligence_cohort.json").read_text())["cases"][0]
    full = ia.evidence_block(case)
    dropped = ia.evidence_block(case, "temporal")
    assert '"temporal"' in full and '"temporal"' not in dropped
    assert '"causal"' in dropped
    assert "employee" not in json.dumps(case).lower()


def test_harness_detects_a_contributing_input_and_the_control_stays_null():
    result = ia.run(FakeClient(favored="temporal"))
    arms = result["arms"]
    assert arms["temporal"]["verdict"] == "contributes"
    assert arms["control_identical_input"]["verdict"] == "no_value"
    assert arms["causal"]["verdict"] == "no_value"
    assert result["complete"] is True and result["gateClosure"] is False


def test_budget_stops_before_overspending():
    prereg = load_preregistration(ia.PREREG_PATH)
    prereg = {**prereg, "budget": {"max_calls": 25, "max_usd": 100.0}}
    client = FakeClient()
    result = ia.run(client, prereg)
    assert client.calls == 25 and result["spend"]["calls"] == 25
    assert result["complete"] is False and result["stopped_early"] == "max_calls:25"


def test_order_inconsistent_judgement_counts_as_tie():
    class AlwaysA(FakeClient):
        def complete(self, *, model, system, user, params):
            if system == ia.JUDGE_SYSTEM:
                return '{"winner": "A"}', {"input_tokens": 1, "output_tokens": 1}
            return super().complete(model=model, system=system, user=user, params=params)

    prereg = load_preregistration(ia.PREREG_PATH)
    case = json.loads((ia.ABLATION_DIR / prereg["cohort"]).read_text())["cases"][0]
    budget = ia.Budget(10, 10.0, prereg["prices"])
    assert ia.judge_pair(AlwaysA(), budget, prereg, case, "x", "y") == 0


def test_parallel_run_matches_sequential_and_respects_call_cap():
    seq = ia.run(FakeClient(favored="temporal"))
    par = ia.run(FakeClient(favored="temporal"), workers=8)
    assert par["arms"] == seq["arms"]
    prereg = {**load_preregistration(ia.PREREG_PATH), "budget": {"max_calls": 40, "max_usd": 100.0}}
    client = FakeClient()
    result = ia.run(client, prereg, workers=8)
    assert client.calls <= 40 and result["complete"] is False


def test_v2_preregistration_is_frozen_and_multi_sample():
    prereg = load_preregistration(ia.PREREG_V2_PATH)
    assert prereg["samples"] == 3 and prereg["budget"]["max_usd"] == 45.0
    assert prereg["cohort"] != load_preregistration(ia.PREREG_PATH)["cohort"]
    out = subprocess.run([sys.executable, "scripts/generate_intelligence_ablation_cohort.py", "20261215", "140"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == json.loads((ia.ABLATION_DIR / prereg["cohort"]).read_text())


def test_multi_sample_scores_are_means_and_detection_still_works():
    prereg = load_preregistration(ia.PREREG_V2_PATH)
    result = ia.run(FakeClient(favored="temporal"), prereg, workers=8)
    assert result["arms"]["temporal"]["verdict"] == "contributes"
    assert result["arms"]["control_identical_input"]["verdict"] == "no_value"
    assert result["arms"]["temporal"]["net_preference"] == 1.0


def test_v3_framed_forecast_preregistration_is_frozen():
    prereg = load_preregistration(ia.PREREG_V3_PATH)
    assert prereg["components"] == ["predictive", "control_identical_input"]
    assert prereg["budget"]["max_usd"] == 15.0
    out = subprocess.run([sys.executable, "scripts/generate_intelligence_ablation_cohort.py", "framed", "20261216", "100"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    cohort = json.loads(out)
    assert cohort == json.loads((ia.ABLATION_DIR / prereg["cohort"]).read_text())
    assert all(c["capabilities"]["predictive"]["data"]["is_fact"] is False
               and "current_value" in c["capabilities"]["predictive"]["data"] for c in cohort["cases"])
    result = ia.run(FakeClient(favored="predictive"), prereg, workers=8)
    assert result["arms"]["predictive"]["verdict"] == "contributes"
    assert result["arms"]["control_identical_input"]["verdict"] == "no_value"
