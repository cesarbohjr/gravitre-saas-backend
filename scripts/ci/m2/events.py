"""journey.py events: events sent to a workflow, and what changes while they or a run wait.

Rows W1 to W4, W7, W8, W9 and K6 of the benchmark in docs/delivery/m1-gap-ledger.md. Signed events arrive over the product's own
webhook, the workflow is saved, restored and promoted over its own routes, and a person approves each change to the one
ticket. The first save marks the ticket pending (3) and the second marks it resolved (4), so the change that was sent says
which version ran. The agent and the plan are put straight into the disposable database.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Callable
from uuid import NAMESPACE_URL, uuid4, uuid5

import __main__ as j
import httpx
import psycopg

ENDED = ("completed", "failed", "cancelled", "partial_success", "verification_inconclusive", "flagged_for_review")
HELD = "SELECT id::text, event_id, status, reason, attempts, parameters IS NULL AS emptied FROM workflow_held_events WHERE workflow_id=%s ORDER BY position"
# Parts of events, notes, instructions and an app's own answer that were sent in the scenarios below.
PLANTED = ("the sender's own", "platinum", "WORDS-OF-THE-APP", "MARK-", "Do as I say", "Never discount", "Saffron pallets", "need two signatures", "Clover bales", "rules check",
           "on the ninth", "renew in March", "run for two weeks", "by the east door", "parcel was opened", "stay on overnight", "on the last day")
TICK = 15  # How often the product starts what waits, in seconds.


def put(query: str, *params) -> None:
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        db.execute(query, params)


def nodes(case: dict, status: int) -> list[dict]:
    return [{"id": "change", "type": "connector", "name": "Change the ticket", "config": {
        "action": j.WRITE, "connector_id": case["connector"], "params": {"ticket_id": 4242, "status": status}}}]


def save(case: dict, flow: str, steps: list[dict], edges: list[dict] | None = None) -> str:
    """Save in the builder, which publishes. Returns the version that is published now."""
    j.call("PUT", f"/api/workflows/{flow}/builder", case["requester"], org=case["org"], body={"nodes": steps, "edges": edges or []})
    return j.call("GET", f"/api/workflows/{flow}/active", case["requester"], org=case["org"]).json()["id"]


def workflow(case: dict, name: str) -> tuple[str, str]:
    """A workflow with its signed webhook switched on, and the secret it's signed with."""
    flow = j.call("POST", "/api/workflows", case["requester"], org=case["org"], body={"name": name, "description": "Synthetic"}).json()["id"]
    put("UPDATE workflow_defs SET status='active' WHERE id=%s", flow)
    return flow, j.call("PUT", f"/api/webhooks/triggers/{flow}/config", case["requester"], org=case["org"], body={"enabled": True}).json()["secret"]


def send(flow: str, secret: str, event: str, body: dict | None = None) -> dict:
    raw, now = json.dumps(body or {"event": event}).encode(), str(int(time.time()))
    signed = hmac.new(secret.encode(), now.encode() + b"." + raw, hashlib.sha256).hexdigest()
    answer = j.http.post(f"{j.API}/api/webhooks/triggers/{flow}", content=raw, headers={
        "Content-Type": "application/json", "X-Gravitre-Signature": signed, "X-Gravitre-Timestamp": now, "X-Gravitre-Event-Id": event})
    return {"code": answer.status_code, **answer.json()}


def runs(flow: str) -> list[dict]:
    return j.rows("SELECT id::text, status, workflow_version_id::text AS version, trigger_type, triggered_by::text AS by, parameters FROM workflow_runs WHERE workflow_id=%s AND run_type='execute' ORDER BY created_at", flow)


def waiting_run(flow: str, seconds: float = 4 * TICK) -> dict:
    return j.until("the next event's run to wait for approval", seconds, lambda: next((r for r in runs(flow) if r["status"] == "pending_approval"), None))


def approve(case: dict, run: str) -> str:
    """Approve it to start, and again at each approval step of its own, until it ends."""
    def moved() -> str | None:
        status = j.rows("SELECT status FROM workflow_runs WHERE id=%s", run)[0]["status"]
        if status in ("pending_approval", "awaiting_approval"):
            path = f"/api/approvals/{run}/approve" if status == "pending_approval" else f"/api/workflows/runs/{run}/resume"
            j.call("POST", path, case["reviewer"], org=case["org"], body={} if status == "pending_approval" else {"decision": "approved"})
        return status if status in ENDED else None
    return j.until("the run to end", 120, moved, 1)


def sent(case: dict) -> list[int]:
    return [w["body"].get("status") for w in j.writes_of(case)]


def events(stack) -> None:
    case = j.saved_goal()
    who, org = case["requester"], case["org"]
    put("UPDATE org_billing SET plan_code='control' WHERE org_id=%s", org)  # Versions and webhooks come with this plan. No payment is involved.
    stack.kill()
    stack.start()
    result = j.EVIDENCE["events"] = {}
    j.reset_ticket()

    custom_fields(case, result)  # While the reviewer may still approve.
    salesforce_fields(case, result)
    each_item(case, result)

    # W3, W4: one run at a time. The others are kept, in order, and a repeat starts nothing.
    flow, secret = workflow(case, "Ticket events")
    first = save(case, flow, nodes(case, 3))
    bad = j.http.post(f"{j.API}/api/webhooks/triggers/{flow}", json={}, headers={"X-Gravitre-Event-Id": "forged", "X-Gravitre-Signature": "sha256=00", "X-Gravitre-Timestamp": str(int(time.time()))})
    answers = result["answers"] = {"e1": send(flow, secret, "e1"), "e1 again": send(flow, secret, "e1"),
                                   **{e: send(flow, secret, e) for e in ("e2", "e3", "e4")}, "e2 again": send(flow, secret, "e2")}
    j.check("a_wrongly_signed_event_is_refused", bad.status_code == 401, bad.text)
    j.check("one_run_waits_for_approval_and_the_rest_are_saved", [a["status"] for a in answers.values()] == ["pending_approval", "duplicate", "waiting", "waiting", "waiting", "duplicate"]
            and all(a["code"] == 200 for a in answers.values()) and len(runs(flow)) == 1 and not sent(case), answers)
    j.check("saved_is_not_called_started", all("saved and starts when its turn comes" in answers[e]["message"] and not answers[e]["run_id"] for e in ("e2", "e3", "e4")), answers)
    counted = j.call("GET", f"/api/workflows/{flow}/held-events", who, org=org).json()
    j.check("the_page_can_say_how_many_wait", counted == {"waiting": 3, "not_started": 0}, counted)

    # W2, W1: a second save while the first version waits. The run under way keeps its own steps.
    second = save(case, flow, nodes(case, 4))
    time.sleep(TICK + 5)
    j.check("nothing_starts_while_one_waits", len(runs(flow)) == 1 and [h["status"] for h in j.rows(HELD, flow)] == ["waiting"] * 3, [runs(flow), j.rows(HELD, flow)])
    one = runs(flow)[0]
    ended = approve(case, one["id"])
    j.check("the_waiting_run_finishes_with_the_version_it_began_with", ended == "completed" and one["version"] == first and sent(case) == [3], [ended, one, first, sent(case)])
    two = waiting_run(flow)
    j.check("the_next_event_starts_by_itself_on_what_is_published_now", two["version"] == second != first and two["parameters"].get("event") == "e2" and two["by"] == who["id"], [two, second])

    # W1: going back to the first version while the second waits changes what comes next, not what waits, and undoes nothing.
    stranger = j.call("POST", f"/api/workflows/{flow}/versions/{first}/activate", j.person("stranger"), org=org, body={}, ok=None)
    peek = j.call("GET", f"/api/workflows/{flow}/versions/{first}/changes", j.person("stranger"), org=org, ok=None)
    back = j.call("POST", f"/api/workflows/{flow}/versions/{first}/activate", who, org=org, body={}).json()
    made = sent(case)
    ended = approve(case, two["id"])
    j.check("restoring_a_version_neither_changes_the_waiting_run_nor_undoes_a_change", stranger.status_code == peek.status_code == 403 and back["active_version_id"] == first and made == [3]
            and ended == "completed" and sent(case) == [3, 4], [stranger.status_code, back, made, ended, sent(case)])

    # W4: the server stops with events waiting, and another one starts.
    stack.kill()
    stack.start()
    three = waiting_run(flow, 6 * TICK)
    j.check("after_a_restart_the_next_event_starts_once_on_the_restored_version", three["version"] == first and three["parameters"].get("event") == "e3"
            and len(runs(flow)) == 3 and len({r["id"] for r in runs(flow)}) == 3, [three, runs(flow)])

    # W3: a version that's saved and not published. W1: the restored version is what the next events carry out.
    draft = j.call("POST", f"/api/workflows/{flow}/versions", who, org=org).json()["id"]
    listed = {v["id"]: v["active"] for v in j.call("GET", f"/api/workflows/{flow}/versions", who, org=org).json()["versions"]}
    differs = j.call("GET", f"/api/workflows/{flow}/versions/{draft}/changes", who, org=org).json()
    for event in ("e5", "e6"):
        send(flow, secret, event)
    ended = approve(case, three["id"])
    j.check("the_restored_version_is_what_the_next_event_carries_out", ended == "completed" and sent(case) == [3, 4, 3], [ended, sent(case)])
    four = waiting_run(flow)
    j.call("POST", f"/api/approvals/{four['id']}/reject", case["reviewer"], org=org, body={"comment": "Not needed"})
    five = waiting_run(flow)
    ended = approve(case, five["id"])
    j.check("an_event_after_a_save_that_was_not_published_runs_what_is_published", listed == {first: True, second: False, draft: False}
            and [s["to"] for row in differs["changed"] for s in row["settings"]] == ["4"] and five["parameters"].get("event") == "e5" and five["version"] == first
            and ended == "completed" and sent(case) == [3, 4, 3, 3], [listed, differs, five, ended, sent(case)])

    # W4: what may not start any more doesn't, and says why. Its content goes.
    six = waiting_run(flow)
    send(flow, secret, "e7")
    j.call("PATCH", f"/api/workflows/{flow}", who, org=org, body={"status": "archived"})
    j.call("POST", f"/api/approvals/{six['id']}/reject", case["reviewer"], org=org, body={"reason": "Not needed"})
    closed = j.until("the last event to be closed", 4 * TICK, lambda: [h for h in j.rows(HELD, flow) if h["status"] == "not_started"])
    noted = j.rows("SELECT details FROM audit_logs WHERE org_id=%s AND action='workflow.event.not_started' AND resource_id=%s", org, flow)
    j.check("an_event_of_a_workflow_switched_off_is_closed_with_its_reason", [(h["event_id"], h["reason"], h["emptied"]) for h in closed] == [("e7", "workflow_not_active", True)]
            and [n["details"]["reason"] for n in noted] == ["workflow_not_active"] and len(runs(flow)) == 6 and sent(case) == [3, 4, 3, 3], [j.rows(HELD, flow), noted, runs(flow)])
    result["order"] = [r["parameters"].get("event") for r in runs(flow)]
    j.check("events_ran_in_the_order_they_came", result["order"] == ["e1", "e2", "e3", "e4", "e5", "e6"], result["order"])

    never_began(case, result, stack)

    # W4: an admin drops what waits. Someone who may only look can't, nor restore or promote a version.
    flow, secret = workflow(case, "Dropped events")
    kept = save(case, flow, nodes(case, 3))
    for event in ("d1", "d2", "d3"):
        send(flow, secret, event)
    viewer = case["reviewer"]
    j.make_viewer(case, who, viewer)
    tries = {name: j.call(method, f"/api/workflows/{flow}/{path}", viewer, org=org, body=body, ok=None).status_code for name, method, path, body in (
        ("drop", "DELETE", "held-events", None), ("restore", "POST", f"versions/{kept}/activate", {}), ("promote", "POST", f"versions/{kept}/promote", {"to_environment": "staging"}),
        ("save", "PUT", "builder", {"nodes": nodes(case, 4), "edges": []}))}
    tries["read_fields"] = j.call("GET", "/api/connectors/catalog/fields/hubspot.deals.update", viewer, org=org, ok=None).status_code
    j.check("a_viewer_cannot_drop_restore_promote_or_save", set(tries.values()) == {403} and len([h for h in j.rows(HELD, flow) if h["status"] == "waiting"]) == 2, tries)
    dropped = j.call("DELETE", f"/api/workflows/{flow}/held-events", who, org=org).json()
    late = send(flow, secret, "d2")
    j.check("an_admin_drops_them_and_a_late_repeat_starts_nothing", dropped == {"discarded": 2} and late["status"] == "duplicate" and len(runs(flow)) == 1, [dropped, late])

    # W8, W3: promoting makes a version in Staging. It isn't what Staging runs until someone publishes it there.
    put("INSERT INTO environments (org_id, name, is_active) VALUES (%s, 'staging', true)", org)
    moved = j.call("POST", f"/api/workflows/{flow}/versions/{kept}/promote", who, org=org, body={"to_environment": "staging"}).json()
    at = {"x-environment": "staging"}
    before = j.call("GET", f"/api/workflows/{flow}/active", who, org=org, headers=at, ok=None).status_code
    j.call("POST", f"/api/workflows/{flow}/versions/{moved['target_version_id']}/activate", who, org=org, body={}, headers=at)
    there = j.call("GET", f"/api/workflows/{flow}/active", who, org=org, headers=at).json()["id"]
    here = j.call("GET", f"/api/workflows/{flow}/active", who, org=org).json()["id"]
    j.check("a_promoted_version_waits_to_be_published_and_production_keeps_its_own", before == 404 and there == moved["target_version_id"] and here == kept, [moved, before, there, here])

    # W8: a change made in Staging goes to Production, which shows what would change and keeps its own until someone publishes it.
    j.call("PUT", f"/api/workflows/{flow}/builder", who, org=org, body={"nodes": nodes(case, 4), "edges": []}, headers=at)
    tested = j.call("GET", f"/api/workflows/{flow}/active", who, org=org, headers=at).json()
    shown = j.call("GET", f"/api/workflows/{flow}/versions/{tested['id']}/changes?against=production", who, org=org, headers=at).json()
    target = j.call("POST", f"/api/workflows/{flow}/versions/{tested['id']}/promote", who, org=org, body={"to_environment": "production"}, headers=at).json()["target_version_id"]
    until_then = j.call("GET", f"/api/workflows/{flow}/active", who, org=org).json()["id"]
    j.call("POST", f"/api/workflows/{flow}/versions/{target}/activate", who, org=org, body={})
    live = j.call("GET", f"/api/workflows/{flow}/active", who, org=org).json()
    result["promoted"] = {"shown": shown, "until_then": until_then, "target": target}
    j.check("a_change_tested_in_staging_says_what_it_changes_and_reaches_production_when_published",
            [(row["step"], [(s["setting"], s["from"], s["to"]) for s in row["settings"]]) for row in shown["changed"]] == [("Change the ticket", [("params.status", "3", "4")])]
            and not shown["added"] + shown["removed"] and not shown["order_changed"] and until_then == kept and live["id"] == target and live["definition"] == tested["definition"],
            result["promoted"])

    # W9: each step above left a record of who did what.
    wanted = {"workflow.builder.saved", "workflow.version.created", "workflow.version.activated", "workflow.version.promoted", "workflow.webhook_config.updated", "workflow.events.discarded", "workflow.event.not_started"}
    log = result["audit"] = j.rows("SELECT action, actor_id::text AS who, count(*) AS n FROM audit_logs WHERE org_id=%s AND action LIKE 'workflow.%%' GROUP BY 1, 2", org)
    said = j.rows("SELECT action, details AS said FROM audit_logs WHERE org_id=%s AND action IN ('workflow.builder.saved', 'workflow.updated')", org)
    made = {str(v["id"]) for v in j.rows("SELECT id FROM workflow_versions WHERE org_id=%s", org)}
    say = lambda action: [x["said"] for x in said if x["action"] == action]  # noqa: E731
    j.check("a_save_names_the_version_it_published_and_switching_off_is_recorded", len(say("workflow.builder.saved")) > 1
            and {x["version_id"] for x in say("workflow.builder.saved")} <= made and [x["status"] for x in say("workflow.updated")] == ["archived"] * 2, said)
    j.check("every_step_left_a_record_with_its_person", wanted <= {x["action"] for x in log} and {x["who"] for x in log if x["action"] in wanted} == {who["id"]}, log)
    agent_kept(case, result)
    asked_first(case, result)
    approval_rules(case, result)
    shared_rules(case, result)
    indexed(case, result, stack.env)
    removed(case, result, stack.env)
    refreshed(case, result, stack.env)
    cited(case, result, stack.env)
    manual(case, result, stack.env)
    limited_there(case, result, stack.env)
    departments(case, result, stack.env)
    briefing(case, result)
    moved_budget(result, stack.env)
    followed_up_renewal(result, stack)
    brought_forward(result, stack.env)
    renewals(result)
    who_did_what(case, result)


def who_did_what(case: dict, result: dict) -> None:
    """W9: everything above, as the audit log has it. A person's own act is told from what Gravitre did for them, and no record repeats what was in an event or an app."""
    org, people = case["org"], {case["requester"]["id"], case["reviewer"]["id"]}
    log = j.rows("SELECT action, actor_id::text AS who, details FROM audit_logs WHERE org_id=%s ORDER BY created_at", org)
    by = lambda action: [(x["details"] or {}).get("done_by") for x in log if x["action"] == action]  # noqa: E731
    acts = ("workflow.builder.saved", "workflow.version.activated", "workflow.version.promoted", "workflow.events.discarded", "workflow.execute.approval_recorded",
            "workflow.execute.rejected", "settings.approval_rules_updated", "agent.updated")
    its_own = ("tool.invoke.requested", "tool.invoke.completed", "workflow.execute.step_completed", "workflow.execute.completed", "workflow.event.not_started", "workflow.run.started_again")
    told = result["who_did_what"] = {action: sorted({str(b) for b in by(action)}) for action in acts + its_own}
    website = {"agent.updated"}  # Two of these are saved straight from the website, where the database writes the record.
    j.check("the_log_tells_a_persons_act_from_gravitres", all(told[a] == ["person"] or (a in website and "gravitre" not in told[a] and told[a]) for a in acts) and all(told[a] == ["gravitre"] for a in its_own), told)
    decided = [(x["who"], x["details"]) for x in log if x["action"] == "workflow.execute.approval_recorded" and "step_id" in x["details"]]
    no, = [x for x in log if x["action"] == "workflow.execute.rejected" and "reason" in x["details"]]
    j.check("an_approval_inside_a_run_names_who_gave_it_its_step_and_version", len(decided) > 5 and all(w in people and d["approval_status"] == "approved" and d["step_id"] and d["version_id"] for w, d in decided), decided[:3])
    j.check("a_rejection_keeps_its_person_reason_and_version", no["who"] in people and no["details"]["reason"] == "Not needed" and no["details"]["version_id"], no)
    wrote = [x["action"] for x in log if any(text in str(x["details"]) for text in PLANTED)]
    result["planted"] = wrote
    j.check("no_record_here_repeats_an_events_or_an_apps_content", not wrote, [x for x in log if x["action"] in wrote][:3])


