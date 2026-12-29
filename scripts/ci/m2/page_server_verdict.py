"""Applies the rule set for trial 26 in docs/delivery/m1-gap-ledger.md. python3 -I page_server_verdict.py EVIDENCE.json x4

Every number it judges is printed, a missed point too. It can say consistent, not tested where it matters, or not consistent."""
import json
import math
import sys
from statistics import mean

RATIO, P99, FINE = 1.5, 1.5, {"200", "201", "202"}
COSTS = {"useful reply, simple": ("simple", 0.05), "useful reply, evidence": ("evidence", 0.05), "start answered, busy": ("start_busy", 0.02), "start answered, others": ("start_others", 0.02),
         "queued run begins, busy": ("busy_s", 0.02), "queued run begins, others": ("others_s", 0.02), "approval to first step": ("first_step_s", 0.02)}
NEEDED = ("chats_took_the_live_path", "the_page_server_answered_pages_and_did_nothing_else", "chats_gave_way_to_pages_only_where_they_should")
missed, slow_machines, costs = [], 0, {name: [] for name in COSTS}


def want(where: str, what: str, good: bool, detail) -> None:
    print(f"  {'ok  ' if good else 'MISS'} {what}: {detail}")
    if not good:
        missed.append(f"{where}: {what}")


def p95(values: list[float]) -> float:
    return sorted(values)[max(0, math.ceil(0.95 * len(values)) - 1)]


def samples(burst: dict, name: str) -> list[float]:
    return {**burst["samples_s"], **burst["job_starts"], "first_step_s": burst["approvals"]["first_step_s"]}[name]


def whole(burst: dict) -> list[str]:
    """Why this repeat can't be used."""
    lanes = {k: burst[k] for k in ("alone", "read", "quiet", "ask", "start", "flood")}
    return [why for why, yes in {
        "a source check inside": burst["source_checks"], "sent late": sum(x["sent_late"] for x in lanes.values()),
        "not all sent": any(x["sent"] != x["scheduled"] for x in lanes.values()), "failed": burst["errors"]["failed"] or any(set(x["answers"]) - FINE for x in lanes.values()),
        "runs not finished": burst["runs"]["ended"] != {"completed": burst["runs"]["started"]} or burst["job_starts"]["never_began"]}.items() if yes]


