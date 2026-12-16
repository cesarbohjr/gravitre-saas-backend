"""Read-only strategic lifecycle and revision-fenced refresh of unconfirmed research."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import logging
from threading import Lock
from typing import Any

from app.outcome_packs.monetary import currency_code, finite_number
from app.services.objective_research_confirmation import (
    ResearchConfirmationBlocked, execution_blocker, fingerprint, pending_research,
    prepare_confirmed_contract, valid_id,
)
from app.services.objective_research_evidence import qualification_enabled, strategic_candidates
from app.services.objective_target_window import source_record_day

REFRESH_MODES = {"manual", "enable_daily", "stop_daily", "scheduled"}
MAX_DRAFTS_PER_TICK = 5
logger = logging.getLogger(__name__)
_scan_lock = Lock()
_scan_cursor: dict[str, str] = {}


def _obj(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _utc(now: datetime):
    if now.utcoffset() is None:
        raise ResearchConfirmationBlocked("research_clock_unavailable")
    return now.astimezone(timezone.utc)


def _parts(goal: dict) -> tuple[dict, dict, dict]:
    metrics = _obj(goal.get("success_metrics"))
    return metrics, _obj(metrics.get("contract")), _obj(_obj(goal.get("plan")).get("estimated_impact"))


def refresh_grant(goal: dict, *, org: str, workspace: str, environment: str, now: datetime) -> str | None:
    """Return the real opt-in actor, never a generated autonomous identity."""
    metrics, contract, impact = _parts(goal)
    refresh = _obj(impact.get("researchRefresh"))
    grant = _obj(refresh.get("grant"))
    try:
        expires = datetime.fromisoformat(str(grant.get("expiresAt")).replace("Z", "+00:00"))
        issued = datetime.fromisoformat(str(grant.get("issuedAt")).replace("Z", "+00:00"))
        today = _utc(now)
        start = source_record_day(_obj(_obj(contract.get("target")).get("window")).get("start"))
        if (goal.get("status") != "draft" or not pending_research(goal) or not start or today.date() > start
                or metrics.get("promotion") or metrics.get("continuation") or "targetConfirmation" in contract
                or grant.get("orgId") != org or goal.get("org_id") != org
                or grant.get("environmentId") != workspace or contract.get("environmentId") != workspace
                or grant.get("environmentName") != environment or grant.get("objectiveId") != goal.get("id")
                or impact.get("environmentId") != workspace
                or not valid_id(grant.get("actorId")) or grant.get("readOnly") is not True
                or expires.utcoffset() is None or issued.utcoffset() is None
                or not issued <= today < expires <= issued + timedelta(days=7)):
            return None
        return grant["actorId"]
    except (ValueError, TypeError, OverflowError, ResearchConfirmationBlocked):
        return None


def refresh_due(goal: dict, *, org: str, workspace: str, environment: str, now: datetime) -> str | None:
    actor = refresh_grant(goal, org=org, workspace=workspace, environment=environment, now=now)
    refresh = _obj(_parts(goal)[2].get("researchRefresh"))
    checked = source_record_day(refresh.get("lastCheckedDay"))
    return actor if actor and checked and checked < _utc(now).date() else None


def normalize_refresh_proposal(contract: dict, fresh: Any, *, actor: str, workspace: str, now: datetime) -> dict:
    """Unknown evidence displaces a stale proposal but cannot change the contract."""
    fresh = _obj(fresh)
    if fresh.get("status") == "proposal":
        try:
            prepare_confirmed_contract(contract, fresh, fresh, actor=actor, workspace=workspace,
                                       selection=fresh.get("evidenceFingerprint"), now=now)
            # The canonical source reader uses the UTC observation day as the baseline's exclusive end.
            if _obj(fresh.get("baseline")).get("endExclusive") == str(_utc(now).date()):
                return deepcopy(fresh)
        except ResearchConfirmationBlocked:
            pass
    return {"status": "unknown", "reason": "fresh_comparable_source_evidence_unavailable",
            "requiresConfirmation": True, "executionAuthorized": False}


def refresh_draft_research(client: Any, settings: Any, *, org: str, workspace: str, environment: str,
                           actor: str, objective: str, revision: str, mode: str, now: datetime) -> dict:
    """Read/renew/revoke one draft; durable successor RPC arbitrates concurrent confirmation."""
    from app.services.objective_capability_composer import load_objective
    from app.services.objective_continuation import current_execution_role
    from app.services.objective_execution_scope import objective_environment_id

    now = _utc(now)
    if (mode not in REFRESH_MODES or not all(valid_id(x) for x in (org, workspace, actor, objective, revision))
            or not qualification_enabled(settings, org, workspace, environment)
            or current_execution_role(client, org, actor) not in {"owner", "admin"}):
        raise ResearchConfirmationBlocked("research_refresh_scope_unavailable")
    goal = load_objective(client, org, objective)
    if (not goal or goal.get("status") != "draft" or goal.get("org_id") != org
            or objective_environment_id(client, org, environment, goal) != workspace or not pending_research(goal)):
        raise ResearchConfirmationBlocked("research_draft_unavailable")
    metrics, contract, impact = _parts(goal)
    plan = _obj(goal.get("plan"))
    if (metrics.get("promotion") or metrics.get("continuation") or "targetConfirmation" in contract
            or contract.get("targetConfirmationRequired") is not True
            or any(k in impact for k in ("targetConfirmation", "bindingParentId", "capabilityInputBinding", "bindingDispatchable"))
            or _obj(contract.get("target")).get("value") is not None):
        raise ResearchConfirmationBlocked("research_refresh_incompatible_lineage")
    refresh = _obj(impact.get("researchRefresh"))
    if plan.get("id") != revision:
        # Read-only response to a racing retry; never perform additional provider reads for stale selection.
        if (impact.get("predecessorId") == revision and refresh.get("actorId") == actor
                and refresh.get("mode") == mode and refresh.get("changedDay") == str(now.date())):
            return {"status": "replayed", "objectiveId": objective, "revisionId": plan["id"],
                    "researchLifecycle": research_lifecycle(goal, {}, now=now), "executionAuthorized": False}
        raise ResearchConfirmationBlocked("research_revision_changed")
    target_window = _obj(_obj(contract.get("target")).get("window"))
    start = source_record_day(target_window.get("start"))
    if mode != "stop_daily" and (not start or start < now.date()):
        raise ResearchConfirmationBlocked("research_target_window_elapsed")
    if mode == "scheduled" and refresh_due(goal, org=org, workspace=workspace, environment=environment, now=now) != actor:
        raise ResearchConfirmationBlocked("research_refresh_not_due_or_not_authorized")
    proposal = None
    if mode != "stop_daily":
        from app.services.objective_governed_research import research_objective
        from app.services.objective_multi_source_research import discover_research_context

        fresh = research_objective(client, org, contract, environment, settings, actor, now=now)
        proposal = normalize_refresh_proposal(contract, fresh, actor=actor, workspace=workspace, now=now)
        if proposal["status"] == "proposal":
            proposal["candidateStrategies"] = strategic_candidates(proposal, {"steps": plan.get("proposed_steps") or []})
            proposal["crossSourceContext"] = discover_research_context(
                client, settings, org=org, environment=environment, actor=actor, proposal=proposal, now=now)
    if (objective_environment_id(client, org, environment, goal) != workspace
            or current_execution_role(client, org, actor) not in {"owner", "admin"}):
        raise ResearchConfirmationBlocked("research_refresh_scope_changed")
    result = client.rpc("append_objective_research_refresh", {
        "p_org": org, "p_env": workspace, "p_env_name": environment, "p_actor": actor,
        "p_objective": objective, "p_expected": revision, "p_expected_metrics": metrics,
        "p_mode": mode, "p_day": str(now.date()), "p_research": proposal,
    }).execute().data
    if (not isinstance(result, dict) or result.get("objectiveId") != objective
            or not valid_id(result.get("revisionId")) or result.get("executionAuthorized") is not False
            or result.get("status") not in {"refreshed", "unchanged", "stopped"}):
        raise ResearchConfirmationBlocked("research_refresh_conflict")
    return result


def refresh_due_drafts(client: Any, settings: Any, *, org: str, now: datetime | None = None) -> dict:
    """Bounded opt-in work on the existing measurement tick; default off, no dispatch."""
    now = _utc(now or datetime.now(timezone.utc))
    workspace = getattr(settings, "objective_source_research_environment_id", None)
    if not any(qualification_enabled(settings, org, workspace, name) for name in ("synthetic", "staging")):
        return {"scanned": 0, "refreshed": 0}
    from app.services.objective_capability_composer import load_objective
    from app.services.objective_execution_scope import objective_environment_id

    rows = (client.table("environments").select("name").eq("org_id", org).eq("id", workspace)
            .eq("is_active", True).limit(2).execute().data or [])
    environment = rows[0].get("name") if len(rows) == 1 else None
    if environment not in {"staging", "synthetic"}:
        return {"scanned": 0, "refreshed": 0}
    with _scan_lock:
        def page(after):
            q = (client.table("goals").select("id").eq("org_id", org).eq("category", "objective").eq("status", "draft")
                 .eq("success_metrics->contract->>environmentId", workspace)
                 .eq("success_metrics->contract->>targetConfirmationRequired", "true"))
            if after:
                q = q.gt("id", after)
            return q.order("id").limit(MAX_DRAFTS_PER_TICK).execute().data or []
        selected = page(_scan_cursor.get(org))
        if not selected and org in _scan_cursor:
            selected = page(None)
        if len(selected) >= MAX_DRAFTS_PER_TICK:
            _scan_cursor[org] = selected[-1]["id"]
            if len(_scan_cursor) > 128:
                _scan_cursor.pop(next(iter(_scan_cursor)))
        else:
            _scan_cursor.pop(org, None)
    refreshed = 0
    for item in selected:
        try:
            goal = load_objective(client, org, item["id"])
            if not goal or objective_environment_id(client, org, environment, goal) != workspace:
                continue
            actor = refresh_due(goal, org=org, workspace=workspace, environment=environment, now=now)
            if actor:
                result = refresh_draft_research(client, settings, org=org, workspace=workspace, environment=environment,
                    actor=actor, objective=item["id"], revision=goal["plan"]["id"], mode="scheduled", now=now)
                refreshed += int(result["status"] == "refreshed")
        except ResearchConfirmationBlocked:
            continue
        except Exception:
            logger.warning("research_refresh_tick_item_failed objective_id=%s", item.get("id"))
    return {"scanned": len(selected), "refreshed": refreshed}


def research_lifecycle(goal: dict, progress: dict, *, now: datetime) -> dict | None:
    """Surface-neutral status from the saved target and current receipt-qualified measurement."""
    _, contract, impact = _parts(goal)
    if not pending_research(goal) and "targetConfirmation" not in contract and "targetConfirmation" not in impact:
        return None
    now = _utc(now)
    window = _obj(_obj(contract.get("target")).get("window"))
    start, end = source_record_day(window.get("start")), source_record_day(window.get("end"))
    result = {"executionAuthorized": False, "targetChangedAutomatically": False}
    if pending_research(goal):
        proposal = _obj(impact.get("targetResearch"))
        fresh = (_obj(proposal.get("baseline")).get("endExclusive") == str(now.date())
                 and proposal.get("status") == "proposal" and fingerprint(proposal.get("evidenceFingerprint"))
                 and proposal.get("environmentId") == contract.get("environmentId")
                 and proposal.get("executionAuthorized") is False and proposal.get("requiresConfirmation") is True)
        status = ("target_window_elapsed" if not start or start < now.date() else
                  "awaiting_target_confirmation" if fresh else "research_refresh_required")
        return {**result, "status": status, "revisionId": _obj(goal.get("plan")).get("id"),
                "proposalFingerprint": proposal.get("evidenceFingerprint") if fresh and status == "awaiting_target_confirmation" else None,
                **({"targetProposal": {"target": proposal.get("target"), "currency": proposal.get("currency"),
                                       "requiresConfirmation": True}} if status == "awaiting_target_confirmation" else {}),
                "automaticReadsOptedIn": bool(refresh_grant(goal, org=goal.get("org_id"), workspace=contract.get("environmentId"),
                    environment=_obj(_obj(impact.get("researchRefresh")).get("grant")).get("environmentName"), now=now))}
    if execution_blocker(goal, _obj(goal.get("plan")).get("id")) or not start or not end or start > end:
        return {**result, "status": "confirmation_inconsistent"}
    outcome = _obj(progress.get("datedOutcome"))
    target = _obj(contract.get("target"))
    measured = outcome.get("measured")
    verified = (progress.get("revisionId") == _obj(goal.get("plan")).get("id")
                and progress.get("objectiveId") == goal.get("id") and progress.get("currentStatus") == "verified"
                and progress.get("measurementScope") == "receipted_objective_contribution"
                and outcome.get("basis") == "receipted_objective_contribution"
                and outcome.get("environmentId") == contract.get("environmentId") and outcome.get("metricKey") == contract.get("metricKey")
                and outcome.get("windowStart") == str(start) and outcome.get("windowEnd") == str(end)
                and outcome.get("currency") == currency_code(target.get("currency"))
                and outcome.get("target") == target.get("value") and measured == progress.get("current")
                and finite_number(measured) and measured >= 0 and finite_number(progress.get("current"))
                and finite_number(outcome.get("expected"))
                and 0 < outcome["expected"] <= target["value"]
                and type(outcome.get("evidenceCount")) is int and outcome["evidenceCount"] > 0
                and fingerprint(outcome.get("evidenceFingerprint")))
    if verified and now.date() >= start:
        elapsed = min((now.date() - start).days + 1, (end - start).days + 1)
        expected = float(Decimal(str(target["value"])) * elapsed / ((end - start).days + 1))
        verified = outcome["expected"] == expected
    if now.date() < start:
        status = "confirmed_not_started"
    elif now.date() > end:
        verdict = _obj(impact.get("datedVerdict"))
        if verified and outcome.get("status") == "met" and measured >= target["value"]:
            status = "window_closed_target_met"
        elif (not verified and verdict.get("verdict") == "succeeded"
              and verdict.get("scope") == "receipted_objective_contribution"
              and verdict.get("window") == window and verdict.get("target") == target["value"]
              and verdict.get("currency") == target.get("currency")
              and fingerprint(verdict.get("evidenceFingerprint"))):
            status = "window_closed_prior_verified_target_met"
            result["currentEvidenceUnavailable"] = True
            result["priorEvidenceFingerprint"] = verdict["evidenceFingerprint"]
        else:
            status = "window_closed_review_required"
    elif not verified:
        status = "monitoring_evidence_unavailable"
    elif outcome.get("status") == "met" and measured >= target["value"]:
        status = "verified_target_met"
    elif outcome.get("status") == "behind" and measured < outcome["expected"]:
        status = "verified_behind_pace"
    elif outcome.get("status") == "on_pace" and outcome["expected"] <= measured < target["value"]:
        status = "verified_on_pace"
    else:
        status = "monitoring_evidence_unavailable"
    return {**result, "status": status, "revisionId": _obj(goal.get("plan")).get("id"),
            "window": window, "evidenceFingerprint": outcome["evidenceFingerprint"] if verified else None}


def new_dispatch_blocker(goal: dict, *, now: datetime, progress: dict | None = None) -> str | None:
    """Stop new dispatch for closed or met dated targets; in-flight recovery stays untouched."""
    _, contract, impact = _parts(goal)
    if "targetConfirmation" not in contract and "targetConfirmation" not in impact:
        from app.services.objective_completion import dated_completion_lifecycle, CLOSED_OR_MET

        completion = dated_completion_lifecycle(goal, progress, now=now) or {}
        if completion.get("status") in CLOSED_OR_MET:
            return "Agreed dated objective target is closed or met; review before starting additional work"
        return None
    lifecycle = research_lifecycle(goal, progress or {}, now=now) or {}
    if lifecycle.get("status") in {"confirmation_inconsistent", "window_closed_target_met", "window_closed_prior_verified_target_met", "window_closed_review_required"}:
        return "Research-confirmed target is closed or inconsistent; review a new objective"
    if lifecycle.get("status") == "verified_target_met":
        return "Verified objective target has already been met; review before starting additional work"
    return None
