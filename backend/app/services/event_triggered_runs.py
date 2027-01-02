"""Start a workflow run from an external event under the same governance as a manual run.

Event triggers (the generic signed webhook, HubSpot, Salesforce, Segment and
PagerDuty) used to create runs already marked ``approved`` with
``required_approvals=0`` and no policy check. The canvas write gate only lets
writes run when a run *required and received* approval, so any write step in an
event-triggered workflow failed silently every time.

Every trigger now resolves the org's workflow policy and the write-approval
floor exactly like a manual or scheduled run. A read-only workflow runs
immediately; a workflow with writes opens a pending approval through the same
``_open_pending_approval_run`` the canonical runner uses, and executes once a
person approves it.
"""
from __future__ import annotations

import json
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from app.config import Settings
from app.connectors.constants import connector_environment_candidates
from app.core.logging import get_logger
from app.services.execution_service import ExecutionService, get_execution_service
from app.services.held_workflow_events import BEHIND, SAVED, UNREAD, hold, holding, place_in_line
from app.workflows.repository import create_execute_run, get_active_workflow_version
from app.workflows.schema import compute_run_hash

logger = get_logger(__name__)

WEBHOOK_EVENT_RECEIPTS_TABLE = "webhook_event_receipts"
_receipts_table_missing_logged = False


def _is_missing_table_error(exc: Exception) -> bool:
    text = str(exc)
    return "42P01" in text or "PGRST205" in text or (
        WEBHOOK_EVENT_RECEIPTS_TABLE in text and "does not exist" in text.lower()
    )


CLAIMED = "claimed"
DUPLICATE = "duplicate"
UNAVAILABLE = "unavailable"


def claim_webhook_event(client: Any, *, org_id: str, provider: str, event_id: str,
                        received_at: str | None = None) -> str:
    """Record a provider event once.

    Insert-on-conflict-do-nothing on (org_id, provider, event_id). Returns CLAIMED
    for the first delivery, DUPLICATE for a retry, and UNAVAILABLE when the receipt
    could not be written (table missing or the write failed). Callers fail closed
    on UNAVAILABLE: no run starts and the provider is told to retry.
    """
    global _receipts_table_missing_logged
    try:
        resp = (
            client.table(WEBHOOK_EVENT_RECEIPTS_TABLE)
            .upsert(
                {"org_id": org_id, "provider": provider, "event_id": event_id,
                 **({"received_at": received_at} if received_at is not None else {})},
                on_conflict="org_id,provider,event_id",
                ignore_duplicates=True,
            )
            .execute()
        )
    except Exception as exc:  # noqa: BLE001
        if _is_missing_table_error(exc):
            if not _receipts_table_missing_logged:
                _receipts_table_missing_logged = True
                logger.error("webhook_event_receipts_missing triggers_refused error=%s", exc)
        else:
            logger.error(
                "webhook_event_receipt_failed org_id=%s provider=%s event_id=%s error=%s",
                org_id,
                provider,
                event_id,
                exc,
            )
        return UNAVAILABLE
    return CLAIMED if resp.data else DUPLICATE


def raise_if_retryable(results: list[dict[str, Any]]) -> None:
    """Answer 503 so the provider redelivers when an event could not be recorded."""
    if any(r.get("retryable") for r in results):
        from fastapi import HTTPException

        raise HTTPException(status_code=503, detail="Event could not be recorded; retry later")


def release_webhook_event(client: Any, *, org_id: str, provider: str, event_id: str) -> None:
    """Forget a receipt so a provider retry can start the run that failed to start."""
    try:
        (
            client.table(WEBHOOK_EVENT_RECEIPTS_TABLE)
            .delete()
            .eq("org_id", org_id)
            .eq("provider", provider)
            .eq("event_id", event_id)
            .execute()
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "webhook_event_receipt_release_failed org_id=%s provider=%s event_id=%s error=%s",
            org_id,
            provider,
            event_id,
            exc,
        )


# Postgres rejected the statement, so no row exists: check, not-null, foreign key,
# unique (another receipt path already created it is handled by the receipt),
# invalid text representation, string too long.
_REJECTED_SQLSTATES = frozenset({"23514", "23502", "23503", "22P02", "22001"})


