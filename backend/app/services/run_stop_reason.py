"""Why a run stopped short, in one sentence that Web, Chat and Voice all use as written."""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

CONNECTOR_UNAVAILABLE = "connector_unavailable"
CONNECTOR_NOT_CONNECTED = "connector_not_connected"
CHANGE_UNCONFIRMED = "change_unconfirmed"
PARTLY_DONE = "partly_done"
CHANGE_MADE = "change_made"
FIELD_REFUSED = "record_field_refused"

# A tool's own codes when its saved connection was refused, was missing or didn't check out.
_NOT_CONNECTED_CODES = frozenset({"auth_expired", CONNECTOR_NOT_CONNECTED})

# Also the run's own error line, so it says nothing about what other steps changed.
STEP_UNAVAILABLE = ("The connected app wasn't available, so this step didn't finish. "
                    "Check the connection before you run it again.")
STEP_NOT_CONNECTED = ("Gravitre couldn't use its connection to this app, so this step didn't finish. "
                      "Reconnect the app before you run it again.")
STEP_FIELD_REFUSED = ("This step sets a field or a choice that the connected app doesn't have or won't let change, "
                      "so it sent nothing. Check the step's fields before you run it again.")


def step_stop(reason_code: str | None) -> tuple[str, str] | None:
    """The code and sentence a step stores when its app couldn't be used, else ``None``."""
    if reason_code == CONNECTOR_UNAVAILABLE:
        return CONNECTOR_UNAVAILABLE, STEP_UNAVAILABLE
    if reason_code in _NOT_CONNECTED_CODES:
        return CONNECTOR_NOT_CONNECTED, STEP_NOT_CONNECTED
    if reason_code == FIELD_REFUSED:
        return FIELD_REFUSED, STEP_FIELD_REFUSED
    return None


_MESSAGES = {
    CONNECTOR_UNAVAILABLE: ("A connected app wasn't available, so the run stopped before changing anything. "
                            "Check the connection, then re-check the goal's plan to run it again."),
    CONNECTOR_NOT_CONNECTED: ("Gravitre couldn't use its connection to an app, so the run stopped before changing anything. "
                              "Reconnect the app, then re-check the goal's plan to run it again."),
    CHANGE_UNCONFIRMED: ("The connected app didn't confirm the change, so it may or may not have been made. "
                         "Gravitre didn't try it again. Check the app before you run it again."),
    PARTLY_DONE: ("Part of this run was done before it stopped. Check which steps finished before you run anything again, "
                  "so a change isn't made twice."),
    CHANGE_MADE: ("The run was cancelled, but its change had already been made in the connected app. "
                  "Check the app before you run it again, so the change isn't made twice."),
}


def unsettled_writes(client: Any, org_id: str, run_id: str) -> int:
    """How many changes this run sent and never settled. A failed read raises: not knowing isn't none."""
    rows = (client.table("write_invoke_idempotency").select("status,dispatch_committed_at").eq("org_id", org_id)
            .eq("authority_run_id", run_id).in_("status", ["uncertain", "in_progress"]).limit(501).execute().data or [])
    return sum(1 for row in rows if row.get("dispatch_committed_at"))


def step_unconfirmed(step: dict[str, Any]) -> bool:
    """A step that was sent, or cut off, without saying whether it took effect."""
    code = str(step.get("error_code") or "").lower()
    return (code == "outcome_uncertain" or step.get("status") == "running"
            or (code == "interrupted" and step.get("is_retryable") is not True))


_STOPPED = frozenset({"failed", "partial_success", "verification_inconclusive", "flagged_for_review", "cancelled"})


def stop_reasons(client: Any, org_id: str, runs: dict[str, Any]) -> dict[str, dict[str, str]]:
    """``{run id: {"reason", "message"}}`` for the stopped runs in ``runs`` ({run id: status}).

    Read from the run's durable write receipts and step codes. A write that was sent and never
    settled outranks everything else. "Before changing anything" is said only for a run that ended
    ``failed`` with no sent write. One whose other steps changed something ends ``partial_success``,
    or, if that change read back wrong, still has its sent receipt. Cancelling can't take back a change
    already sent: a cancelled run says when its change was made, and has no entry when nothing was sent.
    Anything else has no entry, so the run is only called failed or stopped. A read that fails leaves
    the reasons out rather than hiding the runs themselves.
    """
    try:
        return _stop_reasons(client, org_id, runs)
    except Exception as exc:  # noqa: BLE001 - an explanation must never cost the caller its runs
        logger.warning("run_stop_reason_unavailable org_id=%s error_type=%s", org_id, type(exc).__name__)
        return {}


def _stop_reasons(client: Any, org_id: str, runs: dict[str, Any]) -> dict[str, dict[str, str]]:
    stopped = [rid for rid, status in runs.items() if status in _STOPPED]
    if not stopped:
        return {}
    receipts = (client.table("write_invoke_idempotency").select("authority_run_id,status,dispatch_committed_at")
                .eq("org_id", org_id).in_("authority_run_id", stopped).limit(501).execute().data or [])
    steps = (client.table("workflow_steps").select("run_id,status,error_code").eq("org_id", org_id)
             .in_("run_id", stopped).eq("status", "failed").limit(501).execute().data or [])
    if len(receipts) > 500 or len(steps) > 500:
        return {}
    out: dict[str, dict[str, str]] = {}
    for rid in stopped:
        sent = [r for r in receipts if r.get("authority_run_id") == rid and r.get("dispatch_committed_at")]
        # An analysis the run may carry on without never ends a run, so it isn't the reason this one stopped.
        codes = {s.get("error_code") for s in steps if s.get("run_id") == rid} - {"agent_analysis_optional"}
        if any(r.get("status") in ("uncertain", "in_progress") for r in sent):
            reason = CHANGE_UNCONFIRMED
        elif runs[rid] == "failed" and not sent and codes in ({CONNECTOR_UNAVAILABLE}, {CONNECTOR_NOT_CONNECTED}):
            reason = codes.pop()
        elif runs[rid] == "partial_success":
            reason = PARTLY_DONE
        elif runs[rid] == "cancelled" and any(r.get("status") == "completed" for r in sent):
            reason = CHANGE_MADE
        else:
            continue
        out[rid] = {"reason": reason, "message": _MESSAGES[reason]}
    return out
