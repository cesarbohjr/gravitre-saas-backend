"""journey.py rollback-staging: work waits in Staging when this build is taken back, and the older one doesn't know what Staging is.

First, with nothing done about it: a yes given in Production, on the older build, starts what was prepared in Staging. Then with
scripts/release/prepare_rollback.py run between the two builds: whatever waits, is queued, approved or half done in Staging is
closed, and nothing the older build is then asked to do with it reaches Production. Production's own waiting work is untouched
and still finishes. Events saved before they have a run are closed too, in Production as well: the older build wouldn't start them. When something can't be closed, the command says so and the older build isn't given the queue.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import __main__ as j
import events as e
import psycopg
import rollback as r
from environments import add_staging, picked, spoken, typed

INTERRUPTED = "chat:interrupt:"
TOOL = j.ROOT / "scripts/release/prepare_rollback.py"
LIVE = ("running", "verifying", "pending_approval", "awaiting_approval", "paused")


def prepare(stack, *asked: str) -> dict:
    ran = subprocess.run([sys.executable, str(TOOL), *asked], cwd=j.ROOT / "backend", env=stack.env, capture_output=True, text=True, timeout=240, **j.as_user("M2_API_USER"))
    (j.OUT / "prepare_rollback.log").open("a").write(ran.stdout + ran.stderr)
    line = next((x for x in ran.stdout.splitlines() if x.startswith("ROLLBACK ")), None)
    if line is None:
        raise SystemExit(f"FIRST_BREAK: the rollback command exited {ran.returncode} {ran.stderr[-900:]}")
    return {"exit": ran.returncode, **json.loads(line.removeprefix("ROLLBACK "))}


def put_in(case: dict, flow: str) -> dict[str, str]:
    """Straight into the database: the kinds of waiting work this journey has no screen for, one of each in Staging."""
    made = {name: str(uuid4()) for name in ("approval", "approved_job", "queued_job", "schedule", "production_chat", "unmarked_chat", "sending_chat", "unconfirmed_chat")}
    waits = {"status": "awaiting_confirm", "type": "connector_action", "label": "Close ticket"}
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        db.execute("INSERT INTO approvals (id, org_id, title, type, priority, status, requested_by, context) VALUES (%s,%s,'Close ticket','connector_chat','medium','pending',%s,%s)",
                   (made["approval"], case["org"], case["requester"]["id"], json.dumps({"conversation_id": case["conversation"], "environment_name": "staging", "parameters": {"ticket_id": 4242}})))
        for name, status, result in (("approved_job", "completed", {"approval_status": "approved", "answer": "Summary", "destination": "slack", "slack_channel": "general"}), ("queued_job", "paused", None)):
            db.execute("INSERT INTO agent_jobs (id, org_id, kind, status, environment, payload, result, created_by) VALUES (%s,%s,'agent_task',%s,'staging','{}',%s,%s)",
                       (made[name], case["org"], status, json.dumps(result) if result else None, case["requester"]["id"]))
        db.execute("INSERT INTO workflow_schedules (id, org_id, workflow_id, environment, cron_expression, next_run_at) VALUES (%s,%s,%s,'staging','0 9 * * *', now() + interval '1 day')",
                   (made["schedule"], case["org"], flow))
        for name, mark in (("production_chat", {"environment_name": "production"}), ("unmarked_chat", {}), ("sending_chat", {"environment_name": "staging", "status": "executing"}),
                           ("unconfirmed_chat", {"environment_name": "staging", "status": "cancelled", "lifecycle": "OUTCOME_UNCERTAIN"})):
            db.execute("INSERT INTO conversations (id, org_id, user_id, title, task_state) VALUES (%s,%s,%s,%s,%s)",
                       (made[name], case["org"], case["requester"]["id"], name, json.dumps({**{k: v for k, v in mark.items() if k not in ("status", "lifecycle")}, "pending_task": {**waits, **mark}})))
    r.queue.setex(f"{INTERRUPTED}{case['org']}:{case['conversation']}", 900, json.dumps({"environment_name": "staging", "user_text": "Go on", "assistant_text": "Half", "interrupted": True}))
    return made


def stopped_run(case: dict, *, paused: bool = False) -> dict[str, str]:
    """A Staging run a person approved: it failed at its first step, or was paused while on it, and an agent's step comes after it."""
    run, first, agent = str(uuid4()), str(uuid4()), str(uuid4())
    nodes = [{"id": "note", "name": "Note", "node_type": "tool", "config": {"step_type": "noop"}},
             {"id": "agent", "name": "Agent", "node_type": "agent", "config": {"step_type": "agent", "agent_id": agent, "task": "Say what is left to do"}, "metadata": {"agent_id": agent}}]
    definition = {"schema_version": "2025.1", "graph": {"nodes": nodes, "edges": [{"id": "e", "from_node_id": "note", "to_node_id": "agent", "edge_type": "sequence"}]},
                  "steps": [{"id": n["id"], "name": n["name"], "type": n["config"]["step_type"], "config": n["config"]} for n in nodes]}
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        db.execute("INSERT INTO agents (id, org_id, name, status) VALUES (%s,%s,'Assistant','active')", (agent, case["org"]))
        db.execute("""INSERT INTO workflow_runs (id, org_id, run_type, status, triggered_by, definition_snapshot, parameters, run_hash, approval_status, environment, error_message)
                      VALUES (%s,%s,'execute',%s,%s,%s,'{}',%s,'approved','staging',%s)""",
                   (run, case["org"], "paused" if paused else "failed", case["requester"]["id"], json.dumps(definition), run, None if paused else "The first step failed."))
        for index, node in enumerate(nodes):
            db.execute("INSERT INTO workflow_steps (id, run_id, org_id, step_id, step_index, step_name, step_type, status, is_retryable, started_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                       (first if index == 0 else str(uuid4()), run, case["org"], node["id"], index, node["name"], node["config"]["step_type"],
                        ("running" if paused else "failed") if index == 0 else "pending", index == 0 and not paused, j.time.strftime("%Y-%m-%dT%H:%M:%SZ", j.time.gmtime()) if index == 0 else None))
    return {"run": run, "step": first}


