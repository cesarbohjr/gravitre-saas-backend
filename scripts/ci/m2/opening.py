"""journey.py opening: what Voice says first, on the real website, to a signed-in person who asked for it.

The network goes away before they hear it, so the next session says it. They type halfway, so only what they heard stays in the
conversation. They ask why, then about something else. After that it is never said again; and a notice they cleared, one that is no longer true, or any notice once they lost
access or turned this off, is never said at all. The browser's own reports of what it played decide what was heard; the speech is a stand-in tone.
"""
from __future__ import annotations

import json
import time

import __main__ as j
from speed import PACE, documents
from talk import Door

QUESTION = "What is waiting for me?"
WHY = "Because a change isn't made until someone approves it."


def notice(case: dict, run: str) -> dict:
    found = j.rows("SELECT id::text, title, is_read, is_archived, spoken_at IS NOT NULL AS spoken FROM notifications WHERE org_id=%s AND user_id=%s "
                   "AND type='approval_needed' AND entity_id=%s", case["org"], case["requester"]["id"], run)
    assert len(found) == 1, found
    return found[0]


def kept(case: dict) -> list[list[str]]:
    answer = j.call("GET", f"/api/conversations/{talking_in()}/messages", case["requester"], org=case["org"], ok=None)
    if answer.status_code == 404:  # Nothing was ever stored.
        return []
    said = answer.raise_for_status().json()
    return [[m["role"], m["content"]] for m in (said["messages"] if isinstance(said, dict) else said)]


def log(event: str) -> list[dict]:
    return [e for e in map(json.loads, j.SPEECH.read_text().splitlines()) if e["event"] == event] if j.SPEECH.exists() else []


def spoken() -> list[str]:
    return [e["text"] for e in log("first_audio_frame_ready")]


def talking_in() -> str:
    """The conversation of the newest connection. The website starts one of its own when there is nothing to open."""
    return log("session")[-1]["conversation"]


def waiting(case: dict) -> str:
    """The Goal started from its page. (By voice, a "yes" counts only once the question was played, and this script plays nothing.)"""
    before = {r["run_id"] for r in j.runs_of(case)}
    if before:
        case["revision"] = j.prepare_plan(case["goal"], case["org"], case["connector"], case["requester"])
    j.call("POST", f"/api/goals/objectives/{case['goal']}/execute", case["requester"], org=case["org"], body={"revisionId": case["revision"]})
    new = [r for r in j.runs_of(case) if r["run_id"] not in before]
    assert [r["status"] for r in new] == ["pending_approval"], new
    return new[0]["run_id"]


