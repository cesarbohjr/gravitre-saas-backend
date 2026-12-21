"""Actual refresh/repository calls, opaque disposable storage and signed confirmation only."""
from contextlib import ExitStack, contextmanager
from time import monotonic
from types import SimpleNamespace
from urllib.parse import parse_qs
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest

from app.connectors import hubspot_oauth as oauth, repository
from app.services.approval_action_binding import digest_plan_args
from tests.db.test_goal_environment_handoff_pg import Query
from crm_introspection_probe import Installation, URL, _matches, _unique
from qualify_crm_introspection import payload
from qualify_crm_observed_grant import DDL, ROW
from qualify_crm_deal_preflight import ACCOUNT, CHANGE, CID, DEAL, ENV, ORG, fx, install, signed_goal
from qualify_crm_v2_fields import ACTION, no_effect, prepare, revisions

pytestmark = fx.requires_pg
REAL_LOAD = oauth.load_oauth_tokens
PLAY = "pipeline-progression"


def connect(pg, role):
    db = psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user=role, autocommit=True)
    assert db.execute("SELECT session_user,current_user").fetchone() == (role, role)
    db.execute("SET statement_timeout='5s'")
    return db


def vault(patch):
    # Keep all synthetic content process-local, even at the encryption boundary.
    refs = {}
    def put(value, _):
        ref = str(uuid4())
        refs[ref] = value
        return ref
    patch.setattr(repository, "encrypt_secret", put)
    patch.setattr(repository, "decrypt_secret", lambda ref, _: refs[ref])
    patch.setattr(oauth, "load_oauth_tokens", REAL_LOAD)
    return refs


def refresh(client, settings):
    result, error = oauth.refresh_hubspot_tokens_if_needed(
        client, ORG, CID, settings, environment_name=ENV)
    if error or not result:
        pytest.fail("unexpected refresh refusal", pytrace=False)
    return result


def synthetic(label):
    return oauth._token_payload_from_response(dict(access_token=label, refresh_token="local-only",
                                                    expires_in=3600))


def test_existing_writer_preserves_winner(monkeypatch):
    # Use the original SQL table and its unique key. No synthetic generation column or trigger.
    source = (fx.MIGRATIONS / "20250204100001_in00_connectors.sql").read_text()
    table = source[source.index("CREATE TABLE public.connector_secrets"):].split(";", 1)[0] + ";"
    setup = """
        CREATE TABLE organizations(id uuid PRIMARY KEY,settings jsonb,data_region text);
        CREATE TABLE connectors(id uuid PRIMARY KEY,org_id uuid,config jsonb);
        CREATE ROLE fixture_store LOGIN NOINHERIT NOBYPASSRLS;
        CREATE ROLE fixture_reader LOGIN NOINHERIT NOBYPASSRLS;
    """ + table + """
        GRANT SELECT ON organizations,connectors,connector_secrets TO fixture_store;
        GRANT INSERT,UPDATE(encrypted_value) ON connector_secrets TO fixture_store;
        GRANT SELECT ON connector_secrets TO fixture_reader;
    """
    with fx.pg_cluster(setup) as pg, ExitStack() as stack:
        with connect(pg, "postgres") as db:
            db.execute("INSERT INTO organizations VALUES (%s,NULL,'us')", (ORG,))
            db.execute("INSERT INTO connectors VALUES (%s,%s,'{\"dataRegion\":\"us\"}')", (CID, ORG))
        def store():
            db = stack.enter_context(connect(pg, "fixture_store"))
            return SimpleNamespace(table=lambda name: Query(db, name, lambda: None))
        first, peer = store(), store()
        audit = stack.enter_context(connect(pg, "fixture_reader"))
        audit.execute("SET default_transaction_read_only=on")
        settings = SimpleNamespace(connector_secrets_encryption_key="mock",
                                   hubspot_sandbox_client_id="fixture-app",
                                   hubspot_sandbox_client_secret="fixture-placeholder")
        vault(monkeypatch)
        oauth.store_oauth_tokens(first, ORG, CID, dict(synthetic("old"), expires_at=1), settings)
        def row():
            rows = audit.execute("""SELECT id,encrypted_value FROM connector_secrets
                WHERE org_id=%s AND connector_id=%s AND key_name='oauth_tokens'""", (ORG, CID)).fetchall()
            assert len(rows) == 1
            return rows[0]
        original = row()
        winner = []
        def delayed(*args, **kwargs):
            oauth.store_oauth_tokens(peer, ORG, CID, synthetic("winner"), settings)
            winner.append(row())
            return synthetic("late")
        monkeypatch.setattr(oauth, "refresh_hubspot_token", delayed)
        refresh(first, settings)
        current = row()
        assert len(winner) == 1 and original[0] == winner[0][0] == current[0]
        assert original[1] != winner[0][1]
        if current != winner[0]:
            pytest.fail("ROTATION_LOST: delayed application refresh replaced the committed peer reference", pytrace=False)


