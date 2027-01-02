from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request, status
from pydantic import AliasChoices, AwareDatetime, BaseModel, Field
from supabase import create_client
from app.core.db import shared_service_client

from app.auth.dependencies import get_current_user, get_environment_context, get_org_context, require_admin, require_org_member
from app.config import Settings, get_settings
from app.connectors.rate_limit import RateLimitError
from app.core.logging import get_logger
from app.core.off_loop import to_the_end, turn
from app.services.confidence_honesty import CONFIDENCE_SOURCE_HEURISTIC, label_confidence
from app.services.pending_goal_recommendation import goal_recommendation_reviewer
from app.services.goal_service import get_goal_service
from app.services.objective_capital_allocation import CapitalScenario

logger = get_logger(__name__)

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
    from app.routers.plays import RunPlayRequest, _run_play

    user, org_id, role = member
    if not body.confirm_submit_to_play:
        raise HTTPException(status_code=409, detail="Explicit Play handoff confirmation required")
    assessment = preview_cross_source_opportunities(
        CrossSourceOpportunityRequest(
            crm_run_id=body.crm_run_id, analytics_run_id=body.analytics_run_id,
        ),
        _user=user, org_id=org_id, environment_name=environment_name, settings=settings,
    )
    candidates = [
        item for item in assessment.get("opportunities", [])
        if item.get("id") == body.opportunity_id
    ]
    if len(candidates) != 1:
        raise HTTPException(status_code=404, detail="Opportunity not available")
    candidate = candidates[0]
    if candidate["status"] != "REVIEW_REQUIRED" or not (
        candidate.get("play_key") and candidate.get("installation_id") and candidate.get("workflow_id")
    ):
        raise HTTPException(status_code=409, detail="A tenant-installed, workflow-bound Play is required")
    # The fresh single-workflow candidate must remain unchanged at dispatch.
    # The internal entry point checks this binding and opens only canonical approval.
    result = await _run_play(
        candidate["play_key"],
        RunPlayRequest(
            installationId=candidate["installation_id"],
            opportunityId=body.opportunity_id,
            sourceRunIds={
                "crm": assessment["source_runs"]["crm"],
                "analytics": assessment["source_runs"]["analytics"],
            },
        ),
        member=(user, org_id, role),
        environment_name=environment_name,
        settings=settings,
        agent_job_id=body.agent_job_id,
        expected_workflow_id=candidate["workflow_id"],
    )
    return {
        "opportunityId": body.opportunity_id,
        "playKey": candidate["play_key"],
        "workflowId": candidate["workflow_id"],
        "canonicalPlayResult": result,
        "approvalGrantedByIntelligence": False,
        "businessOutcome": "NOT_MEASURED",
    }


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

    from app.capabilities.registry import connected_vendors

    goal_service = get_goal_service()
    generated = await goal_service.generate_workflow(
        goal=goal_text,
        available_connectors=connected_vendors(client, org_id, environment_name, settings),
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
        "availableConnectors": generated.available_connectors,
        "missingConnectors": generated.missing_connectors,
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
    target_currency: str | None = Field(default=None, alias="targetCurrency", pattern=r"^[A-Z]{3}$")
    period: str | None = Field(default=None, pattern="^(week|month|quarter|year)$")
    definition_confirmed: bool = Field(default=False, alias="definitionConfirmed")
    continuation: Literal["unattended"] | None = None

    model_config = {"populate_by_name": True}


def _objective_org(org_id: str | None) -> str:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    return org_id


def _objective_brief(body: ObjectiveRequest, client: Any, org_id: str, environment_name: str, settings: Settings,
                     *, requester_id: str | None = None, market_reader: Any = None, research_actor_id: str | None = None) -> dict[str, Any]:
    from app.services.objective_capability_composer import plan_objective
    from app.services.objective_qualification_scope import planning_read_context

    planning_context = None
    # An unattended run must obtain its workflow approval before it reads the
    # provider. Explicit research previews still use the disposable profile.
    if body.continuation is None:
        planning_context = planning_read_context(client, org_id, environment_name, settings, requester_id)
    else:
        # A research capability flag is not approval to read a provider.
        # The unattended route starts from the catalog and stored scope;
        # source research can only run in its approved workflow.
        research_actor_id = None

    brief = plan_objective(
        client,
        org_id,
        body.statement,
        metric_key=body.metric_key,
        target=body.target,
        **({"target_currency": body.target_currency} if body.target_currency else {}),
        **({"research_actor_id": research_actor_id} if research_actor_id else {}),
        period=body.period,
        environment_name=environment_name,
        settings=settings,
        planning_context=planning_context,
    )
    if body.definition_confirmed and isinstance(brief.get("contract"), dict):
        brief["contract"]["definitionConfirmed"] = True
    if market_reader is not None and planning_context is not None:
        from app.services.objective_execution_scope import active_environment_id
        from app.services.objective_public_research import observe_market_context

        if active_environment_id(client, org_id, environment_name) == planning_context.planning_environment_id:
            brief["marketResearch"] = observe_market_context(brief.get("contract") or {}, market_reader)
    return brief


@router.post("/objectives/plan")
def preview_objective_plan(
    body: ObjectiveRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    request: Request = None,
) -> dict[str, Any]:
    from app.services.objective_capability_composer import public_brief
    from app.services.objective_public_research import qualified_reader

    client = shared_service_client(settings, create_client)
    return public_brief(_objective_brief(
        body, client, _objective_org(org_id), environment_name, settings, requester_id=_user.get("user_id"),
        research_actor_id=_user.get("user_id") if getattr(settings, "objective_source_research_qualification_enabled", False) else None,
        market_reader=qualified_reader(request) if environment_name == "staging" and request is not None else None,
    ))


@router.post("/objectives")
def create_objective(
    body: ObjectiveRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    background: BackgroundTasks = None,
    reviewer: Annotated[Any, Depends(goal_recommendation_reviewer)] = None,
    request: Request = None,
) -> dict[str, Any]:
    from app.services.objective_capability_composer import save_objective
    from app.services.objective_execution_scope import active_environment_id

    from app.services.objective_public_research import qualified_reader

    org = _objective_org(org_id)
    client = shared_service_client(settings, create_client)
    environment_id = active_environment_id(client, org, environment_name)
    if not environment_id:
        raise HTTPException(status_code=409, detail="Objective workspace is unavailable")
    brief = _objective_brief(
        body, client, org, environment_name, settings, requester_id=_user.get("user_id"),
        research_actor_id=_user.get("user_id") if getattr(settings, "objective_source_research_qualification_enabled", False) else None,
        market_reader=qualified_reader(request) if environment_name == "staging" and request is not None else None,
    )
    if not brief.get("plan"):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=brief.get("summary") or "Objective needs a metric")
    baseline_environment = (brief["contract"].get("baseline") or {}).get("environmentId")
    if (active_environment_id(client, org, environment_name) != environment_id
            or (baseline_environment and baseline_environment != environment_id)):
        raise HTTPException(status_code=409, detail="Objective workspace changed during planning")
    brief["contract"]["environmentId"] = environment_id
    if brief["contract"].get("targetConfirmationRequired") is True:
        if body.continuation is not None:
            raise HTTPException(status_code=409, detail="Confirm the researched target before requesting continuation")
        return save_objective(client, org, brief, status="draft")
    if body.continuation is None:
        return save_objective(client, org, brief, status="active" if body.definition_confirmed else "draft")

    from postgrest.exceptions import APIError

    from app.services.objective_capability_composer import save_continuing_objective
    from app.services.objective_continuation import CONTINUATION_UNIQUE_INDEX, prepare_continuation_consent

    consent, blockers = prepare_continuation_consent(
        client, settings, org, environment_name, environment_id, str(_user.get("user_id") or ""),
        brief, opted_in=True, member_confirmed=body.definition_confirmed, statement=body.statement,
        period=body.period,
    )
    if consent is None:
        if "continuation_member_not_eligible" in blockers or "continuation_member_or_workspace_unavailable" in blockers:
            raise HTTPException(status_code=403, detail="Only an eligible workspace member can consent")
        raise HTTPException(status_code=409, detail={"code": "continuation_not_ready", "reasons": blockers})
    brief["contract"].update(definitionConfirmed=True, confirmedBy=consent["definitionConfirmedBy"])
    try:
        saved = save_continuing_objective(client, org, brief, consent)
    except APIError as exc:
        if exc.code == "23505" and CONTINUATION_UNIQUE_INDEX in str(exc.message or ""):
            raise HTTPException(status_code=409, detail={"code": "conflicting_active_objective"}) from exc
        if exc.code == "42501":
            raise HTTPException(status_code=403, detail="Objective continuation scope is no longer eligible") from exc
        raise
    from app.services.objective_continuation import consent_audit

    # The member consented; definitionConfirmedBy records whether Core or the member confirmed.
    consent_audit(client, org, consent["actorId"], saved["objectiveId"], consent)
    if background is not None and getattr(settings, "objective_initial_continuation_enabled", False):
        background.add_task(
            _start_initial_continuation, client, settings, org, environment_name,
            saved["objectiveId"], saved["revisionId"], consent["actorId"], reviewer,
        )
        saved["continuation"]["state"] = "continuing"
    return saved


