"""journey.py rollback: this build is stopped in the middle of work, the previous one takes over on the same database and
queue, and then this one comes back.

Database changes stay in place; only the programs change. When this build stops, one Goal has finished, one member has been
removed, one Goal waits for its approval, one approved change has been sent but not recorded, one run is being worked on, and
six more wait in the queue behind it.
The older build is first started without the queue step of the release instructions, to show that the step is needed.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

import __main__ as j
import httpx
import psycopg
import redis
from offboarding import finish

OLD = Path(os.environ["M2_PREVIOUS"])
EACH = 3
LIST, PER_WORKSPACE = "gravitre:workflow-runs", "gravitre:workflow-runs:org:"
background = ThreadPoolExecutor(8)
queue = redis.Redis(host="127.0.0.1", port=6399, decode_responses=True)


def queued() -> dict[str, int]:
    per = {key.removeprefix(PER_WORKSPACE): queue.llen(key) for key in queue.scan_iter(PER_WORKSPACE + "*")}
    return {"one_list": queue.llen(LIST), **per}


def notes(case: dict, count: int) -> list[str]:
    """Workflows with one step and no outside effect, which this workspace lets run without asking."""
    made = []
    for n in range(count):
        flow = j.call("POST", "/api/workflows", case["requester"], org=case["org"], body={"name": f"Note {n}", "description": "Synthetic"}).json()["id"]
        j.call("PUT", f"/api/workflows/{flow}/builder", case["requester"], org=case["org"], body={
            "edges": [], "nodes": [{"id": "note", "type": "tool", "name": "Note", "config": {"step_type": "noop"}}]})
        made.append(flow)
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:  # In this throwaway database only.
        for flow in made:
            db.execute("INSERT INTO approval_policies (org_id, workflow_id, required_approvals, run_types) VALUES (%s, %s, 0, '{execute}')", (case["org"], flow))
    return made


def begin(case: dict, flow: str) -> str:
    return j.call("POST", "/api/workflows/execute", case["requester"], org=case["org"], body={"workflow_id": flow, "parameters": {}}, ok=(200, 201, 202)).json()["run_id"]


def statuses(runs: list[str]) -> dict[str, str]:
    return {r["id"]: r["status"] for r in j.rows("SELECT id::text, status FROM workflow_runs WHERE id = ANY(%s::uuid[])", runs)}


def audit(orgs: list[str]) -> dict[str, str]:
    """Every audit entry of these workspaces, by table and id, with a fingerprint of all it says."""
    return {f"{table}:{r['id']}": hashlib.sha256(json.dumps(r["row"], sort_keys=True, default=str).encode()).hexdigest()
            for table in ("audit_events", "audit_logs")
            for r in j.rows(f"SELECT id::text, to_jsonb(t) AS row FROM {table} t WHERE org_id = ANY(%s::uuid[])", orgs)}


def kept(case: dict) -> list:
    return [j.writes_of(case), j.receipts_of(case), j.charges_of(case), j.approvals_of(case)]


def the_removed(case: dict, run: str) -> dict:
    """What the removed reviewer gets when they ask again with the session they still have."""
    asks = {"goal": ("GET", f"/api/goals/objectives/{case['goal']}/progress"), "run": ("GET", f"/api/runs/{run}"),
            "approvals": ("GET", "/api/approvals"), "start": ("POST", f"/api/goals/objectives/{case['goal']}/execute")}
    answers = {name: j.call(method, path, case["reviewer"], org=case["org"], body={"revisionId": case["revision"]} if method == "POST" else None, ok=None)
               for name, (method, path) in asks.items()}
    return {name: {"status": a.status_code, "body": a.text[:300]} for name, a in answers.items()}


def emails_read_directly(who: dict) -> dict:
    """The browser's own database access, with a member's session: names are readable, email addresses are not."""
    with httpx.Client(base_url=j.CONFIG["API_URL"], trust_env=False, headers={"apikey": j.CONFIG["ANON_KEY"], "Authorization": "Bearer " + who["token"]}) as direct:
        return {column: direct.get("/rest/v1/users", params={"select": column}).status_code for column in ("id", "email")}


def convert(stack) -> int:
    """The release instructions' step, run once after this build has stopped and before the older one starts."""
    code = "import asyncio\nfrom app.workers.workflow_queue import return_waiting_runs_to_one_list as step\nprint('MOVED', asyncio.run(step()))"
    ran = subprocess.run([sys.executable, "-c", code], cwd=j.ROOT / "backend", env=stack.env, capture_output=True, text=True, timeout=60, **j.as_user("M2_API_USER"))
    line = next((x for x in ran.stdout.splitlines() if x.startswith("MOVED ")), None)
    if line is None:
        raise SystemExit(f"FIRST_BREAK: the queue step exited {ran.returncode} {ran.stderr[-600:]}")
    return int(line.split()[1])