class StalePublication(Exception):
    pass


class SlotQuery:
    """Test-only translation of the repository request onto the reviewed restricted fixture."""
    def __init__(self, bridge):
        self.bridge, self.where, self.change = bridge, {}, None

    def select(self, fields):
        self.fields = fields
        return self

    def eq(self, column, value):
        self.where[column] = value
        return self

    def limit(self, n):
        assert n == 1
        return self

    def update(self, data):
        assert set(data) == {"encrypted_value"}
        self.change = data["encrypted_value"]
        return self

    def execute(self):
        b = self.bridge
        if self.change is None:
            assert self.where == dict(org_id=ORG, connector_id=CID, key_name="oauth_tokens")
            if self.fields == "id":
                return SimpleNamespace(data=[{"id": b.identity}])
            assert self.fields == "encrypted_value"
            row = b.current()
            if not row:
                return SimpleNamespace(data=[])
            b.expected = row[0]
            return SimpleNamespace(data=[{"encrypted_value": b.slots[row[1]]}])
        assert self.where == dict(id=b.identity, org_id=ORG)
        if b.legacy:
            b.old.execute("UPDATE proof.fixture_installation SET slot=1 WHERE connector=%s", (CID,))
            b.slots[1] = self.change
        else:
            # Capture the prior generation when the credential is read, never at write time.
            gen, = b.rotator.execute("SELECT proof.rotate(%s,%s,%s,%s,2)",
                                     (ORG, ENV, CID, b.expected)).fetchone()
            if gen is None:
                raise StalePublication
            b.slots[2] = self.change
            b.published = gen
        return SimpleNamespace(data=[])


class Bridge:
    legacy = False
    published = None

    def current(self):
        return self.issuer.execute("""SELECT generation,slot FROM proof.fixture_installation
          WHERE org=%s AND workspace=%s AND connector=%s AND enabled""", (ORG, ENV, CID)).fetchone()

    def table(self, name):
        if name == "connector_secrets":
            return SlotQuery(self)
        assert name in {"organizations", "connectors"}
        return Query(self.reader, name, lambda: None)


