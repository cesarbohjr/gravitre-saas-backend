"""Run once before an older server takes over: end the Staging work it would do in Production, then hand it the queue.

Servers from before environment marks don't read them. A yes or an approval given in Production there runs what was prepared
in Staging, and a Staging run's agent steps use Production's connections. Servers from before events waited for a busy
workflow never start those, in Production either. Stop new events coming in first, and let these start on this build while
they can (--check counts them). What is left is closed unstarted. Then, with every server of this build stopped:

    python scripts/release/prepare_rollback.py --check             # only counts
    python scripts/release/prepare_rollback.py --servers-stopped   # ends it, looks again, then moves the queue
    python scripts/release/prepare_rollback.py --servers-stopped --events-only   # an older server that has the marks but not waiting events

Nothing is sent to a connected app and nothing is started. What waited is cancelled or rejected, by the app's own rules, so a
run that never started isn't charged. What may have been sent already is left for a person to check, never repeated or called
done. A Staging run that stopped, but could still be retried into an agent step, can't be any more: it then shows as cancelled
or for review, even if some of its steps were done, and what it was before is in the audit trail. Staging schedules are turned
off; their ids are in the audit trail, to turn on again later. Every change is in the audit trail first. It exits with 1, and
leaves the queue where the older server can't see it, if any of it is still there or comes back: don't start the older server
then. Running it again is safe.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

sys.path.append(str(Path(__file__).resolve().parents[2] / "backend"))

WHY = "Closed before going back to an older version of Gravitre, which can't keep Staging work apart from Production. Closing it sent nothing. Start it again if you still need it."
WHY_EVENT = "An event that waited for its workflow was closed before going back to an older version of Gravitre, which would never have started it. Nothing was sent. The app it came from can send it again."
NOT_STARTED_EVENT = "going_back_to_an_older_version"
RESULT = "This result can be read but no longer sent: Gravitre went back to an older version, which can't keep Staging work apart from Production. Ask for it again to send it."
NO_RETRY = "This run had already stopped. Its steps can't be retried now that Gravitre is going back to an older version, which would run its agent steps in Production."
MAYBE_SENT = "Stopped before going back to an older version of Gravitre, while it was working. It may or may not have changed something: check the connected app before starting it again. Nothing was repeated."
ACTOR = "system:prepare_rollback"
PAGE = 500
LIVE_RUNS = ("running", "verifying", "pending_approval", "awaiting_approval", "paused")
LIVE_JOBS = ("queued", "running", "paused")
#: Ended, but the older server lets a person retry one step of them, and carries on from there under the approval they had.
RETRYABLE_RUNS = ("failed", "partial_success", "verification_inconclusive")
#: What waits in a chat with one of these waits for an answer or a detail, and has sent nothing. Any other word, a new one too, may
#: have: it was being sent, wasn't confirmed, was being checked, or is a plan whose earlier steps are done.
ONLY_WAITING = ("", "collecting", "clarifying", "needs_clarification", "awaiting_params", "awaiting_user", "awaiting_confirm", "awaiting_user_confirmation",
                "awaiting_plan_confirm", "awaiting_approval", "awaiting_admin_approval")
#: How far it got, where its status no longer says so: a write nobody confirmed is saved as cancelled.
SENT_STAGES = ("EXECUTING", "VERIFYING", "OUTCOME_UNCERTAIN", "AWAITING_RECONCILIATION")
#: The only failures that prove nothing was started, when it waits for a yes again after one.
NOT_STARTED = ("EXECUTION_NOT_STARTED", "ASSIGNMENT_NOT_CREATED")
#: Where a conversation says which environment its notes, or something waiting in them, belong to.
MARKS = ("environment_name", "pending_task->>environment_name", "offered_action->>environment_name", "pending_on_hold_task->>environment_name")
ON_HOLD = ("pending_on_hold", "pending_on_hold_task", "pending_on_hold_plan")


def elsewhere(name: Any) -> bool:
    from app.connectors.constants import DEFAULT_ENVIRONMENT, normalize_environment_name

    return normalize_environment_name(name) != DEFAULT_ENVIRONMENT


def paged(query: Callable[[], Any]) -> Iterator[dict[str, Any]]:
    """Every row, by id, so none is missed when more than one page is left."""
    last = None
    while True:
        asked = query().order("id").limit(PAGE)
        found = (asked.gt("id", last) if last else asked).execute().data or []
        yield from found
        if len(found) < PAGE:
            return
        last = found[-1]["id"]


def audit(client: Any, org: str, kind: str, row_id: str, **detail: Any) -> None:
    """Before the change it is about. What can't be written down isn't done, so it is still there on the next look."""
    from app.workflows.audit import write_audit_event

    if not write_audit_event(client, org_id=org, actor_id=ACTOR, action="environment.closing_for_rollback", resource_type=kind, resource_id=row_id,
                             metadata={"by": ACTOR, "reason": WHY, **detail}):
        raise RuntimeError("the audit trail didn't take it")


# ---- What is there

def conversations(client: Any) -> list[dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for mark in MARKS:
        path = f"task_state->>{mark}" if "->" not in mark else f"task_state->{mark}"
        for row in paged(lambda path=path: client.table("conversations").select("id,org_id,task_state").not_.is_(path, "null").neq(path, "production")):
            state = row.get("task_state") or {}
            if any(elsewhere(part.get("environment_name")) for part in [state, *(state.get(k) for k in ("pending_task", "offered_action", "pending_on_hold_task"))]
                   if isinstance(part, dict)):
                found[row["id"]] = row
    return list(found.values())


def approvals(client: Any) -> list[dict[str, Any]]:
    path = "context->>environment_name"
    return [r for r in paged(lambda: client.table("approvals").select("id,org_id,type,context").eq("status", "pending").not_.is_(path, "null").neq(path, "production"))
            if elsewhere((r.get("context") or {}).get("environment_name"))]


def runs(client: Any) -> list[dict[str, Any]]:
    return [r for r in paged(lambda: client.table("workflow_runs").select("id,org_id,status,created_at,running_since,triggered_by,workflow_id,environment,parameters")
                             .in_("status", list(LIVE_RUNS)).neq("environment", "production")) if elsewhere(r.get("environment"))]


def has_agent_step(definition: Any) -> bool:
    """Whether one of its steps is an agent's. One that can't be read counts as having one."""
    if not isinstance(definition, dict) or not (definition.get("graph") or definition.get("steps")):
        return True
    return '"agent"' in json.dumps(definition)


def steps_of(client: Any, run: str) -> list[dict[str, Any]]:
    return (client.table("workflow_steps").select("id,step_id,step_index,step_type,status,is_retryable,created_at,started_at,completed_at,input_snapshot,output_snapshot")
            .eq("run_id", run).execute().data or [])


def retryable_runs(client: Any) -> list[dict[str, Any]]:
    ended = paged(lambda: client.table("workflow_runs").select("id,org_id,status,error_message,environment,definition_snapshot,parameters")
                  .in_("status", list(RETRYABLE_RUNS)).neq("environment", "production"))
    return [r for r in ended if elsewhere(r.get("environment")) and has_agent_step(r.get("definition_snapshot"))
            and any(s["status"] == "failed" or s.get("is_retryable") for s in steps_of(client, r["id"]))]


def deliverable(job: dict[str, Any]) -> bool:
    """A finished result the older server would still send, through the connections of whoever presses the button."""
    return job["status"] == "completed" and (job.get("result") or {}).get("approval_status") != "rejected"


def assignments(client: Any) -> list[dict[str, Any]]:
    return [r for r in paged(lambda: client.table("agent_jobs").select("id,org_id,status,environment,result,started_at,attempts").in_("status", [*LIVE_JOBS, "completed"])
                             .neq("environment", "production")) if elsewhere(r.get("environment")) and (r["status"] in LIVE_JOBS or deliverable(r))]


def schedules(client: Any) -> list[dict[str, Any]]:
    return [r for r in paged(lambda: client.table("workflow_schedules").select("id,org_id,environment").eq("enabled", True).neq("environment", "production"))
            if elsewhere(r.get("environment"))]


def follow_ups(client: Any) -> list[dict[str, Any]]:
    """Goals allowed to carry on by themselves. Off unless both settings are on, and then a person turns them off first."""
    from app.config import get_settings
    from app.services.objective_continuation import _consent, continuation_enabled

    if not continuation_enabled(get_settings(), "event"):
        return []
    consenting = [(g, _consent(g)) for g in paged(lambda: client.table("goals").select("id,org_id,success_metrics").eq("status", "active"))]
    named = {r["id"]: r["name"] for r in paged(lambda: client.table("environments").select("id,name"))}
    return [g for g, consent in consenting if consent and elsewhere(named.get(consent["environmentId"], "unknown"))]


def interrupted_answers() -> list[str]:
    """Answers cut off in Staging, kept for a few minutes for "go on"."""
    from app.config import get_settings
    from app.services.chat_interrupt_resume_service import interrupt_key

    if not (get_settings().redis_url or "").strip():
        return []
    with queue() as line:
        found = [key for key in line.scan_iter(interrupt_key("", "").rstrip(":") + "*")]
        return [key for key, raw in zip(found, line.mget(found) if found else [], strict=True) if raw and elsewhere(json.loads(raw).get("environment_name"))]


def held_events(client: Any) -> list[dict[str, Any]]:
    """Events saved for their turn, which have no run yet. In Production too: the older server wouldn't start them either."""
    from app.services.held_workflow_events import TABLE, _no_table

    try:
        return list(paged(lambda: client.table(TABLE).select("id,org_id,workflow_id,environment,trigger_type,event_id,status").in_("status", ["waiting", "starting"])))
    except Exception as exc:
        if _no_table(exc):  # This database never held any.
            return []
        raise


