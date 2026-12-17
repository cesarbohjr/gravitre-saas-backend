"""NEXUS-DG-001: preregistered, matched, frozen-cohort ablation of decision components.

This module measures whether a component changes a decision, and whether the
change helps, on a fixed cohort that cannot change under the measurement:

- **Preregistration.** The thresholds, the metric and the cohort's sha256 are
  fixed in a JSON file before any run. A run refuses if the cohort bytes no
  longer hash to the registered value (``cohort_changed``), or if thresholds
  are missing.
- **Matched comparison.** The full decision and each single-component ablation
  run on the same cases, with the same inputs and the same decision function.
  Only the named component is switched off.
- **Verdicts are evidence, not gate closure.** ``contributes``, ``no_value``,
  ``regresses`` or ``inconclusive`` per component. Nothing here edits the
  coverage manifest, promotes a model or turns on learning.

It is offline and deterministic. It calls no provider or model, and it has no
side effects.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

Decide = Callable[[dict[str, Any], frozenset[str]], Any]

REQUIRED_THRESHOLDS = ("min_influence_rate", "min_quality_gain", "max_regression", "min_cases")


class AblationRefused(ValueError):
    """The preregistration or cohort does not allow a valid run."""


def cohort_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_preregistration(path: Path) -> dict[str, Any]:
    prereg = json.loads(path.read_text())
    missing = [k for k in REQUIRED_THRESHOLDS if k not in (prereg.get("thresholds") or {})]
    if missing:
        raise AblationRefused(f"thresholds_missing:{','.join(missing)}")
    for key in ("id", "decision", "components", "metric", "cohort", "cohort_sha256"):
        if not prereg.get(key):
            raise AblationRefused(f"preregistration_missing:{key}")
    return prereg


def load_frozen_cohort(prereg: dict[str, Any], base: Path) -> list[dict[str, Any]]:
    path = base / prereg["cohort"]
    if cohort_sha256(path) != prereg["cohort_sha256"]:
        raise AblationRefused("cohort_changed")
    cases = json.loads(path.read_text()).get("cases")
    if not isinstance(cases, list) or len(cases) < int(prereg["thresholds"]["min_cases"]):
        raise AblationRefused("cohort_too_small")
    return cases


def _top1(decision: Any, case: dict[str, Any]) -> float:
    return 1.0 if decision == case.get("truth") else 0.0


METRICS: dict[str, Callable[[Any, dict[str, Any]], float]] = {"top1_accuracy": _top1}


def run_ablation(prereg: dict[str, Any], cases: list[dict[str, Any]], decide: Decide) -> dict[str, Any]:
    metric = METRICS.get(prereg["metric"])
    if metric is None:
        raise AblationRefused(f"unknown_metric:{prereg['metric']}")
    t = prereg["thresholds"]
    full = [decide(case, frozenset()) for case in cases]
    full_quality = sum(metric(d, c) for d, c in zip(full, cases)) / len(cases)
    components: dict[str, Any] = {}
    for component in prereg["components"]:
        ablated = [decide(case, frozenset({component})) for case in cases]
        changed = sum(1 for a, b in zip(full, ablated) if a != b)
        quality = sum(metric(d, c) for d, c in zip(ablated, cases)) / len(cases)
        influence = changed / len(cases)
        gain = full_quality - quality
        if gain < -float(t["max_regression"]):
            verdict = "regresses"
        elif influence < float(t["min_influence_rate"]):
            verdict = "no_value"
        elif gain >= float(t["min_quality_gain"]):
            verdict = "contributes"
        else:
            verdict = "inconclusive"
        components[component] = {
            "influenceRate": round(influence, 4), "changedCases": changed,
            "ablatedQuality": round(quality, 4), "qualityGain": round(gain, 4), "verdict": verdict,
        }
    return {
        "preregistration": prereg["id"],
        "decision": prereg["decision"],
        "metric": prereg["metric"],
        "cohortSha256": prereg["cohort_sha256"],
        "cases": len(cases),
        "fullQuality": round(full_quality, 4),
        "thresholds": dict(t),
        "components": components,
        "gateClosure": False,  # evidence only; certification needs exact-head runs and an independent reviewer
    }
