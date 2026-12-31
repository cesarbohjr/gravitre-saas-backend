"""A typed chat's work gives way to a page someone waits for: for a moment, within bounds, holding nothing, and nobody else's does."""
from __future__ import annotations

import asyncio
import contextvars
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from app.core import page_first
from app.core.io_pool import get_io_pool, run_io
from app.core.page_first import MOST_S, TURN_S, PagesFirstMiddleware, PagesFirstPool, gave_way_ms, this_is_a_typed_chat

LAG = 0.04  # A slow machine may wake a thread this late.


@pytest.fixture(autouse=True)
def nothing_left_open():
    assert page_first._pages.open == 0
    yield
    assert page_first._pages.open == 0 and not page_first._pages.held


@pytest.fixture
def page():
    page_first._pages.opened()
    done = []

    def answered():
        done.append(1)
        page_first._pages.answered()
    yield answered
    if not done:
        page_first._pages.answered()


def running(work, threads: int = 8, chat: bool = True):
    """``work`` on a loop whose own pool has ``threads`` threads, as part of a typed chat or not."""
    async def turn():
        asyncio.get_running_loop().set_default_executor(PagesFirstPool(threads))
        if chat:
            this_is_a_typed_chat()
        return await work()
    return asyncio.run(turn())


async def took(work) -> float:
    began = time.monotonic()
    await work
    return time.monotonic() - began


def test_without_a_page_or_outside_a_chat_nothing_waits(page):
    assert running(lambda: took(run_io(int)), chat=False) < LAG
    page()
    assert running(lambda: took(run_io(int))) < LAG


@pytest.mark.parametrize("hand_over", [run_io, asyncio.to_thread])
def test_a_chat_goes_on_as_soon_as_the_page_is_answered(page, hand_over):
    threading.Timer(0.02, page).start()
    assert 0.015 < running(lambda: took(hand_over(int))) < MOST_S


def test_it_waits_for_every_open_page(page):
    page_first._pages.opened()
    threading.Timer(0.005, page).start()
    threading.Timer(0.03, page_first._pages.answered).start()
    assert running(lambda: took(run_io(int))) >= 0.025


def test_one_piece_and_one_turn_give_only_so_much(page):
    async def turn():
        first = await took(run_io(int))
        for _ in range(20):
            await run_io(int)
        return first, gave_way_ms()
    first, whole = running(turn)
    assert MOST_S - 0.002 <= first < MOST_S + LAG
    assert TURN_S * 1000 - 10 <= whole < (TURN_S + 3 * LAG) * 1000
    assert MOST_S == 0.05 and TURN_S == 0.15


def test_pieces_side_by_side_cost_the_turn_that_time_once(page):
    started = []

    async def turn():
        await asyncio.gather(*(run_io(started.append, n) for n in range(12)))
        return gave_way_ms()
    assert MOST_S * 1000 - 5 <= running(turn) < (MOST_S + LAG) * 1000
    assert sorted(started) == list(range(12))


@pytest.mark.parametrize("closes", [True, False])
def test_what_was_held_starts_in_the_order_it_was_handed_over(page, closes):
    started = []

    async def turn():
        pieces = []
        for n in range(30):
            pieces.append(asyncio.ensure_future(asyncio.to_thread(started.append, n)))
            await asyncio.sleep(0.0005)
        if closes:
            page()
        await asyncio.gather(*pieces)
    running(turn, threads=1)
    assert started == list(range(30))


def test_a_turn_that_has_given_enough_does_not_overtake_itself(page):
    """The loop was busy past the turn's limit, so what is held back is due but its timers haven't run yet."""
    started = []

    async def turn():
        pieces = [asyncio.ensure_future(asyncio.to_thread(started.append, n)) for n in range(3)]
        await asyncio.sleep(0)
        time.sleep(TURN_S + 0.01)
        await asyncio.gather(*pieces, asyncio.to_thread(started.append, 3))
    running(turn, threads=1)
    assert started == [0, 1, 2, 3]


def test_the_last_moments_of_a_turn_keep_the_order_too(page):
    started = []

    async def turn():
        for _ in range(2):
            await run_io(int)
        await asyncio.sleep(0)
        await asyncio.gather(*(asyncio.to_thread(started.append, n) for n in range(40)))
    running(turn, threads=1)
    assert started == list(range(40))


def test_work_on_a_second_loop_is_not_held_back(page):
    """The first loop may be waiting for it, and no page can be answered until it goes on."""
    async def second():
        return await took(run_io(int))

    async def turn():
        with ThreadPoolExecutor(1) as other:
            context = contextvars.copy_context()
            return other.submit(context.run, asyncio.run, second()).result(5)
    assert running(turn) < MOST_S / 2