def queue() -> Any:
    import redis

    from app.config import get_settings

    return redis.from_url(get_settings().redis_url, decode_responses=True, socket_connect_timeout=5, socket_timeout=5)


ONLY_EVENTS = "events_waiting_to_start"
FOUND: dict[str, Callable[[Any], list[Any]]] = {
    "chats": conversations, "approvals": approvals, "runs": runs, "stopped_runs_to_retry": retryable_runs, "assignments": assignments, "schedules": schedules,
    "events_waiting_to_start": held_events, "goals_that_carry_on": follow_ups, "interrupted_answers": lambda _client: interrupted_answers()}


# ---- Ending it

def may_have_sent(waited: dict[str, Any]) -> bool:
    from app.services.spoken_write_approval import is_unfinished

    if str(waited.get("lifecycle") or "").strip().upper() in SENT_STAGES:
        return True
    return is_unfinished(waited) and (str(waited.get("status") or "").strip().lower() not in ONLY_WAITING or bool(waited.get("main_call_started_at"))
                                      or bool(waited.get("last_error")) and waited.get("error_code") not in NOT_STARTED)


def end_conversation(client: Any, row: dict[str, Any]) -> None:
    """Its notes from Staging go, as they do when the environment is changed, with whatever waited in them. What was said stays."""
    from copy import deepcopy

    from app.services.conversation_state_service import _KEPT_ACROSS_ENVIRONMENTS, DEFAULT_TASK_STATE

    state = row.get("task_state") or {}
    if elsewhere(state.get("environment_name")):
        notes = {**deepcopy(DEFAULT_TASK_STATE), **{k: state[k] for k in _KEPT_ACROSS_ENVIRONMENTS if k in state and k not in ON_HOLD}}
        if isinstance(state.get("pending_task"), dict) and not elsewhere(state["pending_task"].get("environment_name")):
            notes["pending_task"] = state["pending_task"]  # Production's own, still waiting.
    else:
        notes = dict(state)
        for key in ("pending_task", "offered_action"):
            if isinstance(state.get(key), dict) and elsewhere(state[key].get("environment_name")):
                notes[key] = None
    if isinstance(state.get("pending_on_hold_task"), dict) and not elsewhere(state["pending_on_hold_task"].get("environment_name")):
        notes.update({k: state[k] for k in ON_HOLD if k in state})
    else:
        notes = {k: v for k, v in notes.items() if k not in ON_HOLD}
    closing = [w for w in (state.get("pending_task"), state.get("pending_on_hold_task")) if isinstance(w, dict) and w and elsewhere(w.get("environment_name"))]
    begun = [w for w in closing if may_have_sent(w)]
    audit(client, row["org_id"], "conversation", row["id"], waited_as=[w.get("status") for w in closing], reason=MAYBE_SENT if begun else WHY)
    if begun:  # Said in the chat before its notes go: they were what kept it from being sent twice.
        what = str((begun[0].get("params") or {}).get("label") or begun[0].get("label") or "").strip()
        told = f"{what}: {MAYBE_SENT}" if what else MAYBE_SENT
        said = client.table("conversation_messages").select("id").eq("conversation_id", row["id"]).eq("content", told).limit(1).execute().data
        if not said:
            client.table("conversation_messages").insert({"conversation_id": row["id"], "role": "assistant", "content": told}).execute()
    client.table("conversations").update({"task_state": notes}).eq("id", row["id"]).eq("org_id", row["org_id"]).execute()


