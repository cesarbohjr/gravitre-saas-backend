"""Play catalog, setup, governed run, and outcome APIs.

Execution remains in canonical workflows. This router does not execute
connector writes; Run Play delegates to the existing workflow runtime.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from app.core.off_loop import to_the_end
from app.services.objective_execution_scope import (
    ObjectiveClaimConflict, ObjectivePlayClaim, active_environment_id, existing_objective_claim, reserve_objective_play,
)
from app.auth.dependencies import get_environment_context, require_admin, require_org_member
from app.capabilities.registry import connected_vendors
from app.config import Settings, get_settings
from app.plays.catalog import get_platform_play, platform_play_templates
from app.plays.customer_rescue import observe_customer_rescue
from app.plays.evidence import build_play_evidence_chain
from app.plays.marketing_performance import list_marketing_performance_signals
from app.plays.outcomes import list_play_business_results
from app.plays.impact import play_impact_summary
from app.plays.readiness import org_metric_keys, resolve_play_readiness
from app.plays.revenue_recovery import list_revenue_recovery_signals
from app.plays.workflow_bindings import (
    bind_play_to_workflow,
    list_all_play_workflow_bindings,
    list_play_workflow_bindings,
    unbind_play_from_workflow,
)
from app.workflows.audit import write_audit_event
from datetime import datetime, timezone
from uuid import uuid4

from app.workflows.policy import PolicyResolutionError, resolve_policy
from app.workflows.repository import get_supabase_client, get_workflow_def

router = APIRouter(prefix="/api/plays", tags=["plays"])


class RunPlayRequest(BaseModel):
    installation_id: str = Field(..., alias="installationId", min_length=1)
    # Set when the run serves an objective plan: results are attributed to the
    # objective, and capability steps try the plan's chosen provider first.
    objective_id: str | None = Field(default=None, alias="objectiveId", max_length=64)
    capability_vendors: dict[str, str] = Field(default_factory=dict, alias="capabilityVendors")
    # Advisory references are accepted only by the confirmed opportunity handoff.
    opportunity_id: str | None = Field(default=None, alias="opportunityId", max_length=100)
    source_run_ids: dict[str, str] = Field(default_factory=dict, alias="sourceRunIds")

    # Set when the run serves a work object (e.g. an accepted proposal) and/or one
    # business entity. Both are checked against the org; needs work_loop_links_enabled.
    work_object_id: str | None = Field(default=None, alias="workObjectId", max_length=64)
    business_entity_id: str | None = Field(default=None, alias="businessEntityId", max_length=64)
    # Lineage carried into the run and its governed receipt. Accepted only on an
    # Objective execution, where Core's claim fixes the plan revision.
    plan_revision_id: str | None = Field(default=None, alias="planRevisionId", max_length=36)
    decision_id: str | None = Field(default=None, alias="decisionId", max_length=36)
    # The business briefing that offered this Play. Its values are read from there, never from the request.
    briefing_id: str | None = Field(default=None, alias="briefingId", max_length=64)
    # Which of the customers that briefing lists, where the Play is for one of them.
    briefing_item: str | None = Field(default=None, alias="briefingItem", max_length=255)

    model_config = {"populate_by_name": True}


class SaveInstallationRequest(BaseModel):
    play_version: str = Field(..., alias="playVersion", min_length=1)
    operating_mode: str = Field(..., alias="operatingMode", min_length=1)
    goal_id: str | None = Field(default=None, alias="goalId")
    status: str = "ready"
    configuration: dict[str, Any] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class BindWorkflowRequest(BaseModel):
    workflow_id: str = Field(..., alias="workflowId", min_length=1)

    model_config = {"populate_by_name": True}



def _member_org(member: tuple[dict, str, str]) -> str:
    _user, org_id, _role = member
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    return org_id


_ALLOWED_INSTALLATION_MODES = {
    "OBSERVE",
    "RECOMMEND",
    "ACT WITH APPROVAL",
    "ACT WITHIN POLICY",
}
_ALLOWED_INSTALLATION_STATUSES = {"draft", "ready", "active", "paused", "archived"}


def _template_payload(play: Any) -> dict[str, Any]:
    payload = play.as_dict()
    payload["executable"] = False
    payload["executionAuthority"] = "canonical_workflow_runtime"
    return payload


def _installation_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "orgId": row.get("org_id"),
        "playKey": row.get("play_key"),
        "playVersion": row.get("play_version"),
        "environmentName": row.get("environment_name"),
        "goalId": row.get("goal_id"),
        "operatingMode": row.get("operating_mode"),
        "status": row.get("status"),
        "configuration": row.get("configuration") or {},
        "createdAt": row.get("created_at"),
        "updatedAt": row.get("updated_at"),
    }


def _load_installation(
    client: Any,
    *,
    org_id: str,
    play_key: str,
    environment_name: str,
    installation_id: str | None = None,
) -> dict[str, Any] | None:
    query = (
        client.table("play_installations")
        .select("*")
        .eq("org_id", org_id)
        .eq("play_key", play_key)
        .eq("environment_name", environment_name)
    )
    if installation_id:
        query = query.eq("id", installation_id)
    rows = query.limit(1).execute().data or []
    return dict(rows[0]) if rows else None


def _installations_by_play(client: Any, *, org_id: str, environment_name: str) -> dict[str, dict[str, Any]]:
    """Every Play installation for this org and environment, keyed by Play key (one read)."""
    try:
        rows = (
            client.table("play_installations")
            .select("*")
            .eq("org_id", org_id)
            .eq("environment_name", environment_name)
            .execute()
            .data
            or []
        )
    except Exception:  # noqa: BLE001 - the catalog stays readable without installation state
        return {}
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("play_key") or "").strip().lower()
        if key:
            out[key] = _installation_public(dict(row))
    return out


def _earned_modes(readiness: Any) -> set[str]:
    earned: set[str] = set()
    if readiness.observe_ready:
        earned.add("OBSERVE")
    if readiness.recommend_ready:
        earned.add("RECOMMEND")
    if readiness.act_with_approval_ready:
        earned.add("ACT WITH APPROVAL")
    if readiness.act_within_policy_ready:
        earned.add("ACT WITHIN POLICY")
    return earned


def _observed_signals(settings: Any, client: Any, org_id: str) -> set[str] | None:
    """This org's recent signals when Play signal evaluation is on, else None."""
    from app.plays.signal_evidence import (
        org_observed_signals,
        signal_evaluation_enabled,
    )

    if not signal_evaluation_enabled(settings):
        return None
    return org_observed_signals(client, org_id)


