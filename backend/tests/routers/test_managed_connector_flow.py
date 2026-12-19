from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock
import hashlib, hmac, json
import pytest
from fastapi import FastAPI
from httpx import AsyncClient, ASGITransport
from app.routers import managed_connector_auth as routes
from app.auth.dependencies import require_admin, require_org_member, get_environment_context
from app.config import get_settings


class Query:
    def __init__(self, store): self.store, self.filters, self.change, self.new = store, [], None, None
    def select(self, *args): return self
    def eq(self, key, value): self.filters.append((key,value)); return self
    def is_(self, key, value): self.filters.append((key,None)); return self
    def limit(self, *args): return self
    def update(self, value): self.change = value; return self
    def insert(self, value): self.new = value; return self
    def execute(self):
        if self.new:
            row = {**self.new, 'id':'new-connector', 'deleted_at':None}; self.store.append(row)
            return SimpleNamespace(data=[deepcopy(row)])
        def stored_value(row, key):
            if "->>" not in key:
                return row.get(key)
            value = row.get("config", {}).get(key.split("->>")[1])
            # PostgREST's JSON text extraction serializes JSON booleans.
            return str(value).lower() if isinstance(value, bool) else value
        rows = [row for row in self.store if all(stored_value(row, k) == v for k, v in self.filters)]
        if self.change:
            for row in rows: row.update(deepcopy(self.change))
        return SimpleNamespace(data=deepcopy(rows))


def row(**kwargs):
    return {'id':'c1','org_id':'o1','vendor':'front','type':'front','name':'desk',
            'status':'active','environment':'production','deleted_at':None,
            'config':{'auth_provider':'managed','managed_integration_id':'front',
                      'managed_connection_id':'n1','instance_url':'https://example.front.com'},**kwargs}


@pytest.fixture
def flow(monkeypatch):
    monkeypatch.setattr("app.connectors.nango_client.scoped_connection", lambda *a, **kw: {})
    from app.connectors import managed_setup
    from app.connectors.nango_registry import NANGO_CONNECTOR_REGISTRY, NANGO_FALLBACK_REGISTRY
    inventory = [{"key": s.integration_id, "provider": s.provider, "missing_fields": []}
                 for s in (*NANGO_CONNECTOR_REGISTRY.values(), *NANGO_FALLBACK_REGISTRY.values())]
    monkeypatch.setattr(managed_setup, "integration_inventory", lambda *a, **kw: inventory)
    store = [row()]
    settings = SimpleNamespace(nango_secret_key='secret',nango_webhook_signing_key='signing',
                               supabase_url='https://example.supabase.co',supabase_service_role_key='service')
    client = SimpleNamespace(table=lambda _: Query(store))
    monkeypatch.setattr(routes,'create_client',lambda *a: client)
    session = MagicMock(return_value={'token':'short-lived','expires_at':'tomorrow'})
    monkeypatch.setattr(routes,'create_connect_session',session)
    monkeypatch.setattr(routes,'write_audit_event',lambda *a,**kw: None)
    app = FastAPI(); app.include_router(routes.router)
    app.dependency_overrides[require_admin] = lambda: ({'user_id':'u1'},'o1')
    app.dependency_overrides[require_org_member] = lambda: ({'user_id':'u1'},'o1','admin')
    app.dependency_overrides[get_environment_context] = lambda: 'production'
    app.dependency_overrides[get_settings] = lambda: settings
    return app,store,settings,session


async def post_webhook(client,payload):
    raw = json.dumps(payload).encode()
    signature = hmac.new(b'signing',raw,hashlib.sha256).hexdigest()
    return await client.post('/api/connectors/managed-auth/webhook/nango',content=raw,
                             headers={'X-Nango-Hmac-Sha256':signature})


