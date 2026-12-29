"""Somebody's page is open when they lose access. Its connection ends at once and says nothing more, whichever process heard of it.

The membership lookup is a stand-in; the memory, the epochs, the bus and the route are the product's.
"""
import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from app.auth import access_news, dependencies, org_context_cache
from app.core import org_state_cache
from app.routers import notifications as routes
from app.services import notification_live_bus as bus

NEWS = {"id": "n-1", "change": "new", "type": "run_completed"}


@pytest.fixture
def members(monkeypatch):
    who, asked = {"ana", "ben"}, []

    async def live(_settings, user_id, org_id, email, **_):
        asked.append((user_id, org_id, email))
        if who is None or "down" in who:
            raise dependencies._OrgContextUnavailable
        if user_id not in who:
            raise dependencies._OrgContextForbidden
        return org_id
    monkeypatch.setattr(dependencies, "_resolve_org_context_live", live)
    bus.reset_subscribers_for_tests()
    org_context_cache.clear_org_context_cache()
    yield SimpleNamespace(who=who, asked=asked)
    bus.reset_subscribers_for_tests()
    org_context_cache.clear_org_context_cache()


async def opened(user="ana", org="org"):
    answer = await routes.stream_notifications({"user_id": user}, org, None)
    page = answer.body_iterator
    return page, await asyncio.wait_for(anext(page), 2)


async def said(page):
    try:
        return await asyncio.wait_for(anext(page), 2)
    except StopAsyncIteration:
        return "ended"


@pytest.mark.parametrize("how", [
    lambda: org_state_cache.invalidate_org_and_users("org", ["ana"]),  # Through this process.
    lambda: access_news._forget("user", "ana"),  # Heard from another.
    lambda: access_news._forget("org-members", "org"),  # The workspace was deleted elsewhere.
    access_news._forget_everything,  # Back in touch, and whatever was said meanwhile is lost.
])
def test_it_ends_when_access_is_removed(members, how):
    async def go():
        page, hello = await opened()
        assert hello.startswith("event: connected")
        members.who.discard("ana")
        await asyncio.to_thread(how)
        assert await said(page) == "ended"
        assert not bus._subscribers
    asyncio.run(go())


def test_nothing_is_said_after_a_removal_even_if_it_was_waiting_first(members):
    async def go():
        page, _ = await opened()
        bus.publish("org", "ana", NEWS)
        members.who.discard("ana")
        org_state_cache.invalidate_org_and_users("org", ["ana"])
        assert await said(page) == "ended"
    asyncio.run(go())


def test_those_who_stay_go_on_and_hear_the_news(members):
    async def go():
        ana, ben, elsewhere = [(await opened(*who))[0] for who in (("ana",), ("ben",), ("ana", "other"))]
        members.who.discard("ana")
        members.who.add("ana")  # A change of role, say.
        org_state_cache.invalidate_org_and_users("org", ["ana"])
        for page, org, user in ((ana, "org", "ana"), (ben, "org", "ben"), (elsewhere, "other", "ana")):
            bus.publish(org, user, NEWS)
            assert json.loads((await said(page)).split("data: ")[1]) == NEWS
    asyncio.run(go())


def test_it_ends_if_nobody_can_say_whether_they_still_belong(members):
    async def go():
        page, _ = await opened()
        members.who.add("down")
        org_context_cache.forget_everybody_here()
        assert await said(page) == "ended"
        assert org_context_cache.get_cached_org_context("ana", "org") is None  # A failed lookup isn't remembered as a no.
    asyncio.run(go())


def test_out_of_touch_it_asks_the_database_while_nothing_happens(members, monkeypatch):
    async def go():
        real, touch = asyncio.wait_for, [True]
        monkeypatch.setattr(access_news, "may_use_what_is_remembered", lambda: touch[0])
        page, _ = await opened()

        async def soon(what, timeout):
            return await real(what, min(timeout, 0.05) if timeout == 25.0 else timeout)
        monkeypatch.setattr(routes, "asyncio", SimpleNamespace(wait_for=soon, TimeoutError=asyncio.TimeoutError))
        before = len(members.asked)
        assert (await said(page)).startswith(": keepalive") and len(members.asked) == before  # In touch: a removal would be heard.
        touch[0] = False
        assert (await said(page)).startswith(": keepalive") and len(members.asked) == before + 1
        members.who.discard("ana")  # Nobody can tell this process.
        assert await said(page) == "ended"
    asyncio.run(go())


