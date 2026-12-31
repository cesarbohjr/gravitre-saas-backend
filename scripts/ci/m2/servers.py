"""journey.py servers: two servers on one database. Someone removed through one of them is refused by the other at once.

Each server remembers for 20 seconds who may enter which workspace, and is told by the other when that changes. First a
removal nobody is told about shows that the second server really does answer from memory. Then people are removed through
either server, and the messenger between them (Redis) goes away and comes back. Last, the same for the process that only
answers page reads.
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


def ask(base: str, who: dict, org: str, paths=PAGES) -> list[int]:
    """Two pages, asked with the session they still have. A change asks the database for the person's role every time."""
    return [j.http.get(base + path, headers={"Authorization": "Bearer " + who["token"], "x-org-id": org}).status_code for path in paths]


def change(base: str, who: dict, org: str) -> int:
    return j.http.post(base + "/api/workflows", headers={"Authorization": "Bearer " + who["token"], "x-org-id": org},
                       json={"name": "Note", "description": "Synthetic"}).status_code


def in_touch(line, listeners: int = 2 * EACH_LISTENS) -> bool:
    try:
        return len([c for c in line.client_list() if c["cmd"].split("|")[0] == "xread"]) >= listeners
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


def refused_after(base: str, who: dict, org: str, paths=PAGES) -> dict:
    """How long after now the other server still let them in, asked without a pause."""
    began, let_in, last = time.monotonic(), 0, 0.0
    while time.monotonic() - began < AT_ONCE_S * 2:
        at = time.monotonic() - began
        if any(status != 403 for status in ask(base, who, org, paths)):
            let_in, last = let_in + 1, at
    return {"still_let_in": let_in, "last_let_in_s": round(last, 3), "then": ask(base, who, org, paths)}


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
    mates.thread.join(10)
    out["the_removed_ones_open_page"] = {"ended": not mates.thread.is_alive(), "told": len(mates.heard), "its_owner_and_other_device_go_on": [d.thread.is_alive() for d in (laptop, back)]}
    j.check("a_page_left_open_by_the_removed_one_has_ended", out["the_removed_ones_open_page"] == {"ended": True, "told": 0, "its_owner_and_other_device_go_on": [True, True]}, out["the_removed_ones_open_page"])
    for device in (laptop, back):
        device.close()