@pytest.mark.asyncio
async def test_reconnect_preserves_config_and_requires_current_webhook(flow):
    app,store,_,session = flow
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as client:
        response = await client.post('/api/connectors/managed-auth/front/session',json={'name':'desk','connectorId':'c1'})
        assert response.status_code == 200
        attempt = response.json()['attemptId']
        assert session.call_args.kwargs['connection_id'] == 'n1'
        assert store[0]['config']['instance_url'] == 'https://example.front.com'
        assert store[0]['config']['managed_connection_id'] == 'n1'
        assert store[0]['status'] == 'active'
        status = (await client.get('/api/connectors/managed-auth/c1/status')).json()
        assert status.get('confirmedAttemptId') != attempt
        payload = {'type':'auth','success':True,'operation':'override','connectionId':'n1','providerConfigKey':'front',
                   'tags':{'organization_id':'o1','connector_id':'c1','auth_attempt_id':'stale'}}
        assert (await post_webhook(client,payload)).status_code == 409
        payload['tags']['auth_attempt_id'] = attempt
        assert (await post_webhook(client,payload)).status_code == 200
        status = (await client.get('/api/connectors/managed-auth/c1/status')).json()
        assert status['connected'] and status['confirmedAttemptId'] == attempt
        assert 'connectionId' not in status and 'sessionToken' not in status


@pytest.mark.asyncio
@pytest.mark.parametrize('field,value',[('org_id','o2'),('environment','staging'),('vendor','okta')])
async def test_reconnect_and_status_cannot_cross_scope(flow,field,value):
    app,store,_,session = flow; store[0][field] = value
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as client:
        response = await client.post('/api/connectors/managed-auth/front/session',json={'name':'desk','connectorId':'c1'})
        assert response.status_code in {400,404}
        if field != 'vendor':
            assert (await client.get('/api/connectors/managed-auth/c1/status')).status_code == 404
    session.assert_not_called()


@pytest.mark.asyncio
async def test_missing_signing_key_blocks_session_before_mutation(flow):
    app,store,settings,session = flow; settings.nango_webhook_signing_key = ''
    before = deepcopy(store)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as client:
        response = await client.post('/api/connectors/managed-auth/front/session',json={'name':'desk','connectorId':'c1'})
        assert response.status_code == 503
    assert store == before; session.assert_not_called()


@pytest.mark.asyncio
async def test_foreign_remote_account_cannot_start_reconnect(flow, monkeypatch):
    app, store, _, session = flow
    def reject(*args, **kwargs):
        assert kwargs["org_id"] == "o1" and kwargs["connector_id"] == "c1"
        raise ValueError("ownership mismatch")
    monkeypatch.setattr("app.connectors.nango_client.scoped_connection", reject)
    before = deepcopy(store)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        response = await client.post('/api/connectors/managed-auth/front/session', json={'name': 'desk', 'connectorId': 'c1'})
    assert response.status_code == 502 and store == before
    session.assert_not_called()


@pytest.mark.asyncio
async def test_new_session_never_reuses_staging_row(flow):
    app,store,_,session = flow; store[0]['environment'] = 'staging'
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as client:
        response = await client.post('/api/connectors/managed-auth/front/session',json={'name':'desk'})
        assert response.status_code == 200
        assert response.json()['connectorId'] != 'c1'
    assert store[0]['environment'] == 'staging'
    assert store[1]['environment'] == 'production'
    assert session.call_args.kwargs['connection_id'] is None


@pytest.mark.asyncio
async def test_signed_webhook_cannot_activate_native_or_wrong_integration(flow):
    app,store,_,_ = flow
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as client:
        payload = {'type':'auth','success':True,'operation':'creation','connectionId':'n2','providerConfigKey':'okta',
                   'tags':{'organization_id':'o1','connector_id':'c1'}}
        assert (await post_webhook(client,payload)).status_code == 400
        store[0]['config']['auth_provider'] = 'native'
        payload['providerConfigKey'] = 'front'
        assert (await post_webhook(client,payload)).status_code == 400
        assert (await post_webhook(client,[])).status_code == 400


@pytest.mark.asyncio
async def test_catalog_exposes_only_registered_action_support(flow):
    app,_,_,_ = flow
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as client:
        result = (await client.get('/api/connectors/managed-auth/catalog')).json()
    assert result['configured']
    providers = {r['vendor']:r for r in result['connectors']}
    from app.connectors.nango_registry import NANGO_CONNECTOR_REGISTRY, NANGO_FALLBACK_REGISTRY
    assert set(providers) == set(NANGO_CONNECTOR_REGISTRY) | set(NANGO_FALLBACK_REGISTRY)
    assert len(providers['freshservice']['actions']) == 4
    assert len(providers['okta']['actions']) == 6
    assert 'okta.users.suspend' in providers['okta']['actions']
    assert providers['halo_psa']['support'] == 'authorization_only'


