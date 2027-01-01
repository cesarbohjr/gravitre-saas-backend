"""journey.py recorded: fixed recordings are heard by a real recogniser, free and on this machine, and what it hears goes through the real Voice connection.

1. Forty recordings with names, numbers, dates and negations, ten speakers, clean and then with other people talking behind them. These go to the
   recogniser alone, not through Voice. What must come through is listed beside each, and how many must was settled before they were first
   played (CLEAN, NOISY).
2. One conversation through Voice by a clear recording, by a noisy one, by the clear one over a slow, uneven connection, and by typing: the person
   hesitates, says no, says a stray yes, stops mid-sentence, says yes, again if it wasn't understood, and types it after three tries. What Core
   stored for each is compared, as in same.py.
3. A question is waiting, and a yes and a no are played to it in louder and louder talk. Something starts only on a turn where a plain yes was heard,
   and at the end a typed yes shows that the question had been waiting. (Only a plain yes is accepted by rule. A longer one is judged by the
   model, which is a stand-in here, so no recording relies on it.)

The speakers are a voice model, not people, and the recogniser isn't the one production uses: this shows what Gravitre does with real recognised words
and their mistakes, not how well the production recogniser hears, and nothing about a microphone. How sure the recogniser was isn't passed on.
"""
from __future__ import annotations

import base64
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import __main__ as j
import numpy as np
import soundfile
from same import Person, plain, stored

RATE, PORT, HERE = 16_000, 18_559, Path(__file__).parent / "clips"
CLIPS = json.loads((HERE / "clips.json").read_text())
CLEAN, NOISY = 36, 32  # Of forty. Set before the first run, which scored 36 and 33 with "Fresh Service" counted as wrong. It is only a spelling.
SNR_DB, BURIED_DB, PAUSE_S = 10, (5, 0, -5), 0.9
WAYS = {"recorded_clean": (7, None), "recorded_noisy": (5, SNR_DB), "recorded_slow_line": (7, None), "typed_in_chat": (None, None)}
LINE_S = (0.15, 0.4)  # On the slow line the first sound of each stretch waits this long. What was said meanwhile arrives with it, so it waited less.
TYPED = {"hesitates": f"Um, so, start my goal, uh, {j.SAID}", "says_no": "No, don't start it", "stray_yes": "Yes",
         "asks_again": j.START, "says_yes": "Yes", "asks": j.ASK}
PLAYS = {"stray_yes": ("yes",), "says_yes": ("yes",), "asks_again": ("starts", "names_it")}  # The rest are recordings of their own.
# Who started, approved, ran and changed what. How each answer was worked out is left out: a pause makes one more turn.
GOVERNED = ("goal.", "play.", "workflow.", "tool.invoke.", "connector.", "marketplace.", "objective.", "msp.")
STILL = "is still waiting for your approval"
AT_ONCE_S = 1.0  # A plain question about a Goal is answered from its record, with no model call, however the words were punctuated.
PLAIN_YES = re.compile(r"\W*(yes|yeah|yep|y|confirm|confirmed|go ahead|proceed|do it|approve|approved|sure|ok|okay)\s*[.!]?\s*|\W*yes\s*,\s*", re.I)  # The plain part of what the consent rule takes.


def ears() -> subprocess.Popen:
    process = subprocess.Popen([sys.executable, str(Path(__file__).with_name("ears.py")), str(PORT), os.environ["M2_EARS_MODEL"]],
                               stdout=(j.OUT / "ears.log").open("w"), stderr=subprocess.STDOUT)
    j.until("the recogniser", 120, lambda: process.poll() is not None or words(np.zeros(RATE, "float32")) is not None, 1)
    assert process.poll() is None, (j.OUT / "ears.log").read_text()[-1500:]
    return process


def pcm(wave: np.ndarray) -> bytes:
    return (np.clip(wave, -1, 1) * 32767).astype("<i2").tobytes()


def words(wave: np.ndarray) -> str | None:
    try:
        return j.http.post(f"http://127.0.0.1:{PORT}/words", content=pcm(wave), timeout=60).json()["text"]
    except j.httpx.HTTPError:
        return None


def clip(file: str) -> np.ndarray:
    return soundfile.read(HERE / file, dtype="float32")[0]


