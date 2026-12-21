"""Disposable protected generation, grant and consume. No product SQL or provider access."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import httpx
import psycopg
import pytest

from app.services.approval_action_binding import digest_plan_args
from tests.db.pg_harness import pg_cluster, requires_pg
from crm_introspection_probe import observe
from qualify_crm_introspection import BOUND, payload

pytestmark = requires_pg
DDL = Path(__file__).with_name("fixtures") / "crm_observed_grant.sql"
ROW = "ROW(" + ",".join(["%s"] * 11) + ")::proof.seal"
ACTION = "hubspot.deals.update"
FIELD = "hs_next_step"
SCOPE = ("org-a", "test", "connector-a", 3, "member-a", "goal-a", "plan-a", "deal-a",
         ACTION, FIELD, digest_plan_args({FIELD: "Schedule follow-up"}))


@pytest.fixture(scope="module")
def cluster():
    with pg_cluster(DDL.read_text()) as pg:
        yield pg


def connection(pg, role):
    db = psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user=role, autocommit=True)
    assert db.execute("SELECT session_user,current_user").fetchone() == (role, role)
    db.execute("SET statement_timeout='5s'")
    db.execute("SET search_path=pg_catalog,proof")
    return db


@pytest.fixture
def case(cluster):
    target = uuid4()
    with connection(cluster, "postgres") as db:
        db.execute("TRUNCATE proof.observation,proof.intent,proof.fixture_installation")
        gen, = db.execute("""INSERT INTO proof.fixture_installation
            (connector,org,workspace,revision,portal,app,install,granted,slot,enabled)
            VALUES ('connector-a','org-a','test',3,41,82,'fixture-install',%s,1,true)
            RETURNING generation""", (sorted(BOUND.granted),)).fetchone()
        db.execute("INSERT INTO proof.intent(id,scope,member_role,active,portal,app,install) VALUES (%s," + ROW +
                   " ,'admin',true,41,82,'fixture-install')", (target, *SCOPE))
    return target, replace(BOUND, generation=gen, granted=tuple(sorted(BOUND.granted)))


def begin(db, case):
    target, bound = case
    return db.execute("SELECT proof.start_check(%s,"+ROW+",%s)",
                      (target, *SCOPE, bound.generation)).fetchone()[0]


def issue(db, case, *, duration=90, elapsed=1., after=0., hook=None, body=None):
    target, bound = case
    nonce = begin(db, case)
    if not nonce:
        return None
    def reply(req):
        assert req.method == "POST" and req.url.path == "/oauth/2026-03/token/introspect"
        data = payload() if body is None else body
        if bound.slot == 2:
            data["token"] = "fixture-second"
        return httpx.Response(200, json=dict(data, expires_in=duration))
    start = 100.
    times = iter([start, start+elapsed])
    seen = observe(db, bound, transport=httpx.MockTransport(reply), clock=lambda: next(times))
    if not seen:
        return None
    if hook:
        hook()
    # Fixed 30s test policy includes HTTP and time before publication.
    ttl = min(30., seen.deadline-start)
    left = int(1000*(ttl-elapsed-after))
    return db.execute("SELECT proof.publish(%s,"+ROW+",%s,%s,%s,%s,%s)",
                      (target, *SCOPE, seen.installation.generation, nonce,
                       sorted(seen.granted), int(ttl*1000), left)).fetchone()[0]


def consume(db, case, nonce, key, scope=SCOPE):
    return db.execute("SELECT proof.consume(%s,"+ROW+",%s,%s,%s)",
                      (case[0], *scope, case[1].generation, nonce, key)).fetchone()[0]


def rotate(db, case, new=2):
    return db.execute("SELECT proof.rotate('org-a','test','connector-a',%s,%s)",
                      (case[1].generation, new)).fetchone()[0]


def count(pg):
    with connection(pg, "postgres") as audit:
        return audit.execute("SELECT count(expires),count(consumed_by) FROM proof.observation").fetchone()


def test_seal_and_replay(cluster, case):
    key = uuid4()
    with connection(cluster, "fixture_issuer") as issuer:
        nonce = issue(issuer, case)
        rival = issue(issuer, case)
        assert nonce and rival and nonce != rival
    with connection(cluster, "fixture_consumer") as caller:
        for i, value in enumerate(("org-b", "other", "connector-b", 4, "member-b", "goal-b", "plan-b",
                                   "deal-b", "other", "amount", digest_plan_args({FIELD: "Other"}))):
            wrong = (*SCOPE[:i], value, *SCOPE[i+1:])
            assert consume(caller, case, nonce, key, wrong) is None
        assert consume(caller, (uuid4(), case[1]), nonce, key) is None
        assert count(cluster) == (2, 0)
        with caller.transaction(force_rollback=True):
            assert consume(caller, case, nonce, key) == nonce
        assert count(cluster) == (2, 0)
        assert consume(caller, case, nonce, key) == nonce
    with connection(cluster, "fixture_consumer") as reopened:
        assert consume(reopened, case, nonce, key) == nonce
        assert consume(reopened, case, nonce, uuid4()) is None
        assert consume(reopened, case, rival, uuid4()) is None
    with connection(cluster, "postgres") as audit:
        assert audit.execute("SELECT nonce,consumed_by FROM proof.observation "
                             "WHERE consumed_at IS NOT NULL").fetchall() == [(nonce, key)]


def test_compare_and_swap(cluster, case):
    with connection(cluster, "fixture_issuer") as issuer, connection(cluster, "fixture_refresh") as refresh, \
            connection(cluster, "postgres") as audit, connection(cluster, "fixture_consumer") as caller:
        def state():
            return audit.execute("SELECT generation,slot FROM proof.fixture_installation").fetchone()
        old = issue(issuer, case)
        assert old
        with refresh.transaction(force_rollback=True):
            assert rotate(refresh, case) > case[1].generation
            assert state() == (case[1].generation, 1)
        assert state() == (case[1].generation, 1)
        assert issue(issuer, case, hook=lambda: rotate(refresh, case)) is None
        gen, slot = state()
        assert gen > case[1].generation and slot == 2
        assert rotate(refresh, case, 1) is None  # stale completion cannot replace the winner
        assert state() == (gen, 2)
        assert consume(caller, case, old, uuid4()) is None
        renewed = case[0], replace(case[1], generation=gen, slot=2)
        assert consume(caller, renewed, old, uuid4()) is None
        fresh = issue(issuer, renewed)
        assert fresh and consume(caller, renewed, fresh, uuid4()) == fresh
        assert count(cluster) == (2, 1)


def test_legacy_rotation(cluster, case):
    with connection(cluster, "fixture_issuer") as issuer, connection(cluster, "fixture_legacy") as legacy, \
            connection(cluster, "fixture_consumer") as caller, connection(cluster, "postgres") as audit:
        old = issue(issuer, case)
        assert old
        legacy.execute("UPDATE proof.fixture_installation SET slot=2 WHERE connector='connector-a'")
        gen, slot, enabled = audit.execute("SELECT generation,slot,enabled FROM proof.fixture_installation").fetchone()
        assert gen > case[1].generation and slot == 2 and not enabled
        assert consume(caller, case, old, uuid4()) is None
        assert begin(issuer, (case[0], replace(case[1], generation=gen, slot=2))) is None
        assert count(cluster) == (1, 0)


@pytest.mark.parametrize("change", [
    "fixture_installation SET enabled=false", "fixture_installation SET portal=42",
    "fixture_installation SET revision=4", "fixture_installation SET connector='connector-b'",
    "fixture_installation SET granted=ARRAY['oauth']", "fixture_installation SET install='relinked'",
    "intent SET active=false", "intent SET member_role='viewer'",
    "intent SET scope.plan='plan-b'",
], ids=["revoked","portal","revision","connector","scopes","relink","workspace","member","plan"])
def test_invalidate(cluster, case, change):
    with connection(cluster, "fixture_issuer") as issuer, connection(cluster, "postgres") as admin, \
            connection(cluster, "fixture_consumer") as caller:
        nonce = issue(issuer, case)
        assert nonce
        def update():
            assert admin.execute("UPDATE proof." + change).rowcount == 1
        assert issue(issuer, case, hook=update) is None
        assert consume(caller, case, nonce, uuid4()) is None
        assert count(cluster) == (1, 0)


def test_policy_lifetime(cluster, case):
    with connection(cluster, "fixture_issuer") as issuer, connection(cluster, "postgres") as audit:
        assert issue(issuer, case, duration=300, elapsed=20, after=10) is None
        assert issue(issuer, case, duration=4, elapsed=2, after=2) is None
        assert issue(issuer, case, body=dict(payload(), active=False)) is None
        assert issue(issuer, case, body=dict(payload(), scopes=["oauth"])) is None
        assert issue(issuer, case, duration=300, elapsed=20, after=3)
        assert issue(issuer, case, duration=6, elapsed=3, after=1)
        times = audit.execute("""SELECT extract(epoch FROM expires-clock_timestamp())
                                FROM proof.observation WHERE expires IS NOT NULL ORDER BY expires""").fetchall()
        assert len(times) == 2 and 0 < times[0][0] <= 2 and 2 < times[1][0] <= 7
        assert count(cluster) == (2, 0)


@pytest.mark.parametrize("mode", ["expire", "rotate", "compete"])
def test_waiting_consumer(cluster, case, mode):
    with connection(cluster, "fixture_issuer") as issuer, connection(cluster, "fixture_refresh") as refresh, \
            connection(cluster, "fixture_consumer") as client, connection(cluster, "postgres") as audit, \
            connection(cluster, "fixture_consumer") as winner, ThreadPoolExecutor(1) as pool:
        nonce = issue(issuer, case, duration=2, elapsed=1) if mode=="expire" else issue(issuer, case)
        assert nonce
        holder = winner if mode=="compete" else refresh if mode=="rotate" else audit
        with holder.transaction():
            if mode=="rotate":
                assert rotate(refresh, case)
            elif mode=="compete":
                assert consume(winner, case, nonce, uuid4()) == nonce
            else:
                audit.execute("SELECT 1 FROM proof.fixture_installation FOR UPDATE")
            peer_pid = client.info.backend_pid
            future = pool.submit(consume, client, case, nonce, uuid4())
            timeout = monotonic()+2
            while monotonic() < timeout:
                blockers = audit.execute("SELECT pg_blocking_pids(%s)", (peer_pid,)).fetchone()[0]
                if holder.info.backend_pid in blockers:
                    break
                sleep(.01)
            else:
                pytest.fail("independent consumer never waited on the expected row")
            if mode=="expire":
                audit.execute("SELECT pg_sleep(1.05)")
        assert future.result(timeout=4) is None
        assert count(cluster) == (1, int(mode=="compete"))


def test_effective_authority(cluster, case):
    with connection(cluster, "fixture_issuer") as issuer:
        nonce = issue(issuer, case)
        assert nonce
    allowed = {"fixture_refresh": ["rotate"], "fixture_consumer": ["consume"],
               "fixture_issuer": ["publish", "start_check"], "fixture_legacy": [], "fixture_runtime": []}
    with connection(cluster, "postgres") as audit:
        assert audit.execute("""SELECT count(*) FROM pg_class c WHERE c.relnamespace='proof'::regnamespace
          AND relkind='r' AND relrowsecurity AND relforcerowsecurity AND relowner <> 'fixture_engine'::regrole
          """).fetchone() == (3,)
        assert audit.execute("""SELECT count(*) FROM pg_proc p WHERE pronamespace='proof'::regnamespace
          AND prosecdef AND proowner='fixture_engine'::regrole AND proconfig @> ARRAY['search_path=pg_catalog, pg_temp']
          AND NOT EXISTS(SELECT FROM aclexplode(proacl) WHERE grantee=0)""").fetchone() == (6,)
        assert audit.execute("""SELECT array_agg(attname::text ORDER BY attnum) FROM pg_attribute
          WHERE attrelid='proof.observation'::regclass AND attnum>0""").fetchone()[0] == [
              "nonce","intent_id","scope","epoch","generation","issued","expires","consumed_by","consumed_at"]
        assert audit.execute("""SELECT NOT (rolcanlogin OR rolbypassrls OR rolsuper OR rolinherit OR
          rolcreaterole OR rolcreatedb) FROM pg_roles WHERE rolname='fixture_engine'""").fetchone() == (True,)
        for role, functions in allowed.items():
            assert audit.execute("""SELECT NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb
              OR rolinherit OR pg_has_role(oid,'fixture_engine','MEMBER')) FROM pg_roles WHERE rolname=%s""",
              (role,)).fetchone() == (True,)
            assert audit.execute("""SELECT proname FROM pg_proc WHERE pronamespace='proof'::regnamespace AND
              has_function_privilege(%s,oid,'EXECUTE') ORDER BY proname""", (role,)).fetchall() == [(f,) for f in functions]
            assert audit.execute("""SELECT has_any_column_privilege(%s,'proof.observation',
              'SELECT,INSERT,UPDATE,REFERENCES') OR has_table_privilege(%s,'proof.observation',
              'DELETE,TRUNCATE,TRIGGER') OR has_schema_privilege(%s,'proof','CREATE')""",
              (role,role,role)).fetchone() == (False,)
            with connection(cluster, role) as peer:
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    peer.execute("SELECT nonce FROM proof.observation")
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    peer.execute("INSERT INTO proof.observation DEFAULT VALUES")
                if "start_check" not in functions:
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        begin(peer, case)
                if "consume" not in functions:
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        consume(peer, case, nonce, uuid4())
                if "publish" not in functions:
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        peer.execute("SELECT proof.publish(%s,"+ROW+",%s,%s,%s,1000,1000)",
                                     (case[0], *SCOPE, case[1].generation, nonce, list(case[1].granted)))
    assert count(cluster) == (1, 0)