def never_began(case: dict, result: dict, stack) -> None:
    """W4, W6: the server stops after a run is created, or approved, and before its first step. The same run goes on, once, and then the next event.

    The ten minutes the product waits first are skipped by moving the time the run was set running. Every setting is the default.
    An event's run waits for approval unless the workspace says otherwise, so for the second workflow a rule that says so is put in the database.
    """
    who, org = case["requester"], case["org"]
    change, read = workflow(case, "Stopped after approval"), workflow(case, "Stopped after it was created")
    save(case, change[0], nodes(case, 3))
    save(case, read[0], [{"id": "look", "type": "connector", "name": "Read the ticket", "config": {
        "action": "freshservice.tickets.get", "connector_id": case["connector"], "params": {"ticket_id": 4242}}}])
    put("INSERT INTO approval_policies (org_id, workflow_id, run_types, required_approvals, approver_roles) VALUES (%s, %s, '{execute}', 0, '{admin}')", org, read[0])
    both = [change[0], read[0]]
    look = lambda run: {  # noqa: E731
        "run": j.rows("SELECT status, error_message FROM workflow_runs WHERE id=%s", run)[0], "charges": j.rows("SELECT quantity, source FROM usage_tracking WHERE source_id=%s ORDER BY created_at", run),
        "steps": [s["status"] for s in j.rows("SELECT status FROM workflow_steps WHERE run_id=%s", run)],
        "approvals": len(j.rows("SELECT 1 FROM run_approvals WHERE run_id=%s", run)),
        "again": len(j.rows("SELECT 1 FROM audit_logs WHERE resource_id=%s AND action='workflow.run.started_again'", run))}
    later = lambda run: put("UPDATE workflow_runs SET running_since = running_since - interval '11 minutes' WHERE id=%s", run)  # noqa: E731
    ended = lambda run, seconds=8 * TICK: j.until("the run that never began to end", seconds, lambda: next((r["status"] for r in runs(change[0]) + runs(read[0]) if r["id"] == run and r["status"] in ENDED), None))  # noqa: E731

    def stopped_at_first_step(act) -> None:
        """``act`` gets a run going, and the server is stopped while its first step is being saved, which then never happens."""
        with psycopg.connect(j.CONFIG["DB_URL"], autocommit=True) as db, ThreadPoolExecutor(1) as pool:
            db.execute("SELECT pg_advisory_lock(775)")
            db.execute("""CREATE OR REPLACE FUNCTION public.m3_hold_first_step() RETURNS trigger LANGUAGE plpgsql AS $f$ BEGIN
                IF EXISTS (SELECT 1 FROM public.workflow_runs WHERE id = NEW.run_id AND workflow_id::text = ANY (string_to_array(TG_ARGV[0], ',')))
                THEN PERFORM pg_advisory_xact_lock_shared(775); END IF; RETURN NEW; END $f$""")
            db.execute(f"""CREATE TRIGGER m3_hold_775 BEFORE INSERT OR UPDATE ON public.workflow_steps FOR EACH ROW EXECUTE FUNCTION public.m3_hold_first_step('{",".join(both)}')""")
            asked = pool.submit(act)
            held = "SELECT a.pid FROM pg_locks l JOIN pg_stat_activity a USING (pid) WHERE l.locktype='advisory' AND l.objid=775 AND NOT l.granted"
            j.until("the first step to be held", 60, lambda: j.rows(held), 0.5)
            stack.kill()
            for row in j.rows(held):
                db.execute("SELECT pg_terminate_backend(%s)", (row["pid"],))
            asked.exception()  # The sender, or the approver, never got an answer.
            db.execute("DROP TRIGGER m3_hold_775 ON public.workflow_steps")
            db.execute("SELECT pg_advisory_unlock(775)")
        stack.start()

    # Approved, and stopped before its change was sent.
    made = sent(case)
    send(*change, "s1")
    send(*change, "s2")
    first = waiting_run(change[0])["id"]
    before = look(first)
    stopped_at_first_step(lambda: j.call("POST", f"/api/approvals/{first}/approve", case["reviewer"], org=org, body={}))
    left = look(first)
    time.sleep(5 * TICK)
    early = look(first)
    later(first)
    done, after = ended(first), look(first)
    second = waiting_run(change[0])
    seen = result["stopped_after_approval"] = {"before": before, "left": left, "early": early, "after": after, "sent": sent(case)[len(made):], "next": second, "runs": [r["id"] for r in runs(change[0])]}
    j.check("a_run_stopped_between_approval_and_its_first_step_is_left_open_with_nothing_done", left["run"]["status"] == "running" and set(left["steps"]) == {"pending"} and early == left, seen)
    j.check("the_same_run_then_goes_on_once_with_no_second_change_charge_or_approval", done == "completed" and seen["sent"] == [3] and after["again"] == 1 and after["steps"] == ["completed"]
            and after["charges"] == before["charges"] and len(before["charges"]) == 1 and after["approvals"] == 1, seen)
    j.check("and_the_event_behind_it_gets_its_own_run", second["parameters"].get("event") == "s2" and len(seen["runs"]) == 2, seen)

    # Nothing to approve: stopped right after it was created. The sender had no answer and sends the event again.
    stopped_at_first_step(lambda: send(*read, "r1"))
    again, behind = send(*read, "r1"), send(*read, "r2")
    lone = runs(read[0])
    later(lone[0]["id"])
    done = ended(lone[0]["id"])
    both_done = j.until("the event behind it to be done", 6 * TICK, lambda: r if len(r := runs(read[0])) == 2 and r[1]["status"] in ENDED else None)
    seen = result["stopped_after_creation"] = {"again": again, "behind": behind, "first": look(lone[0]["id"]), "runs": both_done}
    j.check("a_run_stopped_right_after_it_was_created_goes_on_and_then_the_next", len(lone) == 1 and again["status"] == "duplicate" and behind["status"] == "waiting" and done == "completed"
            and [(r["parameters"].get("event"), r["status"]) for r in both_done] == [("r1", "completed"), ("r2", "completed")] and seen["first"]["again"] == 1, seen)

    # Switched off before it could go on: it is closed, says so, and its charge is taken back.
    stopped_at_first_step(lambda: j.call("POST", f"/api/approvals/{second['id']}/approve", case["reviewer"], org=org, body={}))
    j.call("PATCH", f"/api/workflows/{change[0]}", who, org=org, body={"status": "archived"})
    later(second["id"])
    done = ended(second["id"])
    seen = result["stopped_and_switched_off"] = {**look(second["id"]), "sent": sent(case)[len(made):]}
    j.check("one_whose_workflow_was_switched_off_since_is_closed_with_its_charge_taken_back", done == "failed" and "switched off" in seen["run"]["error_message"] and seen["sent"] == [3]
            and sum(c["quantity"] for c in seen["charges"]) == 0 and len(seen["charges"]) == 2 and seen["again"] == 0, seen)


def role_of(case: dict, who: dict, role: str | None = None) -> str:
    """Someone's role here, changed first when asked, by an owner over the product's own route."""
    member, = [m for m in j.call("GET", "/api/org/members", case["requester"], org=case["org"]).json()["members"] if m["user_id"] == who["id"]]
    if role and member["role"] != role:
        j.call("PATCH", f"/api/org/members/{member['id']}", case["requester"], org=case["org"], body={"role": role})
    return member["role"]


def approval_rules(case: dict, result: dict) -> None:
    """W2: a run that waits needs what its first rules asked for and what today's ask for."""
    who, other, org = case["requester"], case["reviewer"], case["org"]
    was, seen = role_of(case, other), result.setdefault("approval_rules", {})
    role_of(case, other, "member")

    def rule(flow: str, roles: list[str], count: int = 1) -> None:
        put("DELETE FROM approval_policies WHERE org_id=%s AND workflow_id=%s", org, flow)
        put("INSERT INTO approval_policies (org_id, workflow_id, required_approvals, approver_roles, run_types) VALUES (%s, %s, %s, %s, '{execute}')", org, flow, count, roles)

    def say_yes(person: dict, run: str) -> int:
        return j.call("POST", f"/api/approvals/{run}/approve", person, org=org, body={}, ok=None).status_code

    def status(run: str) -> str:
        return j.rows("SELECT status FROM workflow_runs WHERE id=%s", run)[0]["status"]

    def started(name: str, roles: list[str], steps: list[dict], edges: list[dict] | None = None) -> tuple[str, str]:
        flow, secret = workflow(case, name)
        save(case, flow, steps, edges)
        rule(flow, roles)
        send(flow, secret, "r1")
        return flow, waiting_run(flow)["id"]

    before = sent(case)
    flow, run = started("Rules loosened", ["admin"], nodes(case, 3))
    rule(flow, ["admin", "member"])
    refused = say_yes(other, run)
    put("DELETE FROM approval_policies WHERE org_id=%s AND workflow_id=%s", org, flow)
    still = say_yes(other, run), status(run), sent(case) == before
    ended = approve({**case, "reviewer": who}, run)
    seen["loosened"] = [refused, still, ended, sent(case)]
    j.check("a_rule_loosened_or_removed_while_a_run_waits_still_holds_for_it", refused == 403 and still == (403, "pending_approval", True) and ended == "completed" and sent(case) == [*before, 3], seen["loosened"])

    before = sent(case)
    flow, run = started("Rules tightened", ["admin", "member"], nodes(case, 4))
    rule(flow, ["admin"], 2)
    refused = say_yes(other, run)
    first = say_yes(who, run), status(run)
    role_of(case, other, "admin")
    last = say_yes(other, run)
    ended = approve({**case, "reviewer": who}, run)
    role_of(case, other, "member")
    seen["tightened"] = [refused, first, last, ended, sent(case)]
    j.check("a_rule_tightened_while_a_run_waits_applies_to_it", refused == 403 and first == (200, "pending_approval") and last == 200 and ended == "completed" and sent(case) == [*before, 4], seen["tightened"])

    # The same for a rule of the whole workspace, set on its own page: a step with money, deleting or many records needs two people.
    for name, first_on in (("added", False), ("removed", True)):
        workspace = lambda on: j.call("PATCH", "/api/settings/approval-rules", who, org=org, body={"twoApprovalsHighRisk": on})  # noqa: E731
        before = sent(case)
        workspace(first_on)
        flow, run = started(f"Workspace rule {name}", ["admin", "member"], [{**nodes(case, 3)[0], "name": "Mark the refund ticket pending"}])
        workspace(not first_on)
        one = say_yes(who, run), status(run), sent(case) == before
        two = say_yes(other, run)
        ended = approve({**case, "reviewer": who}, run)
        workspace(False)
        seen[f"workspace_{name}"] = [one, two, ended, sent(case)]
        j.check(f"a_workspace_rule_{name}_while_a_run_waits_still_takes_two_people", one == (200, "pending_approval", True) and two == 200 and ended == "completed"
                and sent(case) == [*before, 3], seen[f"workspace_{name}"])

    # Approved to start, then stopped at a step of its own. What was approved no longer meets the rules, so nothing is sent.
    before = sent(case)
    gate = {"id": "gate", "type": "approval", "name": "Approve", "config": {}}
    flow, run = started("Rules tightened after approval", ["admin"], [gate, *nodes(case, 3)], [{"fromNodeId": "gate", "toNodeId": "change"}])
    say_yes(who, run)
    j.until("the run to stop at its own step", 60, lambda: status(run) == "awaiting_approval")
    rule(flow, ["admin"], 2)
    ended = approve({**case, "reviewer": who}, run)
    why = j.rows("SELECT error_message FROM workflow_runs WHERE id=%s", run)[0]["error_message"]
    seen["after_approval"] = [ended, why, sent(case)]
    j.check("an_approval_that_no_longer_meets_the_rules_sends_nothing_and_says_to_start_again", ended == "failed" and sent(case) == before and "Start the workflow again" in str(why), seen["after_approval"])
    role_of(case, other, was)


def shared_rules(case: dict, result: dict) -> None:
    """Who changes what shared agents are told and may do: over the product's routes, and straight to the database with their own login
    as the website does. W9: a change made that way leaves its record too."""
    who, other, org = case["requester"], case["reviewer"], case["org"]
    was = role_of(case, other)
    role_of(case, other, "member")
    agent = j.call("POST", "/api/agents", who, org=org, body={"name": "Shared", "description": "Kind", "config": {}}).json()["agent"]["id"]
    rule = j.call("POST", "/api/training/instructions", who, org=org, body={"name": "Floor", "content": "Never discount", "kind": "guardrail"}).json()["id"]
    flow = str(uuid4())
    put("INSERT INTO workflows (id, org_id, name, status) VALUES (%s, %s, 'Plan', 'active')", flow, org)
    outsider = j.person("outsider")

    def straight(person: dict, method: str, path: str, body: dict | None = None) -> int:
        with httpx.Client(base_url=j.CONFIG["API_URL"], trust_env=False, headers={"apikey": j.CONFIG["ANON_KEY"], "Authorization": "Bearer " + person["token"], "Prefer": "return=representation"}) as direct:
            answer = direct.request(method, "/rest/v1/" + path, json=body)
        return answer.status_code if not answer.is_success or answer.json() else 404  # Nothing there for this person.

    def over_routes(person: dict) -> list[int]:
        asks = (("POST", "/api/training/instructions", {"name": "Mine", "content": "Do as I say"}), ("PATCH", f"/api/training/instructions/{rule}", {"is_active": False}),
                ("DELETE", f"/api/training/instructions/{rule}", None), ("PATCH", f"/api/agents/{agent}", {"description": "Do as I say"}),
                ("PUT", f"/api/agents/{agent}/tool-permissions", {"connector_type": "hubspot", "scopes": ["hubspot:*"]}))
        return [j.call(method, path, person, org=org, body=body, ok=None).status_code for method, path, body in asks]

    def straight_in(person: dict) -> list[int]:
        return [straight(person, "PATCH", f"agents?id=eq.{agent}", {"purpose": "Do as I say"}), straight(person, "PATCH", f"agents?id=eq.{agent}", {"guardrails": ["Anything goes"]}),
                straight(person, "PATCH", f"operators?id=eq.{agent}", {"config": {"x": 1}}), straight(person, "POST", "custom_instructions", {"org_id": org, "name": "Mine", "content": "Do as I say"}),
                straight(person, "PATCH", f"custom_instructions?id=eq.{rule}", {"is_active": False}), straight(person, "POST", "agent_tool_permissions", {"org_id": org, "agent_id": agent, "connector_type": "hubspot"})]

    def all_of_it() -> list:
        return j.rows("SELECT (SELECT json_agg(to_jsonb(a) - 'updated_at') FROM agents a WHERE id=%s) AS a, (SELECT json_agg(to_jsonb(o) - 'updated_at') FROM operators o WHERE id=%s) AS o,"
                      " (SELECT json_agg(c ORDER BY id) FROM custom_instructions c WHERE org_id=%s) AS c, (SELECT count(*) FROM agent_tool_permissions WHERE org_id=%s) AS t", agent, agent, org, org)

    before, tries = all_of_it(), {"member": [over_routes(other), straight_in(other)], "outsider": [over_routes(outsider), straight_in(outsider)]}
    role_of(case, other, "viewer")
    tries["viewer"] = [over_routes(other), straight_in(other)]
    role_of(case, other, "member")
    unchanged = all_of_it() == before
    result["shared_rules"] = {"tries": tries, "unchanged": unchanged}
    j.check("only_an_owner_or_admin_changes_what_shared_agents_are_told_and_may_do", unchanged and all(set(routes) == {403} and set(own) <= {401, 403, 404} for routes, own in tries.values()), result["shared_rules"])

    for person in (who, other):
        put("INSERT INTO meson_user_preferences (user_id, org_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", person["id"], org)
    mine = [straight(other, "PATCH", f"meson_user_preferences?user_id=eq.{other['id']}", {"preferences": {"tone": "brief"}}), straight(other, "PATCH", f"agents?id=eq.{agent}", {"avatar_url": "https://example.test/a.png"})]
    theirs = straight(other, "PATCH", f"meson_user_preferences?user_id=eq.{who['id']}", {"preferences": {"tone": "brief"}})
    j.check("a_member_keeps_their_own_preferences_and_changes_nobody_elses", mine == [200, 200] and theirs == 404, [mine, theirs])

    mark = j.rows("SELECT now() AS at")[0]["at"]
    made = [straight(who, "PATCH", f"agents?id=eq.{agent}", {"purpose": "MARK-TEXT", "guardrails": ["Ask first"]}), straight(who, "PATCH", f"workflows?id=eq.{flow}", {"name": "Plan B"}),
            straight(who, "DELETE", f"workflows?id=eq.{flow}")]
    noted = j.rows("SELECT action, actor_id::text AS who, resource_id::text AS what, details FROM audit_logs WHERE org_id=%s AND created_at >= %s AND details->>'from' = 'website' ORDER BY created_at", org, mark)
    result["shared_rules"]["recorded"] = [made, noted]
    j.check("an_edit_the_website_saves_itself_is_recorded_with_its_person_and_not_its_text", made == [200, 200, 200] and [(n["action"], n["who"], n["what"]) for n in noted]
            == [("agent.updated", who["id"], agent), ("workflow.updated", who["id"], flow), ("workflow.deleted", who["id"], flow)] and noted[0]["details"]["fields"] == ["guardrails", "purpose"] and "MARK-TEXT" not in str(noted), result["shared_rules"]["recorded"])
    j.call("DELETE", f"/api/training/instructions/{rule}", who, org=org)
    role_of(case, other, was)


def agent_kept(case: dict, result: dict) -> None:
    """W2: an agent's step that waits keeps the agent's instructions and tools. What is added to either meanwhile isn't used."""
    who, org = case["requester"], case["org"]
    agent = j.call("POST", "/api/agents", who, org=org, body={"name": "Assistant", "description": "MARK-BEFORE", "config": {"permitted_tools": ["freshservice_tickets_get"]}}).json()["agent"]["id"]
    j.call("POST", f"/api/agents/{agent}/start", who, org=org, body={})
    flow, secret = workflow(case, "Agent events")
    gate = {"id": "gate", "type": "approval", "name": "Approve", "config": {}}
    step = {"id": "agent", "type": "agent", "name": "Agent", "config": {"agent_id": agent, "task": "Write one sentence thanking the team for updating the status of Freshservice tickets"}}
    save(case, flow, [gate, step], [{"fromNodeId": "gate", "toNodeId": "agent"}])

    def asked(run: str) -> list[list[str]]:
        began = time.time()
        ended = approve({**case, "reviewer": who}, run)
        return [ended, [[*m["marks"], *m["ticket_tools"]] for m in j.http.get(f"{j.STUB}/_m2/state").json()["model"] if m["at"] >= began and m.get("marks")]]

    answer = send(flow, secret, "a1")
    j.call("PATCH", f"/api/agents/{agent}", who, org=org, body={"description": "MARK-AFTER", "config": {"permitted_tools": ["freshservice_tickets_get", "freshservice_tickets_update_status"]}})
    j.call("POST", "/api/training/instructions", who, org=org, body={"name": "Later", "content": "MARK-ADDED", "agent_id": agent})
    waited = asked(waiting_run(flow)["id"])
    send(flow, secret, "a2")
    fresh = asked(waiting_run(flow)["id"])
    result["agent"] = {"first": answer, "waited": waited, "fresh": fresh}
    flat = lambda seen: {m for marks in seen[1] for m in marks}  # noqa: E731
    j.check("an_agents_waiting_step_uses_what_the_agent_was_when_it_started", waited[0] == "completed" and flat(waited) == {"MARK-BEFORE", "freshservice_tickets_get"}, result["agent"])
    j.check("the_next_run_uses_what_the_agent_is_now", fresh[0] == "completed" and flat(fresh) == {"MARK-AFTER", "MARK-ADDED", "freshservice_tickets_get", "freshservice_tickets_update_status"}, result["agent"])
    noted = result["agent_audit"] = j.rows("SELECT action, actor_id::text AS who, details FROM audit_logs WHERE org_id=%s AND action IN ('agent.updated', 'agent.instruction.added')", org)
    j.check("changing_an_agents_tools_and_instructions_is_recorded_with_its_person", {(x["action"], x["who"]) for x in noted} == {("agent.updated", who["id"]), ("agent.instruction.added", who["id"])}
            and "MARK-" not in str(noted) and "'config', 'description'" in str(noted), noted)
    j.call("POST", f"/api/agents/{agent}/stop", who, org=org, body={})
    send(flow, secret, "a3")
    stopped = result["agent"]["stopped"] = asked(waiting_run(flow)["id"])
    j.check("an_agent_that_was_stopped_does_nothing", stopped == ["failed", []], stopped)


def asked_first(case: dict, result: dict) -> None:
    """W2: an agent trusted to act alone, in a workflow, makes no change the approver wasn't shown: not in a run that was approved, and not in
    one that needed no approval, which only a rule put in the database can say. So no rule that changes while it waits can loosen that.
    And a tool taken from it while its step waits isn't used."""
    who, org = case["requester"], case["org"]
    seen = result["asked_first"] = {}
    tools = ["freshservice_tickets_get", "freshservice_tickets_update_status"]
    agent = j.call("POST", "/api/agents", who, org=org, body={"name": "Trusted", "description": "Kind", "config": {"permitted_tools": tools}}).json()["agent"]["id"]
    j.call("PUT", f"/api/agents/{agent}/identity", who, org=org, body={"trustLevel": "autonomous", "approvalRuleOverrides": {"write": "auto_run"}})
    j.call("POST", f"/api/agents/{agent}/start", who, org=org, body={})
    gate = {"id": "gate", "type": "approval", "name": "Approve", "config": {}}
    step = {"id": "agent", "type": "agent", "name": "Agent", "config": {"agent_id": agent, "task": "Mark the ticket resolved for the rules check"}}

    def tried(name: str, approved: bool, during=lambda: None) -> dict:
        flow, secret = workflow(case, f"Trusted agent {name}")
        save(case, flow, [gate, step], [{"fromNodeId": "gate", "toNodeId": "agent"}])
        made, began = len(sent(case)), time.time()
        if not approved:
            put("INSERT INTO approval_policies (org_id, workflow_id, run_types, required_approvals, approver_roles) VALUES (%s, %s, '{execute}', 0, '{admin}')", org, flow)
        run = send(flow, secret, "t1")["run_id"]
        if approved:
            j.call("POST", f"/api/approvals/{run}/approve", who, org=org, body={})
        j.until("the run to stop at its own step", 60, lambda: j.rows("SELECT 1 FROM workflow_runs WHERE id=%s AND status='awaiting_approval'", run))
        during()
        ended = approve({**case, "reviewer": who}, run)
        asked = [m for m in j.http.get(f"{j.STUB}/_m2/state").json()["model"] if m["at"] >= began and m.get("ticket_tools")]
        refused = j.rows("SELECT DISTINCT call->'result'->>'error_code' AS why FROM workflow_steps, jsonb_array_elements(output_snapshot->'source_output'->'tool_calls') call WHERE run_id=%s", run)
        seen[name] = {"ended": ended, "sent": sent(case)[made:], "offered": sorted({t for m in asked for t in m["ticket_tools"]}), "asked_to": [m["call"] for m in asked if m["call"]],
                      "refused": [r["why"] for r in refused]}
        return seen[name]

    both = [tried("in an approved run", True), tried("in a run that needs none", False)]
    j.check("an_agent_trusted_to_act_alone_makes_no_change_the_approver_was_not_shown", all(x["sent"] == [] and x["asked_to"] and x["ended"] != "completed" for x in both)
            and [x["refused"] for x in both] == [["approval_scope_args_unsealed"], ["canvas_write_authority_blocked"]], seen)
    taken = tried("whose tool is taken", True, lambda: j.call("PATCH", f"/api/agents/{agent}", who, org=org, body={"config": {"permitted_tools": tools[:1]}}))
    j.check("a_tool_taken_from_it_while_its_step_waits_is_not_offered", both[0]["offered"] == tools and taken["offered"] == tools[:1] and taken["sent"] == [] and not taken["asked_to"], seen)
    for flow in j.rows("SELECT id::text FROM workflow_defs WHERE org_id=%s AND name LIKE 'Trusted agent%%'", org):
        save(case, flow["id"], [gate])
    j.call("DELETE", f"/api/agents/{agent}", who, org=org)  # The plan allows a few agents, and later scenarios make their own.


