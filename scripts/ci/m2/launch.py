"""journey.py launch MINUTES: the launch load the founder approved as an engineering target (gap ledger, M3-01).

25 active workspaces and 200 inactive ones with history. 50 people signed in, 100 in the burst. Of what they do, 60% is
reading, 25% asking, 10% starting runs and 5% deciding, so half the runs need an approval. 10 runs start a minute for
MINUTES; the target is 60, and anything shorter only tries the script. Then one workspace queues 200 runs in a minute
while twice as many people carry on, and a quiet workspace's reads are compared with the same reads taken alone.

Work is due on a fixed clock. Late, failed and timed-out requests are counted, never dropped. The model and the connected
app are stand-ins with a fixed pace. One CI machine carries the database, the queue, the API, the stand-ins and the people,
so this can miss a mark that separate machines would meet, and it promises no capacity. No browser and no Voice here.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import redis
import speed
import stages
from offboarding import sql
from psycopg.types.json import Jsonb

import __main__ as j

ACTIVE, INACTIVE, BURST_RUNS, QUIET, KILLED_RUNS = 25, 200, 200, 4, 40
READS_PER_MINUTE, ASKS_PER_MINUTE, STARTS_PER_MINUTE = 60, 25, 10  # And 5 decisions: every other run needs one.
QUIET_READS_PER_SECOND, COMPARE_S, HUMAN_WAIT_S, DRAIN_S, SIGN_IN_AGAIN_S = 8, 120, 5, 600, 1800
PROCESSES = int(os.environ.get("M2_API_PROCESSES") or 1)
assert not os.environ.get("M2_PAGES_APART") or os.environ.get("M2_PAGES_SERVER"), "M2_PAGES_APART compares the page server, so it needs M2_PAGES_SERVER"
PAGES_SERVER = bool(os.environ.get("M2_PAGES_SERVER"))  # The scored profile with the process that only answers page reads beside the main one.
LIMITS = {"read_p95_s": 0.5, "read_p99_s": 1.5, "approval_to_first_step_p95_s": 2.0, "quiet_beside_busy_p95_ratio": 1.5,
          "sustained_error_rate": 0.001, "burst_error_rate": 0.01, "own_runs_ahead_per_other_workspace": 1}
FINE = (200, 201, 202)
CHECK_HOLD_MS = 500  # The old check held it for over 4,000 ms; other work under load has held it for up to 384.
HANDED_ON = ("read_tool_classical", "defer_connector_tool_proposal", "defer_classical_tool_sse")  # The live path decides to read an app and hands that on by design.


class Requests(j.Arrivals):
    """The same fixed clock, for a hundred people."""

    def __init__(self) -> None:
        super().__init__(senders=128, timeout=30)


def copied(db, table: str, where: str, value: str, **changed) -> None:
    """Another row like this one, with these columns changed."""
    db.execute(f"INSERT INTO {table} SELECT (jsonb_populate_record(NULL::{table}, to_jsonb(t) || %s)).* FROM {table} t WHERE {where} = %s",
               (Jsonb(changed), value))


def workflows(case: dict) -> None:
    """One that changes the ticket and needs an approval, and one with no outside effect that needs none."""
    who, org = case["requester"], case["org"]
    nodes = {"approved": {"id": "close", "type": "connector", "name": "Mark the ticket resolved", "config": {
                 "action": j.WRITE, "connector_id": case["connector"], "params": {"ticket_id": 4242, "status": 4}}},
             "queued": {"id": "note", "type": "tool", "name": "Note", "config": {"step_type": "noop"}}}
    for kind, node in nodes.items():
        made = case[kind] = j.call("POST", "/api/workflows", who, org=org, body={"name": f"Launch {kind}", "description": "Synthetic"}).json()["id"]
        j.call("PUT", f"/api/workflows/{made}/builder", who, org=org, body={"edges": [], "nodes": [node]})
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:  # In this throwaway database only: a workspace rule that this one runs unasked.
        db.execute("INSERT INTO approval_policies (org_id, workflow_id, required_approvals, run_types) VALUES (%s, %s, 0, '{execute}')", (org, case["queued"]))


def many_workflows(case: dict) -> list[str]:
    """200 like the queued one. A workflow holds one run at a time, and the plan lets a person make ten, so these are copied."""
    made = []
    active = j.rows("SELECT active_version_id::text AS id FROM workflow_active_versions WHERE workflow_id = %s", case["queued"])[0]["id"]
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        for n in range(BURST_RUNS + 1):  # One more, to try before the clock starts.
            made.append(new := str(uuid4()))
            copied(db, "workflow_defs", "id", case["queued"], id=new, name=f"Launch queued {n}")
            copied(db, "workflows", "id", case["queued"], id=new, name=f"Launch queued {n}")
            version = str(uuid4())
            copied(db, "workflow_versions", "id", active, id=version, workflow_id=new)
            db.execute("""INSERT INTO workflow_active_versions (org_id, environment, workflow_id, active_version_id)
                SELECT org_id, environment, %s, %s FROM workflow_active_versions WHERE workflow_id = %s""", (new, version, case["queued"]))
            copied(db, "approval_policies", "workflow_id", case["queued"], id=str(uuid4()), workflow_id=new)
    return made


def more_people(case: dict) -> list[dict]:
    """Two more members who read and ask, for the burst."""
    people = [j.person("member") for _ in range(2)]
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        for who in people:
            db.execute("INSERT INTO organization_members (org_id, user_id, role) VALUES (%s, %s, 'member')", (case["org"], who["id"]))
    return people


def history(case: dict) -> dict:
    """200 workspaces nobody uses now, each with 50 finished runs copied from a real one, their steps and 40 audit entries."""
    run, org = case["warm"], case["org"]
    sql(f"""SET session_replication_role = replica;
        CREATE TEMP TABLE o AS SELECT gen_random_uuid() AS id, n FROM generate_series(1, {INACTIVE}) n;
        INSERT INTO organizations SELECT (jsonb_populate_record(NULL::organizations, to_jsonb(t)
            || jsonb_build_object('id', o.id, 'name', 'Inactive ' || o.n, 'slug', 'inactive-' || o.n || '-' || left(o.id::text, 8)))).* FROM organizations t, o WHERE t.id = '{org}';
        CREATE TEMP TABLE r AS SELECT gen_random_uuid() AS id, o.id AS org, d FROM o, generate_series(1, 50) d;
        INSERT INTO workflow_runs SELECT (jsonb_populate_record(NULL::workflow_runs, to_jsonb(t) || jsonb_build_object('id', r.id, 'org_id', r.org,
            'workflow_id', NULL, 'workflow_version_id', NULL, 'created_at', now() - r.d * interval '1 day'))).* FROM workflow_runs t, r WHERE t.id = '{run}';
        INSERT INTO workflow_steps SELECT (jsonb_populate_record(NULL::workflow_steps, to_jsonb(t)
            || jsonb_build_object('id', gen_random_uuid(), 'org_id', r.org, 'run_id', r.id))).* FROM workflow_steps t, r WHERE t.run_id = '{run}';
        INSERT INTO audit_events SELECT (jsonb_populate_record(NULL::audit_events, to_jsonb(t) || jsonb_build_object('id', gen_random_uuid(), 'org_id', o.id))).*
            FROM (SELECT * FROM audit_events WHERE org_id = '{org}' LIMIT 40) t, o;
        ANALYZE;""")
    return {t: j.rows(f"SELECT count(*)::int AS n FROM {t}")[0]["n"] for t in ("organizations", "workflow_runs", "workflow_steps", "audit_events")}


class People:
    """What everybody does on the fixed clock, and what came of it."""

    def __init__(self, cases: list[dict]) -> None:
        self.cases, self.asked, self.started, self.leaks, self.lock = cases, [], [], [], threading.Lock()
        self.reviewers = ThreadPoolExecutor(64)

    def seen(self, case: dict, answer) -> None:
        for other in self.cases:  # Every page read here is also checked for anyone else's Goal or workspace.
            if other is not case and (other["goal"] in answer.text or other["org"] in answer.text):
                with self.lock:
                    self.leaks.append([case["org"], other["org"], str(answer.url)])

    def reader(self, case: dict, n: int, to: j.Arrivals, people: int = 4):
        path = (f"/api/goals/objectives/{case['goal']}/progress", "/api/runs", "/api/approvals", "/api/goals")[n // len(self.cases) % 4]
        members = case["people"][:people]
        answer = to.ask("GET", path, members[n // (4 * len(self.cases)) % len(members)], case["org"])
        self.seen(case, answer)
        return answer

    def ask(self, _to, n: int):
        case = self.cases[n * 7 % len(self.cases)]
        who = case["people"][n % len(case["people"])]
        out = speed.text({**case, "requester": who, "more": f" (asked by the {('owner', 'reviewer', 'insider', 'member')[n % len(case['people'])]})"}, ("simple", "evidence")[n % 2], trace=False)
        with self.lock:
            self.asked.append({"kind": ("simple", "evidence")[n % 2], **out})
        return SimpleNamespace(status_code=200 if out["good"] else f"no good answer: {out['status']}")

    def start(self, to, n: int):
        case, kind = self.cases[(n // 2) % len(self.cases)], ("approved", "queued")[n % 2]
        return self.begin(to, case, kind, case[kind])

    def begin(self, to, case: dict, kind: str, workflow: str):
        """Counted even if its answer never comes. One that needs an approval gets it from someone else after a fixed wait."""
        entry = {"kind": kind, "org": case["org"], "at": time.time(), "run": None}
        with self.lock:
            self.started.append(entry)
        answer = to.ask("POST", "/api/workflows/execute", case["requester"], case["org"], {"workflow_id": workflow, "parameters": {}})
        entry["status"] = answer.status_code
        if answer.status_code in FINE:
            entry["run"] = answer.json()["run_id"]
            if kind == "approved":
                entry["decision"] = self.reviewers.submit(self.decide, case, entry, time.time() + HUMAN_WAIT_S)
        return answer

    def decide(self, case: dict, entry: dict, due: float) -> None:
        time.sleep(max(0, due - time.time()))
        entry["approved_at"] = time.time()
        try:
            entry["approval"] = j.call("POST", f"/api/approvals/{entry['run']}/approve", case["reviewer"], org=case["org"], body={}, ok=None).status_code
        except Exception as lost:  # noqa: BLE001 - an unanswered approval is an error to count
            entry["approval"] = type(lost).__name__

    def day(self, times: float, seconds: float) -> Requests:
        lane = Requests()
        lane.every("read", times * READS_PER_MINUTE / 60, seconds, lambda to, n: self.reader(self.cases[n % len(self.cases)], n, to))
        lane.every("ask", times * ASKS_PER_MINUTE / 60, seconds, self.ask)
        lane.every("start", times * STARTS_PER_MINUTE / 60, seconds, self.start)
        return lane

    def quiet(self, cases: list[dict]) -> Requests:
        lane = Requests()
        lane.mark = {"x-m2-lane": "quiet"}
        lane.every("read", QUIET_READS_PER_SECOND, COMPARE_S, lambda to, n: self.reader(cases[n % len(cases)], n, to, 2))  # The same two people both times.
        return lane

    def sign_in_again(self, stop: threading.Event) -> None:
        """Sessions last an hour, so everybody gets a new one every half hour, a few a second."""
        while not stop.wait(SIGN_IN_AGAIN_S):
            for case in self.cases:
                for who in (*case["people"], case["reviewer"]):
                    who["token"] = j.signed_in_again(who)["token"]
                    if stop.wait(0.5):
                        return


def ended(orgs: list[str]) -> bool:
    return not j.rows("""SELECT 1 FROM workflow_runs WHERE org_id = ANY(%s::uuid[]) AND status NOT IN
        ('completed','failed','cancelled','partial_success','verification_inconclusive') AND NOT id = ANY(%s::uuid[]) LIMIT 1""", orgs, WAITING)


WAITING: list[str] = []  # Each workspace's Goal waits for its approval throughout: something to read and ask about.


def errors(told: dict, started: list[dict]) -> dict:
    """Every request that wasn't answered properly, an Ask with no usable answer included, over every request."""
    decided = [s for s in started if "approval" in s]
    bad = Counter(f"{name} {code}" for name, lane in told.items() for code, n in lane["answers"].items() for _ in range(n) if code not in ("200", "201", "202"))
    bad.update(f"decide {s['approval']}" for s in decided if s["approval"] not in FINE)
    sent = sum(lane["scheduled"] for lane in told.values()) + len(decided)
    return {"requests": sent, "failed": sum(bad.values()), "rate": round(sum(bad.values()) / sent, 5), "which": dict(bad)}


