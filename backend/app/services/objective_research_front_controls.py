"""Read-only eligibility hints for explicit, scoped Front research decisions.

The POST routes still own all mutation authority, fresh source verification,
actor checks and CAS. Never expose this control as an assistant action.
"""
from datetime import datetime, timezone
from typing import Any

from app.services.objective_research_confirmation import (
    ResearchConfirmationBlocked, fingerprint, prepare_confirmed_contract, valid_id,
)
from app.services.objective_research_evidence import qualification_enabled


def front_research_control(client: Any, settings: Any, *, org: str, environment: str,
                           actor: str | None, objective: str, progress: dict,
                           now: datetime | None = None) -> dict | None:
    from app.services.objective_capability_composer import load_objective
    from app.services.objective_continuation import current_execution_role
    from app.services.objective_execution_scope import objective_environment_id
    from app.services.objective_research_lifecycle import research_lifecycle, new_dispatch_blocker
    from app.services.objective_research_continuation import confirmed_continuation_binding

    workspace = getattr(settings, "objective_source_research_environment_id", None)
    if (not all(valid_id(x) for x in (org, workspace, actor, objective))
            or not qualification_enabled(settings, org, workspace, environment)
            or current_execution_role(client, org, actor) not in {"owner", "admin"}):
        return None
    goal = load_objective(client, org, objective)
    if (not goal or goal.get("id") != objective or goal.get("org_id") != org
            or goal.get("status") != "draft" or progress.get("objectiveId") != objective
            or objective_environment_id(client, org, environment, goal) != workspace):
        return None
    metrics = goal.get("success_metrics") or {}
    contract, plan = metrics.get("contract") or {}, goal.get("plan") or {}
    impact = plan.get("estimated_impact") or {}
    revision = plan.get("id")
    if (not valid_id(revision) or progress.get("revisionId") != revision
            or metrics.get("promotion") or metrics.get("continuation")
            or any(k in impact for k in ("capabilityInputBinding", "bindingParentId", "bindingDispatchable"))):
        return None
    now = now or datetime.now(timezone.utc)
    state = research_lifecycle(goal, progress, now=now) or {}
    if state.get("revisionId") != revision:
        return None
    if state.get("status") == "awaiting_target_confirmation":
        saved = impact.get("targetResearch") or {}
        selected = state.get("proposalFingerprint")
        if not fingerprint(selected):
            return None
        try:
            prepared = prepare_confirmed_contract(contract, saved, saved, actor=actor,
                workspace=workspace, selection=selected, now=now)
        except ResearchConfirmationBlocked:
            return None
        target = prepared["target"]
        kind = "confirm_target"
    else:
        receipt = contract.get("targetConfirmation") or {}
        selected = receipt.get("evidenceFingerprint")
        if (not fingerprint(selected) or not confirmed_continuation_binding(goal, actor=actor,
                workspace=workspace, revision=revision, selection=selected)
                or new_dispatch_blocker(goal, now=now, progress=progress)):
            return None
        target = contract["target"]
        kind = "enable_continuation"
    return {"kind":kind,"objectiveId":objective,"revisionId":revision,"evidenceFingerprint":selected,
            "target":{"value":target["value"],"currency":target["currency"],"window":target["window"]},
            "executionAuthorized":False}
