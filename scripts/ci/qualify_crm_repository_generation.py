"""Disposable repository transport change only. No product table, permission or provider change."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from app.connectors import platform
from qualify_crm_application_rotation import (
    CID, ENV, ORG, Query, StalePublication, connect, fx, oauth, refresh, synthetic, vault,
)

pytestmark = fx.requires_pg


class GuardedRead(Query):
    """Keep the row and generation from the credential read, not the later existence query."""
    def select(self, fields):
        self.read_value = fields == "encrypted_value"
        return self

    def execute(self):
        if self.operation == "select":
            result = super().execute()
            if self.read_value and result.data:
                row, = result.data
                self.owner.bound = row["id"], row["generation"]
            return result
        # Refresh or enrichment must never insert if the old row disappeared.
        if self.operation != "update" or self.owner.bound is None:
            raise StalePublication
        identity, generation = self.owner.bound
        if dict(self.filters) != {"id": identity, "org_id": ORG}:
            raise StalePublication
        self.eq("generation", generation).eq("connector_id", CID).eq("key_name", "oauth_tokens")
        result = super().execute()
        if len(result.data) != 1:
            raise StalePublication
        self.owner.bound = identity, result.data[0]["generation"]
        return result


class Lifecycle(Query):
    def delete(self):
        self.operation = "delete"
        return self

    def execute(self):
        if self.operation != "delete":
            return super().execute()
        assert dict(self.filters) == dict(org_id=ORG, connector_id=CID, key_name="oauth_tokens")
        self.db.execute("""DELETE FROM connector_secrets WHERE org_id=%s AND connector_id=%s
                           AND key_name='oauth_tokens'""", (ORG, CID))
        return SimpleNamespace(data=[])


class Client:
    bound = None

    def __init__(self, db, query):
        self.db, self.query = db, query

    def table(self, name):
        assert name in {"connector_secrets", "organizations", "connectors"}
        # Abort before the repository attempts a residency metadata update on a pending connector.
        if name == "connectors" and self.query is GuardedRead and self.bound:
            active = self.db.execute("""SELECT 1 FROM connectors WHERE id=%s AND org_id=%s
                AND status='active' AND deleted_at IS NULL AND environment=%s""", (CID,ORG,ENV)).fetchone()
            if not active:
                raise StalePublication
        cls = self.query if name == "connector_secrets" else Query
        q = cls(self.db, name, lambda: None)
        q.owner = self
        return q


@pytest.fixture(scope="module")
def pg():
    source = (fx.MIGRATIONS / "20250204100001_in00_connectors.sql").read_text()
    table = source[source.index("CREATE TABLE public.connector_secrets"):].split(";", 1)[0] + ";"
    setup = """
        CREATE TABLE organizations(id uuid PRIMARY KEY,settings jsonb,data_region text);
        CREATE TABLE connectors(id uuid PRIMARY KEY,org_id uuid,config jsonb,status text,
          vendor text,type text,environment text,description text,sync_frequency text,docs_url text,
          deleted_at timestamptz);
        CREATE ROLE fixture_refresh_only LOGIN NOINHERIT NOBYPASSRLS;
        CREATE ROLE fixture_lifecycle LOGIN NOINHERIT NOBYPASSRLS;
        CREATE ROLE fixture_inspect LOGIN NOINHERIT NOBYPASSRLS;
    """ + table + """
        ALTER TABLE connector_secrets ADD COLUMN generation uuid NOT NULL;
        CREATE FUNCTION issue_version() RETURNS trigger LANGUAGE plpgsql
          SET search_path=pg_catalog,pg_temp AS $$
          BEGIN NEW.generation := gen_random_uuid(); RETURN NEW; END $$;
        CREATE TRIGGER version_credential BEFORE INSERT OR UPDATE ON connector_secrets
          FOR EACH ROW EXECUTE FUNCTION issue_version();
        GRANT SELECT ON organizations,connectors,connector_secrets TO fixture_refresh_only,fixture_lifecycle;
        GRANT UPDATE(encrypted_value) ON connector_secrets TO fixture_refresh_only;
        GRANT INSERT,UPDATE(encrypted_value),DELETE ON connector_secrets TO fixture_lifecycle;
        GRANT UPDATE ON connectors TO fixture_lifecycle;
        GRANT SELECT ON connector_secrets,connectors TO fixture_inspect;
    """
    with fx.pg_cluster(setup) as cluster:
        yield cluster


@pytest.fixture
def clients(pg, monkeypatch):
    with connect(pg, "postgres") as db:
        db.execute("TRUNCATE connector_secrets,organizations,connectors")
        db.execute("INSERT INTO organizations VALUES (%s,NULL,'us')", (ORG,))
        db.execute("""INSERT INTO connectors(id,org_id,config,status,environment,type,vendor)
            VALUES (%s,%s,'{"dataRegion":"us"}','active',%s,'hubspot','hubspot')""", (CID,ORG,ENV))
    with ExitStack() as stack:
        fresh = Client(stack.enter_context(connect(pg, "fixture_refresh_only")), GuardedRead)
        other = Client(stack.enter_context(connect(pg, "fixture_lifecycle")), Lifecycle)
        audit = stack.enter_context(connect(pg, "fixture_inspect"))
        audit.execute("SET default_transaction_read_only=on")
        settings = SimpleNamespace(connector_secrets_encryption_key="mock",
                                   hubspot_sandbox_client_id="fixture-app",
                                   hubspot_sandbox_client_secret="fixture-placeholder")
        vault(monkeypatch)
        oauth.store_oauth_tokens(other, ORG, CID, dict(synthetic("orig"), expires_at=1), settings)
        assert fresh.db.execute("""SELECT has_table_privilege(current_user,'connector_secrets','INSERT')
            OR has_column_privilege(current_user,'connector_secrets','generation','UPDATE')""").fetchone() == (False,)
        yield fresh, other, settings, audit


def snapshot(audit):
    return audit.execute("""SELECT id,generation,encrypted_value FROM connector_secrets
        WHERE org_id=%s AND connector_id=%s AND key_name='oauth_tokens'""", (ORG,CID)).fetchone()


def test_locked_legacy_update(clients, monkeypatch):
    fresh, other, settings, audit = clients
    initial = snapshot(audit)
    pid = fresh.db.info.backend_pid
    with ThreadPoolExecutor(1) as pool:
        with other.db.transaction():
            oauth.store_oauth_tokens(other, ORG, CID, synthetic("newer"), settings)
            assert snapshot(audit) == initial
            monkeypatch.setattr(oauth, "refresh_hubspot_token", lambda *a, **kw: synthetic("late"))
            pending = pool.submit(refresh, fresh, settings)
            limit = monotonic()+3
            while monotonic() < limit:
                if other.db.info.backend_pid in audit.execute("SELECT pg_blocking_pids(%s)", (pid,)).fetchone()[0]:
                    break
                sleep(.01)
            else:
                pytest.fail("refresh did not wait on the original credential row")
        with pytest.raises(StalePublication):
            pending.result(timeout=5)
    final = snapshot(audit)
    assert initial[0] == final[0] and initial[1] != final[1] and initial[2] != final[2]
    if oauth.load_oauth_tokens(other, CID, settings, org_id=ORG)["access_token"] != "newer":
        pytest.fail("peer credential lost", pytrace=False)


@pytest.mark.parametrize("replacement", [False, True], ids=["pending","relinked"])
def test_relink(clients, monkeypatch, replacement):
    fresh, other, settings, audit = clients
    initial = snapshot(audit)
    committed = []
    def delayed(*args, **kwargs):
        platform.mark_connector_pending_oauth(other, org_id=ORG, connector_id=CID,
                                              vendor="hubspot", environment_name=ENV)
        assert snapshot(audit) is None
        assert audit.execute("SELECT status FROM connectors WHERE id=%s", (CID,)).fetchone() == ("pending_auth",)
        if replacement:
            oauth.store_oauth_tokens(other, ORG, CID, synthetic("replacement"), settings)
            oauth.mark_connector_oauth_success(other, ORG, CID, {"hub_id": 23502},
                                               environment_name=ENV, reconnect=True)
            assert snapshot(audit)[0] != initial[0]
        committed.append(snapshot(audit))
        return synthetic("late")
    monkeypatch.setattr(oauth, "refresh_hubspot_token", delayed)
    with pytest.raises(StalePublication):
        refresh(fresh, settings)
    assert committed == [snapshot(audit)]


def test_refresh_and_enrichment(clients, monkeypatch):
    fresh, other, settings, audit = clients
    before = snapshot(audit)
    monkeypatch.setattr(oauth, "refresh_hubspot_token", lambda *a, **kw: synthetic("current"))
    seen = []
    def check(value):
        if value != "current":
            pytest.fail("wrong token at validation", pytrace=False)
        seen.append(snapshot(audit))
        return dict(hub_id=23501, app_id=82, scopes=["crm.objects.deals.read"], expires_in=3600)
    monkeypatch.setattr(oauth, "introspect_hubspot_access_token", check)
    _, error = oauth.ensure_hubspot_access_token(fresh, ORG, CID, settings, environment_name=ENV)
    assert not error and len(seen)==1
    after = snapshot(audit)
    assert len({row[1] for row in [before, *seen, after]}) == 3
    assert before[0] == seen[0][0] == after[0]
    assert fresh.bound == tuple(map(str, after[:2]))


def test_disconnect_during_enrichment(clients, monkeypatch):
    fresh, other, settings, audit = clients
    monkeypatch.setattr(oauth, "refresh_hubspot_token", lambda *a, **kw: synthetic("current"))
    def disconnect(_):
        other.db.execute("UPDATE connectors SET status='disconnected',deleted_at=now() WHERE id=%s", (CID,))
        platform.clear_connector_oauth_tokens(other, CID, org_id=ORG)
        assert snapshot(audit) is None
        return dict(hub_id=23501, app_id=82, scopes=["crm.objects.deals.read"], expires_in=3600)
    monkeypatch.setattr(oauth, "introspect_hubspot_access_token", disconnect)
    with pytest.raises(StalePublication):
        oauth.ensure_hubspot_access_token(fresh, ORG, CID, settings, environment_name=ENV)
    assert snapshot(audit) is None