def end_approval(client: Any, row: dict[str, Any]) -> None:
    from app.services.approval_notices import no_longer_waiting

    now = datetime.now(timezone.utc).isoformat()
    audit(client, row["org_id"], "approval", row["id"], type=row.get("type"))
    (client.table("approvals").update({"status": "rejected", "reviewed_at": now, "context": {**(row.get("context") or {}), "rejection_reason": WHY}})
     .eq("id", row["id"]).eq("org_id", row["org_id"]).eq("status", "pending").execute())
    no_longer_waiting(client, org_id=row["org_id"], entity_id=row["id"])


def mid_change(client: Any, row: dict[str, Any]) -> bool:
    """A change may be on its way: it was sent and nobody recorded the answer, or the run says it was in the middle of one."""
    from app.services.stale_run_recovery import _committed_in_own_generation, _run_receipts

    saved = (row.get("parameters") or {}).get("_graph_execution")
    return (isinstance(saved, dict) and saved.get("pause_reason") == "executor_in_flight") or any(
        r.get("status") in ("in_progress", "uncertain") and _committed_in_own_generation(r) for r in _run_receipts(client, row["org_id"], row["id"]))


def end_run(client: Any, row: dict[str, Any]) -> None:
    """Waiting: cancelled. Queued and not begun: closed and not charged. Being worked on: failed, or for a person if it may have changed something."""
    from app.services import stale_run_recovery as recovery
    from app.services.agent_interrupt_service import request_interrupt

    org, run, was, now = row["org_id"], row["id"], row["status"], datetime.now(timezone.utc)
    steps = steps_of(client, run)
    working = [str(s["id"]) for s in steps if s["status"] == "running"]
    unknown = mid_change(client, row)
    if was in ("running", "verifying"):
        decision = recovery.decide(row, steps, now=now + timedelta(seconds=5), threshold=timedelta(0), verifying_threshold=timedelta(0))
        if decision is None:
            return
        if was == "running" and not decision.write_in_flight and (unknown or recovery._write_hidden_in_flight(client, row, steps, decision)):
            decision = recovery._as_write_in_flight(decision)
        if was == "running" and not decision.write_in_flight:
            decision = replace(decision, reason=WHY)
    elif unknown or working:  # Pausing shows at once, while the step it was on may still have been working.
        decision = recovery.RecoveryDecision(run_id=run, org_id=org, from_status=was, to_status="flagged_for_review", reason=MAYBE_SENT,
                                             interrupted_steps=working, write_in_flight=True)
    else:
        audit(client, org, "workflow_run", run, was=was)
        request_interrupt(client, org_id=org, target_type="workflow_run", target_id=run, signal="cancel", actor_id=None, source="api", metadata={"reason": WHY})
        client.table("workflow_runs").update({"error_message": WHY}).eq("id", run).eq("org_id", org).eq("status", "cancelled").execute()
        return
    if decision.write_in_flight:  # Left as unknown. Nothing here asks the app about it or carries on with it.
        decision = replace(decision, reason=MAYBE_SENT, not_settled="going_back_to_an_older_version")
    audit(client, org, "workflow_run", run, was=was, reason=decision.reason, may_have_changed_something=decision.write_in_flight)
    recovery._apply(client, decision, now)


