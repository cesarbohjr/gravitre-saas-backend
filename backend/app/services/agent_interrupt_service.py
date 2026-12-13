"""Human-in-the-loop interrupt channel — pause/cancel before next tool/step (STA-108)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from app.workflows.audit import write_audit_event

TargetType = Literal["agent_job", "workflow_run", "operator_session"]
InterruptSignal = Literal["pause", "cancel"]
InterruptSource = Literal["ui", "slack", "api"]

AUDIT_INTERRUPT_REQUESTED = "agent.interrupt.requested"
AUDIT_INTERRUPT_ACK = "agent.interrupt.acknowledged"


class RunNotPausable(ValueError):
    """A workflow run can be paused only while it is running (GOV-Q1)."""


class PauseNotAuthorized(ValueError):
    """Only an organization administrator may pause a workflow run (GOV-Q1)."""


def actor_is_org_admin(client: Any, org_id: str, user_id: str | None) -> bool:
    """The same rule as ``require_admin``: a platform admin or an org admin role."""
    from app.auth.dependencies import is_org_admin_role, is_platform_admin

    if not user_id:
        return False
    if is_platform_admin(client, user_id):
        return True
    rows = (
        client.table("organization_members")
        .select("role")
        .eq("org_id", org_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    return bool(rows) and is_org_admin_role(str(rows[0].get("role") or "").strip().lower())


class AgentExecutionInterrupted(Exception):
    """Raised when execution must stop due to a human interrupt."""

    def __init__(self, signal: InterruptSignal, target_type: TargetType, target_id: str) -> None:
        self.signal = signal
        self.target_type = target_type
        self.target_id = target_id
        super().__init__(f"Execution interrupted ({signal}) for {target_type}:{target_id}")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def resolve_operator_session_target(client: Any, org_id: str, session_id: str) -> tuple[TargetType, str] | None:
    """Prefer a running agent job for the session, else an active workflow run."""
    jobs = (
        client.table("agent_jobs")
        .select("id, status")
        .eq("org_id", org_id)
        .eq("session_id", session_id)
        .in_("status", ["queued", "running", "paused"])
        .order("created_at", desc=True)
        .limit(1)
        .execute()
        .data
        or []
    )
    if jobs:
        return "agent_job", str(jobs[0]["id"])
    # Only a run started for this session; never another run in the organization.
    runs = (
        client.table("workflow_runs")
        .select("id, status, parameters")
        .eq("org_id", org_id)
        .eq("status", "running")
        .eq("parameters->>operator_session_id", session_id)
        .order("created_at", desc=True)
        .limit(5)
        .execute()
        .data
        or []
    )
    for run in runs:
        params = run.get("parameters") if isinstance(run.get("parameters"), dict) else {}
        if session_id and str(params.get("operator_session_id") or "") == session_id:
            return "workflow_run", str(run["id"])
    return None


def request_interrupt(
    client: Any,
    *,
    org_id: str,
    target_type: TargetType,
    target_id: str,
    signal: InterruptSignal,
    actor_id: str | None,
    source: InterruptSource = "ui",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Queue a pause/cancel interrupt for a running execution target."""
    if target_type == "operator_session":
        resolved = resolve_operator_session_target(client, org_id, target_id)
        if not resolved:
            raise ValueError("No running job or workflow found for session")
        target_type, target_id = resolved

    applied_eagerly = False
    if target_type == "workflow_run" and signal == "pause":
        # Every route (UI, alias, Slack) inherits this: pausing a run is an admin action.
        if not actor_is_org_admin(client, org_id, actor_id):
            raise PauseNotAuthorized("Admin role required to pause a workflow run")
        current = (
            client.table("workflow_runs")
            .select("status")
            .eq("id", target_id)
            .eq("org_id", org_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        current_status = str((current[0] if current else {}).get("status") or "")
        if current_status != "running":
            raise RunNotPausable(f"Run cannot be paused (status={current_status or 'missing'})")
        # Claim the transition before recording anything, so a refused pause writes nothing.
        from app.workflows.repository import try_mark_run_paused

        if not try_mark_run_paused(client, target_id, org_id):
            raise RunNotPausable("Run cannot be paused (it is no longer running)")
        applied_eagerly = True

    existing = (
        client.table("agent_execution_interrupts")
        .select("id")
        .eq("org_id", org_id)
        .eq("target_type", target_type)
        .eq("target_id", target_id)
        .eq("status", "pending")
        .limit(1)
        .execute()
        .data
        or []
    )
    if existing:
        client.table("agent_execution_interrupts").update(
            {"status": "expired", "acknowledged_at": _now()}
        ).eq("id", existing[0]["id"]).execute()

    row = {
        "org_id": org_id,
        "target_type": target_type,
        "target_id": target_id,
        "signal": signal,
        "status": "pending",
        "source": source,
        "requested_by": actor_id,
        "metadata": metadata or {},
    }
    inserted = client.table("agent_execution_interrupts").insert(row).execute()
    interrupt = dict(inserted.data[0]) if inserted.data else row

    if target_type == "agent_job":
        if signal == "cancel":
            client.table("agent_jobs").update({"status": "cancelled", "finished_at": _now(), "updated_at": _now()}).eq(
                "id", target_id
            ).eq("org_id", org_id).in_("status", ["queued", "running"]).execute()
            applied_eagerly = True
        elif signal == "pause":
            client.table("agent_jobs").update({"status": "paused", "updated_at": _now()}).eq("id", target_id).eq(
                "org_id", org_id
            ).in_("status", ["queued", "running"]).execute()
            applied_eagerly = True
    elif target_type == "workflow_run":
        # Eager settle: dead/hung workers never call enforce_interrupt, which left
        # runs stuck in RUNNING and blocked concurrency ("already has an active run").
        if signal == "cancel":
            from app.services.execution_outcome import VerifiedOutputRef, finalize_execution_outcome

            finalize_execution_outcome(
                client,
                org_id=org_id,
                status="cancelled",
                source="api",
                actor_id=actor_id,
                run_id=target_id,
                error_summary="Cancelled by operator",
                verified_output=VerifiedOutputRef(
                    summary="Cancelled by operator",
                    result_url=f"/runs/{target_id}",
                    entity_type="workflow_run",
                    entity_id=target_id,
                ),
                metadata={"path": "agent_interrupt", "signal": signal, "eager": True},
            )
            applied_eagerly = True

    write_audit_event(
        client,
        org_id=org_id,
        actor_id=actor_id or org_id,
        action=AUDIT_INTERRUPT_REQUESTED,
        resource_type=target_type,
        resource_id=target_id,
        metadata={
            "signal": signal,
            "source": source,
            "interruptId": str(interrupt.get("id")),
            "appliedEagerly": applied_eagerly,
        },
    )
    interrupt["applied_eagerly"] = applied_eagerly
    return interrupt


def peek_pending_interrupt(
    client: Any, org_id: str, target_type: TargetType, target_id: str
) -> dict[str, Any] | None:
    rows = (
        client.table("agent_execution_interrupts")
        .select("*")
        .eq("org_id", org_id)
        .eq("target_type", target_type)
        .eq("target_id", target_id)
        .eq("status", "pending")
        .order("created_at", desc=True)
        .limit(1)
        .execute()
        .data
        or []
    )
    return dict(rows[0]) if rows else None


def acknowledge_interrupt(client: Any, interrupt_id: str) -> None:
    client.table("agent_execution_interrupts").update(
        {"status": "acknowledged", "acknowledged_at": _now()}
    ).eq("id", interrupt_id).execute()


def _run_already_paused(client: Any, org_id: str, run_id: str) -> bool:
    rows = (
        client.table("workflow_runs")
        .select("status")
        .eq("id", run_id)
        .eq("org_id", org_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    return bool(rows) and str(rows[0].get("status") or "") == "paused"


def enforce_interrupt(
    client: Any,
    org_id: str,
    target_type: TargetType,
    target_id: str,
    *,
    actor_id: str | None = None,
) -> None:
    """Raise AgentExecutionInterrupted when a pending pause/cancel exists."""
    row = peek_pending_interrupt(client, org_id, target_type, target_id)
    if not row:
        return
    signal = str(row.get("signal") or "cancel")
    if target_type == "workflow_run" and signal == "pause" and not _run_already_paused(client, org_id, target_id):
        # request_interrupt moves the run running -> paused only after the admin
        # check. A pending pause row whose run was never moved there did not come
        # through it (for example a row written directly), so it pauses nothing
        # (GOV-Q1 #5).
        client.table("agent_execution_interrupts").update(
            {"status": "expired", "acknowledged_at": _now()}
        ).eq("id", row["id"]).eq("org_id", org_id).eq("status", "pending").execute()
        return
    acknowledge_interrupt(client, str(row["id"]))
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=actor_id or org_id,
        action=AUDIT_INTERRUPT_ACK,
        resource_type=target_type,
        resource_id=target_id,
        metadata={"signal": signal, "interruptId": str(row["id"])},
    )
    # A workflow pause was already applied by request_interrupt's conditional claim;
    # the worker writes no status for it (GOV-Q1 #7).
    if target_type == "workflow_run" and signal != "pause":
        from app.services.execution_outcome import VerifiedOutputRef, finalize_execution_outcome

        finalize_execution_outcome(
            client,
            org_id=org_id,
            status="cancelled",
            source="api",
            actor_id=actor_id,
            run_id=target_id,
            error_summary="Interrupted by operator",
            verified_output=VerifiedOutputRef(
                summary="Interrupted by operator",
                result_url=f"/runs/{target_id}",
                entity_type="workflow_run",
                entity_id=target_id,
            ),
            metadata={"path": "agent_interrupt", "signal": signal},
        )
    raise AgentExecutionInterrupted(signal, target_type, target_id)  # type: ignore[arg-type]


def resolve_org_id_for_slack_team(client: Any, team_id: str) -> str | None:
    rows = (
        client.table("connectors")
        .select("org_id, config")
        .eq("type", "slack")
        .eq("status", "active")
        .execute()
        .data
        or []
    )
    for row in rows:
        cfg = row.get("config") if isinstance(row.get("config"), dict) else {}
        if str(cfg.get("team_id") or cfg.get("teamId") or "") == team_id:
            return str(row["org_id"])
    return None