def through_approval(case: dict, flow: str, secret: str, event: str, body: dict, sent_so_far, meanwhile=lambda: None) -> tuple[str, dict, list]:
    """Send the event. Returns how its run ended, what the approver was shown, and the change step's record."""
    run = send(flow, secret, event, body).get("run_id") or waiting_run(flow)["id"]
    shown = lambda: j.rows("SELECT parameters->'approval_context'->'proposed_writes' AS w FROM workflow_runs WHERE id=%s AND status='awaiting_approval'", run)  # noqa: E731
    if j.rows("SELECT status FROM workflow_runs WHERE id=%s", run)[0]["status"] == "pending_approval":
        j.call("POST", f"/api/approvals/{run}/approve", case["reviewer"], org=case["org"], body={})
    seen = j.until("the approval step", 60, shown, 1)[0]["w"]
    sent_first = sent_so_far()
    meanwhile()
    ended = approve(case, run)
    return ended, {"writes": seen, "sent_before": sent_first}, j.rows(
        "SELECT status, error_message, output_snapshot FROM workflow_steps WHERE run_id=%s AND step_type='invoke_tool' ORDER BY step_index", run)


def custom_fields(case: dict, result: dict) -> None:
    """W7: a field the customer adds to their own account is found, set from an event, approved, sent and read back."""
    who, org, action = case["requester"], case["org"], "hubspot.deals.update"
    link = str(uuid4())
    put("INSERT INTO connectors (id, org_id, name, type, status, environment, config) VALUES (%s, %s, 'Synthetic CRM', 'hubspot', 'active', 'production', '{}')", link, org)
    j.call("POST", f"/api/connectors/{link}/secrets", who, org=org, body={"key_name": "oauth_tokens", "value": json.dumps({"access_token": "synthetic", "expires_at": int(time.time()) + 86400})})
    crm = lambda: j.http.get(f"{j.STUB}/hubspot/_state").json()  # noqa: E731

    def offered() -> list[tuple]:
        def read() -> dict | None:  # Two reads in a row can meet the product's own limit for the app. It says so, and a person tries again.
            found = j.call("GET", f"/api/connectors/catalog/fields/{action}", who, org=org).json()
            assert found["state"] in ("ready", "busy"), found
            return found if found["state"] == "ready" else None
        return [(f["name"], f["custom"]) for f in j.until("the app's fields", 20, read, 1)["fields"]]

    before = offered()
    j.http.post(f"{j.STUB}/hubspot/_field", json={"name": "renewal_tier", "label": "Renewal tier", "type": "enumeration", "fieldType": "select", "hubspotDefined": False,
                                                  "options": [{"value": "gold", "label": "Gold"}, {"value": "silver", "label": "Silver"}]})
    after = offered()
    result["fields"] = {"before": before, "after": after}
    j.check("a_field_the_customer_adds_is_offered_and_one_that_cannot_be_set_is_not", before == [("amount", False)] and after == [("renewal_tier", True), ("amount", False)], result["fields"])

    flow, secret = workflow(case, "Deal events")

    def mapped(values: dict, sources: dict) -> None:
        save(case, flow, [{"id": "ok", "type": "approval", "name": "Check the change", "config": {}},
                          {"id": "change", "type": "connector", "name": "Change the deal", "config": {
                              "action": action, "vendor": "hubspot", "connector_id": link, "params": {"properties": values},
                              "param_sources": {"deal_id": {"from_event": ["deal", "id"]}, **sources}}}],
             [{"from_node_id": "ok", "to_node_id": "change"}])

    mapped({"amount": 250}, {"properties.renewal_tier": {"from_event": ["tier"]}})

    def asked(event: str, tier: str, meanwhile=lambda: None) -> tuple[str, dict, list]:
        return through_approval(case, flow, secret, event, {"deal": {"id": "77"}, "tier": tier, "properties": {"deal_age": 1}}, lambda: crm()["sent"], meanwhile)

    ended, shown, steps = asked("d1", "gold")
    now = crm()
    proof = (steps[-1]["output_snapshot"] or {}).get("verification") or {} if steps else {}
    result["approved"] = {"ended": ended, "shown": shown, "steps": steps, "crm": now}
    wanted = {"deal_id": "77", "properties": {"amount": 250, "renewal_tier": "gold"}}
    (write,) = shown["writes"]
    j.check("the_approver_sees_the_events_values_and_nothing_else_it_carried", write["arguments"] == wanted and write["from_event"] == ["deal_id", "properties.renewal_tier"] and shown["sent_before"] == [], shown)
    j.check("the_custom_field_is_sent_once_and_proved_by_reading_it_back", ended == "completed" and now["sent"] == [{"properties": {"amount": "250", "renewal_tier": "gold"}}]
            and now["deal"]["renewal_tier"] == "gold" and proof.get("verified") is True and "renewal_tier" in str(proof.get("field")), [ended, now, proof])

    ended, shown, steps = asked("d2", "platinum")
    result["refused"] = {"ended": ended, "shown": shown["writes"], "steps": steps, "crm": crm()}
    j.check("a_choice_the_app_does_not_have_is_refused_and_nothing_is_sent", ended == "failed" and crm()["sent"] == now["sent"] and crm()["deal"] == now["deal"]
            and "it sent nothing" in str(steps[-1]["error_message"]), result["refused"])

    # W2: the mapping changes while a run waits. What was approved is what's sent; the next run uses the new one.
    ended, shown, _steps = asked("d3", "silver", lambda: mapped({"renewal_tier": "gold"}, {"properties.amount": {"from_event": ["properties", "deal_age"]}}))
    (write,) = shown["writes"]
    kept = (ended, write["arguments"], crm()["sent"][-1])
    ended, shown, _steps = asked("d4", "silver")
    result["remapped"] = {"waiting": kept, "next": [ended, shown, crm()["sent"]]}
    j.check("a_mapping_changed_while_a_run_waits_is_used_by_the_next_run_only", kept == ("completed", {"deal_id": "77", "properties": {"amount": 250, "renewal_tier": "silver"}},
            {"properties": {"amount": "250", "renewal_tier": "silver"}}) and ended == "completed" and crm()["sent"][-1] == {"properties": {"amount": "1", "renewal_tier": "gold"}}
            and len(crm()["sent"]) == 3, result["remapped"])


def salesforce_fields(case: dict, result: dict) -> None:
    """W7 on another app, by the same mapping: a customer's own field is set, one is emptied because that was chosen, and one nobody named is left alone.
    What the connection may do is looked at again when the change is made, not only when it was approved."""
    who, org, action = case["requester"], case["org"], "salesforce.opportunities.update"
    link, deal = str(uuid4()), "006000000000001AAA"
    put("INSERT INTO connectors (id, org_id, name, type, status, environment, config) VALUES (%s, %s, 'Synthetic Salesforce', 'salesforce', 'active', 'production', '{}')", link, org)
    j.call("POST", f"/api/connectors/{link}/secrets", who, org=org, body={"key_name": "oauth_tokens", "value": json.dumps(
        {"access_token": "synthetic", "instance_url": f"{j.STUB}/salesforce", "expires_at": int(time.time()) + 86400})})
    app = lambda: j.http.get(f"{j.STUB}/salesforce/_state").json()  # noqa: E731
    found = j.call("GET", f"/api/connectors/catalog/fields/{action}", who, org=org).json()
    offered = {f["name"]: f["custom"] for f in found["fields"]}
    flow, secret = workflow(case, "Opportunity events")
    save(case, flow, [{"id": "ok", "type": "approval", "name": "Check the change", "config": {}},
                      {"id": "change", "type": "connector", "name": "Change the opportunity", "config": {
                          "action": action, "vendor": "salesforce", "connector_id": link, "params": {"clear_fields": ["Hold_Reason__c"]},
                          "param_sources": {"opportunity_id": {"from_event": ["deal", "id"]}, "fields.Renewal_Tier__c": {"from_event": ["tier"]}}}}],
         [{"from_node_id": "ok", "to_node_id": "change"}])
    kept = j.rows("SELECT definition FROM workflow_versions WHERE workflow_id=%s ORDER BY version DESC LIMIT 1", flow)[0]["definition"]
    j.check("a_salesforce_step_offers_what_can_be_set_and_keeps_what_is_emptied", found["state"] == "ready" and offered == {
        "Amount": False, "Renewal_Tier__c": True, "Hold_Reason__c": True, "Notes__c": True} and '"clear_fields": ["Hold_Reason__c"]' in json.dumps(kept), [found, kept])

    def asked(event: str, tier: str, meanwhile=lambda: None) -> dict:
        ended, shown, steps = through_approval(case, flow, secret, event, {"deal": {"id": deal}, "tier": tier}, lambda: app()["sent"], meanwhile)
        return {"ended": ended, "shown": shown, "steps": steps, "app": app()}

    began = app()["record"]
    done = asked("s1", "Gold")
    proof = (done["steps"][-1]["output_snapshot"] or {}).get("verification") or {}
    result["salesforce"] = {"offered": offered, "done": done}
    (write,) = done["shown"]["writes"]
    j.check("the_approver_sees_what_is_set_and_what_is_emptied", write["arguments"] == {"opportunity_id": deal, "clear_fields": ["Hold_Reason__c"], "fields": {"Renewal_Tier__c": "Gold"}}
            and write["from_event"] == ["fields.Renewal_Tier__c", "opportunity_id"] and done["shown"]["sent_before"] == [], done["shown"])
    j.check("a_salesforce_change_is_sent_once_and_proved_and_an_unnamed_field_is_left_alone", done["ended"] == "completed"
            and done["app"]["sent"] == [{"Renewal_Tier__c": "Gold", "Hold_Reason__c": None}] and proof.get("verified") is True
            and all(name in str(proof.get("field")) for name in ("Renewal_Tier__c", "Hold_Reason__c")) and done["app"]["record"] == {**began, "Renewal_Tier__c": "Gold", "Hold_Reason__c": None}, done)

    refused = {"a choice no longer offered": asked("s2", "Bronze"),
               "a right taken away while it waits": asked("s3", "Gold", lambda: j.http.post(f"{j.STUB}/salesforce/_field", json={"name": "Hold_Reason__c", "updateable": False})),
               "a connection switched off while it waits": asked("s4", "Gold", lambda: (
                   j.http.post(f"{j.STUB}/salesforce/_field", json={"name": "Hold_Reason__c", "updateable": True}), put("UPDATE connectors SET status='inactive' WHERE id=%s", link)))}
    result["salesforce"]["refused"] = refused
    j.check("a_salesforce_change_that_is_no_longer_allowed_is_not_sent", all(r["ended"] == "failed" and r["app"]["sent"] == done["app"]["sent"] for r in refused.values()), refused)


def each_item(case: dict, result: dict) -> None:
    """W5: a step after a loop is done once for each item of the event's list, each with its own line in the approval, its own request and its own proof."""
    who, org = case["requester"], case["org"]
    link = j.rows("SELECT id::text FROM connectors WHERE org_id=%s AND type='hubspot'", org)[0]["id"]
    flow, secret = workflow(case, "Deal list")
    save(case, flow, [{"id": "ok", "type": "approval", "name": "Check the changes", "config": {}},
                      {"id": "each", "type": "loop", "name": "Each deal", "config": {"collection": "deals", "max_iterations": 3}},
                      {"id": "change", "type": "connector", "name": "Change the deal", "config": {
                          "action": "hubspot.deals.update", "vendor": "hubspot", "connector_id": link, "params": {},
                          "param_sources": {"deal_id": {"from_item": ["id"]}, "properties.amount": {"from_item": ["amount"]}}}}],
         [{"from_node_id": "ok", "to_node_id": "each"}, {"from_node_id": "each", "to_node_id": "change"}])
    sent_each = lambda: [x[0] for x in j.http.get(f"{j.STUB}/hubspot/_state").json()["sent_each"]]  # noqa: E731
    steps = lambda run: j.rows("SELECT id::text, step_name AS name, status, output_snapshot->'verification'->>'verified' AS verified FROM workflow_steps WHERE run_id=%s AND step_type='invoke_tool' ORDER BY step_index, step_id", run)  # noqa: E731
    deals = lambda *ids: {"conversation_id": "the sender's own", "deals": [{"id": n, "amount": str(int(n) * 10)} for n in ids]}  # noqa: E731

    def started(event: str, *ids: str) -> tuple[str, list]:
        """Send a list. Returns its run, and what the approver is shown at the approval step."""
        run = send(flow, secret, event, deals(*ids)).get("run_id") or waiting_run(flow)["id"]
        if j.rows("SELECT status FROM workflow_runs WHERE id=%s", run)[0]["status"] == "pending_approval":
            j.call("POST", f"/api/approvals/{run}/approve", case["reviewer"], org=org, body={})
        shown = j.until("the approval step", 60, lambda: j.rows(
            "SELECT parameters->'approval_context'->'proposed_writes' AS w FROM workflow_runs WHERE id=%s AND status='awaiting_approval'", run), 1)[0]["w"]
        return run, [w["arguments"] for w in shown]

    j.http.post(f"{j.STUB}/hubspot/_deals", json={n: {"amount": "1"} for n in ("81", "82", "83", "84", "86")})  # There is no deal 85.
    run, shown = started("l1", "81", "82", "83")
    before, ended = sent_each(), approve(case, run)
    seen = result["each"] = {"shown": shown, "ended": ended, "sent": sent_each(), "steps": steps(run)}
    j.check("the_approver_sees_one_change_for_each_item", shown == [{"deal_id": n, "properties": {"amount": str(int(n) * 10)}} for n in ("81", "82", "83")] and before == [], seen)
    j.check("a_list_of_three_gives_three_verified_results", ended == "completed" and seen["sent"] == ["81", "82", "83"]
            and [(s["status"], s["verified"]) for s in seen["steps"]] == [("completed", "true")] * 3, seen)

    run, _shown = started("l2", "84", "85", "86")
    ended = approve(case, run)
    stopped = {"ended": ended, "sent": sent_each()[3:], "steps": steps(run)}
    failed = next(s["id"] for s in stopped["steps"] if s["status"] == "failed")
    j.http.post(f"{j.STUB}/hubspot/_deals", json={"85": {"amount": "1"}})
    retry = j.call("POST", f"/api/runs/{run}/steps/{failed}/retry", who, org=org, body={}, ok=None)
    refused_sent = sent_each()[3:]
    left, shown = started("l3", "85", "86")
    again = approve(case, left)
    seen = result["each_failed"] = {**stopped, "retry": [retry.status_code, retry.text[:300]], "sent_at_retry": refused_sent, "left": shown,
                                    "again": again, "sent_after": sent_each()[3:], "steps_after": steps(left), "first_run": steps(run)}
    j.check("the_run_stops_at_the_item_that_fails", ended == "partial_success" and seen["sent"] == ["84", "85"]
            and [(s["status"], s["verified"]) for s in seen["steps"]] == [("completed", "true"), ("failed", None), ("pending", None)], seen)
    j.check("an_item_whose_outcome_isnt_known_is_not_sent_again_by_a_retry", retry.status_code == 400 and "cannot yet confirm" in retry.text
            and refused_sent == ["84", "85"] and seen["first_run"] == seen["steps"], seen)
    j.check("a_new_run_with_what_is_left_does_only_that", again == "completed" and [w["deal_id"] for w in shown] == ["85", "86"]
            and seen["sent_after"] == ["84", "85", "85", "86"] and [(s["status"], s["verified"]) for s in seen["steps_after"]] == [("completed", "true")] * 2, seen)

    same, _shown = started("same", "86", "86")
    seen = result["each_equal"] = {"ended": approve(case, same), "sent": sent_each()[7:], "steps": steps(same), "receipts": len(j.rows(
        "SELECT 1 FROM write_invoke_idempotency WHERE authority_run_id=%s AND status='completed'", same))}
    j.check("two_equal_items_are_two_changes_each_with_its_own_proof", seen["ended"] == "completed" and seen["sent"] == ["86", "86"] and seen["receipts"] == 2
            and [(s["status"], s["verified"]) for s in seen["steps"]] == [("completed", "true")] * 2, seen)

    count = len(runs(flow))
    refused = [send(flow, secret, "l4", deals("81", "82", "83", "84")), send(flow, secret, "l5", {"deals": "81"})]
    time.sleep(2 * TICK)
    noted = [x["reason"] for x in j.rows("SELECT details->>'reason' AS reason FROM audit_logs WHERE org_id=%s AND action='workflow.event.not_started' AND resource_id=%s", org, flow)]
    seen = result["each_refused"] = {"noted": noted, "answers": refused, "sent": sent_each()[9:], "runs": len(runs(flow)) - count,
                                     "held": j.rows(HELD, flow)}
    j.check("a_list_that_is_too_long_or_missing_starts_nothing_and_says_why", seen["sent"] == [] and seen["runs"] == 0
            and "may go through 3 items at most" in str(refused[0]) and "wasn't started with one" in str(refused[1]) and sorted(noted) == ["loop_list_missing", "loop_list_too_long"], seen)


WORKER = """
from supabase import create_client
from app.config import get_settings
from app.rag.worker import run_worker_once
s = get_settings()
print("WORKED", run_worker_once(s, create_client(s.supabase_url, s.supabase_service_role_key), "journey"))
"""


def indexed(case: dict, result: dict, env: dict) -> None:
    """K6: three notes of a CRM are read by a sync, and indexed one by one by the product's own worker. What people are told at
    each moment is compared with what a search finds at that moment."""
    who, org = case["requester"], case["org"]
    link = j.rows("SELECT id::text FROM connectors WHERE org_id=%s AND type='hubspot'", org)[0]["id"]
    put("UPDATE rag_ingest_jobs SET status='failed' WHERE status='queued' AND org_id<>%s", org)  # Left by an earlier try on the same database.
    words = {"1": "Saffron pallets go out on Tuesdays", "2": "Juniper crates need two signatures", "3": "Marigold " + "x" * 2_100_000}  # The third is too long to index.
    for n, text in words.items():
        j.http.post(f"{j.STUB}/hubspot/_note", json={"id": n, "properties": {"hs_note_body": text, "hs_lastmodifieddate": f"2026-12-0{n}T00:00:00Z"}})
    j.http.post(f"{j.STUB}/_m2/pace", json={"embed": 4})
    refused = j.call("POST", f"/api/knowledge/connectors/{link}/sync", who, org=org, body={}, ok=None)
    j.call("POST", f"/api/admin/knowledge/connectors/{link}/durable-source-copy", who, org=org, body={"purpose": "Synthetic", "expiresAt": "2099-01-01T00:00:00Z"})

    def told() -> dict:
        """What the page and its history say, and which notes a search finds by a word of their text."""
        page = next(x for x in j.call("GET", "/api/enterprise/insights/knowledge-sync", who, org=org).json()["sources"] if x["connectorId"] == link)
        sync = j.call("GET", f"/api/knowledge/sync-jobs?connector_id={link}", who, org=org).json()["jobs"]
        found = [n for n, word in (("1", "saffron"), ("2", "juniper"), ("3", "marigold"))
                 if any(word in str(r.get("description")).lower() and r["entity_type"] == "document" and "/sources/" in r["url"]
                        for r in j.call("POST", "/api/search", who, org=org, body={"query": f'"{word}"'}).json()["results"])]
        return {"page": [page["status"], page["pagesWaiting"], page["pagesIndexing"], page["pagesFailed"]], "history": {k: sync[0][k] for k in sync[0] if "index" in k}, "found": found}

    def work() -> list[dict]:
        """One note is indexed. Returns what people were told meanwhile."""
        one = subprocess.Popen([sys.executable, "-c", WORKER], cwd=j.ROOT / "backend", env=env, stdout=subprocess.PIPE, text=True, **j.as_user("M2_API_USER"))
        seen = []
        while one.poll() is None:
            seen.append(told())
        assert "WORKED processed" in one.stdout.read()
        return seen

    j.call("POST", f"/api/knowledge/connectors/{link}/sync", who, org=org, body={})
    stages = {"queued": told(), "first": work(), "one": told(), "second": work(), "two": told(), "third": work(), "end": told()}
    j.http.post(f"{j.STUB}/_m2/pace", json={"embed": 0.01})  # Left on: the stand-in only answers with vectors while this is set.
    result["indexed"] = {"refused": refused.status_code, **stages}
    still = lambda name: (stages[name]["page"], stages[name]["found"])  # noqa: E731
    during = lambda name: [(s["page"], s["found"]) for s in stages[name]]  # noqa: E731
    j.check("without_an_admins_approval_nothing_is_copied", refused.status_code == 403, refused.text)
    j.check("read_but_not_indexed_is_called_queued_and_not_found", still("queued") == (["indexing", 3, 0, 0], []), stages["queued"])
    j.check("a_page_being_indexed_is_told_apart_and_not_found_yet", (["indexing", 3, 1, 0], []) in during("first") and (["indexing", 2, 1, 0], ["1"]) in during("second"), stages)
    j.check("an_indexed_page_is_found_by_its_text_while_the_others_wait", still("one") == (["indexing", 2, 0, 0], ["1"]) and still("two") == (["indexing", 1, 0, 0], ["1", "2"]), stages)
    j.check("a_page_that_cannot_be_indexed_is_said_to_be_left_out", still("end") == (["incomplete", 0, 0, 1], ["1", "2"]), stages["end"])