async def _start_initial_continuation(
    client: Any, settings: Settings, org_id: str, environment_name: str, objective_id: str,
    revision_id: str, actor_id: str, reviewer: Any,
) -> None:
    """Attempt the saved revision once; normal replay fencing handles duplicate delivery."""
    from app.services.objective_continuation import current_execution_role
    from app.workflows.audit import write_audit_event

    verdict: dict[str, Any] = {"revisionId": revision_id}
    if not settings.objective_initial_continuation_enabled:
        verdict["outcome"] = "disabled"
    else:
        try:
            role = current_execution_role(client, org_id, actor_id)
            if role is None:
                verdict["outcome"] = "member_no_longer_eligible"
            else:
                result = await _execute_objective(
                    objective_id, ({"user_id": actor_id}, org_id, role), environment_name, settings,
                    None, reviewer, None, initial_continuation_revision=revision_id,
                )
                verdict["started"] = list(result.get("started") or [])
                verdict["outcome"] = "started" if verdict["started"] else "not_started"
                verdict["steps"] = [{k: s[k] for k in ("playKey", "state", "runStatus") if k in s}
                                    for s in result.get("steps") or []]
        except HTTPException as exc:
            verdict.update(outcome="refused", status=exc.status_code)
        except Exception:  # transport/provider details do not belong in the audit event
            verdict["outcome"] = "failed"
    write_audit_event(client, org_id, actor_id, "objective.continuation", "goal", objective_id, verdict)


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


