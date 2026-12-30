"""journey.py overtalk [N]: a signed-in person on the website talks over Gravitre's reply N times (30), then loses the connection ten times.

For each time: from the moment the recogniser reports speech, how long the page's own sound output stays audible; whether anything of the cut
reply is heard after that; and how long the next answer takes to be shown and heard. Every sample is kept and none is averaged away.
Between those, as many replies are sent the way they were before the start of a reply was sent at once, for a comparison on the same
machine in the same minutes. They are reported beside the product's own times and never counted among them.
Not timed, because both are stand-ins: a real recogniser hearing the first word, and a real loudspeaker and microphone. So this can
show a miss, or that the product's own share leaves room under 300 ms; it can't show that a device meets it.
"""
from __future__ import annotations

import json
import math
import time

import __main__ as j
from talk import Door

DROPS = 10
LIMIT_MS = 300
USEFUL = "Its latest run"  # What they asked about: where the Goal stands.


def events(name: str, since: float) -> list[dict]:
    return [e for e in map(json.loads, j.SPEECH.read_text().splitlines()) if e["event"] == name and e["at"] > since]


def spread(values: list[float]) -> dict:
    ranked = sorted(values)
    pick = lambda q: round(ranked[max(0, math.ceil(q * len(ranked)) - 1)], 1)  # noqa: E731
    return {"samples": len(ranked), "p50": pick(0.5), "p95": pick(0.95), "worst": round(ranked[-1], 1), "all": [round(v, 1) for v in values]}


