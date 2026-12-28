"""Explicit, revision-bound member choice. The bulk endpoint retains its wire contract."""
from dataclasses import replace
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from supabase import create_client

from app.auth.dependencies import get_environment_context, require_org_member
from app.config import Settings, get_settings
from app.core.db import shared_service_client
from app.core.off_loop import to_the_end, turn
from app.services.objective_execution_scope import (
    ObjectiveClaimConflict, objective_claims, objective_environment_id,
)
from app.services.pending_goal_recommendation import goal_recommendation_reviewer

router = APIRouter(prefix="/api/goals", tags=["goals"])


class SelectedPlay(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision_id: str = Field(alias="revisionId", min_length=36, max_length=36)
    play_key: str = Field(alias="playKey", min_length=1, max_length=120)
    decision_id: str = Field(alias="decisionId", min_length=36, max_length=36)


@router.post("/objectives/{objective_id}/execute-one")
@to_the_end
async def execute_one_objective_play(
    objective_id: str,
    body: SelectedPlay,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
    reviewer: Annotated[Any, Depends(goal_recommendation_reviewer)],
) -> dict[str, Any]:
    from app.routers.plays import RunPlayRequest, _run_play
    from app.services.objective_capability_composer import load_objective, objective_progress
    from app.services.objective_continuation import current_execution_role
    from app.services.objective_member_selection import selection_options
    from app.services.objective_research_lifecycle import new_dispatch_blocker

    if settings.app_env not in {"dev", "test"}:
        raise HTTPException(404, "Single-Play start unavailable")
    user, org, role = member
    actor = user.get("user_id")
    client = shared_service_client(settings, create_client)
    if role == "viewer" or not actor or not current_execution_role(client, org, actor):
        raise HTTPException(403, "Member cannot start this Goal")
    goal = load_objective(client, org, objective_id)
    if not goal or not (workspace := objective_environment_id(client, org, environment_name, goal)):
        raise HTTPException(404, "Objective not found")
    plan = goal["plan"]
    if plan["id"] != body.revision_id:
        raise HTTPException(409, "Goal revision changed")
    if (goal["success_metrics"]["contract"].get("target") or {}).get("window"):
        if new_dispatch_blocker(goal, now=datetime.now(timezone.utc)):
            raise HTTPException(409, "Goal is no longer open for a new start")
        progress = objective_progress(client, org, objective_id)
        if not progress or new_dispatch_blocker(goal, now=datetime.now(timezone.utc), progress=progress):
            raise HTTPException(409, "Goal is no longer open for a new start")
    options, vector = selection_options(client, settings, org, environment_name, goal)
    matches = [i for i, item in enumerate(vector) if item["playKey"] == body.play_key]
    if len(matches) != 1 or options.get(body.play_key) != body.decision_id:
        raise HTTPException(409, "Selection does not match a current approval-bound step")
    index, = matches
    request = vector[index]
    try:
        # Compute the original vector and slot BEFORE selecting. A new mode
        # never renumbers the step or reinterprets a bulk retry.
        claims = objective_claims(org_id=org, actor_id=actor, environment_id=workspace,
                                  objective_id=objective_id, plan=plan, requests=vector, key=key)
        claim = replace(claims[index], single=True)
        async with turn(f"goal:{objective_id}"):  # A second tap finds the first one's run linked, not half made.
            result = await _run_play(
                body.play_key, RunPlayRequest(installationId=request["installationId"], objectiveId=objective_id,
                                             capabilityVendors=request["capabilityVendors"],
                                             planRevisionId=plan["id"], decisionId=body.decision_id),
                member=member, environment_name=environment_name, settings=settings,
                objective_claim=claim, reviewer=reviewer,
            )
    except ObjectiveClaimConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    replay = result.get("objectiveReplay") is True
    runs = result.get("workflowRuns") or []
    if (result.get("playRunId") != claim.run_id or result.get("executionAuthority") != "canonical_workflow_runtime"
            or (not replay and (len(runs) != 1 or not runs[0].get("runId") or not runs[0].get("approvalRequired")))):
        raise HTTPException(503, "Unable to confirm the selected workflow. Check your runs.")
    if not replay and goal["status"] == "draft":
        client.table("goals").update({"status": "active"}).eq("id", objective_id).eq(
            "org_id", org).eq("status", "draft").execute()
    return {"objectiveId": objective_id, "started": [] if replay else [body.play_key],
            "steps": [{**request, "state": "existing_execution" if replay else "started",
                       "playRunId": claim.run_id, "runStatus": result["status"]}]}