def ahead(started: list[dict], state: dict) -> list[dict]:
    """For each queued run outside the busy workspace: how many runs of each other workspace began while it waited."""
    began = sorted((state[s["run"]]["began"], s["org"]) for s in started if s["kind"] == "queued" and s["run"] and state[s["run"]]["began"])
    out = []
    for s in started:
        mine = state.get(s["run"]) if s["kind"] == "queued" else None
        if mine and mine["began"]:
            passed = Counter(org for at, org in began if mine["created"] < at < mine["began"] and org != s["org"])
            out.append({"org": s["org"], "waited_s": round(mine["began"] - mine["created"], 3), "most_from_one": max(passed.values(), default=0)})
    return out


def connections(case: dict) -> None:
    """Two sources with connection details, so the scheduled check has work beside the documents: one that answers and one that
    can't work, whose failure the workspace's admins are told of. Telling them is most of what the check does."""
    good = j.call("POST", "/api/sources", case["requester"], org=case["org"],
                  body={"name": "Order service", "type": "rest_api", "config": {"base_url": j.STUB}}).json()["id"]
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        case["sources"] = {"good": good, "broken": str(db.execute("""INSERT INTO rag_sources (org_id, title, name, type, status, environment, metadata, connection_string_encrypted)
            SELECT org_id, 'Old database', 'Old database', 'postgresql', 'connected', environment, '{"typeId": "postgresql"}', connection_string_encrypted
            FROM rag_sources WHERE id = %s RETURNING id""", (good,)).fetchone()[0])}


def held_lines() -> list[dict]:
    return [json.loads(line.split("LOOP_HELD ", 1)[1]) for log in sorted(j.OUT.glob("api*.log")) for line in log.read_text(errors="replace").splitlines() if "LOOP_HELD {" in line]


