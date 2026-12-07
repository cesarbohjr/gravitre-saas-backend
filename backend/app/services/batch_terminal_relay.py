"""Recover an explicitly sealed terminal decision, never run workflow steps."""
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from app.config import get_settings
from app.services.domain_events import handlers_for, register_domain_event_handler

EVENT_TYPE = "workflow.batch_terminal_ready"
HANDLER_NAME = "graph_batch_terminal_v1"


def _uuid(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return value if str(UUID(value)) == value else None
    except ValueError:
        return None


def read_batch_terminal_snapshot(client: Any, scope: dict[str, Any], *, create: bool = False,
                                 intent_id: str | None = None) -> dict[str, Any] | None:
    result = client.rpc("scoped_batch_graph_terminal_snapshot", {
        **scope, "p_intent_id": intent_id, "p_create": create,
    }).execute().data
    if result is None:
        return None
    if (not isinstance(result, dict) or not _uuid(result.get("id")) or not isinstance(result.get("steps"), list)
            or not result["steps"] or (intent_id is not None and result["id"] != intent_id)):
        raise RuntimeError("Invalid scoped terminal snapshot")
    return result


def recover_batch_terminal(client: Any, event: dict[str, Any]) -> None:
    if (event.get("event_type") != EVENT_TYPE or event.get("aggregate_type") != "workflow_run"
            or event.get("schema_version") != 1 or not isinstance(event.get("payload"), dict)):
        return
    payload = event["payload"]
    env_id, actor = _uuid(payload.get("environment_id")), _uuid(payload.get("actor_id"))
    run_id, org_id, intent = _uuid(event.get("aggregate_id")), _uuid(event.get("org_id")), _uuid(payload.get("intent_id"))
    if not all((env_id, actor, run_id, org_id, intent)):
        return
    try:
        from app.workflows.execution_engine_runtime import _finalize_run
        from app.workflows.repository import get_worker_run_with_steps

        rows = (client.table("workflow_runs").select("status,environment,environment_id")
                .eq("id", run_id).eq("org_id", org_id).limit(1).execute().data)
        run = rows[0] if isinstance(rows, list) and rows else None
        if (not run or run.get("environment_id") != env_id
                or not isinstance(run.get("environment"), str) or not run["environment"]):
            return
        env_name = run["environment"]
        scope = {"p_org_id": org_id, "p_run_id": run_id, "p_environment_name": env_name,
                 "p_environment_id": env_id, "p_actor_id": actor}
        if run.get("status") == "running":
            bound = read_batch_terminal_snapshot(client, {**scope, "p_lease": None}, intent_id=intent)
            if bound is None:
                return  # Superseded or no longer matches actual step rows.
            current = get_worker_run_with_steps(client, org_id, run_id)
            _finalize_run(
                SimpleNamespace(client=client, settings=get_settings(), org_id=org_id, user_id=actor, run_id=run_id,
                                batch_environment_id=env_id, environment_name=env_name, recovery_token=None,
                                parameters=(current or {}).get("parameters") or {}),
                final_status="completed", errors=[], run_error_message=None, rate_limited=False, batch_snapshot=bound,
            )
        elif run.get("status") not in _FANOUT_STATUSES:
            return  # Includes cancellation; this event never overrides it.
        _recover_committed_fanout(client, scope, intent)
    except Exception:
        raise RuntimeError("Scoped terminal result remains unconfirmed") from None


_FANOUT_STATUSES = frozenset({"completed", "failed", "partial_success", "verification_inconclusive", "flagged_for_review"})


def _recover_committed_fanout(client: Any, scope: dict[str, Any], intent: str) -> None:
    from app.services.execution_outcome import (
        ExecutionOutcomeEvent, _coerce_verified_output, resume_scoped_durable_outcome,
    )
    from app.workflows.execution_engine_runtime import _EMAIL_STATUSES

    def read():
        return client.rpc("scoped_batch_graph_fanout_snapshot", {
            **scope, "p_intent_id": intent,
        }).execute().data

    bound = read()
    if (not isinstance(bound, dict) or bound.get("status") not in _FANOUT_STATUSES
            or not isinstance(bound.get("digest"), str) or len(bound["digest"]) != 64
            or not isinstance(bound.get("receipt"), dict) or bound["receipt"].get("status") != bound["status"]
            or bound.get("source") not in {"api", "canvas"}
            or not isinstance(bound.get("completed_at"), str) or not bound["completed_at"]):
        raise RuntimeError("No scoped terminal fanout proof")
    if bound["receipt"].get("complete") is True:
        return

    def authorize():
        live = read()
        if not isinstance(live, dict) or live.get("digest") != bound["digest"]:
            raise RuntimeError("Scoped terminal fanout proof changed")

    status = bound["status"]
    run_id = scope["p_run_id"]
    email = status in _EMAIL_STATUSES
    event = ExecutionOutcomeEvent(
        org_id=scope["p_org_id"], run_id=run_id, status=status, source=bound["source"],
        actor_id=scope["p_actor_id"], timestamp=bound["completed_at"], workflow_id=bound.get("workflow_id"),
        error_summary=bound.get("error_message"), verified_output=_coerce_verified_output(bound.get("verified_output")),
        metadata=bound["metadata"], channel_hints={"bell": True, "email": email},
        email_context=({"kind": "workflow_completion", "run_id": run_id, "workflow_name": bound["workflow_name"],
                        "final_status": status} if email else None),
        batch_terminal_scope={
            "environment_id": scope["p_environment_id"], "environment_name": scope["p_environment_name"],
            "actor_id": scope["p_actor_id"], "intent_id": intent, "fanout_digest": bound["digest"],
        },
    )
    if not resume_scoped_durable_outcome(client, event, receipt=bound["receipt"], authorize=authorize):
        raise RuntimeError("Scoped terminal fanout remains unsettled")


def register_batch_terminal_handler() -> None:
    if not any(handler.name == HANDLER_NAME for handler in handlers_for(EVENT_TYPE)):
        register_domain_event_handler(EVENT_TYPE, HANDLER_NAME, recover_batch_terminal)