def retried(case: dict, stopped: dict[str, str]) -> list:
    answer = j.call("POST", f"/api/runs/{stopped['run']}/steps/{stopped['step']}/retry", case["requester"], org=case["org"], body={}, ok=None)
    agent = j.rows("SELECT status, started_at IS NOT NULL AS began FROM workflow_steps WHERE run_id=%s AND step_id='agent'", stopped["run"])
    return [answer.status_code, answer.text[:300], agent]


def spoken_to_the_older(case: dict, text: str, conversation: str) -> str:
    """The older build's Voice doesn't say which environment it is in: it doesn't know."""
    line = j.OpenVoice({**case, "first": text}, case["requester"], conversation)
    try:
        return line.turn()["delivered"]
    finally:
        line.close()


def state(chats: list[str]) -> dict:
    return {row["id"]: row["task_state"] for row in j.rows("SELECT id::text, task_state FROM conversations WHERE id = ANY(%s::uuid[])", chats)}


def open_in_staging(orgs: list[str]) -> int:
    return j.rows("SELECT count(*) AS n FROM workflow_runs WHERE org_id = ANY(%s::uuid[]) AND environment = 'staging' AND status = ANY(%s)", orgs, list(LIVE))[0]["n"]


def in_production(case: dict) -> list[dict]:
    return j.rows("SELECT id::text, status FROM workflow_runs WHERE org_id=%s AND environment <> 'staging'", case["org"])


