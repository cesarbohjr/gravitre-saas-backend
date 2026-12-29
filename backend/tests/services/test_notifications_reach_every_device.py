"""A change to somebody's notifications, saved by one server process, is told to their devices connected to another.

Real Redis and a real second process, which stands for the queue's worker. It says which record changed, never what is in it.
"""
from __future__ import annotations

import asyncio
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.auth import access_news
from app.routers import notifications as routes
from app.services import notification_emitter as emitter
from app.services import notification_live_bus as bus
from app.services import notification_preference_service as preferences

OTHER = '''
import sys, time
from app.auth import access_news
from app.services import notification_live_bus as bus, notification_emitter as emitter, notification_preference_service as preferences
access_news.start_access_news(sys.argv[1])
while access_news._listener.heard_at < 0: time.sleep(0.02)
emitter._insert_notification_row = lambda *a, **k: ("n-1", True)
emitter._record_connector_activity = lambda *a, **k: None
preferences.channel_enabled = lambda _c, _o, _u, _e, channel: channel == "bell"
emitter.emit_notification(object(), org_id="org", user_id="ana", event_type="run_completed", title="Private title", body="Private body")
bus.tell("org", "ben", "n-2", "read")
bus.tell("other-org", "ana", "n-3", "read")
bus.tell("org", "ana", None, "read")
'''


@pytest.fixture(autouse=True)
def nobody_listens():
    bus.reset_subscribers_for_tests()
    yield
    bus.reset_subscribers_for_tests()


@pytest.fixture
def redis_url(tmp_path):
    if shutil.which("redis-server") is None:
        pytest.skip("needs redis-server")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    server = subprocess.Popen(["redis-server", "--port", str(port), "--bind", "127.0.0.1", "--save", "", "--appendonly", "no"], cwd=tmp_path, stdout=subprocess.DEVNULL)
    try:
        yield f"redis://127.0.0.1:{port}/0"
    finally:
        access_news.stop_access_news()
        server.kill()
        server.wait()


def test_a_result_saved_by_the_worker_reaches_only_its_owners_devices_here(redis_url):
    async def go():
        access_news.start_access_news(redis_url)
        end = time.monotonic() + 15
        while access_news._listener.heard_at < 0:
            assert time.monotonic() < end
            await asyncio.sleep(0.02)
        phone, laptop, ben, elsewhere = (bus.subscribe(*who) for who in (("org", "ana"), ("org", "ana"), ("org", "ben"), ("other-org", "ben")))
        await asyncio.to_thread(subprocess.run, [sys.executable, "-c", OTHER, redis_url], check=True, timeout=60)
        for device in (phone, laptop):
            heard = [await asyncio.wait_for(device.get(), 5) for _ in range(2)]
            assert heard == [{"id": "n-1", "change": "new", "type": "run_completed"}, {"id": None, "change": "read", "type": None}]
        assert await asyncio.wait_for(ben.get(), 5) == {"id": "n-2", "change": "read", "type": None}
        assert all(queue.empty() for queue in (phone, laptop, ben, elsewhere))
    asyncio.run(go())


def test_the_change_is_told_here_once_and_without_redis(redis_url):
    async def go():
        device = bus.subscribe("org", "ana")
        bus.tell("org", "ana", "n-1", "new")
        assert device.get_nowait()["id"] == "n-1"
        access_news.start_access_news(redis_url)
        while access_news._listener.heard_at < 0:
            await asyncio.sleep(0.02)
        await asyncio.sleep(0)
        assert device.get_nowait() is bus.LOOK_AGAIN  # Now in touch: whatever changed before that must be asked again.
        bus.tell("org", "ana", "n-2", "new")
        await asyncio.sleep(0.8)
        assert device.get_nowait()["id"] == "n-2" and device.empty()
    asyncio.run(go())


def test_a_flood_of_bells_and_a_bad_one_cost_no_removal(redis_url, monkeypatch):
    import redis

    forgotten, held = [], []
    monkeypatch.setattr(access_news, "_forget_everything", lambda: held.append(1))
    access_news.start_access_news(redis_url)
    while access_news._listener.heard_at < 0:
        time.sleep(0.02)
    from app.core import org_state_cache

    monkeypatch.setattr(org_state_cache, "forget_user_here", forgotten.append)
    with redis.from_url(redis_url) as line, line.pipeline(transaction=False) as many:
        many.xadd(access_news.BELLS, {"by": "x", "what": "bell", "id": "not json"})
        many.xadd(access_news.STREAM, {"by": "x", "what": "user", "id": "ana"})
        for _ in range(12_000):
            many.xadd(access_news.BELLS, {"by": "x", "what": "bell", "id": '["org", "ben", {}]'}, maxlen=access_news.KEEP, approximate=True)
        many.execute()
        assert line.xlen(access_news.STREAM) == 1
    end = time.monotonic() + 10
    while not forgotten:
        assert time.monotonic() < end
        time.sleep(0.02)
    assert forgotten == ["ana"] and len(held) == 1  # It never lost touch.


