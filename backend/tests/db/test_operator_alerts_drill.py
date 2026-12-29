"""The alert drill: real PostgreSQL, PostgREST, Redis and an SMTP server on this machine. No mail leaves it.

A held charge, a refund due, a billing alert, runs that were given up and a stuck queue each reach the operator's mailbox
once, by one of several servers, and again while they stay open. A mail that can't be sent isn't counted as told.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import socketserver
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from postgrest import SyncPostgrestClient

from app.services import operator_alerts
from app.workers import workflow_queue
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

BINARY = os.environ.get("GRAVITRE_POSTGREST_BIN") or shutil.which("postgrest")
pytestmark = [requires_pg, pytest.mark.skipif(not (BINARY and shutil.which("redis-server")), reason="needs PostgREST and redis-server")]
ORG, HELD, REFUND = (f"{n}{n}{n}{n}{n}{n}{n}{n}-1111-4111-8111-111111111111" for n in (1, 2, 3))
FOUNDER = {"user_id": "99999999-1111-4111-8111-111111111111"}
_made = (MIGRATIONS / "20261019050855_founder_billing_safety.sql").read_text()
RECORD = _made[_made.index("create or replace function public.record_billing_safety_alert"):].split("$$;")[0] + "$$;"
SETUP = f"""CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN BYPASSRLS;
CREATE TABLE public.billing_safety_alerts (id uuid primary key default gen_random_uuid(), dedupe_key text unique, org_id uuid, kind text,
  details jsonb not null default '{{}}', occurrences integer not null default 1, resolved_at timestamptz,
  first_seen_at timestamptz default now(), last_seen_at timestamptz default now());
