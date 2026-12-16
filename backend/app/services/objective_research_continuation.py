"""Explicit opt-in on a saved, research-confirmed Objective; no second goal or write authority."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import Any

from app.services.objective_research_confirmation import (
    ResearchConfirmationBlocked, execution_blocker, fingerprint, valid_id,
)
from app.services.objective_research_evidence import qualification_enabled


def confirmed_continuation_binding(goal: dict, *, actor: str, workspace: str, revision: str,
                                   selection: str) -> bool:
    """Validate the sealed target against the exact plan selected by the member."""
    metrics = goal.get("success_metrics") or {}
    contract = metrics.get("contract") or {}
    plan = goal.get("plan") or {}
    impact = plan.get("estimated_impact") or {}
    receipt = contract.get("targetConfirmation") or {}
    return bool(
        goal.get("status") in {"draft", "active"}
        and not metrics.get("promotion")
        and plan.get("id") == revision
        and impact.get("environmentId") == workspace
        and contract.get("environmentId") == workspace
        and contract.get("metricKey") == "won_revenue"
        and contract.get("definitionConfirmed") is True
        and receipt.get("revisionId") == revision
        and receipt.get("actorId") == actor
        and receipt.get("evidenceFingerprint") == selection
        and not any(k in impact for k in ("capabilityInputBinding", "bindingParentId", "bindingDispatchable"))
        and execution_blocker(goal, revision) is None
    )


def matches_bound_consent(value: Any, *, actor: str, workspace: str, revision: str, selection: str) -> bool:
    from app.services.objective_continuation import CONTINUATION_MODE, CONFIRMED_BY_MEMBER

    if not isinstance(value, dict):
        return False
    try:
        stamp = datetime.fromisoformat(value.get("consentedAt", ""))
        if stamp.utcoffset() is None:
            return False
    except (ValueError, TypeError):
        return False
    return bool(value.get("mode") == CONTINUATION_MODE
                and value.get("actorId") == actor and value.get("environmentId") == workspace
                and value.get("definitionConfirmedBy") == CONFIRMED_BY_MEMBER
                and value.get("revisionId") == revision and value.get("targetEvidenceFingerprint") == selection
                and value.get("executionAuthorized") is False)


def enable_confirmed_continuation(client: Any, settings: Any, *, org: str, workspace: str,
                                  environment: str, actor: str, objective: str,
                                  revision: str, selection: str, now: datetime) -> dict:
    """Preflight only the saved plan; one service-only CAS commits consent and audit."""
    from app.services.objective_capability_composer import load_objective, org_context, objective_progress
    from app.services.objective_continuation import (
        continuation_blockers, current_execution_role, _evidence_unguarded,
    )
    from app.services.objective_execution_scope import objective_environment_id
    from app.services.objective_research_lifecycle import new_dispatch_blocker

    if (not all(valid_id(x) for x in (org, workspace, actor, objective, revision))
            or not fingerprint(selection)
            or not qualification_enabled(settings, org, workspace, environment)
            or current_execution_role(client, org, actor) not in {"owner", "admin"}):
        raise ResearchConfirmationBlocked("continuation_scope_unavailable")
    goal = load_objective(client, org, objective)
    if (not goal or goal.get("id") != objective or goal.get("org_id") != org
            or objective_environment_id(client, org, environment, goal) != workspace
            or not confirmed_continuation_binding(goal, actor=actor, workspace=workspace,
                                                 revision=revision, selection=selection)):
        raise ResearchConfirmationBlocked("confirmed_objective_revision_unavailable")
    metrics = goal["success_metrics"]
    existing = metrics.get("continuation")
    if existing is not None:
        if (goal.get("status") != "active" or not matches_bound_consent(existing, actor=actor,
                workspace=workspace, revision=revision, selection=selection)):
            raise ResearchConfirmationBlocked("continuation_already_bound_or_changed")
    else:
        if goal.get("status") != "draft":
            raise ResearchConfirmationBlocked("confirmed_objective_not_draft")
        if new_dispatch_blocker(goal, now=now) or new_dispatch_blocker(
                goal, now=now, progress=objective_progress(client, org, objective)):
            raise ResearchConfirmationBlocked("confirmed_objective_closed_or_met")
        # Fresh installation eligibility, but never re-plan or substitute a Play.
        brief = {
            "contract": deepcopy(metrics["contract"]),
            "plan": {"steps": deepcopy(goal["plan"].get("proposed_steps") or [])},
            "_context": org_context(client, org, environment_name=environment, settings=settings),
        }
        blockers = continuation_blockers(client, org, workspace, brief, settings=settings,
                                         environment_name=environment)
        if _evidence_unguarded(client, settings, org, environment, brief):
            blockers.append("evidence_read_not_before_write")
        if blockers:
            raise ResearchConfirmationBlocked("continuation_not_ready:" + ",".join(sorted(set(blockers))))
    if (objective_environment_id(client, org, environment, goal) != workspace
            or current_execution_role(client, org, actor) not in {"owner", "admin"}):
        raise ResearchConfirmationBlocked("continuation_scope_changed")
    result = client.rpc("enable_confirmed_objective_continuation", {
        "p_org": org, "p_env": workspace, "p_env_name": environment, "p_actor": actor,
        "p_objective": objective, "p_expected": revision, "p_fingerprint": selection,
        "p_expected_metrics": metrics,
    }).execute().data
    if (not isinstance(result, dict) or result.get("status") not in {"consented", "replayed"}
            or result.get("objectiveId") != objective or result.get("revisionId") != revision
            or result.get("executionAuthorized") is not False
            or not matches_bound_consent(result.get("continuation"), actor=actor, workspace=workspace,
                                         revision=revision, selection=selection)):
        raise ResearchConfirmationBlocked("continuation_conflict")
    return result