def send_and_hold(case: dict) -> None:
    """Approve the waiting change. The app applies it and its answer is held back, so nobody records it. The approval waits for
    that answer too, and ends unanswered when the build stops."""
    j.http.post(f"{j.STUB}/_m2/hold", json={"armed": True})
    background.submit(j.call, "POST", f"/api/approvals/{case['run']}/approve", case["reviewer"], org=case["org"], body={}, ok=None)
    j.until("the app to apply the change", 120, lambda: j.http.get(f"{j.STUB}/_m2/state").json()["held"])


@contextmanager
def worker_busy(case: dict, flow: str):
    """The build does one queued run at a time. This one's step waits on a database lock the test holds, so whatever is started
    meanwhile stays in the queue. The database gives up on a waiting statement after about 8 seconds: be quick."""
    with psycopg.connect(j.CONFIG["DB_URL"], autocommit=True) as holder:
        holder.execute("SELECT pg_advisory_lock(774)")
        run = begin(case, flow)
        j.until("the worker to be busy", 7, lambda: j.waiting_on(774), 0.05)
        yield run


def hold_steps(case: dict, flows: list[str]) -> None:
    """In this throwaway database only: a step of these workflows starts once nobody holds lock 774."""
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        db.execute("""CREATE FUNCTION public.m3_hold_step() RETURNS trigger LANGUAGE plpgsql AS $f$ BEGIN
            IF EXISTS (SELECT 1 FROM public.workflow_runs WHERE id = NEW.run_id AND workflow_id::text = ANY (string_to_array(TG_ARGV[0], ',')))
            THEN PERFORM pg_advisory_xact_lock_shared(774); END IF; RETURN NEW; END $f$""")
        db.execute(f"""CREATE TRIGGER m3_hold_774 BEFORE INSERT OR UPDATE ON public.workflow_steps FOR EACH ROW
            WHEN (NEW.org_id = '{UUID(case["org"])}' AND NEW.status = 'running')
            EXECUTE FUNCTION public.m3_hold_step('{",".join(str(UUID(f)) for f in flows)}')""")


def stop(stack) -> int:
    code = stack.kill()
    j.http.post(f"{j.STUB}/_m2/hold", json={"armed": False})  # Its answer now reaches nobody.
    return code


def settled(case: dict, what: str) -> dict:
    return j.until(what, 900, lambda: next((r for r in j.runs_of(case) if r["run_id"] == case["run"] and r["status"] in j.STOPPED), None), 1)