@pytest.mark.asyncio
async def test_missing_provider_setup_does_not_mutate_or_start_session(flow,monkeypatch):
    from app.connectors import managed_setup
    monkeypatch.setattr(managed_setup,'integration_inventory',lambda *a,**kw: [])
    app,store,_,session=flow
    before=deepcopy(store)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as client:
        result=await client.post('/api/connectors/managed-auth/front/session',json={'name':'desk','connectorId':'c1'})
    assert result.status_code==503 and store==before
    session.assert_not_called()


@pytest.mark.asyncio
async def test_non_oauth_cannot_create_session_even_with_ready_credentials(flow):
    app, store, _, session = flow
    before = deepcopy(store)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        response = await client.post('/api/connectors/managed-auth/gong/session', json={'name': 'calls'})
        # Freshservice uses Nango's hosted credential entry, but only with a valid subdomain.
        missing = await client.post('/api/connectors/managed-auth/freshservice/session', json={'name': 'desk'})
    assert response.status_code == 503 and store == before
    assert 'Sign-in authorization is not available' in response.text
    assert missing.status_code == 400 and store == before
    session.assert_not_called()


@pytest.mark.asyncio
async def test_headless_account_settings_are_validated_before_any_mutation(flow):
    app, store, _, session = flow
    before = deepcopy(store)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        invalid = await client.post('/api/connectors/managed-auth/okta/session', json={'name': 'identity', 'connectionConfig': {'subdomain': 'https://attacker.com'}})
        assert invalid.status_code == 400 and store == before
        session.assert_not_called()
        result = await client.post('/api/connectors/managed-auth/okta/session', json={'name': 'identity', 'connectionConfig': {'subdomain': 'acme'}})
    assert result.status_code == 200
    assert result.json()['integrationId'] == 'okta'
    assert result.json()['reconnect'] is False
    assert result.json()['connectionConfig'] == {'subdomain': 'acme'}


@pytest.mark.asyncio
async def test_native_reconnect_keeps_native_auth_until_signed_confirmation(flow):
    app,store,_,session=flow
    store[0].update(vendor='slack',type='slack',config={'auth_type':'oauth','slack_team_id':'T1'})
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as client:
        result=await client.post('/api/connectors/managed-auth/slack/session',json={'name':'desk','connectorId':'c1'})
        assert result.status_code==200
        assert store[0]['config'].get('auth_provider')!='managed'
        assert store[0]['status']=='active' and store[0]['config']['slack_team_id']=='T1'
        assert session.call_args.kwargs['connection_id'] is None
        payload={'type':'auth','success':True,'operation':'creation','connectionId':'managed-slack','providerConfigKey':'gravitre-slack',
                 'tags':{'organization_id':'o1','connector_id':'c1','auth_attempt_id':result.json()['attemptId']}}
        assert (await post_webhook(client,payload)).status_code==200
        assert store[0]['config']['auth_provider']=='managed'
        assert store[0]['config']['slack_team_id']=='T1'


@pytest.mark.asyncio
async def test_business_connector_custom_kind_has_exact_vendor_and_scoped_activation(flow):
    app,store,_,_=flow
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as client:
        result=await client.post('/api/connectors/managed-auth/aircall/session',json={'name':'Community'})
        assert result.status_code==200
        created=store[-1]
        assert created['type']=='custom' and created['vendor']=='aircall' and created['environment']=='production'
        assert created['status']=='pending_auth'
        payload={'type':'auth','success':True,'operation':'creation','connectionId':'community','providerConfigKey':'aircall',
                 'tags':{'organization_id':'o1','connector_id':created['id'],'auth_attempt_id':result.json()['attemptId']}}
        assert (await post_webhook(client,payload)).status_code==200
        assert store[-1]['status']=='active'