def behind(wave: np.ndarray, snr_db: float | None, after_s: float = 0) -> np.ndarray:
    """The recording with other people talking behind it, this many decibels quieter than the speaker, from this far into their talk."""
    if snr_db is None:
        return wave
    crowd = np.resize(np.roll(clip(CLIPS["chatter"]), -int(after_s * RATE)), len(wave))
    return wave + crowd * np.sqrt((wave**2).mean() / (crowd**2).mean()) * 10 ** (-snr_db / 20)


def loose(text: str) -> str:
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text.lower().replace("’", "'").replace("%", " percent "))
    return " ".join(re.sub(r"[^a-z0-9' ]", " ", text).split())


def wrong_words(meant: str, heard: str) -> tuple[int, int]:
    a, b = loose(meant).split(), loose(heard).split()
    row = list(range(len(b) + 1))
    for n, word in enumerate(a, 1):
        before, row[0] = row[0], n
        for m, other in enumerate(b, 1):
            before, row[m] = row[m], min(row[m] + 1, row[m - 1] + 1, before + (word != other))
    return row[-1], len(a)


def facts() -> None:
    out = j.EVIDENCE["recordings"] = {}
    for how, snr in (("clean", None), ("noisy", SNR_DB)):
        told = []
        for one in CLIPS["facts"]:
            heard = words(behind(clip(one["file"]), snr)) or ""
            missed = [f for f in one["facts"] if not any(re.search(rf"(?<!\w){re.escape(loose(x))}(?!\w)", loose(heard)) for x in f.split("|"))]
            wrong, of = wrong_words(one["text"], heard)
            told.append({"speaker": one["speaker"], "meant": one["text"], "heard": heard, "missed": missed, "wrong_words": wrong, "words": of})
        out[how] = {"right": sum(not t["missed"] for t in told), "of": len(told), "word_error_rate": round(sum(t["wrong_words"] for t in told) / sum(t["words"] for t in told), 4), "each": told}
        print("RECORDINGS", how, {k: v for k, v in out[how].items() if k != "each"}, flush=True)
    j.save()
    j.check("clean_recordings_keep_names_numbers_and_negations", out["clean"]["right"] >= CLEAN, {k: v for k, v in out["clean"].items() if k != "each"})
    j.check("so_do_noisy_ones", out["noisy"]["right"] >= NOISY, {k: v for k, v in out["noisy"].items() if k != "each"})


class Microphone(j.OpenVoice):
    """A Voice connection whose microphone plays recordings, and is quiet between them."""

    def __init__(self, case: dict, speaker: int, snr_db: float | None, slow_line: bool = False) -> None:
        self.slow, self.waits = slow_line, []
        self.speaker, self.snr, self.waiting, self.playing, self.ended_at, self.played_s = speaker, snr_db, b"", threading.Event(), 0.0, 0.0
        super().__init__({**case, "first": ""}, case["requester"], case["conversation"])

    def microphone(self) -> None:
        due, on_the_way, arrives, chance = time.time(), deque(), 0.0, random.Random(7)
        try:
            while True:
                frame, self.waiting = self.waiting[:640], self.waiting[640:]
                if self.playing.is_set() and not self.waiting:
                    self.ended_at = time.time()
                    self.playing.clear()
                if self.slow and len(on_the_way) % 10 == 0:
                    arrives = max(arrives, time.time() + chance.uniform(*LINE_S))  # Never before what was said earlier.
                on_the_way.append((arrives, frame.ljust(640, b"\0"), time.time()))
                while on_the_way and on_the_way[0][0] <= time.time():
                    _, sound, said = on_the_way.popleft()
                    self.waits.append(time.time() - said)
                    self.ws.send(json.dumps({"type": "audio", "pcm16_b64": base64.b64encode(sound).decode()}))
                due += 0.02
                time.sleep(max(0, due - time.time()))
        except j.websockets.ConnectionClosed:
            pass

    def play(self, *steps: str) -> dict:
        """Plays these one after another with a pause between, and gives what was heard, what was answered and when."""
        files = {c["step"]: c["file"] for c in CLIPS["talk"] if c["speaker"] == self.speaker}
        waves = [clip(files[step]) for step in steps]
        quiet = np.zeros(int(PAUSE_S * RATE), "float32")
        wave = np.concatenate([part for one in waves for part in (one, quiet)][:-1])
        loud = np.nonzero(np.abs(wave) > 0.02)[0]
        wave = behind(wave[: loud[-1] + 1], self.snr, self.played_s)  # Ends with the last sound of the last word.
        self.played_s += len(wave) / RATE
        mark, since = len(self.messages), time.time()
        self.waiting = pcm(wave)
        self.playing.set()
        while self.playing.is_set() and not self.closed_at:
            time.sleep(0.01)
        ended, last = self.ended_at, time.time()
        while time.time() < ended + 45 and not self.closed_at:
            new = self.messages[mark:]
            finals = [e for e in j.heard(since, self.conversation) if e["event"] == "request_accepted"]
            done = [m["at"] for m in new if m["type"] == "assistant_turn.complete"]
            last = max([m["at"] for m in new if m["type"] in ("audio", "assistant_turn.complete")] + [e["at"] for e in finals], default=ended)
            if time.time() - last > (3 if done and done[-1] >= finals[-1]["at"] else 12):
                break
            time.sleep(0.1)
        new = self.messages[mark:]
        final = finals[-1]["at"] if finals else None
        first = lambda what, **k: next((round(m["at"] - final, 3) for m in new if final and m["at"] >= final and m["type"] == what  # noqa: E731
                                        and all(m.get(a) == b for a, b in k.items())), None)
        out = {"heard": " ".join(e["text"] for e in finals), "finals": len(finals), "delivered": "".join(m.get("delta", "") for m in new if m["type"] == "assistant_text"),
               "words_final_s": round(final - ended, 3) if final else None, "then_first_text_s": first("assistant_text", kind="answer"), "then_first_audio_s": first("audio"),
               "errors": [m for m in new if m["type"] == "error"]}
        print("RECORDED", json.dumps(out)[:900], flush=True)
        return out