def source_check(cases: list[dict], at: dict, minutes: float) -> dict:
    """What the scheduled source check did while pages were timed in the steady part, and what it left behind."""
    orgs, since, until = [c["org"] for c in cases], at["sustained"], at["sustained"] + minutes * 60
    checked = j.rows("""SELECT coalesce(to_jsonb(a)->>'resource_id', to_jsonb(a)->>'resource') AS source, extract(epoch FROM created_at)::float AS at
        FROM audit_logs a WHERE action = 'source.sync.scheduled' AND org_id::text = ANY(%s)""", orgs)
    told = Counter(r["source"] for r in j.rows("SELECT entity_id::text AS source FROM notifications WHERE entity_type = 'source' AND org_id = ANY(%s::uuid[])", orgs))
    good, broken = ({c["sources"][k] for c in cases} for k in ("good", "broken"))
    compared = {part: sum(at[part] <= r["at"] < at[part] + COMPARE_S for r in checked) for part in ("alone", "burst")}
    timed = [r["at"] for r in checked if since <= r["at"] < until]
    ever = Counter(r["source"] for r in checked)
    checked = [r for r in checked if since <= r["at"] < until]
    during = [x for x in held_lines() if timed and min(timed) - 10 <= x["at"] <= max(timed) + 5 and not x["where"].startswith("not the loop")]
    return {"checks_while_timed": len(timed), "checks_in_the_compared_parts": compared, "lasted_s": round(max(timed) - min(timed), 1) if timed else None, "seconds_before_the_end": round(until - max(timed), 1) if timed else None,
            "longest_hold_during_it_ms": max((x["ms"] for x in during), default=0) if minutes < 60 else None, "held_by": sorted(during, key=lambda x: -x["ms"])[:5],
            "good_and_broken_checked": [len({r["source"] for r in checked} & s) for s in (good, broken)],
            "other_sources_checked": len({r["source"] for r in checked} - good - broken),
            "status": {f"{r['kind']} {r['status']}": r["n"] for r in j.rows("""SELECT CASE WHEN connection_string_encrypted IS NULL THEN 'document' WHEN type = 'rest_api' THEN 'good' ELSE 'broken' END AS kind,
                status, count(*)::int AS n FROM rag_sources WHERE org_id = ANY(%s::uuid[]) GROUP BY 1, 2""", orgs)},
            "checks_of_each_broken": sorted({ever[s] for s in broken}), "admins_told_of_the_broken": sum(told[s] > 0 for s in broken), "admins_told_of_any_other": sum(n for s, n in told.items() if s not in broken)}


def chat_path(cases: list[dict], since: float, lines: int) -> dict:
    """Which way through Chat answered, from the product's own audit, and how long each chat gave way to open pages, from its log."""
    out = {r["action"]: r["n"] for r in j.rows("""SELECT action, count(*)::int AS n FROM audit_events WHERE action LIKE 'unified_turn.%%' AND extract(epoch FROM created_at) >= %s
        AND org_id = ANY(%s::uuid[]) GROUP BY 1""", since, [c["org"] for c in cases])}
    gave = [int(n) / 1000 for n in re.findall(r"chat_perf .*'gave_way_ms': (\d+)", "\n".join(speed.logged()[lines:]))]
    out["why_not_live"] = {r["why"]: r["n"] for r in j.rows("""SELECT coalesce(metadata->>'fallthrough_reason', '?') AS why, count(*)::int AS n FROM audit_events
        WHERE action = 'unified_turn.live.fallthrough' AND extract(epoch FROM created_at) >= %s AND org_id = ANY(%s::uuid[]) GROUP BY 1""", since, [c["org"] for c in cases])}
    return {**out, "gave_way": {**j.spread(gave), "chats_that_did": sum(n > 0 for n in gave)}}


def outside(case: dict, what: str = "probe") -> subprocess.Popen:
    """Asks the same database over and over, without the API in between."""
    return subprocess.Popen([sys.executable, str(Path(__file__).with_name("stages.py")), what, j.CONFIG["API_URL"],
                             f"goals?select=*&id=eq.{case['goal']}", str(j.OUT / f"{what}.jsonl")], env={**os.environ, "M2_PROBE_KEY": j.CONFIG["SERVICE_ROLE_KEY"], "M2_PROBE_DB": j.CONFIG["DB_URL"]})


