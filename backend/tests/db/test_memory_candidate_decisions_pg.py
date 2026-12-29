"""A person and the periodic check decide on the same memory candidate at the same time, through PostgREST and PostgreSQL.

The person's decision is put in before each database call of the check in turn, so every order the two can meet in is tried.
"""
from __future__ import annotations

import asyncio
import os
import secrets
import shutil
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import jwt
import pytest
from postgrest import SyncPostgrestClient

from app.services import memory_promotion_service as mps
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

BINARY = os.environ.get("GRAVITRE_POSTGREST_BIN") or shutil.which("postgrest")
pytestmark = [requires_pg, pytest.mark.skipif(not BINARY, reason="needs PostgREST")]

ORG, AGENT, TERM, BOSS = (f"{n}0000000-0000-4000-8000-000000000001" for n in "1234")
BEFORE = f"""
CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN BYPASSRLS;
CREATE SCHEMA auth; CREATE TABLE auth.users (id uuid PRIMARY KEY);
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT NULL::uuid $$;
CREATE TABLE public.organizations (id uuid PRIMARY KEY);
CREATE TABLE public.organization_members (org_id uuid, user_id uuid);
CREATE TABLE public.agents (id uuid PRIMARY KEY, org_id uuid, name text, department text);
CREATE TABLE public.user_query_patterns (org_id uuid, department text, query_text text, normalized_query_text text);
CREATE TABLE public.org_glossary_terms (id uuid PRIMARY KEY, org_id uuid, term text, term_type text, frequency int, status text, last_extracted_at timestamptz);
CREATE TABLE public.agent_memories (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, agent_id uuid, content text, category text, provenance text,
  confidence real, editable boolean, embedding text, expires_at timestamptz, usage_count int DEFAULT 0, created_at timestamptz DEFAULT now(), updated_at timestamptz);
INSERT INTO auth.users VALUES ('{BOSS}'); INSERT INTO public.organizations VALUES ('{ORG}');
INSERT INTO public.agents VALUES ('{AGENT}', '{ORG}', 'A', 'Sales');
INSERT INTO public.user_query_patterns VALUES ('{ORG}', 'Sales', 'find qbr deck', 'find qbr deck'), ('{ORG}', 'Finance', 'qbr numbers', 'qbr numbers');
"""


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(BEFORE, (MIGRATIONS / "20260708160300_memory_promotion_v4.sql").read_text().split("-- Exclude inactive / expired memories")[0],  # The search needs pgvector.
                    "GRANT USAGE ON SCHEMA public TO service_role; GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;") as server:
        yield server


