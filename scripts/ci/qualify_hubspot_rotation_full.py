"""Application overlay on full disposable PG17 + actual loopback PostgREST. No CRM calls."""
import os
from types import SimpleNamespace
from time import sleep
from uuid import uuid4

import httpx
import psycopg
import pytest
from postgrest.exceptions import APIError
from supabase import create_client

from app.connectors import hubspot_oauth as oauth, platform, repository
from msp_local_config import local_stack_config, local_database_url


def db():
    assert os.environ["APP_ENV"] == "test" and os.environ.get("MSP_LOCAL_CONFIG")
    conn = psycopg.connect(local_database_url(), autocommit=True)
    assert conn.info.server_version // 10000 == 17
    return conn


def client():
    cfg = local_stack_config()
    assert cfg["API_URL"] == "http://127.0.0.1:54321"
    return create_client(cfg["API_URL"], cfg["SERVICE_ROLE_KEY"])


def synthetic(label):
    return oauth._token_payload_from_response(dict(access_token=label, refresh_token="mock-rotation",
                                                    expires_in=3600))


class Case:
    def state(self):
        with db() as reader:
            reader.execute("SET default_transaction_read_only=on")
            return reader.execute("""SELECT c.status,c.hs_link,s.id,s.hs_generation,s.hs_compare,
                s.encrypted_value FROM connectors c LEFT JOIN connector_secrets s ON s.connector_id=c.id
                AND s.org_id=c.org_id AND s.key_name='oauth_tokens' WHERE c.org_id=%s AND c.id=%s""",
                (self.org, self.cid)).fetchone()

    def load(self):
        return oauth.load_oauth_tokens(client(), self.cid, self.settings, org_id=self.org)

    def refresh(self, connection):
        return oauth.refresh_hubspot_tokens_if_needed(connection, self.org, self.cid,
            self.settings, environment_name="staging")

    def connect(self, label):
        self.current = label
        oauth.complete_hubspot_oauth_connection(self.peer, self.org, self.cid, "fixture", self.settings,
                                               environment_name="staging", reconnect=True)

    def pending(self):
        platform.mark_connector_pending_oauth(self.peer, org_id=self.org, connector_id=self.cid,
                                              vendor="hubspot", environment_name="staging")

    def disable(self):
        self.peer.table("connectors").update(dict(status="disconnected", deleted_at="2026-12-01T00:00:00Z")
            ).eq("org_id", self.org).eq("id", self.cid).execute()


def verify_value(data, expected):
    if not data or data.get("access_token") != expected:
        pytest.fail("unexpected fixture reference", pytrace=False)


@pytest.fixture
def case(monkeypatch):
    c = Case()
    c.org = str(uuid4())
    c.app, c.peer = client(), client()
    c.settings = SimpleNamespace(connector_secrets_encryption_key="synthetic",
                                 hubspot_sandbox_client_id="fixture-app",
                                 hubspot_sandbox_client_secret="fixture-placeholder")
    with db() as setup:
        setup.execute("INSERT INTO organizations(id,name,slug,status) VALUES (%s,'Test',%s,'active')",
                      (c.org, "crm-"+uuid4().hex[:10]))
        assert setup.execute("""SELECT NOT has_table_privilege('authenticated','connector_secrets','UPDATE')
            AND has_table_privilege('service_role','connector_secrets','UPDATE')""").fetchone() == (True,)
    # Only random references may reach SQL. Even the synthetic values stay in memory.
    values = {}
    def put(value, _):
        ref = str(uuid4())
        values[ref] = value
        return ref
    monkeypatch.setattr(repository, "encrypt_secret", put)
    monkeypatch.setattr(repository, "decrypt_secret", lambda ref, _: values[ref])
    monkeypatch.setattr(oauth, "hubspot_redirect_uri", lambda *_: "http://127.0.0.1/")
    monkeypatch.setattr(oauth, "exchange_hubspot_code", lambda *a, **kw: synthetic(c.current))
    monkeypatch.setattr(oauth, "introspect_hubspot_access_token", lambda value: dict(
        hub_id=23501, app_id=82, scopes=["crm.objects.deals.read"], expires_in=1 if value=="old" else 1800))
    monkeypatch.setattr("app.services.hubspot_trigger_service.on_hubspot_connector_connected", lambda *_: None)
    monkeypatch.setattr(oauth, "refresh_hubspot_token", lambda *a, **kw: synthetic("winner"))
    c.cid, _, _ = platform.prepare_oauth_connector(c.app, org_id=c.org, vendor="hubspot",
        name="CRM rotation", environment_name="staging")
    c.connect("old")
    assert c.state()[0] == "active" and c.state()[3]
    verify_value(c.load(), "old")
    return c


