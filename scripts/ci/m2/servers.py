"""journey.py servers: two servers on one database. Someone removed through one of them is refused by the other at once.

Each server remembers for 20 seconds who may enter which workspace, and is told by the other when that changes. First a
removal nobody is told about shows that the second server really does answer from memory. Then people are removed through
either server, and the messenger between them (Redis) goes away and comes back.
"""
from __future__ import annotations

import json
import re
import socket
import subprocess
import threading
import time

import __main__ as j
import httpx
import psycopg
import redis

ROUNDS, AT_ONCE_S = 10, 0.5
EACH_LISTENS = 2  # A server and its worker process both hear the messenger.
PAGES = ("/api/approvals", "/api/workflows")


def ask(base: str, who: dict, org: str) -> list[int]:
    """Two pages, asked with the session they still have. A change asks the database for the person's role every time."""
    return [j.http.get(base + path, headers={"Authorization": "Bearer " + who["token"], "x-org-id": org}).status_code for path in PAGES]


def change(base: str, who: dict, org: str) -> int:
    return j.http.post(base + "/api/workflows", headers={"Authorization": "Bearer " + who["token"], "x-org-id": org},
                       json={"name": "Note", "description": "Synthetic"}).status_code


def in_touch(line) -> bool:
    try:
        return len([c for c in line.client_list() if c["cmd"].split("|")[0] == "xread"]) >= 2 * EACH_LISTENS
    except redis.ConnectionError:
        return False


def write(query: str, *params) -> None:
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:  # In this throwaway database only.
        db.execute(query, params)


def joined(org: str, label: str) -> dict:
    who = j.person(label)
    write("INSERT INTO organization_members (org_id, user_id, role) VALUES (%s, %s, 'member')", org, who["id"])
    return who


def left(org: str, who: dict) -> None:
    """Straight in the database, so no server is told."""
    write("DELETE FROM organization_members WHERE org_id = %s AND user_id = %s", org, who["id"])


def removed_through(base: str, owner: dict, org: str, who: dict) -> None:
    member = j.rows("SELECT id::text FROM organization_members WHERE org_id = %s AND user_id = %s", org, who["id"])[0]["id"]
    answer = j.http.delete(f"{base}/api/org/members/{member}", headers={"Authorization": "Bearer " + owner["token"], "x-org-id": org})
    assert answer.status_code == 200, answer.text[:300]


def refused_after(base: str, who: dict, org: str) -> dict:
    """How long after now the other server still let them in, asked without a pause."""
    began, let_in, last = time.monotonic(), 0, 0.0
    while time.monotonic() - began < AT_ONCE_S * 2:
        at = time.monotonic() - began
        if any(status != 403 for status in ask(base, who, org)):
            let_in, last = let_in + 1, at
    return {"still_let_in": let_in, "last_let_in_s": round(last, 3), "then": ask(base, who, org)}


class Device:
    """An open page's connection to one server: what it is told, without the notification's content."""

    def __init__(self, base: str, who: dict, org: str) -> None:
        self.heard, self.status, self.answer = [], None, None
        self.thread = threading.Thread(target=self._listen, args=(base, who, org), daemon=True)
        self.thread.start()
        j.until("a device to connect", 15, lambda: self.status is not None)

    def _listen(self, base: str, who: dict, org: str) -> None:
        try:
            with httpx.stream("GET", base + "/api/notifications/stream", timeout=40, trust_env=False,
                              headers={"Authorization": "Bearer " + who["token"], "x-org-id": org}) as answer:
                self.answer = answer
                if answer.status_code != 200:
                    self.status = answer.status_code
                    return
                for text in answer.iter_lines():
                    if text == "event: connected":
                        self.status = 200
                    elif text.startswith("data: {") and text != "data: {}":
                        self.heard.append(json.loads(text[6:]))
        except (httpx.HTTPError, httpx.StreamError, OSError) as broke:
            self.status = self.status or type(broke).__name__

    def close(self) -> None:
        """Gone at once, like a phone that lost its signal."""
        self.answer.extensions["network_stream"].get_extra_info("socket").shutdown(socket.SHUT_RDWR)
        self.thread.join(10)
        assert not self.thread.is_alive()

    def told(self, change: str, one: str | None = None) -> int:
        return sum(1 for said in list(self.heard) if said["change"] == change and one in (None, said["id"]))


def inbox(base: str, who: dict, org: str) -> dict:
    answer = j.http.get(base + "/api/notifications", headers={"Authorization": "Bearer " + who["token"], "x-org-id": org})
    return answer.json() if answer.status_code == 200 else {"status": answer.status_code}