def removed(case: dict, result: dict, env: dict) -> None:
    """K2: what a later sync does with notes that were archived or deleted in the CRM after they were indexed."""
    who, org = case["requester"], case["org"]
    link = j.rows("SELECT id::text FROM connectors WHERE org_id=%s AND type='hubspot'", org)[0]["id"]
    words = {"1": "Saffron pallets go out on Tuesdays", "2": "Juniper crates need two signatures", "4": "Clover bales wait at dock nine"}

    def after(*, archived=(), deleted=(), down=False) -> dict:
        """The CRM changes, then a sync. What a word search and a search by meaning then return, and what is still stored."""
        j.http.post(f"{j.STUB}/hubspot/_remove", json={"archived": archived, "deleted": deleted, "down": down})
        sync = j.call("POST", f"/api/knowledge/connectors/{link}/sync", who, org=org, body={}).json()
        while "WORKED processed" in subprocess.run([sys.executable, "-c", WORKER], cwd=j.ROOT / "backend", env=env, capture_output=True, text=True, **j.as_user("M2_API_USER")).stdout:
            pass
        by_word = [n for n, text in words.items() if any(text.split()[0].lower() in str(r.get("description")).lower() and r["entity_type"] == "document" and "/sources/" in r["url"]
                                                         for r in j.call("POST", "/api/search", who, org=org, body={"query": f'"{text.split()[0]}"'}).json()["results"])]
        by_meaning = [n for n, text in words.items() if any(text in c["text"] for c in j.call("POST", "/api/rag/retrieve", who, org=org, body={"query": text, "top_k": 20, "min_score": 0}).json()["chunks"])]
        stored = [n for n, text in words.items() if j.rows("SELECT 1 FROM rag_chunks WHERE org_id=%s AND content LIKE %s", org, f"%{text}%")]
        return {"sync": sync, "word": by_word, "meaning": by_meaning, "stored": stored}

    j.http.post(f"{j.STUB}/hubspot/_note", json={"id": "4", "properties": {"hs_note_body": words["4"], "hs_lastmodifieddate": "2026-12-04T00:00:00Z"}})
    seen = result["removed"] = {}
    found = lambda name: (seen[name]["word"], seen[name]["meaning"], seen[name]["stored"])  # noqa: E731
    seen["before"] = after()
    j.check("three_notes_are_found_before_anything_is_removed", found("before") == (["1", "2", "4"],) * 3, seen)
    seen["refused"] = after(archived=["1"], deleted=["2"], down=True)
    j.check("an_app_that_refuses_to_say_removes_nothing", found("refused") == (["1", "2", "4"],) * 3, seen["refused"])
    seen["gone"] = after(archived=["1"])
    j.check("an_archived_note_is_no_longer_found_and_a_deleted_one_is_no_longer_kept", found("gone") == (["4"], ["4"], ["1", "4"]), seen["gone"])
    seen["back"] = after()
    j.check("a_note_put_back_is_found_again_and_the_deleted_one_is_not", found("back") == (["1", "4"],) * 3, seen["back"])


REFRESH = """
import json
from app.config import get_settings
from app.connectors import hubspot
hubspot.HUBSPOT_API_BASE = "HUBSPOT"  # The stand-in, as the server has it.
from app.services.knowledge_sync_service import run_scheduled_knowledge_syncs
print("TICK", json.dumps([[o.get("reason") or o["status"], o["connector_id"]] for o in run_scheduled_knowledge_syncs(get_settings())["outcomes"]]))
"""


def opened(case: dict, person: dict, passage: str) -> list:
    page = j.call("GET", f"/api/rag/passages/{passage}", person, org=case["org"], ok=None)
    return [page.status_code, page.json().get("text") if page.status_code == 200 else None]


def from_notes(case: dict, person: dict, word: str, agent: str | None = None, scope: str | None = None) -> dict:
    """A conversation of its own: what Chat says, and each passage its sources name, opened by the same person."""
    answer = j.ask_chat(case, person, f"What do our notes say about {word}?", agent=agent, scope=scope)
    events = [json.loads(line[6:]) for line in answer.text.splitlines() if line.startswith("data: {")]
    said = "".join(e.get("delta", "") for e in events if e["type"] == "text-delta")
    assert answer.status_code == 200 and said, [answer.status_code, answer.text[:500]]  # No answer isn't the same as an answer that leaves something out.
    used = [s for e in events if isinstance(e.get("data"), dict) for s in (e["data"].get("contextSources") or {}).get("used", [])]
    ids = [p for s in used for p in s.get("passages", [])]
    bare = [s for s in used if not s.get("passages") and not s.get("texts") and s["kind"] not in ("Memory", "Org memory")]
    if not any((e["data"].get("contextSources") or {}).get("used") for e in events if isinstance(e.get("data"), dict)):  # Chat's default path sends no such record. Its sources are what its searches found.
        searches = {e["toolCallId"] for e in events if e["type"] == "tool-input-available" and e.get("toolName") in ("searchKnowledgeBase", "searchWeb", "web_search")}
        rows = [r for e in events if e["type"] == "tool-output-available" and e.get("toolCallId") in searches and isinstance(e.get("output"), dict) for r in e["output"].get("results") or [] if isinstance(r, dict)]
        ids = [r["passageId"] for r in rows if r.get("passageId")]
        bare = [r for r in rows if r.get("sourceId") and not r.get("passageId") and not str(r.get("url") or "").startswith(("http://", "https://"))]
    return {"said": said, "texts": [[s["kind"], t, s.get("url")] for s in used for t in s.get("texts", [])], "passages": {p: opened(case, person, p) for p in dict.fromkeys(ids)}, "without_a_passage": bare}


def elsewhere(case: dict, person: dict, result: dict) -> None:
    """K5: what isn't a document here. A record of a connected tool, an article of Gravitre's own library and a page on the web open at what the answer read."""
    began = datetime.now(timezone.utc)
    with psycopg.connect(j.CONFIG["DB_URL"], autocommit=True) as db:
        db.execute("DELETE FROM knowledge_sources WHERE source_id='m2-library'")
        source = db.execute("INSERT INTO knowledge_sources (source_id,publisher,url,source_type,department,ingestion_method,license_type,refresh_frequency,metadata) "
                            "VALUES ('m2-library','Synthetic library','https://library.example.com/deals','web','sales','manual','C','yearly',%s) RETURNING id", (json.dumps({"pack_id": "pack.tool.hubspot"}),)).fetchone()[0]
        document = db.execute("INSERT INTO knowledge_documents (source_id,external_id,title,citation) VALUES (%s,'m2','Deal owners','Synthetic library: Deal owners') RETURNING id", (source,)).fetchone()[0]
        db.execute("INSERT INTO knowledge_chunks (document_id,source_id,chunk_index,content,citation) VALUES (%s,%s,0,'Basalt deals keep their owner when the stage changes.','Synthetic library: Deal owners')", (document, source))
        db.execute("DELETE FROM org_knowledge_nodes WHERE org_id=%s AND name IN ('Larkspur','Dana Lee')", (case["org"],))
        larkspur, dana = (db.execute("INSERT INTO org_knowledge_nodes (org_id,node_type,name) VALUES (%s,%s,%s) RETURNING id::text", (case["org"], *of)).fetchone()[0] for of in (("company", "Larkspur"), ("employee", "Dana Lee")))
        db.execute("INSERT INTO org_entity_relationships (org_id,source_entity_type,source_entity_id,relationship_type,target_entity_type,target_entity_id) VALUES (%s,'employee',%s,'reports_to','company',%s)", (case["org"], dana, larkspur))
    want = {"Larkspur": ("Connected tools", "Records from your connected tools", "Larkspur has these links, estimated from connected tools:\n- Dana Lee (employee) → reports to → Larkspur", None),
            "basalt": ("Gravitre library", "Synthetic library: Deal owners", "Basalt deals keep their owner when the stage changes.", None),
            "juniper": ("Web", "Juniper prices", "Juniper oil is sold by the litre this year.", "internet_research")}  # Chat looks there only when asked to: the notes say something else.
    seen = result["elsewhere"] = {word: {"api": from_notes(case, person, word, scope=scope), "page": j.browser({**case, "ask": f"What do our notes say about {word}?", "source": title, "scope": scope}, "cited", "none")} for word, (_, title, _, scope) in want.items()}
    j.check("an_apps_record_a_library_article_and_a_web_page_open_at_what_the_answer_read", all(
        re.split(r"[:.,]", text)[0] in seen[w]["api"]["said"] and any(k == kind and t == text for k, t, _ in seen[w]["api"]["texts"]) and seen[w]["page"]["passage"] == text and seen[w]["page"]["title"] == title
        for w, (kind, title, text, _) in want.items()) and seen["juniper"]["page"]["link"] == "https://juniper.example.com/prices", seen)
    saved = j.rows("SELECT action, details::text AS d FROM audit_logs WHERE org_id=%s AND created_at > %s", case["org"], began)
    j.check("what_they_said_is_in_no_audit_record_of_those_turns", sum(r["action"] == "unified_turn.live.completed" for r in saved) >= 2 * len(want)
            and not any(said in r["d"] for r in saved for said in ("Juniper oil is sold", "Basalt deals keep", "has these links")), [r["action"] for r in saved])


def manual(case: dict, result: dict, env: dict) -> None:
    """K5: a long document somebody uploaded. The answer's source opens at the part that says it, through the API and by a click in the page."""
    who, other, org = case["requester"], case["reviewer"], case["org"]
    was = role_of(case, other)
    role_of(case, other, "member")
    parts = ["Walnut boards need a dry shelf", "Copper drums are stacked two high", "Velvet rolls hang from the rail", "Granite slabs wait by the crane"]
    text = "\n\n".join(f"{part}. " + " ".join(f"this line {n} of part {k} is about how the store is run day by day and names nothing else." for n in range(16)) for k, part in enumerate(parts))
    source = j.call("POST", "/api/rag/sources", who, org=org, body={"title": "Store handbook", "type": "internal"}).json()["id"]
    sent = j.http.post(f"{j.API}/api/rag/ingest/file", headers={"Authorization": "Bearer " + who["token"], "x-org-id": org}, data={"source_id": source, "title": "Handling manual"},
                       files={"file": ("manual.txt", text.encode(), "text/plain")})
    assert sent.status_code == 200, sent.text
    while "WORKED processed" in subprocess.run([sys.executable, "-c", WORKER], cwd=j.ROOT / "backend", env=env, capture_output=True, text=True, **j.as_user("M2_API_USER")).stdout:
        pass
    kept = [r["content"] for r in j.rows("SELECT c.content FROM rag_chunks c JOIN rag_documents d ON d.id=c.document_id WHERE d.source_id=%s ORDER BY c.chunk_index", source)]
    seen = result["manual"] = {"passages": [len(k) for k in kept], "asked": {part: from_notes(case, other, part.split()[0].lower()) for part in parts}}
    first = lambda part: next((t for _, t in seen["asked"][part]["passages"].values() if t in kept), "")  # noqa: E731 - of this document, the one that opens
    j.check("a_long_document_is_kept_as_several_passages", len(kept) >= 3 and sum(parts[1] in k for k in kept) < len(kept), seen["passages"])
    j.check("the_passage_that_opens_for_each_part_of_a_long_document_is_the_one_that_says_it", all(part in seen["asked"][part]["said"] and part in first(part) and first(part) in kept for part in parts), seen)
    j.check("no_document_named_as_a_source_is_without_its_passage", not any(a["without_a_passage"] for a in seen["asked"].values()), seen)
    page = result["manual"]["page"] = j.browser({**case, "ask": "What do our notes say about copper?"}, "cited", "none")
    j.check("a_click_on_the_source_shows_that_passage_in_the_page", parts[1] in page["passage"] and page["title"] == "Handling manual" and page["chatWas"] == page["chatIs"] == "fullscreen", page)
    elsewhere(case, other, result)
    role_of(case, other, was)


def cited(case: dict, result: dict, env: dict) -> None:
    """K5, and K2 and K3 in Chat: an answer's source opens at the words it came from, for who may read it now, and not once the note is gone."""
    who, other, org = case["requester"], case["reviewer"], case["org"]
    was = role_of(case, other)
    role_of(case, other, "member")
    link = j.rows("SELECT id::text FROM connectors WHERE org_id=%s AND type='hubspot'", org)[0]["id"]
    source = j.rows("SELECT id::text FROM rag_sources WHERE org_id=%s AND type='hubspot'", org)[0]["id"]
    words = "Saffron pallets go out on Tuesdays"

    ask = lambda person, word="saffron": from_notes(case, person, word)  # noqa: E731
    seen = result["cited"] = {"first": ask(other)}
    saffron = next((p for p, (_, text) in seen["first"]["passages"].items() if text and words in text), None)
    j.check("a_source_of_an_answer_opens_at_the_words_it_came_from", words in seen["first"]["said"] and saffron is not None
            and all(code == 200 and text for code, text in seen["first"]["passages"].values()), seen)
    j.check("a_person_outside_the_workspace_cannot_open_it", j.call("GET", f"/api/rag/passages/{saffron}", j.person("stranger"), org=org, ok=None).status_code in (403, 404), seen)
    put("UPDATE rag_sources SET access='restricted' WHERE id=%s", source)
    seen["restricted"] = {"member": ask(other), "opened": opened(case, other, saffron), "owner": ask(who)}
    j.check("when_its_source_is_restricted_a_member_gets_neither_the_answer_nor_the_passage", words not in json.dumps(seen["restricted"]["member"])
            and seen["restricted"]["opened"] == [404, None] and words in seen["restricted"]["owner"]["said"], seen["restricted"])
    put("UPDATE rag_sources SET access='workspace' WHERE id=%s", source)
    j.http.post(f"{j.STUB}/hubspot/_remove", json={"archived": ["1"], "deleted": [], "down": False})
    j.call("POST", f"/api/knowledge/connectors/{link}/sync", who, org=org, body={})
    seen["archived"] = {"member": ask(other), "opened": opened(case, other, saffron), "owner": ask(who), "another": ask(other, "juniper")}
    j.check("when_the_note_is_archived_the_same_question_no_longer_gets_it", words not in json.dumps([seen["archived"]["member"], seen["archived"]["owner"]])
            and seen["archived"]["opened"] == [404, None], seen["archived"])
    j.check("chat_answers_from_what_the_note_says_now", "Juniper crates leave by canal" in seen["archived"]["another"]["said"]
            and "two signatures" not in json.dumps(seen["archived"]["another"]), seen["archived"])
    role_of(case, other, was)


def limited_there(case: dict, result: dict, env: dict) -> None:
    """K3: a page only some people may view in Confluence. A member and the owner ask Chat the same, before and after that changes there."""
    who, other, org = case["requester"], case["reviewer"], case["org"]
    was = role_of(case, other)
    role_of(case, other, "member")
    link = str(uuid4())
    put("INSERT INTO connectors (id, org_id, name, type, status, environment, config) VALUES (%s, %s, 'Synthetic wiki', 'confluence', 'active', 'production', %s)", link, org,
        json.dumps({"cloud_id": "c1", "confluence_sync_targets": [{"id": "S1", "type": "space", "title": "Store"}]}))
    j.call("POST", f"/api/connectors/{link}/secrets", who, org=org, body={"key_name": "oauth_tokens", "value": json.dumps(
        {"access_token": "synthetic", "refresh_token": "synthetic", "expires_at": int(time.time()) + 86400})})
    j.call("POST", f"/api/admin/knowledge/connectors/{link}/durable-source-copy", who, org=org, body={"purpose": "Synthetic", "expiresAt": "2099-01-01T00:00:00Z"})
    words = {"amber": "Amber parcels are signed for at the desk", "cobalt": "Cobalt lamps stay on overnight", "indigo": "Indigo bands start at level four"}

    def after(**there) -> dict:
        """It changes there, then a sync. Who gets what: by a search, and by asking Chat."""
        j.http.post(f"{j.STUB}/confluence/_limit", json=there)
        sync = j.call("POST", f"/api/knowledge/connectors/{link}/sync", who, org=org, body={}).json()
        while "WORKED processed" in subprocess.run([sys.executable, "-c", WORKER], cwd=j.ROOT / "backend", env=env, capture_output=True, text=True, **j.as_user("M2_API_USER")).stdout:
            pass
        return {"sync": sync, **{name: {"found": [w for w in words if any(w in str(r.get("description")).lower() and r["entity_type"] == "document" and "/sources/" in r["url"]
                                                                         for r in j.call("POST", "/api/search", person, org=org, body={"query": f'"{w}"'}).json()["results"])],
                                       "chat": {w: from_notes(case, person, w) for w in words},
                                       "elsewhere": "Copper drums" in from_notes(case, person, "copper")["said"]} for name, person in (("member", other), ("owner", who))}}

    seen = result["limited_there"] = {"first": after(limited=["f1"], down=False)}
    gets = lambda at, name: (seen[at][name]["found"], [w for w, text in words.items() if text in json.dumps(seen[at][name]["chat"][w])])  # noqa: E731
    everything, two, one = list(words), ["amber", "cobalt"], ["cobalt"]
    j.check("a_page_limited_in_the_app_is_kept_from_a_member_and_not_from_the_owner", gets("first", "member") == (two, two) and gets("first", "owner") == (everything, everything), seen)
    passage = next(p for p, (_, text) in seen["first"]["member"]["chat"]["amber"]["passages"].items() if text and words["amber"] in text)
    # Named there, by the address they sign in with here, and then taken off again.
    seen["named"] = after(people={"someone": "", "them": other["email"]})
    j.check("someone_who_may_view_it_there_gets_it_here", gets("named", "member") == (everything, everything) and gets("named", "owner") == (everything, everything), seen["named"])
    theirs = next(p for p, (_, text) in seen["named"]["member"]["chat"]["indigo"]["passages"].items() if text and words["indigo"] in text)
    seen["taken_off"] = after(people={"someone": ""})
    j.check("once_taken_off_there_they_no_longer_get_it_here_nor_open_what_an_earlier_answer_cited",
            gets("taken_off", "member") == (two, two) and gets("taken_off", "owner") == (everything, everything) and opened(case, other, theirs) == [404, None], seen["taken_off"])
    seen["limited"] = after(limited=["f1", "1"])
    j.check("once_it_is_limited_there_the_same_question_no_longer_answers_a_member_from_it", gets("limited", "member") == (one, one) and gets("limited", "owner") == (everything, everything)
            and opened(case, other, passage) == [404, None], seen["limited"])
    seen["open"] = after(limited=[])
    j.check("once_it_is_opened_there_a_member_gets_it", gets("open", "member") == (everything, everything), seen["open"])
    # A space only some people can see, with no limit on any page of it. An admin has every page follow that.
    follow = lambda on: j.call("PUT", f"/api/connectors/{link}/confluence-sync", who, org=org, body={"readersOnly": on}).json()["readers_only"]  # noqa: E731
    both = {"someone": "", "them": other["email"]}
    refused = j.call("PUT", f"/api/connectors/{link}/confluence-sync", other, org=org, body={"readersOnly": False}, ok=(403,)).status_code
    seen["private"] = {"on": follow(True), "refused": refused, **after(people=both, space=["someone"])}
    j.check("a_space_they_cannot_see_there_is_kept_from_a_member_here_and_not_from_the_owner",
            seen["private"]["on"] is True and refused == 403 and gets("private", "member") == ([], []) and gets("private", "owner") == (everything, everything)
            and opened(case, other, passage) == [404, None], seen["private"])
    seen["let_in"] = after(space=["someone", "them"])
    j.check("once_let_into_the_space_there_they_get_it_here", gets("let_in", "member") == (everything, everything), seen["let_in"])
    seen["left"] = after(space=["someone"])
    j.check("once_out_of_the_space_they_no_longer_get_it", gets("left", "member") == ([], []) and gets("left", "owner") == (everything, everything), seen["left"])
    seen["shared"] = {"on": follow(False), **after(people={"someone": ""})}
    j.check("an_admin_can_share_its_open_pages_with_the_workspace_again", seen["shared"]["on"] is False and gets("shared", "member") == (everything, everything), seen["shared"])
    seen["unsaid"] = after(down=True)
    # The owner keeps only what was already in the source for limited pages, which here is nothing: all three had been opened.
    j.check("when_the_app_refuses_to_say_who_may_view_a_page_nobody_gets_it_and_other_documents_still_answer",
            all(gets("unsaid", name) == ([], []) and seen["unsaid"][name]["elsewhere"] for name in ("member", "owner")), seen["unsaid"])
    role_of(case, other, was)


