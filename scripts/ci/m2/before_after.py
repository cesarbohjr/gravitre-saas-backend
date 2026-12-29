"""journey.py launch with M2_BEFORE: the build M3 started from and this one, in turn, on one machine, one database and one queue.

Both get the same workspaces, the same clock and the same stand-in delays. Every attempt is kept: one that failed has no time and is
counted beside the times. The rule is in docs/delivery/m1-gap-ledger.md, written before the first run; ``verdict`` applies it.
"""
from __future__ import annotations

import os
import statistics
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import __main__ as j

BEFORE = Path(os.environ.get("M2_PREVIOUS", "/nonexistent"))
PART_S, TICKET_EVERY_S, TICKET_CASES = 120, 5, 10
FASTER, CLEAR, OF_PAIRS = 0.90, 7, 8
# What a person waits for, and where a turn keeps it.
TIMES = {"page read, others busy": ("burst", "quiet"), "page read, idle": ("idle", "quiet"),
         **{f"first useful reply, {kind}, {part}": (part, kind) for kind in ("simple", "evidence") for part in ("steady", "burst")},
         **{f"complete reply, {kind}, {part}": (part, kind + "_complete") for kind in ("simple", "evidence") for part in ("steady", "burst")},
         **{f"approval to first action, {part}": (part, "to_first_action") for part in ("steady", "burst")},
         **{f"first action to verified result, {part}": (part, "to_verified") for part in ("steady", "burst")},
         **{f"approval to result shown, {part}": (part, "to_shown") for part in ("steady", "burst")},
         "other workspaces' queued job starts, burst": ("burst", "others_start"), "busy workspace's queued job starts, burst": ("burst", "busy_start")}
TARGETS = ("page read, others busy", "approval to result shown, burst")


def more_approved(cases: list[dict], launch) -> None:
    for case in cases[:TICKET_CASES]:
        who, org = case["requester"], case["org"]
        made = case["ticket"] = j.call("POST", "/api/workflows", who, org=org, body={"name": "Ticket", "description": "Synthetic"}).json()["id"]
        j.call("PUT", f"/api/workflows/{made}/builder", who, org=org, body={"edges": [], "nodes": [{
            "id": "close", "type": "connector", "name": "Mark the ticket resolved", "config": {
                "action": j.WRITE, "connector_id": case["connector"], "params": {"ticket_id": 4242, "status": 4}}}]})


def faults(people) -> set[str]:
    return {f"{c['org']} {fault}" for c in people.cases for fault in j.charge_faults(j.all_runs(c), j.charges_of(c))}


