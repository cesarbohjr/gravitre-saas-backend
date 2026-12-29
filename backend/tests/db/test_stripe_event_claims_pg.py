"""An unfinished Stripe event is taken over by exactly one server, through PostgREST and real PostgreSQL."""
from __future__ import annotations

import concurrent.futures
import os
import secrets
import shutil
import socket
import subprocess
import time
import uuid

import jwt
import pytest
from postgrest import SyncPostgrestClient

from app.billing.webhook_idempotency import claim_webhook_event, finish_webhook_event, release_webhook_event_claim
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

BINARY = os.environ.get("GRAVITRE_POSTGREST_BIN") or shutil.which("postgrest")
pytestmark = [requires_pg, pytest.mark.skipif(not BINARY, reason="needs PostgREST")]


@pytest.fixture(scope="module")
def pg():
    with pg_cluster("CREATE ROLE anon NOLOGIN; CREATE ROLE service_role NOLOGIN BYPASSRLS;",
                    (MIGRATIONS / "20260629130100_stripe_webhook_events.sql").read_text(),
                    "INSERT INTO public.stripe_webhook_events (stripe_event_id, event_type) VALUES ('evt_before', 'x');",
                    (MIGRATIONS / "20261230120000_stripe_event_claims.sql").read_text(),
                    "GRANT USAGE ON SCHEMA public TO service_role; GRANT ALL ON public.stripe_webhook_events TO service_role;") as server:
        yield server


@pytest.fixture(scope="module")
def client(pg):
    with socket.socket() as spare:
        spare.bind(("127.0.0.1", 0))
        port = spare.getsockname()[1]
    secret = secrets.token_urlsafe(48)
    api = subprocess.Popen([BINARY], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={
        "PGRST_DB_URI": f"host={pg.host} port={pg.port} user=postgres dbname=postgres", "PGRST_DB_ANON_ROLE": "anon", "PGRST_JWT_SECRET": secret,
        "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(port)})
    token = jwt.encode({"role": "service_role", "exp": int(time.time()) + 600}, secret, algorithm="HS256")
    asked = SyncPostgrestClient(f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {token}"})
    try:
        for _ in range(100):
            try:
                asked.table("stripe_webhook_events").select("claim_id").limit(1).execute()
                break
            except Exception:  # noqa: BLE001 - still starting
                assert api.poll() is None
                time.sleep(0.1)
        yield asked
    finally:
        api.terminate()
        api.wait(timeout=10)


def left_unfinished(pg, event):
    pg.psql(f"UPDATE public.stripe_webhook_events SET processed_at = now() - interval '11 minutes' WHERE stripe_event_id = '{event}';")


def test_rows_from_before_count_as_done(client):
    assert claim_webhook_event(client, "evt_before", "x", None) == ("done", None)


def test_claim_finish_and_give_back(pg, client):
    event = f"evt_{uuid.uuid4().hex}"
    standing, claim = claim_webhook_event(client, event, "x", None)
    assert standing == "mine" and claim_webhook_event(client, event, "x", None) == ("busy", None)
    release_webhook_event_claim(client, event, claim)
    standing, claim = claim_webhook_event(client, event, "x", None)
    assert standing == "mine"
    finish_webhook_event(client, event, claim)
    left_unfinished(pg, event)
    assert claim_webhook_event(client, event, "x", None) == ("done", None)


@pytest.mark.parametrize("left", [False, True])
def test_twelve_at_once_and_one_gets_it(pg, client, left):
    event = f"evt_{uuid.uuid4().hex}"
    if left:
        claim_webhook_event(client, event, "x", None)
        left_unfinished(pg, event)
    with concurrent.futures.ThreadPoolExecutor(12) as pool:
        answers = list(pool.map(lambda _: claim_webhook_event(client, event, "x", None)[0], range(12)))
    assert sorted(answers) == ["busy"] * 11 + ["mine"]