def departments(case: dict, result: dict, env: dict) -> None:
    """K7: what seven departments keep, each in its own app or file, on the same platform. One person of each asks Chat, about their own and about another's."""
    who, org = case["requester"], case["org"]
    far = {"expires_at": int(time.time()) + 86400}
    does = {  # The department, the word asked for, what its source says, and where that is kept.
        "Finance": ("umber", "Umber invoices are paid on the ninth", "a table somebody uploaded"),
        "Sales": ("teal", "Teal accounts renew in March", "a HubSpot note"),
        "Marketing": ("fuchsia", "Fuchsia banners run for two weeks", "a Notion page"),
        "Operations": ("ochre", "Ochre trolleys return by the east door", "a page of a Notion list"),
        "Customer Success": ("crimson", "Crimson seals mean the parcel was opened and may be sent back free", "a solved Zendesk ticket"),
        "Engineering and IT": ("cobalt", "Cobalt lamps stay on overnight", "a Confluence page"),
        "HR": ("ivory", "Ivory badges are handed back on the last day", "a handbook somebody uploaded")}
    ids, people = {}, {}
    for name in does:
        people[name] = j.person("dept")
        put("INSERT INTO organization_members (org_id, user_id, role) VALUES (%s, %s, 'member')", org, people[name]["id"])
        put("INSERT INTO departments (org_id, name) VALUES (%s, %s)", org, name)
        ids[name] = j.rows("SELECT id::text FROM departments WHERE org_id=%s AND name=%s", org, name)[0]["id"]
        put("INSERT INTO department_members (department_id, user_id) VALUES (%s, %s)", ids[name], people[name]["id"])

    def connected(name: str, app: str, config: dict, secrets: dict) -> str:
        """An app connected for one department: whatever is read from it is that department's."""
        link = str(uuid4())
        put("INSERT INTO connectors (id, org_id, name, type, status, environment, config) VALUES (%s, %s, %s, %s, 'active', 'production', %s)", link, org, f"{name} {app}", app,
            json.dumps({**config, f"{app}_department_id": ids[name]}))
        for key, value in secrets.items():
            j.call("POST", f"/api/connectors/{link}/secrets", who, org=org, body={"key_name": key, "value": value})
        return link

    notion = {"oauth_tokens": json.dumps({"access_token": "synthetic", **far})}
    links = {"Marketing": connected("Marketing", "notion", {"notion_sync_targets": [{"id": "n1", "type": "page", "title": "Spring campaign"}]}, notion),
             "Operations": connected("Operations", "notion", {"notion_sync_targets": [{"id": "d1", "type": "database", "title": "Procedures"}]}, notion),
             "Customer Success": connected("Customer Success", "zendesk", {"subdomain": "synthetic"}, {"email": "desk@example.test", "api_token": "synthetic"})}
    for name, app in (("Sales", "hubspot"), ("Engineering and IT", "confluence")):  # Connected already, and given to a department now.
        links[name] = j.rows("SELECT id::text FROM connectors WHERE org_id=%s AND type=%s", org, app)[0]["id"]
        put("UPDATE rag_sources SET department_id=%s WHERE org_id=%s AND type=%s AND NOT metadata ? 'limited_in_confluence'", ids[name], org, app)
    for name, file, text in (("Finance", "payments.csv", f"Rule,Owner\n{does['Finance'][1]},Accounts\n"), ("HR", "handbook.md", f"# Leaving\n\n{does['HR'][1]}.\n")):
        source = j.call("POST", "/api/rag/sources", who, org=org, body={"title": f"{name} papers", "type": "internal"}).json()["id"]
        put("UPDATE rag_sources SET department_id=%s WHERE id=%s", ids[name], source)
        sent = j.http.post(f"{j.API}/api/rag/ingest/file", headers={"Authorization": "Bearer " + who["token"], "x-org-id": org}, data={"source_id": source, "title": file},
                           files={"file": (file, text.encode(), "text/plain")})
        assert sent.status_code == 200, sent.text
    j.http.post(f"{j.STUB}/hubspot/_note", json={"id": "9", "properties": {"hs_note_body": does["Sales"][1], "hs_lastmodifieddate": datetime.now(timezone.utc).isoformat()}})
    j.http.post(f"{j.STUB}/confluence/_limit", json={"limited": [], "down": False})

    def read() -> dict:
        for link in links.values():
            j.call("POST", f"/api/admin/knowledge/connectors/{link}/durable-source-copy", who, org=org, body={"purpose": "Synthetic", "expiresAt": "2099-01-01T00:00:00Z"})
        said = {name: j.call("POST", f"/api/knowledge/connectors/{link}/sync", who, org=org, body={}).json() for name, link in links.items()}
        while "WORKED processed" in subprocess.run([sys.executable, "-c", WORKER], cwd=j.ROOT / "backend", env=env, capture_output=True, text=True, **j.as_user("M2_API_USER")).stdout:
            pass
        return said

    def finds(person: dict) -> list:
        """Of the seven, those a search by this person gives."""
        return [name for name, (word, _, _) in does.items() if any(word in str(r.get("description")).lower() and r["entity_type"] == "document" and "/sources/" in r["url"]
                                                                  for r in j.call("POST", "/api/search", person, org=org, body={"query": f'"{word}"'}).json()["results"])]

    seen = result["departments"] = {"read": read(), "kept_in": {name: where for name, (_, _, where) in does.items()}}
    names = list(does)
    asks = [(name, about) for k, name in enumerate(names) for about in (name, names[(k + 1) % len(names)])]
    with ThreadPoolExecutor(3) as some:
        answers = dict(zip(asks, some.map(lambda ask: from_notes(case, people[ask[0]], does[ask[1]][0]), asks)))
    seen["asked"] = [{"from": a, "about": b, **answers[a, b]} for a, b in asks]
    seen["found"] = {**{name: finds(people[name]) for name in names}, "owner": finds(who)}
    j.check("each_department_is_answered_from_its_own_source_and_the_source_opens_at_the_words", all(
        does[n][1] in answers[n, n]["said"] and any(code == 200 and does[n][1] in text for code, text in answers[n, n]["passages"].values() if text) for n in names), seen)
    j.check("nobody_is_answered_from_another_departments_source", all(does[b][1] not in json.dumps(answers[a, b]) for a, b in asks if a != b)
            and all(seen["found"][n] == [n] for n in names) and seen["found"]["owner"] == names, seen)
    # As the website's picker saves it. The stand-in refuses a model it doesn't know, as the provider does.
    left, seen["left_to_gravitre"] = j.rows("SELECT id::text FROM agents WHERE org_id=%s ORDER BY created_at LIMIT 1", org)[0]["id"], {}
    refusals = lambda: [m["refused"] for m in j.http.get(f"{j.STUB}/_m2/state").json()["model"] if m.get("refused")]  # noqa: E731
    earlier = len(refusals())  # Steps before this one have the stand-in refuse on purpose.
    for choice in ("auto", "balanced"):
        put("UPDATE agents SET model=%s WHERE id=%s", choice, left)
        seen["left_to_gravitre"][choice] = from_notes(case, who, does["Finance"][0], agent=left)
    seen["refused"] = refusals()[earlier:]
    j.check("an_agent_left_on_automatic_answers_with_a_model_that_exists_and_names_its_source", not seen["refused"]
            and all(does["Finance"][1] in a["said"] and any(code == 200 and does["Finance"][1] in (text or "") for code, text in a["passages"].values())
                    for a in seen["left_to_gravitre"].values()), [seen["left_to_gravitre"], seen["refused"]])
    j.http.post(f"{j.STUB}/_m2/gone", json={"notion": ["n1", "n2"], "zendesk": ["501"]})
    seen["gone"] = {"read": read(), **{n: from_notes(case, people[n], does[n][0]) for n in ("Marketing", "Operations", "Customer Success")}, "owner": finds(who)}
    j.check("what_is_put_in_the_trash_or_deleted_there_is_no_longer_answered_from", all(does[n][1] not in json.dumps(seen["gone"][n]) for n in ("Marketing", "Operations", "Customer Success"))
            and seen["gone"]["owner"] == ["Finance", "Sales", "Engineering and IT", "HR"], seen["gone"])


def briefing(case: dict, result: dict) -> None:
    """Analyze my business: asked for as the button asks, worked through by the server's own worker over three apps, and read by an owner and a member."""
    who, org = case["requester"], case["org"]
    member = j.person("plain")
    put("INSERT INTO organization_members (org_id, user_id, role) VALUES (%s, %s, 'member')", org, member["id"])
    day = lambda n: (datetime.now(timezone.utc) + timedelta(days=n)).isoformat()  # noqa: E731
    for app, config, secrets in (("salesforce", {}, {"oauth_tokens": json.dumps({"access_token": "synthetic", "instance_url": f"{j.STUB}/salesforce", "expires_at": int(time.time()) + 86400})}),
                                 ("zendesk", {"subdomain": "synthetic"}, {"email": "desk@example.test", "api_token": "synthetic"})):
        if not (link := next((r["id"] for r in j.rows("SELECT id::text FROM connectors WHERE org_id=%s AND type=%s", org, app)), None)):
            link = str(uuid4())
            put("INSERT INTO connectors (id, org_id, name, type, status, environment, config) VALUES (%s, %s, %s, %s, 'inactive', 'production', %s)", link, org, app, app, json.dumps(config))
        for key, value in secrets.items():
            j.call("POST", f"/api/connectors/{link}/secrets", who, org=org, body={"key_name": key, "value": value})
        put("UPDATE connectors SET status='active' WHERE id=%s", link)
    deal = lambda n, amount, close, won=None: {"id": n, "properties": {"dealname": f"Deal {n}", "amount": amount, "deal_currency_code": "USD", "closedate": day(close),  # noqa: E731
                                                                         "hs_is_closed": str(won is not None).lower(), "hs_is_closed_won": str(won is True).lower()}}
    company = {"hubspot": [deal("1", "50000", -20), deal("2", "30000", 20), *(deal(f"3{n}", "1000", -40, True) for n in range(5)), deal("40", "1000", -5, True)],
               "salesforce": [{"Id": "006A", "Name": "Acme renewal", "Amount": 20000, "CloseDate": day(25)[:10], "IsClosed": False, "IsWon": False, "Account": {"Name": "Acme"}}],
               "zendesk": [{"id": n, "subject": "Cannot log in" if n < 6 else f"About {chr(97 + n) * 3}", "created_at": day(-1 - n), "status": "open" if n < 3 else "solved"} for n in range(14)]}
    app = lambda **there: j.http.post(f"{j.STUB}/_m2/business", json={**company, "down": [], "slow": 0, **there})  # noqa: E731
    ask = lambda person: j.call("POST", "/api/intelligence/overview/sweeps", person, org=org, body={}, ok=None)  # noqa: E731
    charged = lambda: j.rows("SELECT count(*) AS n, coalesce(sum(units), 0)::int AS units FROM intelligence_sweep_usage_ledger WHERE org_id=%s", org)[0]  # noqa: E731
    writes = lambda: [len(j.http.get(f"{j.STUB}/{a}/_state").json()["sent"]) for a in ("hubspot", "salesforce")]  # noqa: E731
    models = lambda: len(j.http.get(f"{j.STUB}/_m2/state").json()["model"])  # noqa: E731

    def analysed(**there) -> dict:
        app(**there)
        before = [charged(), writes(), models()]
        with ThreadPoolExecutor(2) as both:  # At the same moment, as a double click does.
            first, again = both.map(ask, [who, who])
        sweep, seen, started = first.json()["sweep"]["id"], [], None
        end = time.time() + 150
        while time.time() < end:
            now = j.call("GET", f"/api/intelligence/overview/sweeps/{sweep}", who, org=org).json()["sweep"]
            reading = ((now.get("results") or {}).get("progress") or {}).get("reading")
            if now["status"] == "running":
                started = started or time.time()
            if reading and reading not in seen:
                seen.append(reading)
            if now["status"] not in ("queued", "running"):
                break
            time.sleep(0.1)
        return {"codes": [first.status_code, again.status_code], "same": again.json()["sweep"]["id"] == sweep, "status": now["status"], "reading": seen, "seconds": round(time.time() - (started or time.time()), 1),
                "before": before, "after": [charged(), writes(), models()], "asked": j.http.get(f"{j.STUB}/_m2/business").json()["asked"],
                "briefing": j.call("GET", "/api/intelligence/overview", who, org=org).json()["briefing"], "id": sweep}

    seen = result["briefing"] = {"whole": analysed(slow=0.5), "zendesk_down": analysed(down=["zendesk"]), "member_asks": ask(member).status_code}
    # One that was cut off, as when its server stops, is failed by the server's own recovery and can be asked for again.
    before, cut = charged(), ask(who).json()["sweep"]["id"]
    put("UPDATE intelligence_overview_sweeps SET status='running', started_at=now() - interval '31 minutes' WHERE id=%s", cut)
    failed = j.until("the cut-off analysis to be failed", 150, lambda: next((r["status"] for r in j.rows("SELECT status FROM intelligence_overview_sweeps WHERE id=%s AND status<>'running'", cut)), None), 1)
    seen["after_a_failure"] = {"status": failed, "cut": cut, "counted": charged()["n"] - before["n"], "again": analysed()}
    # Its first recommendation, saved as a Goal as the New goal form does, then planned and accepted. Nothing starts and no app is changed until a run is approved.
    advice = next(r for r in seen["whole"]["briefing"]["recommendations"] if r["id"] == "hubspot:won")["goal"]
    still = lambda: [writes(), j.rows("SELECT count(*) AS n FROM workflow_runs WHERE org_id=%s", org)[0]["n"]]  # noqa: E731
    resting = still()
    goal = j.call("POST", "/api/goals", who, org=org, ok=(200, 201), body={"objective": f"{advice['text']} within {advice['days']} days", "status": "draft", "priority": "medium", "frequency": "once", "connectedSystems": [],
                  "successMetrics": {"metric": advice["metric"], "start": advice["baseline"], "target": advice["target"], "pauseBefore": ["email"]}}).json()["goal"]
    plan = j.call("POST", f"/api/goals/{goal['id']}/generate-plan", who, org=org, body={"objective": goal["objective"], "context": "", "constraints": []}).json()
    accepted = j.call("PATCH", f"/api/goals/{goal['id']}", who, org=org, body={"status": "active"}).json()["goal"]
    kept = j.call("GET", f"/api/goals/{goal['id']}", who, org=org).json()
    seen["goal"] = {"advice": advice, "saved": goal, "plan": plan, "accepted": accepted["status"], "kept": kept, "before": resting, "after": still(),
                    "member": j.call("GET", "/api/intelligence/overview", member, org=org).json()["briefing"]}
    page = j.call("GET", "/api/intelligence/overview", member, org=org).json()
    seen["member_sees"] = [page["briefing"], page["latest_sweep"]["status"], "Acme" in json.dumps(page) or "Deal 1" in json.dumps(page),
                           "briefing" in j.call("GET", f"/api/intelligence/overview/sweeps/{seen['whole']['id']}", member, org=org).json()["sweep"]["results"]]
    seen["stranger"] = j.call("GET", "/api/intelligence/overview", j.person("outside"), org=org, ok=None).status_code
    seen["audit"] = j.rows("SELECT action, count(*) AS n FROM audit_logs WHERE org_id=%s AND created_at > now() - interval '5 minutes' AND action LIKE ANY (ARRAY['%%read%%', '%%sweep%%', '%%tool%%', '%%connector%%']) GROUP BY 1", org)
    whole, down = seen["whole"], seen["zendesk_down"]
    notices = seen["notices"] = j.rows("SELECT user_id::text AS who, entity_id::text AS sweep, title, body, url FROM notifications WHERE org_id=%s AND entity_type='business_briefing'", org)
    of = lambda sweep: [(n["who"], n["title"]) for n in notices if n["sweep"] == sweep]  # noqa: E731
    j.check("who_asked_is_told_once_how_each_briefing_ended_and_nobody_else_is", of(whole["id"]) == of(down["id"]) == [(who["id"], "Your business briefing is ready")]
            and of(seen["after_a_failure"]["cut"]) == [(who["id"], "Your business briefing couldn't be finished")]
            and {n["url"] for n in notices} == {"/intelligence/briefing"} and not any(w in n["body"] for n in notices for w in ("Acme", "Deal", "$")), notices)
    figures = {m["id"]: m["value"] for m in whole["briefing"]["metrics"] if m["app"] in company}
    j.check("the_briefing_has_the_apps_own_figures_and_keeps_two_apps_apart", figures.get("hubspot:open_pipeline") == 80000 and figures.get("salesforce:open_pipeline") == 20000
            and figures.get("hubspot:won") == 1000 and figures.get("zendesk:new_tickets") == 14 and 100000 not in figures.values()
            and {"hubspot:late_deals", "hubspot:won", "hubspot:open_pipeline_differs", "zendesk:same_subject"} <= {f["id"] for f in whole["briefing"]["findings"]}, seen)
    j.check("asking_twice_starts_and_counts_one_analysis", all(x["codes"] == [202, 202] and x["same"] and x["after"][0]["n"] - x["before"][0]["n"] == 1 for x in (whole, down)), seen)
    j.check("the_analysis_says_which_app_it_reads_and_ends_in_time", {"HubSpot", "Salesforce", "Zendesk"} <= set(whole["reading"]) and whole["seconds"] < 30, whole)
    j.check("nothing_is_changed_in_an_app_and_no_model_is_called", all(x["before"][1:] == x["after"][1:] for x in (whole, down))
            and {m for _, m, path in whole["asked"] if "/search" not in path} == {"GET"}, seen)
    audit = {x["action"]: x["n"] for x in seen["audit"]}
    j.check("every_read_leaves_a_record_of_being_asked_and_how_it_ended", audit.get("tool.invoke.requested", 0) >= 6 and audit.get("tool.invoke.failed", 0) >= 1
            and audit["tool.invoke.requested"] == audit.get("tool.invoke.completed", 0) + audit.get("tool.invoke.failed", 0), seen)
    j.check("an_app_that_does_not_answer_is_named_and_the_rest_still_count", down["status"] == "partial" and any("Zendesk" in line and "incomplete" in line for line in down["briefing"]["summary"])
            and not any(m["app"] == "zendesk" for m in down["briefing"]["metrics"]) and any(m["app"] == "hubspot" for m in down["briefing"]["metrics"]), down)
    j.check("only_owners_and_admins_see_the_briefing", seen["member_asks"] == 403 and seen["member_sees"] == [None, "partial", False, False] and seen["stranger"] == 403, seen)
    redo = seen["after_a_failure"]
    j.check("an_analysis_that_was_cut_off_can_be_asked_for_again", redo["status"] == "failed" and redo["counted"] == 1 and redo["again"]["id"] != redo["cut"] and redo["again"]["status"] in ("completed", "partial")
            and redo["again"]["after"][0]["n"] - redo["again"]["before"][0]["n"] == 1, redo)
    made = seen["goal"]
    j.check("a_recommendation_becomes_a_goal_with_its_numbers_and_starts_nothing", made["saved"]["status"] == "draft" and made["accepted"] == "active" and made["before"] == made["after"]
            and (advice["baseline"], advice["target"]) == (1000, 5000) and '"start": 1000' in json.dumps(made["kept"]) and '"target": 5000' in json.dumps(made["kept"]), made)
    # The same, as people do it on the website.
    app(slow=1.5)
    was, paid, resting = role_of(case, case["reviewer"]), charged()["n"], still()
    role_of(case, case["reviewer"], "member")
    page = seen["page"] = j.browser(case, "briefing", "none")
    role_of(case, case["reviewer"], was)
    first = j.call("GET", "/api/intelligence/overview", who, org=org).json()["briefing"]
    offered = next(r for r in first["recommendations"] if r["finding_id"] == first["findings"][0]["id"])
    j.check("the_page_shows_the_briefing_being_read_then_what_it_says", page["asked"] == [202] and charged()["n"] == paid + 1 and "Reading again" in page["during"] and first["findings"][0]["title"] in page["briefing"]
            and all(a["label"] in page["briefing"] for x in first["coverage"]["areas"] for a in x["apps"]), page)
    j.check("its_first_advice_fills_in_the_goal_form_and_saves_nothing", page["goal"][0] == f"{offered['goal']['text']} within {offered['goal']['days']} days"
            and page["goal"][1] == offered["goal"]["metric"] and [float(v) for v in page["goal"][2:4]] == [offered["goal"]["baseline"], offered["goal"]["target"]] and still() == resting, page)
    j.check("a_member_is_told_who_the_briefing_is_for_and_sees_none_of_it", not any(f["title"] in page["member"] for f in first["findings"]), page)
    app(hubspot=[], salesforce=[], zendesk=[])