CREATE TABLE public.run_charge_reversals (run_id uuid primary key, org_id uuid, outcome text, settled_at timestamptz, created_at timestamptz default now());
"""


def free_port():
    with socket.socket() as spare:
        spare.bind(("127.0.0.1", 0))
        return spare.getsockname()[1]


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(SETUP, (MIGRATIONS / "20261230130000_operator_notices.sql").read_text(), RECORD,
                    "GRANT USAGE ON SCHEMA public TO service_role, anon, authenticated; GRANT ALL ON public.billing_safety_alerts, public.run_charge_reversals TO service_role;") as server:
        yield server


@pytest.fixture(scope="module")
def client(pg):
    port, secret = free_port(), secrets.token_urlsafe(48)
    api = subprocess.Popen([BINARY], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={
        "PGRST_DB_URI": f"host={pg.host} port={pg.port} user=postgres dbname=postgres", "PGRST_DB_ANON_ROLE": "anon", "PGRST_JWT_SECRET": secret,
        "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(port)})
    token = jwt.encode({"role": "service_role", "exp": int(time.time()) + 600}, secret, algorithm="HS256")
    asked = SyncPostgrestClient(f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {token}"})
    try:
        for _ in range(100):
            try:
                asked.table("operator_notices").select("key").limit(1).execute()
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.05)
        yield asked
    finally:
        api.terminate()
        api.wait()


@pytest.fixture(scope="module")
def redis_url():
    port = free_port()
    server = subprocess.Popen(["redis-server", "--port", str(port), "--save", "", "--appendonly", "no"], stdout=subprocess.DEVNULL)
    yield f"redis://127.0.0.1:{port}/0"
    server.terminate()
    server.wait()


class Mailbox(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self):
        self.mail: list[tuple[str, str]] = []
        super().__init__(("127.0.0.1", 0), Conversation)


class Conversation(socketserver.StreamRequestHandler):
    def handle(self):
        def say(line):
            self.wfile.write(line.encode() + b"\r\n")

        say("220 here")
        to = ""
        while line := self.rfile.readline().decode().strip():
            word = line.upper()
            if word.startswith("RCPT"):
                to = line.partition("<")[2].partition(">")[0]
            if word == "DATA":
                say("354 go on")
                text = b"".join(iter(self.rfile.readline, b".\r\n")).decode()
                self.server.mail.append((to, text))
            if word == "QUIT":
                return say("221 bye")
            say("250 ok")


@pytest.fixture
def world(pg, client, redis_url, monkeypatch):
    import redis

    pg.psql("TRUNCATE public.operator_notices, public.billing_safety_alerts, public.run_charge_reversals")
    store = redis.Redis.from_url(redis_url, decode_responses=True)
    store.flushall()
    mailbox = Mailbox()
    threading.Thread(target=mailbox.serve_forever, daemon=True).start()
    settings = SimpleNamespace(
        operator_alert_email="operator@example.test", notification_email_enabled=True, notification_smtp_host="127.0.0.1",
        notification_smtp_port=mailbox.server_address[1], notification_smtp_from="gravitre@example.test", notification_smtp_username="",
        notification_smtp_password="", notification_smtp_use_tls=False, public_app_url="https://app.example.test", redis_url=redis_url)
    monkeypatch.setattr(workflow_queue, "get_settings", lambda: settings)
    monkeypatch.setattr("app.connectors.email.RETRY_BACKOFF_SEC", 0)
    yield SimpleNamespace(pg=pg, client=client, redis=store, mailbox=mailbox, settings=settings,
                          tell=lambda: operator_alerts.tell_the_operator(client, settings))
    mailbox.shutdown()
    mailbox.server_close()


def bodies(world):
    import email

    return [email.message_from_string(text).get_payload(0).get_payload(decode=True).decode() for _, text in world.mailbox.mail]


def wait_in_line(world, minutes):
    since = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
    job = json.dumps({"run_id": HELD, "org_id": ORG, "workflow_id": ORG, "enqueued_at": since})
    world.redis.rpush(workflow_queue.WORKFLOW_RUN_WAITING + ORG, job)
    world.redis.zadd(workflow_queue.WORKFLOW_RUN_ROUND, {ORG: 1})


def give_up(world, *runs):
    world.redis.rpush(workflow_queue.WORKFLOW_RUN_DEAD, *(json.dumps({"run_id": run, "org_id": ORG, "workflow_id": ORG}) for run in runs))


def everything_goes_wrong(world):
    world.pg.psql(f"""INSERT INTO public.run_charge_reversals (run_id, org_id, outcome) VALUES ('{HELD}', '{ORG}', 'held'), ('{REFUND}', '{ORG}', 'refund_due');
        INSERT INTO public.billing_safety_alerts (dedupe_key, org_id, kind) VALUES ('a', '{ORG}', 'two_paid_subscriptions')""")
    give_up(world, REFUND, HELD)
    wait_in_line(world, 42)


def test_nothing_wrong_sends_nothing(world):
    assert world.tell() == 0 and not world.mailbox.mail


def test_every_kind_of_problem_reaches_the_operator_once(world):
    everything_goes_wrong(world)
    with ThreadPoolExecutor(4) as servers:
        told = list(servers.map(lambda _: world.tell(), range(4)))
    assert sum(told) == 5
    assert {to for to, _ in world.mailbox.mail} == {"operator@example.test"}
    text = "".join(bodies(world))
    for part in (HELD, "held", REFUND, "refund", "two paid subscriptions", "2 queued run(s) were given up", "the longest for 42 minutes", "https://app.example.test/admin/commercial"):
        assert part in text, part
    assert text.count(f"for run {HELD}") == 1 and f"the last one {HELD}" in text
    before = len(world.mailbox.mail)
    assert world.tell() == 0 and len(world.mailbox.mail) == before


def test_what_stays_open_is_told_again_and_what_is_settled_is_not(world):
    everything_goes_wrong(world)
    assert world.tell() == 5
    world.pg.psql(f"UPDATE public.run_charge_reversals SET settled_at = now() WHERE run_id = '{HELD}'")
    world.pg.psql("UPDATE public.operator_notices SET told_at = now() - interval '61 minutes', claimed_at = now() - interval '61 minutes'")
    assert world.tell() == 1 and "waiting" in bodies(world)[-1]
    world.pg.psql("UPDATE public.operator_notices SET told_at = now() - interval '25 hours', claimed_at = now() - interval '25 hours'")
    assert world.tell() == 3
    assert HELD not in bodies(world)[-1] and REFUND in bodies(world)[-1] and "given up" not in bodies(world)[-1]
    give_up(world, ORG)
    assert world.tell() == 1 and "3 queued run(s)" in bodies(world)[-1]


def test_a_mail_that_could_not_be_sent_is_tried_again(world):
    everything_goes_wrong(world)
    port, world.settings.notification_smtp_port = world.settings.notification_smtp_port, free_port()
    assert world.tell() == 0
    world.settings.notification_smtp_port = port
    assert world.tell() == 5


def test_a_server_that_stopped_before_sending_is_taken_over(world):
    everything_goes_wrong(world)
    keys = [problem.key for problem in operator_alerts.open_problems(world.client)]
    assert len(world.client.rpc("claim_operator_notices", {"p_keys": keys, "p_again_after_hours": [24] * 5}).execute().data) == 5
    assert world.tell() == 0
    world.pg.psql("UPDATE public.operator_notices SET claimed_at = now() - interval '11 minutes'")
    assert world.tell() == 5


def test_not_being_able_to_look_is_itself_reported(world):
    everything_goes_wrong(world)
    world.settings.redis_url = f"redis://127.0.0.1:{free_port()}/0"
    assert world.tell() == 4 and "Couldn't read the run queue" in bodies(world)[-1].replace("&#x27;", "'")


def test_a_short_wait_is_no_problem_and_no_address_marks_nothing(world):
    wait_in_line(world, 5)
    assert world.tell() == 0
    everything_goes_wrong(world)
    world.settings.operator_alert_email = " "
    assert world.tell() == 0 and world.pg.value("SELECT count(*) FROM public.operator_notices") == "0"


@pytest.mark.parametrize("role", ["anon", "authenticated"])
def test_a_browser_can_neither_read_nor_silence_them(world, role):
    for statement in ("SELECT * FROM public.operator_notices", "SELECT public.claim_operator_notices('{x}', '{1}')"):
        assert "permission denied" in world.pg.psql(f"SET ROLE {role}; {statement}", check=False).stderr


def test_runs_given_up_after_the_list_was_cleared_are_told_again(world):
    give_up(world, HELD, REFUND)
    assert world.tell() == 1
    world.redis.delete(workflow_queue.WORKFLOW_RUN_DEAD)
    for run in (ORG, "44444444-1111-4111-8111-111111111111"):
        give_up(world, run)
        assert world.tell() == 1 and run in bodies(world)[-1]


def test_a_new_alert_is_not_crowded_out_by_old_ones(world):
    world.pg.psql("INSERT INTO public.billing_safety_alerts (dedupe_key, kind, last_seen_at) SELECT 'old'||n, 'old', now() - interval '1 day' FROM generate_series(1, 1000) n")
    assert world.tell() == 1000
    world.pg.psql("INSERT INTO public.billing_safety_alerts (dedupe_key, kind) VALUES ('new', 'marketplace_transfer_unconfirmed')")
    assert world.tell() == 1 and "marketplace transfer unconfirmed" in bodies(world)[-1]


def test_a_queue_that_never_answers_does_not_hold_up_the_rest(world):
    everything_goes_wrong(world)
    with socket.socket() as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen()
        world.settings.redis_url = f"redis://127.0.0.1:{silent.getsockname()[1]}/0"
        started = time.monotonic()
        assert world.tell() == 4 and time.monotonic() - started < 25


def test_an_alert_that_comes_back_after_it_was_closed_is_told_at_once_and_keeps_every_closing(world, monkeypatch):
    from uuid import UUID

    from app.billing.safety import close_billing_alert, record_billing_alert
    from app.routers import billing

    monkeypatch.setattr(billing, "shared_service_client", lambda *_a: world.client)
    monkeypatch.setattr(billing, "write_audit_event", lambda *_a, **_k: True)

    def happens():
        record_billing_alert(world.client, kind="stripe_webhook_failed", key="webhook:evt", org_id=ORG, details={"event_id": "evt"})
        assert world.tell() == 1

    happens()
    alert, seen = world.pg.value("SELECT id || ' ' || occurrences FROM public.billing_safety_alerts").split()
    billing.resolve_billing_alert(UUID(alert), billing.BillingAlertClosedRequest(note="Looked fine", occurrences=int(seen)), FOUNDER, world.settings)
    assert world.tell() == 0
    happens()
    close_billing_alert(world.client, "webhook:evt")
    assert world.pg.value("SELECT resolved_by IS NULL AND resolved_at IS NOT NULL FROM public.billing_safety_alerts") == "t"
    closings = json.loads(world.pg.value("SELECT closings FROM public.billing_safety_alerts"))
    assert [(one["by"], one["note"]) for one in closings] == [(FOUNDER["user_id"], "Looked fine"), (None, "Put right without a person")]
    happens()
