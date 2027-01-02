"""BE-11: Workflow dry-run and read APIs. Auth required; org from context only.
BE-20: Execute, approve, reject endpoints."""
import asyncio
import time
import hashlib
import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from typing import Annotated, Any, NamedTuple
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from app.core.safe_dict import safe_normalize_stored_dict
from app.core.safe_dict import safe_normalize_stored_dict
from app.auth.dependencies import (
    NOT_A_MEMBER_OF_ORG,
    get_current_user,
    get_environment_context,
    get_org_context,
    require_admin,
    require_capability,
)
from app.auth.org_role_permissions import capability_denied_detail, has_capability
from app.billing.service import (
    apply_usage_with_overage,
    build_ai_usage_metadata,
    get_current_period,
    get_default_usage_quantity,
    get_plan_for_org,
    require_feature,
    require_limit,
)
from app.middleware.entitlements import resolve_entitlements
from app.core.io_pool import run_io
from app.services.approval_expectation import environment_refusal
from app.services.approval_notices import no_longer_waiting
from app.services.run_stop_reason import stop_reasons
from app.services.connector_fixture_service import (
    ConnectorFixtureError,
    delete_connector_fixture,
    list_connector_fixtures,
    upsert_connector_fixture,
)
from app.services.workflow_failure_prediction_service import (
    FailurePredictionError,
    dismiss_failure_alert,
    list_failure_alerts,
    scan_org_failure_predictions,
    scan_workflow_failure_predictions,
)
from app.config import Settings, get_settings
from app.core.logging import get_logger, request_id_ctx
from app.core.off_loop import PerKey, off_loop, on_request_loop, to_the_end, turn
from app.workflows.constants import (
    ERROR_CODE_RAG_UNAVAILABLE,
    RUN_STATUS_AWAITING_APPROVAL,
    RUN_STATUS_PENDING_APPROVAL,
    RUN_STATUS_RUNNING,
    RUN_TYPE_EXECUTE,
    SCHEMA_VERSION,
)
from app.workflows.dry_run import execute_dry_run
from app.workflows.digital_twin import execute_digital_twin
from app.workflows.execute import execute_workflow_steps
from app.workers.workflow_dispatch import try_enqueue_workflow_run, try_enqueue_workflow_run_sync
from app.workers.workflow_queue import QueueAnswerUnknown
from app.policy.engine import (
    PolicyContext,
    can_activate_workflow_version,
    can_manage_workflow_versions,
    can_promote_workflow_version,
    evaluate_policy,
)
from app.workflows.policy import (
    PolicyResolutionError,
    active_run_conflict_detail,
    check_concurrency,
    get_user_role,
    resolve_policy,
    resolution_source,
    widen_to_member_role,
    validate_execute_steps,
)
from app.workflows.audit import write_audit_event
from app.workflows.constants import RESOURCE_TYPE_WORKFLOW_RUN
from app.workflows.repository import (
    create_execute_run,
    create_step,
    emit_execute_approved,
    emit_step_decision,
    emit_execute_approval_recorded,
    emit_execute_created,
    emit_execute_pending_approval,
    emit_execute_rejected,
    emit_execute_started,
    get_approval_counts,
    get_run_rejection,
    get_run_with_steps,
    get_supabase_client,
    get_workflow_def,
    get_active_workflow_version,
    get_next_workflow_version_number,
    get_workflow_version,
    get_workflow_node,
    get_workflow_edge,
    claim_run_rejection,
    insert_run_approval,
    list_workflow_nodes,
    list_workflow_edges,
    list_workflow_versions,
    list_workflow_schedules,
    create_workflow_node,
    create_workflow_edge,
    create_workflow_version,
    create_workflow_schedule,
    list_workflows,
    get_workflow_schedule,
    set_active_workflow_version,
    try_mark_run_running,
    update_workflow_schedule,
    update_workflow_node,
    delete_workflow_node,
    delete_workflow_edge,
    delete_workflow_schedule,
    patch_workflow_run,
)
from app.connectors.constants import normalize_environment_name
from app.connectors.repository import get_connector
from app.operators.repository import get_operator
from app.rag.ingest import get_source
from app.services.goal_service import GoalService, get_goal_service
from app.plays.workflow_bindings import stored_play_binding
from app.services.vertical_workflow_helper import enrich_vertical_workflow_parameters
from app.workflows.builder_sync import (
    definition_to_builder_nodes,
    prepare_builder_edge,
    resolve_builder_graph,
    restore_node_type,
    sync_builder_graph,
)
from app.workflows.schema_sync import (
    mirror_legacy_workflow_row_to_contract,
    sync_contract_workflow_to_legacy,
)
from app.workflows.cron import ONCE_SENTINEL, compute_next_run_at, parse_iso_datetime
from app.services.workflow_schedule_service import dispatch_org_workflow_schedules
from app.workflows.schema import (
    WorkflowValidationError,
    compute_run_hash,
    validate_definition,
    validate_parameters,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/api/workflows", tags=["workflows"])
approvals_router = APIRouter(prefix="/api/approvals", tags=["approvals"])
runs_router = APIRouter(prefix="/api/runs", tags=["runs"])


class DryRunRequest(BaseModel):
    workflow_id: UUID | None = Field(default=None, description="Use stored definition; omit for inline")
    definition: dict | None = Field(default=None, description="Inline definition when workflow_id omitted")
    parameters: dict | None = Field(default=None)


class ExecuteRequest(BaseModel):
    workflow_id: UUID = Field(..., description="Required workflow to execute")
    parameters: dict | None = Field(default=None)
    play_key: str | None = Field(default=None, alias="playKey")

    model_config = {"populate_by_name": True}


class ApproveRejectRequest(BaseModel):
    comment: str | None = Field(default=None)


class ResumeGraphRunRequest(BaseModel):
    decision: str = Field(..., description="approved or rejected")
    comment: str | None = Field(default=None)
    target_confirmation: dict[str, str] | None = Field(default=None, alias="targetConfirmation")


class ApprovalBatchItemDecision(BaseModel):
    item_key: str = Field(..., alias="itemKey")
    decision: str = Field(..., description="approved or rejected")
    comment: str | None = None
    route_to_node_id: str | None = Field(default=None, alias="routeToNodeId")

    model_config = {"populate_by_name": True}


class ApprovalBatchDecideRequest(BaseModel):
    decisions: list[ApprovalBatchItemDecision] = Field(default_factory=list)
    resume: bool = Field(default=True, description="Resume run after all items decided")
    target_confirmation: dict[str, str] | None = Field(default=None, alias="targetConfirmation")


class ScheduleCreateRequest(BaseModel):
    model_config = {"populate_by_name": True}

    cron_expression: str | None = Field(default=None, min_length=1)
    cronExpression: str | None = Field(default=None, alias="cronExpression")
    enabled: bool | None = None
    is_enabled: bool | None = None
    timezone: str | None = Field(default="UTC")
    schedule_type: str | None = Field(default=None, alias="scheduleType")
    run_at: str | None = Field(default=None, alias="runAt")
    name: str | None = None
    ends_at: str | None = Field(default=None, alias="endsAt")


class ScheduleUpdateRequest(BaseModel):
    model_config = {"populate_by_name": True}

    cron_expression: str | None = Field(default=None, min_length=1)
    cronExpression: str | None = Field(default=None, alias="cronExpression")
    enabled: bool | None = None
    is_enabled: bool | None = None
    timezone: str | None = None
    schedule_type: str | None = Field(default=None, alias="scheduleType")
    run_at: str | None = Field(default=None, alias="runAt")
    name: str | None = None
    ends_at: str | None = Field(default=None, alias="endsAt")


class WorkflowVersionItem(BaseModel):
    id: str
    version: int
    created_at: str
    created_by: str | None
    schema_version: str
    created_by_name: str | None = None
    active: bool = False


class WorkflowActiveVersion(BaseModel):
    id: str
    version: int
    created_at: str
    created_by: str | None
    schema_version: str
    definition: dict


class WorkflowCreateRequest(BaseModel):
    name: str = Field(..., min_length=1)
    description: str | None = None
    goal: str | None = None
    environment_id: str | None = Field(default=None, alias="environmentId")


class GoalWorkflowRequest(BaseModel):
    request_id: UUID | None = Field(default=None, alias="requestId")
    goal: str = Field(..., min_length=5)
    department: str | None = None
    connectors: list[str] | None = None
    success_metric: str | None = Field(default=None, alias="successMetric")
    approval_required: bool = Field(default=True, alias="approvalRequired")
    org_context: str | None = Field(default=None, alias="orgContext")
    goal_id: str | None = Field(default=None, alias="goalId")


class WorkflowUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    goal: str | None = None
    status: str | None = None
    version: str | None = None


class WorkflowStageUpdateRequest(BaseModel):
    stage: str = Field(..., pattern="^(build|review|activate|run)$")


class WorkflowAiStepRequest(BaseModel):
    step_id: str = Field(..., alias="stepId")


class WorkflowAiSuggestRequest(BaseModel):
    after_step_id: str | None = Field(default=None, alias="afterStepId")


class WorkflowAiChatRequest(BaseModel):
    message: str


class BuilderGraphNodeInput(BaseModel):
    id: str
    node_type: str = Field(..., alias="type")
    name: str
    description: str | None = None
    config: dict | None = None
    metadata: dict | None = None
    position: dict | None = None
    position_x: int | None = Field(default=None, alias="positionX")
    position_y: int | None = Field(default=None, alias="positionY")
    operator_id: UUID | None = Field(default=None, alias="operatorId")
    connector_id: UUID | None = Field(default=None, alias="connectorId")
    source_id: UUID | None = Field(default=None, alias="sourceId")

    model_config = {"populate_by_name": True}


class BuilderGraphEdgeInput(BaseModel):
    from_node_id: str = Field(..., alias="fromNodeId")
    to_node_id: str = Field(..., alias="toNodeId")
    edge_type: str | None = None
    condition: dict | None = None

    model_config = {"populate_by_name": True}


class BuilderSaveRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    nodes: list[BuilderGraphNodeInput]
    edges: list[BuilderGraphEdgeInput] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class WorkflowNodeCreateRequest(BaseModel):
    node_type: str | None = Field(
        default=None,
        pattern="^(agent|task|connector|tool|source|approval|council|decision)$",
    )
    type: str | None = Field(default=None, alias="type")
    title: str = Field(..., min_length=1)
    name: str | None = None
    instruction: str | None = None
    description: str | None = None
    config: dict | None = None
    system_icon: str | None = Field(default=None, alias="systemIcon")
    system_name: str | None = Field(default=None, alias="systemName")
    has_approval_gate: bool | None = Field(default=None, alias="hasApprovalGate")
    inputs: list[dict] | None = None
    outputs: list[dict] | None = None
    guardrails: list[dict] | None = None
    status: str | None = None
    operator_id: UUID | None = None
    connector_id: UUID | None = None
    source_id: UUID | None = None
    tool_type: str | None = None
    tool_config: dict | None = None
    position: dict | None = None
    position_x: float | None = Field(default=None, alias="positionX")
    position_y: float | None = Field(default=None, alias="positionY")
    order_index: int | None = Field(default=None, alias="orderIndex")
    metadata: dict | None = None


class WorkflowNodeUpdateRequest(BaseModel):
    node_type: str | None = Field(None, pattern="^(agent|task|connector|tool|source|approval)$")
    type: str | None = Field(default=None, alias="type")
    title: str | None = None
    name: str | None = None
    instruction: str | None = None
    description: str | None = None
    config: dict | None = None
    system_icon: str | None = Field(default=None, alias="systemIcon")
    system_name: str | None = Field(default=None, alias="systemName")
    has_approval_gate: bool | None = Field(default=None, alias="hasApprovalGate")
    inputs: list[dict] | None = None
    outputs: list[dict] | None = None
    guardrails: list[dict] | None = None
    status: str | None = None
    operator_id: UUID | None = None
    connector_id: UUID | None = None
    source_id: UUID | None = None
    tool_type: str | None = None
    tool_config: dict | None = None
    position: dict | None = None
    position_x: float | None = Field(default=None, alias="positionX")
    position_y: float | None = Field(default=None, alias="positionY")
    order_index: int | None = Field(default=None, alias="orderIndex")
    metadata: dict | None = None


class WorkflowEdgeCreateRequest(BaseModel):
    from_node_id: UUID
    to_node_id: UUID
    fromNodeId: UUID | None = Field(default=None, alias="fromNodeId")
    toNodeId: UUID | None = Field(default=None, alias="toNodeId")
    edge_type: str = Field(..., pattern="^(sequence|branch|condition)$")
    condition: dict | None = None


class WorkflowNodePositionUpdate(BaseModel):
    id: UUID
    position: dict | None = None
    position_x: float | None = None
    position_y: float | None = None


class WorkflowNodePositionsUpdateRequest(BaseModel):
    nodes: list[WorkflowNodePositionUpdate]


def _operator_allowed(operator: dict, environment: str) -> bool:
    allowed = operator.get("allowed_environments") or []
    if not allowed:
        return True
    return environment in allowed


def _node_out(node: dict) -> dict:
    position = node.get("position") if isinstance(node.get("position"), dict) else {}
    position_x = node.get("position_x")
    position_y = node.get("position_y")
    if position_x is None and isinstance(position, dict):
        position_x = position.get("x")
    if position_y is None and isinstance(position, dict):
        position_y = position.get("y")
    node_id = node.get("id")
    restored_type = restore_node_type(node)
    return {
        "id": str(node_id) if node_id is not None else "",
        "workflow_id": str(node.get("workflow_id") or ""),
        "node_type": restored_type,
        "type": restored_type,
        "title": node.get("title") or "",
        "name": node.get("name") or node.get("title") or "",
        "description": (
            node.get("description")
            or node.get("instruction")
            or ((node.get("metadata") or {}).get("task") if isinstance(node.get("metadata"), dict) else None)
            or ((node.get("config") or {}).get("task") if isinstance(node.get("config"), dict) else None)
            or ((node.get("config") or {}).get("instruction") if isinstance(node.get("config"), dict) else None)
        ),
        "instruction": node.get("instruction")
        or ((node.get("metadata") or {}).get("task") if isinstance(node.get("metadata"), dict) else None),
        "config": node.get("config") or {},
        "systemIcon": node.get("system_icon"),
        "systemName": node.get("system_name"),
        "hasApprovalGate": bool(node.get("has_approval_gate")),
        "inputs": node.get("inputs") or [],
        "outputs": node.get("outputs") or [],
        "guardrails": node.get("guardrails") or [],
        "status": node.get("status") or "needs_config",
        "operator_id": str(node["operator_id"]) if node.get("operator_id") else None,
        "connector_id": str(node["connector_id"]) if node.get("connector_id") else None,
        "source_id": str(node["source_id"]) if node.get("source_id") else None,
        "tool_type": node.get("tool_type"),
        "tool_config": node.get("tool_config"),
        "position": node.get("position"),
        "position_x": position_x,
        "position_y": position_y,
        "order_index": node.get("order_index") or 0,
        "metadata": node.get("metadata"),
        "environment": node.get("environment"),
        "created_at": node.get("created_at"),
        "updated_at": node.get("updated_at"),
    }


def _edge_out(edge: dict) -> dict:
    prepared = prepare_builder_edge(
        edge,
        str(edge.get("workflow_id") or ""),
        str(edge.get("environment") or "production"),
    )
    return {
        "id": prepared["id"],
        "workflow_id": prepared["workflow_id"],
        "from_node_id": prepared["from_node_id"],
        "to_node_id": prepared["to_node_id"],
        "fromNodeId": prepared["from_node_id"],
        "toNodeId": prepared["to_node_id"],
        "edge_type": prepared.get("edge_type") or "",
        "condition": prepared.get("condition"),
        "environment": prepared.get("environment"),
        "created_at": prepared.get("created_at"),
    }


# Runs start from requests, chat, schedules and webhooks, on any thread.
_charging, _setting_up = PerKey(), PerKey()


def _record_workflow_run_usage(client, org_id: str, environment_name: str, plan: dict, run_id: str) -> None:
    """One charge per run: the run's id is the key, as for ticket-started runs, so a repeat can't charge again."""
    period_start, period_end = get_current_period()
    with _charging(org_id):  # The extra-cost check reads the month's total, then adds to it.
        apply_usage_with_overage(
            client=client,
            org_id=org_id,
            environment=environment_name,
            metric_type="workflow_runs",
            quantity=get_default_usage_quantity("workflow_runs"),
            plan=plan,
            period_start=period_start,
            period_end=period_end,
            metadata={"source": "workflow_run", "source_id": run_id},
        )


def _generate_goal(name: str, description: str | None = None) -> str:
    base = (name or "").strip().replace("_", " ").replace("-", " ")
    if not base:
        return "Automate workflow execution"
    lower = base.lower()
    if "salesforce" in lower and "sync" in lower:
        return "Sync customer data from Salesforce to internal systems"
    if "sync" in lower:
        target = base.lower().replace("sync", "").strip()
        target = target or "data"
        return f"Sync {target} data across systems".title()
    return f"Automate {base}"


class PromoteVersionRequest(BaseModel):
    to_environment: str = Field(..., min_length=1)


class StepOut(BaseModel):
    id: str
    step_id: str
    step_index: int
    step_name: str
    step_type: str
    status: str
    input_snapshot: dict | None
    output_snapshot: dict | None
    error_code: str | None
    error_message: str | None
    is_retryable: bool
    started_at: str | None
    completed_at: str | None


class DryRunResponse(BaseModel):
    run_id: str
    status: str
    plan: list[dict]
    steps: list[StepOut]
    errors: list[str] = []


class DigitalTwinResponse(DryRunResponse):
    simulation_mode: str = Field(default="digital_twin", alias="simulationMode")
    fixture_hits: int = Field(default=0, alias="fixtureHits")
    llm_predictions: int = Field(default=0, alias="llmPredictions")
    rag_reads: int = Field(default=0, alias="ragReads")

    model_config = {"populate_by_name": True}


class ConnectorFixtureRequest(BaseModel):
    connector_type: str = Field(..., alias="connectorType")
    action: str
    response: dict
    label: str | None = None
    request_fingerprint: dict | None = Field(default=None, alias="requestFingerprint")
    source_run_id: str | None = Field(default=None, alias="sourceRunId")

    model_config = {"populate_by_name": True}


class WorkflowVersionListResponse(BaseModel):
    versions: list[WorkflowVersionItem]


def _step_to_out(s: dict) -> StepOut:
    return StepOut(
        id=str(s["id"]),
        step_id=s.get("step_id", ""),
        step_index=s.get("step_index", 0),
        step_name=s.get("step_name", ""),
        step_type=s.get("step_type", ""),
        status=s.get("status", ""),
        input_snapshot=s.get("input_snapshot"),
        output_snapshot=s.get("output_snapshot"),
        error_code=s.get("error_code"),
        error_message=s.get("error_message"),
        is_retryable=s.get("is_retryable") is True,
        started_at=s.get("started_at"),
        completed_at=s.get("completed_at"),
    )


def _workflow_names_for_ids(client, org_id: str, workflow_ids: list[str]) -> dict[str, str]:
    """Resolve workflow display names from contract `workflows`, then legacy `workflow_defs`."""
    if not workflow_ids:
        return {}
    names: dict[str, str] = {}
    primary = (
        client.table("workflows")
        .select("id, name")
        .eq("org_id", org_id)
        .in_("id", workflow_ids)
        .execute()
    )
    for row in primary.data or []:
        names[str(row["id"])] = row.get("name") or ""
    missing = [wid for wid in workflow_ids if not names.get(wid)]
    if missing:
        legacy = (
            client.table("workflow_defs")
            .select("id, name")
            .eq("org_id", org_id)
            .in_("id", missing)
            .execute()
        )
        for row in legacy.data or []:
            names[str(row["id"])] = row.get("name") or ""
    return names


def _workflow_label(client, org_id: str, workflow_id: str, name: str | None) -> str:
    """The workflow's name for a message a person reads. Never its id, and never the reason a message fails."""
    if name and str(name).strip():
        return str(name).strip()
    try:
        return _workflow_names_for_ids(client, org_id, [str(workflow_id)]).get(str(workflow_id)) or "A workflow run"
    except Exception as exc:  # noqa: BLE001
        logger.warning("workflow name lookup failed error=%s", type(exc).__name__)
        return "A workflow run"


def _run_step_out(s: dict, interrupted: dict[str, str] | None = None) -> dict:
    from app.workflows.step_attempts import attempt_fields

    return {
        "id": str(s["id"]),
        "nodeId": str(s.get("node_id")) if s.get("node_id") else None,
        "name": s.get("name") or s.get("step_name") or "",
        "stepType": s.get("step_type") or "",
        "status": s.get("status") or "pending",
        "startedAt": s.get("started_at"),
        "completedAt": s.get("completed_at"),
        "logs": s.get("logs"),
        "errorMessage": s.get("error_message"),
        "orderIndex": s.get("order_index") or s.get("step_index") or 0,
        "inputSnapshot": s.get("input_snapshot"),
        "outputSnapshot": s.get("output_snapshot"),
        "isRetryable": bool(s.get("is_retryable")),
        "errorCode": s.get("error_code"),
        # Additive, read-only: an earlier attempt a later one replaced (status stays as stored).
        **attempt_fields(s.get("id"), interrupted or {}),
    }


def _refuse_if_not_member(exc: Exception) -> None:
    """A user who is no longer a member of the org (e.g. revoked after their page loaded) is
    refused with 403 before any side effect, not a 500 role failure (Front interface request 4)."""
    from app.workflows.policy import MembershipNotFound, not_a_member_detail

    if isinstance(exc, MembershipNotFound):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=not_a_member_detail()) from exc


async def _require_admin_member(
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> tuple[dict, str]:
    """``require_admin``, with a revoked member refused in the shared ``not_a_member`` shape (Nexus M-1)."""
    from app.workflows.policy import not_a_member_detail

    try:
        return await require_admin(current_user, org_id, settings)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_403_FORBIDDEN and exc.detail == NOT_A_MEMBER_OF_ORG:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=not_a_member_detail()) from exc
        raise