def _resolve_current_readiness(
    *,
    play: Any,
    client: Any,
    org_id: str,
    environment_name: str,
    settings: Any = None,
) -> Any:
    connected = connected_vendors(client, org_id, environment_name)
    return resolve_play_readiness(
        play,
        connected_vendors=connected,
        client=client,
        org_id=org_id,
        policy_authorized_actions=set(),
        observed_signals=_observed_signals(settings, client, org_id),
    )


@router.get("")
def list_plays(
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    org_id = _member_org(member)
    client = get_supabase_client(settings)
    connected = connected_vendors(client, org_id, environment_name)
    # One read each for metrics and workflow bindings, shared by every Play,
    # instead of two queries per Play (~100 sequential calls per page load).
    metric_keys = org_metric_keys(client, org_id)
    observed_signals = _observed_signals(settings, client, org_id)
    bindings_by_play = list_all_play_workflow_bindings(client, org_id)
    installations = _installations_by_play(client, org_id=org_id, environment_name=environment_name)
    items = []
    for play in platform_play_templates():
        readiness = resolve_play_readiness(
            play,
            connected_vendors=connected,
            client=client,
            org_id=org_id,
            policy_authorized_actions=set(),
            observed_signals=observed_signals,
            metric_keys=metric_keys,
        )
        bindings = bindings_by_play.get(play.key.strip().lower(), [])
        items.append(
            {
                "play": _template_payload(play),
                "readiness": readiness.as_dict(),
                "workflowBindings": bindings,
                "workflowBindingCount": len(bindings),
                # The authority this org has actually switched on (None until set up);
                # readiness above is what it has earned.
                "installation": installations.get(play.key.strip().lower()),
            }
        )
    return {
        "plays": items,
        "count": len(items),
        "executionAuthority": "canonical_workflow_runtime",
        "policyNote": (
            "ACT WITHIN POLICY is not inferred by this read endpoint. "
            "It requires an effective runtime policy evaluation for a specific agent/action/context."
        ),
    }


@router.get("/impact")
def get_play_impact(
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    settings: Annotated[Settings, Depends(get_settings)],
    range: Annotated[str | None, Query(pattern="^(7d|30d|90d|365d|all)$")] = None,
) -> dict[str, Any]:
    org_id = _member_org(member)
    client = get_supabase_client(settings)
    return play_impact_summary(client, org_id, range_key=range)


@router.get("/{play_key}/installation")
def get_play_installation(
    play_key: str,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    play = get_platform_play(play_key)
    if play is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Play not found")
    org_id = _member_org(member)
    client = get_supabase_client(settings)
    row = _load_installation(
        client,
        org_id=org_id,
        play_key=play.key,
        environment_name=environment_name,
    )
    return {"installation": _installation_public(row) if row else None}


@router.put("/{play_key}/installation")
def save_play_installation(
    play_key: str,
    body: SaveInstallationRequest,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    user, org_id, _role = member
    if not org_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    play = get_platform_play(play_key)
    if play is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Play not found")
    mode = str(body.operating_mode or "").strip()
    if mode not in _ALLOWED_INSTALLATION_MODES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid operating mode")
    install_status = str(body.status or "ready").strip()
    if install_status not in _ALLOWED_INSTALLATION_STATUSES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid installation status")

    client = get_supabase_client(settings)
    readiness = _resolve_current_readiness(
        play=play,
        client=client,
        org_id=org_id,
        environment_name=environment_name,
        settings=settings,
    )
    earned = _earned_modes(readiness)
    if mode not in earned:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Play has not earned that operating mode yet. Complete readiness requirements first.",
        )
    if mode == "ACT WITHIN POLICY" and not readiness.act_within_policy_ready:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Act within policy requires effective runtime action authorization and is not available yet.",
        )

    now = datetime.now(timezone.utc).isoformat()
    payload = {
        "org_id": org_id,
        "environment_name": environment_name,
        "play_key": play.key,
        "play_version": body.play_version,
        "goal_id": body.goal_id or None,
        "operating_mode": mode,
        "status": install_status,
        "configuration": body.configuration or {},
        "created_by": user.get("user_id"),
        "updated_at": now,
    }
    result = (
        client.table("play_installations")
        .upsert(payload, on_conflict="org_id,environment_name,play_key")
        .execute()
    )
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not save Play setup")
    return {"installation": _installation_public(dict(rows[0]))}

@router.get("/customer-rescue/observe")
async def observe_customer_rescue_play(
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: int = Query(default=25, ge=1, le=100),
) -> dict[str, Any]:
    org_id = _member_org(member)
    client = get_supabase_client(settings)
    play = get_platform_play("customer-rescue")
    assert play is not None
    connected = connected_vendors(client, org_id, environment_name)
    readiness = resolve_play_readiness(
        play,
        connected_vendors=connected,
        client=client,
        org_id=org_id,
        policy_authorized_actions=set(),
        observed_signals=_observed_signals(settings, client, org_id),
    )
    observed = await observe_customer_rescue(
        org_id,
        settings=settings,
        client=client,
        limit=limit,
    )
    return {
        "playKey": play.key,
        "readiness": readiness.as_dict(),
        **observed,
    }


@router.get("/marketing-performance/observe")
def observe_marketing_performance(
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    org_id = _member_org(member)
    client = get_supabase_client(settings)
    play = get_platform_play("marketing-performance")
    assert play is not None
    connected = connected_vendors(client, org_id, environment_name)
    readiness = resolve_play_readiness(
        play,
        connected_vendors=connected,
        client=client,
        org_id=org_id,
        policy_authorized_actions=set(),
        observed_signals=_observed_signals(settings, client, org_id),
    )
    signals = list_marketing_performance_signals(client, org_id, limit=limit)
    return {
        "playKey": play.key,
        "mode": "OBSERVE",
        "readiness": readiness.as_dict(),
        "signals": signals,
        "count": len(signals),
        "actionTaken": False,
        "truthRule": (
            "Marketing performance movement is not pipeline or revenue attribution. "
            "Business impact requires source-linked outcome evidence."
        ),
    }


@router.get("/revenue-recovery/observe")
def observe_revenue_recovery(
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """Read existing revenue-recovery signals without taking external action."""
    org_id = _member_org(member)
    client = get_supabase_client(settings)
    play = get_platform_play("revenue-recovery")
    assert play is not None
    connected = connected_vendors(client, org_id, environment_name)
    readiness = resolve_play_readiness(
        play,
        connected_vendors=connected,
        client=client,
        org_id=org_id,
        policy_authorized_actions=set(),
        observed_signals=_observed_signals(settings, client, org_id),
    )
    signals = list_revenue_recovery_signals(client, org_id, limit=limit)
    return {
        "playKey": play.key,
        "mode": "OBSERVE",
        "readiness": readiness.as_dict(),
        "signals": signals,
        "count": len(signals),
        "actionTaken": False,
        "verifiedRecoveredRevenue": None,
        "truthRule": (
            "Detected overdue invoices or stalled deals are opportunities, not recovered revenue. "
            "Recovered revenue is reported only after source-of-record verification."
        ),
    }


@router.get("/{play_key}/readiness")
def get_play_readiness(
    play_key: str,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    play = get_platform_play(play_key)
    if play is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Play not found")
    org_id = _member_org(member)
    client = get_supabase_client(settings)
    connected = connected_vendors(client, org_id, environment_name)
    readiness = resolve_play_readiness(
        play,
        connected_vendors=connected,
        client=client,
        org_id=org_id,
        policy_authorized_actions=set(),
        observed_signals=_observed_signals(settings, client, org_id),
    )
    bindings = list_play_workflow_bindings(client, org_id, play.key)
    return {
        "play": _template_payload(play),
        "readiness": readiness.as_dict(),
        "workflowBindings": bindings,
        "workflowBindingCount": len(bindings),
        "executionAuthority": "canonical_workflow_runtime",
    }






@router.post("/{play_key}/runs")
async def run_play(
    play_key: str,
    body: RunPlayRequest,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    if body.opportunity_id is not None or body.source_run_ids:
        raise HTTPException(status_code=409, detail="Use the confirmed opportunity handoff")
    return await _run_play(play_key, body, member, environment_name, settings)


def _run_lineage(body: RunPlayRequest, objective_claim: ObjectivePlayClaim | None, play_key: str = "") -> dict[str, str]:
    """Plan revision and decision ids for this run, or a refusal.

    Only an Objective execution carries them, so a manual Play run cannot attach
    credit lineage to itself. The plan revision is the one Core's claim fixed; a
    different value is refused. The decision id is derived on the server from the
    claim and this Play's step key; a client may only name that same value.
    """
    from uuid import UUID

    from app.services.objective_decision_lineage import (
        UNRESOLVED_DETAIL,
        plan_decision_id,
    )

    supplied = {"plan_revision_id": body.plan_revision_id, "decision_id": body.decision_id}
    if objective_claim is None:
        if any(value is not None for value in supplied.values()):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="Plan and decision ids are accepted only on Objective execution")
        return {}
    for value in supplied.values():
        try:
            if value is not None and str(UUID(value)) != value:
                raise ValueError
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="Plan and decision ids must be canonical UUIDs") from exc
    if body.plan_revision_id is not None and body.plan_revision_id != objective_claim.revision:
        raise ObjectiveClaimConflict("Plan revision does not match the Objective claim")
    derived = plan_decision_id(org_id=objective_claim.org_id, objective_id=objective_claim.objective_id,
                               revision_id=objective_claim.revision, step_key=play_key)
    if body.decision_id is not None and body.decision_id != derived:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=UNRESOLVED_DETAIL)
    return {"plan_revision_id": objective_claim.revision, "decision_id": derived}


def objective_workflow_definition(client: Any, *, org_id: str, workflow_id: str, workflow: dict[str, Any],
                                  environment_name: str, ticket_trigger=None, vendors=None) -> tuple[dict[str, Any], dict[str, Any]]:
    """The active definition an Objective run executes, and the parameters it starts with.

    An Objective run starts with no caller parameters, so every runtime input the
    definition binds must come from the workflow itself (``_require_objective_workflow_inputs``).
    """
    from app.services.vertical_workflow_helper import enrich_vertical_workflow_parameters
    from app.workflows.definition_resolver import resolve_executable_definition
    from app.workflows.repository import get_active_workflow_version

    active = get_active_workflow_version(client, org_id, workflow_id, environment_name)
    if not active or not active.get("definition"):
        raise HTTPException(status_code=409, detail="Linked workflow has no active definition")
    raw = active["definition"] if ticket_trigger is None else ticket_trigger.bind(
        client, org_id, workflow_id, environment_name, active, vendors)
    definition = resolve_executable_definition(client, org_id, workflow_id, raw, environment_name)
    parameters = enrich_vertical_workflow_parameters(
        org_id, workflow_id, {}, workflow, client=client, environment_name=environment_name
    )
    return definition, parameters


def _require_opportunity_evidence_read(play_key: str, workflow_id: str, definition: dict[str, Any]) -> None:
    """Refuse older installed Meeting to Opportunity workflows that lack their read gate."""
    if play_key != "meeting-to-opportunity":
        return
    from app.services.objective_baseline import first_write_follows_evidence_read

    if not first_write_follows_evidence_read(definition):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "objective_evidence_read_required", "workflowId": workflow_id},
        )