def rollback(stack) -> None:
    result = j.EVIDENCE["rollback"] = {
        "label": "One disposable database and queue on one CI machine. Not a deployment, and no recovery-time result.",
        "previous_build": os.environ["M2_PREVIOUS_SHA"]}
    missed: list[str] = []

    def check(name: str, passed: bool, detail=None) -> None:  # One miss doesn't hide what comes after it.
        try:
            j.check(name, passed, detail)
        except SystemExit:
            missed.append(name)

    with ThreadPoolExecutor(4) as pool:
        cases = list(pool.map(lambda _: j.saved_goal(), range(4)))
    finished, writing, waiting, other = cases
    orgs = [c["org"] for c in cases]
    for case in cases:
        j.use_up_the_allowance(case)
    flows = {id(case): notes(case, EACH + 1) for case in (waiting, other)}
    busy = notes(writing, 2)
    hold_steps(writing, busy)
    finished["run"] = finish(finished)
    j.reset_ticket()
    for case in (writing, waiting):
        j.call("POST", f"/api/goals/objectives/{case['goal']}/execute", case["requester"], org=case["org"], body={"revisionId": case["revision"]})
        case["run"] = j.runs_of(case)[0]["run_id"]
    j.remove(finished, finished["requester"], finished["reviewer"])
    removed_before = the_removed(finished, finished["run"])
    check("the_removed_reviewer_is_refused_before_the_rollback", j.told(removed_before), removed_before)

    send_and_hold(writing)
    with worker_busy(writing, busy[0]) as first:
        behind = list(background.map(lambda of: begin(*of), [(case, flow) for case in (waiting, other) for flow in flows[id(case)][:EACH]]))
        j.until("six runs to wait in the queue", 5, lambda: sum(queued().values()) == 2 * EACH, 0.05)
        in_line = {str(run): j.listed(case, run) | {"page": j.call("GET", f"/api/runs/{run}", case["requester"], org=case["org"]).json()["run"].get("stage")}
                   for case, run in ((waiting, behind[0]), (other, behind[EACH]))}
        result["queue_at_the_stop"], at_work = queued(), j.waiting_on(774)
        killed = stop(stack)
    result["waiting_in_line"] = in_line
    check("a_run_waiting_in_the_queue_is_called_queued", all(seen["page"] == "queued" and all(
        seen[name] == [("running", "queued")] for name in ("runs", "activity", "schedules")) for seen in in_line.values()), in_line)
    before, seen = audit(orgs), {n: kept(c) for n, c in enumerate(cases)}
    check("it_stopped_with_a_sent_change_and_six_waiting_runs", killed == -9 and at_work and len(j.writes_of(writing)) == 1
          and [r["status"] for r in j.receipts_of(writing)] != ["completed"] and result["queue_at_the_stop"]["one_list"] == 0
          and not any(s == "completed" for s in statuses(behind).values()), [killed, result["queue_at_the_stop"], statuses(behind), j.receipts_of(writing)])

    stack.start(OLD)
    time.sleep(20)
    result["without_the_step"] = {"queue": queued(), "runs": statuses(behind)}
    check("without_the_queue_step_the_older_build_sees_none_of_them", not any(s == "completed" for s in statuses(behind).values())
          and queued()[waiting["org"]] == EACH and queued()[other["org"]] == EACH, result["without_the_step"])
    stack.kill()
    moved = [convert(stack), convert(stack)]
    result["moved"] = moved
    check("the_step_moves_each_run_once", moved == [2 * EACH, 0] and queued() == {"one_list": 2 * EACH}, [moved, queued()])

    stack.start(OLD)
    j.until("the older build to finish the six runs", 300, lambda: set(statuses(behind).values()) == {"completed"}, 1)
    ended = settled(writing, "the older build to settle the sent change")
    result["under_the_older_build"] = {"sent_change": ended["status"], "writes": len(j.writes_of(writing)), "receipts": j.receipts_of(writing)}
    check("the_sent_change_is_not_repeated", len(j.writes_of(writing)) == 1 and len(j.receipts_of(writing)) == 1
          and j.charges_of(writing) == seen[1][2], result["under_the_older_build"])
    check("the_finished_goal_is_untouched", kept(finished) == seen[0], [seen[0], kept(finished)])
    now = audit(orgs)
    changed = [key for key, value in before.items() if now.get(key) != value]
    result["audit"] = {"before": len(before), "after": len(now), "changed_or_lost": changed}
    check("every_audit_entry_is_still_there_as_it_was", len(before) >= 20 and not changed, result["audit"])
    removed = the_removed(finished, finished["run"])
    check("the_removed_reviewer_is_still_refused", j.told(removed), removed)
    direct = result["read_directly"] = emails_read_directly(other["requester"])
    check("teammates_emails_stay_unreadable_from_the_browser", direct["id"] == 200 and direct["email"] in (401, 403), direct)
    team = result["team_page"] = j.web_team(other, other["requester"])
    check("the_older_website_still_shows_the_team", team.get(other["requester"]["id"]) == "owner" and other["reviewer"]["id"] in team, team)
    login = j.http.get("http://localhost:3000/login")
    check("the_older_website_opens", login.status_code == 200, login.status_code)

    # Forward again, in the same situation: a change sent but not recorded, and work waiting behind it.
    j.reset_ticket()
    send_and_hold(waiting)
    with worker_busy(writing, busy[1]) as second:
        later = [begin(case, flows[id(case)][EACH]) for case in (waiting, other)]
        j.until("two runs to wait in the older queue", 5, lambda: queued()["one_list"] == 2, 0.05)
        at_work = j.waiting_on(774)
        killed = stop(stack)
    result["second_stop"] = {"killed": killed, "worker_busy": bool(at_work), "writes": len(j.writes_of(waiting)), "receipts": j.receipts_of(waiting), "runs": statuses(later)}
    check("the_older_build_stopped_in_the_same_situation", killed == -9 and at_work and len(j.writes_of(waiting)) == 1
          and [r["status"] for r in j.receipts_of(waiting)] != ["completed"] and not any(s == "completed" for s in statuses(later).values()), result["second_stop"])
    stack.start()
    j.until("this build to finish what the older one left", 300, lambda: set(statuses(later).values()) == {"completed"}, 1)
    ended = settled(waiting, "this build to settle the older one's change")
    j.until("both runs that were being worked on to settle", 600, lambda: not {"pending", "queued", "running"} & set(statuses([first, second]).values()), 1)
    result["being_worked_on"] = statuses([first, second])
    again = j.call("POST", f"/api/approvals/{waiting['run']}/approve", waiting["reviewer"], org=waiting["org"], body={}, ok=None)
    time.sleep(j.RECOVERY_INTERVAL_S + 15)  # A later sweep repeats nothing either.
    result["forward_again"] = {"status": ended["status"], "writes": len(j.writes_of(waiting)), "receipts": j.receipts_of(waiting),
                               "approved_twice": [again.status_code, again.text[:200]], "queue": queued()}
    # A change whose answer was lost may end as done or as held for a person. Whether it happened isn't in doubt here: it did.
    check("going_forward_again_repeats_nothing_and_leaves_nothing_waiting", len(j.writes_of(waiting)) == 1 and len(j.receipts_of(waiting)) == 1
          and again.status_code in (400, 409) and len(j.writes_of(writing)) == 1 and sum(queued().values()) == 0, result["forward_again"])
    now = audit(orgs)
    check("the_audit_trail_survives_both_moves", not [key for key, value in before.items() if now.get(key) != value])
    check("the_removed_reviewer_never_gets_back_in", j.told(the_removed(finished, finished["run"])))
    faults = result["charges"] = {n: j.charge_faults(j.all_runs(case), j.charges_of(case)) for n, case in enumerate(cases)}
    check("every_run_was_charged_once", not any(faults.values()), faults)
    if missed:
        raise SystemExit(f"FIRST_BREAK: {', '.join(missed)}")
