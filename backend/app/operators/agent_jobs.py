"""Durable async agent-job queue: repository, operator handler, in-process worker.

Additive to the synchronous operator endpoint. Jobs live in the agent_jobs table
(survives restarts); a background worker (started in the FastAPI lifespan) claims
queued jobs, runs them through the governed ModelRouter, and records
status/result. Cancel + retry are supported.

The worker runs in-process (same pattern as the usage scheduler). DB writes use
the service-role client. Claiming uses `claim_agent_job()` / `claim_agent_job_by_id()` RPCs (SKIP LOCKED)
for safe multi-instance workers; falls back to optimistic updates when RPCs are absent.
"""
from __future__ import annotations

from app.services.write_authority import authorized as _write_authorized

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from app.billing.service import (
    apply_usage_with_overage,
    build_ai_usage_metadata,
    get_current_period,
    get_plan_for_org,
)
from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.safe_dict import safe_normalize_stored_dict
from app.operators.agent_run_binding import resolve_bound_run
from app.services.approval_expectation import environment_refusal
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)

ACTIVE_STATUSES = ("queued", "running", "paused")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Repository (service-role client passed in)
# ---------------------------------------------------------------------------


def create_job(
    client: Any,
    org_id: str,
    *,
    kind: str = "operator_task",
    session_id: str | None = None,
    environment: str = "production",
    payload: dict[str, Any] | None = None,
    created_by: str | None = None,
    timeout_seconds: int = 300,
    max_attempts: int = 3,
    goal_id: str | None = None,
    work_object_id: str | None = None,
    trusted_run_id: str | None = None,
    create_tracking_run: bool = False,
    defer_dispatch: bool = False,
) -> dict[str, Any]:
    """Insert a queued agent job row.

    ``goal_id`` / ``work_object_id`` are written only when given, so callers
    that do not link keep working before migration 20261012050000 is applied.
    """
    if defer_dispatch and (kind != "swarm_subtask" or create_tracking_run):
        raise ValueError("Deferred dispatch is reserved for staged swarm children")
    now = datetime.now(timezone.utc)
    timeout_at = now + timedelta(seconds=timeout_seconds)
    row = {
        "org_id": org_id,
        "kind": kind,
        "session_id": session_id,
        "environment": environment,
        "payload": payload or {},
        "status": "paused" if defer_dispatch else "queued",
        "created_by": created_by,
        "max_attempts": max_attempts,
        "queued_at": now.isoformat(),
        "timeout_at": timeout_at.isoformat(),
        "retry_count": 0,
    }
    if goal_id:
        row["goal_id"] = goal_id
    if work_object_id:
        row["work_object_id"] = work_object_id
    # Voice coroutine cancellation cannot stop a worker thread. Check the
    # originating turn at the durable insert boundary, before notifications or
    # queueing can turn a cancelled assignment into work for another process.
    from app.services.turn_cancellation import current_turn_cancelled
    if current_turn_cancelled():
        from app.services.tool_types import ToolValidationError
        raise ToolValidationError(
            "Assignment creation was cancelled before its database write.",
            code="write_commit_interrupted",
        )
    # Only internal callers may supply this explicit argument; never read payload IDs.
    if create_tracking_run:
        if trusted_run_id is not None or not created_by:
            raise ValueError("Tracking run requires an actor and no supplied run")
        receipt = client.rpc("create_assignment_tracking_job", {"p_job": row}).execute().data
        if (
            not isinstance(receipt, dict) or not receipt.get("id") or not receipt.get("bound_run_id")
            or str(receipt.get("org_id")) != str(org_id)
            or str(receipt.get("created_by")) != str(created_by)
            or receipt.get("environment") != environment or receipt.get("kind") != kind
        ):
            raise RuntimeError("Atomic tracking job creation returned no matching persisted identity")
        job = receipt
    else:
        if trusted_run_id is not None:
            row["bound_run_id"] = trusted_run_id
            resolve_bound_run(client, row)
        resp = client.table("agent_jobs").insert(row).execute()
        job = resp.data[0] if resp.data else row
    # Lifecycle notify on queue (claim path skipped to avoid double spam).
    if created_by and not defer_dispatch:
        try:
            from app.services.agent_activity_notifications import notify_agent_started

            payload_data = payload if isinstance(payload, dict) else {}
            agent_id = (
                str(payload_data.get("agent_id") or payload_data.get("agentId") or "").strip()
                or None
            )
            task = str(payload_data.get("task") or payload_data.get("title") or kind).strip()
            result_url = f"/agents/{agent_id}" if agent_id else "/assignments"
            notify_agent_started(
                client,
                org_id=org_id,
                user_id=str(created_by),
                agent_id=agent_id,
                job_id=str(job.get("id") or "") or None,
                title="Agent task queued",
                body=f"Queued: {task}"[:2000],
                result_url=result_url,
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("agent_job_queued_notify_skipped error=%s", exc)
    return job


def get_job(client: Any, org_id: str, job_id: str) -> dict[str, Any] | None:
    rows = (
        client.table("agent_jobs").select("*").eq("org_id", org_id).eq("id", job_id).limit(1).execute().data
        or []
    )
    return rows[0] if rows else None


def list_jobs(client: Any, org_id: str, *, limit: int = 20, status: str | None = None) -> list[dict[str, Any]]:
    """Most-recent jobs for an org (optionally filtered by status)."""
    q = client.table("agent_jobs").select("*").eq("org_id", org_id)
    if status:
        q = q.eq("status", status)
    return q.order("created_at", desc=True).limit(limit).execute().data or []


def _rpc_claim_rows(client: Any, fn_name: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    try:
        resp = client.rpc(fn_name, params or {}).execute()
    except Exception:
        return []
    data = resp.data
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        return [data]
    return []


def _legacy_claim_job_by_id(client: Any, job_id: str) -> dict[str, Any] | None:
    rows = (
        client.table("agent_jobs").select("*").eq("id", job_id).eq("status", "queued").limit(1).execute().data
        or []
    )
    if not rows:
        return None
    job = rows[0]
    upd = (
        client.table("agent_jobs")
        .update(
            {
                "status": "running",
                "started_at": _now(),
                "attempts": int(job.get("attempts") or 0) + 1,
                "updated_at": _now(),
            }
        )
        .eq("id", job_id)
        .eq("status", "queued")
        .execute()
    )
    return upd.data[0] if upd.data else None


def _legacy_claim_next_job(client: Any) -> dict[str, Any] | None:
    rows = (
        client.table("agent_jobs").select("*").eq("status", "queued").order("created_at").limit(1).execute().data
        or []
    )
    if not rows:
        return None
    job = rows[0]
    upd = (
        client.table("agent_jobs")
        .update(
            {
                "status": "running",
                "started_at": _now(),
                "attempts": int(job.get("attempts") or 0) + 1,
                "updated_at": _now(),
            }
        )
        .eq("id", job["id"])
        .eq("status", "queued")
        .execute()
    )
    if not upd.data:
        return None
    return upd.data[0]


def claim_job_by_id(client: Any, job_id: str) -> dict[str, Any] | None:
    """Claim a specific queued job (queued -> running). Returns it or None."""
    rows = _rpc_claim_rows(client, "claim_agent_job_by_id", {"p_job_id": job_id})
    if rows:
        return rows[0]
    return _legacy_claim_job_by_id(client, job_id)


def claim_next_job(client: Any) -> dict[str, Any] | None:
    """Claim the oldest queued job (queued -> running). Returns it or None."""
    rows = _rpc_claim_rows(client, "claim_agent_job")
    if rows:
        return rows[0]
    return _legacy_claim_next_job(client)


def complete_job(client: Any, job_id: str, result: dict[str, Any], *, claim: dict[str, Any] | None = None) -> bool:
    query = client.table("agent_jobs").update(
        {"status": "completed", "result": result, "error": None, "finished_at": _now(), "updated_at": _now()}
    ).eq("id", job_id)
    if claim is not None:
        query = query.eq("org_id", claim["org_id"]).eq("status", "running").eq("attempts", claim["attempts"])
        if claim.get("started_at"):
            query = query.eq("started_at", claim["started_at"])
    return bool(query.execute().data)


def fail_or_requeue_job(client: Any, job: dict[str, Any], error: str) -> bool:
    attempts = int(job.get("attempts") or 0)
    max_attempts = int(job.get("max_attempts") or 3)
    retry_count = int(job.get("retry_count") or 0) + 1
    # A swarm may have dispatched a provider write before the failure. It
    # requires reconciliation rather than automatically executing again.
    retry = attempts < max_attempts and job.get("kind") != "swarm_subtask"
    changes = {"status": "queued" if retry else "failed", "error": error,
               "retry_count": retry_count, "updated_at": _now()}
    if not retry:
        changes["finished_at"] = _now()
    query = (client.table("agent_jobs").update(changes).eq("id", job["id"])
             .eq("org_id", job["org_id"]).eq("status", "running").eq("attempts", attempts))
    if job.get("started_at"):
        query = query.eq("started_at", job["started_at"])
    return bool(query.execute().data)


# On top of a job's own time limit, for a live worker to stop it and record the result.
ABANDONED_MARGIN_SECONDS = 120
ABANDONED_ERROR = "This stopped before it finished. Check what it already changed before you run it again."


def _time_limit(job: dict[str, Any]) -> int:
    return int((job.get("payload") or {}).get("timeout_seconds") or 300)


def longest_running_jobs(client: Any) -> list[dict[str, Any]]:
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=ABANDONED_MARGIN_SECONDS)
    return (client.table("agent_jobs").select("*").eq("status", "running").lt("updated_at", cutoff.isoformat())
            .order("updated_at").limit(100).execute().data or [])


def fail_if_abandoned(client: Any, job: dict[str, Any]) -> dict[str, Any] | None:
    """Fail a job still "running" past its time limit: the worker that had it is gone. Returns it if this call did.

    Never queued again: the lost attempt may already have changed something, and nothing here can tell.
    """
    last = datetime.fromisoformat(str(job["updated_at"]).replace("Z", "+00:00"))
    if datetime.now(timezone.utc) - last < timedelta(seconds=_time_limit(job) + ABANDONED_MARGIN_SECONDS):
        return None
    # The same attempt, untouched since it was read. A worker that finishes first wins.
    rows = (client.table("agent_jobs")
            .update({"status": "failed", "error": ABANDONED_ERROR, "finished_at": _now(), "updated_at": _now()})
            .eq("id", job["id"]).eq("org_id", job["org_id"]).eq("status", "running")
            .eq("attempts", job.get("attempts")).eq("updated_at", job["updated_at"]).execute().data)
    return rows[0] if rows else None


def pause_job(client: Any, org_id: str, job_id: str) -> dict[str, Any] | None:
    """Pause a queued/running job for this org."""
    job = get_job(client, org_id, job_id)
    if not job or job.get("status") not in ("queued", "running"):
        return None
    upd = (
        client.table("agent_jobs")
        .update({"status": "paused", "updated_at": _now()})
        .eq("id", job_id)
        .eq("org_id", org_id)
        .execute()
    )
    return upd.data[0] if upd.data else None


def cancel_job(client: Any, org_id: str, job_id: str) -> dict[str, Any] | None:
    """Cancel a queued/running job for this org. Returns the row or None."""
    job = get_job(client, org_id, job_id)
    if not job or job.get("status") not in ACTIVE_STATUSES:
        return None
    upd = (
        client.table("agent_jobs")
        .update({"status": "cancelled", "finished_at": _now(), "updated_at": _now()})
        .eq("id", job_id)
        .eq("org_id", org_id)
        .eq("status", job["status"])
        .execute()
    )
    return upd.data[0] if upd.data else None


def retry_job(client: Any, org_id: str, job_id: str) -> dict[str, Any] | None:
    """Re-enqueue a failed/cancelled job for this org. Returns the row or None."""
    job = get_job(client, org_id, job_id)
    if not job or job.get("kind") == "swarm_subtask" or job.get("status") not in ("failed", "cancelled", "paused"):
        return None
    upd = (
        client.table("agent_jobs")
        # started_at too: with attempts back at 0, it is what tells this try from a lost one that reports late.
        .update({"status": "queued", "attempts": 0, "started_at": None, "error": None, "finished_at": None, "updated_at": _now()})
        .eq("id", job_id)
        .eq("org_id", org_id)
        .execute()
    )
    return upd.data[0] if upd.data else None


def _tool_call_ok(call: dict[str, Any]) -> bool:
    result = call.get("result") if isinstance(call.get("result"), dict) else {}
    if "success" in result:
        return bool(result.get("success"))
    return not (call.get("error") or result.get("error"))


def split_tool_calls(job: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(succeeded, failed) tool calls from a finished agent job, in call order."""
    calls = _job_result(job).get("tool_calls")
    rows = [c for c in calls if isinstance(c, dict)] if isinstance(calls, list) else []
    ok = [c for c in rows if _tool_call_ok(c)]
    failed = [c for c in rows if not _tool_call_ok(c)]
    return ok, failed


def _call_line(call: dict[str, Any]) -> dict[str, Any]:
    result = call.get("result") if isinstance(call.get("result"), dict) else {}
    line: dict[str, Any] = {"tool": str(call.get("tool") or call.get("name") or "tool")}
    args = call.get("args") or call.get("arguments") or call.get("input")
    if isinstance(args, dict) and args:
        line["args"] = args
    error = call.get("error") or result.get("error")
    if error:
        line["error"] = str(error)[:300]
    return line


def retry_failed_steps(client: Any, org_id: str, job_id: str, *, created_by: str | None) -> dict[str, Any] | None:
    """Queue a follow-up agent job that redoes only the failed tool calls of ``job_id``.

    The new job carries the original task, agent, goal and context, plus a briefing that
    lists what already succeeded (not to repeat) and what failed (to redo). Returns the
    new job, or None when ``job_id`` has nothing to retry.
    """
    job = get_job(client, org_id, job_id)
    if not job or job.get("kind") != "agent_task" or job.get("status") not in ("completed", "failed", "cancelled"):
        return None
    ok, failed = split_tool_calls(job)
    if not failed:
        return None
    payload = safe_normalize_stored_dict(job.get("payload"))
    context = safe_normalize_stored_dict(payload.get("context"))
    context["retry_of"] = job_id
    briefing = {
        "retry_of_job": job_id,
        "instruction": (
            "An earlier attempt at this task partly succeeded. Do not repeat the steps under "
            "already_done; their writes already happened. Redo only the steps under redo, "
            "then finish the task."
        ),
        "already_done": [_call_line(c) for c in ok][:20],
        "redo": [_call_line(c) for c in failed][:20],
    }
    return create_job(
        client,
        org_id,
        kind="agent_task",
        session_id=job.get("session_id"),
        environment=job.get("environment") or "production",
        payload={**payload, "context": context, "briefing": briefing},
        created_by=created_by,
        goal_id=job.get("goal_id"),
        work_object_id=job.get("work_object_id"),
    )


def link_job_goal(client: Any, org_id: str, job_id: str, goal_id: str | None) -> dict[str, Any] | None:
    """Set or clear the goal an agent job counts toward. None when the job is not in this org."""
    if not get_job(client, org_id, job_id):
        return None
    upd = (
        client.table("agent_jobs")
        .update({"goal_id": goal_id, "updated_at": _now()})
        .eq("id", job_id)
        .eq("org_id", org_id)
        .execute()
    )
    return upd.data[0] if upd.data else None


def _job_result(job: dict[str, Any]) -> dict[str, Any]:
    result = job.get("result")
    return dict(result) if isinstance(result, dict) else {}


def job_pending_approval(job: dict[str, Any]) -> bool:
    """True when a completed job still awaits human approval."""
    if job.get("status") != "completed":
        return False
    result = _job_result(job)
    if result.get("approval_status") in ("approved", "rejected"):
        return False
    return bool(result.get("requires_approval") or result.get("needs_human_input"))


class DeliveryBlocked(ValueError):
    """The job's server-side state does not allow this delivery action."""


def delivery_block_reason(job: dict[str, Any]) -> str | None:
    """Why this job's output may not be pushed, judged only from persisted state."""
    result = _job_result(job)
    status = job.get("status")
    if result.get("approval_status") == "rejected":
        return "This output was rejected and cannot be pushed."
    if status == "failed":
        return "This assignment failed, so there is no output to push."
    if status != "completed":
        return f"This output is not ready to push (status: {status or 'unknown'})."
    if job_pending_approval(job):
        return "Approve this output before pushing it."
    return None


def approve_job(
    client: Any,
    org_id: str,
    job_id: str,
    *,
    approver_id: str | None = None,
    notes: str | None = None,
) -> dict[str, Any] | None:
    """Record approval on a completed job awaiting review. Idempotent when already approved."""
    job = get_job(client, org_id, job_id)
    if not job:
        return None
    result = _job_result(job)
    if result.get("approval_status") == "approved":
        return job
    if not job_pending_approval(job):
        return None
    result["approval_status"] = "approved"
    result["requires_approval"] = False
    result["needs_human_input"] = False
    result["approved_at"] = _now()
    if approver_id:
        result["approved_by"] = approver_id
    if notes:
        result["approval_notes"] = notes.strip()
    # Backfill push fields for jobs completed before destination/content stamping existed.
    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    # Approval records a decision only; it must not rewrite the reviewed output.
    result = _attach_delivery_fields(result, context=context, humanize=False)
    upd = (
        client.table("agent_jobs")
        .update({"result": result, "updated_at": _now()})
        .eq("id", job_id)
        .eq("org_id", org_id)
        .execute()
    )
    from app.services.approval_record_service import finalize_contract_approval

    finalize_contract_approval(
        client,
        org_id=org_id,
        agent_job_id=job_id,
        status="approved",
        reviewed_by=approver_id,
    )
    return upd.data[0] if upd.data else None


def reject_job(
    client: Any,
    org_id: str,
    job_id: str,
    *,
    approver_id: str | None = None,
    reason: str | None = None,
) -> dict[str, Any] | None:
    """Reject a completed job awaiting review."""
    job = get_job(client, org_id, job_id)
    if not job:
        return None
    result = _job_result(job)
    if result.get("approval_status") == "rejected":
        return job
    if not job_pending_approval(job):
        return None
    result["approval_status"] = "rejected"
    result["requires_approval"] = False
    result["needs_human_input"] = False
    result["rejected_at"] = _now()
    result["rejection_reason"] = (reason or "Rejected by reviewer").strip()[:2000]
    if approver_id:
        result["rejected_by"] = approver_id
    upd = (
        client.table("agent_jobs")
        .update(
            {
                "result": result,
                "status": "cancelled",
                "error": result["rejection_reason"],
                "updated_at": _now(),
            }
        )
        .eq("id", job_id)
        .eq("org_id", org_id)
        .execute()
    )
    from app.services.approval_record_service import finalize_contract_approval

    finalize_contract_approval(
        client,
        org_id=org_id,
        agent_job_id=job_id,
        status="rejected",
        reviewed_by=approver_id,
    )
    return upd.data[0] if upd.data else None


def _attach_delivery_fields(
    result: dict[str, Any],
    *,
    context: dict[str, Any] | None = None,
    humanize: bool = True,
) -> dict[str, Any]:
    """Ensure handoff results carry pushable content + destination for the UI."""
    from app.services.plain_english_formatter import format_plain_english

    ctx = context if isinstance(context, dict) else {}
    destination = _resolve_push_destination({"result": result, "payload": {"context": ctx}}, result)
    if destination and not result.get("destination"):
        result["destination"] = destination
        result["push_destination"] = destination

    content = _resolve_deliverable_content(result)
    if content:
        result["report_content"] = content
        result["reportContent"] = content
    if content and humanize:
        # Keep primary answer human-readable for assignment preview.
        if result.get("answer"):
            result["answer"] = format_plain_english(result.get("answer"), fallback=content)
        if result.get("summary"):
            result["summary"] = format_plain_english(result.get("summary"), fallback=str(result.get("summary")))
        if result.get("finding_description"):
            result["finding_description"] = format_plain_english(
                result.get("finding_description"),
                fallback=str(result.get("finding_description")),
            )[:2000]
    return result


def _resolve_deliverable_content(result: dict[str, Any]) -> str:
    from app.services.plain_english_formatter import format_plain_english

    for key in (
        "report_content",
        "reportContent",
        "final_recommendation",
        "answer",
        "summary",
        "analysis_summary",
        "finding_description",
        "action_description",
    ):
        raw = result.get(key)
        if raw is None or raw == "":
            continue
        text = format_plain_english(raw, fallback=str(raw)).strip()
        if text:
            return text[:8000]
    return ""


def _resolve_push_destination(job: dict[str, Any], result: dict[str, Any]) -> str:
    for key in ("destination", "push_destination"):
        val = result.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().lower()
        if isinstance(val, list) and val:
            return str(val[0]).strip().lower()

    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    dests = context.get("destinations") or context.get("destination")
    if isinstance(dests, list):
        for item in dests:
            if item and str(item).strip():
                return str(item).strip().lower()
    if isinstance(dests, str) and dests.strip():
        return dests.strip().lower()
    # Wizard may omit destination — Export is a safe default so Push is never a dead end.
    return "export"


def update_job_deliverable(
    client: Any,
    org_id: str,
    job_id: str,
    *,
    content: str,
) -> dict[str, Any] | None:
    job = get_job(client, org_id, job_id)
    if not job:
        return None
    trimmed = content.strip()
    if not trimmed:
        return None
    result = _job_result(job)
    if result.get("approval_status") == "rejected" or job.get("status") != "completed":
        raise DeliveryBlocked("Only a completed, non-rejected output can be edited.")
    # Keep the agent's first answer so edits never erase what it returned.
    if "original_answer" not in result:
        result["original_answer"] = result.get("answer")
    if result.get("approval_status") == "approved":
        result["edited_after_approval"] = True
    result["edited_at"] = _now()
    result["report_content"] = trimmed
    result["reportContent"] = trimmed
    result["answer"] = trimmed
    handoff = result.get("handoff")
    if isinstance(handoff, dict):
        handoff["report"] = trimmed
    upd = (
        client.table("agent_jobs")
        .update({"result": result, "updated_at": _now()})
        .eq("id", job_id)
        .eq("org_id", org_id)
        .execute()
    )
    return upd.data[0] if upd.data else None


# A person pushed this approved deliverable.
@_write_authorized("human", "agent_job_push")
def push_job_deliverable(
    client: Any,
    org_id: str,
    job_id: str,
    *,
    user_id: str | None,
    settings: Any,
    environment_name: str = "production",
) -> dict[str, Any]:
    job = get_job(client, org_id, job_id)
    if not job:
        raise ValueError("Job not found")
    # Approved in one environment, it isn't sent through another's connections.
    blocked = delivery_block_reason(job) or environment_refusal(job.get("environment"), environment_name, decision="send")
    if blocked:
        raise DeliveryBlocked(blocked)
    result = _job_result(job)
    if result.get("push_status") == "outcome_uncertain":
        # A subsequent request is not evidence that the earlier send failed.
        # Preserve the persisted hold until Core can independently reconcile it.
        raise DeliveryBlocked(
            "The previous push may have gone through. Reconcile that delivery before pushing again."
        )
    content = _resolve_deliverable_content(result)
    if not content:
        raise ValueError("No deliverable content to push")
    destination = _resolve_push_destination(job, result)
    result["destination"] = destination
    result["push_destination"] = destination
    result["report_content"] = content
    result["reportContent"] = content
    # A new attempt replaces any earlier push outcome.
    result.pop("push_status", None)
    result.pop("push_error", None)

    if "export" in destination or "download" in destination or destination in {"review", ""}:
        # Mark delivered for in-app export/download — no external connector required.
        result["push_status"] = "exported"
    else:
        from app.services.tool_service import invoke_tool
        from app.services.tool_types import ToolContext

        ctx = ToolContext(
            client=client,
            org_id=org_id,
            actor_id=user_id or "system",
            settings=settings,
            environment_name=environment_name,
        )
        if "slack" in destination:
            channel = str(result.get("slack_channel") or result.get("channel") or "general").lstrip("#")
            delivery = invoke_tool(
                ctx,
                "slack.post_message",
                {"channel": channel, "message": content[:3000]},
            )
        elif "hubspot" in destination or destination in {"crm", "salesforce"} or "salesforce" in destination:
            # Salesforce share path uses HubSpot notes when SF write isn't wired for assignments.
            action = "hubspot.notes.create"
            if "salesforce" in destination:
                try:
                    from app.services.tool_service import list_registered_actions

                    registered = set(list_registered_actions())
                    if "salesforce.notes.create" in registered:
                        action = "salesforce.notes.create"
                    elif "salesforce.tasks.create" in registered:
                        action = "salesforce.tasks.create"
                except Exception:  # noqa: BLE001
                    action = "hubspot.notes.create"
            params: dict[str, Any] = {"body": content[:2000]}
            if result.get("contact_id"):
                params["contact_id"] = result.get("contact_id")
            if action.startswith("salesforce"):
                params = {"description": content[:2000], "subject": "Gravitre assignment deliverable"}
            delivery = invoke_tool(ctx, action, params)
        elif "outlook" in destination or "email" in destination or "gmail" in destination:
            to_addr = str(
                result.get("email_to")
                or result.get("to")
                or result.get("recipient")
                or ""
            ).strip()
            if not to_addr:
                raise ValueError(
                    "Outlook/email push needs a recipient. Edit the deliverable destination details "
                    "or choose Slack, HubSpot, or Export."
                )
            subject = str(result.get("email_subject") or "Gravitre assignment deliverable").strip()
            delivery = invoke_tool(
                ctx,
                "email.send",
                {"to": to_addr, "subject": subject, "body": content[:8000]},
            )
        else:
            raise ValueError(
                f"Destination '{destination}' is not supported for push yet. "
                "Choose Slack, HubSpot, Salesforce, Outlook (with recipient), or Export."
            )

        if not delivery.success:
            # invoke_tool reports failure in its result instead of raising, so a
            # failed or ambiguous send must never be recorded as delivered.
            if delivery.error_code == "outcome_uncertain":
                result["push_status"] = "outcome_uncertain"
                result["push_error"] = delivery.error_message
                result["push_attempted_at"] = _now()
                client.table("agent_jobs").update({"result": result, "updated_at": _now()}).eq("id", job_id).eq("org_id", org_id).execute()
                raise DeliveryBlocked(
                    f"The push to {destination} may have gone through before the connection dropped. "
                    f"Check {destination} before pushing again so it is not sent twice."
                )
            raise ValueError(delivery.error_message or f"Push to {destination} failed.")

    result["pushed_at"] = _now()
    result.setdefault("push_status", "sent")
    client.table("agent_jobs").update({"result": result, "updated_at": _now()}).eq("id", job_id).eq("org_id", org_id).execute()
    return {"ok": True, "destination": destination, "pushed_at": result["pushed_at"]}

def _assert_job_runnable(client: Any, org_id: str, job_id: str) -> None:
    from app.services.agent_interrupt_service import AgentExecutionInterrupted, enforce_interrupt

    try:
        enforce_interrupt(client, org_id, "agent_job", job_id)
    except AgentExecutionInterrupted:
        raise
    job = get_job(client, org_id, job_id)
    if not job:
        raise AgentExecutionInterrupted("cancel", "agent_job", job_id)
    if job.get("status") in ("cancelled", "paused"):
        raise AgentExecutionInterrupted("pause" if job.get("status") == "paused" else "cancel", "agent_job", job_id)


async def run_operator_job(settings: Settings, job: dict[str, Any]) -> dict[str, Any]:
    """Execute an operator_task job via AgentIntelligence + ReAct personas (STA-174)."""
    from app.operators.agent_intelligence import get_agent_intelligence, resolve_agent_record
    from app.operators.agent_prompts import build_synthetic_agent_for_task
    from app.services.plain_english_formatter import format_plain_english

    payload = job.get("payload") or {}
    org_id = job["org_id"]
    environment = job.get("environment") or "production"
    summary = (payload.get("task") or "Automation task").strip()
    context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    plan_defaults = {
        "analysis_summary": f"Prepared an execution plan for: {summary}",
        "finding_description": "Key steps identified and ready for execution.",
        "action_title": "Run workflow",
        "action_description": "Execute the recommended workflow steps.",
        "confidence": 75,
        "requires_approval": False,
    }

    client = get_supabase_client(settings)
    await asyncio.to_thread(_assert_job_runnable, client, job["org_id"], str(job["id"]))

    operator_id = payload.get("operator_id")
    agent: dict[str, Any] | None = None
    if operator_id:
        agent = resolve_agent_record(client, org_id, str(operator_id), environment_name=environment)
    if not agent:
        agent = build_synthetic_agent_for_task(summary, context=context)

    bound_run_id = await asyncio.to_thread(resolve_bound_run, client, job, for_execution=True)
    ai_degraded = False
    ai_degraded_reason: str | None = None
    agent_result = None
    try:
        parameters = dict(context)
        parameters.setdefault("include_task_history", False)
        agent_result = await get_agent_intelligence().execute_task(
            settings=settings,
            org_id=org_id,
            agent=agent,
            task=summary,
            parameters=parameters,
            actor_id=str(job.get("created_by") or agent.get("id") or "system"),
            task_id=str(job["id"]),
            run_id=bound_run_id,
            environment_name=environment,
            client=client,
        )
    except Exception as exc:  # noqa: BLE001
        ai_degraded = True
        ai_degraded_reason = getattr(exc, "code", None) or "ai_unavailable"
        logger.warning(
            "operator job AI fallback job_id=%s reason=%s error=%s",
            job.get("id"),
            ai_degraded_reason,
            str(exc),
        )

    if agent_result and not agent_result.error:
        handoff = agent_result.to_handoff_dict()
        finding = format_plain_english(
            _trace_finding_description(agent_result.react_trace) or plan_defaults["finding_description"],
            fallback=plan_defaults["finding_description"],
        )
        action_description = format_plain_english(
            agent_result.recommended_actions[0]
            if agent_result.recommended_actions
            else plan_defaults["action_description"],
            fallback=plan_defaults["action_description"],
        )
        ai_status = "ok"
        if agent_result.react_status == "error":
            ai_status = "degraded"
        result: dict[str, Any] = {
            **handoff,
            "task": {"description": summary, "status": "planned"},
            "aiStatus": ai_status,
            "analysis_summary": format_plain_english(
                agent_result.summary or plan_defaults["analysis_summary"],
                fallback=plan_defaults["analysis_summary"],
            ).strip()[:2000],
            "finding_description": str(finding).strip()[:2000],
            "action_title": plan_defaults["action_title"],
            "action_description": str(action_description).strip()[:2000],
            "confidence": int(agent_result.confidence or plan_defaults["confidence"]),
            "requires_approval": bool(agent_result.needs_human_input or plan_defaults["requires_approval"]),
            "provider": agent_result.provider,
            "model": agent_result.model,
        }
        result["recommended_actions"] = [
            format_plain_english(item, fallback=str(item)).strip()[:500]
            for item in (result.get("recommended_actions") or [])
            if item
        ]
    else:
        result = {
            "task": {"description": summary, "status": "planned"},
            "aiStatus": "degraded",
            "analysis_summary": plan_defaults["analysis_summary"],
            "finding_description": plan_defaults["finding_description"],
            "action_title": plan_defaults["action_title"],
            "action_description": plan_defaults["action_description"],
            "confidence": plan_defaults["confidence"],
            "requires_approval": plan_defaults["requires_approval"],
            "react_trace": [],
            "persona": None,
            "tool_calls": [],
            "execution_mode": "degraded",
            "executionMode": "degraded",
            "tools_available": 0,
            "toolsAvailable": 0,
            "tool_call_count": 0,
            "toolCallCount": 0,
            "execution_verified": False,
            "executionVerified": False,
        }
        if ai_degraded:
            result["aiDegradedReason"] = ai_degraded_reason or "ai_unavailable"
        elif agent_result and agent_result.error:
            result["error"] = agent_result.error
            result["aiDegradedReason"] = agent_result.error

    if ai_degraded_reason and ai_degraded:
        result["aiDegradedReason"] = ai_degraded_reason

    result = _attach_delivery_fields(result, context=context if isinstance(context, dict) else {})

    # Record AI-credit + operator usage (best-effort; never fails the job).
    try:
        client = get_supabase_client(settings)
        plan = get_plan_for_org(client, org_id)
        period_start, period_end = get_current_period()
        source_id = str(job["id"])
        ai_meta = build_ai_usage_metadata(
            [summary],
            [result.get("analysis_summary") or summary],
            result.get("model"),
            "model_call",
            source_id,
        )
        apply_usage_with_overage(
            client=client, org_id=org_id, environment=environment, metric_type="ai_credits",
            quantity=int(ai_meta["credits"]), plan=plan, period_start=period_start, period_end=period_end,
            metadata=ai_meta,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("agent job usage record skipped job_id=%s error=%s", job.get("id"), str(exc))

    return result


def _trace_finding_description(react_trace: list[dict[str, Any]]) -> str:
    from app.services.plain_english_formatter import format_plain_english

    for step in react_trace:
        observation = step.get("observation")
        if observation:
            return format_plain_english(observation, fallback=str(observation))[:500]
        thought = step.get("thought")
        if thought:
            return format_plain_english(thought, fallback=str(thought))[:500]
        tool_name = step.get("toolName") or step.get("action")
        if tool_name:
            label = str(tool_name).replace("_", " ").replace(".", " ")
            if step.get("toolSuccess"):
                return f"Executed {label} successfully."
            return f"Attempted {label}."
    return ""


async def run_agent_task_job(settings: Settings, job: dict[str, Any]) -> dict[str, Any]:
    """Execute an agent-scoped task via AgentIntelligence + ReAct (STA-165)."""
    from app.operators.agent_intelligence import get_agent_intelligence, resolve_agent_record

    payload = job.get("payload") or {}
    org_id = str(job["org_id"])
    environment = job.get("environment") or "default"
    task = str(payload.get("task") or "").strip()
    if not task:
        raise ValueError("agent_task requires payload.task")

    agent_id = str(payload.get("agent_id") or payload.get("agentId") or "")
    if not agent_id:
        raise ValueError("agent_task requires payload.agent_id")

    client = get_supabase_client(settings)
    await asyncio.to_thread(_assert_job_runnable, client, org_id, str(job["id"]))

    from app.services.job_workspace_service import get_job_workspace_service

    await get_job_workspace_service(settings).ensure_workspace(str(job["id"]), org_id)

    agent = resolve_agent_record(client, org_id, agent_id, environment_name=environment)
    if not agent:
        raise ValueError(f"Agent not found: {agent_id}")
    if (agent.get("status") or "active") != "active":
        raise ValueError(f"Agent is not active: {agent_id}")

    context = payload.get("context") or {}
    parameters = dict(context) if isinstance(context, dict) else {}
    if parameters.get("include_agent_memory") is None and parameters.get("useTrainingKnowledge") is not None:
        parameters["include_agent_memory"] = bool(parameters.get("useTrainingKnowledge"))

    briefing_raw = payload.get("briefing") or payload.get("handoff_briefing")
    briefing = briefing_raw if isinstance(briefing_raw, dict) else None

    result = await get_agent_intelligence().execute_task(
        settings=settings,
        org_id=org_id,
        agent=agent,
        task=task,
        briefing=briefing,
        parameters=parameters,
        actor_id=str(job.get("created_by") or agent_id),
        task_id=str(job["id"]),
        run_id=resolve_bound_run(client, job, for_execution=True),
        environment_name=environment,
        client=client,
    )
    output = result.to_handoff_dict()
    output["aiStatus"] = "ok" if not result.error else "error"
    output["task"] = {"description": task, "status": result.status}
    return _attach_delivery_fields(
        output,
        context=context if isinstance(context, dict) else {},
    )


async def _notify_swarm_job_finished(settings: Settings, client: Any, job: dict[str, Any]) -> None:
    try:
        from app.services.swarm_coordinator_service import handle_swarm_subtask_job_completed

        refreshed = get_job(client, job["org_id"], str(job["id"])) or job
        await handle_swarm_subtask_job_completed(client, refreshed)
    except Exception as exc:  # noqa: BLE001
        logger.warning("swarm job notify failed job_id=%s error=%s", job.get("id"), str(exc))


async def _notify_operator_job_finished(
    settings: Settings,
    client: Any,
    job: dict[str, Any],
    result: dict[str, Any],
) -> None:
    if job.get("kind") == "swarm_subtask":
        return  # parent owns completion and notification; a child is not an assignment
    user_id = str(job.get("created_by") or "").strip()
    org_id = str(job.get("org_id") or "").strip()
    if not user_id or not org_id:
        return
    from app.services.entity_link_service import build_entity_url
    from app.services.execution_outcome import VerifiedOutputRef, finalize_execution_outcome

    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    session_id = str(payload.get("session_id") or payload.get("sessionId") or "").strip()
    url = (
        build_entity_url("approval", str(job["id"]))
        if result.get("requires_approval")
        else (f"/ai?session={session_id}" if session_id else "/ai")
    )
    task = str(payload.get("task") or job.get("kind") or "operator task").strip()
    job_status = str(job.get("status") or "").strip().lower()
    terminal_status = "completed" if job_status == "completed" else "failed"
    # A finished job is not a finished objective: the agent's own write rollup
    # decides whether its changes are proven (completed), partial or unproven.
    outcome = result.get("outcome") if isinstance(result.get("outcome"), dict) else {}
    if terminal_status == "completed" and outcome.get("status") in {
        "partial_success",
        "verification_inconclusive",
        "failed",
    }:
        terminal_status = str(outcome["status"])
    # Completion authority is the persisted job binding, never task/model payloads.
    run_id = None
    try:
        run_id = resolve_bound_run(client, job)
        if not run_id:
            from uuid import NAMESPACE_URL, UUID, uuid5
            from app.workflows.repository import get_run_with_steps, mirror_legacy_run_to_contract

            # Legacy jobs have no binding. A deterministic tracking-only run
            # allows repeated completion without creating a fresh run each time.
            job_id = str(UUID(str(job["id"])))
            environment = str(job.get("environment") or "production")
            candidate = str(uuid5(NAMESPACE_URL, f"gravitre:assignment-outcome:{org_id}:{job_id}"))
            row = {
                "id": candidate, "org_id": org_id, "triggered_by": user_id,
                "environment": environment, "status": "running", "run_type": "execute",
                "trigger_type": "api", "run_hash": candidate.replace("-", ""),
                "definition_snapshot": {"name": (task or "Operator assignment")[:120], "steps": []},
                "parameters": {
                    "source": "assignment", "job_id": job_id, "assignment_tracking_only": True,
                },
            }
            client.table("workflow_runs").upsert(
                row, on_conflict="id", ignore_duplicates=True,
            ).execute()
            existing = get_run_with_steps(client, org_id, candidate, environment)
            params = existing.get("parameters") if existing else None
            if (
                not existing or str(existing.get("triggered_by")) != user_id
                or not isinstance(params, dict) or params.get("assignment_tracking_only") is not True
                or params.get("source") != "assignment" or params.get("job_id") != job_id
            ):
                raise ValueError("Invalid legacy assignment tracking identity")
            if not mirror_legacy_run_to_contract(client, candidate):
                raise RuntimeError("Legacy assignment tracking projection not acknowledged")
            run_id = candidate
    except Exception as exc:  # noqa: BLE001
        # Avoid replaying business work just because outcome attribution failed.
        # Fall back to the scoped job notification; no unverified run is updated.
        logger.warning("operator_job_run_resolution_failed job_id=%s error=%s", job.get("id"), type(exc).__name__)
        run_id = None

    finalize_execution_outcome(
        client,
        org_id=org_id,
        status=terminal_status,
        source="assignment",
        actor_id=user_id,
        run_id=run_id,
        persist_run=bool(run_id),
        error_summary=None if terminal_status == "completed" else (
            str(result.get("error") or job.get("error") or f"Operator task failed: {task[:160]}")
        ),
        verified_output=VerifiedOutputRef(
            summary=f"Finished: {task[:160]}",
            result_url=url,
            entity_type="workflow_run" if run_id else "agent_job",
            entity_id=run_id or str(job.get("id") or ""),
        ),
        notification_title=_assignment_notification_title(terminal_status),
        notification_body=f"Finished: {task[:160]}. Open Gravitre to review the result.",
        channel_hints={"bell": True, "email": True},
        email_context={
            "kind": "assignment_completion",
            "job_id": str(job.get("id") or ""),
            "task_title": task[:120] or "Assignment",
            "requires_approval": bool(result.get("requires_approval")),
            "final_status": terminal_status,
        },
        metadata={
            "path": "agent_job",
            "job_id": str(job.get("id") or ""),
            "job_kind": job.get("kind"),
            "outcome_rollup": outcome or None,
            "requires_outcome_verification": int(outcome.get("consequential") or 0) > 0,
        },
    )


def _assignment_notification_title(status: str) -> str:
    return {
        "completed": "Operator task completed",
        "partial_success": "Operator task partly completed",
        "verification_inconclusive": "Operator task finished, changes unconfirmed",
    }.get(status, "Operator task failed")


from app.services.swarm_coordinator_service import run_swarm_subtask_job

_HANDLERS = {
    "operator_task": run_operator_job,
    "agent_task": run_agent_task_job,
    "swarm_subtask": run_swarm_subtask_job,
}


# ---------------------------------------------------------------------------
# In-process worker
# ---------------------------------------------------------------------------


async def _process_job_id(settings: Settings, job_id: str) -> bool:
    """Claim and process a job by id. Returns True if handled."""
    client = get_supabase_client(settings)
    job = await asyncio.to_thread(claim_job_by_id, client, job_id)
    if not job:
        return False
    return await _process_claimed_job(settings, client, job)


async def _process_claimed_job(settings: Settings, client: Any, job: dict[str, Any]) -> bool:
    handler = _HANDLERS.get(job.get("kind") or "")
    timeout_s = _time_limit(job)
    from app.services.agent_interrupt_service import AgentExecutionInterrupted

    try:
        if handler is None:
            raise ValueError(f"no handler for kind={job.get('kind')}")
        result = await asyncio.wait_for(handler(settings, job), timeout=timeout_s)
        await asyncio.to_thread(_assert_job_runnable, client, job["org_id"], str(job["id"]))
        if not await asyncio.to_thread(complete_job, client, job["id"], result, claim=job):
            return True  # stale worker must not publish approval or completion
        from app.marketplace.adoption import maybe_record_agent_adoption
        await asyncio.to_thread(maybe_record_agent_adoption, client, job)
        from app.services.approval_record_service import maybe_create_agent_job_approval

        await asyncio.to_thread(maybe_create_agent_job_approval, client, job, result)
        refreshed = get_job(client, job["org_id"], str(job["id"])) or job
        await _notify_swarm_job_finished(settings, client, refreshed)
        await _notify_operator_job_finished(settings, client, refreshed, result if isinstance(result, dict) else {})
        logger.info("agent_job_completed id=%s kind=%s", job["id"], job.get("kind"))
    except AgentExecutionInterrupted as exc:
        if exc.signal == "pause":
            await asyncio.to_thread(pause_job, client, job["org_id"], str(job["id"]))
        else:
            await asyncio.to_thread(cancel_job, client, job["org_id"], str(job["id"]))
            refreshed = get_job(client, job["org_id"], str(job["id"])) or job
            await _notify_swarm_job_finished(settings, client, refreshed)
        logger.info("agent_job_interrupted id=%s signal=%s", job.get("id"), exc.signal)
    except TimeoutError:
        if not await asyncio.to_thread(fail_or_requeue_job, client, job, "execution_timeout"):
            return True
        refreshed = get_job(client, job["org_id"], str(job["id"])) or job
        if refreshed.get("status") == "failed":
            await _notify_swarm_job_finished(settings, client, refreshed)
            await _notify_operator_job_finished(
                settings, client, refreshed, {"error": "execution_timeout"}
            )
        logger.warning("agent_job_timeout id=%s timeout_s=%s", job.get("id"), timeout_s)
    except Exception as exc:  # noqa: BLE001
        logger.warning("agent_job_failed id=%s error=%s", job.get("id"), str(exc))
        if not await asyncio.to_thread(fail_or_requeue_job, client, job, str(exc)):
            return True
        refreshed = get_job(client, job["org_id"], str(job["id"])) or job
        if refreshed.get("status") == "failed":
            await _notify_swarm_job_finished(settings, client, refreshed)
            await _notify_operator_job_finished(
                settings, client, refreshed, {"error": str(exc)}
            )
    return True


async def _process_one(settings: Settings) -> bool:
    """Claim and process a single job. Returns True if a job was handled."""
    client = get_supabase_client(settings)
    job = await asyncio.to_thread(claim_next_job, client)
    if not job:
        return False
    return await _process_claimed_job(settings, client, job)

async def _close_abandoned_jobs(settings: Settings, limit: int = 10) -> None:
    """Closes and reports one job at a time, a few per check, so a failure or restart can't leave many unreported."""
    client = get_supabase_client(settings)
    closed = 0
    for job in await asyncio.to_thread(longest_running_jobs, client):
        try:
            failed = await asyncio.to_thread(fail_if_abandoned, client, job)
            if not failed:
                continue
            closed += 1
            logger.warning("agent_job_abandoned id=%s kind=%s", job.get("id"), job.get("kind"))
            await _notify_swarm_job_finished(settings, client, failed)
            await _notify_operator_job_finished(settings, client, failed, {"error": ABANDONED_ERROR})
        except Exception as exc:  # noqa: BLE001 - the others still need closing
            logger.warning("agent_job_abandoned_close_failed id=%s error=%s", job.get("id"), type(exc).__name__)
        if closed >= limit:
            return
        await asyncio.sleep(0)


async def _worker_loop(poll_seconds: int, settings: Settings) -> None:
    from app.workers.queue import dequeue_agent_execution_job

    next_check = 0.0
    while True:
        if time.monotonic() >= next_check:
            next_check = time.monotonic() + 60
            try:
                await _close_abandoned_jobs(settings)
            except Exception as exc:  # noqa: BLE001 - waiting jobs must still run
                logger.warning("agent_job_abandoned_check_failed error=%s", str(exc))
        try:
            raw = await dequeue_agent_execution_job(timeout_seconds=poll_seconds)
            if raw:
                job_id = raw
                if raw.startswith("{"):
                    job_id = str(json.loads(raw).get("job_id") or raw)
                handled = await _process_job_id(settings, job_id)
                if handled:
                    continue
            handled = await _process_one(settings)
        except Exception as exc:  # noqa: BLE001 - never let the loop die
            logger.warning("agent_job_worker tick error: %s", str(exc))
            handled = False
        if not handled:
            await asyncio.sleep(poll_seconds)


def start_agent_job_worker() -> asyncio.Task | None:
    try:
        settings = get_settings()
        if not bool(getattr(settings, "agent_job_worker_enabled", True)):
            logger.info("agent job worker disabled")
            return None
        poll = int(getattr(settings, "agent_job_poll_seconds", 5) or 5)
    except Exception as exc:  # noqa: BLE001
        logger.warning("agent job worker not started: %s", str(exc))
        return None
    logger.info("agent job worker started poll=%ss", poll)
    return asyncio.create_task(_worker_loop(poll, settings))


async def stop_agent_job_worker(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.warning("agent job worker stop error: %s", str(exc))