class ResearchRefreshRequest(BaseModel):
    revision_id: str = Field(alias="revisionId", min_length=36, max_length=36)
    mode: Literal["manual", "enable_daily", "stop_daily"]
    confirmed: Literal[True]


@router.post("/objectives/{objective_id}/research/refresh")
def refresh_objective_research(
    objective_id: str,
    body: ResearchRefreshRequest,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from datetime import datetime, timezone
    from app.services.objective_research_confirmation import ResearchConfirmationBlocked
    from app.services.objective_research_evidence import qualification_enabled
    from app.services.objective_research_lifecycle import refresh_draft_research

    user, org, role = member
    if role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Organization administrator required")
    workspace = getattr(settings, "objective_source_research_environment_id", None)
    if not qualification_enabled(settings, org, workspace, environment_name):
        raise HTTPException(status_code=404, detail="Research qualification unavailable")
    try:
        return refresh_draft_research(shared_service_client(settings, create_client), settings,
            org=org, workspace=workspace, environment=environment_name, actor=user.get("user_id"),
            objective=objective_id, revision=body.revision_id, mode=body.mode, now=datetime.now(timezone.utc))
    except ResearchConfirmationBlocked as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


class ResearchTargetConfirmRequest(BaseModel):
    revision_id: str = Field(alias="revisionId", min_length=36, max_length=36)
    evidence_fingerprint: str = Field(alias="evidenceFingerprint", pattern=r"^[a-f0-9]{64}$")
    confirmed: Literal[True]
    definition_confirmed: Literal[True] = Field(alias="definitionConfirmed")


@router.post("/objectives/{objective_id}/research/confirm")
def confirm_objective_research_target(
    objective_id: str,
    body: ResearchTargetConfirmRequest,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from datetime import datetime, timezone
    from app.services.objective_research_confirmation import ResearchConfirmationBlocked, confirm_researched_target
    from app.services.objective_execution_scope import active_environment_id
    from app.services.objective_research_evidence import qualification_enabled

    user, org, role = member
    if role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Organization administrator required")
    workspace = settings.objective_source_research_environment_id
    if not qualification_enabled(settings, org, workspace, environment_name):
        raise HTTPException(status_code=404, detail="Research qualification unavailable")
    client = shared_service_client(settings, create_client)
    if active_environment_id(client, org, environment_name) != workspace:
        raise HTTPException(status_code=404, detail="Research qualification unavailable")
    try:
        return confirm_researched_target(client, settings, org=org, workspace=workspace,
            environment=environment_name, actor=user.get("user_id"), objective=objective_id,
            revision=body.revision_id, selection=body.evidence_fingerprint, now=datetime.now(timezone.utc))
    except ResearchConfirmationBlocked as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


class ResearchContinuationRequest(BaseModel):
    revision_id: str = Field(alias="revisionId", min_length=36, max_length=36)
    evidence_fingerprint: str = Field(alias="evidenceFingerprint", pattern=r"^[a-f0-9]{64}$")
    confirmed: Literal[True]
    continuation: Literal["unattended"]


@router.post("/objectives/{objective_id}/research/continuation")
def enable_research_objective_continuation(
    objective_id: str,
    body: ResearchContinuationRequest,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    background: BackgroundTasks,
    reviewer: Annotated[Any, Depends(goal_recommendation_reviewer)] = None,
) -> dict[str, Any]:
    """Explicit consent for the existing confirmed revision, never a write approval."""
    from datetime import datetime, timezone
    from app.services.objective_research_confirmation import ResearchConfirmationBlocked
    from app.services.objective_research_continuation import enable_confirmed_continuation
    from app.services.objective_research_evidence import qualification_enabled

    user, org, role = member
    if role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Organization administrator required")
    workspace = getattr(settings, "objective_source_research_environment_id", None)
    if not qualification_enabled(settings, org, workspace, environment_name):
        raise HTTPException(status_code=404, detail="Research qualification unavailable")
    client = shared_service_client(settings, create_client)
    try:
        result = enable_confirmed_continuation(client, settings, org=org, workspace=workspace,
            environment=environment_name, actor=user.get("user_id"), objective=objective_id,
            revision=body.revision_id, selection=body.evidence_fingerprint, now=datetime.now(timezone.utc))
    except ResearchConfirmationBlocked as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    # A retry may recover a lost initial response. Canonical objective claims
    # fence duplicate workflow starts, and dispatch rechecks the exact consent.
    if getattr(settings, "objective_initial_continuation_enabled", False):
        background.add_task(_start_initial_continuation, client, settings, org, environment_name,
                            objective_id, result["revisionId"], user["user_id"], reviewer)
    return result


class ObjectiveInputConfirmRequest(BaseModel):
    revision_id: str | None = Field(default=None, alias="revisionId", max_length=36)
    play_key: str | None = Field(default=None, alias="playKey", max_length=120)
    # Any catalog write; eligibility comes from its capability contract, not its name.
    action: str | None = Field(default=None, max_length=200, pattern=r"^[a-z0-9_]+\.[A-Za-z0-9_.]+$")
    connector_id: str | None = Field(default=None, alias="connectorId", max_length=36)
    # Version 2: the write's own arguments, validated against its catalog input schema.
    arguments: dict[str, Any] | None = None
    ticket_id: int | None = Field(default=None, alias="ticketId", strict=True, gt=0, le=2**63 - 1)
    target_status: int | None = Field(default=None, alias="targetStatus", strict=True)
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
    if isinstance((objective.get("success_metrics") or {}).get("promotion"), dict):
        raise HTTPException(status_code=409, detail="Promoted Objective input preparation is unavailable")
    from app.services.objective_research_confirmation import pending_research

    if pending_research(objective):
        raise HTTPException(status_code=409, detail="Confirm the researched target first")
    response = {"objectiveId": objective_id, "status": "clarification_required", "dispatchable": False}
    if body.arguments is not None:
        # Version 2 is chosen by the request's shape, never by the provider it names.
        if body.ticket_id is not None or body.target_status is not None:
            return {**response, "reason": "Send either the write's arguments or the ticket fields, not both"}
        return _confirm_governed_write(client, settings, body, response, scope_parts=(
            org, environment_name, environment_id, user["user_id"], objective_id), objective=objective)
    fields = {"revisionId": body.revision_id, "playKey": body.play_key, "action": body.action,
              "connectorId": body.connector_id, "ticketId": body.ticket_id, "targetStatus": body.target_status}
    missing = [key for key, value in fields.items() if value is None or value == ""]
    if missing:
        return {**response, "missingInputs": missing}
    if body.action != "freshservice.tickets.update_status":
        # The legacy ticket form is the typed version 1 binding; other writes send arguments.
        return {**response, "missingInputs": ["arguments"]}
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
        except RateLimitError as exc:
            raise _checked_too_often() from exc
    result = persist_confirmed_binding(client, scope=scope, selected=selected, binding=binding)
    if result is None:
        return {**response, "reason": "The selected plan or connector changed. Verify the inputs again."}
    return {**response, **result}


def _checked_too_often() -> HTTPException:
    """Core's own pace limit on reads of the connected system. Nothing was read or saved."""
    return HTTPException(status_code=429, headers={"Retry-After": "5"},
                         detail="Too many checks at once. Wait a few seconds, then try again")


def _confirm_governed_write(
    client: Any, settings: Any, body: ObjectiveInputConfirmRequest, response: dict[str, Any], *,
    scope_parts: tuple[str, str, str, str, str], objective: dict[str, Any],
) -> dict[str, Any]:
    """Version 2 confirmation: any governed write with a capability contract."""
    from uuid import UUID

    from app.services.objective_capability_binding import (
        BindingScope, CapabilityBindingRequired, GovernedWriteInput, bind_governed_write_input,
        persist_confirmed_governed_write,
    )

    fields = {"revisionId": body.revision_id, "playKey": body.play_key, "action": body.action,
              "connectorId": body.connector_id, "arguments": body.arguments}
    missing = [key for key, value in fields.items() if value is None or value == "" or value == {}]
    if missing:
        return {**response, "missingInputs": missing}
    try:
        assert body.revision_id and body.play_key and body.connector_id and body.action
        for value in (body.revision_id, body.connector_id):
            if str(UUID(value)) != value:
                raise ValueError
    except ValueError:
        return {**response, "reason": "Select valid revision and connector identifiers"}
    org, environment_name, environment_id, actor_id, objective_id = scope_parts
    scope = BindingScope(org, environment_name, environment_id, actor_id, objective_id, body.revision_id, body.play_key)
    selected = GovernedWriteInput(body.connector_id, body.action, dict(body.arguments or {}))
    binding = None
    if objective["plan"]["id"] == body.revision_id:
        try:
            binding = bind_governed_write_input(client, settings, scope=scope, selected=selected)
        except CapabilityBindingRequired as exc:
            return {**response, "reason": str(exc)}
        except RateLimitError as exc:
            raise _checked_too_often() from exc
    try:
        result = persist_confirmed_governed_write(client, scope=scope, selected=selected, binding=binding)
    except CapabilityBindingRequired as exc:
        return {**response, "reason": str(exc)}
    if result is None:
        return {**response, "reason": "The selected plan or connector changed. Verify the inputs again."}
    return {**response, **result}


@router.get("/objectives/portfolio")
def get_strategic_portfolio(
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    after: str | None = None,
) -> dict[str, Any]:
    """Read-only view of workspace-bound strategic objectives and coordination candidates."""
    from uuid import UUID
    from app.services.objective_strategic_portfolio import PortfolioUnavailable, strategic_portfolio

    try:
        cursor = str(UUID(after)) if after is not None else None
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="Invalid portfolio cursor") from None
    try:
        return strategic_portfolio(shared_service_client(settings, create_client), member[1],
                                   environment_name, after=cursor, limit=limit)
    except PortfolioUnavailable:
        raise HTTPException(status_code=409, detail="Objective workspace is unavailable") from None


@router.get("/objectives/portfolio/intelligence")
def get_strategic_intelligence(
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    after: str | None = None,
) -> dict[str, Any]:
    """Fresh, read-only strategic opportunity assessment on a bounded portfolio page."""
    from uuid import UUID
    from app.services.objective_strategic_intelligence import strategic_intelligence
    from app.services.objective_strategic_portfolio import PortfolioUnavailable

    try:
        cursor = str(UUID(after)) if after is not None else None
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="Invalid portfolio cursor") from None
    try:
        return strategic_intelligence(shared_service_client(settings, create_client), member[1],
                                      environment_name, after=cursor, limit=limit)
    except PortfolioUnavailable:
        raise HTTPException(status_code=409, detail="Objective workspace is unavailable") from None


