"""Starting a run and deciding an approval wait on the database without holding up every other request, and still
take turns: starts per workspace, decisions per run."""
import asyncio
import contextvars
import inspect
import multiprocessing
import os
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import anyio
import pytest

from app.core.off_loop import PerKey, off_loop, on_request_loop, to_the_end, turn
from app.routers import workflows as wf

USER = {"user_id": "user-1"}
SETTINGS = SimpleNamespace(disable_execute=False)
NOTE = SimpleNamespace(comment=None)


class Reached(Exception):
    pass


class Slow:
    """Stands in for a handler's first database call: slow, then stops it. Records who overlapped whom."""

    def __init__(self, seconds: float) -> None:
        self.seconds, self.now, self.most, self.calls, self.lock = seconds, 0, 0, 0, threading.Lock()
        self.order = []

    def __call__(self, *_a, **_k):
        with self.lock:
            self.now, self.calls = self.now + 1, self.calls + 1
            self.most = max(self.most, self.now)
            self.order.append("began")
        time.sleep(self.seconds)
        with self.lock:
            self.now -= 1
            self.order.append("ended")
        raise Reached


def start(org="org-1"):
    return wf.execute_workflow(wf.ExecuteRequest(workflow_id=uuid4(), parameters={}), USER, org, "production", SETTINGS)


def decide(handler, run=None, org="org-1"):
    return handler(run or uuid4(), NOTE, USER, org, "production", SETTINGS)


HANDLERS = {"start": lambda: start(), **{f.__name__: (lambda f=f: decide(f)) for f in (
    wf.approve_run, wf.reject_run, wf.approve_run_alias, wf.reject_run_alias)}}


@pytest.fixture
def slow(monkeypatch):
    made = Slow(0.3)
    monkeypatch.setattr(wf, "get_supabase_client", lambda _s: object())
    monkeypatch.setattr(wf, "get_plan_for_org", made)
    return made


@pytest.mark.parametrize("name", HANDLERS)
def test_other_requests_keep_moving_while_it_waits_on_the_database(slow, name):
    async def go():
        gaps, last = [], time.perf_counter()
        job = asyncio.ensure_future(HANDLERS[name]())
        while not job.done():
            await asyncio.sleep(0.01)
            gaps.append(time.perf_counter() - last)
            last = time.perf_counter()
        with pytest.raises(Reached):
            await job
        return max(gaps)

    assert asyncio.run(go()) < 0.2 and slow.calls == 1


def together(*jobs):
    async def go():
        return await asyncio.gather(*jobs, return_exceptions=True)
    assert all(isinstance(end, Reached) for end in asyncio.run(go()))


def test_an_approval_and_a_rejection_of_one_run_never_overlap(slow):
    run = uuid4()
    together(decide(wf.approve_run, run), decide(wf.reject_run, run), decide(wf.approve_run, run))
    assert (slow.calls, slow.most) == (3, 1)


def test_decisions_on_different_runs_do_overlap(slow):
    together(decide(wf.approve_run), decide(wf.reject_run))
    assert slow.most == 2


def test_one_workspace_starts_runs_in_turn_and_holds_up_no_other(slow):
    together(start(), start(), start())
    assert (slow.calls, slow.most) == (3, 1)
    together(start(), start("org-2"))
    assert slow.most == 2


def test_a_run_being_started_is_set_up_before_anyone_can_decide_it(slow):
    together(start(), decide(wf.reject_run), decide(wf.approve_run))
    assert slow.order[0] == "began" and slow.order[1] == "ended"  # The start finished before either decision began.


def test_a_closed_connection_neither_strands_the_work_nor_gives_up_its_turn():
    """Cancelled the way Starlette does it for a closed stream: again and again until the caller lets go."""
    seen = []

    def work(name):
        seen.append(f"{name} began")
        time.sleep(0.3)
        seen.append(f"{name} ended")

    @to_the_end
    async def handler(name):
        async with turn("k"):
            await off_loop(work, name)
            seen.append(f"{name} linked")

    async def go():
        used, began = time.process_time(), time.perf_counter()
        with anyio.move_on_after(0.05):
            await handler("first")
        assert time.perf_counter() - began < 0.2 and time.process_time() - used < 0.1  # Let go at once, no spinning.
        assert seen == ["first began"]
        await handler("second")
    asyncio.run(go())
    assert seen == [f"{name} {what}" for name in ("first", "second") for what in ("began", "ended", "linked")]


def test_starting_and_deciding_a_run_are_kept_to_the_end():
    from app.routers import goal_play_selection, goals, plays

    kept = to_the_end(start).__code__
    for handler in (wf._execute_workflow, wf.approve_run, wf.reject_run, plays._run_play, goals._execute_objective,
                    goal_play_selection.execute_one_objective_play):
        assert handler.__code__ is kept


