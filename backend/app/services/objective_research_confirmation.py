"""Revision-bound target confirmation and non-authorizing dispatch admission."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re
from typing import Any
from uuid import UUID

from app.outcome_packs.monetary import currency_code, finite_number
from app.services.objective_research_evidence import qualification_enabled, requires_research_confirmation
from app.services.objective_target_window import source_record_day


class ResearchConfirmationBlocked(ValueError):
    pass


def _obj(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def valid_id(value: Any) -> bool:
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except (ValueError, TypeError):
        return False


def fingerprint(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def pending_research(goal: dict) -> bool:
    contract = _obj(_obj(goal.get("success_metrics")).get("contract"))
    impact = _obj(_obj(goal.get("plan")).get("estimated_impact"))
    return (contract.get("targetConfirmationRequired") is True
            or requires_research_confirmation(impact.get("targetResearch")))


def prepare_confirmed_contract(contract: dict, saved: dict, fresh: dict, *, actor: str,
                               workspace: str, selection: str, now: datetime) -> dict:
    """Only the exact still-current proposal may establish a target."""
    target = _obj(contract.get("target"))
    window = _obj(target.get("window"))
    fields = ("status", "metricKey", "currency", "sourceSystem", "measurementRecipe",
              "environmentId", "baseline", "referencePeriod", "evidenceFingerprint",
              "basis", "method", "target", "notAForecast", "requiresConfirmation", "executionAuthorized", "sourceCensusScope")
    if (not valid_id(actor) or not valid_id(workspace) or not fingerprint(selection)
            or contract.get("environmentId") != workspace or contract.get("metricKey") != "won_revenue"
            or contract.get("unit") != "currency" or contract.get("direction") != "increase"
            or contract.get("definitionSource") != "platform" or contract.get("constraints")
            or target.get("value") is not None or target.get("requested") is not None or target.get("relative")
            or saved.get("status") != "proposal" or saved.get("evidenceFingerprint") != selection
            or saved.get("environmentId") != workspace or saved.get("metricKey") != contract.get("metricKey")
            or saved.get("sourceSystem") != contract.get("sourceSystem")
            or saved.get("measurementRecipe") != contract.get("verificationRecipe")
            or saved.get("executionAuthorized") is not False or saved.get("requiresConfirmation") is not True
            or saved.get("notAForecast") is not True or any(saved.get(k) != fresh.get(k) for k in fields)):
        raise ResearchConfirmationBlocked("target_evidence_changed")
    proposal = _obj(saved.get("target"))
    start, end = source_record_day(window.get("start")), source_record_day(window.get("end"))
    end_exclusive = source_record_day(proposal.get("endExclusive"))
    currency = currency_code(saved.get("currency"))
    if (now.utcoffset() is None or not start or not end or not end_exclusive
            or window.get("kind") != "dated" or window.get("timezone") != "UTC"
            or start < now.astimezone(timezone.utc).date() or start > end
            or proposal.get("start") != window.get("start")
            or (end_exclusive - end).days != 1 or not currency
            or (target.get("currency") and target["currency"] != currency)):
        raise ResearchConfirmationBlocked("target_window_or_currency_changed")
    try:
        raw = Decimal(proposal["value"])
        amount = float(raw)
        if not raw.is_finite() or not 0 < raw <= Decimal("20000000000000000") or Decimal(str(amount)) != raw:
            raise ValueError
    except (TypeError, ValueError, OverflowError, KeyError, InvalidOperation) as exc:
        raise ResearchConfirmationBlocked("target_not_exactly_representable") from exc
    confirmed = deepcopy(contract)
    confirmed["target"] = {**target, "value": amount, "requested": amount, "currency": currency, "numericStatus": "specified"}
    confirmed["definitionConfirmed"] = True
    confirmed["confirmedBy"] = actor
    confirmed.pop("targetConfirmationRequired", None)
    baseline = _obj(contract.get("baseline"))
    confirmed["gap"] = (max(amount - baseline["value"], 0.0)
                        if baseline.get("status") == "verified" and baseline.get("currency") == currency
                        and finite_number(baseline.get("value")) else None)
    return confirmed


def execution_blocker(goal: dict, selected_revision: str | None) -> str | None:
    """A research confirmation is neither a write approval nor a plan approval."""
    if pending_research(goal):
        return "Research target requires explicit confirmation"
    contract = _obj(_obj(goal.get("success_metrics")).get("contract"))
    receipt = _obj(contract.get("targetConfirmation"))
    plan = _obj(goal.get("plan"))
    impact = _obj(plan.get("estimated_impact"))
    if "targetConfirmation" not in contract and "targetConfirmation" not in impact:
        return None
    if (not receipt or receipt != impact.get("targetConfirmation")
            or receipt.get("environmentId") != contract.get("environmentId")
            or not fingerprint(receipt.get("evidenceFingerprint"))
            or receipt.get("target") != contract.get("target")
            or contract.get("definitionConfirmed") is not True
            or contract.get("confirmedBy") != receipt.get("actorId")
            or not finite_number(_obj(contract.get("target")).get("value"))
            or _obj(contract.get("target")).get("value") <= 0
            or not valid_id(receipt.get("actorId"))
            or not valid_id(receipt.get("revisionId"))
            or receipt.get("executionAuthorized") is not False):
        return "Research target confirmation is inconsistent"
    if not selected_revision or selected_revision != plan.get("id"):
        return "Select the current confirmed Objective revision before execution"
    return None


def confirm_researched_target(client: Any, settings: Any, *, org: str, workspace: str,
                              environment: str, actor: str, objective: str,
                              revision: str, selection: str, now: datetime) -> dict:
    """Fresh source validation then one service-role transactional CAS; never dispatch."""
    from app.services.objective_capability_composer import load_objective, plan_objective, objective_plan_fields
    from app.services.objective_continuation import current_execution_role
    from app.services.objective_execution_scope import objective_environment_id
    from app.services.objective_governed_research import research_objective

    if (not all(valid_id(x) for x in (org, workspace, actor, objective, revision))
            or not fingerprint(selection) or not qualification_enabled(settings, org, workspace, environment)
            or current_execution_role(client, org, actor) not in {"owner", "admin"}):
        raise ResearchConfirmationBlocked("research_confirmation_scope_unavailable")
    goal = load_objective(client, org, objective)
    if (not goal or objective_environment_id(client, org, environment, goal) != workspace
            or goal.get("status") not in {"draft", "active"}):
        raise ResearchConfirmationBlocked("research_objective_unavailable")
    metrics = _obj(goal.get("success_metrics"))
    contract = _obj(metrics.get("contract"))
    plan = _obj(goal.get("plan"))
    impact = _obj(plan.get("estimated_impact"))
    if metrics.get("promotion") or metrics.get("continuation") or any(
            k in impact for k in ("capabilityInputBinding", "bindingParentId", "bindingDispatchable")):
        raise ResearchConfirmationBlocked("research_confirmation_incompatible_lineage")
    args = {"p_org": org, "p_env": workspace, "p_env_name": environment, "p_actor": actor,
            "p_objective": objective, "p_expected": revision, "p_fingerprint": selection,
            "p_expected_metrics": metrics, "p_contract": None, "p_plan": None}
    if plan.get("id") == revision:
        if goal.get("status") != "draft":
            raise ResearchConfirmationBlocked("research_objective_not_draft")
        saved = _obj(impact.get("targetResearch"))
        # Reject a wrong/expired selection before making any connector calls.
        prepare_confirmed_contract(contract, saved, saved, actor=actor, workspace=workspace,
                                   selection=selection, now=now)
        fresh = research_objective(client, org, contract, environment, settings, actor, now=now)
        if not isinstance(fresh, dict) or fresh.get("status") != "proposal":
            # Distinguish fresh-source unavailability from an invalid selection,
            # without reflecting source values or changing the admission gate.
            reason = _obj(fresh).get("reason")
            safe_reasons = {"source_research_deadline_exceeded", "source_record_read_failed",
                            "source_census_incomplete", "source_has_no_records", "research_scope_changed", "filtered_census_changed",
                            "filtered_census_record_changed", "currency_or_amount_unverified",
                            "record_measurement_unverified", "governed_source_read_unavailable"}
            raise ResearchConfirmationBlocked("target_recheck_" + (reason if reason in safe_reasons else "unavailable"))
        try:
            confirmed = prepare_confirmed_contract(contract, saved, fresh, actor=actor,
                                                   workspace=workspace, selection=selection, now=now)
        except ResearchConfirmationBlocked as exc:
            if str(exc) == "target_evidence_changed":
                raise ResearchConfirmationBlocked("target_recheck_evidence_changed") from exc
            raise
        brief = plan_objective(client, org, contract["statement"], environment_name=environment,
                               settings=settings, existing_contract=confirmed)
        if brief.get("contract") != confirmed or not isinstance(brief.get("plan"), dict):
            raise ResearchConfirmationBlocked("confirmed_strategy_unavailable")
        fields = objective_plan_fields(brief, revision=int(impact["revision"]) + 1, reason="confirmed_research_target")
        args.update(p_contract=confirmed, p_plan=fields)
    else:
        receipt = _obj(contract.get("targetConfirmation"))
        if (receipt.get("parentRevisionId") != revision or receipt.get("evidenceFingerprint") != selection
                or receipt.get("actorId") != actor or receipt.get("revisionId") != plan.get("id")
                or execution_blocker(goal, plan.get("id"))):
            raise ResearchConfirmationBlocked("research_revision_changed")
    if (objective_environment_id(client, org, environment, goal) != workspace
            or current_execution_role(client, org, actor) not in {"owner", "admin"}):
        raise ResearchConfirmationBlocked("research_confirmation_scope_changed")
    result = client.rpc("confirm_objective_research_target", args).execute().data
    if (not isinstance(result, dict) or result.get("status") not in {"confirmed", "replayed"}
            or not valid_id(result.get("revisionId")) or result.get("executionAuthorized") is not False
            or result.get("objectiveId") != objective
            or _obj(result.get("targetConfirmation")).get("actorId") != actor
            or _obj(result.get("targetConfirmation")).get("environmentId") != workspace
            or _obj(result.get("targetConfirmation")).get("evidenceFingerprint") != selection
            or _obj(result.get("targetConfirmation")).get("parentRevisionId") != revision
            or _obj(result.get("targetConfirmation")).get("revisionId") != result["revisionId"]):
        raise ResearchConfirmationBlocked("research_confirmation_conflict")
    return result