@router.get("/objectives/portfolio/performance")
def get_strategic_performance(
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    range_key: Annotated[Literal["7d", "30d", "90d"], Query(alias="range")] = "30d",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    after: str | None = None,
) -> dict[str, Any]:
    from postgrest.exceptions import APIError
    from app.services.objective_performance_intelligence import PerformanceUnavailable, performance_intelligence
    from app.services.objective_strategic_portfolio import PortfolioUnavailable

    try:
        return performance_intelligence(shared_service_client(settings, create_client), member[1],
                                        environment_name, range_key=range_key, after=_review_uuid(after), limit=limit)
    except PortfolioUnavailable:
        raise HTTPException(status_code=409, detail="Objective workspace unavailable") from None
    except (PerformanceUnavailable, APIError, RuntimeError):
        raise HTTPException(status_code=503, detail="Complete performance evidence unavailable") from None


@router.get("/objectives/portfolio/economics")
def get_strategic_economics(
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    range_key: Annotated[Literal["7d", "30d", "90d"], Query(alias="range")] = "30d",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    after: str | None = None,
) -> dict[str, Any]:
    from postgrest.exceptions import APIError
    from app.services.objective_performance_intelligence import PerformanceUnavailable
    from app.services.objective_economic_intelligence import economic_intelligence
    from app.services.objective_strategic_portfolio import PortfolioUnavailable

    try:
        return economic_intelligence(shared_service_client(settings, create_client), member[1],
                                        environment_name, range_key=range_key, after=_review_uuid(after), limit=limit)
    except PortfolioUnavailable:
        raise HTTPException(status_code=409, detail="Objective workspace unavailable") from None
    except (PerformanceUnavailable, APIError, RuntimeError):
        raise HTTPException(status_code=503, detail="Complete economic evidence unavailable") from None


