import gc

from app.core import memory_cleanup


def test_what_startup_made_is_set_aside_once_and_later_rubbish_is_still_collected(monkeypatch):
    import weakref

    class Ring:
        pass

    monkeypatch.setattr(memory_cleanup, "_done", False)
    before = gc.get_freeze_count()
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