@pytest.fixture(scope="module")
def connect(pg):
    with socket.socket() as spare:
        spare.bind(("127.0.0.1", 0))
        port = spare.getsockname()[1]
    secret = secrets.token_urlsafe(48)
    api = subprocess.Popen([BINARY], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={
        "PGRST_DB_URI": f"host={pg.host} port={pg.port} user=postgres dbname=postgres", "PGRST_DB_ANON_ROLE": "anon", "PGRST_JWT_SECRET": secret,
        "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(port)})
    token = jwt.encode({"role": "service_role", "exp": int(time.time()) + 600}, secret, algorithm="HS256")
    opened = []

    def make(noted=lambda: None, when="request"):
        http = httpx.Client(trust_env=False, event_hooks={when: [lambda _r: noted()]})
        opened.append(http)
        return SyncPostgrestClient(f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {token}"}, http_client=http)
    try:
        for _ in range(100):
            try:
                make().table("agents").select("id").limit(1).execute()
                break
            except Exception:  # noqa: BLE001 - still starting
                assert api.poll() is None
                time.sleep(0.1)
        yield make
    finally:
        for http in opened:
            http.close()
        api.terminate()
        api.wait(timeout=10)


def service(monkeypatch, client):
    monkeypatch.setattr(mps, "get_embedding", lambda *_a, **_k: None)
    made = mps.MemoryPromotionService(settings=SimpleNamespace())
    made._client = lambda: client
    return made


def set_up(pg, frequency, pending=True):
    pg.psql(f"""TRUNCATE public.agent_memory_promotion_audit, public.memory_promotion_candidates, public.agent_memories, public.org_glossary_terms CASCADE;
        INSERT INTO public.org_glossary_terms VALUES ('{TERM}', '{ORG}', 'QBR', 'acronym', {frequency}, 'candidate', now());""")
    if pending:  # Seen when it had been used six times, and waiting for a person since.
        pg.psql(f"""INSERT INTO public.memory_promotion_candidates (org_id, source_table, source_id, candidate_type, content, status, frequency, department_count,
            metadata, content_fingerprint, updated_at) VALUES ('{ORG}', 'org_glossary_terms', '{TERM}', 'glossary', 'QBR, six times', 'pending_approval', 6, 2,
            '{{"term": "QBR", "departments": ["Sales"]}}', 'six', now() - interval '1 day');""")


def ended(pg):
    return (pg.value("SELECT status FROM public.memory_promotion_candidates"), int(pg.value("SELECT count(*) FROM public.agent_memories WHERE is_active")),
            pg.value("SELECT coalesce(string_agg(action, ',' ORDER BY action), '') FROM public.agent_memory_promotion_audit"))


def in_every_order(pg, connect, monkeypatch, frequency, person, pending=True):
    """Runs the check once for each of its database calls, with ``person`` acting just before that call."""
    person_client, moment = connect(), 0
    while True:
        set_up(pg, frequency, pending)
        calls, told = [0], []

        def before_call():
            calls[0] += 1
            if calls[0] == moment + 1:
                try:
                    asyncio.run(person(service(monkeypatch, person_client)))
                    told.append("done")
                except ValueError:
                    told.append("refused")
        service(monkeypatch, connect(before_call))._evaluate_glossary(ORG)
        if not told:  # Past its last call.
            assert moment > 5
            return
        yield moment, told[0], ended(pg)
        moment += 1


def candidate_id(client):
    rows = client.table("memory_promotion_candidates").select("id").execute().data
    if not rows:
        raise ValueError("nothing to decide on yet")
    return rows[0]["id"]


@pytest.mark.parametrize("frequency", [7, 25])
def test_what_a_person_turned_down_stays_turned_down(pg, connect, monkeypatch, frequency):
    async def reject(as_person):
        await as_person.reject_candidate(candidate_id(as_person._client()), ORG, BOSS, "no")
    seen = set()
    for moment, told, end in in_every_order(pg, connect, monkeypatch, frequency, reject):
        seen.add(told)
        if told == "done":
            assert end == ("rejected", 0, "reject"), moment
        else:  # Too late: it became a memory, and the person was told so.
            assert end == ("written", 1, "promote"), moment
    assert "done" in seen


@pytest.mark.parametrize("frequency", [7, 25])
def test_one_memory_whoever_approves_it(pg, connect, monkeypatch, frequency):
    async def approve(as_person):
        await as_person.approve_candidate(candidate_id(as_person._client()), ORG, BOSS)
    for moment, told, end in in_every_order(pg, connect, monkeypatch, frequency, approve):
        assert end == (("written", 1, "promote") if told == "done" or frequency == 25 else ("pending_approval", 0, "")), moment


@pytest.mark.parametrize("pending", [True, False])
def test_two_checks_at_once_write_one_memory(pg, connect, monkeypatch, pending):
    async def check(as_person):
        as_person._evaluate_glossary(ORG)
    for moment, _told, end in in_every_order(pg, connect, monkeypatch, 25, check, pending):
        assert end == ("written", 1, "promote"), moment


def test_a_wording_a_person_gave_stays_when_the_term_is_seen_again(pg, connect, monkeypatch):
    set_up(pg, 9)
    client = connect()
    mine = service(monkeypatch, client)
    client.table("memory_promotion_candidates").update({"content": "QBR is the quarterly review", "metadata": {"term": "QBR", "edited_by": BOSS}}).eq("org_id", ORG).execute()
    mine._evaluate_glossary(ORG)
    row = client.table("memory_promotion_candidates").select("*").execute().data[0]
    assert (row["content"], row["frequency"], row["metadata"]["edited_by"], row["status"]) == ("QBR is the quarterly review", 9, BOSS, "pending_approval")


class Stopped(Exception):
    pass


@pytest.mark.parametrize("answer_lost", [False, True])
@pytest.mark.parametrize("then", ["approve", "reject", "check"])
@pytest.mark.parametrize("first", ["approve", "check"])
def test_a_save_that_fails_at_any_call_leaves_nothing_in_use(pg, connect, monkeypatch, first, then, answer_lost):
    """Also with the server gone from then on, and with a call that worked but whose answer never came."""
    client, went_on = connect(), set()

    def act(what, who):
        if what == "check":
            who._evaluate_glossary(ORG)
        elif what == "approve":
            asyncio.run(who.approve_candidate(candidate_id(client), ORG, BOSS))
        else:
            asyncio.run(who.reject_candidate(candidate_id(client), ORG, BOSS))
    for gone in (False, True):
        for moment in range(1, 40):
            set_up(pg, 25 if first == "check" else 7)
            calls = [0]

            def fails():
                calls[0] += 1
                if calls[0] == moment or (gone and calls[0] > moment):
                    raise Stopped
            try:
                act(first, service(monkeypatch, connect(fails, "response" if answer_lost else "request")))
            except (Stopped, ValueError):
                pass
            if calls[0] < moment:
                break
            status, active, _ = ended(pg)
            assert (status, active) in {("written", 1), ("pending_approval", 0)} or gone or status in mps.CLAIMED, (moment, status, active)
            if status == "written":
                assert active == 1
                continue
            pg.psql("UPDATE public.memory_promotion_candidates SET updated_at = now() - interval '16 minutes';")
            act(then, service(monkeypatch, client))
            status, active, _ = ended(pg)
            went_on.add(status)
            assert (status, active) in ({("rejected", 0)} if then == "reject" else {("written", 1), ("pending_approval", 0)}), (gone, moment)
        else:
            pytest.fail("it never finished")
    assert went_on


def test_correcting_a_correction_also_replaces_what_that_one_left_in_use(pg, connect, monkeypatch):
    set_up(pg, 7)
    client = connect()
    mine = service(monkeypatch, client)
    monkeypatch.setattr("app.workflows.audit.write_audit_event", lambda *_a, **_k: True)
    asyncio.run(mine.approve_candidate(candidate_id(client), ORG, BOSS))
    second = asyncio.run(mine.request_correction(candidate_id(client), ORG, BOSS, "two"))
    with monkeypatch.context() as broken:
        broken.setattr(mine, "rollback_memory", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("down")))
        with pytest.raises(RuntimeError):
            asyncio.run(mine.approve_candidate(second["id"], ORG, BOSS))
    third = asyncio.run(mine.request_correction(second["id"], ORG, BOSS, "three"))
    asyncio.run(mine.approve_candidate(third["id"], ORG, BOSS))
    assert [m["content"] for m in client.table("agent_memories").select("content").eq("is_active", True).execute().data] == ["three"]


@pytest.mark.parametrize("then", ["approve", "reject", "check"])
@pytest.mark.parametrize("first", ["approve", "check"])
def test_a_try_that_was_taken_over_leaves_nothing_in_use(pg, connect, monkeypatch, first, then):
    """The first try stood still for over 15 minutes, just before each of its calls in turn, and then went on."""
    client = connect()
    other = service(monkeypatch, client)

    def act(what, who):
        if what == "check":
            who._evaluate_glossary(ORG)
        else:
            one = candidate_id(client)
            asyncio.run(who.approve_candidate(one, ORG, BOSS) if what == "approve" else who.reject_candidate(one, ORG, BOSS, "no"))
    for moment in range(1, 40):
        set_up(pg, 25 if first == "check" else 7)
        calls = [0]

        def meanwhile():
            calls[0] += 1
            if calls[0] == moment:
                pg.psql("UPDATE public.memory_promotion_candidates SET updated_at = now() - interval '16 minutes';")
                with ThreadPoolExecutor(1) as meanwhile_there:  # Its own thread: the first may be inside an event loop.
                    failed = meanwhile_there.submit(act, then, other).exception()
                assert failed is None or isinstance(failed, ValueError)  # Refused: it was a memory already.
        try:
            act(first, service(monkeypatch, connect(meanwhile)))
        except ValueError:
            pass
        if calls[0] < moment:
            assert moment > 5
            return
        status, active, _ = ended(pg)
        assert active == (1 if status == "written" else 0), (moment, status, active)
    pytest.fail("it never finished")


def test_a_correction_replaces_the_memory_for_the_same_agent(pg, connect, monkeypatch):
    set_up(pg, 7)
    client = connect()
    mine = service(monkeypatch, client)
    monkeypatch.setattr("app.workflows.audit.write_audit_event", lambda *_a, **_k: True)
    asyncio.run(mine.approve_candidate(candidate_id(client), ORG, BOSS))
    correction = asyncio.run(mine.request_correction(candidate_id(client), ORG, BOSS, "QBR is the quarterly review"))
    with pytest.raises(ValueError, match="already has a correction"):
        asyncio.run(mine.request_correction(correction["source_id"], ORG, BOSS, "Another wording"))
    with monkeypatch.context() as broken:
        broken.setattr(mine, "rollback_memory", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("down")))
        with pytest.raises(RuntimeError):
            asyncio.run(mine.approve_candidate(correction["id"], ORG, BOSS))
    asyncio.run(mine.approve_candidate(correction["id"], ORG, BOSS))  # Again, and now the old one goes.
    in_use = client.table("agent_memories").select("agent_id,content").eq("is_active", True).execute().data
    assert in_use == [{"agent_id": AGENT, "content": "QBR is the quarterly review"}]


def test_an_agent_whose_memory_was_taken_away_does_not_get_it_back_with_a_correction(pg, connect, monkeypatch):
    other = AGENT.replace("2", "5", 1)
    set_up(pg, 7)
    pg.psql(f"INSERT INTO public.agents VALUES ('{other}', '{ORG}', 'B', 'Sales');")
    try:
        client = connect()
        mine = service(monkeypatch, client)
        monkeypatch.setattr("app.workflows.audit.write_audit_event", lambda *_a, **_k: True)
        asyncio.run(mine.approve_candidate(candidate_id(client), ORG, BOSS))
        second = asyncio.run(mine.request_correction(candidate_id(client), ORG, BOSS, "two"))
        asyncio.run(mine.approve_candidate(second["id"], ORG, BOSS))
        third = asyncio.run(mine.request_correction(second["id"], ORG, BOSS, "three"))
        pg.psql(f"DELETE FROM public.agent_memories WHERE agent_id = '{other}' AND is_active;")
        asyncio.run(mine.approve_candidate(third["id"], ORG, BOSS))
        in_use = client.table("agent_memories").select("agent_id,content").eq("is_active", True).execute().data
        assert in_use == [{"agent_id": AGENT, "content": "three"}]
    finally:
        pg.psql(f"DELETE FROM public.agents WHERE id = '{other}';")


def test_a_check_that_stopped_halfway_is_taken_up_again_later(pg, connect, monkeypatch):
    set_up(pg, 25)
    pg.psql("UPDATE public.memory_promotion_candidates SET status = 'auto_promoted', updated_at = now();")
    mine = service(monkeypatch, connect())
    mine._evaluate_glossary(ORG)
    assert ended(pg) == ("auto_promoted", 0, "")
    pg.psql("UPDATE public.memory_promotion_candidates SET updated_at = now() - interval '16 minutes';")
    mine._evaluate_glossary(ORG)
    assert ended(pg) == ("written", 1, "promote")