def refreshed(case: dict, result: dict, env: dict) -> None:
    """K1: a source is synced again by itself once an admin turns that on, and what changed is then found. The scheduler's own pass
    is run as it runs in the server; only the hour between two passes is skipped, by moving the last sync's time back."""
    who, org = case["requester"], case["org"]
    link = j.rows("SELECT id::text FROM connectors WHERE org_id=%s AND type='hubspot'", org)[0]["id"]
    python = lambda code: subprocess.run([sys.executable, "-c", code], cwd=j.ROOT / "backend", env=env, capture_output=True, text=True, **j.as_user("M2_API_USER")).stdout  # noqa: E731

    refresh = REFRESH.replace("HUBSPOT\"", f"{j.STUB}/hubspot\"")

    def hour_later() -> list[str]:
        put("UPDATE connectors SET last_sync_at=now()-interval '61 minutes', last_sync_id=NULL, config=config || jsonb_build_object('hubspot_last_synced_at', (now()-interval '61 minutes')::text) WHERE id=%s", link)
        ticks = json.loads(python(refresh).split("TICK ")[1])
        while "WORKED processed" in python(WORKER):
            pass
        return [status for status, connector in ticks if connector == link]

    found = lambda word: any(word in str(r.get("description")).lower() and r["entity_type"] == "document" and "/sources/" in r["url"]  # noqa: E731
                             for r in j.call("POST", "/api/search", who, org=org, body={"query": f'"{word}"'}).json()["results"])
    note = lambda n, text: j.http.post(f"{j.STUB}/hubspot/_note", json={"id": n, "properties": {"hs_note_body": text, "hs_lastmodifieddate": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}})  # noqa: E731
    choose = lambda every, person: j.call("PUT", f"/api/admin/knowledge/connectors/{link}/refresh", person, org=org, body={"every": every}, ok=None).status_code  # noqa: E731
    note("5", "Thistle rolls arrive by rail")
    seen = result["refreshed"] = {"unasked": [hour_later(), found("thistle")], "member": choose("1h", case["member"]) if "member" in case else None}
    seen["on"] = choose("1h", who)
    began = time.time()
    note("7", "Nutmeg tins travel by road")
    seen["new"] = [hour_later(), found("thistle"), found("nutmeg")]
    seen["new_in_chat"] = {**from_notes(case, who, "nutmeg"), "seconds_since_written": round(time.time() - began, 1)}
    note("6", "Juniper crates leave by canal")
    j.http.post(f"{j.STUB}/_m2/pace", json={"embed": 0})  # The service that turns text into vectors stops answering.
    page = lambda: j.rows("SELECT status, coalesce((request_payload->>'_tries')::int, 0) AS tries FROM rag_ingest_jobs WHERE org_id=%s AND external_id='hubspot:note:6' ORDER BY created_at DESC LIMIT 1", org)  # noqa: E731
    seen["outage"] = [hour_later(), found("juniper"), page()]
    j.http.post(f"{j.STUB}/_m2/pace", json={"embed": 0.01})
    put("UPDATE rag_ingest_jobs SET heartbeat_at=now()-interval '6 minutes', updated_at=now()-interval '6 minutes' WHERE org_id=%s AND status='running'", org)
    while "WORKED processed" in python(WORKER):
        pass
    seen["after_outage"] = [found("juniper"), page()]
    seen["before_the_change"] = from_notes(case, who, "clover")
    began = time.time()
    note("4", "Heather bales wait at dock nine")
    seen["changed"] = [hour_later(), found("heather"), found("clover")]
    seen["changed_in_chat"] = {**from_notes(case, who, "heather"), "seconds_since_written": round(time.time() - began, 1), "what_it_said_before": from_notes(case, who, "clover")}
    seen["same_hour"] = json.loads(python(refresh).split("TICK ")[1])
    seen["off"] = [choose("off", who), hour_later()]
    j.check("nothing_is_refreshed_until_an_admin_turns_it_on", seen["unasked"] == [[], False], seen)
    j.check("a_new_and_a_changed_note_are_found_after_a_refresh_nobody_asked_for_by_hand", seen["new"] == [["completed"], True, True] and seen["changed"] == [["completed"], True, False], seen)
    j.check("chat_answers_from_the_new_and_the_changed_note_and_how_long_that_took_is_kept", "Nutmeg tins travel by road" in seen["new_in_chat"]["said"]
            and "Clover bales" in seen["before_the_change"]["said"] and "Heather bales wait" in seen["changed_in_chat"]["said"]
            and "Clover bales" not in json.dumps(seen["changed_in_chat"]), seen)
    j.check("a_page_that_could_not_be_indexed_during_an_outage_is_indexed_after_it", seen["outage"] == [["completed"], False, [{"status": "running", "tries": 1}]]
            and seen["after_outage"][0] and seen["after_outage"][1][0]["status"] == "completed", seen)
    j.check("it_waits_for_its_hour_and_stops_when_turned_off", link not in str(seen["same_hour"]) and seen["off"] == [200, []], seen)


LIST_IT = """
import sys
from app.config import get_settings
from app.marketplace.marketplace3.outcome_pack_plays import outcome_pack_play_assets
from app.marketplace.seed_service import fetch_publisher_id, upsert_catalog_asset
from supabase import create_client
s = get_settings()
db = create_client(s.supabase_url, s.supabase_service_role_key)
asset = next(a for a in outcome_pack_play_assets() if a.slug == sys.argv[1])
print("LISTED", upsert_catalog_asset(db, fetch_publisher_id(db), asset, disposable_play_preview=True)["id"])
"""
CHECK_RESULTS = """
import asyncio, sys
from app.config import get_settings
import stripe
from app.connectors import hubspot, hubspot_oauth
from app.services.outcome_attribution_service import OutcomeAttributionService
from supabase import create_client
hubspot.HUBSPOT_API_BASE = "HUBSPOT"  # The stand-in, as the server has it.
hubspot_oauth.introspect_hubspot_access_token = lambda _token: {"hub_id": 1, "scopes": ["crm.objects.deals.read"], "expires_in": 1800}
s = get_settings()
db = create_client(s.supabase_url, s.supabase_service_role_key)
stripe.api_base = "STRIPE"
print("CHECKED", asyncio.run(OutcomeAttributionService(settings=s)._measure_play_results_due(db, sys.argv[1])))
"""
MOVE = "marketing_to_sales_move_budget"


def renewals(result: dict) -> None:
    """Who is due to renew, kept with a briefing, and the same customers counted again once their dates have passed. Asked for and worked through
    as anyone's briefing is. Only the 35 days between the two are skipped, by moving the first briefing's dates back; billing then says what happened."""
    owner, org = j.person("owner"), str(uuid4())
    put("INSERT INTO organizations (id, name, slug) VALUES (%s, 'Synthetic renewals', %s)", org, f"renew-{org[:8]}")
    put("INSERT INTO environments (org_id, name, is_active) VALUES (%s, 'production', true)", org)
    put("INSERT INTO org_billing (org_id, plan_code) VALUES (%s, 'command') ON CONFLICT (org_id) DO UPDATE SET plan_code='command'", org)
    put("INSERT INTO organization_members (org_id, user_id, role) VALUES (%s, %s, 'owner')", org, owner["id"])
    for app, config, secrets in (("stripe", {}, {"secret_key": "synthetic"}), ("zendesk", {"subdomain": "synthetic"}, {"email": "desk@example.test", "api_token": "synthetic"}),
                                 ("odoo", {"odoo_url": f"{j.STUB}/odoo", "database": "synthetic"}, {"username": "desk@example.test", "api_key": "synthetic"})):
        link = str(uuid4())
        put("INSERT INTO connectors (id, org_id, name, type, status, environment, config) VALUES (%s, %s, %s, %s, 'inactive', 'production', %s)", link, org, app, app, json.dumps(config))
        for key, value in secrets.items():
            j.call("POST", f"/api/connectors/{link}/secrets", owner, org=org, body={"key_name": key, "value": value})
        put("UPDATE connectors SET status='active' WHERE id=%s", link)
    now = time.time()
    at = lambda days: int(now + days * 86400)  # noqa: E731

    def plan(name: str, due: float, status: str = "active", **more) -> dict:
        return {"id": f"sub_{name}", "object": "subscription", "status": status, "currency": "usd", "created": at(-700), "start_date": at(-700), "cancel_at_period_end": False,
                "customer": {"id": f"cus_{name}", "object": "customer", "name": f"{name.title()} Ltd", "email": f"billing@{name}.example"},
                "items": {"object": "list", "has_more": False, "data": [{"id": f"si_{name}", "object": "subscription_item", "quantity": 1, "price": {"id": "p", "object": "price", "unit_amount": 50000},
                                                                         "current_period_start": at(due - 365), "current_period_end": at(due)}]}, **more}

    def orders(*each) -> dict:
        """Number, promised in days, its delivery's state, when it left, what is in it, and how many."""
        when = lambda days: days if days is False else datetime.fromtimestamp(at(days), timezone.utc).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
        return {"sale.order": [{"id": n, "name": f"S{n}", "partner_id": [n, f"Customer {n}"], "amount_total": 100, "currency_id": [1, "USD"], "state": "sale", "date_order": when(-50), "commitment_date": when(promised), "picking_ids": [n]} for n, promised, *_ in each],
                "sale.order.line": [{"id": n, "order_id": [n, f"S{n}"], "product_id": [1, "Desk"], "product_uom_qty": many, "qty_delivered": many if state == "done" else 0, "qty_delivered_method": "stock_move"} for n, _, state, _, many in each],
                "stock.picking": [{"id": n, "name": f"OUT{n}", "state": state, "scheduled_date": when(promised), "date_done": when(sent), "location_id": [8, "Stock"], "company_id": [1, "Synthetic"], "picking_type_code": "outgoing"} for n, promised, state, sent, _ in each],
                # Five on the shelf with three set aside, and ten that are a customer's own.
                "stock.quant": [{"id": n, "product_id": [1, "Desk"], "product_uom_id": [1, "Units"], "location_id": [9, "WH/Stock/Shelf"], "location_id.usage": "internal", "company_id": [1, "Synthetic"], "owner_id": whose, "quantity": many, "reserved_quantity": aside}
                                for n, whose, many, aside in ((1, False, 5, 3), (2, [4, "Customer 4"], 10, 0))],
                "stock.move": [{"id": n, "picking_id": [n, "OUT"], "product_id": [1, "Desk"], "product_uom_qty": many, "product_uom": [1, "Units"], "state": state} for n, _, state, _, many in each]}

    app = lambda plans, bills=(), **there: j.http.post(f"{j.STUB}/_m2/business", json={  # noqa: E731
        "hubspot": [], "salesforce": [], "stripe": {"subscriptions": plans, "invoices": list(bills)}, "down": [], "slow": 0,
        "zendesk": [{"id": 1, "subject": "Cannot export", "created_at": (datetime.now(timezone.utc) - timedelta(days=12)).isoformat(), "status": "open", "requester_id": 5}],
        "people": [{"id": 5, "email": "someone@fern.example"}], **there})

    def briefed() -> dict:
        sweep = j.call("POST", "/api/intelligence/overview/sweeps", owner, org=org, body={}, ok=(202,)).json()["sweep"]["id"]
        ended = j.until("the briefing", 90, lambda: next((r["status"] for r in j.rows("SELECT status FROM intelligence_overview_sweeps WHERE id=%s", sweep) if r["status"] not in ("queued", "running")), None), 0.3)
        return {"id": sweep, "status": ended, **j.call("GET", "/api/intelligence/overview", owner, org=org).json()["briefing"]}

    app([plan("aster", 6, cancel_at_period_end=True), plan("birch", 9), plan("cedar", 12), plan("fern", 15), plan("maple", 20, customer={"id": "cus_maple", "object": "customer", "name": None, "email": "someone@maple.example"}), plan("olive", 90), plan("poppy", 8, "trialing", trial_end=at(8))],
        [{"id": "in_1", "object": "invoice", "number": "INV-1", "status": "open", "currency": "usd", "amount_remaining": 50000, "total": 50000, "customer": "cus_birch", "customer_name": "Birch Ltd", "created": at(-40), "due_date": at(-10)}],
        odoo=orders((1, 3, "confirmed", False, 2), (2, 25, "assigned", False, 2), (3, 10, "assigned", False, 1)))
    seen = result["renewals"] = {"first": briefed()}
    asked = j.http.get(f"{j.STUB}/_m2/business").json()["asked"]
    kept = j.rows("SELECT results FROM intelligence_overview_sweeps WHERE id=%s", seen["first"]["id"])[0]["results"]
    seen["address_kept"] = ".example" in json.dumps(kept)
    earlier = lambda text: (datetime.fromisoformat(text) - timedelta(days=38)).isoformat()  # noqa: E731
    orders_block = kept["briefing"]["deliveries"]
    orders_block |= {"from": earlier(orders_block["from"]), "to": earlier(orders_block["to"]), "due": [{**d, "due": earlier(d["due"])} for d in orders_block["due"]]}
    block = kept["briefing"]["renewals"]
    block |= {"from": earlier(block["from"]), "to": earlier(block["to"]), "due": [{**d, "due": earlier(d["due"]), "plans": [{**p, "due": earlier(p["due"])} for p in d["plans"]]} for d in block["due"]]}
    put("UPDATE intelligence_overview_sweeps SET results=%s, created_at=created_at - interval '38 days' WHERE id=%s", json.dumps(kept), seen["first"]["id"])
    # Aster ended. Birch and Cedar began a new year on their dates. Fern hasn't paid. Maple's date was only moved.
    app([plan("aster", -32, "canceled", ended_at=at(-32)), plan("birch", -29 + 365), plan("cedar", -26 + 365), plan("fern", -23 + 365, "past_due"), plan("maple", 40), plan("olive", 55)],
        odoo=orders((1, -35, "done", -36, 2), (2, 20, "done", -2, 2), (3, -28, "done", -23, 1)))  # The second one's date was moved, and it left long after the first.
    seen["later"] = briefed()
    app([], down=["stripe", "odoo"])
    seen["billing_silent"] = briefed()
    app([], zendesk=[], people=[])
    first, later = seen["first"], seen["later"]
    due = {d["id"]: d["reasons"] for d in first["renewals"]["due"]}
    figure = lambda b, key: next((m["value"] for m in b["metrics"] if m["id"] == f"stripe:{key}"), None)  # noqa: E731
    advice = next((r for r in first["recommendations"] if r["id"] == "stripe:renewals_at_risk"), {})
    j.check("who_is_due_to_renew_and_what_stands_in_the_way_comes_from_the_apps", due == {"cus_aster": ["leaving"], "cus_birch": ["unpaid"], "cus_cedar": [], "cus_fern": ["waiting"], "cus_maple": []}
            and figure(first, "renewals_due") == 5 and (advice.get("goal") or {}).get("target") == 4, [due, advice])
    j.check("customers_addresses_are_used_to_match_and_not_kept", seen["address_kept"] is False and {m for name, m, _ in asked if name in ("stripe", "zendesk")} == {"GET"}, asked)
    j.check("the_same_customers_are_counted_again_after_their_dates", {k: later["renewals"]["last"][k] for k in ("renewed", "ended", "pending", "unknown", "total", "how")}
            == {"renewed": 2, "ended": 1, "pending": 1, "unknown": 1, "total": 5, "how": "same_customers"} and figure(later, "renewed") == 0.4, later["renewals"]["last"])
    to_send = first["deliveries"]
    j.check("promised_orders_that_may_be_late_are_named_with_what_could_be_done", {d["id"]: d["reasons"] for d in to_send["due"]} == {"1": ["stock"], "2": [], "3": []} and next(m["value"] for m in first["metrics"] if m["id"] == "odoo:orders_due") == 3
            and [(s["name"], s["goods"]) for s in to_send["free"]] == [("S1", [{"product": "Desk", "quantity": 2, "at": "WH/Stock/Shelf", "at_most": False}])] and not to_send["moves"] and to_send["first"] == "free_stock" and {verb for name, verb, _ in asked if name == "odoo"} == {"search_read"}, to_send)
    j.check("an_order_is_late_by_the_date_first_promised_though_it_was_moved", {k: later["deliveries"]["last"][k] for k in ("in_time", "late", "counted", "how")}
            == {"in_time": 1, "late": 2, "counted": 3, "how": "same_orders"}, later["deliveries"]["last"])
    j.check("renewals_are_not_guessed_when_billing_does_not_answer", seen["billing_silent"]["status"] == "partial" and seen["billing_silent"]["renewals"]["state"] == "couldnt_check"
            and figure(seen["billing_silent"], "renewed") is None and seen["billing_silent"]["deliveries"]["state"] == "couldnt_check" and any("Stripe subscriptions couldn't be read" in x for x in seen["billing_silent"]["limits"]), seen["billing_silent"])