def play_start_preflight(client: Any, settings: Settings, *, org_id: str, environment_name: str, play: Any,
                         installation: dict[str, Any], require_active_definition: bool = False,
                         require_objective_inputs: bool = False,
                         require_evidence_read: bool = False) -> list[dict[str, Any]]:
    """Every check a Play run must pass before any workflow starts; raises the refusal.

    The one definition of "startable": ``_run_play`` calls it, and so does Core
    before it stores unattended consent, so the two cannot disagree. Returns the
    Play's workflow bindings. ``require_objective_inputs`` adds the Objective run's
    own input check on the unprepared definition, which ``_run_play`` applies in its
    loop after any prepared-binding compile. ``require_evidence_read`` (with it) also
    requires that the definition's first write follows a read that stops the run when
    it returns no records; Core's auto-confirm asks for it (owner decision 2, #638).
    """
    mode = str(installation.get("operating_mode") or "OBSERVE")
    if mode not in {"ACT WITH APPROVAL", "ACT WITHIN POLICY"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This operating mode does not permit external actions. Choose an action mode after readiness is satisfied.",
        )

    connected = connected_vendors(client, org_id, environment_name)
    readiness = resolve_play_readiness(
        play,
        connected_vendors=connected,
        client=client,
        org_id=org_id,
        policy_authorized_actions=set(),
        observed_signals=_observed_signals(settings, client, org_id),
    )
    if mode == "ACT WITH APPROVAL" and not readiness.act_with_approval_ready:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Play is not ready to act with approval")
    if mode == "ACT WITHIN POLICY":
        # Slice 4 deliberately fails closed until effective action-level policy
        # authorization can be proven for this concrete execution context.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Act within policy requires effective runtime action authorization and is not available for this Play run yet.",
        )

    bindings = list_play_workflow_bindings(client, org_id, play.key)
    if not bindings:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No workflows are linked to this Play")
    for binding in bindings:
        workflow_id = str(binding.get("workflowId") or "")
        workflow = get_workflow_def(client, org_id, workflow_id)
        if not workflow:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Linked workflow {workflow_id} no longer exists")
        try:
            required_approvals, _roles = resolve_policy(client, org_id, workflow_id, "execute")
        except PolicyResolutionError as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Workflow policy resolution failed") from exc
        if required_approvals < 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Linked workflow {workflow_id} must require approval before this Play can run in Act with approval mode",
            )
        if require_objective_inputs:
            from app.routers.workflows import _require_objective_workflow_inputs

            definition, parameters = objective_workflow_definition(
                client, org_id=org_id, workflow_id=workflow_id, workflow=workflow, environment_name=environment_name)
            _require_objective_workflow_inputs(definition, parameters)
            if require_evidence_read:
                from app.services.objective_baseline import first_write_follows_evidence_read

                if not first_write_follows_evidence_read(definition):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"code": "objective_evidence_read_required", "workflowId": workflow_id},
                    )
        elif require_active_definition:
            from app.workflows.repository import get_active_workflow_version

            active = get_active_workflow_version(client, org_id, workflow_id, environment_name)
            if not active or not active.get("definition"):
                raise HTTPException(status_code=409, detail="Linked workflow has no active definition")
    return bindings