def opening() -> None:
    case, door = j.saved_goal(), Door()
    first = waiting(case)
    title = notice(case, first)["title"]
    page = j.browser(case, "opening", first, background=True)

    def step(name: str) -> None:
        j.until(f"the page to reach {name}", 240, lambda: page.poll() is not None or (j.OUT / f"web-opening.{name}").exists())
        if page.poll() is not None:
            print((j.OUT / "browser-opening.log").read_text()[-4000:])
            raise SystemExit(f"FIRST_BREAK: the browser stopped before {name}")

    def go(name: str, **told) -> None:
        (j.OUT / f"web-opening.{name}.go").write_text(json.dumps(told))

    for old in j.OUT.glob("web-opening.*"):
        if old.suffix != ".json" or old.name != "web-opening.json":
            old.unlink()
    seen = j.EVIDENCE["notices"] = {}
    try:
        step("asked")  # They chose it in Settings and are about to press "Start voice".
        go("asked", title=title)
        j.until("the opening's first sound", 60, lambda: spoken(), every=0.02)
        cut = door.slam()
        step("dropped")  # The page came back by itself and waited; they ended it.
        seen["dropped"] = {**notice(case, first), "cut": cut, "messages": kept(case)}
        go("dropped")
        step("interrupted")  # Next session: they heard the news, and typed before the rest was said.
        j.until("the typed question and its answer to be stored", 90, lambda: len(kept(case)) >= 7)
        time.sleep(3)  # Long enough for the page to store the question again, if it thought it was missing.
        seen["heard"] = {**notice(case, first), "messages": kept(case)}
        go("interrupted", conversation=talking_in())
        step("silent")  # One more session.
        seen["silent"] = {**notice(case, first), "spoken": spoken()}

        j.call("POST", f"/api/approvals/{first}/reject", case["reviewer"], org=case["org"], body={"reason": "Not now"})
        second = waiting(case)
        go("silent", title=notice(case, second)["title"])
        step("cleared")  # They cleared it in the bell, then opened Voice.
        seen["cleared"] = notice(case, second)
        j.call("POST", f"/api/approvals/{second}/reject", case["reviewer"], org=case["org"], body={"reason": "Not now"})
        third = waiting(case)
        with j.psycopg.connect(j.CONFIG["DB_URL"]) as db:  # As if the other's decision hadn't reached this inbox yet.
            j.call("POST", f"/api/approvals/{third}/reject", case["reviewer"], org=case["org"], body={"reason": "Not now"})
            db.execute("UPDATE notifications SET is_read=false WHERE org_id=%s AND user_id=%s AND entity_id=%s", (case["org"], case["requester"]["id"], third))
        go("cleared")
        step("stale")
        seen["stale"] = notice(case, third)
        turned_off = waiting(case)  # News again, but they chose Nothing in Settings first.
        go("stale")
        with j.psycopg.connect(j.CONFIG["DB_URL"]) as db:  # An agent nobody has chosen a voice for.
            agent = str(db.execute("INSERT INTO agents (org_id, name, department) VALUES (%s, 'Desk helper', 'Support') RETURNING id", (case["org"],)).fetchone()[0])

        def stored() -> str | None:
            row, = j.rows("SELECT voice_profile->>'voice_id' AS voice FROM agents WHERE id=%s", agent)
            return row["voice"] or None

        step("voice")
        seen["voice"] = {"stored_before": stored()}
        go("voice", agent=agent)
        step("chosen")
        seen["voice"]["stored_chosen"] = stored()
        go("chosen", agent=agent)
        step("two_parts")
        documents(case)
        j.http.post(f"{j.STUB}/_m2/pace", json=PACE).raise_for_status()
        go("two_parts")
        step("off")
        seen["voice"]["stored_reset"] = stored()
        seen["off"] = notice(case, turned_off)
        j.call("POST", f"/api/approvals/{turned_off}/reject", case["reviewer"], org=case["org"], body={"reason": "Not now"})
        fourth = waiting(case)
        with j.psycopg.connect(j.CONFIG["DB_URL"]) as db:
            db.execute("DELETE FROM organization_members WHERE org_id=%s AND user_id=%s", (case["org"], case["requester"]["id"]))
        go("off")
        code = page.wait(120)
    finally:
        if page.poll() is None:
            page.kill()
    if code:
        print((j.OUT / "browser-opening.log").read_text()[-4000:])
        raise SystemExit(f"FIRST_BREAK: browser opening exited {code}")
    seen["removed"] = notice(case, fourth)
    web = j.EVIDENCE["web"] = json.loads((j.OUT / "web-opening.json").read_text())
    said = j.EVIDENCE["said"] = spoken()
    j.save()

    sessions = web["sessions"]
    whole = next(text for text in said if "Approvals page" in text).strip()
    of_ours = [text for role, text in seen["heard"]["messages"] if role == "assistant"]
    j.check("they_turned_it_on_in_settings", web["saved"] == 200, web["saved"])
    j.check("a_drop_before_it_is_heard_gives_it_back", seen["dropped"]["cut"] >= 1 and not seen["dropped"]["spoken"] and not seen["dropped"]["is_read"]
            and not seen["dropped"]["messages"], seen["dropped"])
    j.check("coming_back_after_the_drop_does_not_say_it_again", len(sessions["dropped"]) == 2 and sessions["dropped"][1]["ready"]
            and not sessions["dropped"][1]["said"] and not sessions["dropped"][1]["audio"], sessions["dropped"])
    j.check("the_next_session_says_it", title in whole and sessions["heard"][0]["said"].strip().startswith(whole) and sessions["heard"][0]["played"] and seen["heard"]["spoken"], [title, sessions["heard"]])
    j.check("only_what_was_heard_is_kept_when_they_type", of_ours and of_ours[0].startswith(title) and whole.startswith(of_ours[0]) and len(of_ours[0]) < len(whole)
            and not any("Approvals page" in text for text in of_ours[:1]) and [text for role, text in seen["heard"]["messages"] if role == "user"] == [QUESTION, "Why?", j.ASK], seen["heard"]["messages"])
    j.check("the_typed_question_is_answered", of_ours[1:2] == ["One request is waiting for an approver."], of_ours)
    j.check("asked_why_it_still_knows_what_it_said", of_ours[2:3] == [WHY], of_ours)
    j.check("another_topic_is_answered_on_its_own", len(of_ours) == 4 and "Its latest run is waiting for approval" in of_ours[3] and title not in of_ours[3], of_ours)
    j.check("the_chat_shows_what_they_heard_after_a_reload", title in web["reloaded"] and QUESTION in web["reloaded"] and whole not in web["reloaded"], web["reloaded"][-1500:])
    quiet = {name: sessions[name] for name in ("silent", "cleared", "stale", "off")}
    j.check("it_is_not_said_again_and_cleared_untrue_or_unwanted_news_is_not_said", all(len(s) == 1 and s[0]["ready"] and not s[0]["said"] and not s[0]["audio"] for s in quiet.values()), quiet)
    j.check("the_inbox_agrees", seen["cleared"]["is_archived"] and not seen["cleared"]["spoken"] and not seen["stale"]["spoken"] and not seen["stale"]["is_read"]
            and not seen["off"]["spoken"] and not seen["off"]["is_read"], seen)
    voice = {**web["voice"], **seen["voice"]}
    j.check("an_agents_voice_is_kept_and_can_go_back_to_the_standard_one", [voice["chosen"], voice["reset"]] == [200, 200]
            and "Talia" in voice["before"] and "Eddie" in voice["afterReload"] and "Talia" in voice["afterReset"]
            and [voice["stored_before"], bool(voice["stored_chosen"]), voice["stored_reset"]] == [None, True, None], voice)
    parts = web["twoParts"]
    j.check("while_the_documents_are_read_the_page_says_so", ["first part", "Reviewing context and memory"] in parts and parts[-1] == ["both parts", ""], parts)
    j.check("without_access_nothing_is_said", any("no longer have access" in e for s in sessions["removed"] for e in s["errors"])
            and not any(s["ready"] or s["said"] or s["audio"] for s in sessions["removed"]) and not seen["removed"]["spoken"], sessions["removed"])
    j.check("listening_started_and_approved_nothing", len(j.runs_of(case)) == 5 and not j.writes_of(case) and not j.receipts_of(case)
            and {r["row"]["status"] for r in j.approvals_of(case)} == {"rejected"},  # The reviewer's own four answers.
            [j.runs_of(case), j.writes_of(case), j.approvals_of(case)])
    j.EVIDENCE["limits"] = ["The microphone is silent and the speech is a tone in a simulated browser: not a proof on a real device.",
                            "Playback reports are turned on for this journey; they are off by default, and so is what Voice says first."]