def end_retryable_run(client: Any, row: dict[str, Any]) -> None:
    """It had stopped already. What it says about why stays; only its status changes, to one no step can be retried from."""
    unknown = row["status"] == "verification_inconclusive" or mid_change(client, row)
    audit(client, row["org_id"], "workflow_run", row["id"], was=row["status"], error=row.get("error_message"), reason=NO_RETRY, may_have_changed_something=unknown)
    (client.table("workflow_runs").update({"status": "flagged_for_review" if unknown else "cancelled"})
     .eq("id", row["id"]).eq("org_id", row["org_id"]).eq("status", row["status"]).execute())


def end_assignment(client: Any, row: dict[str, Any]) -> None:
    from app.operators.agent_jobs import cancel_job
    from app.services.approval_record_service import finalize_contract_approval

    org, job, result = row["org_id"], row["id"], row.get("result") or {}
    begun = row["status"] == "running" or bool(row.get("started_at") or row.get("attempts"))  # Pausing one shows at once too.
    reason = RESULT if row["status"] == "completed" else MAYBE_SENT if begun else WHY
    audit(client, org, "agent_job", job, was=row["status"], reason=reason, sent=result.get("push_status"))
    if row["status"] in LIVE_JOBS:
        if not cancel_job(client, org, job):
            return
        client.table("agent_jobs").update({"error": reason}).eq("id", job).eq("org_id", org).execute()
    else:  # What it answered stays readable. It can't be sent, on either build, until it is asked for again.
        closed = {**result, "approval_status": "rejected", "requires_approval": False, "needs_human_input": False, "rejection_reason": reason,
                  "before_rollback": {"approval_status": result.get("approval_status"), "push_status": result.get("push_status")}}
        client.table("agent_jobs").update({"result": closed}).eq("id", job).eq("org_id", org).eq("status", "completed").execute()
    if result.get("approval_status") != "approved":
        finalize_contract_approval(client, org_id=org, agent_job_id=job, status="rejected", reviewed_by=None)


