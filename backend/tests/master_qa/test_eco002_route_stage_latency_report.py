"""Bounded ECO-002 report: no invented baseline, identity or malformed samples."""
from __future__ import annotations

import json
from pathlib import Path
from runpy import run_path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "eco002_route_stage_latency_report.py"
summarize = run_path(str(SCRIPT), run_name="__eco002_report_test__")["summarize"]


def test_valid_samples_and_json_logs_keep_only_stage_outcome_and_percentiles():
    data = [
        json.dumps({"user_id": "private-user", "org_id": "private-org",
                    "message": f"eco002_route_stage stage=classification outcome=ok duration_ms={i}"})
        for i in range(1, 21)
    ]
    data += ["prefix org=private-tenant eco002_route_stage stage=risk_evaluation outcome=error duration_ms=42"]
    data += [
        "eco002_route_stage stage=classification outcome=ok duration_ms=nan",
        "eco002_route_stage stage=classification outcome=ok duration_ms=-1",
        "eco002_route_stage stage=classification outcome=ok duration_ms=inf",
        "eco002_route_stage stage=private_customer outcome=ok duration_ms=1",
        "eco002_route_stage stage=classification outcome=private_user duration_ms=1",
        "eco002_route_stage stage=classification outcome=ok duration_ms=1 payload=secret",
        '{"message": "broken JSON"',
    ]
    out = summarize(data)
    assert out["accepted_samples"] == 21 and out["rejected_lines"] == 7
    assert out["stages"] == [
        {"stage": "classification", "outcome": "ok", "n": 20, "p50_ms": 10, "p95_ms": 19},
        {"stage": "risk_evaluation", "outcome": "error", "n": 1, "p50_ms": None, "p95_ms": None},
    ]
    assert "private" not in json.dumps(out) and "secret" not in json.dumps(out)
    assert not out["live_baseline_certified"] and not out["optimization_authorized"]


def test_no_samples_is_not_a_baseline():
    result = summarize(["", "unrelated", "eco002_route_stage stage=route_total outcome=ok duration_ms=1e500"])
    assert result["accepted_samples"] == 0 and result["rejected_lines"] == 2
    assert result["stages"] == []
    assert result["live_baseline_certified"] is False
