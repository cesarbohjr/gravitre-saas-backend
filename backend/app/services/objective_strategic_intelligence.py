"""Evidence-grounded strategic opportunity discovery on the canonical goal portfolio.

No new learning ledger, intervention engine, provider request, or dispatch
permission. Read one metric cohort per period; reuse the workspace value once
even if several departments track it. Saved scenarios remain historical.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from typing import Any

from app.plays.impact import RANGE_DAYS
from app.services import objective_strategic_portfolio as portfolio
from app.services.business_metrics_service import _finite_measurement, compute_business_metrics
from app.services.objective_capability_composer import PERIOD_RANGE


def _digest(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _metric_observation(metric: dict[str, Any], unit: str, period: str, now: datetime) -> dict[str, Any]:
    value, count = metric.get("value"), metric.get("verifiedResultCount")
    if metric.get("status") != "verified":
        return {"status": metric.get("status") or "unavailable", "current": None}
    if (not _finite_measurement(value) or type(count) is not int or count <= 0
            or metric.get("unit") != unit):
        return {"status": "incomplete_or_incompatible_measurement", "current": None}
    raw_time = metric.get("latestVerifiedAt")
    try:
        stamped = datetime.fromisoformat(str(raw_time).replace("Z", "+00:00"))
        if stamped.tzinfo is None or not now - timedelta(days=RANGE_DAYS[PERIOD_RANGE[period]]) <= stamped <= now:
            raise ValueError("measurement outside window")
    except (ValueError, KeyError, TypeError, OverflowError):
        return {"status": "measurement_time_unverified", "current": None}
    return {"status": "verified", "current": value, "verifiedResultCount": count,
            "latestVerifiedAt": stamped.astimezone(timezone.utc).isoformat(), "currency": metric.get("currency"),
            "measurementDefinitionId": metric.get("measurementDefinitionId")}


def _candidate(workspace: str, kind: str, entries: list[dict[str, Any]], evidence: dict[str, Any]) -> dict[str, Any]:
    revisions = sorted(({"objectiveId": e["objectiveId"], "revisionId": e["revisionId"]} for e in entries),
                       key=lambda r: r["objectiveId"])
    digest = _digest([workspace, kind, revisions, evidence])
    family = _digest([workspace, kind, [r["objectiveId"] for r in revisions], evidence.get("provider")])
    return {"opportunityId": "strategy:" + digest, "opportunityFamilyId": "strategy-family:" + family,
            "kind": kind, "objectives": revisions,
            "evidence": evidence, "decisionAuthority": "review_only",
            "impactEstimate": None, "executionAuthorized": False}


def strategic_intelligence(client: Any, org_id: str, environment_name: str, *,
                           after: str | None = None, limit: int = 20,
                           now: datetime | None = None) -> dict[str, Any]:
    """Fresh ledger observations plus persisted, revision-pinned coordination evidence."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("A timezone-aware assessment time is required")
    page = portfolio.strategic_portfolio(client, org_id, environment_name, after=after, limit=limit)
    workspace = page["environmentId"]
    by_period: dict[str, set[str]] = defaultdict(set)
    for entry in page["objectives"]:
        if (entry["definitionConfirmed"] and not entry["reviewOnly"] and not entry["audience"]
                and entry["period"] in PERIOD_RANGE and entry["metricKey"] and entry["unit"]):
            by_period[entry["period"]].add(entry["metricKey"])
    cohorts: dict[tuple[str, str], dict[str, Any]] = {}
    unavailable_periods = []
    for period, keys in sorted(by_period.items()):
        try:
            rows = compute_business_metrics(client, org_id, range_key=PERIOD_RANGE[period],
                                            metric_keys=sorted(keys), environment_id=workspace,
                                            environment_name=environment_name)["metrics"]
            index = {r["metricKey"]: r for r in rows if isinstance(r, dict) and r.get("metricKey") in keys}
            if len(rows) != len(index) or set(index) != keys:
                raise ValueError("Incomplete metric cohort")
            cohorts.update({(period, key): row for key, row in index.items()})
        except Exception:
            unavailable_periods.append(period)

    # The ledger read may have taken time. Withhold an objective that changed
    # since its plan/contract was read rather than associating new evidence with
    # the wrong decision. No stale list is reused as authority.
    entries = {}
    withheld = 0
    for entry in page["objectives"]:
        goal = portfolio.load_objective(client, org_id, entry["objectiveId"])
        if (not goal or goal.get("org_id") != org_id or goal.get("status") != "active"
                or portfolio.objective_environment_id(client, org_id, environment_name, goal) != workspace
                or portfolio._objective_entry(goal) != entry):
            withheld += 1
            continue
        entries[entry["objectiveId"]] = entry
    if portfolio.active_environment_id(client, org_id, environment_name) != workspace:
        raise portfolio.PortfolioUnavailable()

    candidates: list[dict[str, Any]] = []
    conflicts = set()
    for conflict in page["alignmentConflicts"]:
        ids = [conflict["lowerBoundObjectiveId"], conflict["upperBoundObjectiveId"]]
        if all(i in entries for i in ids):
            conflicts.update(ids)
            candidates.append(_candidate(workspace, "resolve_incompatible_targets", [entries[i] for i in ids], conflict))
    for item in page["sharedCriticalProviderScenarios"]:
        ids = item["objectiveIds"]
        if all(i in entries for i in ids):
            candidates.append(_candidate(workspace, "review_shared_provider_exposure", [entries[i] for i in ids],
                                         {**item, "source": "saved_single_provider_scenario",
                                          "planningTimes": [entries[i]["scenarioAssessment"]["plannedAt"] for i in ids]}))
    observations = []
    grouped: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for oid, entry in sorted(entries.items()):
        metric_id, period, unit = entry["metricKey"], entry["period"], entry["unit"]
        evidence = {"metricKey": metric_id, "period": period, "unit": unit, "target": entry["target"] if _finite_measurement(entry["target"]) else None,
                    "direction": entry["direction"]}
        # Revision-independent, but any measurement or target contract change
        # invalidates a comparison with an older review.
        evidence["contractDefinitionId"] = _digest([evidence, entry["definition"], entry["sourceSystem"],
                                                   entry["verificationRecipe"], entry["audience"], entry["definitionConfirmed"]])
        if entry["reviewOnly"] or not entry["definitionConfirmed"]:
            kind, observed = "confirm_objective_definition", {"status": "not_authorized_for_measurement", "current": None}
        elif entry["audience"]:
            kind, observed = "verify_audience_measurement", {"status": "scope_not_verified", "current": None}
        elif period not in PERIOD_RANGE or not metric_id or not unit:
            kind, observed = "define_measurement", {"status": "measurement_scope_unavailable", "current": None}
        else:
            observed = _metric_observation(cohorts.get((period, metric_id), {}), unit, period, now)
            if observed["status"] == "verified":
                grouped[(period, metric_id, unit)].append(oid)
            if entry["confirmedInputsHeld"]:
                kind = "review_confirmed_execution_inputs"
            elif oid in conflicts:
                kind = None  # conflict candidate is the review, not competing execution advice
            elif observed["status"] != "verified":
                kind = "collect_verified_measurement"
            elif unit == "currency":
                # The current contract has no explicit target-currency field.
                kind = "confirm_target_currency"
            elif not _finite_measurement(entry["target"]) or entry["direction"] not in {"increase", "decrease"}:
                kind = "confirm_numeric_target"
            else:
                remaining = max(0.0, float(entry["target"]) - float(observed["current"])
                                if entry["direction"] == "increase" else float(observed["current"]) - float(entry["target"]))
                if not _finite_measurement(remaining):
                    kind = "confirm_numeric_target"
                else:
                    evidence["remaining"] = remaining
                    kind = ("monitor_target_met" if remaining == 0 else
                            "review_verified_shortfall" if entry["readyPrimaryPlays"] else "resolve_capability_gap")
        observations.append({"objectiveId": oid, "revisionId": entry["revisionId"], **evidence, **observed,
                             "measurementScope": "workspace_aggregate_not_objective_attribution"})
        # A held revision supersedes even audience/data suggestions; no replacement
        # strategy is proposed until its confirmed inputs receive member review.
        if entry["confirmedInputsHeld"] and not entry["reviewOnly"]:
            kind = "review_confirmed_execution_inputs"
        if kind and kind != "monitor_target_met":
            candidates.append(_candidate(workspace, kind, [entry], {**evidence, **observed,
                                        "readyPrimaryPlays": entry["readyPrimaryPlays"] if kind == "review_verified_shortfall" else []}))
    return {"environmentId": workspace, "readAt": now.isoformat(), "scope": "current_portfolio_page",
            "nextCursor": page["nextCursor"], "observations": observations,
            "sharedMetricObservations": [{"metricKey": key, "period": period, "unit": unit, "objectiveIds": ids}
                                         for (period, key, unit), ids in sorted(grouped.items()) if len(ids) > 1],
            "opportunities": candidates, "withheldChangedObjectives": withheld,
            "unavailableMeasurementPeriods": unavailable_periods,
            "decisionAuthority": "review_only",
            "limitations": "Rolling verified workspace measurements are not causal or attributed outcomes. Cross-department metric observations are not additive. No execution or policy change is authorized."}