SERVER = '''
import asyncio, sys, uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.auth.dependencies import get_current_user, get_org_context
from app.routers.notifications import router
from app.routers import notifications as routes
from app.services.notification_live_bus import let_go_when_told_to_stop
async def yes(*_a):
    return True
routes.still_belongs = yes
@asynccontextmanager
async def lifespan(_app):
    with let_go_when_told_to_stop():
        yield
    print("STOPPED PROPERLY", flush=True)
app = FastAPI(lifespan=lifespan)
app.include_router(router)
app.dependency_overrides[get_current_user] = lambda: {"user_id": "ana"}
async def org():
    print("BEING LET IN", flush=True)
    await asyncio.sleep(float(sys.argv[2]))
    return "org"
app.dependency_overrides[get_org_context] = org
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]))
'''


def test_a_bell_being_let_in_does_not_keep_a_stopping_server():
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    server = subprocess.Popen([sys.executable, "-c", SERVER, str(port), "1"], stdout=subprocess.PIPE, text=True)
    try:
        end = time.monotonic() + 30
        while True:
            try:
                caller = socket.create_connection(("127.0.0.1", port), timeout=5)
                break
            except OSError:
                assert time.monotonic() < end
                time.sleep(0.1)
        with caller:
            caller.sendall(b"GET /api/notifications/stream HTTP/1.1\r\nHost: x\r\n\r\n")
            assert next(x for x in server.stdout if x.startswith("BEING"))
            server.terminate()
            said, _ = server.communicate(timeout=10)
        assert "STOPPED PROPERLY" in said
    finally:
        server.kill()
        server.wait()


def test_an_open_bell_does_not_keep_a_stopping_server():
    import httpx

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    server = subprocess.Popen([sys.executable, "-c", SERVER, str(port), "0"], stdout=subprocess.PIPE, text=True)
    try:
        end = time.monotonic() + 30
        while True:
            try:
                with httpx.stream("GET", f"http://127.0.0.1:{port}/api/notifications/stream", trust_env=False, timeout=20) as answer:
                    lines = answer.iter_lines()
                    assert next(lines) == "event: connected"
                    server.terminate()
                    assert not [x for x in lines if x.startswith("event:")]
                break
            except httpx.ConnectError:
                assert time.monotonic() < end
                time.sleep(0.1)
        said, _ = server.communicate(timeout=10)
        assert "STOPPED PROPERLY" in said
    finally:
        server.kill()
        server.wait()


class Table:
    def __init__(self):
        self.rows, self.saved = {}, None

    def table(self, _name):
        return self

    def insert(self, row):
        self.saved = row
        return self

    def execute(self):
        if self.saved["type"] not in ALLOWED:
            raise RuntimeError("violates check constraint notifications_type_check")
        if self.saved["id"] in self.rows:
            raise Taken
        self.rows[self.saved["id"]] = self.saved
        return SimpleNamespace(data=[self.saved])


class Taken(Exception):
    code = "23505"


def allowed():
    folder = Path(__file__).parents[3] / "supabase/migrations"
    last = [p for p in sorted(folder.glob("*.sql")) if "ADD CONSTRAINT notifications_type_check" in p.read_text()][-1]
    said = last.read_text().split("ADD CONSTRAINT notifications_type_check", 1)[1].split("));", 1)[0]
    return set(said.split("'")[1::2])


ALLOWED = allowed()


def test_the_table_accepts_every_kind_of_notice_the_code_sends():
    sent = set()
    for path in (Path(__file__).parents[2] / "app").rglob("*.py"):
        text = path.read_text()
        for call in re.split(r"\b(?:emit_notification|create_user_notification)\(", text)[1:]:
            sent |= set(re.findall(r'(?:event_type|notification_type)="(\w+)"', call[:400]))
    assert {"approval_delegated", "approval_needed", "run_started"} <= sent
    assert not {kind for kind in sent if emitter._ROW_TYPES.get(emitter.normalize_event_type(kind), emitter.normalize_event_type(kind)) not in ALLOWED}


