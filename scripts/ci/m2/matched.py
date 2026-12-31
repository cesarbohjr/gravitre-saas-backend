"""journey.py matched [N]: a signed-in person asks one question N times (15) in each way the website offers, alone and then beside a busy workspace.

Spoken with Voice open, typed with Voice open, and typed with Voice closed. The first two are answered in text and aloud by the same
session; the third in text. For each: when the answer to what they asked could first be read, and first be heard.
A question typed is timed from the Enter key. A question spoken is timed from the recogniser's final words, which are stand-ins here, so
hearing the words is not in it. The site is the one built for production, not the development one. Every attempt is kept; one without an answer counts as endless, and is never dropped.
It also holds the ways of asking against each other: the same fact each time, one answer for each question, and nothing started by any.
"""
from __future__ import annotations

import json
import math
import time

import __main__ as j
from overtalk import USEFUL, events, spread
from talk import Door

WAYS = ("spoken", "typed_in_voice", "typed")
PATIENCE_S = 30
THANKS, THANKED = "Write one sentence thanking the team", "Thank you for closing that ticket so quickly"


def matched(times: int) -> None:
    case, loud, _door = j.saved_goal(), j.saved_goal(), Door()  # The page reaches Voice through it.
    j.start_from_voice(case)
    case["useful"] = USEFUL
    runs, conversation, out = j.runs_of(case), case["conversation"], j.OUT / "web-matched.live"
    for left in ("live", "do", "part"):
        (j.OUT / f"web-matched.{left}").unlink(missing_ok=True)
    page, asked = None, []

    def live() -> dict:
        try:
            return json.loads(out.read_text())
        except (FileNotFoundError, json.JSONDecodeError):  # Not there yet, or being written.
            return {"heard": [], "sockets": [], "read": [], "done": [], "now": 0}

    def wait(what: str, seconds: float, test, every: float = 0.05):
        value = j.until(what, seconds, lambda: page.poll() is not None or test(), every=every)
        if page.poll() is not None:
            print((j.OUT / "browser-matched.log").read_text()[-4000:])
            raise SystemExit(f"FIRST_BREAK: the browser stopped before {what}")
        return value

    def kept(text: str) -> list[dict]:
        return j.rows("SELECT role, content FROM conversation_messages WHERE conversation_id=%s AND position(%s in content) > 0", conversation, text)

    count = 0

    def person(what: str, text: str = "") -> float:
        nonlocal count
        count += 1
        part = j.OUT / "web-matched.doing"
        part.write_text(json.dumps({"n": count, "what": what, "text": text}))
        part.replace(j.OUT / "web-matched.do")
        return wait(f"the person to {what}", 90, lambda: next((d["at"] for d in live()["done"] if d["n"] == count), None))

    def quiet() -> bool:
        now = live()
        return bool(now["now"]) and (not now["heard"] or (now["heard"][-1]["to"] is not None and now["now"] - now["heard"][-1]["to"] > 900))

    def ask(way: str, when: str) -> None:
        wait("the last answer to be over", 60, quiet)
        since = time.time()
        if way == "spoken":
            j.http.post(f"{j.STUB}/_m2/say", json={"conversation": f"{conversation}:next", "text": j.ASK}).raise_for_status()
            at = wait("their words to be final", 20, lambda: events("speech_final", since))[0]["at"] * 1000
        else:
            at = person("type", j.ASK)
        one = {"way": way, "when": when, "at": at, "read_ms": None, "heard_ms": None}
        end = time.time() + PATIENCE_S
        while time.time() < end and (one["read_ms"] is None or (way != "typed" and one["heard_ms"] is None)):
            now = live()
            if one["read_ms"] is None:
                one["read_ms"] = next((t - at for t in now["read"] if t > at), None)
            if way != "typed" and one["heard_ms"] is None:
                spoken = [e for e in events("first_audio_frame_ready", at / 1000) if e["conversation"] == conversation]
                useful = next((e for e in spoken if USEFUL in e["text"]), None)
                sound = next((h["from"] for h in now["heard"] if h["from"] > at), None)
                if useful and sound:  # A word like "One moment" isn't an answer: after one, it counts from when its own sound existed.
                    one["said_first"] = spoken[0]["text"]
                    one["heard_ms"] = (sound if useful is spoken[0] else max(sound, useful["at"] * 1000)) + now["latency"] - at
            time.sleep(0.05)
        asked.append(one)
        print(json.dumps(one), flush=True)

    j.http.post(f"{j.STUB}/_m2/say", json={"conversation": conversation, "text": j.ASK}).raise_for_status()
    page = j.browser(case, "matched", "", background=True)
    busy = None
    try:
        wait("the first answer to be heard", 240, lambda: live()["heard"])
        person("type", j.ASK)  # Once before the clock, so no way of asking pays for a cold start.
        person("type", THANKS)  # Straight after it, while that one is being answered: each keeps its own answer.
        wait("both to be answered", 60, lambda: all(len(kept(text)) == 1 for text in (THANKS, THANKED)))
        # The first timed question must not talk over the second answer. While Voice is still on the first, that line goes to Chat and is only
        # read. Otherwise it is heard, a moment after it is saved. So wait until nothing has sounded for three seconds.
        saved = time.time()
        wait("both answers to be over", 60, lambda: time.time() - saved > 3 and quiet() and live()["now"] - live()["heard"][-1]["to"] > 3000)
        for when in ("alone", "beside_busy"):
            if when == "beside_busy":
                busy = j.busy_work(loud, 34 * times + 15)  # An answer is heard out before the next question, about 13 s.
                for lane in busy:
                    lane.__enter__()
                time.sleep(3)
            for way in ("spoken", "typed_in_voice"):
                for _ in range(times):
                    ask(way, when)
            wait("the last answer to be over", 60, quiet)
            person("stop")
            for _ in range(times):
                ask("typed", when)
            if when == "alone":
                person("start")
                wait("Voice to be back", 90, lambda: len(live()["sockets"]) > 1 and live()["sockets"][-1]["ready"])
        over = time.time()
        (j.OUT / "web-matched.go").write_text("go")
        code = page.wait(60)
    finally:
        for lane in busy or ():
            lane.__exit__(None, None, None)
        if page.poll() is None:
            page.kill()
    still = [lane.told() for lane in busy]
    if code:
        print((j.OUT / "browser-matched.log").read_text()[-4000:])
        raise SystemExit(f"FIRST_BREAK: browser matched exited {code}")
    web = json.loads((j.OUT / "web-matched.json").read_text())
    known = lambda value: math.inf if value is None else value  # noqa: E731
    j.EVIDENCE["timings_ms"] = {when: {way: {leg: spread([known(a[leg]) for a in asked if (a["way"], a["when"]) == (way, when)])
                                             for leg in ("read_ms", "heard_ms") if way != "typed" or leg == "read_ms"} for way in WAYS}
                                for when in ("alone", "beside_busy")}
    j.EVIDENCE["asked"], j.EVIDENCE["busy"], j.EVIDENCE["targets_ms"] = asked, still, {"useful_sound_p50": 500}
    # Where each turn's time went, from the record the app itself keeps of every Voice turn. Its clock starts at the last word still being
    # recognised when they speak, and at the typed line when they type, so the two aren't compared with each other or with timings_ms.
    turns = {}
    for row in j.rows("SELECT metadata, extract(epoch FROM created_at)*1000 AS at FROM audit_events WHERE action='runtime.turn_latency.critical_path'"
                      " AND resource_id=%s AND metadata->>'voice_transport'='pipecat_duplex' ORDER BY created_at", conversation):
        last = next((a for a in reversed(asked) if a["at"] < float(row["at"])), None)
        if last and last["way"] != "typed":
            turns.setdefault((last["when"], last["way"]), []).append(row["metadata"])
    column = lambda records, part: {name: {k: v for k, v in spread([r[part][name] for r in records if name in r[part]]).items() if k != "all"}  # noqa: E731
                                    for name in dict.fromkeys(n for r in records for n in r[part]) if not name.startswith("brain.")}
    j.EVIDENCE["stages_ms"] = {f"{when}, {way}": {"reached_after": column(records, "waterfall"), "took": column(records, "stage_durations_ms")}
                               for (when, way), records in turns.items()}
    j.EVIDENCE["limits"] = ["stages_ms starts at the last interim words of a spoken turn, so it includes the stand-in recogniser's own delay, and at the typed line of a typed one. Don't compare them with each other or with timings_ms.",
                            "Speech to words is a stand-in, so recognition and its accuracy are not measured.",
                            "The model and the speech are stand-ins, and sound is measured where the page hands it to the machine. Not a device or provider result."]
    j.save()
    print(json.dumps({when: {way: {leg: {k: v for k, v in got.items() if k != "all"} for leg, got in legs.items()} for way, legs in ways.items()}
                      for when, ways in j.EVIDENCE["timings_ms"].items()}, indent=1), flush=True)
    print(json.dumps({who: {name: [v["p50"], v["p95"], v["samples"]] for name, v in got["reached_after"].items()} for who, got in j.EVIDENCE["stages_ms"].items()}, indent=1), flush=True)
    j.check("every_voice_turn_says_where_its_time_went", len(turns) == 4 and all(len(records) == times for records in turns.values()), {str(k): len(v) for k, v in turns.items()})
    j.check("every_question_was_answered_in_every_way", len(asked) == 6 * times and all(
        a["read_ms"] is not None and (a["way"] == "typed" or a["heard_ms"] is not None) for a in asked), asked)
    j.check("the_workspace_was_busy_throughout", all(lane.last_due >= over for lane in busy), still)
    j.check("typing_with_voice_open_is_answered_aloud", all(a["heard_ms"] is not None for a in asked if a["way"] == "typed_in_voice"), asked)
    j.check("no_answer_was_given_twice", len([t for t in web["read"] if t > asked[0]["at"]]) == len(asked), [len(web["read"]), len(asked)])
    said = {m["id"]: m["text"] for m in web["messages"]}
    pairs = [(text, said.get(i.replace("voice-user-", "voice-assistant-"), "")) for i, text in said.items() if i.startswith("voice-user-")]
    j.check("two_typed_at_once_each_have_their_own_answer", len(pairs) >= 4 * times and all((j.ASK in asked_ and USEFUL in answer) or (THANKS in asked_ and THANKED in answer) for asked_, answer in pairs)
            and sum(THANKED in text for text in said.values()) == 1 and len(kept(THANKS)) == len(kept(THANKED)) == 1, [pairs[:3], kept(THANKS), kept(THANKED)])
    j.check("the_sessions_had_no_errors", not any(s["errors"] for s in web["sockets"]), web["sockets"])
    j.check("asking_started_nothing", j.runs_of(case) == runs and not j.writes_of(case) and not j.receipts_of(case), j.runs_of(case))