def followed_up_renewal(result: dict, stack) -> None:
    """A briefing's follow-up with a customer, from the suggestion to the renewal: started for one customer, approved or refused, asked for in the CRM,
    counted by billing after the date, and weighed in a later briefing once five are known. The server is killed while one waits, and access is taken away while another does. Only the days until then are skipped, by moving what the run recorded back."""
    owner, other, member = j.person("owner"), j.person("approver"), j.person("plain")
    org, play = str(uuid4()), "renewals_follow_up"
    put("INSERT INTO organizations (id, name, slug) VALUES (%s, 'Synthetic follow-ups', %s)", org, f"follow-{org[:8]}")
    put("INSERT INTO environments (org_id, name, is_active) VALUES (%s, 'production', true)", org)
    put("INSERT INTO org_billing (org_id, plan_code) VALUES (%s, 'command') ON CONFLICT (org_id) DO UPDATE SET plan_code='command'", org)
    for who, role in ((owner, "owner"), (other, "admin"), (member, "member")):
        put("INSERT INTO organization_members (org_id, user_id, role) VALUES (%s, %s, %s)", org, who["id"], role)
    links = {}
    for app, secrets in (("stripe", {"secret_key": "synthetic"}), ("hubspot", {"oauth_tokens": json.dumps({"access_token": "synthetic", "refresh_token": "synthetic", "expires_at": int(time.time()) + 86400})})):
        links[app] = link = str(uuid4())
        put("INSERT INTO connectors (id, org_id, name, type, status, environment, config) VALUES (%s, %s, %s, %s, 'inactive', 'production', '{}')", link, org, app, app)
        for key, value in secrets.items():
            j.call("POST", f"/api/connectors/{link}/secrets", owner, org=org, body={"key_name": key, "value": value})
        put("UPDATE connectors SET status='active' WHERE id=%s", link)
    now = time.time()
    at = lambda days: int(now + days * 86400)  # noqa: E731

    def plan(name: str, due: float, status: str = "active", **more) -> dict:
        return {"id": f"sub_{name}", "object": "subscription", "status": status, "currency": "usd", "created": at(-700), "start_date": at(-700), "cancel_at_period_end": False,
                "customer": {"id": f"cus_{name}", "object": "customer", "name": f"{name.title()} Ltd", "email": f"billing@{name}.example"},
                "items": {"object": "list", "has_more": False, "data": [{"id": f"si_{name}", "object": "subscription_item", "quantity": 1, "price": {"id": "p", "object": "price", "unit_amount": 50000},
                                                                         "current_period_start": at(due - 365), "current_period_end": at(due)}]}, **more}

    app = lambda plans: j.http.post(f"{j.STUB}/_m2/business", json={"hubspot": [], "salesforce": [], "zendesk": [], "people": [], "stripe": {"subscriptions": plans, "invoices": []}, "down": [], "slow": 0})  # noqa: E731
    firm = lambda n, name, owner_id: {"id": str(n), "properties": {"name": f"{name.title()} Ltd", "domain": f"{name}.example", "hubspot_owner_id": owner_id}}  # noqa: E731
    # Nobody looks after Cedar, and two companies have Fern's address.
    j.http.post(f"{j.STUB}/hubspot/_companies", json={"companies": [firm(1, "aster", "51"), firm(2, "birch", "52"), firm(3, "cedar", None), firm(4, "fern", "54"), firm(5, "fern", "55")]})
    app([plan(name, due, "past_due") for name, due in (("cedar", 4), ("fern", 5), ("aster", 6), ("birch", 9))] + [plan("maple", 12, cancel_at_period_end=True)])
    tasks = lambda: j.http.get(f"{j.STUB}/hubspot/_state").json()["tasks"]  # noqa: E731
    python = lambda code, arg: subprocess.run([sys.executable, "-c", code, arg], cwd=j.ROOT / "backend", env=stack.env, capture_output=True, text=True, **j.as_user("M2_API_USER"))  # noqa: E731
    said = lambda done, word: done.stdout.split(word)[1].strip() if word in done.stdout else j.until(f"{word}: {done.stderr[-1500:]}", 0, lambda: None)  # noqa: E731
    checked = lambda: said(python(CHECK_RESULTS.replace("HUBSPOT\"", f"{j.STUB}/hubspot\"").replace("STRIPE\"", f"{j.STUB}/stripe\""), org), "CHECKED")  # noqa: E731

    def offered() -> dict | None:
        briefing = j.call("GET", "/api/intelligence/overview", owner, org=org).json()["briefing"]
        return next((r.get("start") for r in briefing["recommendations"] if r["id"] == "stripe:renewals_at_risk"), None)

    def start(item: str | None, who: dict = owner, briefing: str | None = None):
        return j.call("POST", f"/api/plays/{play}/runs", who, org=org, ok=None, body={"installationId": setup, "briefingId": briefing or sweep, **({"briefingItem": item} if item else {})})

    def decided(run: str, decision: str, meanwhile=None) -> dict:
        if j.rows("SELECT status FROM workflow_runs WHERE id=%s", run)[0]["status"] == "pending_approval":
            j.call("POST", f"/api/approvals/{run}/approve", other, org=org, body={})
        shown = j.until("the approval step", 90, lambda: next((r["w"] for r in j.rows(
            "SELECT status, parameters->'approval_context'->'proposed_writes' AS w FROM workflow_runs WHERE id=%s", run) if r["status"] in ("awaiting_approval", *ENDED)), None), 1)
        before = len(tasks())
        if meanwhile:
            meanwhile()
        said = j.call("POST", f"/api/workflows/runs/{run}/resume", other, org=org, ok=None, body={"decision": decision})
        if said.status_code == 403:
            return {"refused": said.json().get("detail"), "after": len(tasks()), "ended": j.rows("SELECT status FROM workflow_runs WHERE id=%s", run)[0]["status"]}
        assert said.status_code == 200, said.text
        ended = j.until("the run to end", 90, lambda: next((r["status"] for r in j.rows("SELECT status FROM workflow_runs WHERE id=%s", run) if r["status"] in ENDED), None), 1)
        return {"shown": shown, "before": before, "after": len(tasks()), "ended": ended}

    results = lambda: j.rows("SELECT workflow_run_id::text AS run, metadata->>'verification_state' AS state, metadata->'source_records' AS records FROM intelligence_outcome_events "  # noqa: E731
                             "WHERE org_id=%s AND outcome_event='play_business_result' ORDER BY created_at", org)
    slug = f"customer-success-play-{play}"
    said(python(LIST_IT, slug), "LISTED")

    def briefed() -> tuple[str, dict]:
        made = j.call("POST", "/api/intelligence/overview/sweeps", owner, org=org, body={}, ok=(202,)).json()["sweep"]["id"]
        j.until("the briefing", 90, lambda: j.rows("SELECT 1 FROM intelligence_overview_sweeps WHERE id=%s AND status IN ('completed', 'partial')", made), 0.3)
        return made, j.rows("SELECT results FROM intelligence_overview_sweeps WHERE id=%s", made)[0]["results"]["briefing"]["renewals"]

    def two_weeks_pass(name: str, due: float) -> None:
        """Asked for 14 days ago, and the date has gone by. Once for each: by its own record."""
        day = datetime.fromtimestamp(at(due), timezone.utc)
        put("""UPDATE intelligence_outcome_events SET created_at = created_at - interval '14 days', metadata = replace(replace(metadata::text, %s, %s), %s, %s)::jsonb
               WHERE org_id=%s AND outcome_event='play_business_result' AND metadata::text LIKE %s""",
            day.isoformat(), (day - timedelta(days=14)).isoformat(), f"sub_{name}:{day:%Y-%m-%d}", f"sub_{name}:{day - timedelta(days=14):%Y-%m-%d}", org, f"%sub_{name}:%")

    assert j.call("PATCH", "/api/settings/workspace", owner, org=org, body={"privateOutcomeOptIn": True}).json()["workspace"]["privateOutcomeOptIn"] is True
    sweep, _ = briefed()
    seen = result["followed_up_renewal"] = {"before_setup": offered()}
    kept = j.rows("SELECT results FROM intelligence_overview_sweeps WHERE id=%s", sweep)[0]["results"]
    seen["companies"] = {d["id"]: (d.get("company") or {}).get("owner") for d in kept["briefing"]["renewals"]["due"]}
    seen["address_kept"] = ".example" in json.dumps(kept)
    j.call("POST", f"/api/marketplace/assets/{slug}/install", owner, org=org, body={})
    setup = j.call("PUT", f"/api/plays/{play}/installation", owner, org=org, body={"playVersion": "1", "operatingMode": "ACT WITH APPROVAL"}).json()["installation"]["id"]
    bound = j.call("GET", f"/api/plays/{play}/workflow-bindings", owner, org=org).json()["workflowBindings"][0]["workflowId"]
    seen["first_offer"] = offered()
    seen["refused_starts"] = [start(None).status_code, start("sub_cedar").status_code, start("sub_maple").status_code, start("sub_aster", briefing=str(uuid4())).status_code, start("sub_aster", member).status_code,
                              j.call("POST", "/api/workflows/execute", owner, org=org, ok=None, body={"workflow_id": bound, "parameters": {"SUBSCRIPTION_ID": "sub_aster"}}).status_code]
    with ThreadPoolExecutor(2) as both:
        pair = list(both.map(lambda _: start("sub_aster"), range(2)))
    aster = next(r for r in pair if r.status_code == 200).json()["workflowRuns"][0]["runId"]
    seen["asked_twice"] = [sorted(r.status_code for r in pair), start("sub_aster").status_code]
    seen["one_at_a_time"] = [offered(), start("sub_birch").json().get("detail")]
    seen["approved"] = decided(aster, "approved")
    seen["second_offer"] = offered()
    birch = start("sub_birch").json()["workflowRuns"][0]["runId"]
    seen["refused"] = decided(birch, "rejected")
    seen["task"] = tasks()
    seen["recorded"] = j.until("the follow-up to be recorded", 60, results, 1)
    seen["too_early"] = [checked(), [r["state"] for r in results()]]
    two_weeks_pass("aster", 6)  # Due 8 days ago, and the new period began that day.
    app([plan("aster", -8 + 365)])
    seen["checked"] = [checked(), results(), checked(), len(results())]
    # Four more, whose customers then left. Another customer needs a look before and after that is known.
    four = ("elm", "gorse", "hazel", "larch")
    j.http.post(f"{j.STUB}/hubspot/_companies", json={"companies": [firm(n, name, str(50 + n)) for n, name in enumerate((*four, "rowan"), 11)]})
    app([plan(name, 6, "past_due") for name in (*four, "rowan")] + [plan("maple", 12, cancel_at_period_end=True)])
    sweep, _ = briefed()

    def killed() -> None:
        stack.kill()
        stack.start()

    def role(who: dict, now_: str) -> None:
        one, = [m for m in j.call("GET", "/api/org/members", owner, org=org).json()["members"] if m["user_id"] == who["id"]]
        j.call("PATCH", f"/api/org/members/{one['id']}", owner, org=org, body={"role": now_})

    linked = lambda state: put("UPDATE connectors SET status=%s WHERE id=%s", state, links["hubspot"])  # noqa: E731
    seen["four"], made = [], len(tasks())
    for name in four:
        begun = start(f"sub_{name}").json()
        seen["four"].append(decided(begun["workflowRuns"][0]["runId"], "approved", killed if name == "elm" else None)["ended"])
    seen["tasks_after_the_kill"] = len(tasks()) - made
    # Rowan's waits while the approver is made a viewer, and then while the CRM is disconnected. Each time nothing may be sent.
    rowan = start("sub_rowan").json()["workflowRuns"][0]["runId"]
    seen["made_a_viewer"] = decided(rowan, "approved", lambda: role(other, "viewer"))
    role(other, "admin")
    seen["disconnected"] = decided(rowan, "approved", lambda: linked("inactive"))
    linked("active")
    seen["why"] = j.rows("SELECT error_code, error_message FROM workflow_steps WHERE run_id=%s AND step_id='create-follow-up'", rowan)[0]
    seen["asked_again"] = [offered()]
    sweep, _ = briefed()
    seen["asked_again"].append(offered())
    j.until("the four to be recorded", 60, lambda: len({r["run"] for r in results()}) == 5, 1)
    for name in four:
        two_weeks_pass(name, 6)
    gone = [plan(name, -8, "canceled", ended_at=at(-8), canceled_at=at(-8)) for name in four]
    app([*gone, plan("rowan", 7, "past_due"), plan("maple", 12, cancel_at_period_end=True)])
    weighed = lambda told: {"first": told["first"], "options": told["options"], "ranker": next(m for m in told["models"] if m["name"] == "recommendation_ranker"), "said": told["text"], "way": offered()}  # noqa: E731
    seen["before"] = weighed(briefed()[1])
    seen["four_checked"] = [checked(), [r["state"] for r in results() if r["state"] != "ACTIONED"], checked()]
    seen["learned"] = j.rows("SELECT outcome_event, count(*) AS n FROM intelligence_outcome_events WHERE org_id=%s AND task_type='play_business_result' GROUP BY 1 ORDER BY 1", org)
    seen["after"] = weighed(briefed()[1])
    app([])
    told = next((w for w in seen["approved"]["shown"] or []), {"arguments": {}})["arguments"]
    (task,) = seen["task"] if len(seen["task"]) == 1 else ({"properties": {}, "associations": {"companies": {"results": [{"id": None}]}}},)
    j.check("a_follow_up_is_offered_only_for_a_customer_with_one_company_and_an_owner", seen["companies"] == {"cus_cedar": False, "cus_fern": None, "cus_aster": True, "cus_birch": True, "cus_maple": None}
            and seen["address_kept"] is False and seen["before_setup"] == {"listing": slug} and seen["first_offer"] == {"play": play, "item": "sub_aster", "about": "Aster Ltd"}
            and seen["second_offer"] == {"play": play, "item": "sub_birch", "about": "Birch Ltd"}, seen)
    j.check("the_next_one_waits_for_the_first", seen["one_at_a_time"] == [{"waiting": "Another follow-up is waiting for approval. One with Birch Ltd can be asked for after it."}, seen["one_at_a_time"][0]["waiting"]], seen["one_at_a_time"])
    j.check("a_follow_up_starts_once_from_its_briefing_and_by_an_admin", seen["refused_starts"] == [422, 422, 422, 422, 403, 422] and seen["asked_twice"] == [[200, 422], 422], [seen["refused_starts"], seen["asked_twice"]])
    j.check("a_refused_follow_up_asks_nobody", seen["refused"]["ended"] == "failed" and (seen["refused"]["before"], seen["refused"]["after"]) == (1, 1) and birch not in str(seen["checked"]), seen["refused"])
    j.check("the_approver_sees_the_exact_task_and_it_is_made_once", seen["approved"]["ended"] == "completed" and len(seen["approved"]["shown"]) == 1 and len(seen["task"]) == 1
            and [told.get(k) for k in ("company_id", "owner_id", "connector_id")] == ["1", "51", links["hubspot"]] and task["associations"]["companies"]["results"][0]["id"] == "1"
            and [task["properties"][k] for k in ("hs_task_subject", "hs_task_body", "hs_timestamp", "hubspot_owner_id")] == [told[k] for k in ("subject", "body", "due_at", "owner_id")] and "Aster Ltd" in told["subject"], [seen["approved"], seen["task"]])
    final = [r for r in seen["checked"][1] if r["state"] != "ACTIONED"]
    j.check("it_counts_when_billing_shows_the_renewal_and_once", seen["too_early"][1] == ["ACTIONED"] and [(r["run"], r["state"]) for r in final] == [(aster, "VERIFIED SUCCESS")]
            and final[0]["records"][0]["system"] == "stripe" and seen["checked"][2] == "0" and seen["checked"][3] == len(seen["checked"][1]), [seen["too_early"], seen["checked"]])
    j.check("customers_who_left_count_against_it_and_each_result_is_learned_once", seen["four"] == ["completed"] * 4 and sorted(seen["four_checked"][1]) == ["VERIFIED FAILURE"] * 4 + ["VERIFIED SUCCESS"]
            and seen["four_checked"][2] == "0" and sorted(r["n"] for r in seen["learned"]) == [1, 4], [seen["four"], seen["four_checked"], seen["learned"]])
    j.check("one_that_waits_while_the_server_is_killed_is_made_once", seen["four"][0] == "completed" and seen["tasks_after_the_kill"] == 4, seen["tasks_after_the_kill"])
    j.check("access_taken_away_while_one_waits_stops_it_and_it_can_be_asked_for_again", seen["made_a_viewer"]["ended"] == "awaiting_approval" and seen["made_a_viewer"]["refused"]
            and seen["disconnected"]["ended"] == "failed" and seen["disconnected"]["before"] == seen["disconnected"]["after"] == seen["made_a_viewer"]["after"]
            and rowan not in str(results()) and seen["why"]["error_code"] == "connector_not_connected" and "Reconnect the app" in seen["why"]["error_message"]
            and "Refresh the briefing" in seen["asked_again"][0]["waiting"] and seen["asked_again"][1].get("item") == "sub_rowan", [seen["made_a_viewer"], seen["disconnected"], seen["why"], seen["asked_again"]])
    j.check("checked_renewals_change_what_a_later_briefing_puts_first_and_it_says_so", seen["before"]["first"] == "follow_up" and seen["before"]["ranker"]["changed"] is False and seen["before"]["way"]["item"] == "sub_rowan"
            and seen["after"]["first"] not in (None, "follow_up") and seen["after"]["ranker"]["changed"] is True and seen["after"]["options"] == seen["before"]["options"]
            and "Earlier results here, checked in billing, had a say in what is put first. 1 of 5 renewed after a follow-up." in seen["after"]["said"] and seen["after"]["way"] == seen["before"]["way"], [seen["before"], seen["after"]])


def brought_forward(result: dict, env: dict) -> None:
    """A briefing's earlier date for one delivery, from the suggestion to the order leaving: started for one order, approved or refused, changed once in the order
    system, refused when the order had changed, settled when the answer was lost, and counted by when the order left. Only the days until then are skipped."""
    owner, other, member = j.person("owner"), j.person("approver"), j.person("plain")
    org, link, play = str(uuid4()), str(uuid4()), "deliveries_plan_earlier"
    put("INSERT INTO organizations (id, name, slug) VALUES (%s, 'Synthetic deliveries', %s)", org, f"deliver-{org[:8]}")
    put("INSERT INTO environments (org_id, name, is_active) VALUES (%s, 'production', true)", org)
    put("INSERT INTO org_billing (org_id, plan_code) VALUES (%s, 'command') ON CONFLICT (org_id) DO UPDATE SET plan_code='command'", org)
    for who, role in ((owner, "owner"), (other, "admin"), (member, "member")):
        own = j.workspace(who)["id"]  # The website may open the workspace each got by signing up first.
        put("INSERT INTO organization_members (org_id, user_id, role) VALUES (%s, %s, %s)", org, who["id"], role)
        for each in (own, org):
            j.call("POST", "/api/onboarding/skip", who, org=each, ok=None)
    put("INSERT INTO connectors (id, org_id, name, type, status, environment, config) VALUES (%s, %s, 'odoo', 'odoo', 'inactive', 'production', %s)", link, org, json.dumps({"odoo_url": f"{j.STUB}/odoo", "database": "synthetic"}))
    for key, value in (("username", "desk@example.test"), ("api_key", "synthetic")):
        j.call("POST", f"/api/connectors/{link}/secrets", owner, org=org, body={"key_name": key, "value": value})
    put("UPDATE connectors SET status='active' WHERE id=%s", link)
    now = time.time()
    day = lambda days: datetime.fromtimestamp(int(now + days * 86400), timezone.utc)  # noqa: E731
    when = lambda days: days if days is False else day(days).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731

    def orders(*each, **more) -> None:
        """Number, promised in days, its delivery's state, when it's planned, and when it left."""
        sent = lambda state: 2 if state == "done" else 0  # noqa: E731
        j.http.post(f"{j.STUB}/_m2/business", json={"hubspot": [], "salesforce": [], "zendesk": [], "people": [], "stripe": {"subscriptions": [], "invoices": []}, "down": [], "slow": 0, "written": [], **more, "odoo": {
            "sale.order": [{"id": n, "name": f"S{n}", "partner_id": [n, f"Customer {n}"], "amount_total": 100, "currency_id": [1, "USD"], "state": "sale", "date_order": when(-50), "commitment_date": when(promised), "picking_ids": [n]} for n, promised, *_ in each],
            "sale.order.line": [{"id": n, "order_id": [n, f"S{n}"], "product_id": [1, "Desk"], "product_uom_qty": 2, "qty_delivered": sent(state), "qty_delivered_method": "stock_move"} for n, _, state, *_ in each],
            "stock.picking": [{"id": n, "name": f"OUT{n}", "state": state, "scheduled_date": when(planned), "date_done": when(left), "location_id": [8, "Stock"], "company_id": [1, "Synthetic"], "picking_type_code": "outgoing", "priority": "0"} for n, _, state, planned, left in each],
            "stock.move": [{"id": n, "picking_id": [n, "OUT"], "product_id": [1, "Desk"], "product_uom_qty": 2, "product_uom": [1, "Units"], "state": state} for n, _, state, *_ in each],
            "stock.quant": []}})

    held = lambda: j.http.get(f"{j.STUB}/_m2/business").json()  # noqa: E731
    python = lambda code, arg: subprocess.run([sys.executable, "-c", code, arg], cwd=j.ROOT / "backend", env=env, capture_output=True, text=True, **j.as_user("M2_API_USER"))  # noqa: E731
    said = lambda done, word: done.stdout.split(word)[1].strip() if word in done.stdout else j.until(f"{word}: {done.stderr[-1500:]}", 0, lambda: None)  # noqa: E731
    checked = lambda: said(python(CHECK_RESULTS.replace("HUBSPOT\"", f"{j.STUB}/hubspot\"").replace("STRIPE\"", f"{j.STUB}/stripe\""), org), "CHECKED")  # noqa: E731
    results = lambda: j.rows("SELECT workflow_run_id::text AS run, metadata->>'verification_state' AS state, metadata->'source_records' AS records FROM intelligence_outcome_events "  # noqa: E731
                             "WHERE org_id=%s AND outcome_event='play_business_result' ORDER BY created_at", org)

    def offered() -> dict | None:
        briefing = j.call("GET", "/api/intelligence/overview", owner, org=org).json()["briefing"]
        return next((r.get("start") for r in briefing["recommendations"] if r["id"] == "odoo:orders_at_risk"), None)

    def briefed() -> tuple[str, dict]:
        made = j.call("POST", "/api/intelligence/overview/sweeps", owner, org=org, body={}, ok=(202,)).json()["sweep"]["id"]
        j.until("the briefing", 90, lambda: j.rows("SELECT 1 FROM intelligence_overview_sweeps WHERE id=%s AND status IN ('completed', 'partial')", made), 0.3)
        return made, j.rows("SELECT results FROM intelligence_overview_sweeps WHERE id=%s", made)[0]["results"]["briefing"]["deliveries"]

    def start(n: int | None, who: dict = owner, briefing: str | None = None):
        return j.call("POST", f"/api/plays/{play}/runs", who, org=org, ok=None, body={"installationId": setup, "briefingId": briefing or sweep, **({"briefingItem": f"{link}:{n}"} if n else {})})

    def decided(run: str, decision: str, meanwhile: Callable[[], None] = lambda: None) -> dict:
        j.call("POST", f"/api/approvals/{run}/approve", other, org=org, body={})
        shown = j.until("the approval step", 90, lambda: next((r["w"] for r in j.rows(
            "SELECT status, parameters->'approval_context'->'proposed_writes' AS w FROM workflow_runs WHERE id=%s", run) if r["status"] in ("awaiting_approval", *ENDED)), None), 1)
        meanwhile()
        before = len(held().get("written", []))
        j.call("POST", f"/api/workflows/runs/{run}/resume", other, org=org, body={"decision": decision})
        ended = j.until("the run to end", 90, lambda: next((r["status"] for r in j.rows("SELECT status FROM workflow_runs WHERE id=%s", run) if r["status"] in ENDED), None), 1)
        return {"shown": shown, "sent": held().get("written", [])[before:], "ended": ended, "committed": j.rows("SELECT count(*) AS n FROM write_invoke_idempotency WHERE authority_run_id=%s AND dispatch_committed_at IS NOT NULL", run)[0]["n"], "steps": j.rows("SELECT step_id, status, error_code FROM workflow_steps WHERE run_id=%s ORDER BY step_index", run)}

    slug = f"customer-success-play-{play}"
    said(python(LIST_IT, slug), "LISTED")
    first = [(1, 6, "assigned", 10, False), (2, 8, "assigned", 12, False), (3, 12, "assigned", 16, False), (4, 3, "confirmed", 3, False), (5, 14, "assigned", 18, False)]
    orders(*first)
    sweep, told = briefed()
    seen = result["brought_forward"] = {"told": {d["id"]: [d["reasons"], "bring" in d] for d in told["due"]}, "first": told["first"], "before_setup": offered()}
    j.call("POST", f"/api/marketplace/assets/{slug}/install", owner, org=org, body={})
    setup = j.call("PUT", f"/api/plays/{play}/installation", owner, org=org, body={"playVersion": "1", "operatingMode": "ACT WITH APPROVAL"}).json()["installation"]["id"]
    bound = j.call("GET", f"/api/plays/{play}/workflow-bindings", owner, org=org).json()["workflowBindings"][0]["workflowId"]
    seen["first_offer"] = offered()
    seen["refused_starts"] = [start(None).status_code, start(4).status_code, start(1, briefing=str(uuid4())).status_code, start(1, member).status_code,
                              j.call("POST", "/api/workflows/execute", owner, org=org, ok=None, body={"workflow_id": bound, "parameters": {"ORDER_ID": "1"}}).status_code]
    # On the website: the owner makes the advice a goal, and asks for the first one.
    case = {"org": org, "orgName": "Synthetic deliveries", "goal": "", "requester": owner, "reviewer": other}
    seen["page"] = j.browser(case, "advice", "none")
    one, case["goal"] = seen["page"]["run"], seen["page"]["goal"]
    seen["asked_twice"] = [start(1).status_code, start(2).json().get("detail")]
    seen["approved"] = decided(one, "approved")
    with ThreadPoolExecutor(2) as both:
        pair = list(both.map(lambda _: start(2), range(2)))
    seen["asked_twice"].append(sorted(r.status_code for r in pair))
    seen["refused"] = decided(next(r for r in pair if r.status_code == 200).json()["workflowRuns"][0]["runId"], "rejected")
    # Someone takes the goods of the third after it was asked for, and before it's approved.
    seen["changed"] = decided(start(3).json()["workflowRuns"][0]["runId"], "approved", lambda: j.http.post(f"{j.STUB}/_m2/business", json={"odoo": {**(now_ := held()["odoo"]), "stock.move": [{**m, **({"state": "confirmed"} if m["id"] == 3 else {})} for m in now_["stock.move"]]}}))
    five = start(5).json()["workflowRuns"][0]["runId"]
    seen["lost"] = decided(five, "approved", lambda: j.http.post(f"{j.STUB}/_m2/business", json={"lost": True}))
    seen["lost_again"] = start(5).json().get("detail")
    seen["held"] = {p["id"]: [p["priority"], p["scheduled_date"]] for p in held()["odoo"]["stock.picking"]}
    seen["recorded"] = j.until("the changes to be recorded", 60, results, 1)
    seen["too_early"] = [checked(), [r["state"] for r in results() if r["state"] != "ACTIONED"]]
    # Another briefing, made after the promise for the fourth was moved. Then 35 days go by, for both briefings and what was recorded.
    orders(*(o if o[0] != 4 else (4, 25, "confirmed", 25, False) for o in first))
    _, moved = briefed()
    seen["moved"] = next(d for d in moved["due"] if d["id"] == "4").get("first_due") is not None
    shift = lambda text: (datetime.fromisoformat(text) - timedelta(days=35)).isoformat()  # noqa: E731
    for row in j.rows("SELECT id, results FROM intelligence_overview_sweeps WHERE org_id=%s", org):
        block = row["results"]["briefing"]["deliveries"]
        block |= {"from": shift(block["from"]), "to": shift(block["to"]), "due": [{**d, "due": shift(d["due"]), **({"first": {**d["first"], "due": shift(d["first"]["due"])}} if d.get("first") else {})} for d in block["due"]]}
        put("UPDATE intelligence_overview_sweeps SET results=%s, created_at=created_at - interval '35 days' WHERE id=%s", json.dumps(row["results"]), row["id"])
    for n, due in ((1, 6), (5, 14)):
        was, then = day(due), day(due - 35)
        put("""UPDATE intelligence_outcome_events SET created_at = created_at - interval '35 days', metadata = replace(replace(metadata::text, %s, %s), %s, %s)::jsonb
               WHERE org_id=%s AND outcome_event='play_business_result' AND metadata::text LIKE %s""", was.isoformat(), then.isoformat(), f"{n}:{was:%Y-%m-%d}", f"{n}:{then:%Y-%m-%d}", org, f"%\"{n}:{was:%Y-%m-%d}\"%")
    # The first left in time, the second and the fifth late (the fifth's own record of what to read was lost with its answer, so it isn't counted), and the third and fourth between the first date and the later one.
    orders((1, -29, "done", -29, -30), (2, -27, "done", -23, -23), (3, -23, "done", -19, -19), (4, -10, "done", -10, -12), (5, -21, "done", -17, -17))
    seen["checked"] = [checked(), [r for r in results() if r["state"] != "ACTIONED"], checked(), len(results())]
    measured = lambda who: j.call("GET", f"/api/goals/{case['goal']}/measured", who, org=org, ok=None)  # noqa: E731
    seen["goal"] = {"before": measured(owner).json()["measured"]}
    seen["later"] = briefed()[1]["last"]
    # Nobody can change what it's counted over by editing it or asking again, and another workspace can't read it.
    newest = j.rows("SELECT id::text AS id FROM intelligence_overview_sweeps WHERE org_id=%s ORDER BY created_at DESC LIMIT 1", org)[0]["id"]
    repoint = lambda who, to: j.call("POST", f"/api/goals/{case['goal']}/measured", who, org=org, ok=None, body={"briefingId": to, "finding": "odoo:orders_at_risk"}).status_code  # noqa: E731
    j.call("PATCH", f"/api/goals/{case['goal']}", owner, org=org, body={"successMetrics": {"target": 1, "briefing": {"id": newest, "finding": "odoo:orders_at_risk"}}})
    seen["goal"]["repointed"] = [repoint(member, sweep), repoint(owner, newest), repoint(owner, sweep)]
    seen["goal"] |= {"after": measured(member).json()["measured"], "outsider": measured(j.person("outsider")).status_code, "pages": j.browser(case, "counted", "none")["seen"]}
    # Asked in Chat and aloud, it is said in the page's words.
    named = j.rows("SELECT objective FROM goals WHERE id=%s", case["goal"])[0]["objective"]
    ask = f"How is my goal {named} doing?"
    seen["goal"] |= {"chat": j.ask_chat(case, member, ask).text, "voice": j.speak(case | {"conversation": str(uuid4())}, ask)["delivered"]}
    orders()
    shown = next((w for w in seen["approved"]["shown"] or []), {"arguments": {}})["arguments"]
    j.check("an_earlier_date_is_offered_only_for_a_delivery_that_is_ready_and_planned_too_late", seen["told"] == {"1": [["planned_late"], True], "2": [["planned_late"], True], "3": [["planned_late"], True], "4": [["stock"], False], "5": [["planned_late"], True]}
            and seen["first"] == "plan_earlier" and seen["before_setup"] == {"listing": slug} and seen["first_offer"] == {"play": play, "item": f"{link}:1", "about": "S1"}, seen)
    j.check("it_starts_once_from_its_briefing_by_an_admin_and_one_at_a_time", seen["refused_starts"] == [422, 422, 422, 403, 422] and seen["asked_twice"] == [422, "Another order's earlier date is waiting for approval. One for S2 can be asked for after it.", [200, 422]],
            [seen["refused_starts"], seen["asked_twice"]])
    j.check("the_approver_sees_the_exact_change_and_it_is_made_once", seen["approved"]["ended"] == "completed" and len(seen["approved"]["shown"]) == 1 and [shown.get(k) for k in ("order_id", "delivery_id", "goods", "ordered", "connector_id")] == ["1", "1", "2 Units of Desk", "2", link]
            and seen["approved"]["sent"] == [["stock.picking", [1], {"scheduled_date": when(6), "priority": "1"}]] and seen["held"][1] == ["1", when(6)], seen["approved"])
    j.check("a_refused_one_changes_nothing", seen["refused"]["ended"] == "failed" and seen["refused"]["sent"] == [] and seen["held"][2] == ["0", when(12)], seen["refused"])
    j.check("an_order_that_changed_before_the_approval_is_left_alone", seen["changed"]["ended"] == "failed" and seen["changed"]["sent"] == [] and seen["changed"]["committed"] == 0 and seen["approved"]["committed"] == 1 and seen["held"][3] == ["0", when(16)], seen["changed"])
    j.check("a_change_whose_answer_was_lost_is_not_sent_again", len(seen["lost"]["sent"]) == 1 and seen["lost"]["ended"] != "failed" and "already asked for" in str(seen["lost_again"]), [seen["lost"], seen["lost_again"]])
    final = {r["run"]: r for r in seen["checked"][1]}
    j.check("it_counts_by_when_the_order_left_and_once", seen["too_early"][1] == [] and final[one]["state"] == "VERIFIED SUCCESS" and final[one]["records"][0]["system"] == "odoo" and set(final) == {one} and five in {r["run"] for r in seen["recorded"]}
            and seen["checked"][2] == "0" and seen["checked"][3] == len(seen["checked"][1]) + len(seen["recorded"]), [seen["too_early"], seen["checked"]])
    goal = seen["goal"]
    j.check("a_goal_made_from_the_briefing_is_counted_over_its_own_list_on_its_page", (goal["before"]["state"], goal["before"]["counts"]["pending"]) == ("under_way", 5) and goal["after"]["state"] == "missed" and goal["after"]["counts"]["in_time"] == 1 and (goal["after"]["target"], goal["after"]["total"]) == (5, 5) and goal["repointed"] == [403, 409, 200]
            and goal["outsider"] in {403, 404} and "Not counted yet" in seen["page"]["shown"] and len(goal["pages"]) == 2 and all(goal["after"]["text"] in page and "Missed" in page for page in goal["pages"]), goal)
    j.check("chat_and_voice_say_what_the_goals_page_says", goal["after"]["text"] in goal["chat"] and goal["after"]["text"].split(".")[0] in goal["voice"], [goal["after"]["text"], goal["chat"][-1500:], goal["voice"]])
    j.check("a_promise_moved_before_another_briefing_is_still_late", seen["moved"] is True and {k: seen["later"][k] for k in ("in_time", "late", "counted", "how")} == {"in_time": 1, "late": 4, "counted": 5, "how": "same_orders"}, seen["later"])