def end_schedule(client: Any, row: dict[str, Any]) -> None:
    audit(client, row["org_id"], "workflow_schedule", row["id"], turning="off")
    client.table("workflow_schedules").update({"enabled": False}).eq("id", row["id"]).eq("org_id", row["org_id"]).execute()


def end_held_event(client: Any, row: dict[str, Any]) -> None:
    """Its run was never made, so nothing was sent or charged. If a start had got as far as its run, that run follows the rules for runs."""
    from app.services.event_triggered_runs import WEBHOOK_EVENT_RECEIPTS_TABLE
    from app.services.held_workflow_events import TABLE, _has_its_run

    began = _has_its_run(client, row)
    if not began:
        audit(client, row["org_id"], "workflow", row["workflow_id"], held_event=row["id"], event_id=row.get("event_id"), trigger_type=row.get("trigger_type"),
              environment=row.get("environment"), was=row["status"], reason=WHY_EVENT)
        if row.get("event_id"):  # Its receipt would have the next delivery answered as a repeat, and never started.
            (client.table(WEBHOOK_EVENT_RECEIPTS_TABLE).delete().eq("org_id", row["org_id"]).eq("provider", row["trigger_type"])
             .eq("event_id", f"{row['event_id']}:{row['workflow_id']}").execute())
    # Under its own id the closed entry would also have it answered as a repeat, once this build is back.
    (client.table(TABLE).update({**({} if began else {"id": str(uuid4())}), "status": "started" if began else "not_started", "reason": None if began else NOT_STARTED_EVENT,
                                 "parameters": None, "finished_at": datetime.now(timezone.utc).isoformat()})
     .eq("id", row["id"]).eq("org_id", row["org_id"]).eq("status", row["status"]).execute())


