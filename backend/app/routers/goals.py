from __future__ import annotations

from typing import Annotated, Any, Literal
from pydantic import AwareDatetime

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from supabase import create_client
from app.core.db import shared_service_client

from app.auth.dependencies import get_current_user, get_environment_context, get_org_context, require_org_member
from app.config import Settings, get_settings
from app.services.confidence_honesty import CONFIDENCE_SOURCE_HEURISTIC, label_confidence
from app.services.goal_service import get_goal_service

router = APIRouter(prefix="/api/goals", tags=["goals"])


@router.get("/diagnostics/sales/runs/{run_id}")
def sales_run_diagnosis(
    run_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Inspect an already executed, tenant-bound sales workflow; never dispatch."""
    from uuid import UUID
    from app.workflows.repository import get_supabase_client
    from app.workflows.sales_growth_recipe import (
        GoalCompilationBlocked,
        diagnose_authenticated_sales_run,
    )

    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    try:
        validated_run_id = str(UUID(run_id))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid run ID") from exc
    try:
        result = diagnose_authenticated_sales_run(
            client=get_supabase_client(settings),
            org_id=org_id,
            environment_name=environment_name,
            run_id=validated_run_id,
        )
    except GoalCompilationBlocked as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow run not found")
    return result


@router.get("/diagnostics/analytics/runs/{run_id}")
def analytics_run_diagnosis(
    run_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Read-only GA4 report evidence from a completed governed workflow."""
    from uuid import UUID
    from app.workflows.repository import get_supabase_client
    from app.services.analytics_metric_evidence import (
        AnalyticsEvidenceBlocked, diagnose_ga4_run,
    )

    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    try:
        validated_run_id = str(UUID(run_id))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid run ID") from exc
    try:
        result = diagnose_ga4_run(
            client=get_supabase_client(settings), org_id=org_id,
            environment_name=environment_name, run_id=validated_run_id,
        )
    except AnalyticsEvidenceBlocked as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow run not found")
    return result


class CrossSourceOpportunityRequest(BaseModel):
    crm_run_id: str = Field(..., alias="crmRunId")
    analytics_run_id: str = Field(..., alias="analyticsRunId")

    model_config = {"populate_by_name": True}


@router.post("/diagnostics/opportunities")
def preview_cross_source_opportunities(
    body: CrossSourceOpportunityRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Tenant-scoped evidence and advisory Play bindings; never dispatch writes."""
    from datetime import datetime, timezone
    from uuid import UUID
    from app.workflows.repository import get_supabase_client
    from app.plays.workflow_bindings import list_all_play_workflow_bindings
    from app.services.cross_source_opportunity_service import (
        OpportunityAssessmentBlocked, assess_cross_source_opportunities,
    )

    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    try:
        crm_run = str(UUID(body.crm_run_id))
        analytics_run = str(UUID(body.analytics_run_id))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid source run ID") from exc
    client = get_supabase_client(settings)
    installations = (
        client.table("play_installations").select("id,play_key,status,environment_name,org_id")
        .eq("org_id", org_id).eq("environment_name", environment_name).execute().data or []
    )
    # The binding query is already org-scoped. Verify each referenced workflow
    # belongs to the same tenant and selected environment before surfacing it.
    raw_bindings = list_all_play_workflow_bindings(client, org_id)
    bindings: dict[str, list[dict[str, Any]]] = {}
    for key, items in raw_bindings.items():
        # Canonical run_play dispatches ALL workflows bound to a Play. Never
        # advertise a one-workflow intervention if extra bindings might run.
        if len(items) != 1:
            continue
        item = items[0]
        workflow_id = str(item.get("workflowId") or "")
        if not workflow_id or item.get("status") in {"archived", "deleted"}:
            continue
        verified = (
            client.table("workflows").select("id")
            .eq("id", workflow_id).eq("org_id", org_id)
            .eq("environment", environment_name).limit(1).execute().data or []
        )
        if verified:
            bindings[key] = [{
                **item, "org_id": org_id, "environment_name": environment_name,
            }]
    try:
        assessment = assess_cross_source_opportunities(
            client=client, org_id=org_id, environment_name=environment_name,
            crm_run_id=crm_run, analytics_run_id=analytics_run,
            as_of=datetime.now(timezone.utc),
            installed_plays=[{**item, "installed": True} for item in installations],
            workflow_bindings=bindings,
        )
    except OpportunityAssessmentBlocked as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if assessment.get("status") == "SOURCE_RUN_NOT_FOUND":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source run not found")
    return assessment


class GovernedOpportunityHandoffRequest(CrossSourceOpportunityRequest):
    opportunity_id: str = Field(..., alias="opportunityId")
    confirm_submit_to_play: bool = Field(default=False, alias="confirmSubmitToPlay")
    agent_job_id: str | None = Field(default=None, alias="agentJobId", max_length=64)


@router.post("/diagnostics/opportunities/handoff")
async def handoff_cross_source_opportunity(
    body: GovernedOpportunityHandoffRequest,
    member: Annotated[tuple, Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Explicit user handoff to the existing Play router; never approve writes.

    Recompute evidence and tenant bindings on every request. A submitted Play
    is still governed by Play readiness, workflow policy and human approval.
    """
    from app.services.governed_opportunity_handoff import submit_confirmed_opportunity

    def assess_current(*, user: dict[str, Any], org_id: str, environment_name: str,
                       settings: Settings) -> dict[str, Any]:
        return preview_cross_source_opportunities(
            CrossSourceOpportunityRequest(
                crm_run_id=body.crm_run_id, analytics_run_id=body.analytics_run_id,
            ),
            _user=user, org_id=org_id, environment_name=environment_name, settings=settings,
        )

    return await submit_confirmed_opportunity(
        opportunity_id=body.opportunity_id,
        confirmed_submission=body.confirm_submit_to_play,
        agent_job_id=body.agent_job_id,
        member=member,
        environment_name=environment_name,
        settings=settings,
        assess_current=assess_current,
    )


@router.get("/diagnostics/opportunities/play-runs/{play_run_id}/acceptance")
def inspect_opportunity_acceptance(
    play_run_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Read-only verification of independently persisted Play/outcome facts."""
    from uuid import UUID
    from app.workflows.repository import get_supabase_client
    from app.services.opportunity_acceptance_service import (
        AcceptanceEvidenceBlocked, inspect_opportunity_play_run,
    )

    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    try:
        run_id = str(UUID(play_run_id))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid Play run ID") from exc
    try:
        evidence = inspect_opportunity_play_run(
            client=get_supabase_client(settings), org_id=org_id,
            environment_name=environment_name, play_run_id=run_id,
        )
    except AcceptanceEvidenceBlocked as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if evidence is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Play run not found")
    return evidence


class GeneratePlanRequest(BaseModel):
    objective: str | None = None
    context: str | None = None
    constraints: list[str] = Field(default_factory=list)


@router.post("/{goal_id}/generate-plan")
async def generate_plan(
    goal_id: str,
    body: GeneratePlanRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    environment_name: Annotated[str, Depends(get_environment_context)] = "production",
) -> dict[str, Any]:
    """Plan a goal with the same objective planner chat, voice and Plays use.

    A measurable goal ("150 qualified leads per month") gets the objective
    plan: Plays as steps, capability-resolved connectors, approvals and an
    honest feasibility estimate. Only a goal that is not measurable falls back
    to drafting a workflow resource for it, which is a resource generator, not
    a second planner.
    """
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")

    client = shared_service_client(settings, create_client)
    existing = (
        client.table("goals")
        .select("id")
        .eq("id", goal_id)
        .eq("org_id", org_id)
        .limit(1)
        .execute()
    )
    if not existing.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")

    goal_text = (body.objective or "").strip() or "Define measurable goal outcome"
    objective_plan = _goal_plan_from_objective(
        client, org_id, goal_text, environment_name=environment_name, settings=settings, body=body
    )
    if objective_plan is not None:
        return _save_goal_plan(client, org_id, goal_id, objective_plan)

    goal_service = get_goal_service()
    generated = await goal_service.generate_workflow(
        goal=goal_text,
        org_context=body.context,
        org_id=org_id,
    )

    proposed_steps = [
        {
            "id": node.id,
            "title": node.name,
            "owner": generated.department,
            "status": "planned",
        }
        for node in generated.nodes
        if node.type not in ("start", "end")
    ]
    if not proposed_steps:
        proposed_steps = [
            {"id": "step-1", "title": generated.name, "owner": generated.department, "status": "planned"},
        ]

    impact_confidence = 0.75 if generated.risk_level == "low" else 0.6
    estimated_impact = {
        **label_confidence(impact_confidence, source=CONFIDENCE_SOURCE_HEURISTIC, is_estimate=True),
        "expectedLift": generated.success_criteria[0] if generated.success_criteria else "TBD",
        "contextSummary": body.context or "Generated via governed goal planner.",
        "constraints": body.constraints,
    }

    approval_gates = [
        {"phase": "pre-launch", "required": generated.requires_approval, "approverRole": "owner"},
    ]
    return _save_goal_plan(
        client,
        org_id,
        goal_id,
        {
            "proposed_steps": proposed_steps,
            "required_connectors": generated.required_connectors or [],
            "approval_gates": approval_gates,
            "estimated_impact": estimated_impact,
        },
    )


def _goal_plan_from_objective(
    client: Any,
    org_id: str,
    goal_text: str,
    *,
    environment_name: str,
    settings: Settings,
    body: GeneratePlanRequest,
) -> dict[str, Any] | None:
    from app.services.objective_capability_composer import looks_like_objective, plan_objective

    if not looks_like_objective(goal_text):
        return None
    try:
        brief = plan_objective(client, org_id, goal_text, environment_name=environment_name, settings=settings)
    except Exception:  # noqa: BLE001 — fall back to the workflow draft rather than failing the request
        return None
    if not isinstance(brief, dict) or not (brief.get("plan") or {}).get("steps"):
        return None
    plan = brief["plan"]
    contract = brief.get("contract") or {}
    feasibility = brief.get("feasibility") or {}
    department = next(
        (str(r.get("department") or "") for r in brief.get("resources") or [] if r.get("movesPrimary")), ""
    )
    proposed_steps = [
        {
            "id": str(step.get("playKey") or f"step-{idx + 1}"),
            "title": str(step.get("name") or step.get("playKey") or "Step"),
            "owner": department or None,
            "status": "planned" if step.get("status") == "ready" else str(step.get("status") or "planned"),
            "why": step.get("why"),
        }
        for idx, step in enumerate(plan["steps"])
    ]
    connectors: list[str] = []
    for row in (plan.get("capabilityLedger") or {}).values():
        vendor = str((row or {}).get("selected") or "")
        if vendor and vendor != "gravitre" and vendor not in connectors:
            connectors.append(vendor)
    return {
        "proposed_steps": proposed_steps,
        "required_connectors": connectors,
        "approval_gates": [
            {"phase": "pre-launch", "required": bool(plan.get("requiresApproval", True)), "approverRole": "owner"}
        ],
        "estimated_impact": {
            # A target is not a forecast: no confidence number is invented here.
            "verdict": feasibility.get("verdict"),
            "targetIsNotAPromise": True,
            "expectedLift": None,
            "contextSummary": brief.get("summary") or body.context or "Planned by the objective planner.",
            "constraints": body.constraints,
            "objectiveContract": {
                "metricKey": contract.get("metricKey"),
                "target": contract.get("target"),
                "period": contract.get("period"),
            },
        },
    }


def _save_goal_plan(client: Any, org_id: str, goal_id: str, plan: dict[str, Any]) -> dict[str, Any]:
    proposed_steps = plan["proposed_steps"]
    required_connectors = plan["required_connectors"]
    approval_gates = plan["approval_gates"]
    estimated_impact = plan["estimated_impact"]
    inserted = (
        client.table("goal_plans")
        .insert(
            {
                "org_id": org_id,
                "goal_id": goal_id,
                "proposed_steps": proposed_steps,
                "required_connectors": required_connectors,
                "required_agents": [],
                "approval_gates": approval_gates,
                "estimated_impact": estimated_impact,
            }
        )
        .execute()
    )
    if not inserted.data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The proposal was generated but could not be saved.",
        )
    plan_id = str(inserted.data[0]["id"])

    return {
        "planId": plan_id,
        "goalPlan": {
            "id": plan_id,
            "goalId": goal_id,
            "proposedSteps": proposed_steps,
            "requiredConnectors": required_connectors,
            "requiredAgents": [],
            "approvalGates": approval_gates,
            "estimatedImpact": estimated_impact,
        },
        "proposedSteps": proposed_steps,
        "requiredConnectors": required_connectors,
        "requiredAgents": [],
        "approvalGates": approval_gates,
        "estimatedImpact": estimated_impact,
    }


# --------------------------------------------------------------------------- objectives
# An objective is a goal whose success_metrics hold an objective contract on a
# canonical, source-verified metric. Planning, progress and replanning run on
# the Outcome Ownership composer; execution runs through the canonical Play runtime.


class ObjectiveRequest(BaseModel):
    statement: str = Field(..., min_length=3, max_length=800)
    metric_key: str | None = Field(default=None, alias="metricKey", max_length=120)
    target: float | None = None
    period: str | None = Field(default=None, pattern="^(week|month|quarter|year)$")
    definition_confirmed: bool = Field(default=False, alias="definitionConfirmed")

    model_config = {"populate_by_name": True}


def _objective_org(org_id: str | None) -> str:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    return org_id


def _objective_brief(body: ObjectiveRequest, client: Any, org_id: str, environment_name: str, settings: Settings) -> dict[str, Any]:
    from app.services.objective_capability_composer import plan_objective

    brief = plan_objective(
        client,
        org_id,
        body.statement,
        metric_key=body.metric_key,
        target=body.target,
        period=body.period,
        environment_name=environment_name,
        settings=settings,
    )
    if body.definition_confirmed and isinstance(brief.get("contract"), dict):
        brief["contract"]["definitionConfirmed"] = True
    return brief


@router.post("/objectives/plan")
def preview_objective_plan(
    body: ObjectiveRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.services.objective_capability_composer import public_brief

    client = shared_service_client(settings, create_client)
    return public_brief(_objective_brief(body, client, _objective_org(org_id), environment_name, settings))


@router.post("/objectives")
def create_objective(
    body: ObjectiveRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.services.objective_capability_composer import save_objective
    from app.services.objective_execution_scope import active_environment_id

    org = _objective_org(org_id)
    client = shared_service_client(settings, create_client)
    environment_id = active_environment_id(client, org, environment_name)
    if not environment_id:
        raise HTTPException(status_code=409, detail="Objective workspace is unavailable")
    brief = _objective_brief(body, client, org, environment_name, settings)
    if not brief.get("plan"):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=brief.get("summary") or "Objective needs a metric")
    if active_environment_id(client, org, environment_name) != environment_id:
        raise HTTPException(status_code=409, detail="Objective workspace changed during planning")
    brief["contract"]["environmentId"] = environment_id
    return save_objective(client, org, brief, status="active" if body.definition_confirmed else "draft")


class LegacyObjectiveResolutionRequest(BaseModel):
    metric_key: str | None = Field(default=None, alias="metricKey", max_length=120)
    target: float | None = None
    period: str | None = Field(default=None, pattern="^(week|month|quarter|year)$")


@router.post("/objectives/resolve/{goal_id}")
def resolve_goal_objective(
    goal_id: str,
    body: LegacyObjectiveResolutionRequest,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Resolve an existing canonical objective or preview the owned legacy goal."""
    from uuid import UUID

    from app.services.goal_records import get_goal
    from app.services.objective_capability_composer import GOAL_CATEGORY, load_objective, public_brief

    try:
        goal_id = str(UUID(goal_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Goal not found") from exc
    _, org, _ = member
    client = shared_service_client(settings, create_client)
    goal = get_goal(client, org, goal_id)
    if not goal:
        raise HTTPException(status_code=404, detail="Goal not found")
    if goal.get("category") == GOAL_CATEGORY:
        objective = load_objective(client, org, goal_id)
        metrics = objective.get("success_metrics") if objective else None
        if isinstance(metrics, dict) and isinstance(metrics.get("contract"), dict) and objective.get("plan"):
            from app.services.objective_execution_scope import objective_environment_id

            if not objective_environment_id(client, org, environment_name, objective):
                raise HTTPException(status_code=404, detail="Objective not found")
            return {"status": "resolved", "objectiveId": goal_id}
        raise HTTPException(status_code=409, detail="Canonical objective contract is incomplete")
    statement = goal.get("objective")
    if not isinstance(statement, str) or not 3 <= len(statement.strip()) <= 800:
        return {"status": "clarification_required", "objectiveId": None, "legacyGoalId": goal_id,
                "summary": "Provide a business objective before creating a canonical objective."}
    preview = ObjectiveRequest(statement=statement.strip(), metricKey=body.metric_key,
                               target=body.target, period=body.period)
    brief = _objective_brief(preview, client, org, environment_name, settings)
    return {"status": "preview" if brief.get("plan") else "clarification_required",
            "objectiveId": None, "legacyGoalId": goal_id, "brief": public_brief(brief)}


class LegacyObjectivePromotionRequest(BaseModel):
    expected_updated_at: AwareDatetime = Field(alias="expectedUpdatedAt")
    metric_key: str = Field(alias="metricKey", min_length=1, max_length=120)
    target: float = Field(allow_inf_nan=False)
    period: Literal["week", "month", "quarter", "year"]
    confirmed: Literal[True]


@router.post("/objectives/promote/{goal_id}")
def promote_goal_objective(
    goal_id: str,
    body: LegacyObjectivePromotionRequest,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, str]:
    """Explicitly promote a reviewed legacy draft, never start an execution."""
    from datetime import timezone
    from uuid import UUID

    from app.outcome_packs.registry import metric_definition
    from app.services.approval_action_binding import digest_plan_args
    from app.services.goal_records import get_goal
    from app.services.objective_capability_composer import GOAL_CATEGORY, objective_plan_fields
    from app.services.objective_execution_scope import active_environment_id

    user, org, role = member
    if role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Organization administrator required")
    try:
        goal_id = str(UUID(goal_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Goal not found") from exc
    client = shared_service_client(settings, create_client)
    environment_id = active_environment_id(client, org, environment_name)
    goal = get_goal(client, org, goal_id) if environment_id else None
    if not goal:
        raise HTTPException(status_code=404, detail="Goal not found")
    expected = body.expected_updated_at.astimezone(timezone.utc).isoformat()
    fingerprint = digest_plan_args({
        "version": 1, "goalId": goal_id, "environmentId": environment_id,
        "expectedUpdatedAt": expected, "metricKey": body.metric_key,
        "target": body.target, "period": body.period,
    })
    contract = plan = None
    if goal.get("category") != GOAL_CATEGORY:
        statement = (goal.get("objective") or "").strip()
        if not 3 <= len(statement) <= 800 or goal.get("status") != "draft":
            raise HTTPException(status_code=409, detail="A valid legacy draft is required")
        if not metric_definition(body.metric_key):
            raise HTTPException(status_code=422, detail="Confirm a supported canonical metric")
        brief = _objective_brief(ObjectiveRequest(
            statement=statement, metricKey=body.metric_key, target=body.target,
            period=body.period, definitionConfirmed=True,
        ), client, org, environment_name, settings)
        contract = brief.get("contract") or {}
        if not brief.get("plan") or contract.get("metricKey") != body.metric_key:
            raise HTTPException(status_code=422, detail="Confirm a supported canonical metric")
        target = contract.get("target") or {}
        if target.get("relative") or target.get("value") != body.target or target.get("period") != body.period:
            raise HTTPException(status_code=422, detail="Confirm an absolute canonical target and period")
        contract["environmentId"] = environment_id
        plan = objective_plan_fields(brief, revision=1, reason="legacy_promotion")
    result = client.rpc("promote_legacy_goal_in_place", {
        "p_org": org, "p_actor": user["user_id"], "p_environment": environment_id,
        "p_environment_name": environment_name, "p_goal": goal_id, "p_expected": expected,
        "p_fingerprint": fingerprint, "p_contract": contract, "p_plan": plan,
    }).execute().data
    if result == "forbidden":
        raise HTTPException(status_code=403, detail="Organization administrator required")
    if result == "missing":
        raise HTTPException(status_code=404, detail="Goal not found")
    if result not in ("promoted", "resolved"):
        raise HTTPException(status_code=409, detail="Goal changed or promotion does not match")
    return {"objectiveId": goal_id, "status": result}


class ObjectiveInputPreviewRequest(BaseModel):
    revision_id: str | None = Field(default=None, alias="revisionId", max_length=36)
    play_key: str | None = Field(default=None, alias="playKey", max_length=120)
    action: Literal["freshservice.tickets.update_status"] | None = None
    connector_id: str | None = Field(default=None, alias="connectorId", max_length=36)
    ticket_id: int | None = Field(default=None, alias="ticketId", strict=True, gt=0, le=2**63 - 1)
    target_status: int | None = Field(default=None, alias="targetStatus", strict=True)


@router.post("/objectives/{objective_id}/inputs/preview")
def preview_objective_inputs(
    objective_id: str,
    body: ObjectiveInputPreviewRequest,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Preview provider-verified inputs; does not mutate a plan or claim a run."""
    from uuid import UUID

    from app.services.objective_capability_binding import (
        BindingScope, CapabilityBindingRequired, FreshserviceTicketInput, bind_freshservice_ticket_input,
    )
    from app.services.objective_capability_composer import load_objective
    from app.services.objective_execution_scope import objective_environment_id

    user, org, role = member
    if role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Organization administrator required")
    try:
        objective_id = str(UUID(objective_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Objective not found") from exc
    client = shared_service_client(settings, create_client)
    objective = load_objective(client, org, objective_id)
    environment_id = objective_environment_id(client, org, environment_name, objective) if objective else None
    if not environment_id:
        raise HTTPException(status_code=404, detail="Objective not found")

    missing = [name for name, value in (
        ("revisionId", body.revision_id), ("playKey", body.play_key), ("action", body.action),
        ("connectorId", body.connector_id), ("ticketId", body.ticket_id), ("targetStatus", body.target_status),
    ) if value is None or value == ""]
    response = {"objectiveId": objective_id, "status": "clarification_required", "dispatchable": False}
    if missing:
        return {**response, "missingInputs": missing}
    assert body.revision_id and body.play_key and body.connector_id
    assert body.ticket_id is not None and body.target_status is not None
    if objective["plan"]["id"] != body.revision_id:
        return {**response, "reason": "Refresh the selected plan revision"}
    scope = BindingScope(org, environment_name, environment_id, user["user_id"],
                         objective_id, body.revision_id, body.play_key)
    try:
        candidate = bind_freshservice_ticket_input(
            client, settings, scope=scope,
            selected=FreshserviceTicketInput(body.connector_id, body.ticket_id, body.target_status),
        )
    except CapabilityBindingRequired as exc:
        return {**response, "reason": str(exc)}
    return {
        **response, "status": "ready_for_review", "revisionId": body.revision_id,
        "review": {
            "action": candidate.action, "connectorId": candidate.connector_id,
            "ticketId": candidate.record_id, "observedStatus": candidate.observed_status,
            "targetStatus": candidate.target_status,
        },
    }


class ObjectiveInputConfirmRequest(ObjectiveInputPreviewRequest):
    confirmed: Literal[True]


@router.post("/objectives/{objective_id}/inputs/confirm")
def confirm_objective_inputs(
    objective_id: str,
    body: ObjectiveInputConfirmRequest,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Append a non-dispatchable revision after resolving the source again."""
    from uuid import UUID

    from app.services.objective_capability_binding import (
        BindingScope, CapabilityBindingRequired, FreshserviceTicketInput, bind_freshservice_ticket_input,
        persist_confirmed_binding,
    )
    from app.services.objective_capability_composer import load_objective
    from app.services.objective_execution_scope import objective_environment_id

    user, org, role = member
    if role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Organization administrator required")
    try:
        objective_id = str(UUID(objective_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Objective not found") from exc
    client = shared_service_client(settings, create_client)
    objective = load_objective(client, org, objective_id)
    environment_id = objective_environment_id(client, org, environment_name, objective) if objective else None
    if not environment_id:
        raise HTTPException(status_code=404, detail="Objective not found")
    fields = {"revisionId": body.revision_id, "playKey": body.play_key, "action": body.action,
              "connectorId": body.connector_id, "ticketId": body.ticket_id, "targetStatus": body.target_status}
    missing = [key for key, value in fields.items() if value is None or value == ""]
    response = {"objectiveId": objective_id, "status": "clarification_required", "dispatchable": False}
    if missing:
        return {**response, "missingInputs": missing}
    try:
        assert body.revision_id and body.play_key and body.connector_id
        assert body.ticket_id is not None and body.target_status is not None
        for value in (body.revision_id, body.connector_id):
            if str(UUID(value)) != value:
                raise ValueError
    except ValueError:
        return {**response, "reason": "Select valid revision and connector identifiers"}

    scope = BindingScope(org, environment_name, environment_id, user["user_id"],
                         objective_id, body.revision_id, body.play_key)
    selected = FreshserviceTicketInput(body.connector_id, body.ticket_id, body.target_status)
    binding = None
    if objective["plan"]["id"] == body.revision_id:
        try:
            binding = bind_freshservice_ticket_input(client, settings, scope=scope, selected=selected)
        except CapabilityBindingRequired as exc:
            return {**response, "reason": str(exc)}
    result = persist_confirmed_binding(client, scope=scope, selected=selected, binding=binding)
    if result is None:
        return {**response, "reason": "The selected plan or connector changed. Verify the inputs again."}
    return {**response, **result}


@router.get("/objectives/{objective_id}/progress")
def get_objective_progress(
    objective_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    environment_name: Annotated[str, Depends(get_environment_context)],
) -> dict[str, Any]:
    from app.services.objective_capability_composer import load_objective, objective_progress
    from app.services.objective_execution_scope import (
        active_environment_id, objective_environment_id, objective_linked_records, objective_verified_attribution,
    )

    client = shared_service_client(settings, create_client)
    org = _objective_org(org_id)
    goal = load_objective(client, org, objective_id)
    environment_id = objective_environment_id(client, org, environment_name, goal) if goal else None
    if not environment_id:
        raise HTTPException(status_code=404, detail="Objective not found")
    progress = objective_progress(client, org, objective_id, goal=goal)
    if progress is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found")
    try:
        linked = objective_linked_records(
            client, org_id=org, objective_id=objective_id, environment_name=environment_name,
        )
    except Exception:
        # An unavailable evidence reader must not make existing progress
        # unavailable or convert missing proof into a negative outcome.
        linked = {"status": "unavailable", "runs": [], "truncated": False}
    attribution = objective_verified_attribution(client, org_id=org, links=linked)
    if active_environment_id(client, org, environment_name) != environment_id:
        raise HTTPException(status_code=404, detail="Objective not found")
    return {**progress, **attribution, "linkedRecords": linked}


@router.post("/objectives/{objective_id}/replan")
def replan_objective_route(
    objective_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.services.objective_capability_composer import replan_objective

    client = shared_service_client(settings, create_client)
    result = replan_objective(
        client, _objective_org(org_id), objective_id, environment_name=environment_name, settings=settings, reason="requested", force=True, require_workspace_binding=True
    )
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found")
    return result


@router.post("/objectives/{objective_id}/execute")
async def execute_objective(
    objective_id: str,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    """Start every runnable plan step through the canonical Play runtime (approval gates apply)."""
    from app.routers.plays import RunPlayRequest, _run_play
    from app.services.objective_execution_scope import (
        ObjectiveClaimConflict, objective_claims, objective_environment_id,
    )
    from app.services.objective_capability_composer import execution_requests, load_objective, org_context

    user, org, role = member
    if role == "viewer":
        raise HTTPException(status_code=403, detail="Viewer cannot execute objectives")
    client = shared_service_client(settings, create_client)
    goal = load_objective(client, org, objective_id)
    if goal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found")
    environment_id = objective_environment_id(client, org, environment_name, goal)
    if not environment_id:
        raise HTTPException(status_code=409, detail="Objective has no binding to the selected active workspace")
    plan = goal.get("plan") or {}
    impact = plan.get("estimated_impact") or {}
    from app.services.core_trusted_play_delivery import eligible as fixture_execution_eligible

    prepared = impact.get("bindingDispatchable") is False
    if prepared and not fixture_execution_eligible(settings):
        return {"objectiveId": objective_id, "started": [], "steps": [{
            "state": "clarification_required", "reason": {
                "code": "binding_awaits_approval_integration",
                "message": "The confirmed inputs have not been attached to an executable approval snapshot.",
            },
        }]}
    steps = plan.get("proposed_steps") or []
    if prepared:
        binding = impact.get("capabilityInputBinding")
        bound_scope = binding.get("scope") if isinstance(binding, dict) else None
        play_key = bound_scope.get("play_key") if isinstance(bound_scope, dict) else None
        steps = [step for step in steps if isinstance(step, dict) and step.get("playKey") == play_key and play_key]
        if len(steps) != 1:
            raise HTTPException(status_code=409, detail="Prepared Objective Play binding is missing or ambiguous")
    installs = org_context(client, org, environment_name=environment_name)["playInstallations"]
    requests = execution_requests(steps, installs, objective_id)
    started = []
    runnable = [request for request in requests if request["state"] == "runnable"]
    if not runnable:
        return {"objectiveId": objective_id, "started": started, "steps": requests}
    try:
        claims = objective_claims(org_id=org, actor_id=user.get("user_id"), environment_id=environment_id,
                                  objective_id=objective_id, plan=plan, requests=runnable, key=idempotency_key)
    except ObjectiveClaimConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    for idx, (request, claim) in enumerate(zip(runnable, claims, strict=True)):
        try:
            result = await _run_play(
                request["playKey"],
                RunPlayRequest(
                    installationId=str(request["installationId"]),
                    objectiveId=objective_id,
                    capabilityVendors=request["capabilityVendors"],
                ),
                member=member,
                environment_name=environment_name,
                settings=settings,
                objective_claim=claim,
                **({"prepared_objective": True} if prepared else {}),
            )
            if result.get("objectiveReplay") is True:
                request.update(state="existing_execution", playRunId=result["playRunId"], runStatus=result["status"])
                for later in runnable[idx + 1:]:
                    later["state"] = "not_replayed"
                return {"objectiveId": objective_id, "started": started, "steps": requests}
            # A Play router response is not itself proof that a governed
            # workflow was dispatched. Require the canonical workflow run
            # receipt before recording objective activity or claiming a start.
            workflow_runs = result.get("workflowRuns") if isinstance(result, dict) else None
            has_run = (
                isinstance(workflow_runs, list)
                and any(
                    isinstance(item, dict) and str(item.get("runId") or "").strip()
                    for item in workflow_runs
                )
            )
            accepted_status = (
                isinstance(result, dict)
                and result.get("status") in {"running", "awaiting_approval"}
                and result.get("executionAuthority") == "canonical_workflow_runtime"
                and str(result.get("playRunId") or "").strip()
            )
            if not (has_run and accepted_status):
                request["state"] = "not_started"
                request["reason"] = "No verified canonical workflow run was started"
                for later in runnable[idx + 1:]:
                    later["state"] = "not_started"
                break
            request["state"] = "started"
            request["playRunId"] = result["playRunId"]
            request["runStatus"] = result["status"]
            started.append(request["playKey"])
        except ObjectiveClaimConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except HTTPException as exc:
            missing_inputs = (
                isinstance(exc.detail, dict) and exc.detail.get("code") == "objective_inputs_required"
            )
            request["state"] = "clarification_required" if missing_inputs else "not_started"
            request["reason"] = exc.detail
            for later in runnable[idx + 1:]:
                later["state"] = "not_started"
            break
    # Do not mark an objective active merely because execution was requested.
    # A fully blocked or rejected plan has not started any governed workflow.
    # Its objective status must not claim otherwise; return the actual reasons.
    if started:
        client.table("goals").update({"status": "active"}).eq("id", objective_id).eq("org_id", org).execute()
    return {"objectiveId": objective_id, "started": started, "steps": requests}


# --- Phase 5: one write path for goals (the web routes proxy here) ----------


def _goal_org(org_id: str | None) -> str:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    return org_id


@router.get("")
def list_goals_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.services.goal_records import list_goals

    return {"goals": list_goals(shared_service_client(settings, create_client), _goal_org(org_id))}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_goal_route(
    body: dict[str, Any],
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.services.goal_records import GoalValidationError, create_goal

    try:
        goal = create_goal(shared_service_client(settings, create_client), _goal_org(org_id), body)
    except GoalValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"goal": goal}


@router.get("/templates")
def list_goal_templates_route(
    _user: Annotated[dict, Depends(get_current_user)],
) -> dict[str, Any]:
    """Goal templates with their cadence (once, daily, weekly, monthly, ongoing)."""
    from app.services.goal_templates import list_goal_templates

    return {"templates": list_goal_templates()}


@router.get("/{goal_id}/linked-progress")
def goal_linked_progress_route(
    goal_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.services.goal_records import get_goal, goal_link_progress

    if getattr(settings, "goal_links_enabled", False) is not True:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    client = shared_service_client(settings, create_client)
    org = _goal_org(org_id)
    if get_goal(client, org, goal_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")
    return goal_link_progress(client, org, goal_id)


@router.get("/{goal_id}")
def get_goal_route(
    goal_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.services.goal_records import get_goal

    goal = get_goal(shared_service_client(settings, create_client), _goal_org(org_id), goal_id)
    if goal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")
    return {"goal": goal}


@router.patch("/{goal_id}")
def update_goal_route(
    goal_id: str,
    body: dict[str, Any],
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.services.goal_records import GoalValidationError, update_goal

    try:
        goal = update_goal(shared_service_client(settings, create_client), _goal_org(org_id), goal_id, body)
    except GoalValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if goal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")
    return {"goal": goal}