def test_existing_writer_preserves_winner(case, monkeypatch):
    before = case.state()
    deliveries = []
    committed = []
    def delayed(*args, **kwargs):
        deliveries.append(1)
        with monkeypatch.context() as p:
            p.setattr(oauth, "refresh_hubspot_token", lambda *a, **kw: synthetic("winner"))
            won, error = case.refresh(case.peer)
            assert error is None
            verify_value(won, "winner")
            committed.append(case.state())
        return synthetic("late")
    monkeypatch.setattr(oauth, "refresh_hubspot_token", delayed)
    result, error = case.refresh(case.app)
    assert error is None and deliveries == [1]
    verify_value(result, "winner")
    verify_value(case.load(), "winner")
    after = case.state()
    assert committed == [after] and after[:3] == before[:3]
    assert after[3] != before[3] and after[4] is None and after[5] != before[5]


def test_old_writer_last(case):
    result, error = case.refresh(case.app)
    assert not error
    verify_value(result, "winner")
    after = case.state()
    with pytest.raises(APIError) as denied:
        repository.set_secret(case.peer, case.org, case.cid, "oauth_tokens", "local-only", case.settings)
    assert denied.value.code == "P7410"
    assert case.state() == after
    verify_value(case.load(), "winner")
    repository.set_secret(case.peer, case.org, case.cid, "unrelated", "local-only", case.settings)
    assert case.state() == after


@pytest.mark.parametrize("mode", ["relink", "pending", "disconnect", "failed_clear", "relink_failed_clear"])
def test_link_race(case, mode, monkeypatch):
    before = case.state()
    committed = []
    def delayed(*args, **kwargs):
        def failed(*a, **kw):
            raise RuntimeError("synthetic cleanup failure")
        with monkeypatch.context() as p:
            if "failed_clear" in mode:
                # Exercise the actual best-effort branch, without writing credential content.
                table = case.peer.table
                p.setattr(case.peer, "table", lambda name: failed() if name=="connector_secrets" else table(name))
            if mode in ("relink", "pending", "relink_failed_clear"):
                case.pending()
            else:
                case.disable()
                platform.clear_connector_oauth_tokens(case.peer, case.cid, org_id=case.org)
        if mode in ("relink", "relink_failed_clear"):
            case.connect("replacement")
        committed.append(case.state())
        return synthetic("late")
    monkeypatch.setattr(oauth, "refresh_hubspot_token", delayed)
    result, error = case.refresh(case.app)
    assert error and not result
    after = case.state()
    assert committed == [after] and before[1] != after[1]
    if mode.startswith("relink"):
        verify_value(case.load(), "replacement")
        assert after[3] != before[3]
        assert (after[2] == before[2]) == (mode=="relink_failed_clear")
    elif mode=="failed_clear":
        assert after[2:] == before[2:] and after[1] is None
        assert oauth._snapshot(client(), case.org, case.cid, "staging", case.settings) == (None,None)
    else:
        assert after[2] is None


def test_enrich_returned_generation(case, monkeypatch):
    before = case.state()
    seen = []
    def inspect(value):
        if value != "winner":
            pytest.fail("unexpected observation input", pytrace=False)
        seen.append(case.state())
        return dict(hub_id=23501, scopes=["crm.objects.deals.read"], expires_in=1800)
    monkeypatch.setattr(oauth, "introspect_hubspot_access_token", inspect)
    value, error = oauth.ensure_hubspot_access_token(case.app, case.org, case.cid, case.settings,
                                                    environment_name="staging", expected_deal_hub="23501")
    assert not error and len(seen)==1
    verify_value({"access_token":value}, "winner")
    after = case.state()
    assert before[:3] == seen[0][:3] == after[:3]
    assert len({before[3],seen[0][3],after[3]}) == 3
    assert case.load()["scopes"] == ["crm.objects.deals.read"]


def test_stale_enrichment(case, monkeypatch):
    committed = []
    original = oauth.introspect_hubspot_access_token
    def delayed(value):
        with monkeypatch.context() as p:
            p.setattr(oauth, "introspect_hubspot_access_token", original)
            case.pending()
            case.connect("replacement")
        committed.append(case.state())
        return dict(hub_id=23501, scopes=["crm.objects.deals.read"], expires_in=1800)
    monkeypatch.setattr(oauth, "introspect_hubspot_access_token", delayed)
    value, error = oauth.ensure_hubspot_access_token(case.app, case.org, case.cid, case.settings,
                                                    environment_name="staging")
    assert not value and error and committed == [case.state()]
    verify_value(case.load(), "replacement")


def test_refresh_failure_after_rotation(case, monkeypatch):
    committed = []
    def delayed(*args, **kwargs):
        with monkeypatch.context() as p:
            p.setattr(oauth, "refresh_hubspot_token", lambda *a, **kw: synthetic("winner"))
            case.refresh(case.peer)
        committed.append(case.state())
        raise httpx.ReadTimeout("fixture")
    monkeypatch.setattr(oauth, "refresh_hubspot_token", delayed)
    result, error = case.refresh(case.app)
    assert not error and committed == [case.state()]
    verify_value(result, "winner")
    verify_value(case.load(), "winner")