@contextmanager
def prepared(patch):
    import json

    with signed_goal(patch) as setup, ExitStack() as stack:
        db, client, settings, http, member, _, reads, route, goal, plan = setup
        install(db, client, http, member, PLAY, goal)
        prepare(db, client, patch)
        # Bootstrap only. Retain the exact one-org/one-workspace issuer policy for the signed IDs.
        UUID(ORG)
        assert ENV == "staging"
        ddl = DDL.read_text()
        assert ddl.count("org='org-a' AND workspace='test'") == 2
        db.execute(ddl.replace("org='org-a' AND workspace='test'", f"org='{ORG}' AND workspace='staging'"))
        db.execute("""
            CREATE ROLE fixture_confirmation LOGIN NOINHERIT NOBYPASSRLS;
            CREATE ROLE fixture_audit LOGIN NOINHERIT NOBYPASSRLS;
            ALTER TABLE organizations ADD COLUMN IF NOT EXISTS data_region text;
            GRANT SELECT ON organizations,organization_members,connectors,environments,goals,goal_plans
                TO fixture_confirmation;
            GRANT SELECT ON goal_plans,audit_events,play_runs,workflow_runs,run_approvals,
                write_invoke_idempotency,strategy_performance_records,intelligence_outcome_events,fixture_deal
                TO fixture_audit;
        """)
        stamp, = db.execute("""UPDATE connectors SET config=config||'{"dataRegion":"us"}'::jsonb
            WHERE id=%s AND org_id=%s AND environment=%s AND config->>'hub_id'=%s RETURNING updated_at""",
            (CID, ORG, ENV, ACCOUNT)).fetchone()
        b = Bridge()
        b.identity, b.target = str(uuid4()), UUID(plan["id"])
        b.scope = (ORG, ENV, CID, 1, fx.REQUESTER, goal, plan["id"], DEAL, ACTION, "hs_next_step",
                   digest_plan_args(dict(properties=CHANGE, connectorRevision=stamp.isoformat(),
                                         playKey=PLAY, environmentId=fx.ENV_ID)))
        b.scopes = sorted(payload()["scopes"])
        db.execute("""INSERT INTO proof.fixture_installation
            (connector,org,workspace,revision,portal,app,install,granted,slot,enabled)
            VALUES (%s,%s,%s,1,%s,82,'fixture-install',%s,1,true)""", (CID, ORG, ENV, int(ACCOUNT), b.scopes))
        db.execute("INSERT INTO proof.intent(id,scope,member_role,active,portal,app,install) VALUES (%s," +
                   ROW + ",'admin',true,%s,82,'fixture-install')", (b.target, *b.scope, int(ACCOUNT)))
        def session(role):
            return stack.enter_context(connect(client.pg, "fixture_" + role))
        b.reader, b.audit = session("confirmation"), session("audit")
        b.issuer, b.rotator, b.old = session("issuer"), session("refresh"), session("legacy")
        b.check = session("consumer")
        for reader in (b.reader, b.audit):
            reader.execute("SET default_transaction_read_only=on")
            assert reader.execute("SELECT has_schema_privilege(current_user,'proof','USAGE')").fetchone() == (False,)
        assert b.reader.execute("SELECT has_table_privilege(current_user,'goal_plans','INSERT')").fetchone() == (False,)
        b.settings = settings
        vault(patch)
        b.slots = {1: repository.encrypt_secret(json.dumps(dict(synthetic("before"), expires_at=1)), "mock")}
        patch.setattr(oauth, "refresh_hubspot_token", lambda *a, **k: synthetic("after"))
        def unexpected(*a, **kw):
            pytest.fail("unexpected provider or owner RPC fallback", pytrace=False)
        patch.setattr(oauth, "introspect_hubspot_access_token", unexpected)
        patch.setattr(client, "rpc", unexpected)
        client.db = b.reader
        reads.clear()
        b.http, b.url, b.member = http, f"{route}/{goal}/inputs/confirm", member
        b.goal, b.plan, b.reads = goal, plan["id"], reads
        # Only count markers in this cluster, independently of the app and issuer.
        # Bootstrap owns the schema. No application session gets access to grant records.
        db.execute("""GRANT USAGE ON SCHEMA proof TO fixture_audit;
          GRANT SELECT(expires,consumed_by) ON proof.observation TO fixture_audit;
          CREATE POLICY counts_only ON proof.observation FOR SELECT TO fixture_audit USING (true)""")
        yield b