def turn(stack, launch, people, quiet: list[dict], loud: dict, burst: list[str], how: str) -> dict:
    """The build is started, warmed, and timed idle, under steady work, and in the burst."""
    speed, known = launch.speed, faults(people)
    stack.api.terminate()
    try:
        stack.api.wait(60)
    except subprocess.TimeoutExpired:  # Its worker may be left behind, and would take the next build's work.
        raise AssertionError("the build before this one did not stop") from None
    stack.start(BEFORE if how == "before" else j.ROOT, M2_STAGES="", M2_WATCH_LOOP="")
    orgs, asked_from = [c["org"] for c in people.cases], len(speed.logged())
    one: dict = {"how": how, "at": time.time(), "chat_settings": dict(j.EVIDENCE["settings"])}
    for case in people.cases:
        for who in (*case["people"], case["reviewer"]):  # A session lasts an hour.
            who["token"] = j.signed_in_again(who)["token"]
        for path in (f"/api/goals/objectives/{case['goal']}/progress", "/api/runs", "/api/approvals", "/api/goals"):
            j.http.get(j.API + path, headers={"Authorization": "Bearer " + case["requester"]["token"], "x-org-id": case["org"]})
    for kind in ("simple", "evidence"):
        for case in people.cases[:3]:
            speed.text(case, kind, trace=False)
    ticks = sum("source_sync_tick" in line for line in speed.logged()[asked_from:])
    j.until("a scheduled source check to pass", 420, lambda: sum("source_sync_tick" in line for line in speed.logged()[asked_from:]) > ticks, 1)
    # The older build's check is known to hold every page for 4 to 5 seconds, once in five minutes. Started here, the next one falls in the
    # steady part and the one after it past the burst; in the burst that alone would decide the result.
    time.sleep(100)
    work, shown, watched = launch.stages.Statements(j.CONFIG["DB_URL"]), {}, set()

    def ticket(to, n: int):
        """Someone starts a change, someone else approves it, and the first one watches until the verified result is shown."""
        case = people.cases[n % TICKET_CASES]
        answer = people.begin(to, case, "approved", case["ticket"])
        if answer.status_code in launch.FINE:
            run, until = answer.json()["run_id"], time.time() + 90
            watched.add(run)
            while time.time() < until:
                try:
                    got = j.call("GET", f"/api/runs/{run}", case["requester"], org=case["org"], ok=None)
                except j.httpx.HTTPError:
                    continue
                if got.status_code == 200 and got.json()["run"]["status"] in j.STOPPED:
                    shown[run] = [time.time(), got.json()["run"]["status"]]
                    break
                time.sleep(0.1)
        return answer

    def part(name: str) -> None:
        began, before, started, asks, lines = time.time(), launch.machine(), len(people.started), len(people.asked), len(speed.logged())
        wrote = Counter(w["connection_id"] for w in j.fixture()["writes"])
        work.take(name)
        lanes = {}
        with j.Cores(stack.api.pid) as cores:
            if name == "idle":
                lanes["quiet"] = people.quiet(quiet)
                with lanes["quiet"]:
                    pass
            else:
                lanes["crowd"] = people.day(1 if name == "steady" else 2, PART_S)
                lanes["crowd"].every("ticket", 1 / TICKET_EVERY_S, PART_S, ticket)
                if name == "steady":
                    with lanes["crowd"]:
                        pass
                else:
                    lanes["quiet"], lanes["flood"] = people.quiet(quiet), launch.Requests()
                    lanes["flood"].every("start", launch.BURST_RUNS / 60, 60, lambda to, n: people.begin(to, loud, "queued", burst[n]))
                    with lanes["crowd"], lanes["quiet"]:
                        time.sleep(15)
                        with lanes["flood"]:
                            pass
        used, timed_until = launch.machine_used(before, launch.machine()), time.time()
        mine = people.started[started:]
        launch.settle(people, mine)
        j.until("this part's runs", launch.DRAIN_S, lambda: launch.ended(orgs), 1)
        work.take(name + "_ended")
        time.sleep(0.5)
        told = {k: v for lane, x in lanes.items() for k, v in ({lane: x.told()["read"]} if lane == "quiet" else {lane: x.told()["start"]} if lane == "flood" else x.told()).items()}
        state = {r["id"]: r for r in j.rows("""SELECT r.id::text AS id, r.status, extract(epoch FROM r.created_at)::float AS created, extract(epoch FROM r.completed_at)::float AS completed,
            (SELECT extract(epoch FROM min(s.started_at))::float FROM workflow_steps s WHERE s.run_id = r.id) AS began,
            (SELECT count(*)::int FROM write_invoke_idempotency w WHERE w.authority_run_id::text = r.id::text) AS receipts,
            (SELECT count(*)::int FROM write_invoke_idempotency w WHERE w.authority_run_id::text = r.id::text AND w.status = 'completed' AND w.dispatch_committed_at IS NOT NULL) AS verified
            FROM workflow_runs r WHERE r.id = ANY(%s::uuid[])""", [s["run"] for s in mine if s["run"]])}
        approved = [(s, state[s["run"]]) for s in mine if s["kind"] == "approved" and s.get("approval") in launch.FINE]
        good = [(s, r) for s, r in approved if r["status"] == "completed" and r["receipts"] == r["verified"] == 1]
        waits = launch.ahead(mine, state)
        chats = people.asked[asks:]
        wrote = Counter(w["connection_id"] for w in j.fixture()["writes"]) - wrote
        wanted = Counter(s["org"] for s, _ in approved)
        model = [c for c in j.http.get(f"{j.STUB}/_m2/state").json()["model"] if began <= c["at"] <= time.time()]
        samples = {**({"quiet": [round(d[3] - d[1], 4) for d in lanes["quiet"].done if d[4] in launch.FINE]} if "quiet" in lanes else {}),
                   **{kind + end: [round(a[leg], 4) for a in chats if a["good"] and a["kind"] == kind] for kind in ("simple", "evidence") for end, leg in (("", "useful_s"), ("_complete", "complete_s"))},
                   "to_first_action": [round(r["began"] - s["approved_at"], 4) for s, r in good], "to_verified": [round(r["completed"] - r["began"], 4) for _, r in good],
                   "to_shown": [round(shown[s["run"]][0] - s["approved_at"], 4) for s, _ in good if s["run"] in shown],
                   "others_start": [w["waited_s"] for w in waits if w["org"] != loud["org"]], "busy_start": [w["waited_s"] for w in waits if w["org"] == loud["org"]]}
        one[name] = {"samples_s": samples, "times": {k: j.spread(v) for k, v in samples.items() if v}, "errors": launch.errors(told, mine), "chats": [len(chats), sum(a["good"] for a in chats)],
                     "documents": speed.papers(began), "searches": speed.searches(speed.logged()[lines:]),
                     "changes": {"approved": len(approved), "verified_once": len(good), "watched": sum(s["run"] in watched for s, _ in good), "sent": sum(wrote.values()),
                                 "sent_as_approved": {c["connection"]: wrote[c["connection"]] for c in people.cases if wrote[c["connection"]]} == {c["connection"]: wanted[c["org"]] for c in people.cases if wanted[c["org"]]}},
                     "source_checks": j.rows("""SELECT count(*)::int AS n FROM audit_logs WHERE action = 'source.sync.scheduled' AND org_id::text = ANY(%s)
                                          AND created_at BETWEEN to_timestamp(%s) AND to_timestamp(%s)""", orgs, began - 6, timed_until)[0]["n"],
                     "chat_path": launch.chat_path(people.cases, began, lines),
                     # Every run of these workspaces, also one nobody was told about.
                     "runs": {"kept": len(state), "all": j.rows("SELECT count(*)::int AS n FROM workflow_runs WHERE org_id = ANY(%s::uuid[]) AND created_at >= to_timestamp(%s)", orgs, began - 0.5)[0]["n"], "started": sum(bool(s["run"]) for s in mine), "by_status": dict(Counter(r["status"] for r in state.values()))},
                     "scheduled": {k: [v["scheduled"], v["sent"], v["sent_late"]] for k, v in told.items()},
                     "used": {"machine": used, "api_cores": cores.cores, "model_calls": len(model)}}

    for name in ("idle", "steady", "burst"):
        part(name)
        j.save()
    one["database"] = {k: {x: v.get(x) for x in ("statements", "in_database_ms")} if isinstance(v, dict) else v
                       for k, v in work.told({n: (n, n + "_ended") for n in ("idle", "steady", "burst")}).items() if k != "dropped_from_the_statistics"}
    one["charge_faults"] = sorted(faults(people) - known)  # New since this build took over.
    return one