def a_source_stops_working(owner: dict, org: str, first: str, second: str, other: tuple[dict, str]) -> None:
    """Nobody asked for this one: both servers find the same source failing, and its admins hear of it once, only while it is so."""
    out = j.EVIDENCE["servers"]["a_failing_source"] = {}
    link = str(j.uuid4())
    write("INSERT INTO connectors (id, org_id, name, type, status, environment, config) VALUES (%s, %s, 'Synthetic', 'notion', 'active', 'production', '{}')", link, org)
    source = j.call("POST", "/api/sources", owner, org=org, body={"name": "Team notes", "type": "notion", "config": {"connector_id": link}}).json()["id"]
    admin, mate = joined(org, "admin"), joined(org, "reader")
    write("UPDATE organization_members SET role = 'admin' WHERE org_id = %s AND user_id = %s", org, admin["id"])
    off = j.http.patch(first + "/api/notifications/preferences", headers={"Authorization": "Bearer " + admin["token"], "x-org-id": org},
                       json={"source_attention": {"bell_enabled": False}})
    laptop, phone = Device(first, owner, org), Device(second, owner, org)
    muted, mates, outside = Device(second, admin, org), Device(second, mate, org), Device(second, other[0], other[1])

    def checked(*through: str) -> list:
        """At the same moment through each of these servers."""
        said: list = []
        asked = [threading.Thread(target=lambda x=x: said.append(j.http.post(f"{x}/api/sources/{source}/sync", json={}, timeout=60, headers={
            "Authorization": "Bearer " + owner["token"], "x-org-id": org}).json().get("status"))) for x in through]
        for one in asked:
            one.start()
        for one in asked:
            one.join()
        return said

    def saved() -> list[dict]:
        return j.rows("SELECT id::text, user_id::text, title, is_read FROM notifications WHERE org_id = %s AND entity_type = 'source' AND entity_id = %s ORDER BY created_at", org, source)

    def mine() -> list[dict]:
        return [row for row in saved() if row["user_id"] == owner["id"]]

    def shown(who: dict, where: str) -> list[dict]:
        return [n for n in inbox(second, who, where)["notifications"] if n["entity_id"] == source]

    # The product's own watch over connectors, once a minute or so, rightly marks this one down: nobody ever signed in to it.
    out["connector_when_reached"] = j.rows("SELECT status FROM connectors WHERE id = %s", link)[0]["status"]
    write("UPDATE connectors SET status = 'active' WHERE id = %s", link)
    out["working"] = [checked(first, second), saved()]
    j.check("a_working_source_says_nothing", out["working"] == [["connected", "connected"], []], out["working"])

    write("UPDATE connectors SET status = 'disconnected' WHERE id = %s", link)
    failing = checked(first), checked(second), checked(first)
    j.until("both devices to hear", 10, lambda: laptop.told("new") and phone.told("new"))
    # As if a server had stopped after telling them and before saving that: now both would tell, at the same moment.
    write("UPDATE rag_sources SET status = 'syncing', metadata = metadata - 'attentionTold' WHERE id = %s", source)
    failing += (checked(first, second),)
    out["told_again_after_a_stop"] = j.rows("SELECT metadata->>'attentionTold' AS told FROM rag_sources WHERE id = %s", source)[0]["told"]
    time.sleep(1)
    out["failing"] = {"checks": failing, "saved": saved(), "laptop": list(laptop.heard), "phone": list(phone.heard), "switched_off": off.status_code}
    one = mine()[0]["id"]
    j.check("one_that_stops_is_told_once_to_its_admins", all(set(x) == {"error"} for x in failing) and out["told_again_after_a_stop"] == "true" and sorted(r["user_id"] for r in saved()) == sorted([owner["id"], admin["id"]])
            and {r["title"] for r in saved()} == {"Team notes needs attention"} and [d.told("new") for d in (laptop, phone)] == [1, 1]
            and [n["id"] for n in shown(owner, org)] == [one], out["failing"])
    out["others"] = {"member": [list(mates.heard), shown(mate, org)], "another_workspace": [list(outside.heard), shown(*other)], "the_admin_who_switched_it_off": list(muted.heard)}
    j.check("nobody_else_hears_and_a_switched_off_bell_stays_quiet", off.status_code == 200 and not muted.heard
            and out["others"]["member"] == [[], []] and out["others"]["another_workspace"] == [[], []], out["others"])

    write("UPDATE connectors SET status = 'active' WHERE id = %s", link)
    works = checked(second)
    j.until("both devices to hear it is settled", 10, lambda: laptop.told("read", one) and phone.told("read", one))
    out["works_again"] = [works, saved()]
    j.check("once_it_works_again_nobody_is_asked_to_look", works == ["connected"] and all(r["is_read"] for r in saved()), out["works_again"])

    write("UPDATE connectors SET status = 'disconnected' WHERE id = %s", link)
    checked(first), checked(second)
    j.until("both devices to hear of the second time", 10, lambda: laptop.told("new") == phone.told("new") == 2)
    again = mine()
    gone = j.http.delete(f"{first}/api/sources/{source}", headers={"Authorization": "Bearer " + owner["token"], "x-org-id": org}).status_code
    j.until("both devices to hear it is settled", 10, lambda: all(d.told("read", again[-1]["id"]) for d in (laptop, phone)))
    out["a_second_time_then_deleted"] = [again, gone, saved()]
    j.check("a_second_time_is_told_again_and_a_deleted_one_is_settled", [r["is_read"] for r in again] == [True, False] and gone == 200 and all(r["is_read"] for r in saved()),
            out["a_second_time_then_deleted"])
    for device in (laptop, phone, muted, mates, outside):
        device.close()