@pytest.mark.parametrize("status", ["completed", "failed", "cancelled", "flagged_for_review", "verification_inconclusive", "partial_success"])
def test_every_way_a_run_ends_can_be_saved_and_only_a_completed_one_says_so(monkeypatch, status):
    from app.services.execution_outcome import _notification_event_for

    monkeypatch.setattr(preferences, "channel_enabled", lambda *a: False)
    monkeypatch.setattr(emitter, "_record_connector_activity", lambda *a, **k: None)
    db, event = Table(), _notification_event_for(status)
    saved = emitter.emit_notification(db, org_id="org", user_id="ana", event_type=event, title="t", body="b", delivery_id="00000000-0000-4000-8000-000000000001")
    assert saved and len(db.rows) == 1
    assert (db.saved["type"] == "run_completed") == (status in ("completed", "partial_success"))


def test_read_and_dismissed_are_told_after_they_are_saved(monkeypatch):
    said = []
    monkeypatch.setattr(routes, "shared_service_client", lambda *_a: SimpleNamespace(table=lambda _n: Chain()))
    monkeypatch.setattr(routes, "_execute", lambda _q: said.append("saved"))
    monkeypatch.setattr(routes, "tell", lambda *a: said.append(a))
    who = {"user_id": "ana"}
    routes.mark_read("n-1", who, "org", None)
    routes.mark_all_read(who, "org", None)
    routes.archive_notification("n-1", who, "org", None)
    routes.delete_notification("n-1", who, "org", None)
    assert said == ["saved", ("org", "ana", "n-1", "read"), "saved", ("org", "ana", None, "read"),
                    "saved", ("org", "ana", "n-1", "archived"),
                    "saved", "saved", ("org", "ana", "n-1", "deleted")]  # First it asks whether this one must be kept.


class Chain:
    def __getattr__(self, _name):
        return lambda *_a, **_k: self


@pytest.mark.parametrize("event", ["run_cancelled", "run_flagged_for_review", "run_verification_inconclusive", "system"])
def test_nobody_gets_slack_they_did_not_switch_on(monkeypatch, event):
    monkeypatch.setattr(preferences, "load_user_notification_preferences", lambda *_a: preferences.default_preferences_payload())
    assert [preferences.channel_enabled(None, "org", "ana", event, channel) for channel in ("bell", "slack")] == [True, False]


@pytest.mark.parametrize("days, told, kind, read", [(0, 1, "run_cancelled", False), (20, 0, "run_cancelled", True), (20, 0, "run_failed", False)])
def test_a_run_that_ended_weeks_ago_is_kept_as_history_and_not_announced(monkeypatch, days, told, kind, read):
    from datetime import UTC, datetime, timedelta

    said, at = [], (datetime.now(UTC) - timedelta(days=days)).isoformat()
    monkeypatch.setattr(preferences, "channel_enabled", lambda *_a: True)
    monkeypatch.setattr(preferences, "held_by_quiet_hours", lambda *_a: False)
    monkeypatch.setattr(emitter, "_still_belongs", lambda *_a: True)
    for name in ("_send_slack_dm_if_configured", "_send_email_if_configured", "_publish_live_notification", "_record_connector_activity"):
        monkeypatch.setattr(emitter, name, lambda *a, _name=name, **k: said.append(_name))
    db, one = Table(), "00000000-0000-4000-8000-000000000001"
    saved = emitter.emit_notification(db, org_id="org", user_id="ana", event_type=kind, title="t", body="b",
                                      channel_hints={"email": True}, delivery_id=one, happened_at=at)
    assert saved == one and len(said) == 4 * told and db.saved["is_read"] is read
    assert db.saved.get("created_at") == (None if told else at)


@pytest.mark.parametrize("belongs, sent", [(["org"], ["slack", "email"]), (["another"], []), (None, [])])
def test_someone_removed_while_their_run_goes_on_gets_nothing_outside(monkeypatch, belongs, sent):
    from app.auth import platform_admin
    from app.services import org_membership

    def member_of(_client, _user):
        if belongs is None:
            raise RuntimeError("away")
        return belongs
    said = []
    monkeypatch.setattr(org_membership, "list_member_org_ids", member_of)
    monkeypatch.setattr(platform_admin, "is_platform_admin", lambda *_a: False)
    monkeypatch.setattr(preferences, "channel_enabled", lambda *_a: True)
    monkeypatch.setattr(preferences, "held_by_quiet_hours", lambda *_a: False)
    monkeypatch.setattr(emitter, "_record_connector_activity", lambda *a, **k: None)
    monkeypatch.setattr(emitter, "_send_slack_dm_if_configured", lambda *a, **k: said.append("slack"))
    monkeypatch.setattr(emitter, "_send_email_if_configured", lambda *a, **k: said.append("email"))
    db = Table()
    assert emitter.emit_notification(db, org_id="org", user_id="ana", event_type="run_completed", title="t", body="b", channel_hints={"email": True}, delivery_id="00000000-0000-4000-8000-000000000001")
    assert said == sent
