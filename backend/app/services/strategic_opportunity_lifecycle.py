"""Durable advisory review receipts; reconcile against fresh canonical intelligence.

No review is an execution authorization, and no workspace metric change is
credited to a review. Existing Objective/Play approval and learning paths are
the only authorities for execution and attributed outcomes.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import re
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from app.core.durable_insert import insert_once
from app.plays.impact import RANGE_DAYS
from app.services.business_metrics_service import _finite_measurement
from app.services.objective_capability_composer import PERIOD_RANGE
from app.services.objective_execution_scope import active_environment_id
from app.services.objective_strategic_intelligence import strategic_intelligence
from app.services.objective_strategic_portfolio import PortfolioUnavailable

TABLE = "strategic_opportunity_reviews"
DECISIONS = frozenset({"prioritize_for_review", "defer", "dismiss"})


class ReviewConflict(ValueError):
    """The requested review cannot be saved against its exact evidence."""


class ReviewMissing(ValueError):
    """No receipt is visible in the selected active workspace."""


def _workspace(client: Any, org: str, environment: str) -> str:
    workspace = active_environment_id(client, org, environment)
    if not workspace:
        raise PortfolioUnavailable()
    return workspace


def _receipt_id(org: str, workspace: str, opportunity: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"gravitre:strategic-review:v1:{org}:{workspace}:{opportunity}"))


def _read(client: Any, org: str, workspace: str, review_id: str) -> dict[str, Any] | None:
    rows = (client.table(TABLE).select("*").eq("org_id", org).eq("environment_id", workspace)
            .eq("id", review_id).limit(2).execute().data or [])
    if len(rows) > 1:
        raise ReviewConflict("Ambiguous review receipt")
    if not rows:
        return None
    row = rows[0]
    if row.get("org_id") != org or row.get("environment_id") != workspace or row.get("id") != review_id:
        raise ReviewConflict("Invalid review receipt scope")
    return row


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {"reviewId": row["id"], "environmentId": row["environment_id"],
            "reviewedBy": row["actor_id"], "decision": row["decision"],
            "recordedAt": row.get("created_at"), "snapshot": row["snapshot"],
            "decisionAuthority": "review_only", "executionAuthorized": False}


def record_review(client: Any, org: str, environment: str, actor: str, opportunity: str, decision: str,
                  *, after: str | None = None, limit: int = 20, performance_range: str | None = None, economic_range: str | None = None, capital_scenario: dict[str, Any] | None = None) -> dict[str, Any]:
    """One immutable decision per exact evidence snapshot; replay reads it back."""
    if (not isinstance(opportunity, str) or not re.fullmatch(r"strategy:[a-f0-9]{64}", opportunity)
            or decision not in DECISIONS or performance_range not in (None, "7d", "30d", "90d")
            or economic_range not in (None, "7d", "30d", "90d") or sum(v is not None for v in (performance_range, economic_range, capital_scenario)) > 1 or type(limit) is not int or not 1 <= limit <= 50):
        raise ReviewConflict("Invalid review request")
    if capital_scenario is not None:
        from app.services.objective_capital_allocation import CapitalScenario
        try:
            capital_scenario = CapitalScenario.model_validate(capital_scenario).model_dump()
        except ValueError as exc:
            raise ReviewConflict("Invalid capital scenario") from exc
    try:
        org, actor = str(UUID(org)), str(UUID(actor))
        after = str(UUID(after)) if after is not None else None
    except (ValueError, TypeError, AttributeError):
        raise ReviewConflict("Invalid review scope or cursor") from None
    workspace = _workspace(client, org, environment)
    review_id = _receipt_id(org, workspace, opportunity)
    existing = _read(client, org, workspace, review_id)
    if existing:
        if existing["decision"] != decision or existing["actor_id"] != actor:
            raise ReviewConflict("This evidence already has an immutable review")
        if _workspace(client, org, environment) != workspace:
            raise PortfolioUnavailable()
        return {**_public(existing), "replayed": True}
    assessment = _assessment(client, org, environment, after=after, limit=limit, performance_range=performance_range, economic_range=economic_range, capital_scenario=capital_scenario)
    candidates = [c for c in assessment["opportunities"] if c["opportunityId"] == opportunity]
    if assessment["environmentId"] != workspace or len(candidates) != 1:
        raise ReviewConflict("Opportunity evidence changed or is outside this portfolio page")
    candidate = candidates[0]
    if candidate.get("executionAuthorized") is not False or candidate.get("decisionAuthority") != "review_only":
        raise ReviewConflict("Opportunity is not advisory")
    if _workspace(client, org, environment) != workspace:
        raise PortfolioUnavailable()
    row = {"id": review_id, "org_id": org, "environment_id": workspace, "actor_id": actor,
           "opportunity_id": opportunity, "decision": decision, "page_after": after, "page_limit": limit,
           "snapshot": {**candidate, "assessedAt": assessment["readAt"]}}
    acknowledged, created = insert_once(client, TABLE, row, identity=(
        "org_id", "environment_id", "opportunity_id", "actor_id", "decision"))
    if not acknowledged:
        raise ReviewConflict("Review could not be acknowledged; refresh before retrying")
    saved = _read(client, org, workspace, review_id)
    if not saved or saved["actor_id"] != actor or saved["decision"] != decision:
        raise ReviewConflict("Review receipt could not be confirmed")
    if _workspace(client, org, environment) != workspace:
        raise PortfolioUnavailable()
    # The assessment is historical even if a concurrent plan revision arrived
    # during insertion. Only future reconciliation can describe current state.
    return {**_public(saved), "replayed": not created}


def _assessment(client: Any, org: str, environment: str, *, after: str | None, limit: int,
                performance_range: str | None, economic_range: str | None = None, capital_scenario: dict[str, Any] | None = None) -> dict[str, Any]:
    if capital_scenario is not None:
        from app.services.objective_capital_allocation import CapitalScenario, capital_allocation
        return capital_allocation(client, org, environment, after=after, limit=limit, scenario=CapitalScenario.model_validate(capital_scenario))
    if economic_range is not None:
        from app.services.objective_economic_intelligence import economic_intelligence
        report = economic_intelligence(client, org, environment, after=after, limit=limit, range_key=economic_range)
        return {**report, "opportunities": report["investmentRecommendations"], "observations": []}
    if performance_range is None:
        return strategic_intelligence(client, org, environment, after=after, limit=limit)
    from app.services.objective_performance_intelligence import performance_intelligence

    report = performance_intelligence(client, org, environment, after=after, limit=limit, range_key=performance_range)
    return {**report, "opportunities": report["interventionRecommendations"], "observations": []}


def _time(value: Any) -> datetime | None:
    try:
        timestamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return timestamp if timestamp.tzinfo else None
    except (ValueError, TypeError, OverflowError):
        return None


def _value_observation(snapshot: dict[str, Any], assessment: dict[str, Any]) -> dict[str, Any]:
    result = {"status": "not_comparable", "workspaceChangeTowardTarget": None,
              "attributedValue": None, "causalImpactEstablished": False}
    if snapshot.get("kind") not in {"review_verified_shortfall", "resolve_capability_gap"}:
        return result
    objectives = snapshot["objectives"]
    if len(objectives) != 1:
        return result
    matches = [o for o in assessment["observations"] if o["objectiveId"] == objectives[0]["objectiveId"]]
    if len(matches) != 1:
        return result
    old, new = snapshot["evidence"], matches[0]
    for key in ("metricKey", "unit", "period", "target", "direction", "contractDefinitionId", "measurementDefinitionId"):
        if old.get(key) is None or old.get(key) != new.get(key):
            return result
    if (old["unit"] == "currency" or old["direction"] not in {"increase", "decrease"}
            or old.get("status") != "verified" or new.get("status") != "verified"
            or not all(_finite_measurement(v) for v in (old.get("current"), new.get("current"), new.get("remaining")))):
        return result
    original_read, current_read, latest = (_time(snapshot.get("assessedAt")), _time(assessment.get("readAt")),
                                          _time(new.get("latestVerifiedAt")))
    if not original_read or not current_read or not latest or not original_read < latest <= current_read:
        return {**result, "status": "awaiting_new_verified_measurement"}
    change = float(new["current"]) - float(old["current"])
    if old["direction"] == "decrease":
        change = -change
    if not _finite_measurement(change):
        return result
    days = RANGE_DAYS.get(PERIOD_RANGE.get(old["period"], ""))
    if not days:
        return result
    return {**result, "status": "observed_workspace_change", "metricKey": old["metricKey"], "unit": old["unit"],
            "baseline": old["current"], "current": new["current"], "remaining": new["remaining"],
            "workspaceChangeTowardTarget": change, "targetMetObserved": new["remaining"] == 0,
            "windowsOverlap": current_read - original_read < timedelta(days=days),
            "latestVerifiedAt": new["latestVerifiedAt"], "measurementScope": "workspace_aggregate"}


def reconcile_review(client: Any, org: str, environment: str, review_id: str) -> dict[str, Any]:
    """Re-read the original bounded page; missing/changed evidence never proves resolution."""
    workspace = _workspace(client, org, environment)
    row = _read(client, org, workspace, review_id)
    if not row:
        raise ReviewMissing("Review not found")
    snapshot = row["snapshot"]
    performance_range = snapshot["evidence"].get("performanceRange") if snapshot["kind"] == "review_relative_intervention_effectiveness" else None
    economic_range = snapshot["evidence"].get("economicRange") if snapshot["kind"] == "review_relative_model_cost_efficiency" else None
    capital_scenario = snapshot["evidence"].get("capitalScenario") if snapshot["kind"] == "review_capital_trial_rebalancing" else None
    assessment = _assessment(client, org, environment, after=row["page_after"], limit=row["page_limit"],
                             performance_range=performance_range, economic_range=economic_range, capital_scenario=capital_scenario)
    if assessment["environmentId"] != workspace or _workspace(client, org, environment) != workspace:
        raise PortfolioUnavailable()
    exact = [c for c in assessment["opportunities"] if c["opportunityId"] == row["opportunity_id"]]
    family = [c for c in assessment["opportunities"] if c["opportunityFamilyId"] == snapshot["opportunityFamilyId"]]
    value = _value_observation(snapshot, assessment)
    if exact:
        state = "review_current"
    elif family:
        state = "new_evidence_requires_review"
    elif value.get("targetMetObserved") is True:
        state = "target_met_observed"
    else:
        # A changed page, objective, confirmation or metric source can all
        # remove a candidate. Absence is neither closure nor verified benefit.
        state = "not_currently_observed"
    return {**_public(row), "lifecycleState": state, "checkedAt": assessment["readAt"],
            "replacementOpportunityIds": [c["opportunityId"] for c in family if c["opportunityId"] != row["opportunity_id"]],
            "valueObservation": value}


def list_reviews(client: Any, org: str, environment: str, *, after: str | None = None, limit: int = 20) -> dict[str, Any]:
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ReviewConflict("Invalid review limit")
    workspace = _workspace(client, org, environment)
    query = client.table(TABLE).select("*").eq("org_id", org).eq("environment_id", workspace)
    if after:
        query = query.gt("id", after)
    rows = query.order("id").limit(limit + 1).execute().data or []
    if (_workspace(client, org, environment) != workspace
            or any(r.get("org_id") != org or r.get("environment_id") != workspace for r in rows)):
        raise PortfolioUnavailable()
    return {"reviews": [_public(row) for row in rows[:limit]],
            "nextCursor": rows[limit - 1]["id"] if len(rows) > limit else None,
            "scope": "historical_review_receipts", "executionAuthorized": False}
