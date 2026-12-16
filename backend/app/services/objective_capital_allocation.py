"""Bounded, review-only allocation of hypothetical one-Play trials.

Priority is explicit stakeholder preference, not financial value. Wilson lower
bounds and maximum recorded model estimates are historical stress inputs only.
No reservation, workflow dispatch, policy write or automatic rebalancing.
"""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
from itertools import combinations
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.services.objective_economic_intelligence import economic_intelligence
from app.services.objective_strategic_intelligence import _digest
from app.services import objective_strategic_portfolio as portfolio
from app.services.objective_performance_intelligence import PerformanceUnavailable
from app.services.objective_performance_identity import performance_contract_identity
from app.services.operational_resource_forecast import _policy, _pool_projection
from app.services.objective_portfolio_resilience import saved_exposure, resilience_plan


class TrialOption(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    objectiveId: str = Field(min_length=36, max_length=36)
    playKey: str = Field(min_length=1, max_length=160)
    priority: int = Field(ge=1, le=100)
    inBaseline: bool = False


class CapitalScenario(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    range: Literal["7d", "30d", "90d"] = "30d"
    modelCostEnvelopeCents: int = Field(ge=0, le=100_000_000)
    reserveBasisPoints: int = Field(default=2000, ge=0, le=10000)
    maxTrials: int = Field(default=12, ge=1, le=12)
    resilienceCostShockBasisPoints: int | None = Field(default=None, ge=10000, le=30000)
    options: list[TrialOption] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def check_options(self):
        seen, baseline, priorities = set(), set(), {}
        for option in self.options:
            oid = option.objectiveId
            if str(UUID(oid)) != oid:
                raise ValueError("Invalid objective identity")
            key = (oid, option.playKey)
            if key in seen or (option.inBaseline and oid in baseline):
                raise ValueError("Duplicate trial or baseline objective")
            if oid in priorities and priorities[oid] != option.priority:
                raise ValueError("All options for an objective must have the same priority")
            seen.add(key)
            priorities[oid] = option.priority
            if option.inBaseline:
                baseline.add(oid)
        return self


def _key(row: dict) -> tuple[str, str]:
    return row["objectiveId"], row["playKey"]


def _cents(amount: str) -> int:
    return int((Decimal(amount)*100).to_integral_value(rounding=ROUND_CEILING))


def _selection(rows: tuple[dict, ...], cost_key: str, capacity: int, max_trials: int) -> dict:
    cost = sum(r[cost_key] for r in rows)
    return {"trials": [{"objectiveId": r["objectiveId"], "playKey": r["playKey"]} for r in rows],
            "trialCount": len(rows), "modelCostCents": cost, "priorityWeightedEvidenceScore": sum(r["score"] for r in rows),
            "withinScenarioEnvelope": cost <= capacity and len(rows) <= max_trials,
            "unusedEnvelopeCents": capacity-cost if cost <= capacity else None}


def _optimize(rows: list[dict], cost_key: str, capacity: int, max_trials: int) -> dict:
    """Exact bounded subset search: one trial per objective, at most 2^12 options."""
    best = _selection((), cost_key, capacity, max_trials)
    for n in range(1, min(max_trials, len(rows))+1):
        for subset in combinations(rows, n):
            if len({r["objectiveId"] for r in subset}) != n:
                continue
            candidate = _selection(subset, cost_key, capacity, max_trials)
            if not candidate["withinScenarioEnvelope"]:
                continue
            # Deterministic tie breaks: less recorded model cost then stable IDs.
            if (candidate["priorityWeightedEvidenceScore"], -candidate["modelCostCents"]) > (
                    best["priorityWeightedEvidenceScore"], -best["modelCostCents"]):
                best = candidate
    return best


def _pool_context(client: Any, org: str, now: datetime) -> dict:
    try:
        result = _pool_projection(client, org, _policy(client, org), now)
    except Exception:
        return {"status": "unavailable", "scope": "organization_utc_day_reservations_not_invoices"}
    # Do not subtract historical model-cost estimates from these reservations.
    return {**result, "scope": "organization_utc_day_reservations_not_invoices"}


def capital_allocation(client: Any, org: str, environment: str, *, scenario: CapitalScenario,
                       after: str | None = None, limit: int = 20, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    inputs = scenario.model_dump(exclude_none=True)
    inputs["options"] = sorted(inputs["options"], key=_key)
    report = economic_intelligence(client, org, environment, range_key=scenario.range, after=after, limit=limit, now=now)
    workspace = report["environmentId"]
    evidence = {_key(r): r for r in report["allocationTrialEvidence"]}
    conflicting = {c[k] for c in report["alignmentConflicts"] for k in ("lowerBoundObjectiveId", "upperBoundObjectiveId")}
    rows, held = [], []
    for option in inputs["options"]:
        row = evidence.get(_key(option))
        if row is None or option["objectiveId"] in conflicting:
            held.append({**option, "reason": "conflicting_objective_targets" if option["objectiveId"] in conflicting else "qualified_trial_evidence_unavailable"})
            continue
        # A target already met in the saved revision is not an investment need.
        observation = row["savedPlanningObservation"]
        if observation and observation["remaining"] == 0:
            held.append({**option, "reason": "target_met_at_last_planning"})
            continue
        # Compare alternative Plays only when success denotes the same observed
        # quantity; do not optimize across incompatible definitions or units.
        lower = row["historicalInterval95"][0]
        rows.append({**option, **row, "meanCostCents": _cents(row["meanRecordedModelCostUsd"]),
                     "stressCostCents": _cents(row["maxRecordedModelCostUsd"]),
                     "score": option["priority"]*int(lower*10000)})
    mismatched = {r["objectiveId"] for r in rows if any(
        r["objectiveId"] == s["objectiveId"] and (r["contractId"], r["metricKey"], r["unit"], r["verifiedSuccessQuantity"])
        != (s["contractId"], s["metricKey"], s["unit"], s["verifiedSuccessQuantity"]) for s in rows)}
    if mismatched:
        held.extend({**o, "reason": "incomparable_alternative_outcome_quantity"} for o in inputs["options"] if o["objectiveId"] in mismatched)
        rows = [r for r in rows if r["objectiveId"] not in mismatched]
    capacity = scenario.modelCostEnvelopeCents*(10000-scenario.reserveBasisPoints)//10000
    base_rows = tuple(r for r in rows if r["inBaseline"])
    baseline = _selection(base_rows, "stressCostCents", capacity, scenario.maxTrials) if not any(o["inBaseline"] for o in held) else None
    typical = _optimize(rows, "meanCostCents", capacity, scenario.maxTrials)
    stress = _optimize(rows, "stressCostCents", capacity, scenario.maxTrials)
    pool = _pool_context(client, org, now)
    # Policy context is a separate read. Recheck selected scope/contract
    # after it so a concurrently superseded goal cannot produce fresh advice.
    exposures = {}
    for oid in {r["objectiveId"] for r in rows}:
        goal = portfolio.load_objective(client, org, oid)
        if (not goal or goal.get("status") != "active" or goal.get("org_id") != org
                or portfolio.objective_environment_id(client, org, environment, goal) != workspace):
            raise PerformanceUnavailable("Objective changed during capital scenario")
        entry = portfolio._objective_entry(goal)
        if scenario.resilienceCostShockBasisPoints is not None:
            exposures[oid] = saved_exposure(goal["plan"], entry["readyPrimaryPlays"])
        for row in (r for r in rows if r["objectiveId"] == oid):
            if (entry["revisionId"] != row["revisionId"] or row["playKey"] not in entry["readyPrimaryPlays"]
                    or entry["planningObservation"] != row["savedPlanningObservation"]
                    or entry["scenarioAssessment"] != row["savedScenarioAssessment"]
                    or performance_contract_identity(goal["success_metrics"]["contract"]) != row["contractId"]):
                raise PerformanceUnavailable("Objective changed during capital scenario")
    if portfolio.active_environment_id(client, org, environment) != workspace:
        raise portfolio.PortfolioUnavailable()
    selected = {_key(r) for r in stress["trials"]}
    baseline_ids = {_key(r) for r in baseline["trials"]} if baseline else set()
    changes = {"add": [r for r in stress["trials"] if _key(r) not in baseline_ids],
               "defer": [r for r in baseline["trials"] if _key(r) not in selected] if baseline else None}
    resilience = None
    if scenario.resilienceCostShockBasisPoints is not None:
        resilience = ({"status": "incomplete_requested_trial_coverage", "baseline": None, "optimized": None, "costOnly": None}
                      if held else resilience_plan(rows, exposures, capacity=capacity, max_trials=scenario.maxTrials,
                                                   shock_bps=scenario.resilienceCostShockBasisPoints))
    opportunities = []
    if (resilience is None and not held and baseline is not None and selected != baseline_ids
            and (not baseline["withinScenarioEnvelope"] or
                 (stress["priorityWeightedEvidenceScore"], -stress["modelCostCents"]) >
                 (baseline["priorityWeightedEvidenceScore"], -baseline["modelCostCents"]))):
        revisions = [{"objectiveId": oid, "revisionId": revision} for oid, revision in
                     sorted({(r["objectiveId"], r["revisionId"]) for r in rows})]
        snapshot = {"capitalScenario": inputs, "baseline": baseline, "stress": stress, "typical": typical,
                    "changes": changes, "trialEvidence": rows, "resourcePoolContext": pool,
                    "scenarioCapacityCents": capacity, "basis": "bounded_priority_weighted_historical_lower_bound"}
        family = [workspace, "capital", inputs, after, limit]
        opportunities.append({"kind": "review_capital_trial_rebalancing", "objectives": revisions,
                              "opportunityFamilyId": "strategy-family:"+_digest(family),
                              "opportunityId": "strategy:"+_digest([family, snapshot]), "evidence": snapshot,
                              "impactEstimate": None, "decisionAuthority": "review_only", "executionAuthorized": False})
    resilience_changes = None
    if resilience and not held and resilience["status"] == "saved_scenario_only":
        original, optimized = resilience["baseline"], resilience["optimized"]
        before, after_keys = {_key(r) for r in original["trials"]}, {_key(r) for r in optimized["trials"]}
        resilience_changes = {"add": [r for r in optimized["trials"] if _key(r) not in before],
                              "defer": [r for r in original["trials"] if _key(r) not in after_keys]}
        rank = lambda x: (x["worstCaseRetainedScore"], x["nominalEvidenceScore"], -x["shockModelCostCents"])
        if before != after_keys and (not original["withinScenarioEnvelope"] or rank(optimized) > rank(original)):
            revisions = [{"objectiveId": oid, "revisionId": revision} for oid, revision in
                         sorted({(r["objectiveId"], r["revisionId"]) for r in rows})]
            snapshot = {"capitalScenario": inputs, "resilience": resilience, "trialEvidence": rows,
                        "resourcePoolContext": pool, "scenarioCapacityCents": capacity,
                        "changes": resilience_changes,
                        "basis": "saved_single_provider_maximin_with_cost_shock"}
            family = [workspace, "capital-resilience", inputs, after, limit]
            opportunities.append({"kind": "review_capital_trial_rebalancing", "objectives": revisions,
                                  "opportunityFamilyId": "strategy-family:"+_digest(family),
                                  "opportunityId": "strategy:"+_digest([family, snapshot]), "evidence": snapshot,
                                  "impactEstimate": None, "decisionAuthority": "review_only", "executionAuthorized": False})
    return {"environmentId": workspace, "readAt": now.isoformat(), "nextCursor": report["nextCursor"],
            "scope": "explicit_trial_options_on_current_portfolio_page", "scenario": inputs,
            "scenarioCapacityCents": capacity, "reservedBufferCents": scenario.modelCostEnvelopeCents-capacity,
            "eligibleTrials": rows, "heldTrials": held, "baseline": baseline, "typical": typical, "stress": stress,
            "scopeCompleteForRequestedTrials": not held,
            "changes": resilience_changes if resilience is not None else changes if baseline is not None and not held else None,
            "opportunityCostScoreWithinScenario": stress["priorityWeightedEvidenceScore"]-baseline["priorityWeightedEvidenceScore"] if baseline and not held and resilience is None else None,
            "resourcePoolContext": pool, "opportunities": opportunities, "observations": [],
            **({"portfolioResilience": resilience} if resilience is not None else {}),
            "decisionAuthority": "review_only", "executionAuthorized": False, "budgetChangesAuthorized": False,
            "financialReturnForecast": None, "limitations": "Hypothetical model-cost envelope, not available capital, quota headroom or authorization. Maximum historical cost is not an upper bound; confidence intervals are not future probabilities. Score is preference-weighted historical evidence, not business value. No real resource allocation, scheduling or execution."}
