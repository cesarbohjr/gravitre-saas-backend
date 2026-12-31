"""Makes clips/: the fixed recordings `run.sh recorded` plays. Kept so they can be made again; CI only plays them.

The speakers are a free voice model's (kokoro-en-v0_19, Apache-2.0), run on this machine. They are not people. Usage: make_clips.py MODEL_DIR
"""
import json
import sys
from pathlib import Path

import numpy as np
import sherpa_onnx
import soundfile

HERE, MODEL, RATE = Path(__file__).parent / "clips", sys.argv[1].rstrip("/"), 16_000
GOAL = "reduce SLA breaches by 20% this quarter"
TALK = {"hesitates": f"Um, so, start my goal, uh, {GOAL}.", "says_no": "No, don't start it.", "yes": "Yes.",
        "starts": "Start my goal.", "names_it": f"{GOAL[0].upper()}{GOAL[1:]}.", "asks": f"How is my goal, {GOAL}, doing?"}
# What must come through, however it is written. Any one of the spellings in a group will do.
FACTS = [
    ("Ask Marcus Whitfield to approve the refund for Dana Lopez.", ["marcus", "whitfield", "approve", "dana", "lopez"]),
    ("What happened to ticket 58213?", ["58213"]),
    ("Open invoice INV 2047.", ["2047"]),
    ("I don't want you to send anything yet.", ["don't|do not", "send", "yet"]),
    ("Stop, do not approve that.", ["stop", "don't|do not", "approve"]),
    ("Raise it by 15 percent, no, sorry, 12 percent.", ["15", "no", "12"]),
    ("Show me the goals that are, um, waiting for approval.", ["goals", "waiting", "approval"]),
    ("How many renewals are due before March 31?", ["renewals", "before", "march", "31"]),
    ("Is the 4,800 dollar refund finished?", ["4800", "refund", "finished"]),
    ("Did the change reach Freshservice or HubSpot?", ["change", "freshservice|fresh service", "hubspot"]),
]
CHATTER = ["The quarterly review is on Thursday, and the new office needs three more desks before the team moves in.",
           "I told them the shipment would arrive by noon, but nobody has seen the driver since this morning.",
           "Can you send me the slides again, the ones from last week's planning meeting with the vendors?"]

kokoro = sherpa_onnx.OfflineTtsKokoroModelConfig(model=f"{MODEL}/model.onnx", voices=f"{MODEL}/voices.bin", tokens=f"{MODEL}/tokens.txt",
                                                 data_dir=f"{MODEL}/espeak-ng-data")
voice = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(kokoro=kokoro, num_threads=3)))


def say(text: str, speaker: int) -> np.ndarray:
    made = voice.generate(text, sid=speaker, speed=1.0)
    wave = np.array(made.samples, dtype="float32")
    return np.interp(np.arange(0, len(wave) / made.sample_rate, 1 / RATE), np.arange(len(wave)) / made.sample_rate, wave).astype("float32")


def keep(name: str, wave: np.ndarray) -> str:
    soundfile.write(HERE / f"{name}.ogg", wave, RATE, format="OGG", subtype="OPUS")
    return f"{name}.ogg"


listed = {"talk": [], "facts": [], "chatter": "chatter.ogg"}
for speaker in (1, 5, 7):
    listed["talk"] += [{"step": step, "speaker": speaker, "text": text, "file": keep(f"talk-{speaker}-{step}", say(text, speaker))} for step, text in TALK.items()]
for n, (text, facts) in enumerate(FACTS):  # Four of the ten speakers each, in turn, so every speaker is heard four times.
    for speaker in ((n + step) % 10 + 1 for step in (0, 3, 5, 8)):
        listed["facts"].append({"speaker": speaker, "text": text, "facts": facts, "file": keep(f"fact-{n}-{speaker}", say(text, speaker))})
others = [say(text, speaker) for speaker, text in zip((2, 8, 9), CHATTER)]
length = min(map(len, others))
crowd = sum(o[:length] / np.sqrt((o**2).mean()) for o in others)
keep("chatter", 0.1 * crowd / np.sqrt((crowd**2).mean()))
(HERE / "clips.json").write_text(json.dumps(listed, indent=1) + "\n")
