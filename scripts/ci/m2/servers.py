"""journey.py servers: two servers on one database. Someone removed through one of them is refused by the other at once.

Each server remembers for 20 seconds who may enter which workspace, and is told by the other when that changes. First a
removal nobody is told about shows that the second server really does answer from memory. Then people are removed through
either server, and the messenger between them (Redis) goes away and comes back.
"""
from __future__ import annotations

import subprocess
import time

import __main__ as j
import psycopg
import redis

ROUNDS, AT_ONCE_S = 10, 0.5
PAGES = ("/api/approvals", "/api/workflows")


def ask(base: str, who: dict, org: str) -> list[int]:
    """Two pages, asked with the session they still have. A change asks the database for the person's role every time."""
    return [j.http.get(base + path, headers={"Authorization": "Bearer " + who["token"], "x-org-id": org}).status_code for path in PAGES]


def change(base: str, who: dict, org: str) -> int:
    return j.http.post(base + "/api/workflows", headers={"Authorization": "Bearer " + who["token"], "x-org-id": org},
                       json={"name": "Note", "description": "Synthetic"}).status_code


def in_touch(line) -> bool:
    try:
        return len([c for c in line.client_list() if c["cmd"].split("|")[0] == "xread"]) >= 2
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