def won_sales_fall(stack, owner: dict, org: str, first: str, second: str, other: tuple[dict, str]) -> None:
    """News about the business, not about a run: approved research measured a fall. Two servers check at once, and one device is away for the second."""
    out = j.EVIDENCE["servers"]["won_sales"] = {}
    goal, place = str(j.uuid4()), j.rows("SELECT id::text FROM environments WHERE org_id = %s AND name = 'production'", org)[0]["id"]
    write("INSERT INTO goals (id, org_id, objective, status) VALUES (%s, %s, 'Synthetic sales', 'active')", goal, org)
    write("INSERT INTO connectors (org_id, name, type, status, environment, config, created_at) VALUES (%s, 'Synthetic CRM', 'hubspot', 'active', 'production', '{}', now() - interval '90 days')", org)
    mate = joined(org, "seller")
    laptop, phone = Device(first, owner, org), Device(second, owner, org)
    mates, outside = Device(second, mate, org), Device(second, other[0], other[1])

    def watch(*measured: object) -> dict:
        # The stand-in connection has nothing to sign in with, so the servers' own connection check marks it broken now and then.
        write("UPDATE connectors SET status = 'active' WHERE org_id = %s AND type = 'hubspot'", org)
        ran = subprocess.run([j.sys.executable, str(j.HERE / "sales_watch.py"), *map(str, measured)], cwd=j.ROOT / "backend", env=stack.env,
                             capture_output=True, text=True, timeout=120, **j.as_user("M2_API_USER"))
        line = next((x for x in ran.stdout.splitlines() if x.startswith("CHECKED ")), None)
        assert line, f"the check for sales exited {ran.returncode} {ran.stderr[-600:]}"
        return json.loads(line.removeprefix("CHECKED "))

    def saved() -> list[dict]:
        return [row for row in everyone() if row["user_id"] == owner["id"]]

    def everyone() -> list[dict]:
        return j.rows("""SELECT id::text, user_id::text, title, is_read FROM notifications
                         WHERE org_id = %s AND entity_type = 'sales_change' ORDER BY created_at, id""", org)

    def shown(base: str) -> list[str]:
        return [n["id"] for n in inbox(base, owner, org)["notifications"] if n["entity_type"] == "sales_change"]

    watch(org, owner["id"], goal, place, 100000, 60000)
    at_once = [threading.Thread(target=watch) for _ in range(2)]
    for one in at_once:
        one.start()
    for one in at_once:
        one.join()
    j.until("both devices to hear", 10, lambda: laptop.told("new") and phone.told("new"))
    time.sleep(1)
    fell = saved()
    out["a_fall"] = {"saved": fell, "laptop": list(laptop.heard), "phone": list(phone.heard), "shown": [shown(first), shown(second)]}
    j.check("a_fall_in_sales_is_told_once_on_each_device", len(fell) == 1 and "won sales down 40%" in fell[0]["title"]
            and laptop.told("new") == phone.told("new") == 1 and out["a_fall"]["shown"] == [[fell[0]["id"]]] * 2, out["a_fall"])
    j.check("a_device_is_told_that_there_is_news_and_not_the_figures", all(set(said) == {"id", "change", "type"} for said in laptop.heard + phone.heard), out["a_fall"])

    phone.close()
    heard = len(phone.heard)
    watch(org, owner["id"], goal, place, 100000, 20000)
    j.until("the laptop to hear of the larger fall", 10, lambda: laptop.told("new") == 2)
    back = Device(second, owner, org)
    old, new = saved()
    out["away"] = {"saved": [old, new], "phone": [len(phone.heard) - heard, list(back.heard)], "shown": [shown(first), shown(second)]}
    j.check("the_device_that_was_away_finds_the_latest_and_the_old_one_is_settled", "won sales down 80%" in new["title"] and [old["is_read"], new["is_read"]] == [True, False]
            and out["away"]["phone"] == [0, []] and out["away"]["shown"] == [[new["id"], old["id"]]] * 2, out["away"])

    gone = j.http.post(f"{second}/api/notifications/{new['id']}/archive", headers={"Authorization": "Bearer " + owner["token"], "x-org-id": org}).status_code
    j.until("the laptop to hear it was dismissed", 10, lambda: laptop.told("archived", new["id"]))
    again = watch()
    out["dismissed"] = {"status": gone, "checked_again": again, "shown": [shown(first), shown(second)], "laptop": list(laptop.heard)}
    j.check("dismissed_on_one_device_it_is_gone_from_both_and_not_told_again", gone == 200 and again["told"] == 0 and out["dismissed"]["shown"] == [[old["id"]]] * 2
            and laptop.told("new") == 2, out["dismissed"])
    leads = {r["user_id"] for r in j.rows("SELECT user_id::text FROM organization_members WHERE org_id = %s AND role IN ('owner', 'admin')", org)}
    out["others"] = {"member": [list(mates.heard), inbox(second, mate, org)["notifications"]], "another_workspace": list(outside.heard),
                     "not_an_owner_or_admin": sorted({row["user_id"] for row in everyone()} - leads)}
    j.check("only_its_owners_and_admins_hear_about_sales", out["others"] == {"member": [[], []], "another_workspace": [], "not_an_owner_or_admin": []}, out["others"])
    for device in (laptop, back, mates, outside):
        device.close()
    left(org, mate)


