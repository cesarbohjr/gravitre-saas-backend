"""A workspace without audit export isn't looked up for every record, and turning export on works from the next record."""
from unittest.mock import MagicMock

import pytest

from app.workflows import audit

ON = {"enterprise": {"siem": {"enabled": True, "endpoint": "https://siem.example/hook", "secretEnc": "x"}}}


@pytest.fixture
def world(monkeypatch):
    state = {"settings": {}, "read": 0, "sent": [], "while_reading": None}

    def execute():
        state["read"] += 1
        found = state["settings"]
        if state["while_reading"]:
            state["while_reading"]()
        return MagicMock(data=[{"settings": found}])

    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.side_effect = execute

    class Now:  # The lookup runs in its own thread; here it finishes before the next line.
        def __init__(self, target, args, daemon):
            self.start = lambda: target(*args)

    monkeypatch.setattr(audit.threading, "Thread", Now)
    monkeypatch.setattr(audit, "is_shared_service_client", lambda asked: asked is client)
    monkeypatch.setattr(audit, "_NO_EXPORT_UNTIL", {})
    monkeypatch.setattr(audit, "dispatch_siem_event", lambda **sent: state["sent"].append(sent["event"]["action"]))
    monkeypatch.setattr("app.services.enterprise_secrets_service.resolve_siem_secret", lambda *_: "secret")
    state["record"] = lambda org="a", through=client: audit._schedule_siem_dispatch(through, org, "goal.updated", "goal", "1", {})
    return state


def test_no_export_is_looked_up_once_and_only_for_that_workspace(world):
    for _ in range(5):
        world["record"]()
    assert world["read"] == 1
    world["record"]("b")
    assert world["read"] == 2


def test_export_turned_on_sends_the_very_next_record(world):
    world["record"]()
    world["settings"] = ON
    audit.forget_audit_export("a")
    world["record"]()
    assert world["sent"] == ["goal.updated"]


def test_export_turned_on_during_a_lookup_is_not_hidden_by_the_old_answer(world):
    def turned_on():
        world["settings"], world["while_reading"] = ON, None
        audit.forget_audit_export("a")

    world["while_reading"] = turned_on
    world["record"]()
    world["record"]()
    assert world["sent"] == ["goal.updated"]


def test_export_turned_on_elsewhere_is_noticed_within_ten_seconds(world, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(audit.time, "monotonic", lambda: now[0])
    world["record"]()
    world["settings"] = ON
    now[0] += audit._NO_EXPORT_SECONDS + 0.1
    world["record"]()
    assert audit._NO_EXPORT_SECONDS <= 10 and world["sent"] == ["goal.updated"]


def test_an_export_that_is_on_is_read_every_time(world):
    world["settings"] = ON
    for _ in range(3):
        world["record"]()
    assert world["read"] == 3 and len(world["sent"]) == 3


def test_a_failed_lookup_is_not_remembered_as_no_export(world):
    def broken():
        world["while_reading"] = None
        raise RuntimeError("database away")

    world["while_reading"] = broken
    world["record"]()
    world["settings"] = ON
    world["record"]()
    assert world["sent"] == ["goal.updated"]


def test_a_client_that_is_not_the_shared_one_is_always_looked_up(world):
    other = MagicMock()
    world["record"]()
    world["record"](through=other)
    assert other.table.called


def test_saving_the_export_forgets_here_and_tells_the_other_servers(world, monkeypatch):
    from app.auth import access_news
    from app.routers import enterprise as page

    told = []
    monkeypatch.setattr(access_news, "tell_other_processes", lambda *news: told.append(news))
    monkeypatch.setattr(page, "shared_service_client", lambda *_: MagicMock())
    monkeypatch.setattr(page, "_org_settings", lambda *_: {})
    monkeypatch.setattr(page, "encrypt_enterprise_secret", lambda *_: "x")
    monkeypatch.setattr(page, "write_audit_event", lambda *_a, **_k: None)
    world["record"]()
    world["settings"] = ON
    page.update_siem_config(page.SiemConfigUpdate(enabled=True, endpoint="https://siem.example/hook", secret="s" * 32),
                            ({"user_id": "u"}, "a"), MagicMock())
    world["record"]()
    assert world["sent"] == ["goal.updated"] and ("org", "a") in told


@pytest.mark.parametrize("everybody", [False, True])
def test_a_change_announced_by_another_server_is_looked_up_again(world, everybody):
    from app.core import org_state_cache

    world["record"]()
    world["settings"] = ON
    org_state_cache.clear_org_state_caches() if everybody else org_state_cache.forget_org_here("a")
    world["record"]()
    assert world["sent"] == ["goal.updated"]
