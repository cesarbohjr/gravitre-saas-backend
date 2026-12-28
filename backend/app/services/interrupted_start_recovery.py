"""Clean up after a server that stopped while it was starting a run.

A start saves the run, its approval scope, its charge and its steps one after another, then links it to its Play. A
stop in between leaves a waiting run that was never finished, or a Play that says it is running with no run. Nothing
has been sent anywhere at that point, because a waiting run does nothing until it is approved.

* A run without all its steps is closed as failed, so it can be started again. The database closes it and takes back
  its charge in one go, exactly once, and holds it for a person if anything shows that work began.
* A Play is linked to every run that was fully set up, whatever became of it since, so its approval and its result
  reach its Goal. While one of its runs is still unfinished the Play waits for the next sweep.
* A Play none of whose runs was set up is closed as failed.

SLA Rescue runs started by a ticket have their own relay for this; other webhook runs are handled here. Every change is made only if the row is still as it was read.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.logging import get_logger
from app.services.member_email_visibility import _all
from app.services.objective_ticket_trigger import PLAY, _ticket_play
from app.workflows.audit import write_audit_event

logger = get_logger(__name__)

ACTOR = "system:interrupted_start_recovery"
CLOSED = ("The server stopped while this run was being set up. Nothing was changed. Start it again. "
          "If a Goal started it, check the Goal's plan again first.")
_LOOK_BACK = timedelta(days=7)
_RUN = "id,org_id,status,trigger_type,parameters,definition_snapshot,error_message"


def never_set_up(run: dict[str, Any], steps: list[dict[str, Any]]) -> bool:
    """A waiting run whose start didn't finish: a step is missing and none has been worked on yet."""
    definition = run.get("definition_snapshot")
    planned = definition.get("steps") if isinstance(definition, dict) else None
    return (run.get("status") == "pending_approval" and _ticket_play(run) is None
            and isinstance(planned, list) and len(steps) < len(planned)
            and all(s.get("status") == "pending" and not s.get("started_at") for s in steps))


def close_unstarted_run(client: Any, run: dict[str, Any], message: str, actor: str, idle_before: datetime) -> str:
    """Close a run that never started and take back its charge; the database decides, and says what it did.

    A run set running at or after ``idle_before`` is left alone: it may only be waiting for its worker.
    """
    outcome = str(client.rpc("close_unstarted_run", {
        "p_org_id": str(run["org_id"]), "p_run_id": str(run["id"]), "p_from_status": run["status"],
        "p_message": message[:1000], "p_idle_before": idle_before.isoformat()}).execute().data)
    if outcome not in {"reversed", "nothing_charged", "refund_due", "held", "started", "changed", "already"}:
        raise ValueError(f"Unexpected answer to closing a run: {outcome[:80]}")
    if outcome not in {"reversed", "nothing_charged", "refund_due", "held"}:
        return outcome
    try:
        from app.workflows.repository import mirror_legacy_run_to_contract

        mirror_legacy_run_to_contract(client, str(run["id"]))
    except Exception as exc:  # noqa: BLE001
        logger.info("interrupted_start_mirror_skipped run_id=%s error=%s", run["id"], type(exc).__name__)
    if outcome in {"refund_due", "held"}:
        logger.error("run_charge_needs_a_person run_id=%s outcome=%s", run["id"], outcome)
    write_audit_event(client, org_id=str(run["org_id"]), actor_id=actor, action="workflow.run.recovered",
                      resource_type="workflow_run", resource_id=str(run["id"]),
                      metadata={"from_status": run["status"], "to_status": "flagged_for_review" if outcome == "held" else "failed",
                                "reason": "start_interrupted", "charge": outcome})
    return outcome


def report_charges_for_a_person(client: Any) -> int:
    """Say, every sweep until someone settles them, which ended runs still have a charge a person must decide on."""
    rows = (client.table("run_charge_reversals").select("run_id,outcome").in_("outcome", ["refund_due", "held"])
            .is_("settled_at", "null").order("created_at").limit(100).execute().data or [])
    if rows:
        logger.error("run_charges_need_a_person count=%s oldest_run_id=%s outcome=%s", len(rows), rows[0]["run_id"], rows[0]["outcome"])
    return len(rows)


def _close_run(client: Any, run: dict[str, Any], now: datetime) -> bool:
    return close_unstarted_run(client, run, CLOSED, ACTOR, now) in {"reversed", "nothing_charged", "refund_due", "held"}


def _steps(client: Any, run: dict[str, Any]) -> list[dict[str, Any]]:
    return client.table("workflow_steps").select("id,status,started_at").eq("run_id", run["id"]).execute().data or []


def _settle_play(client: Any, play: dict[str, Any], now: datetime) -> str | None:
    if play.get("trigger_type") == "webhook" and play.get("play_key") == PLAY:
        return None
    runs = (client.table("workflow_runs").select(_RUN).eq("org_id", play["org_id"])
            .eq("parameters->play->>run_id", play["id"]).order("created_at").execute().data or [])
    if any(never_set_up(r, _steps(client, r)) for r in runs):
        return None  # Too recent to close, or closing it just failed.
    usable = [r for r in runs if r.get("error_message") != CLOSED]
    states = {r["status"] for r in usable}
    status = ("awaiting_approval" if "pending_approval" in states else "running" if states - {"failed"} else "failed")
    change = {"status": status, **({"completed_at": now.isoformat()} if status == "failed" else {}),
              **({"workflow_run_ids": [str(r["id"]) for r in usable]} if usable else {})}
    asked = client.table("play_runs").update(change)
    if not (asked.eq("id", play["id"]).eq("org_id", play["org_id"]).eq("status", "running")
            .eq("workflow_run_ids", "{}").execute().data):
        return None
    done = "play_linked" if usable else "play_closed"
    write_audit_event(client, org_id=str(play["org_id"]), actor_id=ACTOR, action="play.run.recovered",
                      resource_type="play_run", resource_id=str(play["id"]), metadata={"outcome": done})
    return done


def recover_interrupted_starts(client: Any, *, threshold_minutes: int, now: datetime | None = None) -> dict[str, int]:
    now = now or datetime.now(timezone.utc)
    since, before = (now - _LOOK_BACK).isoformat(), (now - timedelta(minutes=max(5, threshold_minutes))).isoformat()
    did: dict[str, int] = {}

    def attempt(what: Any, row: dict[str, Any]) -> None:
        try:
            result = what(client, row, now)
        except Exception as exc:  # noqa: BLE001  (the next sweep tries again)
            logger.warning("interrupted_start_recovery_failed id=%s error=%s", row.get("id"), type(exc).__name__)
            return
        if result:
            name = result if isinstance(result, str) else "run_closed"
            did[name] = did.get(name, 0) + 1

    for run in _all(lambda: client.table("workflow_runs").select(_RUN).eq("status", "pending_approval")
                    .gte("created_at", since).lt("created_at", before).order("id")):
        if never_set_up(run, _steps(client, run)):
            attempt(_close_run, run)
    for play in _all(lambda: client.table("play_runs").select("id,org_id,play_key,trigger_type").eq("status", "running")
                     .eq("workflow_run_ids", "{}").gte("started_at", since).lt("started_at", before).order("id")):
        attempt(_settle_play, play)
    return did