def _inputs_from_briefing(client: Any, org_id: str, role: str, environment_name: str, play_key: str,
                          body: RunPlayRequest, objective_claim: Any, bindings: list[dict[str, Any]]) -> dict[str, Any]:
    """What the Play runs with, or a refusal before anything is made. Those are 422s: a 409 on a start means it may have begun."""
    from app.auth.platform_admin import is_org_admin_role
    from app.services.briefing_run_inputs import AppsUnread, BriefingOptionUnavailable, briefing_run_inputs, needs_briefing

    if not needs_briefing(play_key):
        raise HTTPException(status_code=422, detail="This Play doesn't start from a briefing.")
    if not is_org_admin_role(role):
        raise HTTPException(status_code=403, detail="Only owners and admins can start what the business briefing suggests.")
    if environment_name != "production":  # Its figures are Production's, and so are its campaigns.
        raise HTTPException(status_code=422, detail="The business briefing is about Production. Switch to Production to start this.")
    if objective_claim is not None:
        raise HTTPException(status_code=422, detail="Start this from the business briefing, not from a Goal's plan.")
    play = get_platform_play(play_key)
    definitions = [(get_workflow_def(client, org_id, str(b.get("workflowId") or "")) or {}).get("definition") or {} for b in bindings]
    actions = [{str((step.get("config") or {}).get("action")) for step in d.get("steps") or []} for d in definitions]
    if not all(any({a, a.replace("google_ads.", "googleads.")} & held for a in group) for group in play.write_action_groups for held in actions):
        # Installed while an app was missing, its steps were left out. An approval of nothing would look like a change made.
        raise HTTPException(status_code=422, detail="This Play was set up before its apps were connected. Install it again, then start it.")
    try:
        return briefing_run_inputs(client, org_id, body.briefing_id, play_key, item=body.briefing_item)
    except AppsUnread as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except BriefingOptionUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@to_the_end