def machine(name: str, seen: dict) -> None:
    global slow_machines
    launch = seen["launch"]
    burst, apart = launch["burst"], launch.get("pages_apart") or {}
    print(f"\n{name}: {launch['machine']['model']}")
    marks = seen["checks"]
    want(name, "every mark of the scored run", seen["result"] == "PASS" and bool(launch.get("pages_server")) and all(marks.get(k, {}).get("result") == "PASS" for k in NEEDED),
         [k for k, v in marks.items() if v["result"] != "PASS"] + [k + " missing" for k in NEEDED if k not in marks])
    print("  scored", launch["quiet_beside_busy_p95_ratio"], "quiet p95/p99 s, idle", [launch["alone"]["from_due"][k] for k in ("p95_s", "p99_s")], "burst", [burst["quiet"]["from_due"][k] for k in ("p95_s", "p99_s")],
          "everyone's p99", burst["read"]["from_due"]["p99_s"], "useful p95", {k: v["useful_s"]["p95_s"] for k, v in burst["ask_times"].items()},
          "queue wait p95, others/busy", burst["queued_wait"].get("p95_s"), burst["busy_workspace_wait"].get("p95_s"), "approval to first step/result", burst["approval_to_first_step"].get("p95_s"), burst["approval_to_result"].get("p95_s"),
          "failed", launch["sustained"]["errors"]["failed"], burst["errors"]["failed"], "worker killed, finished after s", launch["worker_killed"].get("held_finished_after_s"))
    parts = [b for b in apart.get("bursts", []) if "p95_ratio" in b]
    want(name, "four whole repeats", [b["how"] for b in parts] == ["apart", "together", "together", "apart"] and not apart.get("broke") and not any(whole(b) for b in parts), [[b["how"], whole(b)] for b in parts])
    ways = {how: [b for b in parts if b["how"] == how] for how in ("apart", "together")}
    if not all(ways.values()):
        return
    for b in parts:
        print(f"  {b['how']:9}", b["p95_ratio"], "quiet p95 ms, idle/burst", [round(1000 * b[k]["from_due"]["p95_s"]) for k in ("alone", "quiet")], "p99 s", [b[k]["from_due"]["p99_s"] for k in ("alone", "quiet", "read")],
              "cores", b["cores"], "approval to result p95", b["approvals"]["to_result"].get("p95_s"))
    mine, one = ways["apart"], ways["together"]
    want(name, "page server repeats within 1.50 and 1.5 s", all(b["p95_ratio"] <= RATIO and all(b[k]["from_due"]["p99_s"] <= P99 for k in ("alone", "quiet", "read")) for b in mine), [b["p95_ratio"] for b in mine])
    want(name, "each approved change verified, and received once", all(b["approvals"]["approved"] == b["approvals"]["verified_once"] > 0 and b["changes_received_and_approved"] and all(x == y for x, y in b["changes_received_and_approved"].values()) for b in parts),
         [[b["approvals"]["approved"], b["approvals"]["verified_once"], sum(x for x, _ in b["changes_received_and_approved"].values())] for b in parts])
    p = lambda bs, k: mean(b[k]["from_due"]["p95_s"] for b in bs)  # noqa: E731
    ratios = [mean(b["p95_ratio"] for b in bs) for bs in (mine, one)]
    want(name, "it is better than one server", ratios[0] < ratios[1] and p(mine, "quiet") < p(one, "quiet"), [[round(r, 3) for r in ratios], [round(1000 * p(bs, "quiet"), 1) for bs in (mine, one)]])
    want(name, "its idle part isn't slower", p(mine, "alone") <= 1.1 * p(one, "alone"), [round(1000 * p(bs, "alone"), 1) for bs in (mine, one)])
    slow_machines += any(b["p95_ratio"] > RATIO for b in one)
    for what, (key, near) in COSTS.items():
        a, b = (p95([x for burst in bs for x in samples(burst, key)]) for bs in (mine, one))
        costs[what].append(1.0 if abs(a - b) < near else a / b)
        print(f"       {what}: page server {a:.3f} s, one server {b:.3f} s, counts as {costs[what][-1]:.2f}")
    api, pages = "http://127.0.0.1:8000", "http://127.0.0.1:8002"
    after = apart["pages_server_after"]
    want(name, "nobody saw another workspace in the repeats either", apart["seen_from_another_workspace"] == [], apart["seen_from_another_workspace"])
    want(name, "pages went where they should, and it did nothing else", all(b["sent_to_each"].get(pages, 0) == (b["page_reads_due"] if b["how"] == "apart" else 0) and b["sent_to_each"].get(api, 0) > 0 for b in parts)
         and after["running"] and after["said_jobs_are_off"] and not after["changes_it_refused"] and not after["asked_wrongly"] and not any("resource_tracker" not in c for c in after["programs_it_started"]),
         [[b["sent_to_each"].get(pages, 0), b["page_reads_due"]] for b in parts] + [after["changes_it_refused"], after["asked_wrongly"], after["memory_mb"]])
    print("  killed at the end:", apart.get("pages_server_killed"))


machines = [json.load(open(path)) for path in sys.argv[1:]]
for n, seen in enumerate(machines, 1):
    try:
        machine(f"machine {n}", seen)
    except (KeyError, TypeError, ValueError, IndexError) as gap:  # Something it needs isn't there.
        want(f"machine {n}", "all its evidence is there", False, repr(gap))
print("\nall machines")
began = [str((((m.get("launch") or {}).get("pages_apart") or {}).get("bursts") or [{}])[0].get("at")) for m in machines]
want("all", "four different machines' runs", len(machines) == len(set(began)) == 4, began)
for what, found in costs.items():
    want("all", f"no slower: {what}", len(found) == 4 and mean(found) <= 1.05 and max(found) <= 1.10, [round(x, 3) for x in found])
print("  machines with a one-server repeat over 1.50:", slow_machines)
print("\nNOT CONSISTENT: " + "; ".join(missed) if missed else "\nNOT TESTED WHERE IT MATTERS" if slow_machines < 2 else "\nCONSISTENT")
