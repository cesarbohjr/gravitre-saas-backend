"""Offline, saved-scenario portfolio stress model (Master Plan Nexus N5).

A retained score measures only declared unexposed paths in the saved resolver
counterfactual. It never asserts live availability, identical bindings, a
future success probability, financial return, or execution authorization.
"""
from itertools import combinations
from typing import Any

from app.services.objective_strategic_intelligence import _digest

MAX_PORTFOLIO_PROVIDER_CASES = 24


def _strings(value: Any) -> set[str] | None:
    if (not isinstance(value, list) or any(not isinstance(v, str) or not v for v in value)
            or len(set(value)) != len(value)):
        return None
    return set(value)


def saved_exposure(plan: dict, ready: list[str]) -> dict | None:
    """Reject absent/truncated/ambiguous scenario evidence, never infer safety."""
    impact = plan.get("estimated_impact")
    saved = impact.get("scenarioIntelligence") if isinstance(impact, dict) else None
    if not isinstance(saved, dict) or saved.get("decisionAuthority") != "review_only":
        return None
    baseline = _strings(saved.get("baselineReadyPrimaryPlays"))
    untested = _strings(saved.get("untestedProviders"))
    cases = saved.get("providerOutages")
    if baseline is None or baseline != set(ready) or untested != set() or not isinstance(cases, list) or len(cases) > 12:
        return None
    by_provider = {}
    for case in cases:
        if not isinstance(case, dict):
            return None
        vendor = case.get("provider")
        exposed = _strings(case.get("exposedPlays"))
        lost = _strings(case.get("lostReadyPrimaryPlays"))
        retained = _strings(case.get("remainingReadyPrimaryPlays"))
        alternatives = case.get("alternativeBindings")
        if (not isinstance(vendor, str) or not vendor or vendor in by_provider or not exposed
                or lost is None or retained is None or lost != baseline-retained
                or case.get("allPrimaryPathsLost") is not bool(baseline and not retained)
                or not isinstance(alternatives, list)):
            return None
        changed = _strings([a.get("playKey") for a in alternatives if isinstance(a, dict)])
        if changed is None or len(changed) != len(alternatives) or not changed <= exposed:
            return None
        by_provider[vendor] = {"unexposedRetained": sorted(baseline & retained - exposed - changed),
                               "exposedOrLost": sorted(baseline - (baseline & retained - exposed - changed)),
                               "replacementRequiresQualification": sorted(changed & baseline)}
    # No tested providers is not evidence for a resilience comparison.
    if not by_provider:
        return None
    return {"providerCases": by_provider, "evidenceId": _digest([sorted(baseline), by_provider])}


def _key(row: dict) -> tuple[str, str]:
    return row["objectiveId"], row["playKey"]


def _case_retained(row: dict, exposures: dict, provider: str) -> bool:
    case = exposures[row["objectiveId"]]["providerCases"].get(provider)
    # A provider absent from this complete saved dependency assessment was
    # not listed as a dependency there. Still only a saved-context assumption.
    return case is None or row["playKey"] in case["unexposedRetained"]


def _evaluate(subset: tuple[dict, ...], providers: list[str], exposures: dict, capacity: int, max_trials: int) -> dict:
    cost = sum(r["shockCostCents"] for r in subset)
    nominal = sum(r["score"] for r in subset)
    cases = []
    for provider in providers:
        retained = tuple(r for r in subset if _case_retained(r, exposures, provider))
        cases.append({"provider": provider, "retainedScore": sum(r["score"] for r in retained),
                      "retainedTrials": [dict(zip(("objectiveId", "playKey"), _key(r))) for r in retained],
                      "heldTrials": [dict(zip(("objectiveId", "playKey"), _key(r))) for r in subset if r not in retained]})
    return {"trials": [dict(zip(("objectiveId", "playKey"), _key(r))) for r in subset],
            "shockModelCostCents": cost, "nominalEvidenceScore": nominal,
            "worstCaseRetainedScore": min(c["retainedScore"] for c in cases),
            "withinScenarioEnvelope": cost <= capacity and len(subset) <= max_trials,
            "providerCases": cases}


def resilience_plan(rows: list[dict], exposures: dict, *, capacity: int, max_trials: int, shock_bps: int) -> dict:
    """Exact minimax stress selection, then nominal score then lowest cost."""
    missing = sorted({r["objectiveId"] for r in rows if exposures.get(r["objectiveId"]) is None})
    providers = sorted({p for e in exposures.values() if e is not None for p in e["providerCases"]})
    if not rows or missing or not providers or len(providers) > MAX_PORTFOLIO_PROVIDER_CASES:
        return {"status": "incomplete_saved_scenario_coverage", "missingObjectiveIds": missing,
                "providerCaseCount": len(providers), "optimized": None, "baseline": None, "costOnly": None}
    options = sorted([{**r, "shockCostCents": (r["stressCostCents"]*shock_bps+9999)//10000} for r in rows], key=_key)
    empty = _evaluate((), providers, exposures, capacity, max_trials)
    best, cost_only = empty, empty
    for n in range(1, min(len(options), max_trials)+1):
        for subset in combinations(options, n):
            if len({r["objectiveId"] for r in subset}) != n or sum(r["shockCostCents"] for r in subset) > capacity:
                continue
            candidate = _evaluate(subset, providers, exposures, capacity, max_trials)
            rank = lambda x: (x["worstCaseRetainedScore"], x["nominalEvidenceScore"], -x["shockModelCostCents"])
            if rank(candidate) > rank(best):
                best = candidate
            if (candidate["nominalEvidenceScore"], -candidate["shockModelCostCents"]) > (cost_only["nominalEvidenceScore"], -cost_only["shockModelCostCents"]):
                cost_only = candidate
    baseline = _evaluate(tuple(r for r in options if r["inBaseline"]), providers, exposures, capacity, max_trials)
    return {"status": "saved_scenario_only", "providerCaseCount": len(providers), "costShockBasisPoints": shock_bps,
            "baseline": baseline, "costOnly": cost_only, "optimized": best,
            "evidenceRefs": [{"objectiveId": oid, "scenarioEvidenceId": e["evidenceId"]} for oid, e in sorted(exposures.items())],
            "worstCaseScoreRelativeToCostOnly": best["worstCaseRetainedScore"]-cost_only["worstCaseRetainedScore"],
            "approvalDeferral": {"dispatchableTrialsAssumed": 0, "reason": "independent_governance_required"},
            "basis": "single_provider_saved_resolver_exposure_and_explicit_model_cost_shock",
            "executionAuthorized": False, "businessOutcomeForecast": None,
            "limitations": "Saved single-provider cases only; unexposed retained paths are a resolver proxy, not proven identical bindings or availability. Replacements receive no historical value or cost credit. Joint outages and real capital deployment are not modeled."}