async def _run_play(play_key: str, body: RunPlayRequest, member: tuple,
                    environment_name: str, settings: Settings, *,
                    objective_claim: ObjectivePlayClaim | None = None, reviewer=None,
                    prepared_revision: str | None = None, continuation: bool = False, ticket_trigger=None,
                    agent_job_id: str | None = None,
                    expected_workflow_id: str | None = None) -> dict[str, Any]:
    """Start a Play by delegating each bound workflow to canonical execution.

    ACT WITH APPROVAL is fail-closed: every bound workflow must already require
    approval under canonical workflow policy before any workflow is started.
    """
    user, org_id, _role = member
    play = get_platform_play(play_key)
    if play is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Play not found")
    client = get_supabase_client(settings)
    def replay(row: dict) -> dict:
        return {"playRunId": row["id"], "status": row.get("status"),
                "objectiveReplay": True, "executionAuthority": "canonical_workflow_runtime"}

    resume_ticket = False
    run_lineage = _run_lineage(body, objective_claim, play_key)
    if objective_claim is not None:
        if (objective_claim.org_id != org_id or objective_claim.actor_id != user.get("user_id")
                or objective_claim.objective_id != body.objective_id
                or active_environment_id(client, org_id, environment_name) != objective_claim.environment_id):
            raise ObjectiveClaimConflict("Objective execution scope changed")
        prior = existing_objective_claim(client, objective_claim, play_key=play.key)
        if prior is None and continuation:
            # One execution per revision step: unattended continuation never starts a step
            # that any member already started; it reports that run instead.
            from app.services.objective_execution_scope import revision_step_run

            prior = revision_step_run(client, objective_claim, play_key=play.key)
        if prior is not None:
            resume_ticket = (ticket_trigger is not None and ticket_trigger.delivery is not None
                             and prior.get("status") == "running" and prior.get("workflow_run_ids") == [])
            if not resume_ticket:
                return replay(prior)

    researched = None
    if body.objective_id:
        from app.services.objective_research_confirmation import execution_blocker, valid_id
        from app.services.objective_capability_composer import load_objective

        if valid_id(body.objective_id):
            researched = load_objective(client, org_id, body.objective_id)
            if researched:
                blocker = execution_blocker(researched, objective_claim.revision if objective_claim else None)
                if blocker:
                    raise HTTPException(status_code=409, detail=blocker)
                from app.services.objective_research_lifecycle import new_dispatch_blocker

                blocker = new_dispatch_blocker(researched, now=datetime.now(timezone.utc))
                if (not blocker and researched.get("status") == "active"
                        and ((researched.get("success_metrics") or {}).get("contract") or {}).get("targetConfirmation")):
                    from app.services.objective_capability_composer import objective_progress

                    progress = objective_progress(client, org_id, body.objective_id)
                    blocker = new_dispatch_blocker(researched, now=datetime.now(timezone.utc), progress=progress)
                if blocker:
                    raise HTTPException(status_code=409, detail=blocker)

    installation = _load_installation(
        client,
        org_id=org_id,
        play_key=play.key,
        environment_name=environment_name,
        installation_id=body.installation_id,
    )
    if not installation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Play setup not found")
    from app.services.work_loop_links import WorkLoopLinkError, resolve_run_links

    try:
        work_object, business_entity_id = resolve_run_links(
            client,
            settings,
            org_id=org_id,
            work_object_id=body.work_object_id,
            business_entity_id=body.business_entity_id,
        )
    except WorkLoopLinkError as exc:
        code = status.HTTP_422_UNPROCESSABLE_ENTITY if "not enabled" in str(exc) else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    work_object_id = str(work_object["id"]) if work_object else None
    mode = str(installation.get("operating_mode") or "OBSERVE")
    if continuation and objective_claim is None:
        raise HTTPException(status_code=409, detail="Continuation requires a canonical Objective claim")
    bindings = play_start_preflight(
        client, settings, org_id=org_id, environment_name=environment_name, play=play, installation=installation,
        **({"require_active_definition": True, "require_objective_inputs": True,
            "require_evidence_read": True} if continuation else {}),
    )

    lineage = None
    opportunity_environment_id = None
    opportunity_metadata = {}
    if any((body.opportunity_id is not None, bool(body.source_run_ids), agent_job_id is not None,
            expected_workflow_id is not None)):
        # These are advisory references, not an Objective claim or approval.
        if (objective_claim is not None or body.objective_id is not None
                or not body.opportunity_id or set(body.source_run_ids) != {"crm", "analytics"}
                or not expected_workflow_id or len(bindings) != 1
                or str(bindings[0].get("workflowId")) != str(expected_workflow_id)):
            raise HTTPException(status_code=409, detail="Opportunity handoff binding changed")
        try:
            from app.services.opportunity_handoff_scope import require_opportunity_workspace
            if agent_job_id is not None:
                from app.operators.agent_run_binding import resolve_completed_agent_play_lineage

                lineage = resolve_completed_agent_play_lineage(
                    client, org_id=org_id, actor_id=user.get("user_id"), environment=environment_name,
                    job_id=agent_job_id, opportunity_id=body.opportunity_id,
                    source_run_ids=body.source_run_ids, play_key=play.key,
                    installation_id=body.installation_id, workflow_id=str(expected_workflow_id),
                )
            opportunity_environment_id = require_opportunity_workspace(
                client, org_id=org_id, environment_name=environment_name,
                source_run_ids=body.source_run_ids,
                agent_run_id=lineage["agent_run_id"] if lineage else None,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail="Opportunity evidence or agent lineage unavailable") from exc
        opportunity_metadata = {
            "opportunity_id": body.opportunity_id,
            "source_run_ids": dict(body.source_run_ids),
            "opportunity_environment_id": opportunity_environment_id,
            **({"agent_lineage": lineage} if lineage else {}),
        }

    prepared_kwargs = {}
    if ticket_trigger is not None:
        if (objective_claim is None or prepared_revision is not None or mode != "ACT WITH APPROVAL"
                or play.key != "sla-rescue" or len(bindings) != 1):
            raise HTTPException(409, "SLA Rescue requires one approval-bound workflow")
        prepared_kwargs = {"ticket_trigger": ticket_trigger}
    if prepared_revision is not None and (objective_claim is None or len(bindings) != 1
                                          or objective_claim.revision != prepared_revision):
        raise HTTPException(status_code=409, detail="Prepared Objective workflow binding changed")

    # The shared preflight checked policy before any workflow starts. The Objective
    # path additionally validates the exact parameter binding after any preparation.
    for binding in bindings if objective_claim is not None else ():
        workflow_id = str(binding.get("workflowId") or "")
        workflow = get_workflow_def(client, org_id, workflow_id)
        if not workflow:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Linked workflow {workflow_id} no longer exists")
        from app.routers.workflows import _require_objective_workflow_inputs
        definition, parameters = objective_workflow_definition(
            client, org_id=org_id, workflow_id=workflow_id, workflow=workflow, environment_name=environment_name,
            **({"ticket_trigger": ticket_trigger, "vendors": body.capability_vendors} if ticket_trigger is not None else {}),
        )
        if prepared_revision is not None:
            from app.services.objective_capability_binding import (
                BindingScope, CapabilityBindingRequired, compile_objective_approval_candidate,
            )
            from app.services.objective_capability_composer import load_objective

            scope = BindingScope(org_id, environment_name, objective_claim.environment_id,
                                 objective_claim.actor_id, objective_claim.objective_id, prepared_revision, play.key)
            current = load_objective(client, org_id, scope.objective_id) or {}
            try:
                candidate = compile_objective_approval_candidate(
                    scope=scope, prepared_plan=current.get("plan") or {}, definition=definition)
            except CapabilityBindingRequired as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            definition = candidate["definition"]
            prepared_kwargs = {"prepared_objective_scope": scope,
                               "prepared_objective_digest": candidate["approval_scope"]["definition_digest"]}
        _require_objective_workflow_inputs(definition, parameters)
        _require_opportunity_evidence_read(play.key, workflow_id, definition)

    from app.routers.workflows import ExecuteRequest, _execute_workflow, execute_workflow
    from app.services.briefing_run_inputs import ALREADY_STARTED, needs_briefing, start_id, take_failed_start

    from_briefing = {}
    if body.briefing_id or needs_briefing(play.key):
        from_briefing = _inputs_from_briefing(client, org_id, _role, environment_name, play.key, body, objective_claim, bindings)

    play_run_id = objective_claim.run_id if objective_claim is not None else str(uuid4())
    if from_briefing:
        play_run_id = start_id(org_id, body.briefing_id, play.key, body.briefing_item)
    play_row = {
        "id": play_run_id,
        "org_id": org_id,
        "installation_id": body.installation_id,
        "play_key": play.key,
        "play_version": play.version,
        "operating_mode": mode,
        "trigger_type": "webhook" if ticket_trigger is not None else "manual",
        "status": "running",
        "workflow_run_ids": [],
        "created_by": user.get("user_id"),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "metadata": {
            "execution_authority": "canonical_workflow_runtime",
            **opportunity_metadata,
            **({"briefing_id": body.briefing_id} if from_briefing else {}),
            **({"work_object_id": work_object_id} if work_object_id else {}),
            **({"business_entity_id": business_entity_id} if business_entity_id else {}),
        },
    }
    if objective_claim is not None:
        play_row["metadata"]["objective_id"] = objective_claim.objective_id
        play_row["metadata"]["objective_execution"] = objective_claim.marker()
        play_row["metadata"].update(run_lineage)
        if objective_claim.intervention_slot:
            from app.services.objective_intervention_policy import history_for_objective, prior_play_blocker

            blocker = prior_play_blocker(
                history_for_objective(client, org=org_id, objective=objective_claim.objective_id),
                org=org_id, objective=objective_claim.objective_id, workspace=objective_claim.environment_id,
                play_key=play.key,
                confirmation=((researched or {}).get("success_metrics") or {}).get("contract", {}).get("targetConfirmation"))
            if blocker:
                # A same-revision concurrent winner may have arrived after the initial replay check.
                prior = existing_objective_claim(client, objective_claim, play_key=play.key)
                if prior is not None:
                    return replay(prior)
                raise ObjectiveClaimConflict(blocker)
        if ticket_trigger is not None:
            ticket_trigger.claim_event(client, objective_claim)
            play_row["metadata"]["ticket_workflow_run_id"] = ticket_trigger.workflow_run_id(objective_claim)
        if resume_ticket:
            ticket_trigger.require_reservation(client, objective_claim, play_row)
        else:
            prior = reserve_objective_play(client, play_row, objective_claim)
            if prior is not None:
                return replay(prior)
    else:
        from postgrest.exceptions import APIError

        try:
            client.table("play_runs").insert(play_row).execute()
        except APIError as exc:
            if not from_briefing or exc.code != "23505":
                raise
            if not take_failed_start(client, org_id, play_row):
                # Known, so a 422: a 409 on a start means it may have begun.
                raise HTTPException(status_code=422, detail=ALREADY_STARTED) from exc

    workflow_runs: list[dict[str, Any]] = []
    run_ids: list[str] = []
    try:
        for binding in bindings:
            workflow_id = str(binding.get("workflowId") or "")
            execute = _execute_workflow if objective_claim is not None or opportunity_environment_id is not None or from_briefing else execute_workflow
            result = await execute(
                ExecuteRequest(
                    workflow_id=workflow_id,
                    playKey=play.key,
                    parameters={
                        **from_briefing,
                        "play": {
                            "key": play.key,
                            "version": play.version,
                            "installation_id": body.installation_id,
                            "run_id": play_run_id,
                            "operating_mode": mode,
                            "execution_authority": "canonical_workflow_runtime",
                            **opportunity_metadata,
                            "objective_id": body.objective_id,
                            **run_lineage,
                            "capability_vendors": dict(body.capability_vendors or {}),
                            **({"work_object_id": work_object_id} if work_object_id else {}),
                            **({"business_entity_id": business_entity_id} if business_entity_id else {}),
                        }
                    },
                ),
                current_user=user,
                org_id=org_id,
                environment_name=environment_name,
                settings=settings,
                **prepared_kwargs,
                **({"from_briefing": True} if from_briefing else {}),
                **({"opportunity_environment_id": opportunity_environment_id}
                   if opportunity_environment_id is not None else {}),
                **({"objective_environment_id": objective_claim.environment_id,
                    "objective_claim": objective_claim, "reviewer": reviewer} if objective_claim is not None else {}),
            )
            workflow_run_id = str(result.get("run_id") or "")
            if workflow_run_id:
                run_ids.append(workflow_run_id)
            workflow_runs.append({
                "workflowId": workflow_id,
                "runId": workflow_run_id,
                "status": result.get("status"),
                "approvalRequired": bool(result.get("approval_required")),
            })
        aggregate_status = "awaiting_approval" if any(row["approvalRequired"] for row in workflow_runs) else "running"
        if ticket_trigger is not None:
            ticket_trigger.link(client, objective_claim, run_ids, aggregate_status)
        else:
            client.table("play_runs").update({
                "workflow_run_ids": run_ids,
                "status": aggregate_status,
            }).eq("id", play_run_id).eq("org_id", org_id).execute()
    except Exception:
        if ticket_trigger is not None:
            # An insert or link may have committed. Only the authorized relay
            # may reconcile it. A failed contender must never erase the winner.
            raise
        client.table("play_runs").update({
            "workflow_run_ids": run_ids,
            "status": "partial_success" if run_ids else "failed",
        }).eq("id", play_run_id).eq("org_id", org_id).execute()
        raise

    work_object_linked = False
    if work_object is not None:
        from app.services.work_loop_links import link_play_run

        work_object_linked = link_play_run(
            client,
            settings,
            org_id=org_id,
            work_object=work_object,
            play_run_id=play_run_id,
            play_key=play.key,
            workflow_runs=workflow_runs,
            actor_id=user.get("user_id"),
            goal_id=body.objective_id or installation.get("goal_id"),
        )

    write_audit_event(
        client,
        org_id=org_id,
        actor_id=user.get("user_id"),
        action="play.run.started",
        resource_type="play_run",
        resource_id=play_run_id,
        metadata={
            "play_key": play.key,
            "installation_id": body.installation_id,
            "operating_mode": mode,
            "workflow_run_ids": run_ids,
            "execution_authority": "canonical_workflow_runtime",
            **({"work_object_id": work_object_id} if work_object_id else {}),
            **({"business_entity_id": business_entity_id} if business_entity_id else {}),
        },
    )
    response: dict[str, Any] = {
        "playRunId": play_run_id,
        "status": aggregate_status,
        "operatingMode": mode,
        "workflowRuns": workflow_runs,
        "executionAuthority": "canonical_workflow_runtime",
    }
    if work_object_id:
        response["workObjectId"] = work_object_id
        response["workObjectLinked"] = work_object_linked
    if business_entity_id:
        response["businessEntityId"] = business_entity_id
    return response