def compare(stack, launch, people, quiet: list[dict], loud: dict, burst: list[str]) -> None:
    order = ["after", "before", "before", "after"] if os.environ.get("M2_FIRST") != "before" else ["before", "after", "after", "before"]
    out = j.EVIDENCE["before_and_after"] = {"before": os.environ.get("M2_PREVIOUS_SHA"), "after": os.environ.get("M2_AFTER_SHA"), "order": order, "turns": []}
    try:
        more_approved(people.cases, launch)
        for how in order:
            out["turns"].append(turn(stack, launch, people, quiet, loud, burst, how))
            out["seen_from_another_workspace"] = people.leaks[:10]
            j.save()
    except BaseException as broke:  # noqa: BLE001 - what was timed is kept, and an incomplete comparison can't pass
        out["broke"] = f"{type(broke).__name__}: {broke}"[:400]
    finally:
        j.save()


def p95(values: list[float]) -> float | None:
    values = sorted(values)
    return values[max(0, -int(-0.95 * len(values) // 1) - 1)] if len(values) >= 20 else None


def verdict(machines: list[dict]) -> dict:
    """Four machines, each with two pairs of turns next to each other. Faster or slower needs seven of the eight pairs and a tenth at the median."""
    pairs, faults = [], []
    for n, evidence in enumerate(machines, 1):
        made = evidence.get("before_and_after") or {}
        turns = made.get("turns", [])
        if made.get("broke") or [t["how"] for t in turns] != made.get("order"):
            faults.append(f"machine {n} incomplete: {made.get('broke')}")
            continue
        if made["seen_from_another_workspace"]:
            faults.append(f"machine {n}: a page showed another workspace")
        for t in turns:
            for part in ("idle", "steady", "burst"):
                x = t[part]
                # The work of both builds must be the same and whole: a build that drops work looks quick.
                late = any(sent != due or slow > 0.01 * due for due, sent, slow in x["scheduled"].values())
                bad = [k for k, v in {"schedule": late, "errors": x["errors"]["rate"] > (0.01 if part == "burst" else 0.001),
                                      "changes": x["changes"]["approved"] != x["changes"]["verified_once"] or not x["changes"]["sent_as_approved"],
                                      "runs": not x["runs"]["kept"] == x["runs"]["all"] == x["runs"]["started"] or set(x["runs"]["by_status"]) - {"completed"}, "chats": x["chats"][0] != x["chats"][1],
                                      "a result not shown": len(x["samples_s"]["to_shown"]) != x["changes"]["watched"],
                                      "a source check in the wrong part": (x["source_checks"] > 0) != (part == "steady")}.items() if v]
                if bad:
                    faults.append(f"machine {n}, {t['how']}, {part}: {', '.join(bad)}")
            if t["charge_faults"]:
                faults.append(f"machine {n}, {t['how']}: charges")
        pairs += [{t["how"]: t for t in turns[i:i + 2]} for i in (0, 2)]
    rows = {}
    for name, (part, key) in TIMES.items():
        got = [(p95(p["before"][part]["samples_s"][key]), p95(p["after"][part]["samples_s"][key])) for p in pairs]
        ratios = [a / b for b, a in got if a and b]
        middle = statistics.median(ratios) if ratios else None
        said = "too few" if len(ratios) < OF_PAIRS else "faster" if sum(r < 1 for r in ratios) >= CLEAR and middle <= FASTER else \
            "slower" if sum(r > 1 for r in ratios) >= CLEAR and middle >= 1 / FASTER else "no clear difference"
        rows[name] = {"p95_before_after_s": got, "median_ratio": middle and round(middle, 3), "result": said}
    after = [f for f in faults if ", before" not in f]
    passed = len(pairs) == OF_PAIRS and not after and all(rows[t]["result"] == "faster" for t in TARGETS) and not any(r["result"] in ("slower", "too few") for r in rows.values())
    return {"passed": passed, "faults_after": after, "faults_before": [f for f in faults if ", before" in f], "times": rows}


if __name__ == "__main__":
    import json

    seen = [json.loads(Path(path).read_text()) for path in sys.argv[1:]]
    if len({json.dumps(e["before_and_after"], sort_keys=True) for e in seen}) != 4 or len({e["before_and_after"]["after"] for e in seen}) != 1:
        sys.exit("four different machines of one commit are needed")
    told = verdict(seen)
    print(json.dumps(told, indent=1))
    sys.exit(not told["passed"])
