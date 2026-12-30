"""A permission check asks the database on a worker thread: on the event loop it would hold up everybody's pages and voice.

It still asks every time, and refuses the same people.
"""
from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.auth import dependencies as d

USER = {"user_id": "u1"}


class Rows:
    def __init__(self, asked: list, role: str | None) -> None:
        self.asked, self.role = asked, role

    def table(self, name: str) -> Rows:
        self.name = name
        return self

    def select(self, *_a) -> Rows:
        return self

    eq = limit = select

    def execute(self):
        self.asked.append((self.name, threading.current_thread()))
        rows = [{"role": self.role}] if self.name == "organization_members" and self.role else []
        return SimpleNamespace(data=rows)


@pytest.fixture
def ask(monkeypatch):
    def run(check, role: str | None, *, platform: bool = False, allowed: bool = False):
        asked: list = []

        def admin(_client, _user) -> bool:
            asked.append(("platform_admins", threading.current_thread()))
            return platform

        def capability(*_a) -> bool:
            asked.append(("role_permissions", threading.current_thread()))
            return allowed

        monkeypatch.setattr(d, "_get_cached_service_client", lambda _s: Rows(asked, role))
        monkeypatch.setattr(d, "is_platform_admin", admin)
        monkeypatch.setattr(d, "has_capability", capability)
        args = (USER, None) if check is d.require_platform_admin else (USER, "o1", None)
        try:
            result = asyncio.run(check(*args))
        except HTTPException as refused:
            result = refused.status_code
        assert asked and all(thread is not threading.main_thread() for _, thread in asked)
        return result, [name for name, _ in asked]

    return run


KEY = sorted(d.CAPABILITY_KEYS)[0]


@pytest.mark.parametrize(
    ("check", "role", "extra", "result"),
    [
        (d.require_admin, "owner", {}, (USER, "o1")),
        (d.require_admin, "member", {}, 403),
        (d.require_admin, None, {}, 403),
        (d.require_admin, None, {"platform": True}, (USER, "o1")),
        (d.require_org_member, "member", {}, (USER, "o1", "member")),
        (d.require_org_member, None, {}, 403),
        (d.require_org_member, "no-such-role", {}, 403),
        (d.require_org_member, None, {"platform": True}, (USER, "o1", "admin")),
        (d.require_capability(KEY), "admin", {}, (USER, "o1")),
        (d.require_capability(KEY), "member", {"allowed": True}, (USER, "o1")),
        (d.require_capability(KEY), "member", {}, 403),
        (d.require_capability(KEY), None, {"allowed": True}, 403),
        (d.require_platform_admin, None, {"platform": True}, USER),
        (d.require_platform_admin, "owner", {}, 403),
    ],
)
def test_the_answer_is_the_same_and_the_loop_is_free(ask, check, role, extra, result):
    assert ask(check, role, **extra)[0] == result


def test_nothing_is_remembered_between_checks(ask):
    assert ask(d.require_org_member, "member")[0] == (USER, "o1", "member")
    assert ask(d.require_org_member, None) == (403, ["platform_admins", "organization_members"])


@pytest.mark.parametrize("check", [d.require_admin, d.require_org_member, d.require_capability(KEY)])
def test_a_database_error_is_never_a_yes(monkeypatch, check):
    class Down:
        def table(self, _name):
            raise ConnectionError("database down")

    monkeypatch.setattr(d, "_get_cached_service_client", lambda _s: Down())
    with pytest.raises(ConnectionError):
        asyncio.run(check(USER, "o1", None))
    with pytest.raises(HTTPException) as refused:
        asyncio.run(d.require_platform_admin(USER, None))
    assert refused.value.status_code == 403


@pytest.mark.parametrize("check", [d.require_admin, d.require_org_member, d.require_capability(KEY)])
def test_no_workspace_is_refused_before_anything_is_asked(monkeypatch, check):
    monkeypatch.setattr(d, "_get_cached_service_client", lambda _s: pytest.fail("nothing should be asked"))
    with pytest.raises(HTTPException) as refused:
        asyncio.run(check(USER, None, None))
    assert refused.value.status_code == 403