@router.post("/objectives/portfolio/capital-allocation/scenario")
def get_capital_allocation_scenario(
    body: CapitalScenario,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    after: str | None = None,
) -> dict[str, Any]:
    from postgrest.exceptions import APIError
    from app.services.objective_capital_allocation import capital_allocation
    from app.services.objective_performance_intelligence import PerformanceUnavailable
    from app.services.objective_strategic_portfolio import PortfolioUnavailable

    try:
        return capital_allocation(shared_service_client(settings, create_client), member[1], environment_name,
                                  scenario=body, after=_review_uuid(after), limit=limit)
    except PortfolioUnavailable:
        raise HTTPException(status_code=409, detail="Objective workspace unavailable") from None
    except (PerformanceUnavailable, APIError, RuntimeError):
        raise HTTPException(status_code=503, detail="Complete allocation evidence unavailable") from None


class StrategicOpportunityReviewRequest(BaseModel):
    opportunity_id: str = Field(alias="opportunityId", pattern=r"^strategy:[a-f0-9]{64}$")
    decision: Literal["prioritize_for_review", "defer", "dismiss"]
    performance_range: Literal["7d", "30d", "90d"] | None = Field(default=None, alias="performanceRange")
    economic_range: Literal["7d", "30d", "90d"] | None = Field(default=None, alias="economicRange")
    capital_scenario: CapitalScenario | None = Field(default=None, alias="capitalScenario")
    after: str | None = None
    limit: int = Field(default=20, ge=1, le=50)

    model_config = {"extra": "forbid"}


@router.post("/objectives/portfolio/reviews")
def create_strategic_opportunity_review(
    body: StrategicOpportunityReviewRequest,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.auth.platform_admin import is_org_admin_role
    from app.services.strategic_opportunity_lifecycle import record_review
    if not is_org_admin_role(member[2]):
        raise HTTPException(status_code=403, detail="Organization admin review required")
    return _strategic_review_call(record_review, shared_service_client(settings, create_client),
                                  member[1], environment_name, member[0].get("user_id"),
                                  body.opportunity_id, body.decision, after=_review_uuid(body.after), limit=body.limit,
                                  performance_range=body.performance_range, economic_range=body.economic_range,
                                  capital_scenario=body.capital_scenario.model_dump() if body.capital_scenario else None)


def _review_uuid(value: str | None) -> str | None:
    from uuid import UUID
    try:
        return str(UUID(value)) if value is not None else None
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="Invalid review identifier or cursor") from None


def _strategic_review_call(function: Any, *args: Any, **kwargs: Any) -> dict[str, Any]:
    from postgrest.exceptions import APIError
    from app.services.objective_strategic_portfolio import PortfolioUnavailable
    from app.services.strategic_opportunity_lifecycle import ReviewConflict, ReviewMissing
    from app.services.objective_performance_intelligence import PerformanceUnavailable
    try:
        return function(*args, **kwargs)
    except ReviewMissing:
        raise HTTPException(status_code=404, detail="Review not found") from None
    except (ReviewConflict, PortfolioUnavailable) as exc:
        raise HTTPException(status_code=409, detail=str(exc) or "Review workspace unavailable") from None
    except (APIError, PerformanceUnavailable, RuntimeError):
        # Migration is separately governed; never fall back to process-local reviews.
        raise HTTPException(status_code=503, detail="Strategic review storage unavailable") from None