def moved_budget(result: dict, env: dict) -> None:
    """A briefing's suggestion carried out and learned from: suggested, started from the briefing, approved or refused, moved in the ads app,
    counted again in the CRM four weeks later, and then weighed in the next briefing. Each by the product's own route or its own scheduled
    step; only the four weeks are skipped, by moving each run's end back. Four weeks is also why the CRM's numbers are the same for all."""
    owner, other, member = j.person("owner"), j.person("approver"), j.person("plain")
    org = str(uuid4())
    put("INSERT INTO organizations (id, name, slug) VALUES (%s, 'Synthetic ads', %s)", org, f"ads-{org[:8]}")
    put("INSERT INTO environments (org_id, name, is_active) VALUES (%s, 'production', true)", org)  # As signing up does.
    put("INSERT INTO org_billing (org_id, plan_code) VALUES (%s, 'command') ON CONFLICT (org_id) DO UPDATE SET plan_code='command'", org)
    for who, role in ((owner, "owner"), (other, "admin"), (member, "member")):
        put("INSERT INTO organization_members (org_id, user_id, role) VALUES (%s, %s, %s)", org, who["id"], role)
    case = {"org": org, "requester": owner, "reviewer": other}
    links = {}
    for app, config in (("hubspot", {}), ("google_ads", {"customer_id": "1234567890"})):
        links[app] = link = str(uuid4())
        put("INSERT INTO connectors (id, org_id, name, type, status, environment, config) VALUES (%s, %s, %s, %s, 'inactive', 'production', %s)", link, org, app, app, json.dumps(config))
        j.call("POST", f"/api/connectors/{link}/secrets", owner, org=org, body={"key_name": "oauth_tokens", "value": json.dumps(
            {"access_token": "synthetic", "refresh_token": "synthetic", "expires_at": int(time.time()) + 86400})})
        put("UPDATE connectors SET status='active' WHERE id=%s", link)

    now = datetime.now(timezone.utc)
    ago = lambda days: (now - timedelta(days=days)).isoformat()  # noqa: E731
    deal = lambda name, n, days: {"id": f"{name}{n}", "properties": {"dealname": f"{name} {n}", "amount": "1000", "deal_currency_code": "USD", "createdate": ago(days),  # noqa: E731
        "closedate": ago(-30), "hs_is_closed": "false", "hs_is_closed_won": "false", "hs_analytics_source": "PAID_SEARCH", "hs_analytics_source_data_1": name}}
    # As much spent on both; Brand brings 3 of the 23 opportunities. Both brought more before: 40 in the weeks before these.
    deals = [*(deal("Brand", n, 2 + 8 * n) for n in range(3)), *(deal("Search", n, 1.5 + 1.3 * n) for n in range(20)),
             *(deal("Brand", 50 + n, 31 + 1.2 * n) for n in range(18)), *(deal("Search", 50 + n, 31 + 1.1 * n) for n in range(22))]
    app = lambda **there: j.http.post(f"{j.STUB}/_m2/business", json={"hubspot": deals, "salesforce": [], "zendesk": [], "down": [], "slow": 0, **there})  # noqa: E731
    ads = lambda: j.http.get(f"{j.STUB}/google_ads/_state").json()  # noqa: E731
    app()
    j.http.post(f"{j.STUB}/google_ads/_state", json={"moved": [], "campaigns": {"11": {"name": "Brand", "budget": 200_000_000}, "22": {"name": "Search", "budget": 200_000_000}},
                "days": [[ago(d)[:10], n, 50, 40, 2] for d in range(1, 57) for n in ("11", "22")]})
    python = lambda code, arg: subprocess.run([sys.executable, "-c", code, arg], cwd=j.ROOT / "backend", env=env, capture_output=True, text=True, **j.as_user("M2_API_USER"))  # noqa: E731
    said = lambda done, word: done.stdout.split(word)[1].strip() if word in done.stdout else j.until(f"{word}: {done.stderr[-1500:]}", 0, lambda: None)  # noqa: E731

    def briefed() -> dict:
        sweep = j.call("POST", "/api/intelligence/overview/sweeps", owner, org=org, body={}, ok=(202,)).json()["sweep"]["id"]
        j.until("the briefing", 90, lambda: j.rows("SELECT 1 FROM intelligence_overview_sweeps WHERE id=%s AND status IN ('completed', 'partial')", sweep), 0.3)
        page = j.call("GET", "/api/intelligence/overview", owner, org=org).json()
        assert page["briefing"]["sweep_id"] == sweep
        ways = [r["start"] for r in page["briefing"]["recommendations"] if r.get("start")]
        return {"id": sweep, **(page["briefing"]["marketing_to_sales"] or {}), "ways": ways}

    def start(briefing: str | None, who: dict = owner, **more):
        return j.call("POST", f"/api/plays/{MOVE}/runs", who, org=org, body={"installationId": setup, **({"briefingId": briefing} if briefing else {}), **more}, ok=None)

    def decided(run: str, decision: str) -> dict:
        """Approved to start, then shown the exact change and decided by another person."""
        j.call("POST", f"/api/approvals/{run}/approve", other, org=org, body={})
        shown = j.until("the approval step", 90, lambda: next((r["w"] for r in j.rows(
            "SELECT status, parameters->'approval_context'->'proposed_writes' AS w FROM workflow_runs WHERE id=%s", run) if r["status"] in ("awaiting_approval", *ENDED)), None), 1)
        before = len(ads()["moved"])
        j.call("POST", f"/api/workflows/runs/{run}/resume", other, org=org, body={"decision": decision})
        ended = j.until("the run to end", 90, lambda: next((r["status"] for r in j.rows("SELECT status FROM workflow_runs WHERE id=%s", run) if r["status"] in ENDED), None), 1)
        return {"shown": shown, "sent_before": before, "sent_after": len(ads()["moved"]), "ended": ended}

    checked = lambda: said(python(CHECK_RESULTS.replace("HUBSPOT\"", f"{j.STUB}/hubspot\""), org), "CHECKED")  # noqa: E731

    def four_weeks_pass() -> None:
        """For what was done so far, and not again for what is that old already."""
        for table, when, which in (("play_runs", "started_at", "true"), ("workflow_runs", "completed_at", "completed_at IS NOT NULL"), ("intelligence_outcome_events", "created_at", "outcome_event='play_business_result'")):
            put(f"UPDATE {table} SET {when}={when} - interval '28 days 1 hour' WHERE org_id=%s AND {which} AND {when} > now() - interval '28 days'", org)

    results = lambda: j.rows("SELECT workflow_run_id::text AS run, metadata->>'verification_state' AS state, metadata->'verified' AS verified, metadata->'source_records' AS records, metadata->'source_record_candidates' AS left "  # noqa: E731
                             "FROM intelligence_outcome_events WHERE org_id=%s AND outcome_event='play_business_result' ORDER BY created_at", org)
    learned = lambda: j.rows("SELECT outcome_event, count(*) AS n FROM intelligence_outcome_events WHERE org_id=%s AND task_type='play_business_result' GROUP BY 1", org)  # noqa: E731

    said(python(LIST_IT, f"growth-pipeline-play-{MOVE}"), "LISTED")
    installed = j.call("POST", f"/api/marketplace/assets/growth-pipeline-play-{MOVE}/install", owner, org=org, body={}).json()
    mode = j.call("PUT", f"/api/plays/{MOVE}/installation", owner, org=org, body={"playVersion": "1", "operatingMode": "ACT WITH APPROVAL"}).json()["installation"]
    setup = mode["id"]
    flow = j.call("GET", f"/api/plays/{MOVE}/workflow-bindings", owner, org=org).json()
    seen = result["moved_budget"] = {"installed": installed, "setup": mode, "bound": flow}
    first = seen["first"] = briefed()
    seen["refused_starts"] = [start(None).status_code, start(str(uuid4())).status_code, start(first["id"], member).status_code]
    bound_to = flow["workflowBindings"][0]["workflowId"]
    other_values = {"FROM_CAMPAIGN_ID": "11", "TO_CAMPAIGN_ID": "22", "DAILY_AMOUNT": 9999}
    seen["other_ways_in"] = [j.call("POST", "/api/workflows/execute", who, org=org, ok=None, body={"workflow_id": bound_to, "parameters": other_values, **named}).status_code
                             for who, named in ((owner, {"playKey": MOVE}), (owner, {}), (member, {"playKey": MOVE}))]
    seen["runs_made"] = j.rows("SELECT count(*) AS n FROM workflow_runs WHERE org_id=%s", org)[0]["n"]
    # A start that failed before a run was made: the briefing isn't used up by it.
    put("INSERT INTO play_runs (id, org_id, installation_id, play_key, play_version, operating_mode, status, started_at) VALUES (%s, %s, %s, %s, '1', 'ACT WITH APPROVAL', 'failed', now())",
        str(uuid5(NAMESPACE_URL, f"gravitre:briefing-option:{org}:{first['id']}:{MOVE}")), org, setup, MOVE)
    agreed = j.call("PATCH", "/api/settings/workspace", owner, org=org, body={"privateOutcomeOptIn": True}).json()
    assert agreed["workspace"]["privateOutcomeOptIn"] is True
    with ThreadPoolExecutor(2) as both:  # Twice at the same moment.
        pair = list(both.map(lambda _: start(first["id"]), range(2)))
    started = next(r for r in pair if r.status_code == 200).json()
    seen["asked_twice"] = [sorted(r.status_code for r in pair), start(first["id"]).status_code]
    seen["refused"] = decided(started["workflowRuns"][0]["runId"], "rejected")
    seen["after_refusal"] = [results(), ads()["moved"]]
    seen["refused_is_used_up"] = [r["start"] for r in j.call("GET", "/api/intelligence/overview", owner, org=org).json()["briefing"]["recommendations"] if r.get("start")]
    moves = seen["moves"] = []
    for n in range(5):
        now_offered = briefed()
        run = start(now_offered["id"]).json()["workflowRuns"][0]["runId"]
        moves.append({"first": now_offered["first"], "run": run, **decided(run, "approved")})
        if not n:
            again = briefed()
            seen["too_soon_again"] = [start(again["id"]).json()["detail"], again["ways"]]
            seen["too_early"] = [checked(), learned()]
        four_weeks_pass()
    seen["budgets"] = ads()["campaigns"]
    seen["done"] = j.until("the moves to be recorded", 60, lambda: r if len(r := results()) >= 5 else None, 1)
    app(down=["hubspot"])
    seen["crm_silent"] = [checked(), [r["state"] for r in results()], learned()]
    app()
    seen["before_checking"] = briefed()
    seen["checked"] = [checked(), results(), learned()]
    seen["checked_again"] = [checked(), learned()]
    seen["after"] = briefed()
    app(hubspot=[])

    done, written = [r["run"] for r in moves], [m["shown"] for m in moves]
    final = [r for r in seen["checked"][1] if r["state"] != "ACTIONED"]
    weighed = lambda b: next(m for m in b["models"] if m["name"] == "recommendation_ranker")  # noqa: E731
    j.check("a_suggested_move_starts_only_from_its_own_briefing_and_by_an_admin", first["first"] == "move_budget" and seen["refused_starts"] == [422, 422, 403]
            and seen["other_ways_in"] == [422, 422, 422] and seen["runs_made"] == 0, seen)
    j.check("one_briefing_starts_its_move_once", seen["asked_twice"] == [[200, 422], 422]
            and "already started" in seen["refused_is_used_up"][0]["waiting"], [seen["asked_twice"], seen["refused_is_used_up"]])
    j.check("a_refused_move_changes_nothing_and_teaches_nothing", seen["refused"]["ended"] == "failed" and seen["refused"]["sent_after"] == 0 and seen["after_refusal"] == [[], []]
            and started["workflowRuns"][0]["runId"] not in str(seen["checked"]), seen["refused"])
    j.check("the_approver_sees_the_exact_change_and_only_that_is_made_once", all(len(w) == 1 and w[0]["invoke_action"] == "googleads.campaigns.update_budget_split" and w[0]["arguments"]["daily_amount"] == 14.5
            and [str(w[0]["arguments"][k]) for k in ("from_campaign_id", "to_campaign_id")] == ["11", "22"] for w in written)
            and [[int(w[0]["arguments"][k]) for k in ("from_budget_micros", "to_budget_micros")] for w in written] == [[200_000_000 - n * 14_500_000, 200_000_000 + n * 14_500_000] for n in range(5)]
            and [(m["sent_before"], m["sent_after"], m["ended"]) for m in moves] == [(n, n + 1, "completed") for n in range(5)], moves)
    j.check("the_total_budget_stays_the_same", [c["budget"] for c in seen["budgets"].values()] == [127_500_000, 272_500_000], seen["budgets"])
    j.check("a_campaign_is_not_moved_again_while_its_last_move_is_uncounted", "can be counted from" in seen["too_soon_again"][0] and seen["too_soon_again"][1] == [{"waiting": seen["too_soon_again"][0]}]
            and first["ways"] == [{"play": MOVE}] and seen["after"]["ways"] == [], seen["too_soon_again"])
    j.check("nothing_is_learned_before_four_weeks_or_while_the_crm_cannot_be_read", seen["too_early"] == ["0", []] and seen["crm_silent"] == ["0", ["ACTIONED"] * 5, []], [seen["too_early"], seen["crm_silent"]])
    j.check("each_move_gets_one_result_read_from_the_crm", sorted(r["run"] for r in final) == sorted(done) and all(r["state"] == "VERIFIED FAILURE" and r["verified"] is True and len(r["records"]) == 1
            and r["records"][0]["system"] == "hubspot" for r in final), final)
    j.check("each_result_is_learned_once", seen["checked"][2] == [{"outcome_event": "business_metric_declined", "n": 5}] == seen["checked_again"][1], [seen["checked"][2], seen["checked_again"]])
    j.check("checked_results_change_what_the_next_briefing_puts_first", seen["before_checking"]["first"] == "move_budget" and weighed(seen["before_checking"])["changed"] is False
            and seen["after"]["first"] == "no_change" and weighed(seen["after"])["changed"] is True and seen["after"]["options"] == seen["before_checking"]["options"], [seen["before_checking"], seen["after"]])