@pytest.mark.asyncio
async def test_reconnect_pending_identity_and_replayed_callback_are_non_destructive(flow, monkeypatch):
    app, store, _, _ = flow
    audit = MagicMock()
    monkeypatch.setattr(routes, "write_audit_event", audit)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/connectors/managed-auth/front/session", json={"name": "desk", "connectorId": "c1"})
        assert response.status_code == 200
        attempt = response.json()["attemptId"]
        assert store[0]["config"]["managed_integration_id"] == "front"
        assert store[0]["config"]["managed_connection_id"] == "n1"
        assert store[0]["config"]["managed_auth_pending_integration_id"] == "front"
        assert store[0]["config"]["managed_auth_pending_connection_id"] == "n1"
        payload = {"type": "auth", "success": True, "operation": "override", "connectionId": "wrong",
                   "providerConfigKey": "front", "tags": {"organization_id": "o1", "connector_id": "c1",
                                                          "auth_attempt_id": attempt}}
        assert (await post_webhook(client, payload)).status_code == 409
        assert store[0]["config"]["managed_connection_id"] == "n1"
        payload["connectionId"] = "n1"
        assert (await post_webhook(client, payload)).status_code == 200
        confirmed = deepcopy(store)
        audit_count = audit.call_count
        assert (await post_webhook(client, payload)).status_code == 200
        assert store == confirmed and audit.call_count == audit_count
        payload["connectionId"] = "different"
        assert (await post_webhook(client, payload)).status_code == 409
        assert store == confirmed and audit.call_count == audit_count


@pytest.mark.asyncio
async def test_freshservice_pending_account_only_pins_on_signed_confirmation(flow):
    app, store, _, session = flow
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/connectors/managed-auth/freshservice/session",
                                     json={"name": "fresh desk", "connectionConfig": {"subdomain": "acme"}})
        assert response.status_code == 200
        connector_id = response.json()["connectorId"]
        attempt = response.json()["attemptId"]
        created = store[-1]
        assert "freshservice_subdomain" not in created["config"]
        assert created["config"]["managed_auth_pending_connection_config"] == {"subdomain": "acme"}
        assert session.call_args.kwargs["integration_ids"] == ["freshservice"]
        payload = {"type": "auth", "success": True, "operation": "creation", "connectionId": "n-fresh",
                   "providerConfigKey": "freshservice", "tags": {"organization_id": "o1",
                   "connector_id": connector_id, "auth_attempt_id": attempt}}
        assert (await post_webhook(client, payload)).status_code == 200
        assert created["config"]["freshservice_subdomain"] == "acme"
        assert "managed_auth_pending_connection_config" not in created["config"]
        before = deepcopy(store)
        wrong = await client.post("/api/connectors/managed-auth/freshservice/session",
                                  json={"name": "fresh desk", "connectorId": connector_id,
                                        "connectionConfig": {"subdomain": "another"}})
        assert wrong.status_code == 400
        assert store == before


@pytest.mark.asyncio
async def test_signed_webhook_without_current_attempt_cannot_rebind_existing_connection(flow):
    app, store, _, _ = flow
    before = deepcopy(store)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        payload = {"type": "auth", "success": True, "operation": "override", "connectionId": "different",
                   "providerConfigKey": "front", "tags": {"organization_id": "o1", "connector_id": "c1"}}
        assert (await post_webhook(client, payload)).status_code == 409
    assert store == before


@pytest.mark.asyncio
async def test_reconnect_start_cannot_overwrite_concurrent_confirmation(flow, monkeypatch):
    app, store, _, session = flow
    store[0]["config"].update(managed_auth_attempt_id="prior", managed_auth_pending=True)

    def confirm_during_scope_check(*args, **kwargs):
        store[0]["config"].update(managed_auth_pending=False, managed_auth_confirmed_attempt_id="prior")
        return {}

    monkeypatch.setattr("app.connectors.nango_client.scoped_connection", confirm_during_scope_check)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/connectors/managed-auth/front/session",
                                     json={"name": "desk", "connectorId": "c1"})
    assert response.status_code == 409
    assert store[0]["config"]["managed_auth_pending"] is False
    assert store[0]["config"]["managed_auth_confirmed_attempt_id"] == "prior"
    session.assert_not_called()


# --- CH-65: opt-in managed OAuth for Ahrefs, Linear, GitLab and Meta Marketing ---
CH65_APPROVED = [("ahrefs", "gravitre-ahrefs"), ("linear", "gravitre-linear"),
                 ("gitlab", "gravitre-gitlab"), ("meta_marketing", "gravitre-meta-marketing")]