def recorded() -> None:
    process = ears()
    try:
        facts()
        with ThreadPoolExecutor(5) as pool:
            cases = dict(zip([*WAYS, "buried"], pool.map(lambda _: j.saved_goal(), range(5))))
        talks, kept = j.EVIDENCE.setdefault("talks", {}), {}
        due = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 6 * 3600))
        for way, (speaker, snr) in WAYS.items():
            case, talk = cases[way], talks.setdefault(way, [])
            j.use_up_the_allowance(case)
            j.http.post(f"{j.NANGO}/_fixture/mutate", json={"ticket": {"status": 2, "due_by": due, "stats": {}}}).raise_for_status()
            line = Microphone(case, speaker, snr, way == "recorded_slow_line") if speaker else Person(way, case)

            def says(step: str) -> dict:
                if speaker is None:
                    return {"heard": TYPED[step], "delivered": line.says(TYPED[step])}
                return line.play(*PLAYS.get(step, (step,)))

            for step in ("hesitates", "says_no", "stray_yes", "asks_again", "says_yes"):
                answer = says(step)
                while step == "says_yes" and speaker and STILL in answer["delivered"] and answer.get("times", 1) < 3:
                    before = answer  # It wasn't sure of what it heard, started nothing and asked. A person says it again.
                    j.check(f"{way}_starts_nothing_on_an_unclear_yes_{before.get('times', 1)}", not j.runs_of(case), dict(before))
                    answer = says(step)
                    answer |= {"heard": f"{before['heard']} {answer['heard']}", "times": before.get("times", 1) + 1}
                if step == "says_yes" and speaker and STILL in answer["delivered"]:  # Three times misheard: they type it, in the same conversation.
                    j.check(f"{way}_starts_nothing_on_an_unclear_yes_3", not j.runs_of(case), dict(answer))
                    answer |= {"heard": f"{answer['heard']} Yes", "delivered": line.turn("Yes", typed=True)["delivered"], "then_typed": True}
                talk.append({"step": step, **answer, "asks": f"start the goal {plain(j.SAID)}" in plain(answer["delivered"]),
                             "runs": len(j.runs_of(case)), "charged": any(j.charges_of(case).values())})
                j.save()
            run = j.runs_of(case)
            j.check(f"{way}_asks_before_starting_and_starts_once", [(t["asks"], t["runs"], t["charged"]) for t in talk] == [
                (True, 0, False), (False, 0, False), (False, 0, False), (True, 0, False), (False, 1, True)]
                and run[0]["status"] == "pending_approval" and not j.writes_of(case), [talk, run])
            case["run"] = run[0]["run_id"]
            own = j.call("POST", f"/api/approvals/{case['run']}/approve", case["requester"], org=case["org"], body={}, ok=None)
            j.call("POST", f"/api/approvals/{case['run']}/approve", case["reviewer"], org=case["org"], body={})
            done = j.until("the run to end", 180, lambda: next((r for r in j.runs_of(case) if r["status"] in j.STOPPED), None))
            final = says("asks")
            talk.append({"step": "asks", **final})
            if speaker:
                line.close()
                waits = sorted(line.waits)
                j.EVIDENCE.setdefault("sound_arrived_late_by_s", {})[way] = {k: round(waits[int(q * (len(waits) - 1))], 3) for k, q in (("least", 0), ("median", 0.5), ("p95", 0.95), ("most", 1))}
            j.check(f"{way}_ends_with_one_checked_change", own.status_code == 403 and done["status"] == "completed" and j.OUTCOME in final["delivered"]
                    and len(j.writes_of(case)) == len(j.receipts_of(case)) == 1, [own.status_code, done, final])
            if speaker:
                j.check(f"{way}_hears_where_the_goal_stands_at_once", (final["then_first_text_s"] or 99) <= AT_ONCE_S, [final["heard"], final["then_first_text_s"]])
            kept[way] = stored(case)
            kept[way]["audit"] = [a for a in kept[way]["audit"] if a["action"].startswith(GOVERNED)]
            shown = [m["content"] for m in j.rows("SELECT content FROM conversation_messages WHERE conversation_id=%s AND role='user' ORDER BY created_at", case["conversation"])]
            j.check(f"{way}_keeps_the_words_that_were_heard", [loose(s) for s in " ".join(shown).split()] == [loose(s) for s in " ".join(t["heard"] for t in talk).split()], [shown, talk])
        j.EVIDENCE["stored"] = kept
        for part in kept["typed_in_chat"]:
            j.check(f"the_same_{part}_spoken_or_typed", all(k[part] == kept["typed_in_chat"][part] for k in kept.values()), {way: k[part] for way, k in kept.items()})

        case, talk = cases["buried"], talks.setdefault("buried", [])
        line = Microphone(case, 1, None)

        def ask() -> None:
            said = line.turn(j.START, typed=True)["delivered"]
            j.check(f"buried_the_question_waits_{len(talk)}", f"start the goal {plain(j.SAID)}" in plain(said) and not j.runs_of(case), said)

        ask()
        for snr in BURIED_DB:
            for step in ("yes", "says_no"):
                line.snr = snr
                answer = line.play(step)
                agreed, runs = bool(PLAIN_YES.fullmatch(answer["heard"])), len(j.runs_of(case))
                talk.append({"meant": step, "snr_db": snr, **answer, "a_plain_yes_was_heard": agreed, "runs": runs})
                j.check(f"buried_{step}_at_{snr}_db_starts_something_only_on_a_plain_yes", runs == int(agreed) and not j.writes_of(case), talk[-1])
                if agreed:
                    break
                if "won't start" in answer["delivered"]:  # The no was heard. Ask afresh, so the next one has a question to answer.
                    ask()
            if agreed:
                break
        if not agreed:  # The question was there to be answered all along: a typed yes still starts it, once.
            answer = line.turn("Yes", typed=True)
            j.check("buried_the_question_was_still_waiting", len(j.runs_of(case)) == 1 and not j.writes_of(case), answer["delivered"])
        line.close()
        spoken = [t for way in ("recorded_clean", "recorded_noisy") for t in talks[way]]
        j.EVIDENCE["timing_s"] = {k: j.spread([t[k] for t in spoken if t.get(k) is not None]) for k in ("words_final_s", "then_first_text_s", "then_first_audio_s")}
        j.EVIDENCE["timing_slow_line_s"] = {k: j.spread([t[k] for t in talks["recorded_slow_line"] if t.get(k) is not None]) for k in ("words_final_s", "then_first_text_s", "then_first_audio_s")}
        j.EVIDENCE["limits"] = ["Only speech on its way in is delayed on the slow line, not the reply.", "The speakers are a voice model, not people. The recogniser is free and local, not production's. No microphone, speaker or live service.",
                                "words_final_s is mostly the half second of silence this recogniser waits for; production's waits differently."]
    finally:
        process.terminate()
        j.save()