def only_an_operator_can_settle(owner: dict, org: str, first: str, second: str, other: tuple[dict, str]) -> None:
    """A problem in another workspace that only the platform's own people can settle: both servers look for it by themselves."""
    out = j.EVIDENCE["servers"]["an_operators_problem"] = {}
    kind, admin = "synthetic_drill_" + j.uuid4().hex[:8], joined(org, "opsadmin")
    write("UPDATE organization_members SET role = 'admin' WHERE org_id = %s AND user_id = %s", org, admin["id"])
    write("INSERT INTO platform_admins (user_id, email) VALUES (%s, %s)", owner["id"], owner["email"])
    laptop, phone = Device(first, owner, org), Device(second, owner, org)
    colleague, customer = Device(second, admin, org), Device(first, other[0], other[1])

    def saved() -> list[dict]:
        return j.rows("SELECT id::text, user_id::text, org_id::text, entity_type, is_read FROM notifications WHERE body LIKE %s ORDER BY created_at", f"%{kind.replace('_', ' ')}%")

    def shown(where: str, who: dict = owner, home: str = org) -> list[list]:
        ours = {row["id"] for row in saved()}
        return [[n["id"], n["is_read"]] for n in inbox(where, who, home)["notifications"] if n["id"] in ours]

    write("INSERT INTO billing_safety_alerts (dedupe_key, org_id, kind) VALUES (%s, %s, %s)", kind, other[1], kind)
    j.until("the operator's two devices to hear", 30, lambda: saved() and all(d.told("new", saved()[0]["id"]) for d in (laptop, phone)))
    time.sleep(12)  # Each server looks at least twice more.
    one = saved()[0]["id"]
    out["opened"] = {"saved": saved(), "laptop": laptop.told("new", one), "phone": phone.told("new", one), "shown": [shown(first), shown(second)]}
    j.check("an_operators_problem_is_told_once_on_each_of_their_devices", [(r["user_id"], r["org_id"], r["entity_type"], r["is_read"]) for r in saved()] == [(owner["id"], org, "operator_problem", False)]
            and [laptop.told("new", one), phone.told("new", one)] == [1, 1] and out["opened"]["shown"] == [[[one, False]]] * 2, out["opened"])
    out["others"] = {"another_admin_there": [list(colleague.heard), shown(second, admin)], "the_workspace_it_is_about": [list(customer.heard), shown(first, *other)]}
    j.check("no_customer_or_workspace_admin_hears_of_it", all(x == [[], []] for x in out["others"].values()), out["others"])

    time.sleep(50)  # A notice under a minute old isn't taken for settled: another server may have seen what this one hasn't yet.
    write("UPDATE billing_safety_alerts SET resolved_at = now() WHERE dedupe_key = %s", kind)
    j.until("both devices to hear it is settled", 40, lambda: laptop.told("read", one) and phone.told("read", one))
    out["settled"] = [saved(), shown(first), shown(second)]
    j.check("once_settled_it_asks_for_nothing", [r["is_read"] for r in saved()] == [True] and shown(first) == shown(second) == [[one, True]], out["settled"])

    write("UPDATE billing_safety_alerts SET resolved_at = NULL WHERE dedupe_key = %s", kind)
    j.until("both devices to hear it opened again", 30, lambda: len(saved()) == 2 and all(d.told("new", saved()[1]["id"]) for d in (laptop, phone)))
    again = saved()
    write("DELETE FROM platform_admins WHERE user_id = %s", owner["id"])
    j.until("both devices to hear they are gone", 30, lambda: all(d.told("deleted", again[1]["id"]) for d in (laptop, phone)))
    out["again_then_no_longer_an_operator"] = [again, saved(), shown(first), shown(second)]
    j.check("opened_again_it_is_news_and_goes_with_the_role", [r["is_read"] for r in again] == [True, False] and saved() == shown(first) == shown(second) == [], out["again_then_no_longer_an_operator"])
    write("UPDATE billing_safety_alerts SET resolved_at = now() WHERE dedupe_key = %s", kind)
    for device in (laptop, phone, colleague, customer):
        device.close()


def values(said, at: str = "") -> dict:
    """Every single value of an answer, by where it is."""
    if isinstance(said, (dict, list)):
        return {k: v for name, inner in (said.items() if isinstance(said, dict) else enumerate(said)) for k, v in values(inner, f"{at}/{name}").items()}
    return {at: said}