def observe_returned(b, result, drift=None):
    import json

    gen = b.published
    if not gen or b.current() != (gen, 2):
        return None
    stored = oauth.load_oauth_tokens(b, CID, b.settings, org_id=ORG)
    if not stored or stored != result or b.current() != (gen, 2):
        return None
    bound = Installation(ORG, ENV, CID, 1, gen, int(ACCOUNT), 82, "fixture-install", tuple(b.scopes), 2)
    issuer = b.issuer
    nonce, = issuer.execute("SELECT proof.start_check(%s," + ROW + ",%s)",
                            (b.target, *b.scope, gen)).fetchone()
    if not nonce:
        return None
    app, secret = oauth.hubspot_credentials(b.settings, ENV)
    access = result["access_token"]
    def reply(request):
        assert request.method == "POST" and str(request.url) == URL
        form = parse_qs(request.content.decode(), strict_parsing=True)
        if form.get("token") != ["after"] or form.get("client_id") != [app]:
            pytest.fail("wrong refreshed identity", pytrace=False)
        data = dict(payload(), token="after", client_id=app, hub_id=int(ACCOUNT))
        data["signed_access_token"]["hubId"] = int(ACCOUNT)
        data.update(drift or {})
        return httpx.Response(200, json=data)
    start = monotonic()
    with httpx.Client(transport=httpx.MockTransport(reply), trust_env=False, follow_redirects=False) as mock:
        response = mock.post(URL, data=dict(client_id=app, client_secret=secret, token=access,
                                            token_type_hint="access_token"))
    if response.status_code != 200:
        return None
    data = json.loads(response.content, object_pairs_hook=_unique)
    if not _matches(data, bound, app, access):
        return None
    ttl = min(data["expires_in"], 30)*1000
    left = int(ttl - 1000*(monotonic()-start))
    return issuer.execute("SELECT proof.publish(%s," + ROW + ",%s,%s,%s,%s,%s)",
                          (b.target, *b.scope, gen, nonce, sorted(data["scopes"]), ttl, left)).fetchone()[0]


def counts(b):
    return b.audit.execute("SELECT count(expires),count(consumed_by) FROM proof.observation").fetchone()


def test_guarded_repository_interleave(monkeypatch):
    with prepared(monkeypatch) as b:
        from copy import copy
        peer = copy(b)
        winners = []
        def delayed(*args, **kwargs):
            with monkeypatch.context() as patch:
                patch.setattr(oauth, "refresh_hubspot_token", lambda *a, **kw: synthetic("after"))
                winners.append(refresh(peer, b.settings))
            return synthetic("late")
        monkeypatch.setattr(oauth, "refresh_hubspot_token", delayed)
        with pytest.raises(StalePublication):
            refresh(b, b.settings)
        assert len(winners) == 1 and peer.published > b.expected
        assert peer.current() == (peer.published, 2) and b.published is None
        for drift in (dict(hub_id=23502), dict(scopes=["crm.objects.deals.read"]),
                      dict(active=False), dict(token="before")):
            assert observe_returned(peer, winners[0], drift) is None
        assert counts(b) == (0, 0)
        marker = observe_returned(peer, winners[0])
        assert marker and counts(b) == (1, 0)
        peer.legacy = True
        oauth.store_oauth_tokens(peer, ORG, CID, synthetic("legacy"), b.settings)
        assert peer.current() is None
        assert peer.check.execute("SELECT proof.consume(%s," + ROW + ",%s,%s,%s)",
            (b.target, *b.scope, peer.published, marker, uuid4())).fetchone() == (None,)
        assert counts(b) == (1, 0)
        no_effect(b.audit)


def test_signed_confirmation_consumes_marker(monkeypatch):
    with prepared(monkeypatch) as b:
        returned = refresh(b, b.settings)
        marker = observe_returned(b, returned)
        assert marker and counts(b) == (1, 0)
        request = dict(revisionId=b.plan, playKey=PLAY, action=ACTION, confirmed=True, connectorId=CID,
                       arguments={"deal_id": DEAL, "properties": CHANGE})
        statuses = []
        for _ in range(2):
            reply = b.http.post(b.url, headers=b.member, json=request)
            assert reply.status_code == 200
            data = reply.json()
            assert data["dispatchable"] is False
            statuses.append(data["status"])
            rows = revisions(b.audit, b.goal)
            audits = b.audit.execute("""SELECT count(*) FROM audit_events WHERE action='goal.inputs_confirmed'
                AND org_id=%s AND resource_id::text=%s""", (ORG, b.goal)).fetchone()[0]
            if data["status"] == "clarification_required":
                assert data["reason"] == "Select an authorized managed connector"
                assert not b.reads and rows == [(b.plan, None)] and audits == 0
                assert counts(b) == (1, 0)
            else:
                assert len(rows) == 2 and audits == 1 and counts(b) == (1, 1)
            no_effect(b.audit)
        assert statuses == ["prepared","replayed"], (
            "NATIVE_UNJOINED: signed confirmation refused before RPC, zero new revisions, audits or uses")
