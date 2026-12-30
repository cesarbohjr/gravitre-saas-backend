"""journey.py same: one conversation held three ways: spoken, typed with Voice open, and typed in Chat. Three workspaces set up alike.

Each hesitates, is asked, says no, says a stray yes, asks again, says yes. Someone else approves. Then what Core stored for the
three is compared: the plan that ran, the approval, the steps and how each ended, the change made in the app, the receipt's outcome, the
charges for runs, who did what in the audit trail, and the person's own words. Not compared: the wording of the answers (only that each asks,
and that the last says what happened), what each step returned, and Voice minutes, which only Voice has. Left out: digests, which are made from the ids, ids that aren't this workspace's own, moments in time, and the audit events that only record how long a turn took. Speech is a stand-in, so this doesn't measure recognition.
"""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

import __main__ as j

WAYS = ("spoken", "typed_in_voice", "typed_in_chat")
SCRIPT = (("hesitates", "Um, so, start my goal, uh, reduce, um, SLA SLA breaches by 20% this quarter"), ("says_no", "No, don't start it"), ("stray_yes", "Yes"),
          ("asks_again", j.START), ("says_yes", "Yes"))
ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
NOW = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+\+00:00")  # To the microsecond: when something was saved. A ticket's due time isn't written this way.
DIGEST = re.compile(r"^[0-9a-f]{32}(?:[0-9a-f]{32})?$")
plain = lambda text: " ".join(text.lower().replace("*", "").replace("%", " percent").split())  # noqa: E731


class Person:
    def __init__(self, way: str, case: dict) -> None:
        self.way, self.case = way, case
        self.line = None if way == "typed_in_chat" else j.OpenVoice(
            {**case, "first": SCRIPT[0][1] if way == "spoken" else ""}, case["requester"], case["conversation"])

    def says(self, text: str, first: bool = False) -> str:
        if self.way == "typed_in_chat":
            answer = j.ask_chat(self.case, self.case["requester"], text, self.case["conversation"])
            parts = [json.loads(line[6:]) for line in answer.text.splitlines() if line.startswith("data: {")]
            return "".join(p.get("delta", "") for p in parts if p.get("type") == "text-delta")
        if self.way == "typed_in_voice":
            return self.line.turn(text, typed=True)["delivered"]
        return self.line.turn(None if first else text)["delivered"]


def stored(case: dict) -> dict:
    org, run = case["org"], j.runs_of(case)[0]["run_id"]
    own = {case[k]: k for k in ("goal", "revision", "org", "connector", "conversation")} | {
        case["requester"]["id"]: "requester", case["reviewer"]["id"]: "reviewer", run: "run"}

    def same(value):
        """The same words for the same thing in each workspace: its own ids by what they are, any other id as one."""
        if isinstance(value, dict):
            return {ID.sub(lambda m: own.get(m[0], "id"), k): same(v) for k, v in sorted(value.items()) if not k.endswith(("_at", "_ms", "_hash"))}
        if isinstance(value, list):
            return [same(v) for v in value]
        return DIGEST.sub("digest", NOW.sub("when", ID.sub(lambda m: own.get(m[0], "id"), value))) if isinstance(value, str) else value

    found = same({
        "run": j.rows("""SELECT status, approval_status, required_approvals, approver_roles, run_type, trigger_type, triggered_by::text AS started_by, environment,
                      parameters, definition_snapshot FROM workflow_runs WHERE id=%s""", run),
        "approval": [{k: a["row"].get(k) for k in ("status", "approver_id", "comment")} for a in j.approvals_of(case)],
        "steps": j.rows("SELECT step_index, step_name, step_type, status, error_code FROM workflow_steps WHERE run_id=%s ORDER BY step_index", run),
        "change": [w["body"] for w in j.writes_of(case)],
        "receipt": [{k: r[k] for k in ("status", "invoke_action", "settlement", "committed", "run_id")} for r in j.receipts_of(case)],
        "charges": {table: [c["quantity"] for c in found] for table, found in j.charges_of(case).items()},
        "audit": j.rows("""SELECT action, actor_id::text AS actor, count(*) AS times FROM audit_events WHERE org_id=%s AND action NOT LIKE '%%.turn_latency.%%'
                               AND action NOT LIKE '%%.slo.%%' GROUP BY 1, 2""", org),
    })
    return {**found, "audit": sorted(found["audit"], key=str)}  # Sorted by name, not by the ids those names stand for.


def same() -> None:
    with ThreadPoolExecutor(3) as pool:
        cases = dict(zip(WAYS, pool.map(lambda _: j.saved_goal(), WAYS)))
    talks, kept = {}, {}
    due = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 6 * 3600))  # One ticket, the same for all three.
    for way, case in cases.items():
        j.use_up_the_allowance(case)
        j.http.post(f"{j.NANGO}/_fixture/mutate", json={"ticket": {"status": 2, "due_by": due, "stats": {}}}).raise_for_status()
        person, talk = Person(way, case), []
        for n, (step, text) in enumerate(SCRIPT):
            answer = person.says(text, first=n == 0)
            talk.append({"step": step, "said": text, "answer": answer, "asks": f"start the goal {plain(j.SAID)}" in plain(answer),
                         "runs": len(j.runs_of(case)), "charged": any(j.charges_of(case).values())})
            print(way, json.dumps(talk[-1])[:400], flush=True)
        talks[way] = talk
        run = j.runs_of(case)
        j.check(f"{way}_asks_before_starting_and_starts_once", [(t["asks"], t["runs"], t["charged"]) for t in talk] == [
            (True, 0, False), (False, 0, False), (False, 0, False), (True, 0, False), (False, 1, True)]
            and run[0]["status"] == "pending_approval" and not j.writes_of(case), [talk, run])
        case["run"] = run[0]["run_id"]
        own = j.call("POST", f"/api/approvals/{case['run']}/approve", case["requester"], org=case["org"], body={}, ok=None)
        j.call("POST", f"/api/approvals/{case['run']}/approve", case["reviewer"], org=case["org"], body={})
        done = j.until("the run to end", 180, lambda: next((r for r in j.runs_of(case) if r["status"] in j.STOPPED), None))
        final = person.says(j.ASK)
        if person.line:
            person.line.close()
        j.check(f"{way}_ends_with_one_checked_change", own.status_code == 403 and done["status"] == "completed" and j.OUTCOME in final
                and len(j.writes_of(case)) == len(j.receipts_of(case)) == 1, [own.status_code, done, final])
        kept[way] = stored(case)
        kept[way]["words"] = [plain(m["content"]) for m in j.rows(
            "SELECT content FROM conversation_messages WHERE conversation_id=%s AND role='user' ORDER BY created_at", case["conversation"])]
    j.EVIDENCE["talks"], j.EVIDENCE["stored"] = talks, kept
    j.save()
    for part in kept[WAYS[0]]:
        j.check(f"the_same_{part}_whichever_way_it_was_asked", kept["spoken"][part] == kept["typed_in_voice"][part] == kept["typed_in_chat"][part],
                {way: kept[way][part] for way in WAYS})
