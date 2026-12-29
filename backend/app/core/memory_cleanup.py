"""Keeps Python's own memory cleanup from stopping the server.

A full cleanup looks at every object the process holds, and nothing else runs meanwhile. After startup that is about half
a million objects that live as long as the process: 175 ms on an idle machine and over 400 ms on a busy one. Setting them
aside leaves only what requests make to look through.

That still stops the server for 30 to 50 ms, about every seven seconds of a busy minute, to free some 3,500 small objects
(measured 2026-12-29). A fifth as often keeps a few megabytes longer. The quick cleanups in between are unchanged.
"""
from __future__ import annotations

import gc

FULL_CLEANUPS_EVERY = 50  # rounds of the cleanup before it; Python's own is 10

_done = False


def set_startup_objects_aside() -> None:
    """Once per process, when startup is over and before requests are served."""
    global _done
    if _done:
        return
    _done = True
    gc.collect()  # So nothing that is already rubbish is kept for good.
    gc.freeze()
    gc.set_threshold(*gc.get_threshold()[:2], FULL_CLEANUPS_EVERY)