CH65_HELD = ["bamboohr", "greenhouse", "paypal", "shopify"]


@pytest.mark.asyncio
@pytest.mark.parametrize("vendor,integration", CH65_APPROVED)
async def test_ch65_native_account_switches_only_on_current_signed_confirmation(flow, vendor, integration):
    app, store, _, session = flow
    store[0].update(vendor=vendor, type=vendor, config={"auth_type": "oauth", "instance_url": "https://keep.example"})
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        result = await client.post(f"/api/connectors/managed-auth/{vendor}/session",
                                   json={"name": "desk", "connectorId": "c1"})
        assert result.status_code == 200
        attempt = result.json()["attemptId"]
        assert result.json()["integrationId"] == integration
        # The session is bound to the signed-in user, organization, connector and attempt.
        bound = session.call_args.kwargs
        assert (bound["end_user_id"], bound["organization_id"], bound["connector_id"]) == ("u1", "o1", "c1")
        assert bound["integration_ids"] == [integration] and bound["attempt_id"] == attempt
        assert bound["connection_id"] is None
        # Starting a session never routes the native account through managed auth.
        assert store[0]["config"].get("auth_provider") != "managed"
        assert "managed_connection_id" not in store[0]["config"]
        payload = {"type": "auth", "success": True, "operation": "creation", "connectionId": "managed-1",
                   "providerConfigKey": integration,
                   "tags": {"organization_id": "o1", "connector_id": "c1", "auth_attempt_id": attempt}}
        before = deepcopy(store)

        def variant(**tags):
            return {**payload, "tags": {**payload["tags"], **tags}}

        # State mismatch, another organization, another connector, another integration.
        assert (await post_webhook(client, variant(auth_attempt_id="stale"))).status_code == 409
        assert (await post_webhook(client, variant(auth_attempt_id=""))).status_code == 409
        assert (await post_webhook(client, variant(organization_id="o2"))).status_code == 404
        assert (await post_webhook(client, variant(connector_id="c2"))).status_code == 404
        assert (await post_webhook(client, {**payload, "providerConfigKey": "gravitre-slack"})).status_code == 400
        assert (await post_webhook(client, {**payload, "providerConfigKey": "front"})).status_code == 400
        # An unsigned or wrongly signed delivery is refused.
        raw = json.dumps(payload).encode()
        unsigned = await client.post("/api/connectors/managed-auth/webhook/nango", content=raw)
        forged = await client.post("/api/connectors/managed-auth/webhook/nango", content=raw,
                                   headers={"X-Nango-Hmac-Sha256": hmac.new(b"wrong", raw, hashlib.sha256).hexdigest()})
        assert unsigned.status_code == 401 and forged.status_code == 401
        assert store == before

        assert (await post_webhook(client, payload)).status_code == 200
        config = store[0]["config"]
        assert config["auth_provider"] == "managed" and config["managed_integration_id"] == integration
        assert config["managed_connection_id"] == "managed-1"
        assert config["instance_url"] == "https://keep.example"
        status = (await client.get("/api/connectors/managed-auth/c1/status")).json()
        assert status["connected"] and status["confirmedAttemptId"] == attempt
        assert set(status) == {"connected", "status", "confirmedAttemptId"}  # no token or connection id


@pytest.mark.asyncio
@pytest.mark.parametrize("vendor,integration", CH65_APPROVED)
@pytest.mark.parametrize("field,value", [("org_id", "o2"), ("environment", "staging"), ("vendor", "okta")])
async def test_ch65_session_cannot_cross_organization_environment_or_vendor(flow, vendor, integration, field, value):
    app, store, _, session = flow
    store[0].update(vendor=vendor, type=vendor, config={"auth_type": "oauth"})
    store[0][field] = value
    before = deepcopy(store)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        result = await client.post(f"/api/connectors/managed-auth/{vendor}/session",
                                   json={"name": "desk", "connectorId": "c1"})
    assert result.status_code in {400, 404}
    assert store == before
    session.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("vendor,integration", CH65_APPROVED)
