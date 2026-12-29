"""Chat's record of a turn must not hold the event loop, must be saved before the reply, and must survive a cancelled turn."""
import ast
import asyncio
import inspect
import threading
import time

import pytest

from app.services import unified_turn_reasoning_service as turns


def test_a_slow_database_does_not_hold_other_requests(monkeypatch):
    saved = []
    monkeypatch.setattr(turns, "emit_unified_turn_shadow_audit", lambda **turn: (time.sleep(0.3), saved.append(turn)))

    async def main():
        waits, done = [], asyncio.Event()

        async def another_request():
            while not done.is_set():
                began = time.perf_counter()
                await asyncio.sleep(0.005)
                waits.append(time.perf_counter() - began)

        other = asyncio.create_task(another_request())
        await turns._record_turn(org_id="o", result="r")
        assert saved == [{"org_id": "o", "result": "r"}]  # Saved before the turn goes on.
        done.set()
        await other
        return waits

    waits = asyncio.run(main())
    assert len(waits) > 10 and max(waits) < 0.2


def test_a_cancelled_turn_keeps_its_record(monkeypatch):
    saved = []
    monkeypatch.setattr(turns, "emit_unified_turn_shadow_audit", lambda **turn: (time.sleep(0.2), saved.append(turn)))

    async def main():
        turn = asyncio.create_task(turns._record_turn(org_id="o"))
        await asyncio.sleep(0.05)
        turn.cancel()
        with pytest.raises(asyncio.CancelledError):
            await turn
        await asyncio.sleep(0.4)

    asyncio.run(main())
    assert saved == [{"org_id": "o"}]


def test_no_turn_writes_its_record_on_the_loop():
    tree = ast.parse(inspect.getsource(turns))
    awaited = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Await)}
    calls = [(getattr(n.func, "id", ""), id(n) in awaited) for n in ast.walk(tree) if isinstance(n, ast.Call)]
    assert not [name for name, _ in calls if name == "emit_unified_turn_shadow_audit"]
    assert sum(name == "_record_turn" for name, _ in calls) > 25
    assert all(waited for name, waited in calls if name in {"_record_turn", "record", "_connect_first_payload"})


def test_the_skill_lookup_of_a_turn_is_off_the_loop(monkeypatch):
    """Read by every Chat turn (found by the load trace, 2026-12-29)."""
    from app.capabilities import runtime
    from app.services.context_compiler import compile_unified_reasoning_context

    asked_by = []
    monkeypatch.setattr(runtime, "build_portable_skill_context",
                        lambda *a, **k: (asked_by.append(threading.current_thread()), ("SKILL TEXT", {"selectedPackageIds": []}))[1])
    given = {"org_id": "00000000-0000-0000-0000-000000000001", "user_id": "u", "message": "How do I reset a password?", "client": object()}
    wanted = inspect.signature(compile_unified_reasoning_context).parameters
    given |= {name: None for name, p in wanted.items() if p.default is p.empty and name not in given}
    asyncio.run(compile_unified_reasoning_context(**{k: v for k, v in given.items() if k in wanted}))
    assert asked_by and threading.main_thread() not in asked_by
    for module in ("app.services.unified_turn_reasoning_service", "app.services.context_compiler"):
        assert "= build_portable_skill_context(" not in inspect.getsource(__import__(module, fromlist=["x"]))