def test_runs_started_on_different_threads_never_miss_the_extra_cost_charge(monkeypatch):
    """The last run in the allowance and the first beyond it, charged at once: one from a request, one from chat."""
    from app.billing import service

    used, extra = [], []

    def total(*_a, **_k):
        seen = 99 + len(used)
        time.sleep(0.05)
        return seen
    monkeypatch.setattr(service, "get_settings", lambda: SimpleNamespace(
        usage_atomic_enabled=False, assistant_billing_recovery_enabled=False))
    monkeypatch.setattr(service, "_sum_usage", total)
    monkeypatch.setattr(service, "record_usage", lambda *_a, **_k: used.append(1) or True)
    monkeypatch.setattr(service, "record_overage", lambda _c, _o, _e, _m, quantity, *_a, **_k: extra.append(quantity))

    def charge(run):
        wf._record_workflow_run_usage(object(), "org-1", "production", {"workflow_runs_included": 100}, run)

    async def go():
        from_request = asyncio.ensure_future(off_loop(charge, "run-1"))
        await asyncio.sleep(0.01)
        charge("run-2")
        await from_request
    asyncio.run(go())
    assert (len(used), extra) == (2, [1])


def test_a_run_opened_from_any_thread_is_set_up_before_it_can_be_decided(monkeypatch, slow):
    seen = []

    def set_up(**_k):
        seen.append("began")
        time.sleep(0.2)
        seen.append("ended")
    monkeypatch.setattr(wf, "_set_up_pending_approval_run", set_up)
    fields = [name for name in inspect.signature(wf._open_pending_approval_run).parameters]
    opener = threading.Thread(target=lambda: wf._open_pending_approval_run(**{**dict.fromkeys(fields), "org_id": "org-1"}))
    opener.start()
    time.sleep(0.05)
    monkeypatch.setattr(wf, "get_plan_for_org", lambda *_a, **_k: seen.append("decided") or slow())
    together(decide(wf.approve_run))
    opener.join()
    assert seen == ["began", "ended", "decided"]


def test_shutdown_waits_for_work_whose_caller_has_gone():
    from app.core.off_loop import finish_kept_work

    seen = []

    @to_the_end
    async def handler():
        await off_loop(time.sleep, 0.1)
        seen.append("linked")

    async def go():
        with anyio.move_on_after(0.02):
            await handler()
        assert seen == []
        await finish_kept_work()
        assert seen == ["linked"]
    asyncio.run(go())


def test_a_forked_process_can_still_start_work():
    locks = PerKey()
    asyncio.run(off_loop(time.sleep, 0))  # The parent has an idle thread, which the child won't have.

    def child():
        with locks("k"):
            asyncio.run(off_loop(time.sleep, 0))
        os._exit(7)
    with locks("k"):
        forked = multiprocessing.get_context("fork").Process(target=child)
        forked.start()
        forked.join(10)
    if forked.is_alive():
        forked.kill()
        forked.join()
    assert forked.exitcode == 7


def test_a_notification_from_a_worker_thread_wakes_its_reader():
    from app.services import notification_live_bus as bus

    async def go():
        queue = bus.subscribe("org-1", "user-1", maxsize=1)
        reader = asyncio.ensure_future(queue.get())
        await asyncio.sleep(0)
        threading.Timer(0.05, bus.publish, ("org-1", "user-1", {"n": 1})).start()
        # Nothing else is due on this loop before the timeout, so only a proper wake-up is seen early.
        began = time.perf_counter()
        assert await asyncio.wait_for(reader, 2) == {"n": 1} and time.perf_counter() - began < 1
        for n in (2, 3):
            await asyncio.to_thread(bus.publish, "org-1", "user-1", {"n": n})
        await asyncio.sleep(0.01)
        assert queue.get_nowait() == {"n": 3}  # A full queue drops its oldest.
    try:
        asyncio.run(go())
    finally:
        bus.reset_subscribers_for_tests()


def test_work_sees_the_callers_context_and_can_await_on_the_callers_loop():
    who = contextvars.ContextVar("who", default="nobody")

    async def home():
        return threading.get_ident(), who.get()

    def work():
        return threading.get_ident(), who.get(), on_request_loop(home())

    async def go():
        who.set("me")
        thread, seen, (loop_thread, seen_there) = await off_loop(work)
        assert seen == seen_there == "me" and loop_thread == threading.get_ident() != thread
    asyncio.run(go())
    with pytest.raises(RuntimeError):
        on_request_loop(home())