def launch(stack, minutes: float) -> None:
    began = time.time()
    if PROCESSES == 2:  # The second answers people only; the jobs and the queue's worker stay with the first.
        j.SERVERS.append(stack.start_second(GRAVITRE_BACKGROUND_JOBS="off", M2_STAGES=str(j.OUT / "stages2.jsonl") if minutes < 60 else ""))
    if PAGES_SERVER:
        j.PAGES[:] = [stack.start_pages(M2_STAGES=str(j.OUT / "stages2.jsonl") if minutes < 60 else "")]
    pids = [p.pid for p in (stack.api, stack.second, stack.pages) if p]
    with ThreadPoolExecutor(4) as pool:
        cases = list(pool.map(lambda _: j.saved_goal(), range(ACTIVE)))
        extra = list(pool.map(more_people, cases))
    stranger = j.person("outsider")
    j.call("POST", "/api/onboarding/skip", stranger, org=j.workspace(stranger)["id"], ok=None)
    j.reset_ticket()
    for case, more in zip(cases, extra):
        j.use_up_the_allowance(case)
        workflows(case)
        speed.documents(case)  # So a chat's document search finds something, as it would in use.
        speed.let_in(case, more[0])  # The third to ask, "insider".
        case["people"] = [case["requester"], case["reviewer"]]
        j.call("POST", f"/api/goals/objectives/{case['goal']}/execute", case["requester"], org=case["org"], body={"revisionId": case["revision"]})
        case["waiting"] = j.runs_of(case)[0]["run_id"]
        WAITING.append(case["waiting"])
    j.http.post(f"{j.STUB}/_m2/pace", json=speed.PACE)
    people = People(cases)
    warm = Requests()  # One of everything first, so no phase pays for a cold start.
    warm.due = [(0, "warm", lambda to, _n: people.begin(to, cases[0], "approved", cases[0]["approved"]), 0),
                (0, "warm", lambda to, _n: people.begin(to, cases[0], "queued", cases[0]["queued"]), 0)]
    with warm:
        pass
    for kind in ("simple", "evidence"):
        speed.text(cases[0], kind, trace=False)
    people.started[0]["decision"].result(120)
    orgs = [c["org"] for c in cases]
    j.until("the first runs", 120, lambda: ended(orgs))
    cases[0]["warm"] = people.started[0]["run"]
    result = j.EVIDENCE["launch"] = {
        "label": "Synthetic, everything on one CI machine. An engineering test against an approved target, not a promise of capacity.",
        "api_processes": PROCESSES, "a_server_for_pages": PAGES_SERVER, "minutes": minutes, "full_length": minutes >= 60, "limits": LIMITS, "stand_in_pace_s": speed.PACE,
        "machine": {"cores": os.cpu_count(), "model": next((x.split(":", 1)[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines() if x.startswith("model name")), None)}, "rows_after_history": history(cases[0]), "setup_s": round(time.time() - began),
        "not_measured_here": ["browser", "Voice", "real model and app time", "a full restore (its own test)"]}
    loud, quiet, burst = cases[-1], cases[:QUIET], many_workflows(cases[-1])
    tried, one = Requests(), burst.pop()
    tried.due = [(0, "tried", lambda to, _n: people.begin(to, loud, "queued", one), 0)]
    with tried:
        pass
    assert people.started[-1]["status"] in FINE, "a copied workflow doesn't start"
    j.until("the copied workflow's run", 120, lambda: ended(orgs))
    j.save()
    print("ready", result["setup_s"], result["rows_after_history"], flush=True)

    if minutes < 60:  # From outside the API: is the database, or the machine, slower in the burst?
        probe = outside(quiet[0])
        time.sleep(1)
    work = stages.Statements(j.CONFIG["DB_URL"]) if minutes < 60 else None
    # The check runs every five minutes. Placed so that it falls in the steady part, where pages and chats are both timed, and
    # in neither of the two parts whose p95 are compared: in one of them alone it would bend the ratio, as in trial 19.
    ticks = sum("source_sync_tick" in line for line in speed.logged())
    j.until("a scheduled source check to pass", 400, lambda: sum("source_sync_tick" in line for line in speed.logged()) > ticks, 1)
    for case in cases:
        connections(case)
    time.sleep(35)
    measured_from = len(speed.logged())
    if work:
        work.take("alone")
    j.SENT_TO.clear()
    at = {"alone": time.time()}
    used = {"alone": machine()}
    result["alone"] = lane_alone(people, quiet)
    used["alone"] = machine_used(used["alone"], machine())
    if work:
        work.take("alone_ended")
    at["sustained"] = time.time()
    stop = threading.Event()
    threading.Thread(target=people.sign_in_again, args=(stop,), daemon=True).start()
    first, before, lines = len(people.started), len(people.asked), len(speed.logged())
    day = people.day(1, minutes * 60)
    with j.Cores(*pids) as cores, day:
        while day.clock.is_alive():
            time.sleep(min(60, minutes * 6))
            print(f"{(time.time() - day.began) / 60:.0f} min, {len(day.done)} answered", flush=True)
    sustained = people.started[first:]
    result["sustained"] = {**day.told(), "api_cores": cores.cores}
    settle(people, sustained)
    j.until("the sustained runs", DRAIN_S, lambda: ended(orgs), 2)
    asked = len(people.asked)
    result["documents"] = {"sustained": {**speed.searches(speed.logged()[lines:]), **speed.papers(at["sustained"]), "chats": asked - before}}
    lines = len(speed.logged())
    j.save()

    for case, more in zip(cases, extra):  # A hundred people from here.
        case["people"] += more
    first = len(people.started)
    if work:
        work.take("burst")
    at["burst"] = time.time()
    crowd, watch, flood = people.day(2, COMPARE_S), people.quiet(quiet), Requests()
    flood.every("start", BURST_RUNS / 60, 60, lambda to, n: people.begin(to, loud, "queued", burst[n]))
    spy = None
    if os.environ.get("M2_LOOK") and minutes < 60:  # Which code holds the interpreter in the burst (of the first API process). It slows the API a little: to find a cause, not to score.
        spy = subprocess.Popen([str(Path(sys.executable).with_name("py-spy")), "record", "--gil", "--nonblocking", "-r", "200", "-d", str(COMPARE_S), "-f", "raw",
                                "-o", str(j.OUT / "profile.txt"), "--pid", str(stack.api.pid)], stdout=subprocess.DEVNULL, stderr=(j.OUT / "py-spy.log").open("w"))
    used["burst"] = machine()
    if minutes < 60:
        threading.Thread(target=how_busy, args=(pids, result.setdefault("busy_every_5_s", [])), daemon=True).start()
    with j.Cores(*pids) as cores, crowd, watch:
        time.sleep(15)
        with flood:
            time.sleep(20)
            tried = j.attempts(cases[1], stranger, cases[1]["waiting"])
    began = time.time()
    used["burst"] = machine_used(used["burst"], machine())
    if work:
        work.take("burst_ended")
    if spy:
        try:
            result["profile_exit"] = spy.wait(120)
        except subprocess.TimeoutExpired:
            spy.kill()
            result["profile_exit"] = "did not stop"
    result["machine_used"] = used
    crowded = people.started[first:]
    result["burst"] = {**crowd.told(), "flood": flood.told()["start"], "quiet": watch.told()["read"], "api_cores": cores.cores}
    settle(people, crowded)
    j.until("the burst's runs", DRAIN_S, lambda: ended(orgs), 1)
    result["burst"]["drained_after_s"] = round(time.time() - began, 1)
    result["documents"]["burst"] = {**speed.searches(speed.logged()[lines:]), **speed.papers(at["burst"]), "chats": len(people.asked) - asked}
    stop.set()
    result["source_check"] = source_check(cases, at, minutes)
    result["chat_path"] = chat_path(cases, at["alone"], measured_from)
    result["api_memory_mb"] = [round(int(re.search(r"VmRSS:\s+(\d+)", Path(f"/proc/{pid}/status").read_text())[1]) / 1024) for pid in pids]
    if stack.second:  # It answered people the whole time, and did nothing else.
        children = [Path(f"/proc/{c}/cmdline").read_text().replace("\0", " ")[:200] for t in Path(f"/proc/{stack.second.pid}/task").iterdir()
                    for c in (t / "children").read_text().split()]
        result["second_server"] = {"running": stack.second.poll() is None, "programs_it_started": children, "requests_sent_to_each": list(j.SENT_TO.values()),
                                   "said_jobs_are_off": "background jobs are off in this process" in (j.OUT / "api2.log").read_text()}
    if stack.pages:
        reads = [result["alone"], result["sustained"]["read"], result["burst"]["read"], result["burst"]["quiet"]]
        try:
            did = stack.pages_did()
        except OSError as gone:  # Its mark is then missed, and the others still judged.
            did = {"running": False, "said_jobs_are_off": False, "changes_it_refused": [], "asked_wrongly": 0, "programs_it_started": [], "broke": repr(gone)}
        result["pages_server"] = {**did, "requests_sent_to_each": dict(j.SENT_TO), "sent_to_it": j.SENT_TO.get(j.PAGES[0], 0), "page_reads_due": sum(x["scheduled"] for x in reads)}
    if minutes < 60:
        probe.terminate()
        result["database_work"] = work.told({"alone": ("alone", "alone_ended"), "burst": ("burst", "burst_ended")})
        result["loop_held"] = loop_held(at, time.time())
        result["where_quiet_reads_waited"] = stages.told([p for p in (j.OUT / "stages.jsonl", j.OUT / "stages2.jsonl", j.OUT / "probe.jsonl") if p.exists()], {
            "alone": (at["alone"], at["alone"] + COMPARE_S), "burst": (at["burst"], at["burst"] + COMPARE_S)})
    if os.environ.get("M2_CONTROL") and minutes < 60:
        control = result["control"] = {}
        try:
            beside_other_work(people, quiet, used, control)
        except BaseException as broke:  # noqa: BLE001 - what was scored before this is still judged
            control["broke"] = f"{type(broke).__name__}: {broke}"[:300]
    killed = result["worker_killed"] = {}
    try:
        worker_killed(stack, people, loud, burst[:KILLED_RUNS], killed)
    except BaseException as broke:  # noqa: BLE001 - the hour before this is still judged, and this part is marked as missed
        killed["broke"] = f"{type(broke).__name__}: {broke}"[:300]
    try:
        report(result, people, cases, sustained, crowded, asked, loud, stranger, tried)
    finally:  # Also when a mark was missed. It adds to the evidence and changes no mark.
        if os.environ.get("M2_BEFORE") and minutes < 60:
            import before_after

            before_after.compare(stack, sys.modules[__name__], people, quiet, loud, burst)
        if os.environ.get("M2_PAGES_APART") and minutes < 60 and stack.pages:
            apart = result["pages_apart"] = {"order": ORDER, "bursts": []}
            probe = outside(quiet[0])
            try:
                pages_apart(stack, people, quiet, loud, burst, apart["bursts"])
            except BaseException as broke:  # noqa: BLE001
                apart["broke"] = f"{type(broke).__name__}: {broke}"[:300]
            probe.terminate()
            apart["seen_from_another_workspace"] = people.leaks[:10]
            j.save()
            try:
                apart["pages_server_after"] = stack.pages_did()
                apart["pages_server_killed"] = pages_server_killed(stack, quiet[0])
            except BaseException as broke:  # noqa: BLE001
                apart["pages_server_killed"] = {"broke": f"{type(broke).__name__}: {broke}"[:300]}
            j.save()


ORDER = ["apart", "together", "together", "apart"]  # So whatever drifts on this machine meanwhile falls on both alike.


def pages_server_killed(stack, case: dict) -> dict:
    """The page process dies at once and is started again at once. Its start-up time only, without what a host needs to notice. How long a page read fails, and that the main server goes on.
    Nothing sends the reads to the main server meanwhile: that isn't built."""
    seen, over = [], threading.Event()
    head = {"Authorization": "Bearer " + case["requester"]["token"], "x-org-id": case["org"]}

    def read(base: str) -> None:
        while not over.is_set():
            try:
                said = j.httpx.get(base + "/api/goals", headers=head, timeout=5, trust_env=False).status_code
            except j.httpx.HTTPError as lost:
                said = type(lost).__name__
            seen.append((time.time(), base, said))
            time.sleep(0.05)
    pages = j.PAGES[0] if j.PAGES else f"http://127.0.0.1:{j.API_PORT + 2}"
    readers = [threading.Thread(target=read, args=(base,), daemon=True) for base in (pages, j.API)]
    for reader in readers:
        reader.start()
    time.sleep(2)
    killed = time.time()
    stack.pages.kill()
    stack.pages.wait(30)
    stack.start_pages()
    time.sleep(3)
    over.set()
    for reader in readers:
        reader.join(10)
    mine = [(at, said) for at, base, said in seen if base == pages]
    failed = [at for at, said in mine if said != 200]
    return {"page_reads_failed": len(failed), "answered_again_after_s": round(min((at for at, said in mine if said == 200 and at > max(failed, default=killed)), default=-1) - killed, 2),
            "answers": dict(Counter(str(said) for _, said in mine)), "main_server_answers": dict(Counter(str(said) for _, base, said in seen if base != pages))}


def approvals(started: list[dict]) -> dict:
    """What came of the changes people approved: how soon each began and was verified, and whether it was made once with one receipt."""
    approved = {s["run"]: s for s in started if s["kind"] == "approved" and s["run"]}
    state = {r["id"]: r for r in j.rows("""SELECT r.id::text AS id, r.status, extract(epoch FROM r.completed_at)::float AS completed,
        (SELECT extract(epoch FROM min(s.started_at))::float FROM workflow_steps s WHERE s.run_id = r.id) AS began,
        (SELECT count(*)::int FROM write_invoke_idempotency w WHERE w.authority_run_id::text = r.id::text AND w.status = 'completed' AND w.dispatch_committed_at IS NOT NULL) AS receipts
        FROM workflow_runs r WHERE r.id = ANY(%s::uuid[])""", list(approved))}
    fine = [(approved[k], v) for k, v in state.items() if v["status"] == "completed" and v["receipts"] == 1 and approved[k].get("approval") in FINE]
    return {"approved": sum(s["kind"] == "approved" for s in started), "verified_once": len(fine), "first_step_s": [round(v["began"] - s["approved_at"], 4) for s, v in fine],
            "to_first_step": j.spread([v["began"] - s["approved_at"] for s, v in fine]), "to_result": j.spread([v["completed"] - s["approved_at"] for s, v in fine])}


def job_starts(started: list[dict], busy: str) -> dict:
    """How long a queued run waited between being saved and its first step: the busy workspace's, and everyone else's."""
    state = {r["id"]: r for r in j.rows("""SELECT r.id::text AS id, extract(epoch FROM r.created_at)::float AS created,
        (SELECT extract(epoch FROM min(s.started_at))::float FROM workflow_steps s WHERE s.run_id = r.id) AS began
        FROM workflow_runs r WHERE r.id = ANY(%s::uuid[])""", [s["run"] for s in started if s["run"]])}
    waits = ahead(started, state)
    return {"busy_s": [w["waited_s"] for w in waits if w["org"] == busy], "others_s": [w["waited_s"] for w in waits if w["org"] != busy],
            "busy": j.spread([w["waited_s"] for w in waits if w["org"] == busy]), "others": j.spread([w["waited_s"] for w in waits if w["org"] != busy]),
            "never_began": sum(s["kind"] == "queued" and bool(s["run"]) for s in started) - len(waits)}


def pages_apart(stack, people: People, quiet: list[dict], loud: dict, burst: list[str], out: list) -> None:
    """On one machine, the same reads and the same burst with one server for everything, and with the process that only answers page
    reads beside it. Both run throughout; only where a page read goes differs. Judged by the rule in the gap ledger, set before."""
    second = j.PAGES[0]
    orgs = [c["org"] for c in people.cases]
    for case in people.cases:
        for who in (*case["people"], case["reviewer"]):  # A session lasts an hour, and this part ends close to it.
            who["token"] = j.signed_in_again(who)["token"]
    for case in people.cases:  # So its first pages aren't timed cold.
        for path in (f"/api/goals/objectives/{case['goal']}/progress", "/api/runs", "/api/approvals", "/api/goals"):
            for server in (second, j.API):
                j.http.get(server + path, headers={"Authorization": "Bearer " + case["requester"]["token"], "x-org-id": case["org"]}).raise_for_status()

    def checks() -> int:
        return sum("source_sync_tick" in line for line in speed.logged())
    for how in ORDER:
        ticks = checks()  # Every five minutes: each pair of parts goes between two of them.
        j.until("a scheduled source check to pass", 400, lambda: checks() > ticks, 1)
        time.sleep(20)
        ticks = checks()
        j.PAGES[:] = [second] if how == "apart" else []
        j.SENT_TO.clear()
        one: dict = {"how": how, "at": {"alone": time.time()}}
        out.append(one)
        one["alone"] = lane_alone(people, quiet)
        started, asks = len(people.started), len(people.asked)
        written = Counter(w["connection_id"] for w in j.fixture()["writes"])
        crowd, watch, flood = people.day(2, COMPARE_S), people.quiet(quiet), Requests()
        flood.every("start", BURST_RUNS / 60, 60, lambda to, n: people.begin(to, loud, "queued", burst[n]))
        one["at"]["burst"], before = time.time(), machine()
        with j.Cores(stack.api.pid) as first, j.Cores(stack.pages.pid) as other, crowd, watch:
            time.sleep(15)
            with flood:
                pass
        used = machine_used(before, machine())
        one["source_checks"] = checks() - ticks
        settle(people, people.started[started:])
        j.until("this burst's runs", DRAIN_S, lambda: ended(orgs), 1)
        told = {**crowd.told(), "flood": flood.told()["start"], "quiet": watch.told()["read"]}
        good = [a for a in people.asked[asks:] if a["good"]]
        written = Counter(w["connection_id"] for w in j.fixture()["writes"]) - written
        wanted = Counter(s["org"] for s in people.started[started:] if s["kind"] == "approved" and s["run"])
        one["changes_received_and_approved"] = {c["org"]: [written[c["connection"]], wanted[c["org"]]] for c in people.cases if written[c["connection"]] or wanted[c["org"]]}
        one["page_reads_due"] = one["alone"]["scheduled"] + told["read"]["scheduled"] + told["quiet"]["scheduled"]
        one["samples_s"] = {"simple": [round(a["useful_s"], 4) for a in good if a["kind"] == "simple"], "evidence": [round(a["useful_s"], 4) for a in good if a["kind"] == "evidence"],
                            **{name: [round(d[3] - d[1], 4) for d in lane.done if d[0] == what and d[4] in (200, 201, 202)]
                               for name, lane, what in (("start_others", crowd, "start"), ("start_busy", flood, "start"), ("quiet_burst", watch, "read"))}}
        began = [s["run"] for s in people.started[started:] if s["run"]]
        one["runs"] = {"started": len(people.started) - started, "ended": {r["status"]: r["n"] for r in j.rows(
            "SELECT status, count(*)::int AS n FROM workflow_runs WHERE id = ANY(%s::uuid[]) GROUP BY 1", began)}}
        one.update(told, machine=used, cores=[first.cores, other.cores], approvals=approvals(people.started[started:]), job_starts=job_starts(people.started[started:], loud["org"]), sent_to_each=dict(j.SENT_TO), errors=errors(told, people.started[started:]),
                   ask_times={kind: {leg: j.spread([a[leg] for a in good if a["kind"] == kind]) for leg in ("useful_s", "complete_s")} for kind in ("simple", "evidence")},
                   p95_ratio=round(told["quiet"]["from_due"]["p95_s"] / one["alone"]["from_due"]["p95_s"], 2))
        j.save()


def worker_killed(stack, people: People, case: dict, workflows_: list[str], out: dict) -> None:
    """The queue's own process is killed while it is in the middle of a run and others wait. All must still finish, charged
    once, and those that only waited done once. These runs change nothing outside; a kill during a change is the restart test's."""
    def worker() -> int:
        found = subprocess.run(["pgrep", "-P", str(stack.api.pid), "-f", "workflow_worker_process"], capture_output=True, text=True).stdout.split()
        return int(found[0]) if len(found) == 1 else 0

    claims, waiting = "gravitre:workflow-runs:claims", "gravitre:workflow-runs:org:*"
    with redis.from_url(stack.env["REDIS_URL"], decode_responses=True) as line:
        j.until("the queue to be empty", 60, lambda: not line.hlen(claims), 0.5)
        first, started, before = worker(), Requests(), len(people.started)
        assert first, "no separate worker to kill"
        started.due = [(0, "start", lambda to, n: people.begin(to, case, "queued", workflows_[n]), n) for n in range(len(workflows_))]
        os.kill(first, signal.SIGSTOP)  # Held still while the runs are asked for, so all but the first really wait.
        with started:
            pass
        os.kill(first, signal.SIGCONT)
        until = time.time() + 30
        while time.time() < until and not line.hlen(claims):
            pass
        os.kill(first, signal.SIGKILL)  # The first run has only just been taken.
        out.update(at=time.time(), waiting_when_killed=sum(line.llen(k) for k in line.scan_iter(waiting)),
                   held=[json.loads(x)["run_id"] for x in line.hvals(claims)])
        out["held_status"] = [r["status"] for r in j.rows("SELECT status FROM workflow_runs WHERE id = ANY(%s::uuid[])", out["held"])]
    out["runs"] = [s["run"] for s in people.started[before:] if s.get("status") in FINE and s["run"]]
    out["answers"] = Counter(str(answer) for _name, _due, _sent, _ended, answer in started.done)  # All due at once: no rate to tell.
    j.until("another worker", 60, lambda: worker() not in (0, first), 0.2)
    j.until("the runs of the killed worker", 300, lambda: ended([case["org"]]), 1)
    out["all_done_after_s"] = round(time.time() - out["at"], 1)
    done = Counter(re.findall(r"workflow_worker_completed org_id=\S+ run_id=(\S+)", (j.OUT / "api.log").read_text(errors="replace")))
    steps = {r["run"]: r["n"] for r in j.rows("SELECT run_id::text AS run, count(*)::int AS n FROM workflow_steps WHERE run_id = ANY(%s::uuid[]) GROUP BY 1", out["runs"])}
    out["waited_but_not_done_once"] = [[r, done[r], steps.get(r)] for r in out["runs"] if r not in out["held"] and (done[r], steps.get(r)) != (1, 1)]
    out["held_steps"] = [steps.get(r) for r in out["held"]]
    out["held_finished_after_s"] = [round(r["at"] - out["at"], 1) for r in j.rows(
        "SELECT extract(epoch FROM completed_at)::float AS at FROM workflow_runs WHERE id = ANY(%s::uuid[]) AND status = 'completed'", out["held"])]


def machine() -> dict:
    """Processor seconds so far: busy, taken by the host for others, and by program."""
    ticks = [int(n) / os.sysconf("SC_CLK_TCK") for n in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
    by: Counter = Counter()
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            pid, name = int(stat.parent.name), stat.read_text().split("(", 1)[1].rsplit(")", 1)[0]
            script = [Path(w).name for w in (stat.parent / "cmdline").read_text().split("\0") if w.endswith(".py")] if name.startswith("python") else []
            by[" ".join([name, *script[:1]])] += j.cpu_seconds(pid)
        except (OSError, IndexError, ValueError):  # It ended meanwhile.
            continue
    return {"at": time.time(), "busy": sum(ticks) - ticks[3] - ticks[4] - ticks[7], "taken": ticks[7], "by": by}


def machine_used(before: dict, after: dict) -> dict:
    """Mean cores in between. Programs that began and ended in between are only in the total."""
    took = after["at"] - before["at"]
    return {"cores": round((after["busy"] - before["busy"]) / took, 2), "taken_by_the_host": round((after["taken"] - before["taken"]) / took, 3),
            "by_program": {k: round(n / took, 2) for k, n in (after["by"] - before["by"]).most_common(12) if n / took >= 0.01}}


BURN = """import json, sys, time
share, row, until = float(sys.argv[1]), {str(n): [n] * 20 for n in range(40)}, time.time() + float(sys.argv[2])
while time.time() < until:
    began = time.time()
    while time.time() - began < 0.004:
        json.loads(json.dumps(row))
    time.sleep(0.004 / share - 0.004)
"""


def beside_other_work(people: People, quiet: list[dict], used: dict, out: dict) -> None:
    """A control, never scored. The same reads twice more: with nothing else, then beside programs that have nothing to do with
    Gravitre and use as much processor as the burst added: what that amount of work costs a read here, whoever does it. It says nothing
    of the API's own interpreter, the database's queues, memory traffic or uneven load, so it is gentler than a real burst."""
    def checks() -> int:
        return sum("source_sync_tick" in line for line in speed.logged())
    ticks = checks()  # Every five minutes. Both halves go between two of them.
    j.until("a scheduled source check to pass", 400, lambda: checks() > ticks, 1)
    time.sleep(20)
    ticks = checks()
    extra = max(0.2, used["burst"]["cores"] - used["alone"]["cores"])
    out["cores_added"] = round(extra, 2)
    before = machine()
    out["alone_again"] = lane_alone(people, quiet)
    after = machine()
    out["machine_alone_again"] = machine_used(before, after)
    out["source_checks"] = [checks() - ticks]
    burners = [subprocess.Popen([sys.executable, "-c", BURN, str(min(0.95, extra / 4)), str(COMPARE_S + 60)]) for _ in range(4)]
    try:
        time.sleep(2)
        before = machine()
        out["beside_it"] = lane_alone(people, quiet)
        out["machine_beside_it"] = machine_used(before, machine())
        out["source_checks"].append(checks() - ticks - out["source_checks"][0])
    finally:
        for burner in burners:
            burner.kill()
            burner.wait()
    out["p95_ratio"] = round(out["beside_it"]["from_due"]["p95_s"] / out["alone_again"]["from_due"]["p95_s"], 2)


def how_busy(pids: list[int], out: list) -> None:
    """Processor cores in use by the API and by the whole machine, every five seconds of the burst."""
    def now() -> tuple[float, float, float]:
        ticks = [int(n) for n in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
        return time.time(), sum(map(j.cpu_seconds, pids)), (sum(ticks) - ticks[3] - ticks[4]) / os.sysconf("SC_CLK_TCK")
    before = now()
    for _ in range(int(COMPARE_S // 5)):
        time.sleep(5)
        after = now()
        out.append({"api": round((after[1] - before[1]) / (after[0] - before[0]), 2), "machine": round((after[2] - before[2]) / (after[0] - before[0]), 2)})
        before = after


def loop_held(began: dict, ended_at: float) -> dict:
    """What watch_loop.py saw, for each phase: how often and how long the API's event loop was held, and by what."""
    lines = held_lines()
    ends = [*list(began.values())[1:], ended_at]
    out = {}
    for (name, start), end in zip(began.items(), ends):
        mine = [x for x in lines if start <= x["at"] < end]
        by = defaultdict(list)
        for x in mine:
            by[x["where"]].append(x["ms"])
        out[name] = {"times": len(mine), "total_ms": sum(x["ms"] for x in mine), "longest_ms": max((x["ms"] for x in mine), default=0),
                     "by": [{"total_ms": sum(ms), "times": len(ms), "longest_ms": max(ms), "where": where} for where, ms in sorted(by.items(), key=lambda b: -sum(b[1]))[:12]]}
    return out


def lane_alone(people: People, quiet: list[dict]) -> dict:
    with people.quiet(quiet) as lane:
        pass
    return lane.told()["read"]


def settle(people: People, started: list[dict]) -> None:
    for entry in started:
        if "decision" in entry:
            entry.pop("decision").result(180)


def second_copies(orgs: list[str]) -> dict:
    """Runs and their steps are kept twice, and so is the audit trail (ECO-014, DEC-007, DEC-008, DEC-019). Do these columns agree?
    A run's second copy is made again from the first, inside a transaction that is thrown away, and must not change."""
    told = {"runs": ("workflow_runs", "status, approval_status, completed_at, error_message"), "run_steps": ("workflow_steps", "status, name, order_index, completed_at")}
    out: dict = {}
    with psycopg.connect(j.CONFIG["DB_URL"], options="-c lock_timeout=5000 -c statement_timeout=60000") as db:
        def copies() -> dict:
            return {t: {str(r[0]): r[1:] for r in db.execute(f"SELECT id, {what} FROM {t} WHERE org_id = ANY(%s::uuid[])", (orgs,)).fetchall()} for t, (_, what) in told.items()}
        now = copies()
        first = {t: {str(r[0]) for r in db.execute(f"SELECT id FROM {source} WHERE org_id = ANY(%s::uuid[])", (orgs,)).fetchall()} for t, (source, _) in told.items()}
        for run in first["runs"]:
            db.execute("SELECT refresh_workflow_run_projection(%s)", (run,))
        fresh = copies()
        db.rollback()
        for t, (_, what) in told.items():
            differ = [[k, str(now[t][k]), str(fresh[t].get(k))] for k in now[t].keys() & first[t] if now[t][k] != fresh[t].get(k)]
            missing = first[t] - now[t].keys()
            of = Counter(r[0] for r in db.execute("SELECT r.status FROM workflow_steps s JOIN workflow_runs r ON r.id = s.run_id WHERE s.id = ANY(%s::uuid[])", (list(missing),)).fetchall()) if t == "run_steps" else {}
            out[t] = {"compared": what, "missing_by_status_of_the_run": dict(of), "originals": len(first[t]), "missing": len(missing), "without_an_original": len(now[t].keys() - first[t]), "different": len(differ), "for_example": differ[:5]}
        # Entries of the same act are counted in both tables. The product keeps those without a person's or a resource's id in audit_logs only.
        kept = {}
        for t in ("audit_events", "audit_logs"):
            kept[t] = Counter({tuple(r[:5]): r[5] for r in db.execute(f"""SELECT org_id::text, action, resource_type, to_jsonb(a)->>'resource_id', to_jsonb(a)->>'actor_id', count(*)::int
                FROM {t} a WHERE org_id::text = ANY(%s) GROUP BY 1, 2, 3, 4, 5""", (orgs,)).fetchall()})
        for t, other in (("audit_events", "audit_logs"), ("audit_logs", "audit_events")):
            by: dict = {"with_both_ids": Counter(), "without_an_id": Counter()}
            for (_, action, _, resource, actor), n in (kept[t] - kept[other]).items():
                by["with_both_ids" if resource and actor else "without_an_id"][action] += n
            out[t] = {"entries": sum(kept[t].values()), "more_than_in_the_other": {k: dict(v.most_common(40)) for k, v in by.items()}}
    return out


def report(result, people, cases, sustained, crowded, asked, loud, stranger, tried) -> None:
    orgs = [c["org"] for c in cases]
    everything = [r for r in j.rows("""SELECT r.id::text AS run_id, r.org_id::text AS org, r.status, extract(epoch FROM r.created_at)::float AS created,
        extract(epoch FROM r.completed_at)::float AS completed, (SELECT extract(epoch FROM min(s.started_at))::float FROM workflow_steps s WHERE s.run_id = r.id) AS began
        FROM workflow_runs r WHERE r.org_id = ANY(%s::uuid[])""", orgs) if r["run_id"] not in WAITING]
    state = {r["run_id"]: r for r in everything}
    known = {s["run"] for s in people.started if s["run"]}
    after = {"sustained": sustained, "burst": crowded}
    for name, started in after.items():
        decided = [s for s in started if s.get("approval") in FINE and state[s["run"]]["began"]]
        done = [s for s in decided if state[s["run"]]["completed"]]
        told = {k: v for k, v in result[name].items() if isinstance(v, dict) and "answers" in v}
        waits = ahead(started, state)
        result[name].update(
            errors=errors(told, started),
            approval_to_first_step=j.spread([state[s["run"]]["began"] - s["approved_at"] for s in decided]),
            approval_to_result=j.spread([state[s["run"]]["completed"] - s["approved_at"] for s in done]),
            queued_wait=j.spread([w["waited_s"] for w in waits if w["org"] != loud["org"]]),
            busy_workspace_wait=j.spread([w["waited_s"] for w in waits if w["org"] == loud["org"]]),
            most_runs_of_one_workspace_ahead=max((w["most_from_one"] for w in waits if w["org"] != loud["org"]), default=0))
    for name, asks in (("sustained", people.asked[:asked]), ("burst", people.asked[asked:])):
        result[name]["ask_times"] = {kind: {leg: j.spread([a[leg] for a in asks if a["kind"] == kind and a["good"]]) for leg in ("useful_s", "complete_s")}
                                     for kind in ("simple", "evidence")}
    result["asks_without_a_good_answer"] = [{k: a.get(k) for k in ("kind", "status", "error", "said")} for a in people.asked if not a["good"]][:20]
    ratio = result["quiet_beside_busy_p95_ratio"] = round(result["burst"]["quiet"]["from_due"]["p95_s"] / result["alone"]["from_due"]["p95_s"], 2)

    sent = Counter(w["connection_id"] for w in j.fixture()["writes"])
    receipts, wrong = defaultdict(list), []
    for r in j.rows("SELECT org_id::text AS org, authority_run_id::text AS run, status, dispatch_committed_at IS NOT NULL AS committed FROM write_invoke_idempotency WHERE org_id = ANY(%s::uuid[])", orgs):
        receipts[r["run"]].append([r["org"], r["status"], r["committed"]])
    approved = {s["run"]: s["org"] for s in people.started if s["kind"] == "approved" and s["run"]}
    for run, org in approved.items():
        if receipts.get(run) != [[org, "completed", True]]:
            wrong.append([run, state[run]["status"], receipts.get(run)])
    extra = [run for run in receipts if run not in approved]
    per_case = {c["org"]: [sent.get(c["connection"], 0), sum(org == c["org"] for org in approved.values())] for c in cases}
    faults = {c["org"]: found for c in cases if (found := j.charge_faults(
        [r for r in j.all_runs(c)], j.charges_of(c)))}
    result["counted"] = {"runs_started": len(people.started), "runs_kept": len(everything), "by_status": dict(Counter(r["status"] for r in everything)),
                         "never_told_to_anyone": [r["run_id"] for r in everything if r["run_id"] not in known], "answered_but_missing": sorted(known - set(state)),
                         "changes_sent": sum(sent.values()), "approved_runs": len(approved), "receipts_not_exactly_one": wrong, "receipts_of_no_approved_run": extra,
                         "charge_faults": faults, "seen_from_another_workspace": people.leaks[:10]}
    j.save()
    print(json.dumps({k: v for k, v in result.items() if k != "limits"}, indent=1), flush=True)

    try:
        result["second_copies"] = second_copies(orgs)
    except psycopg.Error as broke:  # For the findings register; no mark of this trial.
        result["second_copies"] = {"broke": f"{type(broke).__name__}: {broke}"[:300]}
    j.save()
    everyone = [result["alone"], result["sustained"]["read"], result["burst"]["read"], result["burst"]["quiet"]]
    j.EVIDENCE["checks_kept_going"] = missed = []

    def mark(name: str, passed: bool, detail=None) -> None:  # Every mark is judged, also after one is missed.
        try:
            j.check(name, passed, detail)
        except BaseException:  # noqa: BLE001 - raised again below
            missed.append(name)
    lanes = [lane for part in ("sustained", "burst") for lane in result[part].values() if isinstance(lane, dict) and "sent_late" in lane] + [result["alone"]]
    mark("the_schedule_was_kept", all(x["sent"] == x["scheduled"] and x["sent_late"] <= 0.01 * x["scheduled"] for x in lanes), [[x["scheduled"], x["sent"], x["sent_late"]] for x in lanes])
    if second := result.get("second_server"):
        mark("the_second_server_only_answered_people", second["running"] and second["said_jobs_are_off"] and len(second["requests_sent_to_each"]) == 2 and not any("resource_tracker" not in c for c in second["programs_it_started"])
             and min(second["requests_sent_to_each"]) > 0.4 * sum(second["requests_sent_to_each"]), second)
    mark("pages_were_read_in_time", all(r["from_due"]["p95_s"] <= LIMITS["read_p95_s"] and r["from_due"]["p99_s"] <= LIMITS["read_p99_s"] for r in everyone), [r["from_due"] for r in everyone])
    mark("an_approved_run_began_in_time", result["sustained"]["approval_to_first_step"].get("p95_s", 99) <= LIMITS["approval_to_first_step_p95_s"], result["sustained"]["approval_to_first_step"])
    mark("answers_searched_the_documents", all(2 * d["PAPER-SHARED"] >= d["chats"] > 0 and not any(d[k] for k in speed.SEARCH_FAILED) for d in result["documents"].values()), result["documents"])
    # In the burst an ordinary member of its department and one outside it both ask, so each must be seen to be answered from the right
    # documents. Their questions differ, so this can't show an answer kept for one being given to the other: the scorecard asks that.
    crowd = result["documents"]["burst"]
    mark("a_restricted_document_reached_no_member_outside_its_department", all(speed.kept_from_members(d) for d in result["documents"].values())
         and crowd["PAPER-SHARED by"].get("member", 0) > 0 and crowd["PAPER-KEPT by"].get("insider", 0) > 0, result["documents"])
    check = result["source_check"]
    mark("the_scheduled_source_check_ran_while_pages_were_timed", check["checks_while_timed"] >= 2 * len(cases) and check["good_and_broken_checked"] == [len(cases)] * 2, check)
    # One failed check may be a blip: the admins are told at the second.
    mark("it_called_only_the_broken_source_broken", check["other_sources_checked"] == 0 and check["admins_told_of_the_broken"] == (len(cases) if min(check["checks_of_each_broken"]) > 1 else 0) and not check["admins_told_of_any_other"]
         and set(check["status"]) == {"document connected", "good connected", "broken error"}, check)
    if "loop_held" in result:  # Not measured in the full hour, where the page times judge it.
        mark("it_did_not_hold_the_api", check["longest_hold_during_it_ms"] <= CHECK_HOLD_MS, check)
    if os.environ.get("M2_CHAT") == "live":
        path, simple = result["chat_path"], sum(a["kind"] == "simple" for a in people.asked)
        live = path.get("unified_turn.live.completed", 0)
        handed_on = sum(path["why_not_live"].get(why, 0) for why in HANDED_ON)
        mark("chats_took_the_live_path", live >= 0.9 * simple and live + handed_on >= 0.9 * len(people.asked), [path, simple, len(people.asked)])
    if served := result.get("pages_server"):
        sent = served["requests_sent_to_each"]
        mark("the_page_server_answered_pages_and_did_nothing_else", served["running"] and served["said_jobs_are_off"] and not served["changes_it_refused"] and not served["asked_wrongly"]
             and not any("resource_tracker" not in c for c in served["programs_it_started"]) and len(sent) == 2 and served["sent_to_it"] >= served["page_reads_due"] > 0, served)
    first = "gave_way_ms" in (j.ROOT / "backend/app/routers/assistant.py").read_text()
    gave = result["chat_path"]["gave_way"]
    mark("chats_gave_way_to_pages_only_where_they_should", gave["n"] > 0 and gave["chats_that_did"] <= 0.05 * gave["n"] if "pages_server" in result
         else gave["chats_that_did"] > 0 if first else gave["n"] == 0, [first, gave])  # Pages elsewhere: next to nothing to give way to.
    mark("a_quiet_workspace_stayed_quick_beside_the_busy_one", ratio <= LIMITS["quiet_beside_busy_p95_ratio"], [ratio, result["alone"]["from_due"], result["burst"]["quiet"]["from_due"]])
    mark("no_queued_run_waited_for_two_from_one_other_workspace", all(result[p]["most_runs_of_one_workspace_ahead"] <= LIMITS["own_runs_ahead_per_other_workspace"] for p in after), {p: result[p]["queued_wait"] for p in after})
    mark("few_enough_errors_all_through", result["sustained"]["errors"]["rate"] <= LIMITS["sustained_error_rate"], result["sustained"]["errors"])
    mark("few_enough_errors_in_the_burst", result["burst"]["errors"]["rate"] <= LIMITS["burst_error_rate"], result["burst"]["errors"])
    log = (j.OUT / "api.log").read_text(errors="replace")
    by_the_queue = set(re.findall(r"workflow_worker_completed org_id=\S+ run_id=(\S+)", log))
    asked_for = {s["run"] for s in people.started if s["kind"] == "queued" and s["run"]}
    mark("every_queued_run_was_done_by_the_queue", bool(asked_for) and asked_for <= by_the_queue,
         [len(asked_for), len(asked_for - by_the_queue)])
    killed = result["worker_killed"]
    mark("work_went_on_after_the_worker_was_killed_in_a_run", "broke" not in killed and len(set(killed["runs"])) == KILLED_RUNS
         and killed["waiting_when_killed"] >= KILLED_RUNS // 4 and len(killed["held"]) == 1 and killed["held"][0] in killed["runs"]
         and killed["held_status"] != ["completed"] and len(killed["held_finished_after_s"]) == 1 and killed["held_finished_after_s"][0] > 0
         and not killed["waited_but_not_done_once"], killed)
    counted = result["counted"]
    mark("no_run_was_lost_and_every_one_finished", not counted["answered_but_missing"] and set(counted["by_status"]) == {"completed"}, counted["by_status"])
    mark("each_approved_run_made_one_change_with_one_receipt", not wrong and not extra and all(a == b for a, b in per_case.values()), [wrong[:5], extra[:5], per_case])
    mark("each_run_was_charged_once", not faults, faults)
    mark("nobody_saw_another_workspace", not people.leaks and j.told(tried) and j.runs_of(cases[1])[0]["status"] == "pending_approval", [people.leaks[:5], {k: v["status"] for k, v in tried.items()}])
    assert not missed, missed