def only_pages(stack, first: str, line) -> None:
    """The process that only answers page reads: the same answers, no change, and nobody who was removed, also on a page left open."""
    base, out = stack.start_pages(), j.EVIDENCE["servers"].setdefault("only_pages", {"rounds": []})
    case = j.saved_goal()
    org, owner = case["org"], case["requester"]
    j.call("POST", f"/api/goals/objectives/{case['goal']}/execute", owner, org=org, body={"revisionId": case["revision"]})
    waiting = j.runs_of(case)[0]["run_id"]
    paths = [f"/api/goals/objectives/{case['goal']}/progress", "/api/runs", "/api/approvals", "/api/goals", "/api/notifications", "/api/notifications/unread-count"]

    def read(where: str, path: str, who: dict = owner) -> httpx.Response:
        return j.http.get(where + path, headers={"Authorization": "Bearer " + who["token"], "x-org-id": org})
    write("INSERT INTO notifications (org_id, user_id, title) VALUES (%s, %s, 'Synthetic')", org, owner["id"])  # So that no list is empty.
    out["the_same"] = {}
    for path in paths:  # What the first server itself says differently a moment later, such as minutes left, isn't compared.
        before, there, after = read(first, path), read(base, path), read(first, path)
        one, two, three = (values(x.json()) for x in (before, there, after))
        steady = {k for k in one if one[k] == three.get(k, ...)}
        out["the_same"][path] = {"status": [x.status_code for x in (before, there, after)], "values": len(one), "rows": max((len(v) for v in before.json().values() if isinstance(v, list)), default=None) if isinstance(before.json(), dict) else len(before.json()), "compared": len(steady),
                                 "differ": sorted(k for k in steady if two.get(k, ...) != one[k])[:10], "only_in_one": sorted(set(one) ^ set(two))[:10]}
    j.check("its_pages_say_what_the_main_servers_say", all(x["status"] == [200] * 3 and x["compared"] >= 0.8 * x["values"] > 0 and (x["rows"] or path.endswith(("/progress", "/unread-count"))) and not x["differ"] and not x["only_in_one"]
            for path, x in out["the_same"].items()), out["the_same"])

    def tried(method: str, path: str) -> int:
        return j.http.request(method, base + path, headers={"Authorization": "Bearer " + owner["token"], "x-org-id": org}, json=None if method == "GET" else {}).status_code
    out["refused"] = {f"{m} {p}": tried(m, p) for m, p in (("POST", f"/api/approvals/{waiting}/approve"), ("POST", "/api/workflows/execute"), ("POST", "/api/assistant/chat"),
                      ("DELETE", f"/api/goals/{case['goal']}"), ("PATCH", "/api/goals"), ("GET", "/api/billing"), ("GET", f"/api/runs/{waiting}"))}
    out["still_waiting"] = j.runs_of(case)[0]["status"]
    j.check("it_takes_no_change_and_no_other_page", set(out["refused"].values()) == {421} and out["still_waiting"] == "pending_approval", [out["refused"], out["still_waiting"]])

    # Someone with no workspace yet gets one from the main server. This one says to ask there, not that they have none.
    new = j.person("new")  # Signing up makes one at once, so theirs is taken away first; its address too, which the next one would repeat.
    write("UPDATE organizations SET slug = slug || '-old' WHERE id IN (SELECT org_id FROM organization_members WHERE user_id = %s)", new["id"])
    write("DELETE FROM organization_members WHERE user_id = %s", new["id"])
    out["no_workspace_yet"] = [[j.http.get(x + p, headers={"Authorization": "Bearer " + new["token"]}).status_code for p in ("/api/goals", "/api/runs", "/api/approvals", "/api/notifications")] for x in (base, first, base)]
    j.check("someone_with_no_workspace_is_sent_to_the_main_server", out["no_workspace_yet"] == [[421] * 4, [200] * 4, [200] * 4], out["no_workspace_yet"])

    stays = joined(org, "stays")
    open_page = Device(base, stays, org)

    def ended_after(devices: list[Device], most: float) -> list[float | None]:
        began, took = time.monotonic(), [None] * len(devices)
        while None in took and time.monotonic() - began < most:
            for n, device in enumerate(devices):
                if took[n] is None and not device.thread.is_alive():
                    took[n] = round(time.monotonic() - began, 2)
            time.sleep(0.01)
        return took
    for n in range(ROUNDS):
        who = joined(org, f"reader{n}")
        inside, devices = [ask(x, who, org, paths) for x in (first, base)], [Device(x, who, org) for x in (first, base)]
        removed_through(first, owner, org, who)
        out["rounds"].append({"inside": inside, "open_pages": [d.status for d in devices], "ended_after_s": ended_after(devices, 5), "after": refused_after(base, who, org, paths),
                              "said": sum(len(d.heard) for d in devices), "opened_again": [Device(x, who, org).status for x in (first, base)]})
    rounds = out["rounds"]
    j.check("everyone_read_every_page_there_first", all({s for x in r["inside"] for s in x} == {200} and r["open_pages"] == [200, 200] for r in rounds), rounds)
    j.check("removed_through_the_main_server_they_read_no_page_there", all(set(r["after"]["then"]) == {403} and r["after"]["last_let_in_s"] <= AT_ONCE_S for r in rounds), [r["after"] for r in rounds])
    j.check("their_open_pages_end_in_both", all(None not in r["ended_after_s"] and max(r["ended_after_s"]) <= AT_ONCE_S and not r["said"] and r["opened_again"] == [403, 403] for r in rounds), rounds)

    def hears() -> bool:
        before = open_page.told("read")
        j.http.post(first + "/api/notifications/read-all", headers={"Authorization": "Bearer " + stays["token"], "x-org-id": org}).raise_for_status()
        return bool(j.until("the open page to hear", 10, lambda: open_page.told("read") > before))
    out["those_who_stay_hear"] = [hears()]

    # Nobody can tell it now. It must ask the database each time, and an open page must not outlive its next sign of life (25 s).
    gone = joined(org, "gone")
    out["messenger_away"] = away = {"inside": ask(base, gone, org, paths)}
    left_open = Device(base, gone, org)
    line.shutdown(nosave=True)
    time.sleep(3)
    away["still_in"] = ask(base, gone, org, paths)
    left(org, gone)
    away["removed"], away["its_open_page_ended_after_s"], away["it_was_told"] = ask(base, gone, org, paths), ended_after([left_open], 40)[0], len(left_open.heard)
    j.check("without_the_messenger_it_asks_each_time_and_open_pages_end", set(away["inside"] + away["still_in"]) == {200} and set(away["removed"]) == {403}
            and away["its_open_page_ended_after_s"] is not None and away["its_open_page_ended_after_s"] <= 30 and not away["it_was_told"], away)
    # One more, let in while it's out of touch, then removed unheard and not asked about again. What it remembers of them must go once it's back.
    late = joined(org, "late")
    inside, at = ask(base, late, org, paths), time.monotonic()
    left(org, late)
    subprocess.run(["redis-server", "--port", "6399", "--bind", "127.0.0.1", "--save", "", "--appendonly", "no", "--daemonize", "yes"],
                   check=True, stdout=subprocess.DEVNULL, timeout=30)
    j.until("every server to be back in touch", 60, lambda: in_touch(line, 5))  # Two with a worker each, and this one without.
    first_answer, after = ask(base, late, org, paths), round(time.monotonic() - at, 2)
    out["messenger_back"] = back = {"let_in_while_away": inside, "removed_unheard": first_answer, "asked_again_after_s": after, "removed": ask(base, gone, org, paths), "opened_again": Device(base, gone, org).status}
    out["those_who_stay_hear"].append(hears())
    j.check("once_it_is_back_nothing_old_is_shown", set(back["let_in_while_away"]) == {200} and set(back["removed_unheard"]) == {403}
            and back["asked_again_after_s"] < 20 and set(back["removed"]) == {403} and back["opened_again"] == 403, back)
    j.check("those_who_stay_keep_their_open_page_throughout", out["those_who_stay_hear"] == [True, True] and open_page.thread.is_alive(), out["those_who_stay_hear"])
    open_page.close()

    out["it"] = did = stack.pages_did()
    j.check("it_ran_no_job_and_no_read_tried_to_change_anything", did["running"] and did["said_jobs_are_off"] and not did["changes_it_refused"]
            and not any("resource_tracker" not in c for c in did["programs_it_started"]), did)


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
    a_source_stops_working(owner, org, first, second, (others, other))
    won_sales_fall(stack, owner, org, first, second, (others, other))
    only_an_operator_can_settle(owner, org, first, second, (others, other))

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

    only_pages(stack, first, line)