@router.get("/objectives/portfolio/reviews")
def get_strategic_opportunity_reviews(
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    after: str | None = None,
) -> dict[str, Any]:
    from app.services.strategic_opportunity_lifecycle import list_reviews
    return _strategic_review_call(list_reviews, shared_service_client(settings, create_client),
                                  member[1], environment_name, after=_review_uuid(after), limit=limit)


@router.get("/objectives/portfolio/reviews/{review_id}")
def get_strategic_opportunity_review(
    review_id: str,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.services.strategic_opportunity_lifecycle import reconcile_review
    return _strategic_review_call(reconcile_review, shared_service_client(settings, create_client),
                                  member[1], environment_name, _review_uuid(review_id))


@router.get("/objectives/{objective_id}/progress")
def get_objective_progress(
    objective_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.core.asked_once import asked_once
    from app.services.objective_progress_read import (
        MEASUREMENT_UNAVAILABLE,
        ObjectiveReadRefused,
        read_objective_progress,
    )

    client = shared_service_client(settings, create_client)
    try:
        with asked_once():
            progress = read_objective_progress(client, _objective_org(org_id), environment_name, objective_id,
                                               viewer_id=_user.get("user_id"))
    except ObjectiveReadRefused as refused:
        if refused.code == MEASUREMENT_UNAVAILABLE:
            raise HTTPException(status_code=409, detail="Promoted Objective measurement is unavailable") from None
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found") from None
    if progress.get("researchLifecycle"):
        from app.services.objective_research_front_controls import front_research_control

        control = front_research_control(client, settings, org=_objective_org(org_id),
            environment=environment_name, actor=_user.get("user_id"), objective=objective_id,
            progress=progress)
        if control is not None:
            progress["researchControl"] = control
    return progress


class ObjectiveStrategyReview(BaseModel):
    revisionId: str = Field(max_length=36)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirmed: bool = Field(strict=True)


class ObjectiveReplanRequest(BaseModel):
    model_config = {"extra": "forbid"}
    review: ObjectiveStrategyReview | None = None


@router.post("/objectives/{objective_id}/replan")
def replan_objective_route(
    objective_id: str,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    body: ObjectiveReplanRequest | None = None,
) -> dict[str, Any]:
    from app.services.objective_capability_composer import replan_objective

    user, org_id, role = member
    # A new plan revision holds the action that is waiting on the old one.
    if role == "viewer":
        raise HTTPException(status_code=403, detail="Viewer cannot change an objective's plan")
    client = shared_service_client(settings, create_client)
    result = replan_objective(
        client, _objective_org(org_id), objective_id, environment_name=environment_name,
        settings=settings, reason="requested", force=True, review_actor=user.get("user_id"),
        review=body.review.model_dump() if body and body.review else None,
    )
    if result is None and body and body.review:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Strategy confirmation unavailable. Check the current plan again.")
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found")
    return result


class ObjectiveExecuteRequest(BaseModel):
    # The planner decision this execution acts on; a lowercase UUID under either spelling.
    decision_id: str | None = Field(
        default=None, max_length=36, validation_alias=AliasChoices("decisionId", "decision_id"),
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    )
    revision_id: str | None = Field(default=None, alias="revisionId", max_length=36)


@router.post("/objectives/{objective_id}/execute")
async def execute_objective(
    objective_id: str,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    reviewer: Annotated[Any, Depends(goal_recommendation_reviewer)] = None,
    body: ObjectiveExecuteRequest | None = None,
) -> dict[str, Any]:
    """Start every runnable plan step through the canonical Play runtime (approval gates apply)."""
    return await _execute_objective(
        objective_id, member, environment_name, settings, idempotency_key, reviewer, body,
    )


@to_the_end
async def _execute_objective(
    objective_id: str, member: tuple[dict, str, str], environment_name: str, settings: Settings,
    idempotency_key: str | None, reviewer: Any, body: ObjectiveExecuteRequest | None,
    *, initial_continuation_revision: str | None = None, ticket_trigger=None,
) -> dict[str, Any]:
    # One start at a time per Goal: a second tap must find the first one's run linked, not half made.
    async with turn(f"goal:{objective_id}"):
        return await _start_objective(
            objective_id, member, environment_name, settings, idempotency_key, reviewer, body,
            initial_continuation_revision=initial_continuation_revision, ticket_trigger=ticket_trigger)


async def _start_objective(
    objective_id: str, member: tuple[dict, str, str], environment_name: str, settings: Settings,
    idempotency_key: str | None, reviewer: Any, body: ObjectiveExecuteRequest | None,
    *, initial_continuation_revision: str | None = None, ticket_trigger=None,
) -> dict[str, Any]:
    from app.routers.plays import RunPlayRequest, _run_play
    from app.services.objective_execution_scope import (
        ObjectiveClaimConflict, objective_claims, objective_environment_id,
    )
    from app.services.objective_capability_composer import (
        execution_requests, load_objective, measurement_steps, org_context,
    )

    user, org, role = member
    if role == "viewer":
        raise HTTPException(status_code=403, detail="Viewer cannot execute objectives")
    client = shared_service_client(settings, create_client)
    goal = load_objective(client, org, objective_id)
    if goal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found")
    environment_id = objective_environment_id(client, org, environment_name, goal)
    if not environment_id:
        metrics = goal.get("success_metrics") or {}
        if (metrics.get("contract") or {}).get("environmentId") or metrics.get("promotion"):
            raise HTTPException(status_code=404, detail="Objective not found")
        raise HTTPException(status_code=409, detail="Objective has no binding to the selected active workspace")
    if isinstance((goal.get("success_metrics") or {}).get("promotion"), dict):
        raise HTTPException(status_code=409, detail="Promoted Objective execution is unavailable")
    plan = goal.get("plan") or {}
    from app.services.objective_research_confirmation import execution_blocker

    selected = body.revision_id if body else initial_continuation_revision
    blocker = execution_blocker(goal, selected)
    if blocker:
        raise HTTPException(status_code=409, detail=blocker)
    dispatch_contract = ((goal.get("success_metrics") or {}).get("contract") or {})
    if dispatch_contract.get("targetConfirmation") or (dispatch_contract.get("target") or {}).get("window"):
        from datetime import datetime, timezone
        from app.services.objective_research_lifecycle import new_dispatch_blocker
        from app.services.objective_capability_composer import objective_progress

        blocker = new_dispatch_blocker(goal, now=datetime.now(timezone.utc))
        if not blocker:
            progress = objective_progress(client, org, objective_id)
            blocker = new_dispatch_blocker(goal, now=datetime.now(timezone.utc), progress=progress)
        if blocker:
            raise HTTPException(status_code=409, detail=blocker)
    if initial_continuation_revision is not None:
        from app.services.objective_continuation import current_execution_role, read_continuation_consent

        consent = read_continuation_consent(goal, environment_id=environment_id)
        if consent is None or consent["actorId"] != user.get("user_id"):
            raise HTTPException(status_code=403, detail="Objective continuation consent is unavailable")
        current_role = current_execution_role(client, org, consent["actorId"])
        if current_role is None:
            raise HTTPException(status_code=403, detail="Objective continuation member is no longer eligible")
        if plan.get("id") != initial_continuation_revision:
            raise HTTPException(status_code=409, detail="Objective continuation revision changed")
        if dispatch_contract.get("targetConfirmation"):
            from app.services.objective_research_continuation import confirmed_continuation_binding, matches_bound_consent
            from app.services.objective_research_evidence import qualification_enabled

            selection = dispatch_contract["targetConfirmation"].get("evidenceFingerprint")
            if (current_role not in {"owner", "admin"}
                    or not qualification_enabled(settings, org, environment_id, environment_name)
                    or not confirmed_continuation_binding(goal, actor=consent["actorId"], workspace=environment_id,
                        revision=initial_continuation_revision, selection=selection)
                    or not matches_bound_consent((goal.get("success_metrics") or {}).get("continuation"),
                        actor=consent["actorId"], workspace=environment_id,
                        revision=initial_continuation_revision, selection=selection)):
                raise HTTPException(status_code=409, detail="Research continuation consent changed")
        member = (user, org, current_role)
    expected_revision = plan.get("id")
    expected_status = goal.get("status")
    if expected_status not in {"draft", "active"}:
        raise HTTPException(status_code=409, detail="Objective is not active or draft")
    prepared = (plan.get("estimated_impact") or {}).get("bindingDispatchable") is False
    if selected is not None and selected != expected_revision:
        raise HTTPException(status_code=409, detail="Prepared Objective revision changed" if prepared else "Objective revision changed")
    decision_id = body.decision_id if body else None
    if prepared and selected is None:
        if decision_id is not None:
            # A named decision must resolve before any answer, early ones included.
            from app.services.objective_decision_lineage import UNRESOLVED_DETAIL

            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=UNRESOLVED_DETAIL)
        return {"objectiveId": objective_id, "started": [], "steps": [{
            "state": "clarification_required",
            "reason": {
                "code": "binding_awaits_approval_integration",
                "message": "The confirmed inputs have not been attached to an executable approval snapshot.",
            },
        }]}
    steps = plan.get("proposed_steps") or []
    installs = org_context(client, org, environment_name=environment_name)["playInstallations"]
    requests = execution_requests(measurement_steps(steps, dispatch_contract), installs, objective_id)
    if initial_continuation_revision is not None:
        from app.services.objective_continuation import mark_member_input_steps

        # Reapply preflight's classification on the current binding. A sibling
        # that needs member-supplied input cannot hold up an independent Play.
        # Any other refusal still stops before the first dispatch.
        refusals = mark_member_input_steps(
            client, settings, org, environment_name, requests, {"playInstallations": installs},
        )
        if refusals:
            return {"objectiveId": objective_id, "started": [], "steps": requests,
                    "continuationRefusals": refusals}
    elif ticket_trigger is not None:
        # Only the exact pinned step may defer input validation to its Play.
        if prepared:
            raise HTTPException(409, "SLA Rescue cannot replace prepared inputs")
        ticket_trigger.check_plan([r for r in requests if r["state"] == "runnable"], environment_id, expected_revision)
    elif not prepared:
        # A step whose Play needs a caller-supplied record id is not started here (Objective
        # runs supply none); the steps that can start still run. A prepared revision supplies
        # its confirmed inputs through its binding, so it is left to the Play run's own check.
        from app.services.objective_continuation import mark_member_input_steps

        try:
            mark_member_input_steps(client, settings, org, environment_name, requests, {"playInstallations": installs})
        except Exception:  # unchanged on failure: the Play run's own preflight still decides
            logger.warning("objective_member_input_check_failed objective_id=%s", objective_id, exc_info=True)
    started = []
    runnable = [request for request in requests if request["state"] == "runnable"]
    if prepared and len(runnable) != 1:
        raise HTTPException(status_code=409, detail="Prepared Objective requires one runnable Play")
    from app.services.objective_decision_lineage import UNRESOLVED_DETAIL, plan_decision_resolves

    # Lineage feeds attribution: a named decision must be one runnable step's
    # own server-derived decision, or nothing is written.
    if decision_id is not None and not any(
            plan_decision_resolves(org_id=org, objective_id=objective_id, revision_id=str(plan.get("id") or ""),
                                   step_key=str(request["playKey"]), decision_id=decision_id)
            for request in runnable):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=UNRESOLVED_DETAIL)
    if not runnable:
        return {"objectiveId": objective_id, "started": started, "steps": requests}
    try:
        claims = objective_claims(org_id=org, actor_id=user.get("user_id"), environment_id=environment_id,
                                  objective_id=objective_id, plan=plan, requests=runnable, key=idempotency_key)
    except ObjectiveClaimConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    for idx, (request, claim) in enumerate(zip(runnable, claims, strict=True)):
        try:
            # A long-running sibling or preflight may have allowed a replan,
            # workspace replacement or pause. Never start another Play based
            # on the superseded strategic decision. Already accepted runs
            # keep their canonical workflow receipts and approval authority.
            current = load_objective(client, org, objective_id)
            if (not current or (current.get("plan") or {}).get("id") != expected_revision
                    or current.get("status") != expected_status
                    or objective_environment_id(client, org, environment_name, current) != environment_id):
                for later in runnable[idx:]:
                    later.update(state="not_started", reason="Objective revision or workspace changed; review the current plan")
                break
            if initial_continuation_revision is not None:
                current_consent = read_continuation_consent(current, environment_id=environment_id)
                role_now = current_execution_role(client, org, user.get("user_id"))
                if (current_consent != consent or role_now is None
                        or (current.get("success_metrics") or {}) != (goal.get("success_metrics") or {})):
                    for later in runnable[idx:]:
                        later.update(state="not_started", reason="Objective continuation consent or role changed")
                    break
                if dispatch_contract.get("targetConfirmation") and role_now not in {"owner", "admin"}:
                    for later in runnable[idx:]:
                        later.update(state="not_started", reason="Research continuation role changed")
                    break
                member = (user, org, role_now)
            result = await _run_play(
                request["playKey"],
                RunPlayRequest(
                    installationId=str(request["installationId"]),
                    objectiveId=objective_id,
                    capabilityVendors=request["capabilityVendors"],
                    # The revision the claims were built from; the Play run checks it against its claim.
                    planRevisionId=expected_revision,
                    # Only the step whose own decision was named carries it; every
                    # run records its derived decision regardless.
                    decisionId=decision_id if decision_id is not None and plan_decision_resolves(
                        org_id=org, objective_id=objective_id, revision_id=str(expected_revision or ""),
                        step_key=str(request["playKey"]), decision_id=decision_id) else None,
                ),
                member=member,
                environment_name=environment_name,
                settings=settings,
                objective_claim=claim,
                **({"prepared_revision": selected} if prepared else {}),
                **({"ticket_trigger": ticket_trigger} if ticket_trigger is not None else {}),
                **({"continuation": True} if initial_continuation_revision is not None else {}),
                reviewer=reviewer,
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
            if ticket_trigger is not None and exc.status_code == 503:
                from app.services.objective_ticket_trigger import TicketMeteringHold

                if isinstance(exc, TicketMeteringHold):
                    raise
                raise HTTPException(503, "SLA Rescue trigger temporarily unavailable") from exc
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
    if started and expected_status == "draft":
        client.table("goals").update({"status": "active"}).eq("id", objective_id).eq("org_id", org).eq("status", "draft").execute()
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


class GoalBriefing(BaseModel):
    briefing_id: UUID = Field(alias="briefingId")
    finding: str = Field(min_length=1, max_length=100)


@router.get("/{goal_id}/measured")
def goal_measured_route(
    goal_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """How a goal made from a business briefing is going, counted from the records it came from. ``measured`` is null for any other goal."""
    from app.services.briefing_goals import how_it_goes
    from app.services.goal_records import get_goal

    client, org = shared_service_client(settings, create_client), _goal_org(org_id)
    if get_goal(client, org, goal_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")
    return {"measured": how_it_goes(client, org, goal_id)}


@router.post("/{goal_id}/measured")
def tie_goal_to_briefing_route(
    goal_id: str,
    body: GoalBriefing,
    admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Counts a goal from the briefing it was made from, from now on. Done once; for those who may read the briefing, owners and admins."""
    from app.services.briefing_goals import CannotCount, how_it_goes, tie
    from app.services.goal_records import get_goal
    from app.workflows.audit import write_audit_event

    user, org = admin
    client, actor = shared_service_client(settings, create_client), str(user.get("user_id") or "")
    if get_goal(client, org, goal_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")
    try:
        new = tie(client, org, goal_id, str(body.briefing_id), body.finding, actor or None, datetime.now(timezone.utc))
    except CannotCount as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if new:
        write_audit_event(client, org, actor, "goal.briefing.linked", "goal", goal_id, metadata={"briefing_id": str(body.briefing_id), "finding": body.finding})
    return {"measured": how_it_goes(client, org, goal_id)}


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

