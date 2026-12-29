"""A chat's words are looked up in the workspace's remembered names with one query, on a real database behind its real REST server."""
import os
import random
import socket
import subprocess
import time
from uuid import UUID, uuid4

import httpx
import jwt
import psycopg
import pytest
from supabase import ClientOptions, create_client

from app.services import entity_resolution_store as store
from app.services.cross_conversation_ledger_memory import recall_slots_into_ledger
from app.services.parameter_ledger import ParameterLedger
from tests.audit_reader_pg_transport import tcp_pg_cluster
from tests.db.pg_harness import PG_BIN

POSTGREST = os.environ.get("GRAVITRE_POSTGREST_BIN")
pytestmark = pytest.mark.skipif(not POSTGREST or PG_BIN is None, reason="Real PostgREST and PostgreSQL binaries required")
ORG, OTHER = str(UUID(int=1)), str(UUID(int=2))


@pytest.fixture(scope="module")
def names():
    with tcp_pg_cluster() as pg, psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as conn:
        conn.execute("""CREATE ROLE reader NOLOGIN; CREATE ROLE door LOGIN NOINHERIT; GRANT reader TO door;
            CREATE TABLE org_entity_resolution_records (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, alias_normalized text,
                entity_type text, entity_id text, integration text DEFAULT '', source text DEFAULT 'x', confidence float8);
            GRANT SELECT ON org_entity_resolution_records TO reader""")
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        secret, asked = "s" * 48, []
        env = {**{k: v for k, v in os.environ.items() if not k.startswith("PGRST_")}, "PGRST_DB_SCHEMAS": "public", "PGRST_DB_ANON_ROLE": "reader",
               "PGRST_DB_URI": f"postgresql://door@127.0.0.1:{pg.port}/postgres", "PGRST_JWT_SECRET": secret,
               "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(port), "PGRST_DB_MAX_ROWS": "1000"}
        server = subprocess.Popen([POSTGREST], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with httpx.Client(trust_env=False, timeout=5, event_hooks={"request": [lambda r: asked.append(str(r.url))]}) as http:
                base = f"http://127.0.0.1:{port}"
                for _ in range(100):
                    try:
                        if http.get(base + "/org_entity_resolution_records?limit=0").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.1)
                else:
                    pytest.fail("PostgREST did not become ready")
                token = jwt.encode({"role": "reader", "exp": int(time.time()) + 600}, secret, algorithm="HS256")
                client = create_client(base, token, options=ClientOptions(httpx_client=http, auto_refresh_token=False, persist_session=False))
                client.rest_url = base  # No Supabase /rest/v1 in front of it here.

                def remember(*rows):
                    conn.execute("TRUNCATE org_entity_resolution_records")
                    with conn.cursor() as cur:
                        cur.executemany("INSERT INTO org_entity_resolution_records (org_id, alias_normalized, entity_type, entity_id, confidence)"
                                        " VALUES (%s, %s, %s, %s, %s)", rows)
                    asked.clear()
                yield client, remember, asked
        finally:
            server.terminate()
            server.wait(timeout=10)


def test_each_word_finds_what_it_found_when_asked_alone(names):
    client, remember, asked = names
    pick, words = random.Random(7), ["sarah", "smith", "o'neil", "jean-luc", "q3", "sla", "a_b", "axb", "breaches", "zoë"]
    rows = [(org, " ".join(pick.choices(words, k=pick.choice((1, 2, 2, 3)))), "contact", str(uuid4()), i / 1000)
            for i, org in enumerate([ORG] * 90 + [OTHER] * 60)]
    pick.shuffle(rows)
    remember(*rows)
    mentions = [*words, "Sarah,", "sarah smith", "Sarah Smith sla", "nobody", "", "  ?!", 'say "sarah" (now), 100%', "sarah"]
    together = store.lookup_fuzzy_resolutions_of_each(client, ORG, mentions, limit=10)
    assert len(asked) == 1
    alone = [store.lookup_fuzzy_resolutions(client, ORG, mention, limit=10) for mention in mentions]
    assert together == alone and sum(map(bool, alone)) > 8
    assert not {h.entity_id for hits in together for h in hits} & {r[3] for r in rows if r[0] == OTHER}


def test_one_common_name_does_not_hide_another(names):
    client, remember, asked = names
    remember(*[(ORG, f"john {i}", "contact", f"john-{i}", 0.9) for i in range(700)], (ORG, "sarah smith", "contact", "sarah", 0.1))
    john, nobody, sarah = store.lookup_fuzzy_resolutions_of_each(client, ORG, ["john", "nobody", "sarah"], limit=10)
    assert len(john) == 10 and nobody == [] and [h.entity_id for h in sarah] == ["sarah"]


@pytest.mark.parametrize("letters, length", [("\u5b57", 190), ("\u0436", 11), ("x", 190)])
def test_long_words_of_any_alphabet_are_all_found(names, letters, length):
    client, remember, asked = names
    words = [f"{letters * length}{i}" for i in range(40)]
    remember(*[(ORG, f"{word} smith", "contact", word, 0.9) for word in words])
    assert [[h.entity_id for h in hits] for hits in store.lookup_fuzzy_resolutions_of_each(client, ORG, words)] == [[w] for w in words]
    assert max(map(len, asked)) < 4500


def test_a_chat_asks_twice_and_a_pasted_page_a_few_times(names):
    client, remember, asked = names
    remember((ORG, "sarah smith", "email_recipient", "sarah@example.test", 0.9))
    for message, most in (("how is my goal to reduce breaches for sarah doing", 2), (" ".join(f"word{i}" for i in range(400)) + " sarah", 12)):
        asked.clear()
        ledger = recall_slots_into_ledger(client, org_id=ORG, ledger=ParameterLedger(), aliases=[message, *message.split()])
        assert ledger.get("to") == "sarah@example.test" and ledger.slots["to"].confidence == "medium"
        assert len(asked) <= most and max(map(len, asked)) < 6000
