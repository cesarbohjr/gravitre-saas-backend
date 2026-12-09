"""Recover scoped graph batch continuations that never crossed the dispatch fence."""
from typing import Any
from uuid import UUID

from fastapi import HTTPException

from app.config import get_settings
from app.services.domain_events import handlers_for, register_domain_event_handler

EVENT_TYPE = "workflow.graph_batch_continuation_pending"
HANDLER_NAME = "graph_batch_continuation_v1"


def _uuid(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        canonical = str(UUID(value))
        return canonical if canonical == value else None
    except ValueError:
        return None


def resume_pending_batch_continuation(client: Any, event: dict[str, Any]) -> None:
    if (event.get("event_type") != EVENT_TYPE or event.get("aggregate_type") != "workflow_run"
            or event.get("schema_version") != 1):
        return
    payload = event.get("payload")
    if not isinstance(payload, dict):
        return
    org_id, run_id = _uuid(event.get("org_id")), _uuid(event.get("aggregate_id"))
    batch_id, environment_id = _uuid(payload.get("batch_id")), _uuid(payload.get("environment_id"))
    if not all((org_id, run_id, batch_id, environment_id)):
        return

    def load_pending() -> tuple[str, str] | None:
        rows = (client.table("workflow_runs").select("environment, parameters")
                .eq("id", run_id).eq("org_id", org_id).eq("environment_id", environment_id)
                .eq("status", "awaiting_approval").limit(1).execute().data)
        if not rows:
            return None
        params = rows[0].get("parameters")
        marker = params.get("_workflow_batch_continuation") if isinstance(params, dict) else None
        if (not isinstance(marker, dict) or marker.get("phase") != "pending" or marker.get("version") != 1
                or marker.get("batch_id") != batch_id or marker.get("environment_id") != environment_id):
            return None
        name, actor = rows[0].get("environment"), _uuid(marker.get("actor_id"))
        if not actor or not isinstance(name, str) or not name:
            return None
        active = (client.table("environments").select("id")
                  .eq("id", environment_id).eq("org_id", org_id).eq("name", name)
                  .eq("is_active", True).limit(1).execute().data)
        return (name, actor) if active else None

    try:
        scoped = load_pending()
        if scoped is None:
            return
        settings = get_settings()
        if settings.disable_execute:
            raise RuntimeError("Execution is paused")
        from app.routers.workflows import _require_graph_approval_admin
        from app.workflows.execution_engine import GraphValidationError, resolve_approval_batch_and_resume

        environment_name, actor_id = scoped
        try:
            _require_graph_approval_admin(client, org_id, actor_id, settings)
        except HTTPException as exc:
            if exc.status_code in {401, 403, 404}:
                # Changed authority is not retryable without a new authorized action.
                return
            raise
        try:
            resolve_approval_batch_and_resume(
                settings, org_id=org_id, user_id=actor_id, run_id=run_id,
                environment_name=environment_name, batch_id=batch_id, client=client,
                expected_environment_id=environment_id,
            )
        except GraphValidationError:
            # Another dispatcher won, or this scope was superseded. Neither
            # permits retrying graph execution after the durable fence.
            if load_pending() is not None:
                raise
    except Exception:
        # Relay error strings are durable; don't copy exception details into them.
        raise RuntimeError("Batch continuation could not be safely resumed") from None


def register_batch_continuation_handler() -> None:
    if not any(handler.name == HANDLER_NAME for handler in handlers_for(EVENT_TYPE)):
        register_domain_event_handler(EVENT_TYPE, HANDLER_NAME, resume_pending_batch_continuation)