@router.get("/{play_key}/workflow-bindings")
def get_play_workflow_bindings(
    play_key: str,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    play = get_platform_play(play_key)
    if play is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Play not found")
    org_id = _member_org(member)
    client = get_supabase_client(settings)
    bindings = list_play_workflow_bindings(client, org_id, play.key)
    return {
        "playKey": play.key,
        "workflowBindings": bindings,
        "count": len(bindings),
        "executionAuthority": "canonical_workflow_runtime",
    }


@router.post("/{play_key}/workflow-bindings")
def create_play_workflow_binding(
    play_key: str,
    body: BindWorkflowRequest,
    admin: Annotated[tuple, Depends(require_admin)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    user, org_id = admin
    client = get_supabase_client(settings)
    try:
        binding = bind_play_to_workflow(
            client,
            org_id,
            play_key=play_key,
            workflow_id=body.workflow_id,
            actor_id=str(user.get("user_id") or "") or None,
            environment_name=environment_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    write_audit_event(
        client,
        org_id=org_id,
        actor_id=user.get("user_id"),
        action="play.workflow.bound",
        resource_type="workflow",
        resource_id=body.workflow_id,
        metadata={
            "play_key": play_key,
            "environment": environment_name,
            "execution_authority": "canonical_workflow_runtime",
        },
    )
    return binding


@router.delete("/{play_key}/workflow-bindings/{workflow_id}")
def delete_play_workflow_binding(
    play_key: str,
    workflow_id: str,
    admin: Annotated[tuple, Depends(require_admin)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    user, org_id = admin
    client = get_supabase_client(settings)
    try:
        result = unbind_play_from_workflow(
            client,
            org_id,
            play_key=play_key,
            workflow_id=workflow_id,
            environment_name=environment_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    write_audit_event(
        client,
        org_id=org_id,
        actor_id=user.get("user_id"),
        action="play.workflow.unbound",
        resource_type="workflow",
        resource_id=workflow_id,
        metadata={"play_key": play_key, "environment": environment_name},
    )
    return result


@router.get("/{play_key}/outcomes/{outcome_id}/evidence")
def get_play_outcome_evidence(
    play_key: str,
    outcome_id: str,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    play = get_platform_play(play_key)
    if play is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Play not found")
    org_id = _member_org(member)
    client = get_supabase_client(settings)
    chain = build_play_evidence_chain(
        client,
        org_id,
        outcome_id,
        play_key=play.key,
    )
    if chain is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Play business result not found",
        )
    return {
        "playKey": play.key,
        "evidence": chain,
    }


@router.get("/{play_key}/outcomes")
def get_play_outcomes(
    play_key: str,
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    play = get_platform_play(play_key)
    if play is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Play not found")
    org_id = _member_org(member)
    client = get_supabase_client(settings)
    rows = list_play_business_results(client, org_id, play_key=play.key, limit=limit)
    return {
        "playKey": play.key,
        "outcomes": rows,
        "count": len(rows),
        "truthRule": "Execution success is not business success; verified business results require source-of-record evidence.",
    }


@router.get("/qualified-prospecting/reviews")
def list_prospect_reviews(
    member: Annotated[tuple[dict, str, str], Depends(require_org_member)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: int = Query(default=50, ge=1, le=100),
) -> dict[str, Any]:
    """Tenant-filtered persisted contacts awaiting qualification review.

    Read-only: changing CRM status requires a separate server-side gate.
    """
    from app.plays.prospecting_reviews import list_reviews
    org_id = _member_org(member)
    client = get_supabase_client(settings)
    return {"items": list_reviews(client, org_id, limit=limit),
            "crmWriteEnabled": False, "outreachEnabled": False}


@router.post("/qualified-prospecting/webhooks/smartlead")
async def smartlead_delivery_webhook(request: Request,
    settings: Annotated[Settings, Depends(get_settings)]) -> dict[str, Any]:
    """Signed Smartlead delivery webhook with database-derived tenant identity.

    Signature verification occurs on original body. Event ID is the provider's
    X-Request-Id. Only existing tenant-owned lead mappings can be updated.
    """
    import json
    import os
    from app.plays.prospecting_webhook_auth import ingest_verified_event
    secret = (os.environ.get("SMARTLEAD_WEBHOOK_SIGNING_SECRET") or "").strip()
    if not secret:
        raise HTTPException(status_code=503,detail="Smartlead webhook signing secret not configured")
    body=await request.body()
    if len(body)>1_000_000:
        raise HTTPException(status_code=413,detail="Webhook body too large")
    signature=request.headers.get("x-smartlead-signature","")
    event_id=request.headers.get("x-request-id","")
    if not event_id or len(event_id)>256:
        raise HTTPException(status_code=400,detail="Missing valid event identifier")
    try:
        payload=json.loads(body)
        if not isinstance(payload,dict): raise ValueError("Invalid payload")
        event_type=str(payload.get("event_type") or payload.get("event") or "").lower()
        mappings={"email_sent":"sent","first_email_sent":"sent",
          "email_replied":"replied","email_reply":"replied",
          "email_bounced":"bounced","email_bounce":"bounced",
          "lead_unsubscribed":"unsubscribed","unsubscribed":"unsubscribed"}
        event_type=mappings.get(event_type,event_type)
        lead_id=str(payload.get("lead_id") or "").strip()
        if not lead_id or not event_type:
            raise ValueError("Missing provider lead or event")
        result=ingest_verified_event(get_supabase_client(settings),body=body,
            signature=signature,secret=secret,provider="smartlead",
            event_id=event_id,lead_id=lead_id,event_type=event_type)
        return {"ok":True,"duplicate":result["duplicate"]}
    except PermissionError:
        raise HTTPException(status_code=403,detail="Unverified webhook or unmapped lead")
    except (ValueError,TypeError):
        raise HTTPException(status_code=400,detail="Invalid Smartlead webhook")