def test_someone_removed_while_they_were_let_in_hears_nothing(members):
    async def go():
        members.who.discard("ana")
        answer = await routes.stream_notifications({"user_id": "ana"}, "org", None)
        assert await said(answer.body_iterator) == "ended"
    asyncio.run(go())


def test_asking_again_never_makes_a_workspace(members):
    asyncio.run(dependencies.still_belongs(None, "ana", "org"))
    assert members.asked == [("ana", "org", None)]  # A workspace is only made for someone who names none.


def test_when_everybody_must_be_asked_again_few_are_at_once_and_devices_share(members, monkeypatch):
    async def go():
        now, most, asked = 0, 0, []

        async def slow(_settings, user_id, org_id, _email, **_):
            nonlocal now, most
            now += 1
            most = max(most, now)
            asked.append(user_id)
            await asyncio.sleep(0.005)
            now -= 1
            return org_id
        members.who.update(f"p{n}" for n in range(20))
        pages = [(await opened(f"p{n % 20}"))[0] for n in range(60)]
        monkeypatch.setattr(dependencies, "_resolve_org_context_live", slow)
        org_context_cache.forget_everybody_here()
        waiting = [asyncio.ensure_future(said(page)) for page in pages]
        await asyncio.sleep(0.5)
        assert len(asked) == len(set(asked)) == 20 and most <= 2
        for n in range(20):
            bus.publish("org", f"p{n}", NEWS)
        assert all("n-1" in x for x in await asyncio.gather(*waiting))
    asyncio.run(go())


def test_a_lookup_from_before_a_removal_is_not_shared_after_it(members, monkeypatch):
    async def go():
        old = asyncio.Event()

        async def live(*_a, **_k):
            if not old.is_set():
                old.set()
                await asyncio.sleep(0.1)
                return "org"  # Read before the removal.
            raise dependencies._OrgContextForbidden
        monkeypatch.setattr(dependencies, "_resolve_org_context_live", live)
        first = asyncio.ensure_future(dependencies.still_belongs(None, "ana", "org"))
        await old.wait()
        org_state_cache.invalidate_org_and_users("org", ["ana"])
        assert not await dependencies.still_belongs(None, "ana", "org")
        await first
        assert not await dependencies.still_belongs(None, "ana", "org")  # Nor was the old answer kept.
    asyncio.run(go())


def test_it_ends_with_its_session(members):
    async def go():
        answer = await routes.stream_notifications({"user_id": "ana", "expires_at": time.time() + 0.3}, "org", None)
        page = answer.body_iterator
        assert (await said(page)).startswith("event: connected")
        assert [x for x in [await said(page), await said(page)] if not x.startswith(": keepalive")][-1] == "ended"
    asyncio.run(go())


@pytest.mark.parametrize("closes", [0, 1])
def test_one_device_closing_does_not_end_the_others_check(members, monkeypatch, closes):
    async def go():
        async def slow(_settings, _user, org_id, _email, **_):
            await asyncio.sleep(0.05)
            return org_id
        monkeypatch.setattr(dependencies, "_resolve_org_context_live", slow)
        both = [asyncio.ensure_future(dependencies.still_belongs(None, "ana", "org")) for _ in range(2)]
        await asyncio.sleep(0.01)
        both[closes].cancel()
        assert await both[1 - closes] is True
        assert not dependencies._asking
    asyncio.run(go())


def test_a_database_that_does_not_answer_ends_it(members, monkeypatch):
    async def go():
        async def stuck(*_a, **_k):
            await asyncio.sleep(60)
        monkeypatch.setattr(dependencies, "CHECK_WITHIN_S", 0.05)
        monkeypatch.setattr(dependencies, "_resolve_org_context_live", stuck)
        assert await asyncio.wait_for(dependencies.still_belongs(None, "ana", "org"), 2) is False
    asyncio.run(go())