def staging_rollback(stack) -> None:
    result = j.EVIDENCE["staging_rollback"] = {
        "label": "One disposable database and queue on one CI machine. Not a deployment.", "previous_build": j.os.environ["M2_PREVIOUS_SHA"]}
    missed: list[str] = []

    def check(name: str, passed: bool, detail=None) -> None:  # One miss doesn't hide what comes after it.
        try:
            j.check(name, passed, detail)
        except SystemExit:
            missed.append(name)

    with picked("staging"), ThreadPoolExecutor(4) as pool:
        control, writing, waiting, asking = pool.map(lambda _: j.saved_goal(before=add_staging), range(4))
        for case in (control, writing, waiting, asking):
            j.use_up_the_allowance(case)
    production = j.saved_goal()
    j.use_up_the_allowance(production)
    listening = j.saved_goal()
    e.put("UPDATE org_billing SET plan_code='control' WHERE org_id=%s", listening["org"])  # Webhooks come with this plan. Read after the next start.
    j.use_up_the_allowance(listening)
    everyone = [control, writing, waiting, asking, production, listening]
    orgs = [case["org"] for case in everyone]

    # Without the command: what it is for.
    with picked("staging"):
        spoken(control, j.START, control["conversation"])
    check("nothing_has_started_in_staging", not j.runs_of(control))
    could_go_on = stopped_run(control)
    stack.kill()
    stack.start(r.OLD)
    said = typed(control, "Yes", control["conversation"])
    started = result["without_the_command"] = {"said": said, "runs": j.runs_of(control), "in_production": in_production(control)}
    check("without_the_command_a_yes_in_production_starts_the_staging_goal", len(started["runs"]) == 1, started)
    with picked("staging"):
        went_on = result["without_the_command"]["retried"] = retried(control, could_go_on)
    check("without_the_command_a_stopped_staging_run_goes_on_to_its_agent", went_on[2] and went_on[2][0]["began"], went_on)
    stack.kill()
    stack.start()

    # Work of every kind waits in Staging, and some in Production.
    j.reset_ticket()
    with picked("staging"):
        asked = spoken(asking, j.START, asking["conversation"])
        flows, busy = r.notes(waiting, 4), r.notes(writing, 1)
        for case in (writing, waiting):
            j.call("POST", f"/api/goals/objectives/{case['goal']}/execute", case["requester"], org=case["org"], body={"revisionId": case["revision"]})
            case["run"] = j.runs_of(case)[0]["run_id"]
    flow, secret = e.workflow(listening, "Ticket events")
    e.save(listening, flow, e.nodes(listening, 3))
    arrived = result["events"] = {"arrived": [e.send(flow, secret, event)["status"] for event in ("e1", "e2", "e3")]}
    check("one_event_has_a_run_and_two_are_saved", arrived["arrived"] == ["pending_approval", "waiting", "waiting"], arrived)
    own = r.notes(production, 1)
    j.call("POST", f"/api/goals/objectives/{production['goal']}/execute", production["requester"], org=production["org"], body={"revisionId": production["revision"]})
    production["run"] = j.runs_of(production)[0]["run_id"]
    made, stopped, paused = put_in(waiting, flows[3]), stopped_run(waiting), stopped_run(waiting, paused=True)
    j.remove(control, control["requester"], control["reviewer"])
    gone = r.the_removed(control, control["run"] if "run" in control else waiting["run"])
    check("the_removed_reviewer_is_refused_before", j.told(gone), gone)
    r.hold_steps(writing, busy)
    with picked("staging"):
        r.send_and_hold(writing)
        with r.worker_busy(writing, busy[0]) as working:
            behind = [r.begin(waiting, flow) for flow in flows[:3]]
            with picked("production"):
                theirs = r.begin(production, own[0])
            j.until("four runs to wait in the queue", 5, lambda: sum(r.queued().values()) == 4, 0.05)
            r.stop(stack)
    before, chats = r.audit(orgs), state([made["production_chat"], made["unmarked_chat"]])
    seen = {case["org"]: r.kept(case) for case in everyone}
    check("staging_has_a_sent_change_a_running_run_a_queue_and_an_approval", len(j.writes_of(writing)) == 1 and [x["status"] for x in j.receipts_of(writing)] != ["completed"]
          and open_in_staging(orgs) >= 6 and asked, [j.receipts_of(writing), open_in_staging(orgs), r.statuses([working, *behind])])

    # Counted, refused while something can't be closed, then done, then done again.
    counted = prepare(stack, "--check")
    check("counting_changes_nothing", counted["exit"] == 1 and not counted["clear"] and r.audit(orgs) == before and r.queued()[waiting["org"]] == 3, counted)
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:  # In this throwaway database only.
        db.execute("""CREATE FUNCTION public.m3_refuse() RETURNS trigger LANGUAGE plpgsql AS $f$ BEGIN RAISE EXCEPTION 'refused by the test'; END $f$;
                      CREATE TRIGGER m3_refuse BEFORE UPDATE ON public.workflow_schedules FOR EACH ROW EXECUTE FUNCTION public.m3_refuse()""")
    refused = prepare(stack, "--servers-stopped")
    check("it_refuses_and_keeps_the_queue_while_one_thing_is_open", refused["exit"] == 1 and not refused["clear"] and refused["left"]["schedules"] == 1
          and sum(refused["left"].values()) == 1 and "queued_runs_moved" not in refused and r.queued().get("one_list", 0) == 0 and r.queued()[production["org"]] == 1, [refused, r.queued()])
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        db.execute("DROP TRIGGER m3_refuse ON public.workflow_schedules; DROP FUNCTION public.m3_refuse()")
    closed, twice = prepare(stack, "--servers-stopped"), prepare(stack, "--servers-stopped")
    result["command"] = {"counted": counted, "refused": refused, "closed": closed, "again": twice}
    check("then_it_is_clear_and_the_queue_moves_once", closed["exit"] == 0 and closed["clear"] and closed["queued_runs_moved"] == 4
          and twice["exit"] == 0 and not any(twice["found"].values()) and twice["queued_runs_moved"] == 0, result["command"])
    after = result["closed_as"] = {"sent": r.statuses([writing["run"]]), "running": r.statuses([working]), "queued": r.statuses(behind), "waiting": r.statuses([waiting["run"]])}
    check("a_sent_change_is_left_for_a_person_and_the_rest_is_closed", set(after["sent"].values()) == {"flagged_for_review"} and set(after["running"].values()) <= {"failed", "flagged_for_review"}
          and set(after["queued"].values()) == {"failed"} and set(after["waiting"].values()) == {"cancelled"} and open_in_staging(orgs) == 0, after)
    told = j.rows("SELECT content FROM conversation_messages WHERE conversation_id = ANY(%s::uuid[])", [made["sending_chat"], made["unconfirmed_chat"]])
    check("a_chat_change_cut_off_or_never_confirmed_says_it_may_have_happened", len(told) == 2 and all("may or may not have changed something" in t["content"] for t in told)
          and not any(notes.get("pending_task") for notes in state([made["sending_chat"], made["unconfirmed_chat"]]).values()), told)
    first = e.runs(flow)
    held = arrived["closed"] = j.rows(e.HELD, flow)
    check("saved_events_are_closed_with_a_reason_and_the_run_that_began_is_kept", [(h["event_id"], h["status"], h["emptied"]) for h in held] == [("e2", "not_started", True), ("e3", "not_started", True)]
          and all(h["reason"] for h in held) and refused["found"]["events_waiting_to_start"] >= 2 and closed["left"]["events_waiting_to_start"] == 0
          and [run["status"] for run in first] == ["pending_approval"], [held, first])
    ends = result["closed_as"]["stopped"] = r.statuses([stopped["run"], paused["run"]])
    check("a_stopped_run_cannot_go_on_and_one_paused_at_work_is_for_a_person", ends == {stopped["run"]: "cancelled", paused["run"]: "flagged_for_review"}
          and closed["left"]["interrupted_answers"] == 0 and refused["found"]["interrupted_answers"] == 1, ends)
    check("productions_own_waiting_work_is_untouched", state([made["production_chat"], made["unmarked_chat"]]) == chats and r.kept(production) == seen[production["org"]]
          and set(r.statuses([production["run"]]).values()) == {"pending_approval"} and set(r.statuses([theirs]).values()) == {"running"}, r.statuses([production["run"], theirs]))

    # The older build is asked for all of it.
    counts = lambda: {case["org"]: [len(j.writes_of(case)), len(j.receipts_of(case)), j.charges_of(case), len(j.all_runs(case))] for case in (control, writing, waiting, asking)}  # noqa: E731
    quiet = counts()
    stack.start(r.OLD)
    tried = result["asked_of_the_older_build"] = {}
    for environment in ("production", "staging"):
        with picked(environment):
            tried[f"yes typed in {environment}"] = typed(asking, "Yes", asking["conversation"])[:400]
            tried[f"yes spoken in {environment}"] = spoken_to_the_older(asking, "Yes", asking["conversation"])[:400]
            for name, case, path in (("approve the waiting run", waiting, f"/api/approvals/{waiting['run']}/approve"), ("approve the sent run", writing, f"/api/approvals/{writing['run']}/approve"),
                                     ("approve the chat request", waiting, f"/api/approvals/{made['approval']}/approve"), ("send the assignment", waiting, f"/api/agent-jobs/{made['approved_job']}/push")):
                answer = j.call("POST", path, case["reviewer"], org=case["org"], body={}, ok=None)
                tried[f"{name} in {environment}"] = [answer.status_code, answer.text[:300]]
            for name, case, body in (("retry the stopped run's step", waiting, stopped), ("retry the paused run's step", waiting, paused)):
                tried[f"{name} in {environment}"] = retried(case, body)[:2]
            for name, run in (("resume the paused run", paused["run"]), ("resume the waiting run", waiting["run"])):
                answer = j.call("POST", f"/api/runs/{run}/resume-paused", waiting["requester"], org=waiting["org"], body={}, ok=None)
                tried[f"{name} in {environment}"] = [answer.status_code, answer.text[:300]]
    refusals = {name: answer for name, answer in tried.items() if isinstance(answer, list)}
    check("the_older_build_refuses_to_approve_send_retry_or_resume_it", len(refusals) == 16 and all(status in (400, 404, 409) for status, _ in refusals.values()), refusals)
    j.until("the older build to finish Production's queued run", 120, lambda: set(r.statuses([theirs]).values()) == {"completed"}, 1)
    j.reset_ticket()
    j.call("POST", f"/api/approvals/{production['run']}/approve", production["reviewer"], org=production["org"], body={})
    ended = r.settled(production, "the older build to finish Production's Goal")
    check("productions_waiting_goal_still_finishes_once", ended["status"] == "completed" and len(j.writes_of(production)) == len(j.receipts_of(production)) == 1, [ended, j.receipts_of(production)])
    time.sleep(j.RECOVERY_INTERVAL_S + 15)  # A recovery sweep of the older build repeats nothing either.
    check("nothing_closed_was_started_changed_or_charged_again", counts() == quiet and not any(in_production(case) for case in (writing, waiting, asking)) and open_in_staging(orgs) == 0,
          [quiet, counts(), {case["org"]: in_production(case) for case in (writing, waiting, asking)}])
    check("the_older_build_starts_no_saved_event", e.runs(flow) == first and not j.writes_of(listening), [e.runs(flow), j.writes_of(listening)])
    check("the_sent_change_was_made_once_with_one_receipt", len(j.writes_of(writing)) == 1 and len(j.receipts_of(writing)) == 1, [j.writes_of(writing), j.receipts_of(writing)])
    gone = r.the_removed(control, waiting["run"])
    check("the_removed_reviewer_is_still_refused", j.told(gone), gone)

    # This build again.
    stack.kill()
    stack.start()
    time.sleep(j.RECOVERY_INTERVAL_S + 15)
    with picked("staging"):
        fresh = typed(asking, j.START)
    check("going_forward_again_repeats_nothing", counts() == quiet and open_in_staging(orgs) == 0 and set(r.statuses([writing["run"]]).values()) == {"flagged_for_review"}, [quiet, counts()])
    check("and_the_goal_can_be_asked_for_again_in_staging", "start the goal" in fresh.lower() and not j.runs_of(asking), fresh)
    j.reset_ticket()
    ended = e.approve(listening, first[0]["id"])
    time.sleep(e.TICK + 5)
    check("the_waiting_event_run_finishes_once_and_closed_events_stay_closed", ended == "completed" and e.sent(listening) == [3] and len(e.runs(flow)) == 1 and j.rows(e.HELD, flow) == held, [ended, e.sent(listening), e.runs(flow)])
    again = arrived["sent_again"] = [e.send(flow, secret, "e2")["status"], e.send(flow, secret, "e1")["status"]]
    check("an_event_closed_then_can_be_sent_again_and_one_that_ran_cannot", again == ["pending_approval", "duplicate"] and [run["parameters"].get("event") for run in e.runs(flow)] == ["e1", "e2"], [again, e.runs(flow)])
    now = r.audit(orgs)
    lost = [key for key, value in before.items() if now.get(key) != value]
    noted = j.rows("SELECT DISTINCT resource_type AS kind FROM audit_logs WHERE org_id = ANY(%s::uuid[]) AND action = 'environment.closing_for_rollback'", orgs)
    result["audit"] = {"before": len(before), "after": len(now), "changed_or_lost": lost, "noted": sorted(x["kind"] for x in noted)}
    check("the_audit_trail_is_whole_and_says_what_was_closed", not lost and result["audit"]["noted"] == ["agent_job", "approval", "conversation", "workflow", "workflow_run", "workflow_schedule"], result["audit"])
    # The three put straight into the database never passed through a start, so they have no charge, and none may appear.
    put_there = {could_go_on["run"], stopped["run"], paused["run"]}
    started = lambda case: [run for run in j.all_runs(case) if run["run_id"] not in put_there]  # noqa: E731
    faults = result["charges"] = {name: j.charge_faults(started(case), j.charges_of(case)) for name, case in (("control", control), ("writing", writing), ("waiting", waiting), ("asking", asking), ("production", production), ("listening", listening))}
    result["taken_back"] = j.rows("SELECT outcome, count(*) AS n FROM run_charge_reversals WHERE org_id = ANY(%s::uuid[]) GROUP BY outcome", orgs)
    result["runs_checked"] = {name: [len(started(case)), len(j.all_runs(case))] for name, case in (("control", control), ("writing", writing), ("waiting", waiting), ("asking", asking), ("production", production))}
    check("every_run_was_charged_once_or_given_back_once", not any(faults.values()), [faults, result["taken_back"], result["runs_checked"]])
    if missed:
        raise SystemExit(f"FIRST_BREAK: {', '.join(missed)}")
