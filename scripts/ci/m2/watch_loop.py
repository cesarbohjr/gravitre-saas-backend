"""Says which code held the API's event loop, so everybody's requests waited. For trials only: it isn't on in a scored run.

A heartbeat runs on the loop every 10 ms. When it is late, a thread looks at what the loop's own thread is doing. One line
is written each time the loop was held for 30 ms or more: how long, and the app's own code most often seen meanwhile.
"""
from __future__ import annotations

import asyncio
import gc
import json
import sys
import threading
import time
from collections import Counter

BEAT, HELD = 0.01, 0.03


def app_frames(frame) -> str:
    """The app's code that asked for it; its core parts, which every call goes through, only if nothing else is there."""
    seen, core = [], []
    while frame is not None:
        name = frame.f_code.co_filename
        if "/backend/app/" in name:
            (core if "/app/core/" in name else seen).append(f"{name.split('/backend/app/')[1]}:{frame.f_lineno} {frame.f_code.co_name}")
        frame = frame.f_back
    return " < ".join((seen or core)[:4])


def install(server_class):
    class Watched(server_class):
        async def startup(self, sockets=None) -> None:
            await super().startup(sockets=sockets)
            state = {"beat": time.monotonic(), "cleanup_began": 0.0, "cleanup": (0.0, 0.0)}
            time_cleanups(state)

            async def beat() -> None:
                while True:
                    state["beat"] = time.monotonic()
                    await asyncio.sleep(BEAT)
            self.heart = asyncio.create_task(beat())
            threading.Thread(target=watch, args=(state, threading.get_ident()), daemon=True).start()

    return Watched


def time_cleanups(state: dict) -> None:
    """Python's full memory cleanup stops every thread, this file's too, so it has to be timed by itself."""
    def note(phase: str, info: dict) -> None:
        if info["generation"] == 2:
            if phase == "start":
                state["cleanup_began"] = time.monotonic()
            else:
                state["cleanup"] = (time.monotonic(), time.monotonic() - state["cleanup_began"])
    gc.callbacks.append(note)


def watch(state: dict, loop_thread: int) -> None:
    held, seen, since = 0.0, Counter(), 0.0
    while True:
        time.sleep(BEAT)
        beat = state["beat"]
        late = time.monotonic() - beat - BEAT
        if late > BEAT and (not seen or beat == since):
            since, held = beat, late
            frames = sys._current_frames()
            mine = app_frames(frames.get(loop_thread))
            if mine:
                seen[mine] += 1
            else:  # The loop has none of the app's code running, so another thread has the interpreter, or the machine is busy.
                others = [found for who, frame in frames.items() if who != loop_thread and (found := app_frames(frame))]
                seen["not the loop; also running: " + " | ".join(sorted(others)[:3])] += 1
        elif seen and beat != since:
            if held >= HELD:
                ended, took = state["cleanup"]
                where = "Python's full memory cleanup" if ended >= since and took >= held / 2 else seen.most_common(1)[0][0]
                print("LOOP_HELD " + json.dumps({"at": round(time.time(), 2), "ms": round(held * 1000), "where": where}), flush=True)
            held, seen = 0.0, Counter()