def _definitely_not_written(exc: BaseException) -> bool:
    """True when the run insert was refused by the database (the row was not created)."""
    code = str(getattr(exc, "code", "") or "")
    if code in _REJECTED_SQLSTATES:
        return True
    text = str(exc)
    return any(f"'{c}'" in text or f'"{c}"' in text or f"code: {c}" in text for c in _REJECTED_SQLSTATES) or (
        "violates check constraint" in text
    )


ONE_OPEN_RUN_INDEX = "idx_workflow_runs_active_unique"


def _another_run_is_open(exc: BaseException | None) -> bool:
    """The database refused this run because the workflow already has one running or waiting. This one wasn't written."""
    return exc is not None and str(getattr(exc, "code", "") or "") == "23505" and ONE_OPEN_RUN_INDEX in str(exc)


def _this_run_exists(exc: BaseException | None) -> bool:
    """The database refused this run because the same event already has one."""
    return exc is not None and str(getattr(exc, "code", "") or "") == "23505" and "workflow_runs_pkey" in str(exc)


def event_run_id(org_id: str, workflow_id: str, trigger_type: str, event_id: str | None) -> str:
    """The id of an event's one run of a workflow, the same every time that event arrives."""
    if not event_id:
        return str(uuid4())
    return str(uuid5(NAMESPACE_URL, json.dumps(["gravitre-event-run", org_id, workflow_id, trigger_type, event_id])))


def _has_a_version(client: Any, org_id: str, workflow_id: str) -> bool:
    rows = client.table("workflow_versions").select("id").eq("org_id", org_id).eq("workflow_id", workflow_id).limit(1).execute().data
    return isinstance(rows, list) and bool(rows)


async def start_event_triggered_run(settings: Settings, client: Any, **event: Any) -> dict[str, Any]:
    """An app sent the event, so no one asked for this run: its records say Gravitre started it, for the workflow's owner."""
    from app.workflows.audit import by_itself

    with by_itself():
        return await _take_event(settings, client, **event)