def test_a_chat_that_waits_keeps_no_thread_a_page_may_need(page):
    """Every thread of a small pool would be a waiting chat's if it waited inside one. The page's own work must start at once."""
    async def beside():
        this_is_a_typed_chat()
        chat = [asyncio.ensure_future(asyncio.to_thread(time.sleep, 0.001)) for _ in range(24)]
        chat += [asyncio.ensure_future(run_io(time.sleep, 0.001)) for _ in range(64)]
        await asyncio.sleep(0)
        nobody = asyncio.get_running_loop().run_in_executor
        page_first._turn.set(None)  # The page is another request.
        waited = await took(nobody(None, int)), await took(nobody(get_io_pool(), int))
        held = len(page_first._pages.held)
        await asyncio.gather(*chat)
        return waited, held
    waited, held = running(beside, threads=2, chat=False)
    assert held == 88 and max(waited) < MOST_S / 2


def test_what_the_work_gives_or_raises_arrives_as_from_any_pool(page):
    def broken():
        raise LookupError("no")

    async def turn():
        with pytest.raises(LookupError):
            await run_io(broken)
        return await asyncio.to_thread(lambda: (page_first._turn.get() is not None, 7))
    assert running(turn) == (True, 7)


def test_a_cancelled_piece_never_starts(page):
    ran = []

    async def turn():
        task = asyncio.ensure_future(run_io(ran.append, 1))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(MOST_S + LAG)
    running(turn)
    assert ran == []


def test_a_pool_that_closes_meanwhile_says_so_instead_of_hanging(page):
    async def turn():
        pool = PagesFirstPool(1)
        waiting = asyncio.get_running_loop().run_in_executor(pool, int)
        pool.shutdown()
        with pytest.raises(RuntimeError):
            await asyncio.wait_for(waiting, 1)
    running(turn)


def test_what_counts_as_a_page_and_until_when():
    app, seen = FastAPI(), []

    @app.get("/api/page")
    def read():
        seen.append(page_first._pages.open)
        return {}

    @app.get("/api/broken")
    def broken():
        seen.append(page_first._pages.open)
        raise RuntimeError("no")

    @app.get("/api/stream")
    async def stream():
        async def parts():
            seen.append(page_first._pages.open)
            yield b"x"
        return StreamingResponse(parts())

    @app.get("/health")
    @app.post("/api/page")
    def other():
        seen.append(page_first._pages.open)
        return {}
    app.add_middleware(PagesFirstMiddleware)
    web = TestClient(app, raise_server_exceptions=False)
    assert web.get("/api/page").status_code == 200 and web.get("/api/broken").status_code == 500
    assert seen == [1, 1]
    web.get("/api/stream"), web.get("/health"), web.post("/api/page")
    assert seen[2:] == [0, 0, 0]


def test_a_page_whose_reader_left_no_longer_counts():
    async def gone(scope, receive, send):
        raise asyncio.CancelledError

    async def visit():
        with pytest.raises(asyncio.CancelledError):
            await PagesFirstMiddleware(gone)({"type": "http", "method": "GET", "path": "/api/page"}, None, None)
    asyncio.run(visit())
    assert page_first._pages.open == 0


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs fork")
def test_a_forked_process_starts_with_no_pages(page):
    child = os.fork()
    if child == 0:
        os._exit(0 if page_first._pages.open == 0 and page_first._pages.lock.acquire(timeout=1) else 1)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 0


@pytest.mark.parametrize("spoken, gives_way", [(False, True), (True, False)])
def test_a_typed_chat_takes_part_and_a_spoken_one_does_not(spoken, gives_way):
    from types import SimpleNamespace

    from app.routers import assistant

    class Messages(list):
        def __reversed__(self):  # The handler's next step after deciding.
            raise LookupError(page_first._turn.get() is not None)
    body = SimpleNamespace(org_id=None, messages=Messages([1]), spoken_mode=spoken)
    with pytest.raises(LookupError) as reached:
        asyncio.run(assistant.assistant_chat(body=body, request=None, current_user={"user_id": "u"}, org_id="o",
                                             environment_name="production", settings=SimpleNamespace(disable_ai=False)))
    assert reached.value.args[0] is gives_way


def test_the_application_counts_pages_from_their_arrival():
    from app.main import app

    assert app.user_middleware[0].cls is PagesFirstMiddleware


def test_the_application_replaces_only_the_kind_of_its_default_pool():
    import inspect

    from app import main

    assert "set_default_executor(PagesFirstPool(min(32, (os.cpu_count() or 1) + 4)" in inspect.getsource(main.lifespan)
    assert type(get_io_pool()) is PagesFirstPool