async def test_ch65_missing_credentials_present_as_not_configured_and_never_half_connect(
        flow, monkeypatch, vendor, integration):
    app, store, settings, session = flow
    store[0].update(vendor=vendor, type=vendor, config={"auth_type": "oauth"})
    before = deepcopy(store)
    from app.connectors import managed_setup
    full = managed_setup.integration_inventory()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        async def start():
            return await client.post(f"/api/connectors/managed-auth/{vendor}/session",
                                     json={"name": "desk", "connectorId": "c1"})

        # Provider client credentials missing or incomplete in the managed-auth project.
        for inventory in (
            [r for r in full if r["key"] != integration],
            [({**r, "missing_fields": ["oauth_client_secret"]} if r["key"] == integration else r) for r in full],
            [({**r, "provider": "unrelated"} if r["key"] == integration else r) for r in full],
        ):
            monkeypatch.setattr(managed_setup, "integration_inventory", lambda *a, _i=inventory, **kw: _i)
            assert (await start()).status_code == 503
            catalog = (await client.get("/api/connectors/managed-auth/catalog")).json()
            entry = next(r for r in catalog["connectors"] if r["vendor"] == vendor)
            assert entry["available"] is False and entry["setupReason"]
        # Platform credentials missing altogether.
        monkeypatch.setattr(managed_setup, "integration_inventory", lambda *a, **kw: full)
        for attribute in ("nango_secret_key", "nango_webhook_signing_key"):
            original = getattr(settings, attribute)
            setattr(settings, attribute, "")
            response = await start()
            assert response.status_code == 503
            assert response.json()["detail"]["code"] == "MANAGED_AUTH_NOT_CONFIGURED"
            catalog = (await client.get("/api/connectors/managed-auth/catalog")).json()
            assert catalog["configured"] is False
            entry = next(r for r in catalog["connectors"] if r["vendor"] == vendor)
            assert (entry["available"], entry["setupReason"]) == (False, "platform_not_configured")
            setattr(settings, attribute, original)
    assert store == before
    session.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("vendor", CH65_HELD)
async def test_ch65_held_connectors_cannot_start_managed_authorization(flow, vendor):
    app, store, _, session = flow
    store[0].update(vendor=vendor, type=vendor, config={"auth_type": "api_key", "subdomain": "acme"})
    before = deepcopy(store)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for body in ({"name": "desk", "connectorId": "c1"}, {"name": "new"},
                     {"name": "new", "connectionConfig": {"subdomain": "acme"}}):
            result = await client.post(f"/api/connectors/managed-auth/{vendor}/session", json=body)
            assert result.status_code == 400 and result.json()["detail"] == "Unsupported connector"
        catalog = (await client.get("/api/connectors/managed-auth/catalog")).json()
        assert vendor not in {r["vendor"] for r in catalog["connectors"]}
        assert not any(a.startswith(vendor + ".") for r in catalog["connectors"] for a in r["actions"])
        # A signed webhook cannot mark a held connector as managed either.
        payload = {"type": "auth", "success": True, "operation": "creation", "connectionId": "n9",
                   "providerConfigKey": f"gravitre-{vendor}",
                   "tags": {"organization_id": "o1", "connector_id": "c1", "auth_attempt_id": "any"}}
        assert (await post_webhook(client, payload)).status_code == 400
    assert store == before
    session.assert_not_called()


@pytest.mark.asyncio
async def test_ch65_sentry_hostname_is_an_exact_allow_list_before_any_mutation(flow):
    app, store, _, session = flow
    before = deepcopy(store)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for hostname in (None, "", "https://sentry.io", "http://sentry.io", "sentry.io.attacker.example",
                         "evil-sentry.io", "attacker.sentry.io", "SENTRY.IO", "sentry.io:443", "127.0.0.1"):
            body = {"name": "errors"} if hostname is None else {"name": "errors", "connectionConfig": {"hostname": hostname}}
            result = await client.post("/api/connectors/managed-auth/sentry/session", json=body)
            assert result.status_code == 400, hostname
        assert store == before
        session.assert_not_called()
        result = await client.post("/api/connectors/managed-auth/sentry/session",
                                   json={"name": "errors", "connectionConfig": {"hostname": "de.sentry.io"}})
    assert result.status_code == 200
    assert result.json()["connectionConfig"] == {"hostname": "de.sentry.io"}
    assert store[-1]["config"]["managed_auth_pending_connection_config"] == {"hostname": "de.sentry.io"}