async def _take_event(
    settings: Settings,
    client: Any,
    *,
    org_id: str,
    workflow_id: str,
    definition: dict[str, Any],
    parameters: dict[str, Any],
    actor_id: str,
    trigger_type: str,
    source: str,
    execution_service: ExecutionService | None = None,
    environment_name: str = "production",
    provider_event_id: str | None = None,
) -> dict[str, Any]:
    """Return ``{workflow_id, run_id?, status, error?, reason?}`` for one triggered run.

    With ``provider_event_id`` a provider retry of the same event does not start a
    second run of the same workflow (receipt key: ``<event id>:<workflow id>``).
    """
    receipt_id = f"{provider_event_id}:{workflow_id}" if provider_event_id else None
    if receipt_id:
        claim = claim_webhook_event(client, org_id=org_id, provider=trigger_type, event_id=receipt_id)
        if claim == DUPLICATE:
            logger.info(
                "%s_duplicate_event_skipped workflow_id=%s event_id=%s",
                source,
                workflow_id,
                provider_event_id,
            )
            return {"workflow_id": workflow_id, "status": "skipped", "reason": "duplicate_event"}
        if claim == UNAVAILABLE:
            return {
                "workflow_id": workflow_id,
                "status": "failed",
                "reason": "event_receipt_unavailable",
                "retryable": True,
            }
    run_id = event_run_id(org_id, workflow_id, trigger_type, provider_event_id)
    waiting = {"workflow_id": workflow_id, "status": "waiting", "reason": "workflow_busy"}

    def saved() -> bool | None:
        return hold(client, held_id=run_id, org_id=org_id, workflow_id=workflow_id, environment_name=environment_name,
                    trigger_type=trigger_type, source=source, event_id=provider_event_id, actor_id=actor_id, parameters=parameters)

    def not_saved(answer: bool | None, reason: str = "workflow_busy") -> dict[str, Any]:
        if receipt_id:
            # A second delivery has the same run id, so asking for one can't start it twice. It used to keep the receipt
            # here, so the sender's next try was taken for a repeat and the event was lost.
            release_webhook_event(client, org_id=org_id, provider=trigger_type, event_id=receipt_id)
            return {"workflow_id": workflow_id, "status": "failed", "reason": reason, "retryable": True}
        # Without an event id a second delivery can't be recognised, so the sender isn't asked for one.
        return ({"workflow_id": workflow_id, "status": "skipped", "reason": "workflow_busy"} if answer is False
                else {"workflow_id": workflow_id, "status": "failed", "reason": "event_save_unconfirmed"})

    if holding(settings):
        place = place_in_line(client, org_id, workflow_id, run_id)
        if place == SAVED:
            return {"workflow_id": workflow_id, "status": "skipped", "reason": "duplicate_event"}
        if place == UNREAD and receipt_id:
            return not_saved(None)
        if place == BEHIND:  # Others came first.
            answer = saved()
            return waiting if answer else not_saved(answer)
    # Set just before the first write that can create a run row. From then on a failure doesn't say whether one exists.
    progress = {"run_write_attempted": False}
    try:
        result = await _start_event_triggered_run(
            settings,
            client,
            org_id=org_id,
            workflow_id=workflow_id,
            definition=definition,
            parameters=parameters,
            actor_id=actor_id,
            trigger_type=trigger_type,
            source=source,
            execution_service=execution_service,
            environment_name=environment_name,
            progress=progress,
            event_run_id=run_id,
        )
        if result.get("status") == "refused":  # One that was saved first is recorded as it is closed.
            from app.workflows.repository import write_audit_event

            write_audit_event(client, org_id=org_id, action="workflow.event.not_started", actor_id=actor_id, resource_type="workflow",
                              resource_id=str(workflow_id), metadata={"reason": result["reason"], "trigger_type": trigger_type, "event_id": provider_event_id})
    except Exception as exc:
        if _this_run_exists(exc):
            return {"workflow_id": workflow_id, "status": "skipped", "reason": "duplicate_event"}
        if _another_run_is_open(exc):
            answer = saved() if holding(settings) else False
            return waiting if answer else not_saved(answer)
        if progress["run_write_attempted"] and not _definitely_not_written(exc):
            # Its run may or may not be there. Its turn, or a second delivery, settles that: the run id is the same, so a
            # second run is refused.
            if holding(settings) and saved():
                return {"workflow_id": workflow_id, "status": "waiting", "reason": "start_unconfirmed"}
            if receipt_id:
                logger.error("%s_start_unconfirmed workflow_id=%s error=%s", source, workflow_id, type(exc).__name__)
                return not_saved(None, "start_unconfirmed")
        if receipt_id and (not progress["run_write_attempted"] or _definitely_not_written(exc)):
            # Nothing was created, so a provider retry must be able to start the
            # run. (A rejected insert used to keep the receipt and lose the event.)
            release_webhook_event(client, org_id=org_id, provider=trigger_type, event_id=receipt_id)
        raise
    if receipt_id and not progress["run_write_attempted"] and not result.get("run_id"):
        release_webhook_event(client, org_id=org_id, provider=trigger_type, event_id=receipt_id)
    return result