def bell(owner: dict, org: str, first: str, second: str) -> None:
    """A run done by the separate worker reaches each of its owner's devices once, and what one device does shows on the other."""
    out = j.EVIDENCE["servers"]["bell"] = {}

    def act(base: str, what: str, one: str) -> int:
        return j.http.post(f"{base}/api/notifications/{one}/{what}", headers={"Authorization": "Bearer " + owner["token"], "x-org-id": org}).status_code

    def done() -> set[str]:
        logs = "".join((j.OUT / name).read_text(errors="replace") for name in ("api.log", "api2.log"))
        return set(re.findall(r"workflow_worker_completed org_id=\S+ run_id=(\S+)", logs))

    def ran() -> tuple[str, str]:
        """A queued run, and the one notification it left."""
        run = j.call("POST", "/api/workflows/execute", owner, org=org, body={"workflow_id": flow, "parameters": {}}, ok=(200, 201, 202)).json()["run_id"]
        j.until("the worker to finish the run", 120, lambda: run in done())
        saved = j.until("its notification", 20, lambda: j.rows("SELECT id::text, user_id::text, type FROM notifications WHERE org_id = %s AND entity_id = %s", org, run))
        assert len(saved) == 1 and saved[0]["user_id"] == owner["id"] and saved[0]["type"] == "run_completed", saved
        return run, saved[0]["id"]

    flow = j.call("POST", "/api/workflows", owner, org=org, body={"name": "Note", "description": "Synthetic"}).json()["id"]
    j.call("PUT", f"/api/workflows/{flow}/builder", owner, org=org, body={
        "edges": [], "nodes": [{"id": "note", "type": "tool", "name": "Note", "config": {"step_type": "noop"}}]})
    write("INSERT INTO approval_policies (org_id, workflow_id, required_approvals, run_types) VALUES (%s, %s, 0, '{execute}')", org, flow)
    mate = joined(org, "mate")
    laptop, phone, mates = Device(first, owner, org), Device(second, owner, org), Device(second, mate, org)
    workers = subprocess.run(["pgrep", "-f", "workflow_worker_process"], capture_output=True, text=True).stdout.split()

    run, one = ran()
    j.until("both devices to hear", 10, lambda: laptop.told("new", one) and phone.told("new", one))
    lists = [inbox(base, owner, org) for base in (first, second)]
    out["a_queued_run"] = {"run": run, "notification": one, "worker_processes": len(workers), "laptop": list(laptop.heard), "phone": list(phone.heard),
                           "unread": [x.get("unread_count") for x in lists], "teammate": [list(mates.heard), inbox(second, mate, org)]}
    j.check("a_run_done_by_the_worker_reaches_each_device_once", len(workers) >= 2 and laptop.told("new") == phone.told("new") == 1
            and all([n["id"] for n in x["notifications"]] == [one] and x["unread_count"] == 1 for x in lists), out["a_queued_run"])
    j.check("nothing_about_it_reaches_a_teammate", not mates.heard and inbox(second, mate, org)["notifications"] == [], out["a_queued_run"]["teammate"])
    j.check("a_device_is_told_which_and_not_what", all(set(said) == {"id", "change", "type"} for said in laptop.heard + phone.heard), laptop.heard)

    act(first, "read", one)
    j.until("the phone to hear it was read", 10, lambda: phone.told("read", one))
    out["read_on_one"] = inbox(second, owner, org)
    j.check("read_on_one_device_is_read_on_the_other", out["read_on_one"]["unread_count"] == 0 and out["read_on_one"]["notifications"][0]["is_read"], out["read_on_one"])

    # The phone is away while another run ends. Coming back, it reads the saved list, and nothing is there twice.
    phone.close()
    heard = len(phone.heard)
    _, two = ran()
    back = Device(second, owner, org)
    out["after_being_away"] = [n["id"] for n in inbox(second, owner, org)["notifications"]]
    j.check("a_device_that_was_away_misses_nothing", out["after_being_away"] == [two, one] and len(phone.heard) == heard, out["after_being_away"])

    dismissed = [act(second, "archive", one)]
    j.until("the laptop to hear it was dismissed", 10, lambda: laptop.told("archived", one))
    dismissed.append(act(first, "archive", one))
    out["dismissed"] = [dismissed, *[[n["id"] for n in inbox(base, owner, org)["notifications"]] for base in (first, second)]]
    j.check("dismissed_on_one_device_is_gone_from_both", out["dismissed"] == [[200, 200], [two], [two]], out["dismissed"])

    j.check("and_never_twice", [laptop.told("new", one), laptop.told("new", two), back.told("new"), len(mates.heard)] == [1, 1, 0, 0], [laptop.heard, back.heard, mates.heard])

    removed_through(first, owner, org, mate)
    outsider = j.person("outsider")
    out["not_a_member"] = [Device(second, who, org).status for who in (mate, outsider)] + [inbox(second, who, org) for who in (mate, outsider)]
    j.check("the_removed_and_strangers_get_no_bell", out["not_a_member"] == [403, 403, {"status": 403}, {"status": 403}], out["not_a_member"])
    for device in (laptop, back, mates):
        device.close()


