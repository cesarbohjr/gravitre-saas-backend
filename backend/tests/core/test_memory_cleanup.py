import gc

from app.core import memory_cleanup


def test_what_startup_made_is_set_aside_once_and_later_rubbish_is_still_collected(monkeypatch):
    import weakref

    class Ring:
        pass

    monkeypatch.setattr(memory_cleanup, "_done", False)
    before, rounds = gc.get_freeze_count(), gc.get_threshold()
    try:
        memory_cleanup.set_startup_objects_aside()
        aside = gc.get_freeze_count()
        assert aside > before + 1000
        ring = Ring()
        ring.itself, gone = ring, weakref.ref(ring)
        memory_cleanup.set_startup_objects_aside()
        assert gc.get_freeze_count() <= aside
        del ring
        gc.collect()
        assert gone() is None
    finally:
        gc.unfreeze()
        gc.set_threshold(*rounds)


def test_full_cleanups_come_less_often_and_still_come(monkeypatch):
    """Each one stops the whole server, so they are less frequent. They must still happen by themselves, or memory would only grow."""
    rounds, full = gc.get_threshold(), []

    def note(phase, info):
        if phase == "stop" and info["generation"] == 2:
            full.append(info["collected"])

    monkeypatch.setattr(memory_cleanup, "_done", False)
    try:
        memory_cleanup.set_startup_objects_aside()
        assert gc.get_threshold() == (*rounds[:2], 25) and rounds[2] < 25
        gc.callbacks.append(note)
        kept = []
        for _ in range(800_000):  # What requests make: some kept for a while, some that only a cleanup can free.
            ring: list = []
            ring.append(ring)
            kept.append([ring])
        assert full
    finally:
        if note in gc.callbacks:
            gc.callbacks.remove(note)
        gc.unfreeze()
        gc.set_threshold(*rounds)