async def _start_event_triggered_run(
    settings: Settings,
    client: Any,
    *,
    org_id: str,
    workflow_id: str,
    definition: dict[str, Any],
    parameters: dict[str, Any],
    actor_id: str,
    trigger_type: str,
    source: str,
    execution_service: ExecutionService | None = None,
    environment_name: str = "production",
    progress: dict[str, bool] | None = None,
    event_run_id: str | None = None,
) -> dict[str, Any]:
    from fastapi import HTTPException

    progress = progress if progress is not None else {}

    # app.routers.workflows must load after app.operators (pre-existing import order).
    import app.operators  # noqa: F401
    from app.billing.service import get_plan_for_org
    from app.routers.workflows import _evaluate_run_policy, _open_pending_approval_run
    from app.workflows.policy import (
        PolicyResolutionError,
        resolution_source,
        resolve_policy,
    )

    try:
        # "default" is the old name for production, and versions published under it kept it.
        published = next(filter(None, (get_active_workflow_version(client, org_id, workflow_id, name)
                                       for name in connector_environment_candidates(environment_name))), None)
        unpublished_here = not published and _has_a_version(client, org_id, workflow_id)
    except Exception as exc:  # noqa: BLE001
        # Not knowing which version is published, start nothing and ask the sender to try again.
        logger.error("%s_published_version_unavailable workflow_id=%s error=%s", source, workflow_id, type(exc).__name__)
        return {"workflow_id": workflow_id, "status": "failed", "reason": "workflow_version_unavailable", "retryable": True}
    if unpublished_here:
        # Saved versions exist, but none is published in this environment: a Staging save isn't for Production.
        return {"workflow_id": workflow_id, "status": "skipped", "reason": "not_published_in_this_environment"}
    version_id = None
    if published:
        # What was published runs, as it does by hand and on a schedule, not whatever was saved last.
        # A workflow without any versions, from before they existed, still runs what the caller read.
        definition, version_id = published.get("definition") or {}, str(published["id"])
        if not definition.get("steps") and not (definition.get("graph") or {}).get("nodes"):
            # Execution would fill an empty definition from the canvas as it is now, which nobody published.
            return {"workflow_id": workflow_id, "status": "skipped", "reason": "published_version_empty"}
    elif not definition.get("steps") and not (definition.get("graph") or {}).get("nodes"):
        # Its steps are only on the canvas. They are read now, so what is checked, approved and kept with the run is what runs.
        from app.workflows.definition_resolver import resolve_executable_definition

        try:
            definition = resolve_executable_definition(client, org_id, workflow_id, definition, environment_name)
        except Exception as exc:  # noqa: BLE001
            logger.error("%s_canvas_steps_unavailable workflow_id=%s error=%s", source, workflow_id, type(exc).__name__)
            return {"workflow_id": workflow_id, "status": "failed", "reason": "workflow_version_unavailable", "retryable": True}

    from app.workflows.repeat import loops_in, write_out_repeats
    from app.workflows.schema import WorkflowValidationError

    try:
        if loops_in(definition):
            from app.workflows.definition_resolver import resolve_executable_definition

            definition = resolve_executable_definition(client, org_id, workflow_id, definition, environment_name)
        definition = write_out_repeats(definition, parameters)
    except WorkflowValidationError as exc:  # The same event would be refused again.
        logger.warning("%s_loop_refused workflow_id=%s reason=%s", source, workflow_id, exc.errors[0])
        return {"workflow_id": workflow_id, "status": "refused", "reason": exc.errors[0], "error": exc.message}

    run_hash = compute_run_hash(definition, parameters, str(definition.get("schema_version") or "v1"))
    try:
        resolution = resolve_policy(client, org_id, workflow_id, "execute")
        required, roles = resolution
    except PolicyResolutionError as exc:
        # Fail closed: without a policy we cannot know who must approve.
        logger.error("%s_policy_resolution_failed workflow_id=%s error=%s", source, workflow_id, exc)
        return {"workflow_id": workflow_id, "status": "failed", "reason": "policy_unavailable", "error": "Policy resolution failed", "retryable": True}

    decision = _evaluate_run_policy(
        settings,
        org_id=org_id,
        workflow_id=workflow_id,
        definition=definition,
        required_approvals=required,
        approver_roles=roles,
        environment_name=environment_name,
    )
    if not decision.allowed:
        return {"workflow_id": workflow_id, "status": "blocked", "reason": decision.message or "Policy denied"}

    required_approvals = decision.required_approvals
    if required_approvals > 0:
        # The org's high-risk rule, as the manual and scheduled paths apply it: without it an
        # event run opens with one approval and the dispatch fence then always refuses its write.
        from app.services.org_approval_rules import required_approvals_for_definition

        required_approvals = required_approvals_for_definition(client, org_id, definition, required_approvals)
        progress["run_write_attempted"] = True
        try:
            pending = _open_pending_approval_run(
                client=client,
                plan=get_plan_for_org(client, org_id),
                org_id=org_id,
                environment_name=environment_name,
                workflow_id=workflow_id,
                definition=definition,
                parameters=parameters,
                run_hash=run_hash,
                actor_id=actor_id,
                required_approvals=required_approvals,
                approver_roles=decision.approver_roles,
                approval_floor_applied=decision.approval_floor_applied,
                trigger_type=trigger_type,
                workflow_version_id=version_id,
                approver_roles_source=resolution_source(resolution),
                event_run_id=event_run_id,
            )
        except HTTPException as exc:
            cause = exc.__context__
            if exc.status_code == 409 and cause is not None:
                # Any failed insert is answered as "a run is open" if one is. What went wrong decides what happens next.
                if not isinstance(cause, HTTPException):
                    raise cause from None
                exc = cause
            if exc.status_code == 402:
                return {"workflow_id": workflow_id, "status": "skipped", "reason": "plan_required"}
            return {"workflow_id": workflow_id, "status": "skipped", "reason": str(exc.detail)}
        logger.info("%s_run_pending_approval workflow_id=%s run_id=%s", source, workflow_id, pending["run_id"])
        return {"workflow_id": workflow_id, "run_id": pending["run_id"], "status": pending["status"]}

    from app.billing.entitlement_service import assert_org_can_start_work

    try:
        assert_org_can_start_work(client, org_id)
    except HTTPException:
        return {"workflow_id": workflow_id, "status": "skipped", "reason": "plan_required"}
    from app.services.briefing_run_inputs import refuse_without_briefing

    try:
        refuse_without_briefing(client, org_id, workflow_id, definition, parameters)
    except HTTPException as exc:
        return {"workflow_id": workflow_id, "status": "skipped", "reason": str(exc.detail)}
    progress["run_write_attempted"] = True
    created_run = create_execute_run(
        client=client,
        org_id=org_id,
        workflow_id=workflow_id,
        triggered_by=actor_id,
        definition_snapshot=definition,
        parameters=parameters,
        run_hash=run_hash,
        status="running",
        approval_status="approved",
        required_approvals=0,
        approver_roles=decision.approver_roles,
        approver_roles_source=resolution_source(resolution),
        environment_name=environment_name,
        workflow_version_id=version_id,
        trigger_type=trigger_type,
        event_run_id=event_run_id,
    )
    run_id = str(created_run["id"])
    use_queue = bool(getattr(settings, "event_trigger_use_workflow_queue", False))
    if use_queue:
        from app.workers.workflow_dispatch import try_enqueue_workflow_run
        from app.workers.workflow_queue import QueueAnswerUnknown

        try:
            queued = await try_enqueue_workflow_run(
                settings,
                client,
                org_id=org_id,
                workflow_id=workflow_id,
                run_id=run_id,
            )
        except QueueAnswerUnknown:
            # The run may be queued. Asking the sender to try again could start a second one.
            logger.error("%s_queue_enqueue_unconfirmed workflow_id=%s run_id=%s", source, workflow_id, run_id)
            return {"workflow_id": workflow_id, "run_id": run_id, "status": "queued_unconfirmed", "reason": "workflow_queue_unconfirmed"}
        except RuntimeError as exc:
            logger.error("%s_queue_enqueue_failed workflow_id=%s run_id=%s error=%s", source, workflow_id, run_id, exc)
            return {
                "workflow_id": workflow_id,
                "run_id": run_id,
                "status": "failed",
                "reason": "workflow_queue_unavailable",
                "retryable": True,
            }
        if queued:
            logger.info("%s_run_queued workflow_id=%s run_id=%s", source, workflow_id, run_id)
            return {"workflow_id": workflow_id, "run_id": run_id, "status": "queued"}
        if bool(getattr(settings, "workflow_queue_fail_closed", False)):
            return {
                "workflow_id": workflow_id,
                "run_id": run_id,
                "status": "failed",
                "reason": "workflow_queue_unavailable",
                "retryable": True,
            }
    svc = execution_service or get_execution_service()
    try:
        result = await svc.execute_workflow(
            org_id=org_id,
            workflow_id=workflow_id,
            run_id=run_id,
            parameters=parameters,
            user_id=actor_id,
            definition=definition,
            environment_name=environment_name,
        )
        # execute_workflow_steps already finalized the run row.
        return {"workflow_id": workflow_id, "run_id": run_id, "status": result.status}
    except Exception as exc:  # noqa: BLE001
        logger.error("%s_workflow_execution_failed workflow_id=%s run_id=%s error=%s", source, workflow_id, run_id, exc)
        from app.services.trigger_run_finalize import finalize_trigger_exception

        finalize_trigger_exception(
            client,
            org_id=org_id,
            run_id=run_id,
            actor_id=actor_id,
            workflow_id=workflow_id,
            error=str(exc),
            source=source,
        )
        return {"workflow_id": workflow_id, "run_id": run_id, "status": "failed", "error": str(exc)}