def overtalk(times: int) -> None:
    case, door = j.saved_goal(), Door()
    j.start_from_voice(case)  # So that the answer is long enough to talk over.
    runs, conversation, out = j.runs_of(case), case["conversation"], j.OUT / "web-overtalk.live"
    out.unlink(missing_ok=True)
    began = time.time()

    def say(key: str) -> None:
        j.http.post(f"{j.STUB}/_m2/say", json={"conversation": key, "text": j.ASK}).raise_for_status()

    def live() -> dict:
        try:
            return json.loads(out.read_text())
        except (FileNotFoundError, json.JSONDecodeError):  # Not there yet, or being written.
            return {"heard": [], "sockets": [], "now": 0}

    def talking(since: float) -> bool:
        """The page has been audible for at least a second, and still is."""
        now = live()
        return bool(now["heard"]) and now["heard"][-1]["to"] is None and now["heard"][-1]["from"] > since * 1000 and now["now"] - now["heard"][-1]["from"] > 1000

    say(conversation)
    page = j.browser(case, "overtalk", "", background=True)

    def wait(what: str, seconds: float, test, every: float = 0.02):
        value = j.until(what, seconds, lambda: page.poll() is not None or test(), every=every)
        if page.poll() is not None:
            print((j.OUT / "browser-overtalk.log").read_text()[-4000:])
            raise SystemExit(f"FIRST_BREAK: the browser stopped before {what}")
        return value

    cuts, drops = [], []
    try:
        try:
            wait("the first answer to be heard", 240, lambda: talking(began))
        except SystemExit:  # Say what the page showed instead.
            (j.OUT / "web-overtalk.go").write_text("go")
            if page.poll() is None:
                page.wait(60)
            print((j.OUT / "web-overtalk.json").read_text() if (j.OUT / "web-overtalk.json").exists() else "The page wrote nothing.")
            raise
        for n in range(2 * times):
            asked = time.time()
            say(f"{conversation}:next")
            start = wait(f"the person to talk over it ({n + 1})", 20, lambda: events("speech_start", asked))[0]["at"]
            final = wait(f"their words to be final ({n + 1})", 20, lambda: events("speech_final", asked))[0]["at"]
            wait(f"the next answer to be heard ({n + 1})", 60, lambda: talking(final))
            cuts.append({"start": start, "final": final})
        for n in range(DROPS):
            before = len(live()["sockets"])
            at = time.time()
            assert door.slam() >= 1
            wait(f"the page to come back ({n + 1})", 60, lambda: len(live()["sockets"]) > before and live()["sockets"][-1]["ready"])
            drops.append(at)
            time.sleep(1)
        (j.OUT / "web-overtalk.go").write_text("go")
        code = page.wait(60)
    finally:
        if page.poll() is None:
            page.kill()
    if code:
        print((j.OUT / "browser-overtalk.log").read_text()[-4000:])
        raise SystemExit(f"FIRST_BREAK: browser overtalk exited {code}")
    web = json.loads((j.OUT / "web-overtalk.json").read_text())
    heard, sockets = web["heard"], web["sockets"]
    late, times_of = [], {True: ([], [], []), False: ([], [], [])}  # sent at once, or as before
    for cut in cuts:
        start, final = cut["start"] * 1000, cut["final"] * 1000
        playing = [h for h in heard if h["from"] <= start and (h["to"] is None or h["to"] >= start)]
        spoken = events("first_audio_frame_ready", cut["final"])
        ready = spoken[0]["at"] * 1000
        useful = next(e for e in spoken if USEFUL in e["text"])
        cut["said_first"] = spoken[0]["text"]
        # What the page already handed over is still heard after its last sound, so that counts too.
        cut["stopped_ms"] = playing[0]["to"] + web["latency"] - start if playing and playing[0]["to"] else None
        cut["told_ms"] = next((t - start for t in web["told"] if t >= start), None)
        # The reply that was talked over, and the one that came next, were sent in different ways.
        accepted = [e for e in events("request_accepted", 0) if e["conversation"] == conversation]
        interrupted, following = [e for e in accepted if e["at"] < cut["start"]][-1], next(e for e in accepted if e["at"] > cut["start"])
        cut["reply_sent_at_once_s"], cut["next_sent_at_once_s"] = interrupted["sent_at_once_s"], following["sent_at_once_s"]
        times_of[bool(interrupted["sent_at_once_s"])][0].append(cut)
        first_text, first_sound = times_of[bool(following["sent_at_once_s"])][1:]
        if playing and playing[0]["to"]:
            late += [h for h in heard if playing[0]["to"] < h["from"] < ready]
        first_text.append(next(t for t in web["texts"] if t > final) - final)
        sound = next(h["from"] for h in heard if h["from"] > final)
        # "One moment" isn't an answer. After one, the answer counts from when its own sound existed: it can't have been heard sooner.
        first_sound.append((sound if useful is spoken[0] else max(sound, useful["at"] * 1000)) + web["latency"] - final)
    back = [next(s["readyAt"] for s in sockets if s["openedAt"] > at * 1000) - at * 1000 for at in drops]
    known = lambda value: math.inf if value is None else value  # noqa: E731
    each = {way: {"speech_reported_to_silence": spread([known(c["stopped_ms"]) for c in talked_over]),
                  "speech_reported_to_page_told": spread([known(c["told_ms"]) for c in talked_over]),
                  "final_words_to_first_text": spread(first_text), "final_words_to_useful_sound": spread(first_sound)}
            for way, (talked_over, first_text, first_sound) in times_of.items()}
    j.EVIDENCE["timings_ms"] = each[True] | {"connection_lost_to_listening_again": spread(back), "of_which_the_machines_buffer": web["latency"]}
    j.EVIDENCE["as_before_ms"] = each[False]
    j.EVIDENCE["cuts"], j.EVIDENCE["heard"] = cuts, heard
    j.EVIDENCE["targets_ms"] = {"interruption_p95": LIMIT_MS, "useful_sound_p50": 500}
    j.EVIDENCE["limits"] = ["The recogniser is a stand-in that gives the words as soon as speech starts: a real one adds its own time to hear them.",
                            "The sound is measured where the page hands it to the machine: a loudspeaker, a room and a microphone are not in it.",
                            "The model and the speech are stand-ins. This is not the physical-device check, which stays NOT PASSED."]
    j.save()
    j.check("every_interruption_was_heard_and_stopped_the_reply", len(cuts) == 2 * times and all(c["stopped_ms"] is not None for c in cuts), cuts)
    j.check("nothing_of_a_cut_reply_is_heard_afterwards", not late, late)
    j.check("the_products_own_share_of_an_interruption_leaves_room_under_the_limit", j.EVIDENCE["timings_ms"]["speech_reported_to_silence"]["p95"] <= LIMIT_MS,
            j.EVIDENCE["timings_ms"]["speech_reported_to_silence"])
    j.check("it_came_back_every_time", len(back) == DROPS and not any(s["errors"] for s in sockets), [back, sockets])
    j.check("talking_over_it_changed_nothing", j.runs_of(case) == runs and not j.writes_of(case) and not j.receipts_of(case), j.runs_of(case))
