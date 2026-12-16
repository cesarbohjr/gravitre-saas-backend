"""Bounded repair of committed terminal delivery receipts, never provider replay.

The relay scheduler runs this independently of the optional learning subscriber.
Only versioned canonical outcomes are eligible; legacy notification markers are
not interpreted as resumable receipts. Stable delivery IDs and monotone
checkpoints make concurrent repairs safe for the durable channels.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.logging import get_logger
from app.services import execution_outcome as outcome

logger = get_logger(__name__)
_SOURCES = {"chat_orch", "assistant_chat", "canvas", "api", "worker", "assignment", "browser_extension"}


def recover_outcome_receipt(client: Any, *, org_id: str, run_id: str) -> str:
    rows = (client.table("workflow_runs")
            .select("id,org_id,workflow_id,status,completed_at,error_message,parameters")
            .eq("org_id", org_id).eq("id", run_id).limit(1).execute().data or [])
    if len(rows) != 1:
        return "skipped"
    row = rows[0]
    if str(row.get("id")) != run_id or str(row.get("org_id")) != org_id:
        return "skipped"
    params = row.get("parameters")
    status = row.get("status")
    if (not isinstance(params, dict) or params.get("terminal_outcome_version") != 2
            or params.get("outcome_fanout_version") != 1
            or status not in outcome.TERMINAL_STATUSES or not row.get("completed_at")):
        return "skipped"
    receipt = params.get("outcome_fanout")
    if not isinstance(receipt, dict) or receipt.get("status") != status:
        return "skipped"
    if receipt.get("complete") is True:
        return "complete"
    actor = params.get("outcome_actor_id")
    if (params.get("outcome_actor_required") is True or receipt.get("actor_required") is True) and not actor:
        return "blocked"
    meta = {key: params[key] for key in outcome._OUTCOME_PROOF_KEYS if key in params}
    if status == "completed" and outcome._requires_outcome_proof(meta) and not outcome._completion_proven(meta):
        return "blocked"
    source = params.get("outcome_source") or params.get("source")
    if not isinstance(source, str) or source not in _SOURCES:
        source = "worker"  # explicitly the repair worker for older committed rows
    event = outcome.ExecutionOutcomeEvent(
        org_id=org_id, run_id=run_id, status=status, source=source,
        actor_id=actor, workflow_id=row.get("workflow_id"), timestamp=row["completed_at"],
        error_summary=row.get("error_message"), metadata=meta,
        verified_output=outcome._coerce_verified_output(params.get("verified_output")),
    )
    fanout = {key: receipt.get(key) is True for key in outcome._DURABLE_FANOUT_CHANNELS}
    fanout["run_persisted"] = True
    if not outcome._checkpoint_fanout(client, event, fanout):
        return "blocked"

    # Do not call the full finalizer (no chat memory, live stream, provider
    # dispatch, or email retry). The elected inbox retains exclusive ownership.
    if actor and not fanout["audit_written"]:
        fanout["audit_written"] = bool(outcome._write_audit(client, event, status))
        if not outcome._checkpoint_fanout(client, event, fanout):
            return "blocked"
    if actor and not fanout["notification_emitted"] and not (
        status == "completed" and params.get("verification_owns_terminal") is True
    ):
        fanout["notification_emitted"] = bool(outcome._emit_notification(client, event, status))
        if not outcome._checkpoint_fanout(client, event, fanout):
            return "blocked"
    if not fanout["learning_recorded"]:
        fanout["learning_recorded"] = bool(outcome._record_learning(client, event, status, row["completed_at"]))
        if not outcome._checkpoint_fanout(client, event, fanout):
            return "blocked"
    play = params.get("play")
    play_required = bool(isinstance(play, dict) and play.get("key")
                         and status in {"completed", "partial_success", "flagged_for_review"}
                         and outcome._play_writes(event))
    play_ready = not play_required or outcome._record_play_actioned_result(client, event, status, row["completed_at"])
    if not outcome._checkpoint_fanout(client, event, fanout, finalize=play_ready):
        return "blocked"
    final = outcome._load_fanout_receipt(client, event)
    return "complete" if final.get("complete") is True else "pending"


class OutcomeReceiptRecovery:
    """Rotate through incomplete run IDs so blocked rows cannot starve later ones."""

    def __init__(self, client: Any, *, batch_size: int = 20):
        self.client = client
        self.batch_size = max(1, min(100, batch_size))
        self.cursor: str | None = None

    def run_once(self) -> dict[str, int]:
        query = (self.client.table("workflow_runs").select("id,org_id")
                 .contains("parameters", {"terminal_outcome_version": 2,
                                            "outcome_fanout_version": 1, "outcome_finalized": False})
                 .in_("status", sorted(outcome.TERMINAL_STATUSES))
                 # Give the original finalizer and elected inbox worker a grace
                 # period, rather than competing with every live completion.
                 .lt("completed_at", (datetime.now(UTC) - timedelta(minutes=2)).isoformat())
                 .order("id"))
        if self.cursor:
            query = query.gt("id", self.cursor)
        rows = query.limit(self.batch_size).execute().data or []
        counts = {"scanned": len(rows), "complete": 0, "pending": 0, "blocked": 0, "skipped": 0, "errors": 0}
        for row in rows:
            try:
                if not row.get("org_id") or not row.get("id"):
                    counts["skipped"] += 1
                    continue
                state = recover_outcome_receipt(self.client, org_id=str(row["org_id"]), run_id=str(row["id"]))
                counts[state] += 1
            except Exception as exc:  # failed rows remain discoverable on the next rotation
                counts["errors"] += 1
                logger.warning("outcome_receipt_recovery_failed run_id=%s error=%s", row.get("id"), type(exc).__name__)
        self.cursor = str(rows[-1]["id"]) if len(rows) == self.batch_size and rows[-1].get("id") else None
        return counts