@router.get("/{workflow_id}/nodes")
def list_workflow_nodes_route(
    workflow_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    plan = get_plan_for_org(client, org_id)
    wf = get_workflow_def(client, org_id, str(workflow_id))
    if not wf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    nodes = list_workflow_nodes(client, org_id, str(workflow_id), environment_name)
    return {"nodes": [_node_out(node) for node in nodes]}


@router.get("/{workflow_id}/builder")
def get_workflow_builder(
    workflow_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Return full orchestration graph for the visual builder."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    wf = get_workflow_def(client, org_id, str(workflow_id))
    if not wf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    nodes, edges = resolve_builder_graph(
        client,
        org_id=org_id,
        workflow_id=str(workflow_id),
        environment_name=environment_name,
        wf=wf,
    )
    return {
        "workflow_id": str(workflow_id),
        "name": wf.get("name"),
        "description": wf.get("description"),
        "status": wf.get("status"),
        "nodes": [_node_out(n) for n in nodes],
        "edges": [_edge_out(e) for e in edges],
    }


@router.put("/{workflow_id}/builder")
def save_workflow_builder(
    workflow_id: UUID,
    body: BuilderSaveRequest,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Persist builder canvas (nodes, edges) and compile an executable definition (STA-19)."""
    user, org_id = _admin
    client = get_supabase_client(settings)
    wf = get_workflow_def(client, org_id, str(workflow_id))
    if not wf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")

    if body.name or body.description:
        update_payload: dict[str, Any] = {}
        if body.name:
            update_payload["name"] = body.name
        if body.description is not None:
            update_payload["description"] = body.description
        client.table("workflow_defs").update(update_payload).eq("id", str(workflow_id)).eq("org_id", org_id).execute()

    published: dict[str, Any] = {}
    try:
        # Prefer snake_case field names for sync_builder_graph. by_alias=True
        # previously emitted fromNodeId/toNodeId which sync ignored, wiping edges.
        nodes_payload = [n.model_dump(by_alias=False) for n in body.nodes]
        edges_payload = [e.model_dump(by_alias=False) for e in body.edges]
        # Keep canvas type alias available — node_type field is aliased as "type".
        for node, original in zip(nodes_payload, body.nodes, strict=True):
            if "type" not in node and original.node_type:
                node["type"] = original.node_type
        # A Play-bound workflow may bind exactly its installed Play's runtime
        # inputs, read from stored state only; any other workflow declares none.
        from app.workflows.play_declared_inputs import bound_play_runtime_inputs

        stored_nodes, stored_edges, definition = sync_builder_graph(
            client,
            org_id=org_id,
            workflow_id=str(workflow_id),
            environment_name=environment_name,
            nodes=nodes_payload,
            edges=edges_payload,
            created_by=user.get("user_id"),
            published=published,
            declared_parameters=bound_play_runtime_inputs(client, org_id, str(workflow_id)),
        )
    except WorkflowValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": exc.message,
                "errors": list(exc.errors or []),
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    write_audit_event(
        client,
        org_id=org_id,
        actor_id=user.get("user_id"),
        action="workflow.builder.saved",
        resource_type="workflow",
        resource_id=str(workflow_id),
        metadata={"node_count": len(stored_nodes), "edge_count": len(stored_edges), "environment": environment_name, **published},
    )
    return {
        "workflow_id": str(workflow_id),
        "nodes": [_node_out(n) for n in stored_nodes],
        "edges": [_edge_out(e) for e in stored_edges],
        "definition": definition,
        "step_count": len(definition.get("steps") or []),
    }


@router.post("/{workflow_id}/nodes", status_code=status.HTTP_201_CREATED)
def create_workflow_node_route(
    workflow_id: UUID,
    body: WorkflowNodeCreateRequest,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    client = get_supabase_client(settings)
    wf = get_workflow_def(client, org_id, str(workflow_id))
    if not wf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    if body.operator_id is not None:
        operator = get_operator(client, org_id, str(body.operator_id))
        if not operator:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Operator not found")
        if not _operator_allowed(operator, environment_name):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Operator not available in environment")
    if body.connector_id is not None:
        connector = get_connector(client, org_id, str(body.connector_id), environment_name=environment_name)
        if not connector:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integration not found")
    if body.source_id is not None:
        source = get_source(client, org_id, str(body.source_id), environment_name=environment_name)
        if not source:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    payload = body.dict(by_alias=True)
    if payload.get("type") and not payload.get("node_type"):
        payload["node_type"] = payload.get("type")
    if payload.get("systemIcon") and not payload.get("system_icon"):
        payload["system_icon"] = payload.get("systemIcon")
    if payload.get("systemName") and not payload.get("system_name"):
        payload["system_name"] = payload.get("systemName")
    if payload.get("hasApprovalGate") is not None and "has_approval_gate" not in payload:
        payload["has_approval_gate"] = payload.get("hasApprovalGate")
    if not payload.get("node_type"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="node_type required")
    if payload.get("name") and not payload.get("title"):
        payload["title"] = payload["name"]
    if payload.get("description") and not payload.get("instruction"):
        payload["instruction"] = payload["description"]
    if payload.get("inputs") is None and isinstance(payload.get("config"), dict):
        payload["inputs"] = payload["config"].get("inputs")
    if payload.get("outputs") is None and isinstance(payload.get("config"), dict):
        payload["outputs"] = payload["config"].get("outputs")
    if payload.get("guardrails") is None and isinstance(payload.get("config"), dict):
        payload["guardrails"] = payload["config"].get("guardrails")
    if payload.get("position") is None and (payload.get("position_x") is not None or payload.get("position_y") is not None):
        payload["position"] = {
            "x": payload.get("position_x") or 0,
            "y": payload.get("position_y") or 0,
        }
    if payload.get("operator_id") is not None:
        payload["operator_id"] = str(payload["operator_id"])
    if payload.get("connector_id") is not None:
        payload["connector_id"] = str(payload["connector_id"])
    if payload.get("source_id") is not None:
        payload["source_id"] = str(payload["source_id"])
    created = create_workflow_node(
        client,
        org_id=org_id,
        workflow_id=str(workflow_id),
        environment_name=environment_name,
        payload=payload,
        created_by=_user.get("user_id"),
    )
    return _node_out(created)


@router.patch("/{workflow_id}/nodes")
def update_workflow_node_positions(
    workflow_id: UUID,
    body: WorkflowNodePositionsUpdateRequest,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Bulk update node positions for drag interactions."""
    _user, org_id = _admin
    client = get_supabase_client(settings)
    wf = get_workflow_def(client, org_id, str(workflow_id))
    if not wf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    updated_nodes: list[dict] = []
    for node_update in body.nodes:
        node = get_workflow_node(client, org_id, str(node_update.id), environment_name)
        if not node:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node not found")
        if str(node.get("workflow_id")) != str(workflow_id):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Node does not belong to workflow")
        position = node_update.position
        if position is None and (node_update.position_x is not None or node_update.position_y is not None):
            position = {
                "x": node_update.position_x or 0,
                "y": node_update.position_y or 0,
            }
        if position is None:
            continue
        updated = update_workflow_node(
            client,
            org_id=org_id,
            node_id=str(node_update.id),
            environment_name=environment_name,
            payload={
                "position": position,
                "position_x": position.get("x") if isinstance(position, dict) else None,
                "position_y": position.get("y") if isinstance(position, dict) else None,
            },
            updated_by=_user.get("user_id"),
        )
        if updated:
            updated_nodes.append(_node_out(updated))
    return {"nodes": updated_nodes}


@router.patch("/nodes/{node_id}")
def update_workflow_node_route(
    node_id: UUID,
    body: WorkflowNodeUpdateRequest,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    client = get_supabase_client(settings)
    node = get_workflow_node(client, org_id, str(node_id), environment_name)
    if not node:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node not found")
    payload = body.dict(exclude_unset=True, by_alias=True)
    if payload.get("type") and "node_type" not in payload:
        payload["node_type"] = payload.get("type")
    if payload.get("systemIcon") and "system_icon" not in payload:
        payload["system_icon"] = payload.get("systemIcon")
    if payload.get("systemName") and "system_name" not in payload:
        payload["system_name"] = payload.get("systemName")
    if payload.get("hasApprovalGate") is not None and "has_approval_gate" not in payload:
        payload["has_approval_gate"] = payload.get("hasApprovalGate")
    if "name" in payload and payload.get("name") and "title" not in payload:
        payload["title"] = payload.get("name")
    if "description" in payload and payload.get("description") and "instruction" not in payload:
        payload["instruction"] = payload.get("description")
    if "inputs" not in payload and isinstance(payload.get("config"), dict):
        payload["inputs"] = payload["config"].get("inputs")
    if "outputs" not in payload and isinstance(payload.get("config"), dict):
        payload["outputs"] = payload["config"].get("outputs")
    if "guardrails" not in payload and isinstance(payload.get("config"), dict):
        payload["guardrails"] = payload["config"].get("guardrails")
    if payload.get("position") is None and (payload.get("position_x") is not None or payload.get("position_y") is not None):
        payload["position"] = {
            "x": payload.get("position_x") or 0,
            "y": payload.get("position_y") or 0,
        }
    if "operator_id" in payload and payload["operator_id"] is not None:
        operator = get_operator(client, org_id, str(payload["operator_id"]))
        if not operator:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Operator not found")
        if not _operator_allowed(operator, environment_name):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Operator not available in environment")
        payload["operator_id"] = str(payload["operator_id"])
    if "connector_id" in payload and payload["connector_id"] is not None:
        connector = get_connector(client, org_id, str(payload["connector_id"]), environment_name=environment_name)
        if not connector:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integration not found")
        payload["connector_id"] = str(payload["connector_id"])
    if "source_id" in payload and payload["source_id"] is not None:
        source = get_source(client, org_id, str(payload["source_id"]), environment_name=environment_name)
        if not source:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
        payload["source_id"] = str(payload["source_id"])
    updated = update_workflow_node(
        client,
        org_id=org_id,
        node_id=str(node_id),
        environment_name=environment_name,
        payload=payload,
        updated_by=_user.get("user_id"),
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node not found")
    return _node_out(updated)


@router.delete("/nodes/{node_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow_node_route(
    node_id: UUID,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    _user, org_id = _admin
    client = get_supabase_client(settings)
    node = get_workflow_node(client, org_id, str(node_id), environment_name)
    if not node:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node not found")
    removed = delete_workflow_node(client, org_id, str(node_id), environment_name)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node not found")
    return None


@router.delete("/{workflow_id}/nodes/{node_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow_node_alias(
    workflow_id: UUID,
    node_id: UUID,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    node = get_workflow_node(get_supabase_client(settings), _admin[1], str(node_id), environment_name)
    if node and str(node.get("workflow_id")) != str(workflow_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Node does not belong to workflow")
    return await delete_workflow_node_route(node_id, _admin, environment_name, settings)


@router.get("/{workflow_id}/edges")
def list_workflow_edges_route(
    workflow_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    wf = get_workflow_def(client, org_id, str(workflow_id))
    if not wf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    edges = list_workflow_edges(client, org_id, str(workflow_id), environment_name)
    return {"edges": [_edge_out(edge) for edge in edges]}


@router.post("/{workflow_id}/edges", status_code=status.HTTP_201_CREATED)
async def create_workflow_edge_route(
    workflow_id: UUID,
    body: WorkflowEdgeCreateRequest,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    client = get_supabase_client(settings)
    wf = get_workflow_def(client, org_id, str(workflow_id))
    if not wf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    from_id = body.fromNodeId or body.from_node_id
    to_id = body.toNodeId or body.to_node_id
    from_node = get_workflow_node(client, org_id, str(from_id), environment_name)
    to_node = get_workflow_node(client, org_id, str(to_id), environment_name)
    if not from_node or not to_node:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node not found")
    if str(from_node.get("workflow_id")) != str(workflow_id) or str(to_node.get("workflow_id")) != str(workflow_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Nodes must belong to workflow")
    payload = body.dict(by_alias=True)
    payload["from_node_id"] = str(from_id)
    payload["to_node_id"] = str(to_id)
    created = create_workflow_edge(
        client,
        org_id=org_id,
        workflow_id=str(workflow_id),
        environment_name=environment_name,
        payload=payload,
        created_by=_user.get("user_id"),
    )
    return _edge_out(created)


@router.delete("/edges/{edge_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow_edge_route(
    edge_id: UUID,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    _user, org_id = _admin
    client = get_supabase_client(settings)
    edge = get_workflow_edge(client, org_id, str(edge_id), environment_name)
    if not edge:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Edge not found")
    removed = delete_workflow_edge(client, org_id, str(edge_id), environment_name)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Edge not found")
    return None


@router.post("/{workflow_id}/connections", status_code=status.HTTP_201_CREATED)
async def create_workflow_connection_route(
    workflow_id: UUID,
    body: WorkflowEdgeCreateRequest,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Alias for edge creation to match builder API."""
    return await create_workflow_edge_route(workflow_id, body, _admin, environment_name, settings)


@router.delete("/{workflow_id}/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow_connection_route(
    workflow_id: UUID,
    connection_id: UUID,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Alias for edge deletion to match builder API."""
    edge = get_workflow_edge(get_supabase_client(settings), _admin[1], str(connection_id), environment_name)
    if edge and str(edge.get("workflow_id")) != str(workflow_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Connection does not belong to workflow")
    return await delete_workflow_edge_route(connection_id, _admin, environment_name, settings)


@router.post("/dry-run", response_model=DryRunResponse)
def dry_run(
    body: DryRunRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DryRunResponse:
    """Validate and dry-run a workflow. Org from auth; no external side effects."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    if settings.disable_execute:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Execute is disabled")
    if settings.disable_execute:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Execute is disabled")
    start = time.perf_counter()
    definition: dict | None = body.definition
    workflow_id: str | None = str(body.workflow_id) if body.workflow_id else None
    if workflow_id:
        client = get_supabase_client(settings)
        wf = get_workflow_def(client, org_id, workflow_id)
        if not wf:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Workflow not found",
            )
        active = get_active_workflow_version(client, org_id, workflow_id, environment_name)
        if not active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No active workflow version. Create and activate a version first.",
            )
        definition = active.get("definition")
        if not definition:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Active workflow definition missing",
            )
        workflow_version_id = str(active["id"])
    else:
        workflow_version_id = None
    if not definition:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide workflow_id or definition",
        )
    try:
        run_id, run_status, step_rows, plan, errors = execute_dry_run(
            settings=settings,
            org_id=org_id,
            user_id=current_user["user_id"],
            definition=definition,
            parameters=body.parameters,
            workflow_id=workflow_id,
            environment_name=environment_name,
            workflow_version_id=workflow_version_id,
        )
    except WorkflowValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=e.message,
        ) from e
    latency_ms = int((time.perf_counter() - start) * 1000)
    steps_out = [_step_to_out(s) for s in step_rows]
    rag_failed = any(
        s.get("error_code") == ERROR_CODE_RAG_UNAVAILABLE
        for s in step_rows
    )
    if rag_failed:
        logger.info(
            "workflow_dry_run request_id=%s org_id=%s run_id=%s latency_ms=%s step_count=%s status=%s",
            request_id_ctx.get(),
            org_id,
            run_id,
            latency_ms,
            len(step_rows),
            run_status,
            extra={
                "request_id": request_id_ctx.get(),
                "org_id": org_id,
                "run_id": run_id,
                "latency_ms": latency_ms,
                "step_count": len(step_rows),
                "status": run_status,
            },
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Retrieval temporarily unavailable",
        )
    logger.info(
        "workflow_dry_run request_id=%s org_id=%s run_id=%s latency_ms=%s step_count=%s status=%s",
        request_id_ctx.get(),
        org_id,
        run_id,
        latency_ms,
        len(step_rows),
        run_status,
        extra={
            "request_id": request_id_ctx.get(),
            "org_id": org_id,
            "run_id": run_id,
            "latency_ms": latency_ms,
            "step_count": len(step_rows),
            "status": run_status,
        },
    )
    return DryRunResponse(
        run_id=run_id,
        status=run_status,
        plan=plan,
        steps=steps_out,
        errors=errors,
    )


def _resolve_workflow_definition_for_simulation(
    body: DryRunRequest,
    org_id: str,
    environment_name: str,
    settings: Settings,
) -> tuple[dict, str | None, str | None]:
    definition: dict | None = body.definition
    workflow_id: str | None = str(body.workflow_id) if body.workflow_id else None
    workflow_version_id: str | None = None
    if workflow_id:
        client = get_supabase_client(settings)
        wf = get_workflow_def(client, org_id, workflow_id)
        if not wf:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
        active = get_active_workflow_version(client, org_id, workflow_id, environment_name)
        if not active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No active workflow version. Create and activate a version first.",
            )
        definition = active.get("definition")
        if not definition:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Active workflow definition missing")
        workflow_version_id = str(active["id"])
    if not definition:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Provide workflow_id or definition")
    return definition, workflow_id, workflow_version_id


@router.post("/digital-twin", response_model=DigitalTwinResponse)
async def digital_twin(
    body: DryRunRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DigitalTwinResponse:
    """Simulate workflow with connector fixtures + LLM predictions; no live side effects."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    if settings.disable_execute:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Execute is disabled")
    start = time.perf_counter()
    definition, workflow_id, workflow_version_id = _resolve_workflow_definition_for_simulation(
        body, org_id, environment_name, settings
    )
    try:
        run_id, run_status, step_rows, plan, errors, stats = await execute_digital_twin(
            settings=settings,
            org_id=org_id,
            user_id=current_user["user_id"],
            definition=definition,
            parameters=body.parameters,
            workflow_id=workflow_id,
            environment_name=environment_name,
            workflow_version_id=workflow_version_id,
        )
    except WorkflowValidationError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=e.message) from e
    latency_ms = int((time.perf_counter() - start) * 1000)
    logger.info(
        "workflow_digital_twin request_id=%s org_id=%s run_id=%s latency_ms=%s fixture_hits=%s llm_predictions=%s status=%s",
        request_id_ctx.get(),
        org_id,
        run_id,
        latency_ms,
        stats.get("fixtureHits", 0),
        stats.get("llmPredictions", 0),
        run_status,
    )
    return DigitalTwinResponse(
        run_id=run_id,
        status=run_status,
        plan=plan,
        steps=[_step_to_out(s) for s in step_rows],
        errors=errors,
        fixtureHits=stats.get("fixtureHits", 0),
        llmPredictions=stats.get("llmPredictions", 0),
        ragReads=stats.get("ragReads", 0),
    )


class FailurePredictionScanResponse(BaseModel):
    workflow_id: str = Field(alias="workflowId")
    alert_count: int = Field(alias="alertCount")
    risk_score: int = Field(alias="riskScore")
    alerts: list[dict]
    scanned_at: str = Field(alias="scannedAt")
    environment: str

    model_config = {"populate_by_name": True}


class OrgFailurePredictionScanResponse(BaseModel):
    workflow_count: int = Field(alias="workflowCount")
    scanned_count: int = Field(alias="scannedCount")
    alert_count: int = Field(alias="alertCount")
    risk_score: int = Field(alias="riskScore")
    workflows: list[dict]
    alerts: list[dict]
    errors: list[dict]
    scanned_at: str = Field(alias="scannedAt")
    environment: str

    model_config = {"populate_by_name": True}


@router.get("/execution-outcomes/ops-summary")
def execution_outcomes_ops_summary(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Module A ops consumer: 24h pass/fail rates by source and connector."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    from app.services.outcome_ops_summary import summarize_outcomes_last_24h

    client = get_supabase_client(settings)
    return summarize_outcomes_last_24h(client, org_id=org_id)


@router.get("/execution-outcomes/executive-digest")
def execution_outcomes_executive_digest(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    allow_humor: bool = Query(default=False, alias="allowHumor"),
) -> dict:
    """Module D Executive Digest over Module A's last-24h outcome stream."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    from app.services.outcome_ops_summary import executive_digest_last_24h

    client = get_supabase_client(settings)
    return executive_digest_last_24h(client, org_id=org_id, allow_humor=allow_humor)


@router.get("/failure-predictions")
def list_workflow_failure_predictions(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    workflow_id: str | None = Query(default=None, alias="workflowId"),
    status: str = Query(default="open"),
) -> dict:
    """List predictive failure alerts for the org or a single workflow (STA-122)."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    if status not in {"open", "dismissed", "resolved"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid status filter")
    client = get_supabase_client(settings)
    alerts = list_failure_alerts(
        client,
        org_id,
        workflow_id=workflow_id,
        status=status,
    )
    return {"alerts": alerts, "count": len(alerts)}


@router.post(
    "/failure-predictions/scan",
    response_model=OrgFailurePredictionScanResponse,
    response_model_by_alias=True,
)
def scan_org_failure_predictions_route(
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> OrgFailurePredictionScanResponse:
    """Run heuristic pre-failure scans for all org workflows (STA-167)."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    summary = scan_org_failure_predictions(
        client,
        settings,
        org_id,
        environment_name=environment_name,
        actor_id=current_user["user_id"],
    )
    return OrgFailurePredictionScanResponse(**summary)


@router.post("/{workflow_id}/failure-predictions/scan", response_model=FailurePredictionScanResponse)
def scan_workflow_failure_predictions_route(
    workflow_id: str,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> FailurePredictionScanResponse:
    """Run heuristic pre-failure scan for a workflow and persist open alerts (STA-122)."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    try:
        summary = scan_workflow_failure_predictions(
            client,
            settings,
            org_id,
            workflow_id,
            environment_name=environment_name,
            actor_id=current_user["user_id"],
        )
    except FailurePredictionError as exc:
        code = status.HTTP_404_NOT_FOUND if exc.code == "WORKFLOW_NOT_FOUND" else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    return FailurePredictionScanResponse(**summary)


@router.post("/failure-predictions/{alert_id}/dismiss")
def dismiss_workflow_failure_prediction(
    alert_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Dismiss a predictive failure alert (STA-122)."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    try:
        alert = dismiss_failure_alert(client, org_id, alert_id)
    except FailurePredictionError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {"alert": alert}


@router.get("/connector-fixtures")
def get_connector_fixtures_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    connector_type: str | None = Query(default=None, alias="connectorType"),
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    return {
        "fixtures": list_connector_fixtures(
            client,
            org_id,
            environment=environment_name,
            connector_type=connector_type,
        )
    }


@router.post("/connector-fixtures", status_code=status.HTTP_201_CREATED)
def post_connector_fixture_route(
    body: ConnectorFixtureRequest,
    admin: Annotated[tuple, Depends(require_admin)],
    environment: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin
    client = get_supabase_client(settings)
    try:
        fixture = upsert_connector_fixture(
            client,
            org_id=org_id,
            connector_type=body.connector_type,
            action=body.action,
            response=body.response,
            actor_id=user["user_id"],
            environment=environment,
            label=body.label,
            request_fingerprint=body.request_fingerprint,
            source_run_id=body.source_run_id,
        )
    except ConnectorFixtureError as exc:
        code = status.HTTP_404_NOT_FOUND if exc.code == "NOT_FOUND" else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    return fixture


@router.delete("/connector-fixtures/{fixture_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_connector_fixture_route(
    fixture_id: str,
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    _user, org_id = _admin
    client = get_supabase_client(settings)
    try:
        delete_connector_fixture(client, org_id, fixture_id)
    except ConnectorFixtureError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return None


@router.post("/{workflow_id}/versions")
def create_workflow_version_route(
    workflow_id: UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Create immutable workflow version from stored definition."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = get_supabase_client(settings)
    require_feature(get_plan_for_org(client, org_id), "versioning")
    wf = get_workflow_def(client, org_id, str(workflow_id))
    if not wf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    try:
        role = widen_to_member_role(get_user_role, client, org_id, current_user["user_id"])
    except PolicyResolutionError as e:
        _refuse_if_not_member(e)
        logger.error("version_role_failure org_id=%s user_id=%s error=%s stop_condition", org_id, current_user["user_id"], e)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Role validation failed") from e
    if not can_manage_workflow_versions(role):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    definition = wf.get("definition")
    if not definition:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Workflow definition missing")
    try:
        definition = validate_definition(definition)
    except WorkflowValidationError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=e.message) from e
    version = get_next_workflow_version_number(client, org_id, str(workflow_id), environment_name)
    created = create_workflow_version(
        client,
        org_id=org_id,
        workflow_id=str(workflow_id),
        environment_name=environment_name,
        version=version,
        definition=definition,
        schema_version=wf.get("schema_version") or definition.get("schema_version") or SCHEMA_VERSION,
        created_by=current_user["user_id"],
    )
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=current_user["user_id"],
        action="workflow.version.created",
        resource_type="workflow_version",
        resource_id=str(created["id"]),
        metadata={
            "workflow_id": str(workflow_id),
            "version": version,
            "environment": environment_name,
        },
    )
    return {
        "id": str(created["id"]),
        "version": int(created["version"]),
        "created_at": created["created_at"],
        "created_by": str(created["created_by"]) if created.get("created_by") else None,
        "schema_version": created["schema_version"],
    }


@router.get("/{workflow_id}/versions", response_model=WorkflowVersionListResponse)
def list_workflow_versions_route(
    workflow_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> WorkflowVersionListResponse:
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = get_supabase_client(settings)
    require_feature(get_plan_for_org(client, org_id), "versioning")
    from app.services.msp_program import user_labels

    versions = list_workflow_versions(client, org_id, str(workflow_id), environment_name)
    active = get_active_workflow_version(client, org_id, str(workflow_id), environment_name)
    people = user_labels(client, [v.get("created_by") for v in versions if v.get("created_by")])
    return WorkflowVersionListResponse(
        versions=[
            WorkflowVersionItem(
                id=str(v["id"]),
                version=int(v["version"]),
                created_at=v["created_at"],
                created_by=str(v["created_by"]) if v.get("created_by") else None,
                schema_version=v.get("schema_version") or "",
                created_by_name=(people.get(str(v.get("created_by"))) or {}).get("name"),
                active=bool(active) and str(active["id"]) == str(v["id"]),
            )
            for v in versions
        ]
    )


def _only_who_may_publish(client: Any, org_id: str, user_id: str) -> None:
    try:
        role = widen_to_member_role(get_user_role, client, org_id, user_id)
    except PolicyResolutionError as e:
        _refuse_if_not_member(e)
        logger.error("activate_role_failure org_id=%s user_id=%s error=%s stop_condition", org_id, user_id, e)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Role validation failed") from e
    if not can_activate_workflow_version(role):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")


@router.get("/{workflow_id}/versions/{version_id}/changes")
def workflow_version_changes_route(
    workflow_id: UUID,
    version_id: UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    against: str | None = None,
) -> dict:
    """What publishing this version would change, here or in the environment it would be copied to. For who may publish: a version
    that isn't published can hold what was since taken out."""
    from app.services.workflow_version_changes import version_changes

    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    target = (against or environment_name).strip()
    if target not in {environment_name, "staging", "production"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid target environment")
    client = get_supabase_client(settings)
    require_feature(get_plan_for_org(client, org_id), "versioning")
    _only_who_may_publish(client, org_id, current_user["user_id"])
    version = get_workflow_version(client, org_id, str(workflow_id), environment_name, str(version_id))
    if not version:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found")
    published = get_active_workflow_version(client, org_id, str(workflow_id), target)
    return {
        "version": int(version["version"]),
        "environment": target,
        "published_version": int(published["version"]) if published else None,
        **version_changes((published or {}).get("definition"), version.get("definition")),
    }


@router.post("/{workflow_id}/versions/{version_id}/activate")
def activate_workflow_version_route(
    workflow_id: UUID,
    version_id: UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = get_supabase_client(settings)
    require_feature(get_plan_for_org(client, org_id), "versioning")
    _only_who_may_publish(client, org_id, current_user["user_id"])
    version = get_workflow_version(client, org_id, str(workflow_id), environment_name, str(version_id))
    if not version:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found")
    set_active_workflow_version(
        client,
        org_id=org_id,
        workflow_id=str(workflow_id),
        environment_name=environment_name,
        version_id=str(version_id),
        updated_by=current_user["user_id"],
    )
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=current_user["user_id"],
        action="workflow.version.activated",
        resource_type="workflow_version",
        resource_id=str(version_id),
        metadata={
            "workflow_id": str(workflow_id),
            "version": int(version.get("version") or 0),
            "environment": environment_name,
        },
    )
    return {
        "active_version_id": str(version_id),
        "version": int(version.get("version") or 0),
    }


@router.get("/{workflow_id}/active", response_model=WorkflowActiveVersion)
def get_active_workflow_version_route(
    workflow_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> WorkflowActiveVersion:
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = get_supabase_client(settings)
    require_feature(get_plan_for_org(client, org_id), "versioning")
    active = get_active_workflow_version(client, org_id, str(workflow_id), environment_name)
    if not active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active version not found")
    return WorkflowActiveVersion(
        id=str(active["id"]),
        version=int(active["version"]),
        created_at=active["created_at"],
        created_by=str(active["created_by"]) if active.get("created_by") else None,
        schema_version=active.get("schema_version") or "",
        definition=active.get("definition") or {},
    )


@router.post("/{workflow_id}/versions/{version_id}/promote")
def promote_workflow_version_route(
    workflow_id: UUID,
    version_id: UUID,
    body: PromoteVersionRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    to_env = (body.to_environment or "").strip()
    if not to_env:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="to_environment required")
    if to_env == environment_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Target environment must differ")
    if to_env not in {"staging", "production"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid target environment")
    client = get_supabase_client(settings)
    try:
        role = widen_to_member_role(get_user_role, client, org_id, current_user["user_id"])
    except PolicyResolutionError as e:
        _refuse_if_not_member(e)
        logger.error("promote_role_failure org_id=%s user_id=%s error=%s stop_condition", org_id, current_user["user_id"], e)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Role validation failed") from e
    if not can_promote_workflow_version(role):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    source_version = get_workflow_version(client, org_id, str(workflow_id), environment_name, str(version_id))
    if not source_version:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found")
    next_version = get_next_workflow_version_number(client, org_id, str(workflow_id), to_env)
    created = create_workflow_version(
        client,
        org_id=org_id,
        workflow_id=str(workflow_id),
        environment_name=to_env,
        version=next_version,
        definition=source_version.get("definition") or {},
        schema_version=source_version.get("schema_version") or "",
        created_by=current_user["user_id"],
    )
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=current_user["user_id"],
        action="workflow.version.promoted",
        resource_type="workflow_version",
        resource_id=str(created["id"]),
        metadata={
            "workflow_id": str(workflow_id),
            "from_env": environment_name,
            "to_env": to_env,
            "source_version_id": str(version_id),
            "target_version_id": str(created["id"]),
        },
    )
    return {
        "source_version_id": str(version_id),
        "target_version_id": str(created["id"]),
        "version": int(created["version"]),
        "environment": to_env,
    }


@router.post("/execute")
async def execute_workflow(
    body: ExecuteRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    return await _execute_workflow(body, current_user, org_id, environment_name, settings)


def _require_objective_workflow_inputs(definition: dict[str, Any], parameters: dict[str, Any]) -> None:
    from app.workflows.binding_validation import missing_external_tool_inputs

    missing = missing_external_tool_inputs(definition, parameters)
    if missing:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "objective_inputs_required", "missingInputs": missing},
        )


def _project_pending_approval(client, *, org_id, run_id, workflow_id, definition,
                              requested_by, parameters, required_approvals, ticket_trigger,
                              workflow_name=None, approver_roles=None):
    """Finish the pending read models before a ticket workflow becomes actionable."""
    from app.core.durable_insert import outcome_delivery_id
    from app.workflows.schema_sync import mirror_legacy_run_to_contract

    durable = ticket_trigger is not None
    # While the ticket relay holds its lease, nothing outside is called for either notice.
    slack = not (durable and ticket_trigger.delivery is not None)
    approval_args = {}
    notification_args = {"delivery_id": outcome_delivery_id(org_id, run_id, "pending_approval", "inbox")}
    if durable:
        # approvals.run_id references the projected runs row. Refresh from
        # locked canonical rows, including any steps just repaired by the relay.
        if not mirror_legacy_run_to_contract(client, run_id):
            raise HTTPException(503, "Pending workflow projection unavailable")
        approval_args["delivery_id"] = outcome_delivery_id(org_id, run_id, "pending_approval", "approval")

    from app.services.approval_record_service import sync_workflow_pending_approval

    wf_name = _workflow_label(client, org_id, workflow_id, (definition.get("name") if isinstance(definition, dict) else None) or workflow_name)
    sync_workflow_pending_approval(
        client,
        org_id=org_id,
        run_id=run_id,
        workflow_id=workflow_id,
        workflow_name=wf_name,
        requested_by=requested_by,
        parameters=parameters if isinstance(parameters, dict) else None,
        required_approvals=required_approvals,
        slack=slack,
        approver_roles=approver_roles,
        **approval_args,
    )
    if durable:
        # Older workers used random inbox IDs. Preserve read and archive state.
        notices = (client.table("notifications").select("id,url")
                   .eq("org_id", org_id).eq("user_id", requested_by).eq("type", "approval_needed")
                   .eq("entity_type", "workflow_run").eq("entity_id", run_id).limit(2).execute().data or [])
        if notices:
            if (len(notices) != 1 or not notices[0].get("id")
                    or notices[0].get("url") != f"/approvals?id={run_id}"):
                raise HTTPException(409, "Pending approval inbox identity conflict")
            return
    try:
        from app.services.gravitre_voice import format_operator_message
        from app.services.notification_emitter import emit_notification

        acknowledged = emit_notification(
            client,
            org_id=org_id,
            user_id=requested_by,
            event_type="approval_needed",
            title=format_operator_message(
                "approval_needed_requester_title",
                confidence_register="certain",
                allow_humor=False,
            ),
            body=format_operator_message(
                "approval_needed_requester",
                label=wf_name,
                confidence_register="certain",
                allow_humor=False,
            ),
            entity_ref={
                "entity_type": "workflow_run",
                "entity_id": run_id,
                "result_url": f"/approvals?id={run_id}",
            },
            channel_hints={"bell": True, "email": False, "slack": slack},
            **notification_args,
        )
        if durable and not acknowledged:
            raise RuntimeError("Pending approval inbox delivery was not confirmed")
    except Exception as exc:  # noqa: BLE001
        if durable:
            raise HTTPException(503, "Pending approval inbox delivery unavailable") from exc
        logger.warning("approval_needed notification skipped run_id=%s error=%s", run_id, exc)


class _OpenedRun(NamedTuple):
    client: Any
    run_id: str
    definition: dict[str, Any]
    parameters: dict[str, Any]
    started: float


def _open_workflow_run(body: ExecuteRequest, current_user: dict, org_id: str | None,
                       environment_name: str, settings: Settings, *,
                       objective_environment_id: str | None = None, objective_claim=None, reviewer=None,
                       prepared_objective_scope=None, prepared_objective_digest: str | None = None, ticket_trigger=None,
                       opportunity_environment_id: str | None = None, from_briefing: bool = False) -> dict | _OpenedRun:
    """Create the run and charge for it. Returns the answer if it waits for approval, else the run to carry out."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    start = time.perf_counter()
    workflow_id = str(body.workflow_id)
    client = get_supabase_client(settings)
    plan = get_plan_for_org(client, org_id)
    wf = get_workflow_def(client, org_id, workflow_id)
    if not wf:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    play_binding = None
    if body.play_key:
        # Read the binding where it is written (workflow_defs.config). ``wf`` may
        # be the contract row, whose config never carries a Marketplace Play's binding.
        play_binding = stored_play_binding(
            client,
            org_id,
            workflow_id,
            expected_play_key=body.play_key,
        )
        if play_binding is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Workflow is not bound to the requested Play",
            )

    active = get_active_workflow_version(client, org_id, workflow_id, environment_name)
    if not active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No active workflow version. Create and activate a version first.",
        )
    definition = active.get("definition")
    if not definition:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Active workflow definition missing",
        )
    workflow_version_id = str(active["id"])
    if ticket_trigger is not None:
        if (objective_claim is None or objective_environment_id != str(ticket_trigger.scope.environment_id)
                or current_user.get("user_id") != ticket_trigger.actor or body.play_key != "sla-rescue"):
            raise HTTPException(409, "SLA Rescue requires the authorized Objective claim")
        definition = ticket_trigger.bind(client, org_id, workflow_id, environment_name, active,
                                         body.parameters["play"]["capability_vendors"])
    try:
        from app.workflows.definition_resolver import resolve_executable_definition

        definition = resolve_executable_definition(
            client, org_id, workflow_id, definition, environment_name
        )
        definition = validate_definition(definition)
    except WorkflowValidationError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=e.message) from e
    try:
        validate_execute_steps(definition)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    parameters = validate_parameters(body.parameters)
    parameters.pop("_core_objective_environment", None)
    parameters.pop("_core_opportunity_environment", None)
    parameters = enrich_vertical_workflow_parameters(
        org_id,
        workflow_id,
        parameters,
        wf,
        client=client,
        environment_name=environment_name,
    )
    definition = _repeats_written_out(definition, parameters)
    if prepared_objective_scope is not None or prepared_objective_digest is not None:
        from app.services.objective_capability_binding import (
            BindingScope, CapabilityBindingRequired, compile_objective_approval_candidate,
            recheck_prepared_connector,
        )
        from app.services.objective_capability_composer import load_objective

        scope = prepared_objective_scope
        if (not isinstance(scope, BindingScope) or not prepared_objective_digest
                or objective_claim is None or play_binding is None
                or (scope.org_id, scope.actor_id, scope.environment_name, scope.environment_id, scope.play_key)
                != (org_id, current_user.get("user_id"), environment_name, objective_environment_id, body.play_key)
                or (scope.org_id, scope.actor_id, scope.environment_id, scope.objective_id, scope.revision_id)
                != (objective_claim.org_id, objective_claim.actor_id, objective_claim.environment_id,
                    objective_claim.objective_id, objective_claim.revision)):
            raise HTTPException(status_code=409, detail="Prepared Objective scope changed")
        current = load_objective(client, org_id, scope.objective_id) or {}
        try:
            candidate = compile_objective_approval_candidate(
                scope=scope, prepared_plan=current.get("plan") or {}, definition=definition)
            marker = candidate["definition"]["_core_objective_binding"]
            # The sealed connector is still authorized and unchanged, for either binding version.
            recheck_prepared_connector(client, scope, marker)
            if candidate["approval_scope"]["definition_digest"] != prepared_objective_digest:
                raise CapabilityBindingRequired("Prepared Objective approval snapshot changed")
        except CapabilityBindingRequired as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        definition = candidate["definition"]
    if objective_environment_id is not None:
        _require_objective_workflow_inputs(definition, parameters)
    if play_binding is not None:
        requested_play = parameters.get("play") if isinstance(parameters.get("play"), dict) else {}
        parameters = {
            **parameters,
            "play": {
                **requested_play,
                "key": play_binding.get("key"),
                "version": play_binding.get("version"),
                "execution_authority": "canonical_workflow_runtime",
            },
        }
    # A recommendation must review the same concrete action the receipt records.
    # In the disposable qualification scope only, compile the plan-selected write
    # before hashing the snapshot or requesting approval. Prepared Objectives
    # already carry a separately verified exact definition and are not changed.
    if (objective_claim is not None and reviewer is not None and play_binding is not None
            and prepared_objective_scope is None):
        from app.services.objective_execution_scope import active_environment_id
        from app.services.objective_qualification_scope import allows_verified_reuse
        if allows_verified_reuse(client, org_id, environment_name, settings,
                                 active_environment=active_environment_id):
            from app.services.objective_concrete_write import ObjectiveWriteBindingError, compile_objective_write
            try:
                definition = compile_objective_write(definition, parameters["play"].get("capability_vendors") or {})
                definition = validate_definition(definition)
                validate_execute_steps(definition)
            except (ObjectiveWriteBindingError, WorkflowValidationError, ValueError) as exc:
                raise HTTPException(status_code=409, detail="Could not freeze the Objective write for review") from exc
    # Server-owned scope only. The exact status is sealed separately by the in-run gate.
    definition.pop("_core_ticket_measurement", None)
    if ticket_trigger is not None:
        measurement = ticket_trigger.measurement_binding(client, parameters["play"]["capability_vendors"])
        if measurement is not None:
            definition["_core_ticket_measurement"] = measurement
    schema_version = active.get("schema_version") or definition.get("schema_version") or SCHEMA_VERSION
    run_hash = compute_run_hash(definition, parameters, schema_version)

    # Policy resolution
    try:
        resolution = resolve_policy(client, org_id, workflow_id, "execute")
        required_approvals, approver_roles = resolution
    except PolicyResolutionError as e:
        _refuse_if_not_member(e)
        logger.error("policy_resolution_failure org_id=%s workflow_id=%s error=%s stop_condition", org_id, workflow_id, e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Policy resolution failed",
        ) from e
    if required_approvals > 0:
        require_feature(plan, "approvals")

    # Role validation (stop condition if invalid)
    try:
        get_user_role(client, org_id, current_user["user_id"])
    except PolicyResolutionError as e:
        _refuse_if_not_member(e)
        logger.error("role_validation_failure org_id=%s user_id=%s error=%s stop_condition", org_id, current_user["user_id"], e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Role validation failed",
        ) from e

    # A relay may inspect its own pending admission, never a different active run.
    ticket_run_id = ticket_trigger.workflow_run_id(objective_claim) if ticket_trigger is not None else None
    active_run_id = check_concurrency(client, org_id, workflow_id, environment_name=environment_name)
    if active_run_id and active_run_id != ticket_run_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=active_run_conflict_detail(active_run_id),
        )

    allowed_envs = [e.strip() for e in (settings.policy_allowed_envs or "").split(",") if e.strip()]
    max_steps = settings.policy_max_steps if settings.policy_max_steps > 0 else None
    max_runtime = settings.policy_max_runtime_seconds if settings.policy_max_runtime_seconds > 0 else None
    decision = evaluate_policy(
        PolicyContext(
            settings=settings,
            org_id=org_id,
            workflow_id=workflow_id,
            definition=definition,
            required_approvals=required_approvals,
            approver_roles=approver_roles,
            environment_name=environment_name,
            max_steps=max_steps,
            max_runtime_seconds=max_runtime,
            allowed_envs=allowed_envs or None,
            allowed_connector_types=None,
        )
    )
    if not decision.allowed:
        raise HTTPException(
            status_code=decision.status_code or status.HTTP_400_BAD_REQUEST,
            detail=decision.message or "Policy denied",
        )
    required_approvals = decision.required_approvals
    approver_roles = decision.approver_roles
    approval_floor_applied = decision.approval_floor_applied
    from app.services.org_approval_rules import required_approvals_for_definition

    required_approvals = required_approvals_for_definition(client, org_id, definition, required_approvals)

    approval_required = required_approvals > 0
    if objective_environment_id is not None:
        if play_binding is None or not approval_required:
            raise HTTPException(status_code=409, detail="Objective Play requires current approval policy")
        parameters["_core_objective_environment"] = objective_environment_id
    if opportunity_environment_id is not None:
        from app.services.objective_execution_scope import active_environment_id
        if (objective_environment_id is not None or play_binding is None
                or not approval_required
                or active_environment_id(client, org_id, environment_name) != opportunity_environment_id):
            raise HTTPException(status_code=409, detail="Opportunity Play requires current workspace and approval policy")
        parameters["_core_opportunity_environment"] = opportunity_environment_id
        run_hash = compute_run_hash(definition, parameters, schema_version)
    if ticket_trigger is not None:
        from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY, seal_approval_scope

        # Seal in the same insert so even a crash before the first step
        # leaves an immutable approval surface to compare with current policy.
        parameters[APPROVAL_SCOPE_KEY] = seal_approval_scope(definition)
        parameters["_core_ticket_creation"] = ticket_trigger.creation_contract(plan, approval_floor_applied)
        prior = ticket_trigger.reconnect(
            client, objective_claim, definition=definition, parameters=parameters, run_hash=run_hash,
            required_approvals=required_approvals, approver_roles=approver_roles, source=resolution_source(resolution),
        )
        if prior is not None:
            ticket_trigger.record_creation(client, prior["run_id"], plan, approval_floor_applied)
            _project_pending_approval(
                client, org_id=org_id, run_id=prior["run_id"], workflow_id=workflow_id, definition=definition,
                requested_by=current_user["user_id"], parameters=parameters,
                required_approvals=required_approvals, ticket_trigger=ticket_trigger,
            )
            return prior
    if approval_required:
        from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY, seal_approval_scope

        # Sealed in the same insert, so this run never waits for approval without it.
        sealed = {**(parameters or {}), APPROVAL_SCOPE_KEY: seal_approval_scope(definition)}
        try:
            run = create_execute_run(
                client=client,
                org_id=org_id,
                workflow_id=workflow_id,
                triggered_by=current_user["user_id"],
                definition_snapshot=definition,
                parameters=sealed,
                run_hash=run_hash,
                status=RUN_STATUS_PENDING_APPROVAL,
                approval_status="pending_approval",
                required_approvals=required_approvals,
                approver_roles=approver_roles,
                approver_roles_source=resolution_source(resolution),
                environment_name=environment_name,
                **({"trigger_type": "webhook", "ticket_run_id": ticket_run_id} if ticket_trigger is not None else {}),
                **({"objective_environment_id": objective_environment_id} if objective_environment_id is not None else {}),
                **({"opportunity_environment_id": opportunity_environment_id}
                   if opportunity_environment_id is not None else {}),
                workflow_version_id=workflow_version_id,
                **({"from_briefing": True} if from_briefing else {}),
            )
        except Exception as exc:
            if (opportunity_environment_id is not None and getattr(exc, "code", None) == "23514"
                    and getattr(exc, "message", None) == "opportunity workflow environment or approval changed"):
                raise HTTPException(status_code=409, detail="Opportunity execution scope changed") from exc
            if (objective_environment_id is not None and getattr(exc, "code", None) == "23514"
                    and getattr(exc, "message", None) == "objective workflow environment or approval changed"):
                raise HTTPException(status_code=409, detail="Objective execution scope changed") from exc
            active_run_id = check_concurrency(client, org_id, workflow_id, environment_name=environment_name)
            if active_run_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=active_run_conflict_detail(active_run_id),
                )
            raise
        run_id = str(run["id"])
        if ticket_trigger is None:
            _record_workflow_run_usage(client, org_id, environment_name, plan, run_id)
        if ticket_trigger is None and approval_floor_applied:
            write_audit_event(
                client,
                org_id=org_id,
                actor_id=current_user["user_id"],
                action="policy.override.approval_floor_applied",
                resource_type=RESOURCE_TYPE_WORKFLOW_RUN,
                resource_id=run_id,
                metadata={"workflow_id": workflow_id, "forced_required_approvals": 1},
            )
        steps_def = definition.get("steps", [])
        pending_targets = []
        for idx, sdef in enumerate(steps_def):
            step = create_step(
                client=client,
                run_id=run_id,
                org_id=org_id,
                step_id=sdef["id"],
                step_index=idx,
                step_name=sdef["name"],
                step_type=sdef["type"],
                **({"ticket_step_id": ticket_trigger.step_id(run_id, sdef)} if ticket_trigger is not None else {}),
            )
            if reviewer is not None and objective_claim is not None and sdef["type"] == "invoke_tool":
                action = (sdef.get("config") or {}).get("action")
                from app.services.catalog_write_authority import (
                    invoke_action_requires_write_approval,
                )
                from app.services.pending_goal_recommendation import PendingGoalStep

                # Only governed writes are review candidates; reads never are.
                eligible = bool(action) and invoke_action_requires_write_approval(action)
                if eligible and step and step.get("status") == "pending" and str(step.get("run_id")) == run_id:
                    pending_targets.append(PendingGoalStep(
                        org_id, current_user["user_id"], environment_name, objective_environment_id,
                        objective_claim.objective_id, objective_claim.revision, objective_claim.run_id,
                        workflow_id, workflow_version_id, run_hash, run_id, str(step["id"]), sdef["id"], action,
                    ))
        # Exactly one eligible write is offered on its own pending row; zero or several stay unresolved.
        if len(pending_targets) == 1:
            from app.services.pending_goal_recommendation import receive_pending_recommendation
            try:
                on_request_loop(receive_pending_recommendation(client, reviewer, pending_targets[0]))
            except Exception:
                # The run and step are already durable. Advisory failure cannot suppress approval delivery.
                logger.warning("pending_goal_recommendation_unavailable")
        if ticket_trigger is not None:
            ticket_trigger.record_creation(client, run_id, plan, approval_floor_applied)
        else:
            emit_execute_created(client, org_id, current_user["user_id"], run_id, workflow_id)
            emit_execute_pending_approval(client, org_id, current_user["user_id"], run_id, workflow_id)
        _project_pending_approval(
            client, org_id=org_id, run_id=run_id, workflow_id=workflow_id, definition=definition,
            requested_by=current_user["user_id"], parameters=parameters,
            required_approvals=required_approvals, ticket_trigger=ticket_trigger,
            workflow_name=wf.get("name"), approver_roles=run.get("approver_roles"),
        )
        latency_ms = int((time.perf_counter() - start) * 1000)
        logger.info(
            "workflow_execute_created request_id=%s org_id=%s workflow_id=%s run_id=%s latency_ms=%s status=pending_approval",
            request_id_ctx.get(), org_id, workflow_id, run_id, latency_ms,
        )
        return {
            "run_id": run_id,
            "status": RUN_STATUS_PENDING_APPROVAL,
            "approval_status": "pending_approval",
            "approval_required": True,
            "required_approvals": required_approvals,
            "approvals_received": 0,
        }
    else:
        try:
            run = create_execute_run(
                client=client,
                org_id=org_id,
                workflow_id=workflow_id,
                triggered_by=current_user["user_id"],
                definition_snapshot=definition,
                parameters=parameters,
                run_hash=run_hash,
                status=RUN_STATUS_RUNNING,
                approval_status="approved",
                required_approvals=0,
                approver_roles=approver_roles,
                approver_roles_source=resolution_source(resolution),
                environment_name=environment_name,
                workflow_version_id=workflow_version_id,
                **({"from_briefing": True} if from_briefing else {}),
            )
        except Exception:
            active_run_id = check_concurrency(client, org_id, workflow_id, environment_name=environment_name)
            if active_run_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=active_run_conflict_detail(active_run_id),
                )
            raise
        run_id = str(run["id"])
        _record_workflow_run_usage(client, org_id, environment_name, plan, run_id)
        emit_execute_created(client, org_id, current_user["user_id"], run_id, workflow_id)
        emit_execute_started(client, org_id, current_user["user_id"], run_id)
        return _OpenedRun(client, run_id, definition, parameters, start)


# The run exists but the queue never answered. Running it here too could repeat its changes, and an error would invite a
# second start. If it isn't in the queue, nothing starts it: stale-run recovery, when on, closes it and takes its charge back.
_START_UNCONFIRMED = {
    "start_confirmed": False,
    "message": "The run was created, but its start isn't confirmed yet. Open it to check before starting another. "
               "If it hasn't begun, cancel it, or ask an admin to, and start again.",
}


@to_the_end
async def _execute_workflow(body: ExecuteRequest, current_user: dict, org_id: str | None,
                            environment_name: str, settings: Settings, *,
                            objective_environment_id: str | None = None, objective_claim=None, reviewer=None,
                            prepared_objective_scope=None, prepared_objective_digest: str | None = None, ticket_trigger=None,
                            opportunity_environment_id: str | None = None, from_briefing: bool = False) -> dict:
    """Create execute run. Approval required if policy requires it; else run immediately."""
    # One start at a time per workspace, and none of its runs can be decided until this is done.
    async with turn(f"start:{org_id}"):
        opened = await off_loop(
            _open_workflow_run, body, current_user, org_id, environment_name, settings,
            objective_environment_id=objective_environment_id,
            objective_claim=objective_claim,
            reviewer=reviewer,
            prepared_objective_scope=prepared_objective_scope,
            prepared_objective_digest=prepared_objective_digest,
            ticket_trigger=ticket_trigger,
            opportunity_environment_id=opportunity_environment_id,
            from_briefing=from_briefing,
        )
    if isinstance(opened, dict):
        return opened
    client, run_id, definition, parameters, start = opened
    workflow_id = str(body.workflow_id)
    unconfirmed: dict = {}
    try:
        queued = await try_enqueue_workflow_run(
            settings,
            client,
            org_id=org_id,
            workflow_id=workflow_id,
            run_id=run_id,
        )
    except QueueAnswerUnknown:
        queued, unconfirmed = True, dict(_START_UNCONFIRMED)
    if queued:
        latency_ms = int((time.perf_counter() - start) * 1000)
        logger.info(
            "workflow_execute_queued request_id=%s org_id=%s workflow_id=%s run_id=%s latency_ms=%s",
            request_id_ctx.get(), org_id, workflow_id, run_id, latency_ms,
        )
        return {
            "run_id": run_id,
            "status": RUN_STATUS_RUNNING,
            "approval_required": False,
            "queued": True,
            "steps": [],
            "errors": [],
            **unconfirmed,
        }
    final_status, step_rows, errors, rate_limited = await asyncio.to_thread(
        execute_workflow_steps,
        settings=settings,
        org_id=org_id,
        user_id=current_user["user_id"],
        run_id=run_id,
        definition=definition,
        parameters=parameters,
        client=client,
        environment_name=environment_name,
    )
    if rate_limited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
        )
    rag_failed = any(s.get("error_code") == ERROR_CODE_RAG_UNAVAILABLE for s in step_rows)
    latency_ms = int((time.perf_counter() - start) * 1000)
    logger.info(
        "workflow_execute request_id=%s org_id=%s workflow_id=%s run_id=%s latency_ms=%s step_count=%s status=%s",
        request_id_ctx.get(), org_id, workflow_id, run_id, latency_ms, len(step_rows), final_status,
    )
    if rag_failed:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Retrieval temporarily unavailable",
        )
    return {
        "run_id": run_id,
        "status": final_status,
        "approval_required": False,
        "steps": [_step_to_out(s) for s in step_rows],
        "errors": errors,
    }


def _drain_unstarted_assistant_chat_run(
    *,
    client,
    settings: Settings,
    org_id: str,
    environment_name: str,
    actor_id: str,
    definition: dict,
    parameters: dict,
    run_id: str,
    start: float,
) -> dict | None:
    """Complete a chat-queued run that never left RUNNING because the worker did not drain.

    Does not resume pending_approval (approvals stay required) and does not
    attach to a run that already has completed or failed steps.
    """
    from app.workflows.policy import can_inline_drain_unstarted_run
    from app.workflows.repository import get_run_with_steps

    run = get_run_with_steps(client, org_id, run_id, environment_name)
    if not can_inline_drain_unstarted_run(run):
        return None
    merged = safe_normalize_stored_dict(run or {}, key="parameters")
    merged.update(parameters or {})
    steps_exist = bool((run or {}).get("steps"))
    final_status, step_rows, errors, rate_limited = execute_workflow_steps(
        settings=settings,
        org_id=org_id,
        user_id=actor_id,
        run_id=run_id,
        definition=definition,
        parameters=merged,
        client=client,
        environment_name=environment_name,
        steps_exist=steps_exist,
    )
    if rate_limited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
        )
    rag_failed = any(s.get("error_code") == ERROR_CODE_RAG_UNAVAILABLE for s in step_rows)
    latency_ms = int((time.perf_counter() - start) * 1000)
    logger.info(
        "workflow_execute_drained_inline org_id=%s run_id=%s latency_ms=%s status=%s",
        org_id,
        run_id,
        latency_ms,
        final_status,
    )
    if rag_failed:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Retrieval temporarily unavailable",
        )
    return {
        "run_id": run_id,
        "status": final_status,
        "approval_required": False,
        "steps": [_step_to_out(s) for s in step_rows],
        "errors": errors,
        "drained_inline": True,
    }


def _evaluate_run_policy(
    settings: Settings,
    *,
    org_id: str,
    workflow_id: str,
    definition: dict,
    required_approvals: int,
    approver_roles: list[str],
    environment_name: str,
):
    """Org policy caps plus the write-approval floor, shared by every run trigger."""
    allowed_envs = [e.strip() for e in (settings.policy_allowed_envs or "").split(",") if e.strip()]
    max_steps = settings.policy_max_steps if settings.policy_max_steps > 0 else None
    max_runtime = settings.policy_max_runtime_seconds if settings.policy_max_runtime_seconds > 0 else None
    return evaluate_policy(
        PolicyContext(
            settings=settings,
            org_id=org_id,
            workflow_id=workflow_id,
            definition=definition,
            required_approvals=required_approvals,
            approver_roles=approver_roles,
            environment_name=environment_name,
            max_steps=max_steps,
            max_runtime_seconds=max_runtime,
            allowed_envs=allowed_envs or None,
            allowed_connector_types=None,
        )
    )


def _open_pending_approval_run(
    *,
    client,
    plan: dict,
    org_id: str,
    environment_name: str,
    workflow_id: str,
    definition: dict,
    parameters: dict,
    run_hash: str,
    actor_id: str,
    required_approvals: int,
    approver_roles: list[str],
    approval_floor_applied: bool,
    trigger_type: str,
    workflow_version_id: str | None = None,
    schedule_id: str | None = None,
    rollback_of_run_id: str | None = None,
    start: float | None = None,
    approver_roles_source: str | None = None,
    event_run_id: str | None = None,
) -> dict:
    """Create a run that waits for approval. Nobody can decide it until it is fully set up."""
    with _setting_up(org_id):
        return _set_up_pending_approval_run(
            client=client,
            plan=plan,
            org_id=org_id,
            environment_name=environment_name,
            workflow_id=workflow_id,
            definition=definition,
            parameters=parameters,
            run_hash=run_hash,
            actor_id=actor_id,
            required_approvals=required_approvals,
            approver_roles=approver_roles,
            approval_floor_applied=approval_floor_applied,
            trigger_type=trigger_type,
            workflow_version_id=workflow_version_id,
            schedule_id=schedule_id,
            rollback_of_run_id=rollback_of_run_id,
            start=start,
            approver_roles_source=approver_roles_source,
            event_run_id=event_run_id,
        )


def _set_up_pending_approval_run(
    *,
    client,
    plan: dict,
    org_id: str,
    environment_name: str,
    workflow_id: str,
    definition: dict,
    parameters: dict,
    run_hash: str,
    actor_id: str,
    required_approvals: int,
    approver_roles: list[str],
    approval_floor_applied: bool,
    trigger_type: str,
    workflow_version_id: str | None = None,
    schedule_id: str | None = None,
    rollback_of_run_id: str | None = None,
    start: float | None = None,
    approver_roles_source: str | None = None,
    event_run_id: str | None = None,
) -> dict:
    """Create a run that waits for approval: the one governed path every trigger uses.

    Manual, scheduled, operator-action and event-triggered (webhook, HubSpot,
    Salesforce, Segment, PagerDuty) runs all open their approval here, so the
    approval record, audit events and the canvas write gate behave the same
    whichever surface started the run.
    """
    start = start if start is not None else time.perf_counter()
    try:
        run = create_execute_run(
            client=client,
            org_id=org_id,
            workflow_id=workflow_id,
            triggered_by=actor_id,
            definition_snapshot=definition,
            parameters=parameters,
            run_hash=run_hash,
            status=RUN_STATUS_PENDING_APPROVAL,
            approval_status="pending_approval",
            required_approvals=required_approvals,
            approver_roles=approver_roles,
            approver_roles_source=approver_roles_source,
            environment_name=environment_name,
            workflow_version_id=workflow_version_id,
            trigger_type=trigger_type,
            schedule_id=schedule_id,
            rollback_of_run_id=rollback_of_run_id,
            event_run_id=event_run_id,
        )
    except Exception:
        active_run_id = check_concurrency(client, org_id, workflow_id, environment_name=environment_name)
        if active_run_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=active_run_conflict_detail(active_run_id),
            )
        raise
    run_id = str(run["id"])
    from app.services.workflow_approval_scope import persist_run_approval_scope

    persist_run_approval_scope(client, run_id, definition)
    _record_workflow_run_usage(client, org_id, environment_name, plan, run_id)
    if approval_floor_applied:
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=actor_id,
            action="policy.override.approval_floor_applied",
            resource_type=RESOURCE_TYPE_WORKFLOW_RUN,
            resource_id=run_id,
            metadata={"workflow_id": workflow_id, "forced_required_approvals": 1},
        )
    steps_def = definition.get("steps", [])
    for idx, sdef in enumerate(steps_def):
        create_step(
            client=client,
            run_id=run_id,
            org_id=org_id,
            step_id=sdef["id"],
            step_index=idx,
            step_name=sdef["name"],
            step_type=sdef["type"],
        )
    emit_execute_created(client, org_id, actor_id, run_id, workflow_id)
    emit_execute_pending_approval(client, org_id, actor_id, run_id, workflow_id)
    from app.services.approval_record_service import sync_workflow_pending_approval

    wf_name = _workflow_label(client, org_id, workflow_id, definition.get("name") if isinstance(definition, dict) else None)
    sync_workflow_pending_approval(
        client,
        org_id=org_id,
        run_id=run_id,
        workflow_id=workflow_id,
        workflow_name=wf_name,
        requested_by=actor_id,
        parameters=parameters if isinstance(parameters, dict) else None,
        required_approvals=required_approvals,
    )
    latency_ms = int((time.perf_counter() - start) * 1000)
    logger.info(
        "workflow_execute_created request_id=%s org_id=%s workflow_id=%s run_id=%s latency_ms=%s status=pending_approval",
        request_id_ctx.get(), org_id, workflow_id, run_id, latency_ms,
    )
    return {
        "run_id": run_id,
        "status": RUN_STATUS_PENDING_APPROVAL,
        "approval_status": "pending_approval",
        "approval_required": True,
        "required_approvals": required_approvals,
        "approvals_received": 0,
    }


def _repeats_written_out(definition: dict, parameters: dict) -> dict:
    from app.workflows.repeat import write_out_repeats

    try:
        return write_out_repeats(definition, parameters)
    except WorkflowValidationError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=e.message) from e


def _execute_workflow_with_context(
    *,
    client,
    settings: Settings,
    org_id: str,
    environment_name: str,
    workflow_id: str,
    parameters: dict,
    actor_id: str,
    trigger_type: str,
    schedule_id: str | None = None,
    rollback_of_run_id: str | None = None,
    force_inline: bool = False,
) -> dict:
    start = time.perf_counter()
    plan = get_plan_for_org(client, org_id)
    wf = get_workflow_def(client, org_id, workflow_id)
    if not wf:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )
    active = get_active_workflow_version(client, org_id, workflow_id, environment_name)
    if not active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No active workflow version. Create and activate a version first.",
        )
    definition = active.get("definition")
    if not definition:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Active workflow definition missing",
        )
    workflow_version_id = str(active["id"])
    try:
        from app.workflows.definition_resolver import resolve_executable_definition

        definition = resolve_executable_definition(
            client, org_id, workflow_id, definition, environment_name
        )
        definition = validate_definition(definition)
    except WorkflowValidationError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=e.message) from e
    try:
        validate_execute_steps(definition)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    parameters = validate_parameters(parameters)
    parameters = enrich_vertical_workflow_parameters(
        org_id,
        workflow_id,
        parameters,
        wf,
        client=client,
        environment_name=environment_name,
    )
    definition = _repeats_written_out(definition, parameters)
    schema_version = active.get("schema_version") or definition.get("schema_version") or SCHEMA_VERSION
    run_hash = compute_run_hash(definition, parameters, schema_version)

    try:
        resolution = resolve_policy(client, org_id, workflow_id, "execute")
        required_approvals, approver_roles = resolution
    except PolicyResolutionError as e:
        _refuse_if_not_member(e)
        logger.error("policy_resolution_failure org_id=%s workflow_id=%s error=%s stop_condition", org_id, workflow_id, e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Policy resolution failed",
        ) from e
    if required_approvals > 0:
        require_feature(plan, "approvals")

    try:
        get_user_role(client, org_id, actor_id)
    except PolicyResolutionError as e:
        _refuse_if_not_member(e)
        logger.error("role_validation_failure org_id=%s user_id=%s error=%s stop_condition", org_id, actor_id, e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Role validation failed",
        ) from e

    active_run_id = check_concurrency(client, org_id, workflow_id, environment_name=environment_name)
    if active_run_id:
        if force_inline:
            drained = _drain_unstarted_assistant_chat_run(
                client=client,
                settings=settings,
                org_id=org_id,
                environment_name=environment_name,
                actor_id=actor_id,
                definition=definition,
                parameters=parameters,
                run_id=active_run_id,
                start=start,
            )
            if drained is not None:
                return drained
        conflict_status = None
        try:
            conflict_row = get_run_with_steps(client, org_id, active_run_id, environment_name)
            conflict_status = str((conflict_row or {}).get("status") or "") or None
        except Exception:  # noqa: BLE001
            conflict_status = None
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=active_run_conflict_detail(active_run_id, status=conflict_status),
        )

    decision = _evaluate_run_policy(
        settings,
        org_id=org_id,
        workflow_id=workflow_id,
        definition=definition,
        required_approvals=required_approvals,
        approver_roles=approver_roles,
        environment_name=environment_name,
    )
    if not decision.allowed:
        raise HTTPException(
            status_code=decision.status_code or status.HTTP_400_BAD_REQUEST,
            detail=decision.message or "Policy denied",
        )
    required_approvals = decision.required_approvals
    approver_roles = decision.approver_roles
    approval_floor_applied = decision.approval_floor_applied
    from app.services.org_approval_rules import required_approvals_for_definition

    required_approvals = required_approvals_for_definition(client, org_id, definition, required_approvals)

    approval_required = required_approvals > 0
    if approval_required:
        return _open_pending_approval_run(
            client=client,
            plan=plan,
            org_id=org_id,
            environment_name=environment_name,
            workflow_id=workflow_id,
            definition=definition,
            parameters=parameters,
            run_hash=run_hash,
            actor_id=actor_id,
            required_approvals=required_approvals,
            approver_roles=approver_roles,
            approval_floor_applied=approval_floor_applied,
            trigger_type=trigger_type,
            workflow_version_id=workflow_version_id,
            schedule_id=schedule_id,
            rollback_of_run_id=rollback_of_run_id,
            start=start,
            approver_roles_source=resolution_source(resolution),
        )
    else:
        try:
            run = create_execute_run(
                client=client,
                org_id=org_id,
                workflow_id=workflow_id,
                triggered_by=actor_id,
                definition_snapshot=definition,
                parameters=parameters,
                run_hash=run_hash,
                status=RUN_STATUS_RUNNING,
                approval_status="approved",
                required_approvals=0,
                approver_roles=approver_roles,
                approver_roles_source=resolution_source(resolution),
                environment_name=environment_name,
                workflow_version_id=workflow_version_id,
                trigger_type=trigger_type,
                schedule_id=schedule_id,
                rollback_of_run_id=rollback_of_run_id,
            )
        except Exception:
            active_run_id = check_concurrency(client, org_id, workflow_id, environment_name=environment_name)
            if active_run_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=active_run_conflict_detail(active_run_id),
                )
            raise
        run_id = str(run["id"])
        _record_workflow_run_usage(client, org_id, environment_name, plan, run_id)
        emit_execute_created(client, org_id, actor_id, run_id, workflow_id)
        emit_execute_started(client, org_id, actor_id, run_id)
        # force_inline: skip durable queue (extension overlay needs e2e completion
        # on the request that confirmed approval; queue accept ≠ worker drain).
        unconfirmed: dict = {}
        try:
            queued = not force_inline and try_enqueue_workflow_run_sync(
                settings,
                client,
                org_id=org_id,
                workflow_id=workflow_id,
                run_id=run_id,
            )
        except QueueAnswerUnknown:
            queued, unconfirmed = True, dict(_START_UNCONFIRMED)
        if queued:
            latency_ms = int((time.perf_counter() - start) * 1000)
            logger.info(
                "workflow_execute_queued org_id=%s workflow_id=%s run_id=%s latency_ms=%s trigger=%s",
                org_id, workflow_id, run_id, latency_ms, trigger_type,
            )
            return {
                "run_id": run_id,
                "status": RUN_STATUS_RUNNING,
                "approval_required": False,
                "queued": True,
                "steps": [],
                "errors": [],
                **unconfirmed,
            }
        final_status, step_rows, errors, rate_limited = execute_workflow_steps(
            settings=settings,
            org_id=org_id,
            user_id=actor_id,
            run_id=run_id,
            definition=definition,
            parameters=parameters,
            client=client,
            environment_name=environment_name,
        )
        if rate_limited:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded",
            )
        rag_failed = any(s.get("error_code") == ERROR_CODE_RAG_UNAVAILABLE for s in step_rows)
        latency_ms = int((time.perf_counter() - start) * 1000)
        logger.info(
            "workflow_execute request_id=%s org_id=%s workflow_id=%s run_id=%s latency_ms=%s step_count=%s status=%s",
            request_id_ctx.get(), org_id, workflow_id, run_id, latency_ms, len(step_rows), final_status,
        )
        if rag_failed:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Retrieval temporarily unavailable",
            )
        return {
            "run_id": run_id,
            "status": final_status,
            "approval_required": False,
            "steps": [_step_to_out(s) for s in step_rows],
            "errors": errors,
        }


def _serialize_workflow_schedule(row: dict) -> dict:
    enabled = bool(row.get("is_enabled", row.get("enabled", True)))
    return {
        "id": str(row["id"]),
        "workflow_id": str(row["workflow_id"]),
        "workflowId": str(row["workflow_id"]),
        "cron_expression": row.get("cron_expression") or "",
        "cronExpression": row.get("cron_expression") or "",
        "enabled": enabled,
        "isEnabled": enabled,
        "next_run_at": row.get("next_run_at"),
        "nextRunAt": row.get("next_run_at"),
        "last_run_at": row.get("last_run_at"),
        "lastRunAt": row.get("last_run_at"),
        "timezone": row.get("timezone") or "UTC",
        "schedule_type": row.get("schedule_type") or "recurring",
        "scheduleType": row.get("schedule_type") or "recurring",
        "run_at": row.get("run_at"),
        "runAt": row.get("run_at"),
        "name": row.get("name"),
        "ends_at": row.get("ends_at"),
        "endsAt": row.get("ends_at"),
        "created_at": row.get("created_at"),
        "createdAt": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "updatedAt": row.get("updated_at"),
    }


def _resolve_schedule_timing(
    *,
    schedule_type: str,
    cron_expression: str | None,
    run_at: str | None,
    timezone_name: str,
    ends_at: str | None,
    enabled: bool,
) -> tuple[str, str | None, str | None]:
    """Return (cron_expression, next_run_at, normalized_run_at)."""
    if schedule_type == "once":
        fire = parse_iso_datetime(run_at)
        if fire is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="runAt is required for one-time schedules",
            )
        run_at_iso = fire.isoformat()
        next_run = run_at_iso if enabled and fire > datetime.now(timezone.utc) else (
            run_at_iso if enabled else None
        )
        # Allow scheduling slightly in the past for immediate dispatch windows.
        if enabled and next_run is None:
            next_run = run_at_iso
        return ONCE_SENTINEL, next_run if enabled else None, run_at_iso

    cron_value = (cron_expression or "").strip()
    if not cron_value:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="cron_expression required")
    next_run = compute_next_run_at(
        cron_value,
        tz_name=timezone_name,
        ends_at=ends_at,
        schedule_type="recurring",
    )
    if next_run is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported cron expression or schedule already ended",
        )
    return cron_value, (next_run if enabled else None), None


@router.get("/{workflow_id}/schedules")
def list_workflow_schedules_route(
    workflow_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    items = list_workflow_schedules(client, org_id, str(workflow_id), environment_name)
    return {"schedules": [_serialize_workflow_schedule(s) for s in items]}


@router.post("/{workflow_id}/schedules", status_code=status.HTTP_201_CREATED)
def create_workflow_schedule_route(
    workflow_id: UUID,
    body: ScheduleCreateRequest,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    client = get_supabase_client(settings)
    wf = get_workflow_def(client, org_id, str(workflow_id))
    if not wf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    schedule_type = str(body.schedule_type or "recurring").strip().lower()
    if schedule_type not in {"recurring", "once"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="scheduleType must be recurring or once")
    enabled_value = body.is_enabled if body.is_enabled is not None else body.enabled
    if enabled_value is None:
        enabled_value = True
    timezone_name = (body.timezone or "UTC").strip() or "UTC"
    cron_raw = body.cron_expression or body.cronExpression
    cron_value, next_run_at, run_at_iso = _resolve_schedule_timing(
        schedule_type=schedule_type,
        cron_expression=cron_raw,
        run_at=body.run_at,
        timezone_name=timezone_name,
        ends_at=body.ends_at,
        enabled=enabled_value,
    )
    created = create_workflow_schedule(
        client,
        org_id=org_id,
        workflow_id=str(workflow_id),
        cron_expression=cron_value,
        environment_name=environment_name,
        enabled=enabled_value,
        next_run_at=next_run_at,
        created_by=_user["user_id"],
        timezone_name=timezone_name,
        schedule_type=schedule_type,
        run_at=run_at_iso,
        name=(body.name or None),
        ends_at=body.ends_at,
    )
    return _serialize_workflow_schedule(created)


@router.patch("/schedules/{schedule_id}")
async def update_workflow_schedule_route(
    schedule_id: UUID,
    body: ScheduleUpdateRequest,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    client = get_supabase_client(settings)
    schedule = get_workflow_schedule(client, org_id, str(schedule_id), environment_name)
    if not schedule:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    schedule_type = str(
        body.schedule_type or schedule.get("schedule_type") or "recurring"
    ).strip().lower()
    if schedule_type not in {"recurring", "once"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="scheduleType must be recurring or once")
    timezone_name = (
        body.timezone
        if body.timezone is not None
        else str(schedule.get("timezone") or "UTC")
    ).strip() or "UTC"
    cron_expression = body.cron_expression or body.cronExpression or schedule.get("cron_expression")
    run_at = body.run_at if body.run_at is not None else schedule.get("run_at")
    ends_at = body.ends_at if body.ends_at is not None else schedule.get("ends_at")
    enabled_value = body.is_enabled if body.is_enabled is not None else body.enabled
    if enabled_value is None:
        enabled_value = bool(schedule.get("is_enabled", schedule.get("enabled", True)))

    timing_touched = any(
        [
            body.cron_expression is not None,
            body.cronExpression is not None,
            body.schedule_type is not None,
            body.run_at is not None,
            body.timezone is not None,
            body.ends_at is not None,
            body.enabled is not None,
            body.is_enabled is not None,
        ]
    )
    clear_next = False
    next_run_at = schedule.get("next_run_at")
    run_at_iso = schedule.get("run_at")
    if timing_touched:
        cron_expression, next_run_at, run_at_iso = _resolve_schedule_timing(
            schedule_type=schedule_type,
            cron_expression=cron_expression,
            run_at=run_at,
            timezone_name=timezone_name,
            ends_at=ends_at,
            enabled=enabled_value,
        )
        clear_next = next_run_at is None

    updated = update_workflow_schedule(
        client,
        org_id=org_id,
        schedule_id=str(schedule_id),
        environment_name=environment_name,
        cron_expression=cron_expression if timing_touched else None,
        enabled=enabled_value if (body.enabled is not None or body.is_enabled is not None) else None,
        next_run_at=next_run_at,
        updated_by=_user["user_id"],
        timezone_name=timezone_name if body.timezone is not None or timing_touched else None,
        schedule_type=schedule_type if body.schedule_type is not None or timing_touched else None,
        run_at=run_at_iso if timing_touched else None,
        name=body.name,
        ends_at=body.ends_at if body.ends_at is not None else None,
        clear_next_run_at=clear_next,
        clear_run_at=timing_touched and schedule_type != "once",
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    return _serialize_workflow_schedule(updated)


@router.patch("/{workflow_id}/schedules/{schedule_id}")
async def update_workflow_schedule_alias(
    workflow_id: UUID,
    schedule_id: UUID,
    body: ScheduleUpdateRequest,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Alias for schedule updates scoped to workflow."""
    schedule = get_workflow_schedule(
        get_supabase_client(settings),
        _admin[1],
        str(schedule_id),
        environment_name,
    )
    if schedule and str(schedule.get("workflow_id")) != str(workflow_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Schedule does not belong to workflow")
    return await update_workflow_schedule_route(schedule_id, body, _admin, environment_name, settings)


@router.delete("/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow_schedule_route(
    schedule_id: UUID,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    _user, org_id = _admin
    client = get_supabase_client(settings)
    schedule = get_workflow_schedule(client, org_id, str(schedule_id), environment_name)
    if not schedule:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    removed = delete_workflow_schedule(client, org_id, str(schedule_id), environment_name)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    return None


@router.delete("/{workflow_id}/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow_schedule_alias(
    workflow_id: UUID,
    schedule_id: UUID,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    schedule = get_workflow_schedule(
        get_supabase_client(settings),
        _admin[1],
        str(schedule_id),
        environment_name,
    )
    if schedule and str(schedule.get("workflow_id")) != str(workflow_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Schedule does not belong to workflow")
    return await delete_workflow_schedule_route(schedule_id, _admin, environment_name, settings)


@router.post("/schedules/dispatch")
def dispatch_workflow_schedules(
    _admin: Annotated[tuple, Depends(require_admin)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    summary = dispatch_org_workflow_schedules(
        settings,
        org_id=org_id,
        environment_name=environment_name,
        actor_id=str(_user["user_id"]),
    )
    return {"dispatched": summary.get("outcomes", []), **summary}


@router.post("/runs/{run_id}/rollback")
async def rollback_run(
    run_id: UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    try:
        # Membership is checked live before the run lookup and the audit row (Nexus M3).
        get_user_role(client, org_id, current_user["user_id"])
    except PolicyResolutionError as e:
        _refuse_if_not_member(e)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Role validation failed") from e
    run = get_run_with_steps(client, org_id, str(run_id), environment_name)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    workflow_id = run.get("workflow_id")
    if not workflow_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Run missing workflow reference")
    base_params = run.get("parameters") or {}
    rollback_params = {**base_params, "rollback_of": str(run_id)}
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=current_user["user_id"],
        action="workflow.execute.rollback_requested",
        resource_type=RESOURCE_TYPE_WORKFLOW_RUN,
        resource_id=str(run_id),
        metadata={"workflow_id": str(workflow_id)},
    )
    return _execute_workflow_with_context(
        client=client,
        settings=settings,
        org_id=org_id,
        environment_name=environment_name,
        workflow_id=str(workflow_id),
        parameters=rollback_params,
        actor_id=current_user["user_id"],
        trigger_type="rollback",
        rollback_of_run_id=str(run_id),
    )


@router.post("/runs/{run_id}/compensate")
async def compensate_run(
    run_id: UUID,
    _admin: Annotated[tuple, Depends(_require_admin_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Run compensating tool actions recorded for a failed workflow run (STA-107).

    Compensations are external writes, so this takes the same authority as retry: a current
    admin of the org, read live from membership (``require_admin``), before the run is looked up.
    """
    current_user, org_id = _admin
    client = get_supabase_client(settings)
    run = get_run_with_steps(client, org_id, str(run_id), environment_name)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    from app.services.compensation_service import execute_compensations, notify_compensation_webhook

    summary = execute_compensations(
        client,
        settings,
        org_id=org_id,
        run_id=str(run_id),
        actor_id=current_user["user_id"],
        environment_name=environment_name,
    )
    if summary["compensated"] or summary["failed"]:
        notify_compensation_webhook(
            client,
            settings,
            org_id=org_id,
            run_id=str(run_id),
            actor_id=current_user["user_id"],
            summary=summary,
            environment_name=environment_name,
        )
    return summary


@asynccontextmanager
async def _decision_turn(org_id: str | None, run_id: UUID):
    """One decision at a time per run, so a rejection can't close a run an approval is starting. The run can be seen
    before its steps, charge and approval record are saved, so first let its workspace's start in progress finish."""
    async with turn(f"start:{org_id}"):
        pass

    def set_up() -> None:
        with _setting_up(org_id):
            pass
    await off_loop(set_up)
    async with turn(f"decide:{run_id}"):
        yield


class _ClaimedRun(NamedTuple):
    client: Any
    definition: dict[str, Any]
    parameters: dict[str, Any]
    environment: str
    objective_run: bool
    required: int
    approved_count: int


def _refuse_if_unpaid(client, org_id: str) -> None:
    """An approval releases work, so an unpaid workspace is refused before the decision is saved."""
    from app.billing.entitlement_service import assert_org_can_start_work

    assert_org_can_start_work(client, org_id)


def _step_decision_releases_work(run: dict, decision: str, route_node: str | None = None) -> bool:
    """Everything but a rejection does, and a rejection too if the step is set to carry on into a write after one."""
    from app.workflows.execution_engine_runtime import paused_gate_rejection_releases_write

    return decision != "rejected" or paused_gate_rejection_releases_write(run, route_node=route_node)


def _decide_approval(run_id: UUID, body: ApproveRejectRequest, current_user: dict, org_id: str | None,
                     environment_name: str, settings: Settings) -> dict | _ClaimedRun:
    """Record the decision and, if it is the last one needed, claim the run. Returns the answer, or the claimed run."""
    if settings.disable_execute:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Execute is disabled")
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    run_id_str = str(run_id)
    client = get_supabase_client(settings)
    require_feature(get_plan_for_org(client, org_id), "approvals")
    # Membership first, so a revoked member cannot probe whether a run exists.
    try:
        role = widen_to_member_role(get_user_role, client, org_id, current_user["user_id"])
    except PolicyResolutionError as e:
        _refuse_if_not_member(e)
        logger.error("approve_role_failure org_id=%s user_id=%s error=%s stop_condition", org_id, current_user["user_id"], e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Role validation failed",
        ) from e
    run = get_run_with_steps(client, org_id, run_id_str, environment_name)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    if run.get("trigger_type") == "webhook":
        from app.services.objective_ticket_trigger import require_ticket_link

        require_ticket_link(client, run)
    opportunity_params = run.get("parameters")
    opportunity_scope = opportunity_params.get("_core_opportunity_environment") if isinstance(opportunity_params, dict) else None
    if opportunity_scope:
        from app.services.objective_execution_scope import active_environment_id
        if (str(run.get("environment_id")) != str(opportunity_scope)
                or active_environment_id(client, org_id, environment_name) != opportunity_scope):
            raise HTTPException(status_code=409, detail="Opportunity workspace changed; a new handoff is required")
    if run.get("run_type") != RUN_TYPE_EXECUTE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Run is not an execute run",
        )
    if run.get("status") != RUN_STATUS_PENDING_APPROVAL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Run is not pending approval",
        )

    if not has_capability(client, org_id, role, "approve_writes"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=capability_denied_detail("approve_writes"),
        )
    from app.services import objective_review_eligibility as objective_review

    objective_run = objective_review.is_objective_run(run)
    opened_with = run.get("required_approvals") or 1
    run = _under_rules_now(client, org_id, run)
    if objective_run:
        # Scoped reviewer selection: the run's approver-role snapshot, a current
        # membership, and a reviewer distinct from the requester.
        reason = objective_review.reviewer_ineligibility(
            client, org_id, run, current_user["user_id"], has_capability=has_capability)
        if reason is not None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=objective_review.denied_detail(reason))
    else:
        _refuse_unless_run_approver(run, role)
    from app.services.interrupted_start_recovery import CLOSED, never_set_up, rejected_by

    if never_set_up(run, run.get("steps") or []):  # Its charge may never have been saved. It can still be rejected.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=CLOSED)
    _refuse_if_unpaid(client, org_id)  # Approving releases work. Rejecting stays open.
    if run["required_approvals"] > opened_with:  # More are needed now than when it was asked for. Never fewer.
        client.table("workflow_runs").update({"required_approvals": run["required_approvals"]}).eq("id", run_id_str).eq(
            "org_id", org_id).eq("status", RUN_STATUS_PENDING_APPROVAL).execute()
    try:
        insert_run_approval(
            client=client,
            run_id=run_id_str,
            org_id=org_id,
            approver_id=current_user["user_id"],
            status="approved",
            comment=body.comment,
        )
    except Exception as exc:
        if (getattr(exc, "code", None) == "23514"
                and getattr(exc, "message", None) == "Objective approval proposal superseded or scope changed"):
            raise HTTPException(status_code=409, detail="Objective approval proposal superseded or scope changed") from exc
        raise
    emit_execute_approval_recorded(client, org_id, current_user["user_id"], run_id_str, "approved")
    from app.services.approval_record_service import finalize_contract_approval

    # One person's decision isn't the effective approval: the queue's record says
    # "approved" only once the claim below is won, never over someone's rejection.
    try:
        from app.services.transparency_service import record_human_override

        record_human_override(
            client,
            org_id=org_id,
            actor_id=current_user["user_id"],
            decision="approved",
            comment=body.comment,
            workflow_run_id=run_id_str,
        )
    except Exception:
        pass
    approved_count, has_rejected = get_approval_counts(client, run_id_str)
    required = run.get("required_approvals") or 1
    hold_reason: dict[str, str] | None = None
    if not objective_run and not has_rejected and approved_count >= required > 1:
        # An earlier approval counts only while that person may still give it. Whoever asked for the run may be one of them here.
        approved_count = min(approved_count, objective_review.eligible_approval_count(
            client, org_id, {**run, "triggered_by": None}, has_capability=has_capability))
    if objective_run and not has_rejected:
        # Point-of-use eligibility: only approvals whose reviewers are still
        # eligible now count, and a prepared run must still match the current
        # Objective revision. Otherwise the step stays pending.
        approved_count = objective_review.eligible_approval_count(
            client, org_id, run, has_capability=has_capability)
        if approved_count >= required and not objective_review.objective_revision_current(client, org_id, run):
            hold_reason = {"code": "objective_revision_changed",
                           "message": "The Objective changed after this run was opened; its approvals no longer apply."}
    if has_rejected:
        from app.services.execution_outcome import VerifiedOutputRef, finalize_execution_outcome

        # Rejection decision audit (distinct from terminal cancelled fanout).
        emit_execute_rejected(client, org_id, current_user["user_id"], run_id_str)
        finalize_execution_outcome(
            client,
            org_id=org_id,
            status="cancelled",
            source="api",
            actor_id=current_user["user_id"],
            run_id=run_id_str,
            approval_status="rejected",
            error_summary="Run rejected during approval",
            verified_output=VerifiedOutputRef(
                summary="Run rejected",
                result_url=f"/runs/{run_id_str}",
                entity_type="workflow_run",
                entity_id=run_id_str,
            ),
            notification_title="Run rejected",
            notification_body="Approval rejected — run cancelled.",
            metadata={"path": "api_approve_has_rejected", "decision": "rejected"},
        )
        finalize_contract_approval(client, org_id=org_id, run_id=run_id_str, status="rejected",
                                   reviewed_by=rejected_by(client, run_id_str))
        return {
            "run_id": run_id_str,
            "status": "cancelled",
            "approval_status": "rejected",
            "required_approvals": required,
            "approvals_received": approved_count,
            "message": "Run rejected",
        }
    if approved_count >= required and hold_reason is None:
        definition = run.get("definition_snapshot") or {}
        external_step_types = {"slack_post_message", "email_send", "webhook_post"}
        has_external = any((s.get("type") or "").strip() in external_step_types for s in (definition.get("steps") or []))
        if settings.disable_execute:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Execute is disabled")
        if settings.disable_connectors and has_external:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Connectors are disabled")
        if objective_run:
            # Atomic point of use: eligibility, revision and claim in one transaction.
            atomic = objective_review.claim_objective_run(client, org_id, run)
            claimed = bool(atomic.get("claimed"))
            if not claimed and atomic.get("reason") != "not_pending":
                return {
                    "run_id": run_id_str,
                    "status": RUN_STATUS_PENDING_APPROVAL,
                    "approval_status": "pending_approval",
                    "required_approvals": required,
                    "approvals_received": atomic.get("eligible", approved_count),
                    "message": "Approval recorded",
                    "reason": objective_review.claim_hold_detail(str(atomic.get("reason") or "")),
                }
        else:
            try:
                claimed = try_mark_run_running(client, run_id_str, org_id)
            except Exception as exc:
                if (opportunity_scope and getattr(exc, "code", None) == "23514"
                        and getattr(exc, "message", None) == "opportunity workflow environment or approval changed"):
                    raise HTTPException(status_code=409, detail="Opportunity execution scope changed") from exc
                raise
        if not claimed:
            latest = get_run_with_steps(client, org_id, run_id_str, environment_name) or run
            return {
                "run_id": run_id_str,
                "status": latest.get("status"),
                "approval_status": latest.get("approval_status"),
                "required_approvals": required,
                "approvals_received": approved_count,
                "message": "Run already started or resolved",
            }
        finalize_contract_approval(
            client,
            org_id=org_id,
            run_id=run_id_str,
            status="approved",
            reviewed_by=current_user["user_id"],
        )
        emit_execute_approved(client, org_id, current_user["user_id"], run_id_str)
        emit_execute_started(client, org_id, current_user["user_id"], run_id_str)
        definition = run.get("definition_snapshot") or {}
        parameters = run.get("parameters") or {}
        run_environment = (run.get("environment") or "default").strip() or "default"
        return _ClaimedRun(client, definition, parameters, run_environment, objective_run, required, approved_count)
    pending: dict[str, Any] = {
        "run_id": run_id_str,
        "status": RUN_STATUS_PENDING_APPROVAL,
        "approval_status": "pending_approval",
        "required_approvals": required,
        "approvals_received": approved_count,
        "message": "Approval recorded",
    }
    if hold_reason is not None:
        pending["reason"] = hold_reason
    else:
        no_longer_waiting(client, org_id=org_id, entity_id=run_id_str, person=str(current_user["user_id"]))  # They have voted.
    return pending


@router.post("/runs/{run_id}/approve")
@to_the_end
async def approve_run(
    run_id: UUID,
    body: ApproveRejectRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    request: Request = None,
) -> dict:
    """Approve a pending execute run. Idempotent if already approved by this user."""
    async with _decision_turn(org_id, run_id):
        decided = await off_loop(_decide_approval, run_id, body, current_user, org_id, environment_name, settings)
    if isinstance(decided, dict):
        return decided
    client, definition, parameters, run_environment, objective_run, required, approved_count = decided
    run_id_str = str(run_id)
    # Run sync step engine off the event loop so gateway timeouts / F6 tasks
    # are not starved while agent/Clay steps execute (MSP asyncio hang class).
    research = None
    if objective_run and request is not None and run_environment == "staging":
        from app.services.objective_approved_research import observe_approved_goal_research
        from app.services.objective_public_research import qualified_reader

        reader = qualified_reader(request)
        if reader is not None or getattr(settings, "objective_source_research_qualification_enabled", False):
            try:
                research = await asyncio.to_thread(
                    observe_approved_goal_research, client, settings, org_id, run_environment,
                    run_id_str, current_user["user_id"], reader,
                )
            except Exception:
                logger.warning("objective_approved_research_unavailable")

    _final_status, step_rows, _, rate_limited = await asyncio.to_thread(
        execute_workflow_steps,
        settings,
        org_id,
        current_user["user_id"],
        run_id_str,
        definition,
        parameters,
        client,
        run_environment,
        True,
    )
    if rate_limited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
        )
    rag_failed = any(s.get("error_code") == ERROR_CODE_RAG_UNAVAILABLE for s in step_rows)
    if rag_failed:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Retrieval temporarily unavailable",
        )
    # Approval may be revoked or the run may be cancelled while the
    # executor owns the workflow. Return its persisted scoped settlement,
    # not the approval that was valid only at the start of execution.
    try:
        settled = await asyncio.to_thread(
            get_run_with_steps, client, org_id, run_id_str, environment_name,
        )
    except Exception:
        logger.warning("workflow_approval_settlement_read_unavailable run_id=%s", run_id_str)
        settled = None
    if not settled or not settled.get("status") or not settled.get("approval_status"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Workflow settlement could not be read from the canonical run",
        )
    return {
        "run_id": run_id_str,
        "status": settled["status"],
        "approval_status": settled["approval_status"],
        "required_approvals": required,
        "approvals_received": approved_count,
        "steps": [_step_to_out(s) for s in settled.get("steps", [])],
        **({"objectiveResearch": research} if research is not None else {}),
    }


def _reject_run(run_id: UUID, body: ApproveRejectRequest, current_user: dict, org_id: str | None,
                environment_name: str, settings: Settings) -> dict:
    """Reject a pending execute run."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    run_id_str = str(run_id)
    client = get_supabase_client(settings)
    require_feature(get_plan_for_org(client, org_id), "approvals")
    # Membership first, so a revoked member cannot probe whether a run exists.
    try:
        role = widen_to_member_role(get_user_role, client, org_id, current_user["user_id"])
    except PolicyResolutionError as e:
        _refuse_if_not_member(e)
        logger.error("reject_role_failure org_id=%s user_id=%s error=%s stop_condition", org_id, current_user["user_id"], e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Role validation failed",
        ) from e
    run = get_run_with_steps(client, org_id, run_id_str, environment_name)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    if run.get("trigger_type") == "webhook":
        from app.services.objective_ticket_trigger import require_ticket_link

        require_ticket_link(client, run)
    if run.get("run_type") != RUN_TYPE_EXECUTE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Run is not an execute run",
        )
    if run.get("status") != RUN_STATUS_PENDING_APPROVAL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Run is not pending approval",
        )

    if not has_capability(client, org_id, role, "approve_writes"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=capability_denied_detail("approve_writes"),
        )
    if not claim_run_rejection(client, run_id_str, org_id):  # Approved in another process since it was read.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This run was already started or decided.")
    try:
        insert_run_approval(
            client=client,
            run_id=run_id_str,
            org_id=org_id,
            approver_id=current_user["user_id"],
            status="rejected",
            comment=body.comment,
        )
    except Exception as exc:
        if (getattr(exc, "code", None) == "23514"
                and getattr(exc, "message", None) == "Objective approval proposal superseded or scope changed"):
            raise HTTPException(status_code=409, detail="Objective approval proposal superseded or scope changed") from exc
        raise
    from app.services.approval_record_service import finalize_contract_approval

    finalize_contract_approval(
        client,
        org_id=org_id,
        run_id=run_id_str,
        status="rejected",
        reviewed_by=current_user["user_id"],
    )
    from app.services.execution_outcome import VerifiedOutputRef, finalize_execution_outcome

    # Rejection decision audit (distinct from terminal cancelled fanout).
    emit_execute_rejected(client, org_id, current_user["user_id"], run_id_str, body.comment)
    finalize_execution_outcome(
        client,
        org_id=org_id,
        status="cancelled",
        source="api",
        actor_id=current_user["user_id"],
        run_id=run_id_str,
        approval_status="rejected",
        error_summary="Run rejected",
        verified_output=VerifiedOutputRef(
            summary="Run rejected",
            result_url=f"/runs/{run_id_str}",
            entity_type="workflow_run",
            entity_id=run_id_str,
        ),
        notification_title="Run rejected",
        notification_body=(body.comment or "Approval rejected — run cancelled.")[:2000],
        metadata={"path": "api_reject", "decision": "rejected"},
    )
    try:
        from app.services.transparency_service import record_human_override

        record_human_override(
            client,
            org_id=org_id,
            actor_id=current_user["user_id"],
            decision="rejected",
            comment=body.comment,
            workflow_run_id=run_id_str,
        )
    except Exception:
        pass
    return {
        "run_id": run_id_str,
        "status": "cancelled",
        "approval_status": "rejected",
        "message": "Run rejected",
    }


@router.post("/runs/{run_id}/reject")
@to_the_end
async def reject_run(
    run_id: UUID,
    body: ApproveRejectRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Reject a pending execute run."""
    async with _decision_turn(org_id, run_id):
        return await off_loop(_reject_run, run_id, body, current_user, org_id, environment_name, settings)


@router.post("/runs/{run_id}/resume")
def resume_graph_run(
    run_id: UUID,
    body: ResumeGraphRunRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Resume a graph run paused at an in-graph approval node."""
    if settings.disable_execute:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Execute is disabled")
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    run_id_str = str(run_id)
    client = get_supabase_client(settings)
    require_feature(get_plan_for_org(client, org_id), "approvals")
    # Membership first, so a revoked member cannot probe whether a run exists.
    try:
        role = widen_to_member_role(get_user_role, client, org_id, current_user["user_id"])
    except PolicyResolutionError as e:
        _refuse_if_not_member(e)
        logger.error(
            "resume_graph_role_failure org_id=%s user_id=%s error=%s stop_condition",
            org_id,
            current_user["user_id"],
            e,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Role validation failed",
        ) from e
    run = get_run_with_steps(client, org_id, run_id_str, environment_name)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    if run.get("run_type") != RUN_TYPE_EXECUTE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Run is not an execute run",
        )
    if run.get("status") != RUN_STATUS_AWAITING_APPROVAL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Run is not awaiting in-graph approval",
        )

    if not has_capability(client, org_id, role, "approve_writes"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=capability_denied_detail("approve_writes"),
        )

    decided = str(body.decision or "").lower()
    _refuse_unless_run_approver(_under_rules_now(client, org_id, run), role, only_stops=not _step_decision_releases_work(run, decided))

    if decided not in {"approved", "rejected"}:
        # Expiry is the system's alone (Nexus 7676939960, N2): it revokes an Objective's consent.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="decision must be approved or rejected")
    _refuse_requester_write_approval(run, current_user["user_id"], decision=str(body.decision).lower())
    if _step_decision_releases_work(run, str(body.decision).lower()):
        _refuse_if_unpaid(client, org_id)

    from app.workflows.execution_engine import GraphValidationError, resume_workflow_graph

    try:
        final_status, step_rows, _, rate_limited = resume_workflow_graph(
            settings=settings,
            org_id=org_id,
            user_id=current_user["user_id"],
            run_id=run_id_str,
            decision=body.decision,
            client=client,
            environment_name=environment_name,
            comment=body.comment,
            **({"target_confirmation": body.target_confirmation} if body.target_confirmation is not None else {}),
        )
    except GraphValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if rate_limited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
        )
    rag_failed = any(s.get("error_code") == ERROR_CODE_RAG_UNAVAILABLE for s in step_rows)
    if rag_failed:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Retrieval temporarily unavailable",
        )
    return {
        "run_id": run_id_str,
        "status": final_status,
        "steps": [_step_to_out(s) for s in step_rows],
    }


def _require_graph_approval_admin(
    client: Any,
    org_id: str,
    user_id: str,
    settings: Settings,
) -> str:
    require_feature(get_plan_for_org(client, org_id), "approvals")
    try:
        role = widen_to_member_role(get_user_role, client, org_id, user_id)
    except PolicyResolutionError as e:
        _refuse_if_not_member(e)
        logger.error(
            "approval_batch_role_failure org_id=%s user_id=%s error=%s stop_condition",
            org_id,
            user_id,
            e,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Role validation failed",
        ) from e

    if not has_capability(client, org_id, role, "approve_writes"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=capability_denied_detail("approve_writes"),
        )
    return role


def _predicted_batch_decision(batch: dict, decisions: list) -> tuple[str | None, str | None]:
    """What resuming would do once these item decisions are applied: ``approved``, ``rejected``,
    ``partial`` (with the route node a rejected item names), or None while items stay pending."""
    status_by_key = {str(item.get("item_key")): str(item.get("status") or "pending")
                     for item in (batch.get("items") or []) if isinstance(item, dict)}
    routes = {str(item.get("item_key")): str(item.get("route_to_node_id") or item.get("source_node_id") or "")
              for item in (batch.get("items") or []) if isinstance(item, dict)}
    for d in decisions:
        status_by_key[str(d.item_key)] = str(getattr(d, "decision", "") or "").lower()
        if getattr(d, "route_to_node_id", None):
            # A decision may name its own route; applying it stores that route on the item.
            routes[str(d.item_key)] = str(d.route_to_node_id)
    states = set(status_by_key.values())
    if not states or "pending" in states or not states <= {"approved", "rejected"}:
        return None, None
    if states == {"approved"}:
        return "approved", None
    if states == {"rejected"}:
        return "rejected", None
    route = next((routes[k] for k, v in status_by_key.items() if v == "rejected" and routes.get(k)), None)
    return "partial", route


def _refuse_requester_write_approval(run: dict, user_id: str | None, item_keys: list[str] | None = None, *,
                                     decision: str = "approved", route_node: str | None = None) -> None:
    """The separate-reviewer rule at mid-run gates (owner, #638 7682337319).

    On a governed Objective run, the requester may consent to read-only work continuing, but a
    requester decision may never release a write, whatever the requester's role:
    - ``approved``: refused when resuming past the gate releases a consequential step;
    - ``rejected``: refused when the rejection still continues the run into one (``skip``) or
      reruns one (``route_upstream``);
    - ``partial``: a batch decision that reruns from the route node, judged the same way.
    Rejecting a ``fail_workflow`` gate stays allowed. Unreadable state counts as a write.
    """
    from app.services import objective_review_eligibility as objective_review
    from app.workflows.execution_engine_runtime import (
        paused_gate_rejection_releases_write,
        paused_gate_releases_write,
    )

    if not objective_review.is_objective_run(run):
        return
    if str(user_id or "").strip() != str(run.get("triggered_by") or "").strip():
        return
    if decision == "approved":
        releases = paused_gate_releases_write(run)
    elif decision in {"rejected", "partial"}:
        releases = paused_gate_rejection_releases_write(run, route_node=route_node, partial=decision == "partial")
    else:
        releases = True
    if not releases:
        return
    detail = objective_review.denied_detail("requester")
    if item_keys:
        detail = {**detail, "items": sorted(item_keys)}
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _under_rules_now(client: Any, org_id: str, run: dict) -> dict:
    """The run under the stricter of the approval rules it was opened with and today's."""
    from app.services.run_dispatch_authority import under_rules_now

    try:
        return under_rules_now(client, org_id, run)
    except Exception as exc:
        logger.warning("approval_rules_unreadable run_id=%s error=%s", run.get("id"), type(exc).__name__)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="The workspace's approval rules couldn't be checked. Nothing was decided. Try again.") from exc


def _refuse_unless_run_approver(run: dict, role: str | None, *, only_stops: bool = False) -> None:
    """The shared approver rule (owner ruling, #638 7681355679), after membership and approve_writes. only_stops: a rejection after
    which no write is released."""
    from app.services import run_approver_rules

    may = run_approver_rules.role_may_reject if only_stops else run_approver_rules.role_may_approve
    if not may(run, role):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=run_approver_rules.denied_detail())


@router.get("/runs/{run_id}/approval-batch")
def get_run_approval_batch(
    run_id: UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Fetch the active batch approval gate for a paused graph run (STA-290)."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = get_supabase_client(settings)
    _require_graph_approval_admin(client, org_id, current_user["user_id"], settings)
    run_id_str = str(run_id)
    run = get_run_with_steps(client, org_id, run_id_str, environment_name)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    if run.get("status") != RUN_STATUS_AWAITING_APPROVAL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Run is not awaiting in-graph approval",
        )
    from app.workflows.approval_batch_service import get_active_batch_for_run, normalize_batch_for_api

    batch = get_active_batch_for_run(client, org_id, run_id_str)
    if not batch:
        return {"batch": None}
    return {"batch": normalize_batch_for_api(batch)}


@router.post("/runs/{run_id}/approval-batch/decide")
def decide_run_approval_batch(
    run_id: UUID,
    body: ApprovalBatchDecideRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Apply per-item batch approval decisions and optionally resume the run (STA-290)."""
    if settings.disable_execute:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Execute is disabled")
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = get_supabase_client(settings)
    role = _require_graph_approval_admin(client, org_id, current_user["user_id"], settings)
    run_id_str = str(run_id)
    run = get_run_with_steps(client, org_id, run_id_str, environment_name)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    if run.get("status") != RUN_STATUS_AWAITING_APPROVAL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Run is not awaiting in-graph approval",
        )
    under_rules = _under_rules_now(client, org_id, run)
    # Before anything of the batch is read. If rejecting its items would let the run go on, that is checked below.
    _refuse_unless_run_approver(under_rules, role, only_stops=not any(str(d.decision or "").lower() == "approved" for d in body.decisions))

    from app.workflows.approval_batch_service import (
        ApprovalBatchError,
        apply_batch_decisions,
        get_active_batch_for_run,
        normalize_batch_for_api,
        summarize_batch_items,
    )
    from app.workflows.execution_engine import GraphValidationError, resolve_approval_batch_and_resume

    batch = get_active_batch_for_run(client, org_id, run_id_str)
    if not batch:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No active approval batch for run")
    if not body.decisions:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="At least one item decision is required")
    approved_keys = [
        str(d.item_key) for d in body.decisions if str(getattr(d, "decision", "") or "").lower() == "approved"]
    rejected_keys = [
        str(d.item_key) for d in body.decisions if str(getattr(d, "decision", "") or "").lower() == "rejected"]
    # Refused before any decision is applied. An approved item is judged as approving the gate.
    # A call that resumes is judged by what resuming would then do, from every recorded item
    # state plus this call's decisions, whatever this call decides itself (Nexus 7683183061 M1,
    # 7683618325 F2, 7683740731): all approved releases the gate, all rejected follows
    # on_reject, a mix reruns from the route node. A requester's rejection that leaves items
    # pending, or does not resume, releases nothing and is recorded.
    if approved_keys:
        _refuse_requester_write_approval(run, current_user["user_id"], approved_keys)
    if body.resume:
        outcome, route = _predicted_batch_decision(batch, body.decisions)
        if outcome is not None:
            if _step_decision_releases_work(run, outcome, route):
                _refuse_unless_run_approver(under_rules, role)
            _refuse_requester_write_approval(run, current_user["user_id"], approved_keys + rejected_keys,
                                             decision=outcome, route_node=route)
    if approved_keys or (body.resume and outcome is not None and _step_decision_releases_work(run, outcome, route)):
        _refuse_if_unpaid(client, org_id)

    try:
        updated = apply_batch_decisions(
            client,
            batch_id=str(batch["id"]),
            org_id=org_id,
            actor_id=current_user["user_id"],
            decisions=[decision.model_dump(by_alias=False) for decision in body.decisions],
        )
    except ApprovalBatchError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    for decided, keys in (("approved", approved_keys), ("rejected", rejected_keys)):
        if keys:  # Each call records who decided which items, whether or not the run goes on now.
            said = "; ".join(dict.fromkeys(d.comment.strip() for d in body.decisions if d.comment and d.comment.strip() and str(d.item_key) in keys))
            emit_step_decision(client, org_id, current_user["user_id"], run_id_str, str(batch.get("node_id") or ""), decided, said, items=keys)
    summary = summarize_batch_items(updated.get("items") or [])
    response: dict[str, Any] = {
        "batch": normalize_batch_for_api(updated),
        "summary": {
            "allApproved": summary["all_approved"],
            "allRejected": summary["all_rejected"],
            "hasPartial": summary["has_partial"],
            "pendingCount": len(summary["pending"]),
        },
    }
    if not body.resume or summary["pending"]:
        return response

    try:
        final_status, step_rows, _, rate_limited = resolve_approval_batch_and_resume(
            settings=settings,
            org_id=org_id,
            user_id=current_user["user_id"],
            run_id=run_id_str,
            batch_id=str(batch["id"]),
            client=client,
            environment_name=environment_name,
            # This request decided the last pending item, so the batch it resumes is resolved.
            resolved_in_this_request=str(updated.get("status") or "") == "resolved",
            **({"target_confirmation": body.target_confirmation} if body.target_confirmation is not None else {}),
        )
    except GraphValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if rate_limited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
        )
    response.update(
        {
            "run_id": run_id_str,
            "status": final_status,
            "steps": [_step_to_out(s) for s in step_rows],
        }
    )
    return response


@router.get("/approvals/pending")
async def list_pending_approvals(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """List pending execute approvals for org + environment."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = get_supabase_client(settings)
    require_feature(get_plan_for_org(client, org_id), "versioning")
    r = (
        client.table("workflow_runs")
        .select("id, workflow_id, created_at, required_approvals, trigger_type, triggered_by, environment_id, parameters")
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .eq("run_type", RUN_TYPE_EXECUTE)
        .eq("status", RUN_STATUS_PENDING_APPROVAL)
        .eq("approval_status", RUN_STATUS_PENDING_APPROVAL)
        .order("created_at", desc=True)
        .execute()
    )
    from app.services.objective_ticket_trigger import visible_approval_runs

    runs = visible_approval_runs(client, org_id, environment_name, list(r.data or []))
    workflow_ids = [str(run["workflow_id"]) for run in runs if run.get("workflow_id")]
    workflow_names: dict[str, str] = {}
    if workflow_ids:
        wf = (
            client.table("workflow_defs")
            .select("id, name")
            .eq("org_id", org_id)
            .in_("id", workflow_ids)
            .execute()
        )
        workflow_names = {str(w["id"]): w.get("name") or "" for w in (wf.data or [])}
    items = []
    for run in runs:
        run_id = str(run["id"])
        approved_count, _ = get_approval_counts(client, run_id)
        items.append(
            {
                "run_id": run_id,
                "workflow_id": str(run["workflow_id"]) if run.get("workflow_id") else None,
                "workflow_name": workflow_names.get(str(run.get("workflow_id")) or "", "") or None,
                "created_at": run.get("created_at"),
                "required_approvals": run.get("required_approvals") or 0,
                "approvals_received": approved_count,
            }
        )
    return {"items": items}


@approvals_router.get("/pending")
async def list_pending_approvals_alias(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    require_feature(get_plan_for_org(client, org_id), "approvals")
    return await list_pending_approvals(_user, org_id, environment_name, settings)


@approvals_router.get("")
def list_approvals_alias(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    status: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    type: str | None = Query(default=None),
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    from app.core.asked_once import asked_once

    with asked_once():
        return _approvals_page(_user, org_id, environment_name, settings, status, priority, type)


def _approvals_page(
    _user: dict, org_id: str, environment_name: str, settings: Settings, status: str | None, priority: str | None, type: str | None,
) -> dict:
    from app.services.approvals_page import (
        APPROVAL_COLUMNS, CHAT_TYPES, EXTENSION_TYPES, SHOWN, paused_partway, queued_writes, workspace_facts,
    )

    client = get_supabase_client(settings)
    facts = workspace_facts(client, org_id, _user.get("user_id"))
    require_feature(get_plan_for_org(client, org_id, billing=facts["billing"], overrides=facts["overrides"]) if facts
                    else get_plan_for_org(client, org_id), "approvals")

    def _parse_time(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None

    from app.services.org_approval_rules import load_rules_and_timezone, sla_deadline

    approval_rules, org_tz, custom_sla = load_rules_and_timezone(client, org_id, facts and facts["settings"])

    def _sla_fields(created_at: str | None, pri: str) -> dict[str, object]:
        started = _parse_time(created_at)
        if not started:
            return {"sla_deadline": None, "sla_minutes_remaining": None, "sla_breached": False}
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        if custom_sla:
            # Settings > Human in the loop > Decision SLA, in the org's time zone.
            deadline = sla_deadline(started, approval_rules, org_tz)
            sla_minutes = max(1, int((deadline - started).total_seconds() // 60))
        else:
            sla_minutes = (
                settings.approval_sla_minutes_high if pri == "high" else settings.approval_sla_minutes_medium
            )
            deadline = started + timedelta(minutes=max(1, sla_minutes))
        remaining = (deadline - datetime.now(timezone.utc)).total_seconds() / 60.0
        return {
            "sla_deadline": deadline.isoformat(),
            "sla_minutes_remaining": max(0, round(remaining, 1)),
            "sla_breached": remaining < 0,
            "sla_minutes": max(1, sla_minutes),
        }

    q = (
        client.table("workflow_runs")
        .select(
            "id, workflow_id, created_at, required_approvals, approval_status, triggered_by, "
            "trigger_type, environment_id, parameters, definition_snapshot, org_id, status, approver_roles"
        )
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .eq("run_type", RUN_TYPE_EXECUTE)
    )
    # status=history → approved/rejected (past). Default remains pending-only.
    history_mode = str(status or "").lower() in {"history", "past", "resolved", "all"}
    if history_mode:
        q = q.in_("approval_status", ["approved", "rejected"])
    elif status:
        q = q.eq("approval_status", status)
        if status == RUN_STATUS_PENDING_APPROVAL:
            q = q.eq("status", RUN_STATUS_PENDING_APPROVAL)
    else:
        # Requests first ("pending…" sorts after "awaiting…" and "approved"), so paused runs never push one off the list.
        q = (q.in_("status", [RUN_STATUS_PENDING_APPROVAL, RUN_STATUS_AWAITING_APPROVAL])
             .order("status", desc=True).order("approval_status", desc=True, nullsfirst=False))
    q = q.order("created_at", desc=True)
    from app.services.objective_ticket_trigger import visible_approval_runs

    runs = visible_approval_runs(client, org_id, environment_name, list(q.limit(100).execute().data or []))
    workflow_ids = [str(run["workflow_id"]) for run in runs if run.get("workflow_id")]
    workflow_names: dict[str, str] = {}
    if workflow_ids:
        wf = (
            client.table("workflow_defs")
            .select("id, name")
            .eq("org_id", org_id)
            .in_("id", workflow_ids)
            .execute()
        )
        workflow_names = {str(w["id"]): w.get("name") or "" for w in (wf.data or [])}
    paused = []
    if not history_mode and not status:
        # One question for both: runs waiting to start, and runs that stopped partway for a decision.
        paused = paused_partway([r for r in runs if r.get("status") == RUN_STATUS_AWAITING_APPROVAL], workflow_names)
        runs = [r for r in runs if r.get("status") == RUN_STATUS_PENDING_APPROVAL and r.get("approval_status") == RUN_STATUS_PENDING_APPROVAL]
    user_ids = {
        str(run.get("triggered_by"))
        for run in runs
        if run.get("triggered_by")
    }
    from app.services.decision_queue_enrichment import member_labels

    user_labels: dict[str, str] = {}
    if user_ids:
        user_labels.update(member_labels(client, user_ids))
    from app.services.objective_review_eligibility import outdated_runs, viewer_can_approve_listed

    viewer_may_approve = viewer_can_approve_listed(client, org_id, runs, _user.get("user_id"),
                                                 (facts["role"], facts["settings"]) if facts else None)
    outdated = outdated_runs(client, org_id, runs)
    approvals = []
    run_meta: dict[str, dict[str, object]] = {}
    for run in runs:
        required = run.get("required_approvals") or 0
        pri = "high" if required >= 2 else "medium"
        if priority and pri != priority:
            continue
        if type and type != "workflow":
            continue
        sla = _sla_fields(run.get("created_at"), pri)
        workflow_id = str(run.get("workflow_id")) if run.get("workflow_id") else None
        params = run.get("parameters") if isinstance(run.get("parameters"), dict) else {}
        snapshot = (
            run.get("definition_snapshot")
            if isinstance(run.get("definition_snapshot"), dict)
            else {}
        )
        chat_label = (
            str(params.get("label") or snapshot.get("name") or "").strip()
            if params.get("source") == "chat_orchestration" or snapshot.get("source") == "chat_orchestration"
            else ""
        )
        workflow_name = (
            chat_label
            or workflow_names.get(str(run.get("workflow_id") or ""), "")
            or "Workflow approval"
        )
        triggered_by = str(run.get("triggered_by") or "")
        run_status = str(run.get("approval_status") or "pending")
        # Normalize pending_approval → pending for the Decision Queue UI.
        if run_status == RUN_STATUS_PENDING_APPROVAL:
            run_status = "pending"
        approvals.append(
            {
                "id": str(run["id"]),
                "title": workflow_name,
                "description": (
                    "Chat orchestration plan"
                    if chat_label
                    else "Workflow execution approval"
                ),
                "type": "connector" if chat_label else "workflow",
                "priority": pri,
                "status": run_status,
                "gate_type": "chat_orchestration_plan" if chat_label else "execute",
                "requested_by": triggered_by,
                # A person whose name isn't on file is still a person, never "System".
                "requested_by_name": user_labels.get(triggered_by, "A teammate" if triggered_by else "System"),
                "requested_at": run.get("created_at"),
                # Wording and controls only; the approve endpoint decides. None when it isn't known.
                "viewer_can_approve": viewer_may_approve.get(str(run["id"])),
                # The Goal's plan changed since: approving is recorded but can't start this run.
                "plan_changed": str(run["id"]) in outdated,
                "reviewed_by": triggered_by if run_status == "approved" and chat_label else None,
                "reviewed_by_name": (
                    user_labels.get(triggered_by)
                    if run_status == "approved" and chat_label
                    else None
                ),
                "reviewed_at": run.get("created_at") if run_status != "pending" else None,
                "context": {
                    "workflow_id": workflow_id,
                    "workflow_name": workflow_name,
                    "entity": workflow_name,
                    "action": "Execute chat plan" if chat_label else "Execute workflow",
                    "run_id": str(run["id"]),
                    "conversation_id": params.get("conversation_id"),
                    "goal_id": _goal_id(params),
                },
                # Raw request shown behind "View raw request": the run's own parameters.
                "request": params,
                "required_approvals": required,
                "environment": environment_name,
                "sla_deadline": sla["sla_deadline"],
                "sla_minutes_remaining": sla["sla_minutes_remaining"],
                "sla_breached": sla["sla_breached"],
                "sla_minutes": sla["sla_minutes"],
            }
        )
        run_meta[str(run["id"])] = {
            "workflow_id": workflow_id,
            "required_approvals": required,
            "definition_snapshot": snapshot,
        }
    # Chat connector writes queued for org admins (not workflow_runs).
    if not type or type in {"connector", "connector_chat", "mcp_tool"}:
        def _writes(types: list[str], most: int) -> Any:
            waiting = (client.table("approvals").select(APPROVAL_COLUMNS).eq("org_id", org_id)
                       .in_("type", types).order("requested_at", desc=True).limit(most))
            if history_mode:
                waiting = waiting.in_("status", ["approved", "rejected"])
            elif not status or status in {RUN_STATUS_PENDING_APPROVAL, "pending"}:
                waiting = waiting.eq("status", "pending")
            else:
                waiting = waiting.eq("status", status)
            return waiting.execute().data

        chat_rows = queued_writes(_writes) if facts else None
        if chat_rows is None:
            try:
                chat_rows = _writes(list(CHAT_TYPES), SHOWN) or []
            except Exception:  # noqa: BLE001
                chat_rows = []
            # Browser-extension writes share this queue: approvable here or from the overlay.
            try:
                ext_rows = _writes(list(EXTENSION_TYPES), SHOWN)
                if isinstance(ext_rows, list) and isinstance(chat_rows, list):
                    chat_rows = chat_rows + ext_rows
            except Exception:  # noqa: BLE001
                pass
        chat_requesters = {
            str(row.get("requested_by"))
            for row in chat_rows
            if row.get("requested_by")
        } | {
            str(row.get("reviewed_by"))
            for row in chat_rows
            if row.get("reviewed_by")
        }
        user_labels.update(member_labels(client, chat_requesters - user_ids))
        for row in chat_rows:
            pri = str(row.get("priority") or "medium")
            if priority and pri != priority:
                continue
            row_status = str(row.get("status") or "pending")
            if (
                not history_mode
                and status
                and row_status != status
                and status not in {RUN_STATUS_PENDING_APPROVAL, "pending"}
            ):
                continue
            ctx = row.get("context") if isinstance(row.get("context"), dict) else {}
            sla = _sla_fields(row.get("requested_at"), pri)
            triggered_by = str(row.get("requested_by") or "")
            reviewed_by = str(row.get("reviewed_by") or "") or None
            run_link = str(row.get("run_id") or ctx.get("run_id") or "")
            approvals.append(
                {
                    "id": str(row["id"]),
                    "title": row.get("title") or "Chat connector write",
                    "description": row.get("description") or "Chat write awaiting approval",
                    "type": "connector",
                    "priority": pri,
                    "status": row_status,
                    "gate_type": str(ctx.get("gate_type") or "chat_connector_write"),
                    "requested_by": triggered_by,
                    "requested_by_name": user_labels.get(triggered_by, "Member"),
                    "requested_at": row.get("requested_at"),
                    "reviewed_by": reviewed_by,
                    "reviewed_by_name": user_labels.get(reviewed_by) if reviewed_by else None,
                    "reviewed_at": row.get("reviewed_at"),
                    "context": {
                        # The extension's one-time confirm token never leaves the server.
                        **{k: v for k, v in ctx.items() if k != "confirmation_token"},
                        "entity": ctx.get("entity") or ctx.get("integration") or "Connector",
                        "action": ctx.get("action") or ctx.get("invoke_action") or ctx.get("label") or "Execute write",
                        "approval_id": str(row["id"]),
                        **({"args": safe_normalize_stored_dict(ctx, key="parameters"),
                            "tool": ctx.get("tool_name"),
                            "entity": ctx.get("server_name") or "MCP server",
                            "action": ctx.get("tool_name") or "MCP write"}
                           if row.get("type") == "mcp_tool" else {}),
                        "conversation_id": ctx.get("conversation_id"),
                        "run_id": run_link or ctx.get("run_id"),
                    },
                    # MCP requests aren't kept per environment.
                    "environment": environment_name if row.get("type") == "mcp_tool"
                    else normalize_environment_name(ctx.get("environment_name")),
                    "sla_deadline": sla["sla_deadline"],
                    "sla_minutes_remaining": sla["sla_minutes_remaining"],
                    "sla_breached": sla["sla_breached"],
                    "sla_minutes": sla["sla_minutes"],
                }
            )

    # Prefer the workflow-run row when a chat approval also stamps the same run_id.
    seen_run_ids = {
        str((item.get("context") or {}).get("run_id") or item.get("id") or "")
        for item in approvals
        if item.get("gate_type") in {"execute", "chat_orchestration_plan"}
    }
    if seen_run_ids:
        approvals = [
            item
            for item in approvals
            if not (
                item.get("gate_type") == "chat_connector_write"
                and str((item.get("context") or {}).get("run_id") or "") in seen_run_ids
            )
        ]

    approvals.sort(key=lambda item: item["requested_at"] or "", reverse=True)
    approvals.sort(key=lambda item: 0 if item["priority"] == "high" else 1)
    from app.services.decision_queue_actions import apply_states, load_states, state_user_ids
    from app.services.decision_queue_enrichment import enrich_decision_queue

    queue_states = load_states(client, org_id, [str(item.get("id") or "") for item in approvals])
    user_labels.update(member_labels(client, state_user_ids(queue_states) - set(user_labels)))
    apply_states(approvals, queue_states, user_labels)
    enrich_decision_queue(client, org_id, approvals, run_meta=run_meta, user_labels=user_labels,
                          policies=facts and facts["policies"])
    return {"approvals": approvals, **({"paused_runs": paused} if paused else {})}


def _goal_id(params: dict) -> str | None:
    """The Goal a governed run acts for, so its screens can link back to it."""
    play = params.get("play") if isinstance(params.get("play"), dict) else {}
    return str(play["objective_id"]) if params.get("_core_objective_environment") and play.get("objective_id") else None


def _member_label(client, user_id: str) -> str | None:
    """Display name for a member: full name, else a name from the email."""
    from app.services.decision_queue_enrichment import member_labels

    return member_labels(client, {user_id}).get(str(user_id))


class EditApprovalRequest(BaseModel):
    parameters: dict


class SnoozeApprovalRequest(BaseModel):
    until: datetime | None = Field(default=None, description="When it returns to the queue; null brings it back now")


class DelegateApprovalRequest(BaseModel):
    user_id: str = Field(..., alias="userId")
    note: str | None = Field(default=None, max_length=500)

    model_config = {"populate_by_name": True}


def _queue_action_context(org_id: str | None, settings: Settings):
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    require_feature(get_plan_for_org(client, org_id), "approvals")
    return client


@approvals_router.get("/delegates")
def list_approval_delegates(
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Teammates a request can be handed to: members whose role can approve writes."""
    client = _queue_action_context(org_id, settings)
    members = (
        client.table("organization_members").select("user_id, role").eq("org_id", org_id).execute().data or []
    )
    me = str(current_user.get("user_id") or "")
    people = []
    for member in members:
        uid = str(member.get("user_id") or "")
        if not uid or uid == me or not has_capability(client, org_id, member.get("role"), "approve_writes"):
            continue
        people.append({"id": uid, "name": _member_label(client, uid) or "Member", "role": member.get("role")})
    people.sort(key=lambda p: p["name"].lower())
    return {"delegates": people}


@approvals_router.post("/{approval_id}/edit")
def edit_approval_request(
    approval_id: UUID,
    body: EditApprovalRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Edit a pending request's arguments; approving it afterwards runs the edited version."""
    from app.services.decision_queue_actions import edit_request

    client = _queue_action_context(org_id, settings)
    return edit_request(
        client,
        settings,
        org_id=org_id,
        environment_name=environment_name,
        approval_id=str(approval_id),
        user_id=str(current_user.get("user_id") or ""),
        parameters=body.parameters,
    )


@approvals_router.post("/{approval_id}/snooze")
def snooze_approval_request(
    approval_id: UUID,
    body: SnoozeApprovalRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    from app.services.decision_queue_actions import snooze_request

    client = _queue_action_context(org_id, settings)
    return snooze_request(
        client,
        org_id=org_id,
        environment_name=environment_name,
        approval_id=str(approval_id),
        user_id=str(current_user.get("user_id") or ""),
        until=body.until,
    )


@approvals_router.post("/{approval_id}/delegate")
def delegate_approval_request(
    approval_id: UUID,
    body: DelegateApprovalRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    from app.services.decision_queue_actions import delegate_request

    client = _queue_action_context(org_id, settings)
    return delegate_request(
        client,
        org_id=org_id,
        environment_name=environment_name,
        approval_id=str(approval_id),
        user_id=str(current_user.get("user_id") or ""),
        delegate_to=body.user_id,
        note=body.note,
    )


def _chat_approval_rows(client, org_id: str, approval_id: str, fields: str) -> list[dict]:
    """The approval if it was asked for in chat; those share the workflow runs' URL. Checks the plan first."""
    require_feature(get_plan_for_org(client, org_id), "approvals")
    try:
        return (
            client.table("approvals")
            .select(fields)
            .eq("id", approval_id)
            .eq("org_id", org_id)
            .limit(1)
            .execute()
            .data
            or []
        )
    except Exception:  # noqa: BLE001 — workflow-run mocks may not expose approvals table
        return []


def _decide_extension_approval_or_none(
    client,
    settings: Settings,
    *,
    org_id: str,
    approval_id: str,
    current_user: dict,
    environment_name: str,
    approve: bool,
) -> dict | None:
    """Route a browser-extension approval through the shared queue; None when it is not one."""
    from app.services.extension_bridge_service import EXTENSION_APPROVAL_TYPES, decide_extension_approval

    try:
        rows = (
            client.table("approvals")
            .select("id, type")
            .eq("id", approval_id)
            .eq("org_id", org_id)
            .limit(1)
            .execute()
            .data
            or []
        )
    except Exception:  # noqa: BLE001 — workflow-run mocks may not expose approvals table
        return None
    if not isinstance(rows, list) or not rows or str(rows[0].get("type") or "") not in EXTENSION_APPROVAL_TYPES:
        return None
    from app.auth.platform_admin import is_org_admin_role
    from app.services.tool_types import ToolContext
    from app.workflows.policy import PolicyResolutionError, get_user_role

    reviewer_id = str(current_user.get("user_id") or "")
    try:
        is_admin = is_org_admin_role(get_user_role(client, org_id, reviewer_id))
    except PolicyResolutionError as e:
        # A revoked member is refused, never downgraded to a non-admin reviewer (Nexus M1):
        # as the proposer they could otherwise still run their own write.
        _refuse_if_not_member(e)
        is_admin = False
    ctx = ToolContext(
        settings=settings, client=client, org_id=org_id, actor_id=reviewer_id, environment_name=environment_name
    )
    try:
        return decide_extension_approval(
            ctx,
            org_id=org_id,
            approval_id=approval_id,
            reviewer_id=reviewer_id,
            reviewer_is_admin=is_admin,
            approve=approve,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@approvals_router.post("/{run_id}/approve")
async def approve_run_alias(
    run_id: UUID,
    body: ApproveRejectRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    request: Request = None,
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    # Chat connector_chat approvals use the same /approve URL shape as workflow runs.
    chat_rows = await off_loop(
        _chat_approval_rows, client, org_id, str(run_id), "id, type, status, context, requested_by, reviewed_at")
    if chat_rows and str(chat_rows[0].get("type") or "") == "mcp_tool":
        from app.services.mcp_approval_service import decide_mcp_approval

        return await decide_mcp_approval(
            client, settings, org_id=org_id, approval_id=str(run_id),
            reviewer_id=str(current_user.get("user_id") or ""), approve=True,
        )
    if chat_rows and str(chat_rows[0].get("type") or "") == "connector_chat":
        from app.services.chat_connector_execution_service import (
            get_chat_connector_execution_service,
        )
        from app.workflows.policy import (
            PolicyResolutionError,
            get_user_role,
            role_refusal_detail,
            widen_to_member_role,
        )

        # Membership and capability first: a revoked member learns nothing about the approval (L-1).
        try:
            role = widen_to_member_role(get_user_role, client, org_id, str(current_user.get("user_id") or ""))
        except PolicyResolutionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=role_refusal_detail(exc)) from exc
        if not has_capability(client, org_id, role, "approve_writes"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=capability_denied_detail("approve_writes"))
        if str(chat_rows[0].get("status") or "") != "pending":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Approval already resolved")

        ctx = chat_rows[0].get("context") if isinstance(chat_rows[0].get("context"), dict) else {}
        params = ctx.get("parameters") if isinstance(ctx.get("parameters"), dict) else {}
        binding = ctx.get("binding") if isinstance(ctx.get("binding"), dict) else {}
        conversation_id = str(ctx.get("conversation_id") or "")
        if not conversation_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing conversation")
        if refusal := environment_refusal(ctx.get("environment_name"), environment_name, decision="approve"):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=refusal)
        service = get_chat_connector_execution_service(settings)
        task_state = {
            "pending_task": {
                "type": "connector_action",
                "status": "awaiting_admin_approval",
                "params": params,
            },
            "clarified_params": params,
        }
        plan = service.plan_action("", connected_integrations=[], task_state=task_state)
        if not plan:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Pending write is incomplete")

        # Execute only what was approved: same tool, action, integration and exact
        # arguments. Rows queued before the binding existed are refused (ask again).
        from app.services.approval_action_binding import digest_plan_args

        actual = {
            "tool_name": plan.tool_name,
            "invoke_action": plan.invoke_action,
            "integration": plan.integration,
            "args_digest": digest_plan_args(plan.args),
        }
        if not binding or any(str(binding.get(k) or "") != str(v or "") for k, v in actual.items()):
            write_audit_event(
                client,
                org_id=org_id,
                actor_id=str(current_user.get("user_id") or ""),
                action="connector.approval.action_mismatch",
                resource_type="approval",
                resource_id=str(run_id),
                metadata={"approved": binding or None, "requested": actual},
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This approval no longer matches the requested action. Ask for approval again.",
            )

        # The single winning approval claim is also the durable dispatch record.
        # Committing it BEFORE the provider call ensures a dead worker can never
        # turn an approved/in-flight write back into a pending, resendable action.
        reviewer = str(current_user.get("user_id") or "")
        claim_time = datetime.now(timezone.utc).isoformat()
        dispatch = {
            "state": "claimed",
            "claimed_at": claim_time,
            "approval_id": str(run_id),
            "args_digest": actual["args_digest"],
            "invoke_action": actual["invoke_action"],
            "integration": actual["integration"],
        }
        claimed = (
            client.table("approvals")
            .update({
                "status": "approved",
                "reviewed_by": reviewer,
                "reviewed_at": claim_time,
                "context": {**ctx, "dispatch": dispatch},
            })
            .eq("id", str(run_id))
            .eq("org_id", org_id)
            .eq("status", "pending")
            .is_("reviewed_at", "null")
            .execute()
            .data
            or []
        )
        if not claimed:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Approval already being decided")
        await run_io(no_longer_waiting, client, org_id=org_id, entity_id=str(run_id))

        # Only a persisted consent+claim authorizes dispatch. The downstream
        # connector also has its own pending-write/ledger fences; this record
        # captures the HTTP approval route's irreversible crash boundary.
        from app.services.write_authority import declare_write_authority

        declare_write_authority("human", f"approval:{run_id}")
        execution = None
        execution_error = None
        try:
            execution = await service.execute_plan(
                org_id=org_id,
                user_id=str(chat_rows[0].get("requested_by") or reviewer),
                conversation_id=conversation_id,
                plan=plan,
                client=client,
                classification={},
                environment_name=environment_name,
                # The route's approval check is not enough: the downstream
                # executor must reassert the immutable action and argument
                # identity before any connector-side compilation or dispatch.
                approved_params={
                    **params,
                    "approval_action_id": str(run_id),
                    "_approval_queue_id": str(run_id),
                    "bound_tool_name": str(binding["tool_name"]),
                    "bound_invoke_action": str(binding["invoke_action"]),
                    "bound_integration": str(binding["integration"]),
                    "bound_args_digest": str(binding["args_digest"]),
                },
            )
        except Exception as exc:  # noqa: BLE001
            execution_error = exc
        # An exception or worker death can follow provider acceptance. Neither
        # is evidence the write failed. No automatic redispatch is authorized.
        verified = bool(execution is not None and getattr(execution, "outcome_verified", False))
        reported_success = bool(execution is not None and execution.success)
        error_code = str(getattr(execution, "error_code", "") or "").strip().lower()
        uncertain = execution_error is not None or error_code in {
            "outcome_uncertain", "connector_timeout", "native_outcome_uncertain",
            "write_commit_interrupted",
        }
        outcome_state = (
            "verified" if verified and reported_success
            else "reported_success_unverified" if reported_success
            else "uncertain" if uncertain
            else "reported_failure_unverified"
        )
        final_dispatch = {
            **dispatch,
            "state": outcome_state,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "provider_reported_success": reported_success,
            "independently_verified": verified and reported_success,
            "entity_type": str(getattr(execution, "entity_type", "") or "")[:128],
            "entity_id": str(getattr(execution, "entity_id", "") or "")[:256],
        }
        # Fail closed on a lost outcome write: the durable claim remains
        # approved/claimed and cannot be dispatched again.
        persisted = (
            client.table("approvals")
            .update({"context": {**ctx, "dispatch": final_dispatch}})
            .eq("id", str(run_id))
            .eq("org_id", org_id)
            .eq("status", "approved")
            .eq("reviewed_by", reviewer)
            .eq("reviewed_at", claim_time)
            .execute()
            .data
            or []
        )
        if not persisted:
            raise HTTPException(status_code=503, detail="Approval outcome persistence unconfirmed; do not retry this write")
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=reviewer,
            action="connector.approval.decided",
            resource_type="approval",
            resource_id=str(run_id),
            metadata={
                "decision": "approved",
                "dispatch_state": outcome_state,
                "executed": execution is not None,
                "success": reported_success,
                "independently_verified": verified and reported_success,
                "tool_name": actual["tool_name"],
                "invoke_action": actual["invoke_action"],
                "integration": actual["integration"],
                "args_digest": actual["args_digest"],
                "requested_by": chat_rows[0].get("requested_by"),
            },
        )
        if execution_error is not None:
            raise HTTPException(
                status_code=502,
                detail="Provider outcome is uncertain; inspect the approval record before taking further action",
            ) from execution_error
        return {
            "success": reported_success,
            "verified": verified and reported_success,
            "dispatch_state": outcome_state,
            "approval_id": str(run_id),
            "execution_result": execution.__dict__,
            "message": (
                execution.body if not reported_success
                else f"Approved and ran {execution.title}." if verified
                else "Approval recorded. The provider reported success, but independent verification is pending."
            ),
        }
    async with turn(f"decide:{run_id}"):
        extension = await off_loop(
            _decide_extension_approval_or_none,
            client,
            settings,
            org_id=org_id,
            approval_id=str(run_id),
            current_user=current_user,
            environment_name=environment_name,
            approve=True,
        )
    if extension is not None:
        return extension
    return await approve_run(run_id, body, current_user, org_id, environment_name, settings, request=request)


@approvals_router.post("/{run_id}/reject")
async def reject_run_alias(
    run_id: UUID,
    body: ApproveRejectRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    # Chat connector writes share this URL shape; rejecting one closes it without running.
    chat_rows = await off_loop(
        _chat_approval_rows, client, org_id, str(run_id), "id, type, status, context")
    if chat_rows and str(chat_rows[0].get("type") or "") == "mcp_tool":
        from app.services.mcp_approval_service import decide_mcp_approval

        return await decide_mcp_approval(
            client, settings, org_id=org_id, approval_id=str(run_id),
            reviewer_id=str(current_user.get("user_id") or ""), approve=False,
        )
    if chat_rows and str(chat_rows[0].get("type") or "") == "connector_chat":
        from app.workflows.policy import (
            PolicyResolutionError,
            get_user_role,
            role_refusal_detail,
            widen_to_member_role,
        )

        # Membership and capability first: a revoked member learns nothing about the approval (L-1).
        try:
            role = widen_to_member_role(get_user_role, client, org_id, str(current_user.get("user_id") or ""))
        except PolicyResolutionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=role_refusal_detail(exc)) from exc
        if not has_capability(client, org_id, role, "approve_writes"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=capability_denied_detail("approve_writes"))
        if str(chat_rows[0].get("status") or "") != "pending":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Approval already resolved")
        ctx = chat_rows[0].get("context") if isinstance(chat_rows[0].get("context"), dict) else {}
        if refusal := environment_refusal(ctx.get("environment_name"), environment_name, decision="reject"):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=refusal)
        update: dict = {
            "status": "rejected",
            "reviewed_by": str(current_user.get("user_id") or ""),
            "reviewed_at": datetime.now(timezone.utc).isoformat(),
        }
        if body.comment:
            update["context"] = {**ctx, "rejection_reason": body.comment}
        # Rejection must compete with the same single-winner decision claim used
        # by approval. A stale reject must never overwrite an approved/in-flight
        # write or clear another decision's pending conversation state.
        rejected = (
            client.table("approvals")
            .update(update)
            .eq("id", str(run_id))
            .eq("org_id", org_id)
            .eq("status", "pending")
            .is_("reviewed_at", "null")
            .execute()
            .data
            or []
        )
        if not rejected:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Approval already being decided")
        await run_io(no_longer_waiting, client, org_id=org_id, entity_id=str(run_id))
        conversation_id = str(ctx.get("conversation_id") or "")
        if conversation_id:
            from app.services.conversation_state_service import get_conversation_state_service

            def clear_matching_approval(state):
                pending = state.get("pending_task")
                if isinstance(pending, dict) and pending.get("status") == "awaiting_admin_approval":
                    params = pending.get("params")
                    if isinstance(params, dict) and str(params.get("approval_id") or "") == str(run_id):
                        return {"pending_task": None}
                return None

            await get_conversation_state_service(settings).update_task_state_from(
                conversation_id, org_id, clear_matching_approval, client=client,
            )
        return {"success": True, "approval_id": str(run_id), "status": "rejected", "message": "Rejected. Nothing was written."}

    async with turn(f"decide:{run_id}"):
        extension = await off_loop(
            _decide_extension_approval_or_none,
            client,
            settings,
            org_id=org_id,
            approval_id=str(run_id),
            current_user=current_user,
            environment_name=environment_name,
            approve=False,
        )
    if extension is not None:
        return extension
    return await reject_run(run_id, body, current_user, org_id, environment_name, settings)


@router.get("/runs")
def list_runs(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    status: str | None = Query(default=None),
    approval_status: str | None = Query(default=None),
    workflow_id: UUID | None = Query(default=None),
    run_type: str | None = Query(default=None),
    start_at: str | None = Query(default=None),
    end_at: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
) -> dict:
    """List workflow runs for org + environment with filters."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = get_supabase_client(settings)
    q = (
        client.table("workflow_runs")
        .select(
            "id, workflow_id, run_type, status, approval_status, required_approvals, created_at, "
            "completed_at, environment, triggered_by, trigger_type, schedule_id, rollback_of_run_id, "
            "parameters, definition_snapshot"
        )
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .order("created_at", desc=True)
        .limit(limit)
    )
    if status:
        q = q.eq("status", status)
    if approval_status:
        q = q.eq("approval_status", approval_status)
    if workflow_id:
        q = q.eq("workflow_id", str(workflow_id))
    if run_type:
        q = q.eq("run_type", run_type)
    if start_at:
        q = q.gte("created_at", start_at)
    if end_at:
        q = q.lte("created_at", end_at)
    r = q.execute()
    runs = list(r.data or [])
    workflow_ids = list({str(run["workflow_id"]) for run in runs if run.get("workflow_id")})
    workflow_names = _workflow_names_for_ids(client, org_id, workflow_ids)
    from app.services.decision_queue_enrichment import member_labels

    people = member_labels(client, {str(run["triggered_by"]) for run in runs if run.get("triggered_by")})
    items = []
    for run in runs:
        workflow_id_value = str(run["workflow_id"]) if run.get("workflow_id") else None
        params = run.get("parameters") if isinstance(run.get("parameters"), dict) else {}
        snapshot = (
            run.get("definition_snapshot")
            if isinstance(run.get("definition_snapshot"), dict)
            else {}
        )
        chat_name = str(params.get("label") or snapshot.get("name") or "").strip() or None
        items.append(
            {
                "id": str(run["id"]),
                "workflow_id": workflow_id_value,
                "workflow_name": workflow_names.get(workflow_id_value or "", "") or chat_name,
                "run_type": run.get("run_type"),
                "status": run.get("status"),
                "approval_status": run.get("approval_status"),
                "trigger_type": run.get("trigger_type"),
                "schedule_id": str(run.get("schedule_id")) if run.get("schedule_id") else None,
                "rollback_of_run_id": str(run.get("rollback_of_run_id")) if run.get("rollback_of_run_id") else None,
                "required_approvals": run.get("required_approvals") or 0,
                "created_at": run.get("created_at"),
                "completed_at": run.get("completed_at"),
                "environment": run.get("environment"),
                "triggered_by": run.get("triggered_by"),
                "triggered_by_name": people.get(str(run.get("triggered_by") or "")),
            }
        )
    return {"runs": items}


def _viewer_may_reject(run: dict, steps: list[dict], viewer_id: str | None) -> bool | None:
    """Whether the server would take a rejection from whoever asked for this Goal's run, at the step it waits at.
    None for everyone else: this rule isn't about them. For controls only; the decision checks for itself."""
    from app.services.objective_review_eligibility import is_objective_run
    from app.workflows.execution_engine_runtime import paused_gate_rejection_releases_write

    if (run.get("status") != RUN_STATUS_AWAITING_APPROVAL or not viewer_id
            or str(viewer_id) != str(run.get("triggered_by") or "") or not is_objective_run(run)):
        return None
    return not paused_gate_rejection_releases_write({**run, "steps": steps})


def _viewer_may_approve(client: Any, org_id: str, run: dict, viewer_id: str | None) -> bool | None:
    """What the run page says about who may approve. A workflow's own run follows its approver list at its start
    and at each step, as the Approvals page says. For wording and controls only: each approval point checks for itself."""
    from app.services.objective_review_eligibility import is_objective_run, viewer_can_approve, viewer_can_approve_listed

    if is_objective_run(run):
        return viewer_can_approve(client, org_id, run, viewer_id)
    if run.get("status") not in {RUN_STATUS_PENDING_APPROVAL, RUN_STATUS_AWAITING_APPROVAL}:
        return None
    from app.services.run_dispatch_authority import under_rules_now

    try:
        waiting = {**under_rules_now(client, org_id, run), "status": RUN_STATUS_PENDING_APPROVAL}
    except Exception:  # noqa: BLE001 - a wording hint never fails the run's page
        return None
    return viewer_can_approve_listed(client, org_id, [waiting], viewer_id).get(str(run["id"]))


@router.get("/runs/{run_id}")
async def get_run(
    run_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Get run with steps. Org-scoped. BE-20: includes approval fields."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    run_id_str = str(run_id)
    client = get_supabase_client(settings)
    run = get_run_with_steps(client, org_id, run_id_str, environment_name)
    if not run:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Run not found",
        )
    steps = run.pop("steps", [])
    required = run.get("required_approvals")
    approval_required = (required or 0) > 0
    approved_count, _ = get_approval_counts(client, run_id_str)
    params = run.get("parameters") if isinstance(run.get("parameters"), dict) else {}
    snapshot = (
        run.get("definition_snapshot")
        if isinstance(run.get("definition_snapshot"), dict)
        else {}
    )
    chat_name = str(params.get("label") or snapshot.get("name") or "").strip() or None
    workflow_id_value = str(run.get("workflow_id")) if run.get("workflow_id") else None
    workflow_name = None
    if workflow_id_value:
        workflow_name = _workflow_names_for_ids(client, org_id, [workflow_id_value]).get(
            workflow_id_value
        )
    from app.services.objective_review_eligibility import outdated_runs

    from app.services.objective_run_readback import run_stages

    rejection = get_run_rejection(client, org_id, run_id_str) if run.get("approval_status") == "rejected" else None
    run_out = {
        "id": str(run["id"]),
        "workflowId": workflow_id_value,
        "workflowName": workflow_name or chat_name,
        "status": run.get("status"),
        "stage": run_stages(client, org_id, [run]).get(run_id_str),
        "approvalStatus": run.get("approval_status") or "not_required",
        "environment": run.get("environment") or environment_name,
        "startedAt": run.get("started_at") or run.get("created_at"),
        "completedAt": run.get("completed_at"),
        "durationMs": run.get("duration_ms"),
        "triggeredBy": run.get("triggered_by"),
        "triggeredByName": _member_label(client, str(run["triggered_by"])) if run.get("triggered_by") else None,
        "errorMessage": run.get("error_message"),
        "rejection": {
            "byId": str(rejection["approver_id"]),
            "byName": _member_label(client, str(rejection["approver_id"])),
            "reason": str(rejection.get("comment") or "").strip() or None,
            "at": rejection.get("created_at"),
        } if rejection else None,
        "approvalRequired": approval_required,
        "requiredApprovals": required,
        "approvalsReceived": approved_count,
        "viewerCanApprove": _viewer_may_approve(client, org_id, run, _user.get("user_id")),
        "viewerCanReject": _viewer_may_reject(run, steps, _user.get("user_id")),
        "stopReason": stop_reasons(client, org_id, {str(run["id"]): run.get("status")}).get(str(run["id"])),
        "planChanged": run_id_str in outdated_runs(client, org_id, [run]),
        "triggerType": run.get("trigger_type"),
        "parameters": params,
        "definitionSnapshot": snapshot,
    }
    from app.workflows.step_attempts import interrupted_attempts

    interrupted = interrupted_attempts(run.get("status"), steps)
    return {"run": run_out, "steps": [_run_step_out(s, interrupted) for s in steps]}


@runs_router.get("")
def list_runs_alias(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    status: str | None = Query(default=None),
    approval_status: str | None = Query(default=None, alias="approvalStatus"),
    workflow_id: UUID | None = Query(
        default=None,
        alias="workflowId",
        description="Filter by workflow (accepts workflowId or workflow_id)",
    ),
    workflow_id_snake: UUID | None = Query(default=None, alias="workflow_id", include_in_schema=False),
    run_type: str | None = Query(default=None),
    start_at: str | None = Query(default=None),
    end_at: str | None = Query(default=None),
    date_from: str | None = Query(default=None, alias="dateFrom"),
    date_to: str | None = Query(default=None, alias="dateTo"),
    environment: str | None = Query(default=None),
    page: int | None = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    if environment and environment != environment_name:
        return {"runs": [], "total": 0}
    client = get_supabase_client(settings)
    q = (
        client.table("workflow_runs")
        .select(
            "id, workflow_id, run_type, status, approval_status, required_approvals, "
            "created_at, completed_at, duration_ms, error_message, "
            "environment, triggered_by, trigger_type, schedule_id, rollback_of_run_id, "
            "parameters, definition_snapshot",
            count="exact",
        )
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .order("created_at", desc=True)
    )
    if status:
        q = q.eq("status", status)
    if approval_status:
        q = q.eq("approval_status", approval_status)
    resolved_workflow_id = workflow_id or workflow_id_snake
    if resolved_workflow_id:
        q = q.eq("workflow_id", str(resolved_workflow_id))
    if run_type:
        q = q.eq("run_type", run_type)
    if start_at or date_from:
        q = q.gte("created_at", start_at or date_from)
    if end_at or date_to:
        q = q.lte("created_at", end_at or date_to)
    offset = ((page or 1) - 1) * limit
    response = q.order("created_at", desc=True).range(offset, offset + limit - 1).execute()
    rows = response.data or []
    total = response.count if response.count is not None else len(rows)
    workflow_ids = list({str(run["workflow_id"]) for run in rows if run.get("workflow_id")})
    workflow_names = _workflow_names_for_ids(client, org_id, workflow_ids)
    from app.services.decision_queue_enrichment import member_labels

    people = member_labels(client, {str(run["triggered_by"]) for run in rows if run.get("triggered_by")})
    from app.services.objective_run_readback import run_stages

    stages = run_stages(client, org_id, rows)
    items = []
    for run in rows:
        workflow_id_value = str(run["workflow_id"]) if run.get("workflow_id") else None
        params = run.get("parameters") if isinstance(run.get("parameters"), dict) else {}
        snapshot = (
            run.get("definition_snapshot")
            if isinstance(run.get("definition_snapshot"), dict)
            else {}
        )
        chat_name = str(params.get("label") or snapshot.get("name") or "").strip() or None
        items.append(
            {
                "id": str(run["id"]),
                "workflowId": workflow_id_value,
                "workflowName": workflow_names.get(workflow_id_value or "", "") or chat_name,
                "status": run.get("status"),
                "stage": stages.get(str(run["id"])),
                "approvalStatus": run.get("approval_status") or "not_required",
                "environment": run.get("environment") or environment_name,
                "startedAt": run.get("started_at") or run.get("created_at"),
                "completedAt": run.get("completed_at"),
                "durationMs": run.get("duration_ms"),
                "triggeredBy": run.get("triggered_by"),
                "triggeredByName": people.get(str(run.get("triggered_by") or "")),
                "triggerType": run.get("trigger_type"),
                "errorMessage": run.get("error_message"),
            }
        )
    return {"runs": items, "total": total}


@runs_router.get("/{run_id}")
async def get_run_alias(
    run_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    return await get_run(run_id, _user, org_id, environment_name, settings)


@runs_router.get("/{run_id}/observability")
def get_run_observability(
    run_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Joined per-run observability console (read-only fan-in over existing stores)."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    from app.services.run_observability_service import build_run_observability

    client = get_supabase_client(settings)
    run = get_run_with_steps(client, org_id, str(run_id), environment_name)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    steps = list(run.pop("steps", []) or [])
    return build_run_observability(client, org_id=org_id, run_payload=run, steps=steps)


_RUN_AGAIN_STATUSES = frozenset({
    "completed", "failed", "cancelled", "rejected", "partial_success", "verification_inconclusive", "flagged_for_review"})


@runs_router.post("/{run_id}/retry")
def retry_run_alias(
    run_id: UUID,
    _admin: Annotated[tuple, Depends(require_admin)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Start a fresh run of a finished run's workflow, with the same inputs and a new approval."""
    user, org_id = _admin
    if settings.disable_execute:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Execute is disabled")
    client = get_supabase_client(settings)
    run_rows = (
        client.table("workflow_runs")
        .select("id, status, approval_status, workflow_id, parameters")
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .eq("id", str(run_id))
        .limit(1)
        .execute()
        .data
    )
    if not run_rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    run = run_rows[0]
    from app.services.objective_review_eligibility import is_objective_run

    if is_objective_run(run) and run.get("approval_status") == "rejected":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This run wasn't approved. That decision stands, so it can't be run again.",
        )
    marks = run.get("parameters") if isinstance(run.get("parameters"), dict) else {}
    if is_objective_run(run) or marks.get("_core_opportunity_environment"):
        # A copy opened here would lose what it was approved for, and with it the rules on who may approve it.
        source = "Goal" if is_objective_run(run) else "opportunity"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This run was started from {'a' if source == 'Goal' else 'an'} {source}, so it can't be run again from here. "
                   f"Open the {source} to start a new one.",
        )
    if str(run.get("status") or "") not in _RUN_AGAIN_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This run hasn't finished. Cancel it or wait for it to finish before you run it again.",
        )
    workflow_id = run.get("workflow_id")
    if not workflow_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Run missing workflow reference")
    from app.services.run_stop_reason import step_unconfirmed, unsettled_writes

    steps = client.table("workflow_steps").select("status,error_code,is_retryable").eq("run_id", str(run_id)).eq(
        "org_id", org_id).execute().data or []
    if any(step_unconfirmed(step) for step in steps) or unsettled_writes(client, org_id, str(run_id)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Part of this run was cut off or never confirmed, so it may already have made its change. "
                   "Check the connected app first. If the change is still needed, start the workflow from its own page.",
        )
    parameters = run.get("parameters") if isinstance(run.get("parameters"), dict) else {}
    from app.services.execution_outcome import without_recorded_outcome

    retry_params = {k: v for k, v in without_recorded_outcome(parameters).items() if k not in {"rollback_of"}}
    return _execute_workflow_with_context(
        client=client,
        settings=settings,
        org_id=org_id,
        environment_name=environment_name,
        workflow_id=str(workflow_id),
        parameters=retry_params,
        actor_id=user["user_id"],
        trigger_type="manual",  # a person asked for it
    )


@runs_router.post("/{run_id}/resume-paused")
def resume_paused_run_alias(
    run_id: UUID,
    admin: Annotated[tuple, Depends(require_admin)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Resume a workflow run paused by operator interrupt."""
    user, org_id = admin
    if settings.disable_execute:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Execute is disabled")
    client = get_supabase_client(settings)
    from app.workflows.execution_engine import GraphValidationError, resume_paused_workflow_graph

    try:
        final_status, step_rows, _, rate_limited = resume_paused_workflow_graph(
            settings=settings,
            org_id=org_id,
            user_id=user["user_id"],
            run_id=str(run_id),
            client=client,
            environment_name=environment_name,
        )
    except GraphValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if rate_limited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
        )
    rag_failed = any(s.get("error_code") == ERROR_CODE_RAG_UNAVAILABLE for s in step_rows)
    if rag_failed:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="RAG unavailable for one or more steps",
        )
    return {"success": True, "status": final_status}


@runs_router.post("/{run_id}/steps/{step_id}/retry")
def retry_run_step_alias(
    run_id: UUID,
    step_id: UUID,
    admin: Annotated[tuple, Depends(require_admin)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Re-run a failed workflow step and downstream nodes."""
    user, org_id = admin
    if settings.disable_execute:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Execute is disabled")
    client = get_supabase_client(settings)
    from app.workflows.execution_engine import GraphValidationError, retry_workflow_step

    try:
        final_status, step_rows, _, rate_limited = retry_workflow_step(
            settings=settings,
            org_id=org_id,
            user_id=user["user_id"],
            run_id=str(run_id),
            step_uuid=str(step_id),
            client=client,
            environment_name=environment_name,
        )
    except GraphValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if rate_limited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
        )
    rag_failed = any(s.get("error_code") == ERROR_CODE_RAG_UNAVAILABLE for s in step_rows)
    if rag_failed:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="RAG unavailable for one or more steps",
        )
    return {"success": True, "status": final_status}


@runs_router.post("/{run_id}/cancel")
def cancel_run_alias(
    run_id: UUID,
    admin: Annotated[tuple, Depends(require_admin)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin
    client = get_supabase_client(settings)
    run = (
        client.table("workflow_runs")
        .select("id, status")
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .eq("id", str(run_id))
        .limit(1)
        .execute()
        .data
    )
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    run_status = str(run[0].get("status") or "")
    if run_status in {"running", "paused", "pending", "pending_approval", "approved"}:
        from app.services.agent_interrupt_service import request_interrupt

        request_interrupt(
            client,
            org_id=org_id,
            target_type="workflow_run",
            target_id=str(run_id),
            signal="cancel",
            actor_id=user["user_id"],
            source="ui",
        )
        return {"success": True, "interrupt": "cancel"}
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=f"Run cannot be cancelled (status={run_status})",
    )


@runs_router.post("/{run_id}/pause")
def pause_run_alias(
    run_id: UUID,
    admin: Annotated[tuple, Depends(require_admin)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin
    client = get_supabase_client(settings)
    run = (
        client.table("workflow_runs")
        .select("id, status")
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .eq("id", str(run_id))
        .limit(1)
        .execute()
        .data
    )
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    run_status = str(run[0].get("status") or "")
    if run_status != "running":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Run cannot be paused (status={run_status})",
        )
    from app.services.agent_interrupt_service import PauseNotAuthorized, RunNotPausable, request_interrupt

    try:
        request_interrupt(
            client,
            org_id=org_id,
            target_type="workflow_run",
            target_id=str(run_id),
            signal="pause",
            actor_id=user["user_id"],
            source="ui",
        )
    except PauseNotAuthorized as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except RunNotPausable as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return {"success": True, "interrupt": "pause"}


@runs_router.post("/{run_id}/rollback")
async def rollback_run_alias(
    run_id: UUID,
    admin: Annotated[tuple, Depends(require_admin)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin
    return await rollback_run(run_id, user, org_id, environment_name, settings)


@runs_router.post("/{run_id}/compensate")
async def compensate_run_alias(
    run_id: UUID,
    _admin: Annotated[tuple, Depends(_require_admin_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    return await compensate_run(run_id, _admin, environment_name, settings)


@router.get("")
def list_workflows_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """List workflows for org.

    Lite seats (A1/B1): only department-assigned workflows (run/use), never the full org catalog.
    """
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = get_supabase_client(settings)
    workflows = list_workflows(client, org_id)
    from app.billing.seat_context import list_assigned_resource_ids, resolve_seat_context

    seat = resolve_seat_context(
        client, org_id=org_id, user_id=str(_user.get("user_id") or "")
    )
    if seat.get("is_lite"):
        allowed = list_assigned_resource_ids(
            client,
            org_id=org_id,
            department_ids=list(seat.get("member_department_ids") or []),
            resource_type="workflow",
        )
        workflows = [w for w in workflows if str(w.get("id")) in allowed]
    workflow_ids = [str(w["id"]) for w in workflows if w.get("id")]
    from app.services.workflow_fleet import read_run_history, summarize_runs, workflow_department_names

    run_rows, history_truncated = read_run_history(
        client, org_id=org_id, environment_name=environment_name, workflow_ids=workflow_ids
    )
    runs_by_workflow = summarize_runs(run_rows)
    departments = workflow_department_names(client, org_id, workflow_ids)

    def _row(w: dict) -> dict:
        wid = str(w["id"])
        runs = runs_by_workflow.get(wid) or {}
        count = int(runs.get("count") or 0)
        # Stored totals (maintained by the runtime) are complete whatever the
        # read ceiling; counts derived from the paged history are only trusted
        # when the whole history was read.
        stored_count = w.get("run_count")
        stored_rate = w.get("success_rate")
        # A stored total below the runs we can see was never kept up to date.
        if stored_count is not None and int(stored_count or 0) < count:
            stored_count = stored_rate = None
        derived_complete = not history_truncated
        if stored_rate is not None:
            success_rate: float | None = float(stored_rate or 0)
        elif derived_complete:
            finished = int(runs.get("finished") or 0)
            success_rate = round((int(runs.get("completed") or 0) / finished) * 100, 2) if finished else (None if count else 0)
        else:
            success_rate = None
        run_count = stored_count if stored_count is not None else count
        return {
            "id": wid,
            "name": w["name"],
            "goal": w.get("goal") or _generate_goal(w.get("name") or "", w.get("description")),
            "description": w.get("description"),
            "status": w.get("status") or "draft",
            "stage": w.get("stage") or "build",
            "version": w.get("version") or "v1.0.0",
            "schema_version": w["schema_version"],
            "updated_at": w["updated_at"],
            "runCount": run_count,
            "successRate": success_rate,
            # False when the run history hit the read ceiling and no stored
            # totals exist, so runCount is a lower bound and successRate is null.
            "runStatsComplete": derived_complete or (stored_count is not None and stored_rate is not None),
            "lastRun": w.get("last_run_at") or runs.get("lastRun"),
            "lastRunStatus": runs.get("lastRunStatus"),
            "isRunning": bool(runs.get("isRunning")),
            "recentRuns": list(runs.get("recentRuns") or []),
            "departments": departments.get(wid, []),
            "nextRunAt": w.get("next_run_at"),
            "environment": environment_name,
        }

    return {"workflows": [_row(w) for w in workflows], "runHistoryTruncated": history_truncated}


@router.get("/stats")
def workflow_org_stats(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Aggregate workflow + run stats for automations list footer (real data, no mocks)."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    from datetime import datetime, timedelta, timezone

    client = get_supabase_client(settings)
    workflows = list_workflows(client, org_id)
    week_start = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    runs = (
        client.table("workflow_runs")
        .select("id, status, created_at")
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .gte("created_at", week_start)
        .execute()
        .data
        or []
    )
    completed = sum(1 for row in runs if row.get("status") == "completed")
    failed = sum(1 for row in runs if row.get("status") == "failed")
    running = sum(1 for row in runs if row.get("status") == "running")
    terminal = completed + failed
    success_rate = round((completed / terminal) * 100, 1) if terminal else None
    active = sum(1 for w in workflows if (w.get("status") or "") == "active")
    paused = sum(1 for w in workflows if (w.get("status") or "") in {"paused", "inactive", "archived"})
    return {
        "total": len(workflows),
        "active": active,
        "paused": paused,
        "running": running,
        "overallSuccessRate": success_rate,
        "totalRunsThisWeek": len(runs),
    }


def _complete_goal_draft(client, row, request, environment_name, request_id, fingerprint):
    snapshot = (row.get("definition") or {}).get("goal_draft_creation") or {}
    if snapshot.get("fingerprint") != fingerprint:
        raise HTTPException(status_code=409, detail="Request ID already used for another draft")
    workflow_id = str(row["id"])
    try:
        mirrored = mirror_legacy_workflow_row_to_contract(
            client, row, environment_name=environment_name, insert_only=True,
        )
        audited = write_audit_event(
            client, org_id=row["org_id"], actor_id=row["created_by"],
            action="workflow.created.from_goal", resource_type="workflow", resource_id=workflow_id,
            metadata={"environment": environment_name, "department": snapshot["workflow"]["department"],
                      "goalId": request.goal_id},
            delivery_id=str(uuid5(NAMESPACE_URL, f"gravitre:goal-draft:audit:{workflow_id}")),
        )
        if mirrored and audited:
            return {"id": workflow_id, "workflow": snapshot["workflow"]}
    except Exception:
        logger.warning("Goal draft completion pending for %s", workflow_id)
    raise HTTPException(status_code=503, detail={
        "code": "goal_draft_completion_pending", "id": workflow_id, "requestId": str(request_id),
    })


@router.post("/from-goal", status_code=status.HTTP_201_CREATED)
async def create_workflow_from_goal(
    request: GoalWorkflowRequest,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    goal_service: GoalService = Depends(get_goal_service),
) -> dict:
    from app.capabilities.registry import connected_vendors

    _user, org_id = _admin
    client = get_supabase_client(settings)
    request_id = request.request_id or uuid4()
    workflow_id = str(uuid5(NAMESPACE_URL, json.dumps(
        ["gravitre:goal-draft:v1", org_id, _user["user_id"], environment_name, str(request_id)]
    )))
    fingerprint = hashlib.sha256(json.dumps(
        request.model_dump(mode="json", exclude={"request_id"}), sort_keys=True,
    ).encode()).hexdigest()

    def saved_draft():
        rows = (client.table("workflow_defs").select("*").eq("id", workflow_id)
                .eq("org_id", org_id).eq("created_by", _user["user_id"]).limit(1).execute().data)
        return rows[0] if rows else None

    if request.request_id is not None:
        saved = saved_draft()
        if saved:
            return _complete_goal_draft(client, saved, request, environment_name, request_id, fingerprint)
    generated = await goal_service.generate_workflow(
        goal=request.goal,
        department=request.department,
        connectors=request.connectors,
        available_connectors=connected_vendors(client, org_id, environment_name, settings),
        success_metric=request.success_metric,
        approval_required=request.approval_required,
        org_context=request.org_context,
        org_id=org_id,
    )
    definition = {
        "schema_version": SCHEMA_VERSION,
        "steps": [
            {
                "id": node.id,
                "name": node.name,
                "type": node.type,
                "config": node.config,
                "metadata": {
                    "description": node.description,
                    "position": node.position,
                },
            }
            for node in generated.nodes
        ],
        "edges": [edge.model_dump() for edge in generated.edges],
    }
    definition["goal_draft_creation"] = {"fingerprint": fingerprint, "workflow": generated.model_dump(mode="json")}
    row = {
        "id": workflow_id,
        "org_id": org_id,
        "name": generated.name,
        "goal": generated.goal,
        "description": generated.description,
        "definition": definition,
        "schema_version": SCHEMA_VERSION,
        "status": "draft",
        "stage": "build",
        "version": "v1.0.0",
        "created_by": _user.get("user_id"),
    }
    try:
        created = client.table("workflow_defs").insert(row).execute().data
        saved = created[0] if created else None
    except Exception as exc:
        if getattr(exc, "code", None) != "23505":
            raise
        saved = saved_draft()
    if not saved:
        raise HTTPException(status_code=500, detail="Workflow create failed")
    return _complete_goal_draft(client, saved, request, environment_name, request_id, fingerprint)


@router.get("/{workflow_id}")
async def get_workflow(
    workflow_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Get workflow definition by id. Org-scoped."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = get_supabase_client(settings)
    wf = get_workflow_def(client, org_id, str(workflow_id))
    if not wf:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )
    nodes = list_workflow_nodes(client, org_id, str(workflow_id), environment_name)
    steps = []
    for idx, node in enumerate(nodes):
        config = node.get("config") or {}
        steps.append(
            {
                "id": str(node["id"]),
                "order": node.get("order_index") or idx,
                "type": node.get("node_type") or "",
                "name": node.get("name") or node.get("title") or "",
                "description": node.get("description") or node.get("instruction"),
                "systemIcon": node.get("system_icon"),
                "systemName": node.get("system_name"),
                "status": node.get("status") or "needs_config",
                "hasApprovalGate": bool(node.get("has_approval_gate")),
                "config": {
                    "inputs": node.get("inputs") or config.get("inputs") or [],
                    "outputs": node.get("outputs") or config.get("outputs") or [],
                    "guardrails": node.get("guardrails") or config.get("guardrails") or [],
                },
            }
        )
    prompts: list[dict] = []
    try:
        prompts = (
            client.table("operator_prompts")
            .select("id, label, prompt")
            .eq("org_id", org_id)
            .eq("is_active", True)
            .order("order_index", desc=False)
            .execute()
            .data
            or []
        )
    except Exception:  # noqa: BLE001
        prompts = []

    success_rate_raw = wf.get("success_rate")
    try:
        success_rate = float(success_rate_raw) if success_rate_raw is not None else 0.0
    except (TypeError, ValueError):
        success_rate = 0.0

    return {
        "workflow": {
            "id": str(wf["id"]),
            "name": wf["name"],
            "goal": wf.get("goal") or _generate_goal(wf.get("name") or "", wf.get("description")),
            "description": wf.get("description"),
            "status": wf.get("status") or "draft",
            "stage": wf.get("stage") or "build",
            "environment": environment_name,
            "version": wf.get("version") or "v1.0.0",
            "lastRunAt": wf.get("last_run_at"),
            "nextRunAt": wf.get("next_run_at"),
            "runCount": wf.get("run_count") or 0,
            "successRate": success_rate,
        },
        "steps": steps,
        "aiPrompts": [
            {
                "id": str(item["id"]),
                "label": item.get("label") or "",
                "prompt": item.get("prompt") or "",
            }
            for item in prompts
        ],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_workflow_route(
    body: WorkflowCreateRequest,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    client = get_supabase_client(settings)
    entitlements = resolve_entitlements(settings, org_id)
    plan = get_plan_for_org(client, org_id)
    count_result = client.table("workflow_defs").select("id", count="exact").eq("org_id", org_id).execute()
    current_count = count_result.count or 0 if hasattr(count_result, "count") else len(count_result.data or [])
    ent_limit = (entitlements.get("limits") or {}).get("workflows")
    if ent_limit is not None and current_count >= int(ent_limit):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Workflow limit reached for {entitlements.get('tier', 'current')} tier",
        )
    require_limit(current_count, plan.get("workflows_limit"), "workflows")
    definition = {"schema_version": SCHEMA_VERSION, "steps": []}
    goal = body.goal or _generate_goal(body.name, body.description)
    row = {
        "org_id": org_id,
        "name": body.name.strip(),
        "goal": goal,
        "description": body.description,
        "definition": definition,
        "schema_version": SCHEMA_VERSION,
        "status": "draft",
        "stage": "build",
        "version": "v1.0.0",
        "environment_id": body.environment_id,
        "created_by": _user.get("user_id"),
    }
    r = client.table("workflow_defs").insert(row).execute()
    if not r.data:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Workflow create failed")
    workflow_id = str(r.data[0]["id"])
    mirror_legacy_workflow_row_to_contract(
        client,
        dict(r.data[0]),
        environment_name=environment_name,
    )
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="workflow.created",
        resource_type="workflow",
        resource_id=workflow_id,
        metadata={"environment": environment_name},
    )
    return {"id": workflow_id}


@router.patch("/{workflow_id}")
async def update_workflow_route(
    workflow_id: UUID,
    body: WorkflowUpdateRequest,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    payload: dict = {}
    if body.name is not None:
        payload["name"] = body.name
    if body.description is not None:
        payload["description"] = body.description
    if body.goal is not None:
        payload["goal"] = body.goal
    if body.status is not None:
        payload["status"] = body.status
    if body.version is not None:
        payload["version"] = body.version
    if not payload:
        return await get_workflow(workflow_id, _admin[0], org_id, environment_name, settings)
    client = get_supabase_client(settings)
    updated = (
        client.table("workflow_defs")
        .update(payload)
        .eq("org_id", org_id)
        .eq("id", str(workflow_id))
        .execute()
    )
    if not updated.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    mirror_legacy_workflow_row_to_contract(
        client,
        dict(updated.data[0]),
        environment_name=environment_name,
    )
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="workflow.updated",
        resource_type="workflow",
        resource_id=str(workflow_id),
        metadata={"environment": environment_name, "fields": list(payload.keys()), **({"status": payload["status"]} if "status" in payload else {})},
    )
    return await get_workflow(workflow_id, _admin[0], org_id, environment_name, settings)


@router.post("/{workflow_id}/schema-sync/from-contract")
def sync_workflow_schema_from_contract(
    workflow_id: UUID,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """C.2: Mirror a contract `workflows` row into legacy `workflow_defs` for execution."""
    _user, org_id = _admin
    if not settings.workflow_legacy_writes:
        return {"synced": False, "workflow_id": str(workflow_id), "reason": "legacy_writes_disabled"}
    client = get_supabase_client(settings)
    synced = sync_contract_workflow_to_legacy(
        client,
        workflow_id=str(workflow_id),
        org_id=org_id,
        environment_name=environment_name,
    )
    if not synced:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found in contract table")
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="workflow.schema_sync.from_contract",
        resource_type="workflow",
        resource_id=str(workflow_id),
        metadata={"environment": environment_name},
    )
    return {"synced": True, "workflow_id": str(workflow_id)}


@router.post("/{workflow_id}/stage")
def update_workflow_stage(
    workflow_id: UUID,
    body: WorkflowStageUpdateRequest,
    _admin: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    client = get_supabase_client(settings)
    wf = get_workflow_def(client, org_id, str(workflow_id))
    if not wf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    nodes = list_workflow_nodes(client, org_id, str(workflow_id), environment_name)
    if body.stage == "review":
        if any((n.get("status") or "needs_config") != "configured" for n in nodes):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="All steps must be configured")
    if body.stage == "activate":
        if any((n.get("status") or "needs_config") != "configured" for n in nodes):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Review checks not satisfied")
    if body.stage == "run" and (wf.get("status") or "draft") != "active":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Workflow must be active to run")
    updated = (
        client.table("workflow_defs")
        .update({"stage": body.stage})
        .eq("org_id", org_id)
        .eq("id", str(workflow_id))
        .execute()
    )
    if not updated.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="workflow.stage.changed",
        resource_type="workflow",
        resource_id=str(workflow_id),
        metadata={"environment": environment_name, "stage": body.stage},
    )
    return {"workflowId": str(workflow_id), "stage": body.stage}


@router.post("/{workflow_id}/ai/improve-step")
def workflow_ai_improve_step(
    workflow_id: UUID,
    body: WorkflowAiStepRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    node = get_workflow_node(client, org_id, body.step_id, environment_name)
    if not node:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Step not found")
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="workflow.ai.improve",
        resource_type="workflow",
        resource_id=str(workflow_id),
        metadata={"environment": environment_name, "step_id": body.step_id},
    )
    response = {
        "suggestions": [
            {
                "type": "improvement",
                "title": "Clarify step inputs",
                "description": "Add explicit inputs and outputs for better reliability.",
                "changes": {"inputs": node.get("inputs") or [], "outputs": node.get("outputs") or []},
            }
        ]
    }
    plan = get_plan_for_org(client, org_id)
    period_start, period_end = get_current_period()
    ai_meta = build_ai_usage_metadata(
        input_texts=[
            node.get("name") or "",
            node.get("description") or node.get("instruction") or "",
        ],
        output_texts=[response["suggestions"][0]["description"]],
        model_name=None,
        source="workflow.ai.improve",
        source_id=str(workflow_id),
    )
    apply_usage_with_overage(
        client=client,
        org_id=org_id,
        environment=environment_name,
        metric_type="ai_credits",
        quantity=int(ai_meta["credits"]),
        plan=plan,
        period_start=period_start,
        period_end=period_end,
        metadata=ai_meta,
    )
    return response


@router.post("/{workflow_id}/ai/explain-step")
def workflow_ai_explain_step(
    workflow_id: UUID,
    body: WorkflowAiStepRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    node = get_workflow_node(client, org_id, body.step_id, environment_name)
    if not node:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Step not found")
    response = {
        "explanation": f"This step executes {node.get('node_type') or 'an action'} called {node.get('name') or node.get('title')}.",
        "dataFlow": "Inputs are transformed and passed to downstream steps.",
        "potentialIssues": [],
    }
    plan = get_plan_for_org(client, org_id)
    period_start, period_end = get_current_period()
    ai_meta = build_ai_usage_metadata(
        input_texts=[
            node.get("name") or "",
            node.get("description") or node.get("instruction") or "",
        ],
        output_texts=[response["explanation"], response["dataFlow"]],
        model_name=None,
        source="workflow.ai.explain",
        source_id=str(workflow_id),
    )
    apply_usage_with_overage(
        client=client,
        org_id=org_id,
        environment=environment_name,
        metric_type="ai_credits",
        quantity=int(ai_meta["credits"]),
        plan=plan,
        period_start=period_start,
        period_end=period_end,
        metadata=ai_meta,
    )
    return response


@router.post("/{workflow_id}/ai/suggest-next")
def workflow_ai_suggest_next(
    workflow_id: UUID,
    body: WorkflowAiSuggestRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    _ = body.after_step_id
    response = {
        "suggestions": [
            {
                "type": "connector",
                "name": "Notify stakeholders",
                "description": "Send a Slack message with the results.",
                "reason": "Keeps teams informed after automation completes.",
                "config": {},
            }
        ]
    }
    plan = get_plan_for_org(client, org_id)
    period_start, period_end = get_current_period()
    ai_meta = build_ai_usage_metadata(
        input_texts=[body.after_step_id or ""],
        output_texts=[response["suggestions"][0]["description"]],
        model_name=None,
        source="workflow.ai.suggest",
        source_id=str(workflow_id),
    )
    apply_usage_with_overage(
        client=client,
        org_id=org_id,
        environment=environment_name,
        metric_type="ai_credits",
        quantity=int(ai_meta["credits"]),
        plan=plan,
        period_start=period_start,
        period_end=period_end,
        metadata=ai_meta,
    )
    return response


@router.post("/{workflow_id}/ai/chat")
def workflow_ai_chat(
    workflow_id: UUID,
    body: WorkflowAiChatRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="workflow.ai.chat",
        resource_type="workflow",
        resource_id=str(workflow_id),
        metadata={"environment": environment_name},
    )
    response = {
        "response": f"Got it. I can help adjust the workflow based on: {body.message}",
        "actions": [],
        "requiresConfirmation": False,
    }
    plan = get_plan_for_org(client, org_id)
    period_start, period_end = get_current_period()
    ai_meta = build_ai_usage_metadata(
        input_texts=[body.message],
        output_texts=[response["response"]],
        model_name=None,
        source="workflow.ai.chat",
        source_id=str(workflow_id),
    )
    apply_usage_with_overage(
        client=client,
        org_id=org_id,
        environment=environment_name,
        metric_type="ai_credits",
        quantity=int(ai_meta["credits"]),
        plan=plan,
        period_start=period_start,
        period_end=period_end,
        metadata=ai_meta,
    )
    return response