def end_answer(_client: Any, key: str) -> None:
    with queue() as line:
        line.delete(key)


ENDED: dict[str, Callable[[Any, Any], None]] = {
    "events_waiting_to_start": end_held_event, "chats": end_conversation, "approvals": end_approval, "runs": end_run, "stopped_runs_to_retry": end_retryable_run, "assignments": end_assignment, "schedules": end_schedule,
    "interrupted_answers": end_answer}


def look(client: Any) -> dict[str, int]:
    return {kind: len(find(client)) for kind, find in FOUND.items()}


def close(client: Any, *, passes: int = 3, again_after: float = 5.0) -> dict[str, Any]:
    """End it all, then look twice, some seconds apart. Anything found on a second look means a server is still running, or that it couldn't be ended."""
    before, problems = look(client), []
    for _ in range(passes):
        problems = []
        for kind, end in ENDED.items():
            for row in FOUND[kind](client):
                try:
                    end(client, row)
                except Exception as exc:  # noqa: BLE001 - the others are still ended, and this one is found again below
                    problems.append(f"{kind}: {type(exc).__name__}")
        if not any(look(client).values()):
            break
    left = look(client)
    if not any(left.values()):
        time.sleep(again_after)
        left = look(client)
    return {"found": before, "left": left, "problems": sorted(set(problems)), "clear": not any(left.values())}


def main() -> int:
    asked = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = asked.add_mutually_exclusive_group(required=True)
    what.add_argument("--check", action="store_true", help="count it and change nothing")
    what.add_argument("--servers-stopped", action="store_true", help="every server and worker of this build has stopped: end it and move the queue")
    asked.add_argument("--no-queue", action="store_true", help="this installation has no Redis, so there is no queue to look in or move")
    asked.add_argument("--events-only", action="store_true", help="the older server keeps Staging apart, but doesn't know of waiting events: count or close only those")
    chosen = asked.parse_args()
    if chosen.events_only:
        for kinds in (FOUND, ENDED):
            for kind in [k for k in kinds if k != ONLY_EVENTS]:
                del kinds[kind]

    from app.config import get_settings
    from app.workflows.repository import get_supabase_client

    if not (get_settings().redis_url or "").strip() and not (chosen.no_queue or chosen.events_only):
        print("NOT CLEAR: REDIS_URL isn't set here, so the queue can't be looked at. Do not start the older server.")
        return 1
    client = get_supabase_client(get_settings())
    if chosen.check:
        left = look(client)
        print("ROLLBACK " + json.dumps({"left": left, "clear": not any(left.values())}))
        return 0 if not any(left.values()) else 1
    result = close(client)
    if result["clear"] and not chosen.events_only and (get_settings().redis_url or "").strip():
        from app.workers.workflow_queue import return_waiting_runs_to_one_list

        result["queued_runs_moved"] = asyncio.run(return_waiting_runs_to_one_list())
    print("ROLLBACK " + json.dumps(result))
    print("Clear: the older server can start." if result["clear"] else "NOT CLEAR: do not start the older server.")
    return 0 if result["clear"] else 1


if __name__ == "__main__":
    sys.exit(main())