def servers(stack) -> None:
    first, second = j.API, stack.start_second()
    line = redis.Redis(host="127.0.0.1", port=6399, decode_responses=True)
    result = j.EVIDENCE["servers"] = {"rounds": []}
    owner = j.person("owner")
    org = j.workspace(owner)["id"]
    others = j.person("other")
    other = j.workspace(others)["id"]

    # Without being told, the second server goes on from memory. Otherwise the rest of this would prove nothing.
    quiet = joined(org, "quiet")
    before = ask(second, quiet, org)
    left(org, quiet)
    result["nobody_told_it"] = [before, ask(second, quiet, org)]
    result["a_change_after_that"] = change(second, quiet, org)
    j.check("the_second_server_does_answer_from_memory", all(max(x) < 300 for x in result["nobody_told_it"]), result["nobody_told_it"])
    j.check("a_change_never_relies_on_memory", result["a_change_after_that"] == 403, result["a_change_after_that"])

    for n in range(ROUNDS):
        through, beside = (first, second) if n % 2 else (second, first)
        who = joined(org, f"member{n}")
        inside = [ask(x, who, org) for x in (first, second)]
        removed_through(through, owner, org, who)
        result["rounds"].append({"inside": inside, "the_same_server": ask(through, who, org), "the_other": refused_after(beside, who, org)})
    j.check("everyone_could_work_in_both_before", all(max(x) < 300 for r in result["rounds"] for x in r["inside"]), result["rounds"])
    j.check("the_server_that_removed_them_refuses_them", all(set(r["the_same_server"]) == {403} for r in result["rounds"]), result["rounds"])
    j.check("the_other_server_refuses_them_at_once", all(set(r["the_other"]["then"]) == {403} and r["the_other"]["last_let_in_s"] <= AT_ONCE_S for r in result["rounds"]),
            [r["the_other"] for r in result["rounds"]])
    result["others"] = [ask(x, others, other) for x in (first, second)]
    j.check("another_workspace_goes_on_in_both", all(max(x) < 300 for x in result["others"]), result["others"])

    bell(owner, org, first, second)

    # The messenger is gone. Nothing remembered may be used, so even a removal nobody is told about counts at once.
    away = joined(org, "away")
    ask(second, away, org)
    line.shutdown(nosave=True)
    time.sleep(3)  # A server notices within two seconds.
    still = ask(second, away, org)
    left(org, away)
    result["without_the_messenger"] = {"a_member": still, "removed": ask(second, away, org)}
    j.check("without_the_messenger_the_database_is_asked_each_time", max(still) < 300 and set(result["without_the_messenger"]["removed"]) == {403}, result["without_the_messenger"])

    subprocess.run(["redis-server", "--port", "6399", "--bind", "127.0.0.1", "--save", "", "--appendonly", "no", "--daemonize", "yes"],
                   check=True, stdout=subprocess.DEVNULL, timeout=30)
    j.until("both servers to be back in touch", 60, lambda: in_touch(line))
    back = joined(org, "back")
    inside = ask(second, back, org)
    removed_through(first, owner, org, back)
    result["messenger_back"] = {"inside": inside, "the_other": refused_after(second, back, org)}
    j.check("once_the_messenger_is_back_removals_are_heard_again", max(inside) < 300 and set(result["messenger_back"]["the_other"]["then"]) == {403}
            and result["messenger_back"]["the_other"]["last_let_in_s"] <= AT_ONCE_S, result["messenger_back"])

    # What people wrote, their addresses and their sessions are in neither server's log (P27-06).
    word = "quillfeather" + j.uuid4().hex[:8]
    made = j.call("POST", "/api/goals/objectives", owner, org=org, body={"statement": f"Reduce {word} ticket resolution time by 10% next month", "definitionConfirmed": True}, ok=None).status_code
    asked = []
    for base in (first, second):
        with j.httpx.stream("POST", base + "/api/assistant/chat", timeout=60, trust_env=False, headers={"Authorization": "Bearer " + owner["token"], "x-org-id": org}, json={
                "messages": [{"role": "user", "content": f"Write one sentence thanking {word} for closing a ticket."}], "conversation_id": str(j.uuid4()), "org_id": org}) as answer:
            events = [j.json.loads(line[6:]) for line in answer.iter_lines() if line.startswith("data: {")]
            asked.append([answer.status_code, bool(j.re.search(r"thank you for", "".join(e.get("delta") or "" for e in events if e.get("type") == "text-delta"), j.re.I)),
                          [e for e in events if e.get("type") == "error"][:1]])
    time.sleep(2)
    logs = {name: (j.OUT / name).read_text(errors="replace") for name in ("api.log", "api2.log")}
    people = [owner, others, quiet, away, back]
    result["logs"] = {name: {"lines": text.count("\n"), "words": text.count(word), "addresses": sum(text.count(p["email"].split("@")[0]) for p in people),
                             "sessions": sum(text.count(p["token"][-40:]) for p in people), "passwords": sum(text.count(p["password"]) for p in people)} for name, text in logs.items()}
    result["logs"]["asked"], result["logs"]["goal"] = asked, made
    j.check("neither_log_holds_what_people_wrote_or_who_they_are", made in (200, 201) and all(a == [200, True, []] for a in asked) and all(
        x["lines"] > 50 and not any(x[k] for k in ("words", "addresses", "sessions", "passwords")) for x in (result["logs"][name] for name in logs)), result["logs"])
