from types import SimpleNamespace
from unittest.mock import MagicMock
import json
from pathlib import Path
import pytest
from app.connectors.managed_health import managed_auth_status
from app.connectors.nango_registry import BUSINESS_CONNECTORS, NANGO_CONNECTOR_REGISTRY


def settings(**kw):
    return SimpleNamespace(nango_secret_key=kw.get('secret','secret'), nango_webhook_signing_key='signing', nango_api_base_url='https://api.nango.dev')


def client(row):
    c = MagicMock()
    q = c.table.return_value
    for method in ('select','eq','is_','limit'):
        getattr(q, method).return_value = q
    q.execute.return_value.data = [row] if row else []
    return c


def test_frontend_catalog_matches_canonical_registry():
    frontend = json.loads((Path(__file__).parents[3] / 'apps/web/lib/managed-connectors.json').read_text())
    by_vendor = {row['vendorKey']: row for row in frontend}
    assert len(by_vendor) == len(frontend), 'duplicate managed connector card'
    read_action_vendors = {'freshservice', 'okta'} | {row['vendor'] for row in BUSINESS_CONNECTORS}
    assert by_vendor == {
        spec.vendor: {
            'vendorKey': spec.vendor,
            'type': spec.display_name,
            'integrationId': spec.integration_id,
            'category': spec.category,
            'description': spec.description,
            'authMode': spec.auth_mode,
            'providerSupported': bool(spec.provider),
            'hasReadActions': spec.vendor in read_action_vendors,
        }
        for spec in NANGO_CONNECTOR_REGISTRY.values()
    }
    assert all(
        type(row['providerSupported']) is bool and type(row['hasReadActions']) is bool
        for row in frontend
    )


@pytest.mark.parametrize('status,config,expected', [
    ('active',{'auth_provider':'managed','managed_connection_id':'n1','managed_integration_id':'freshservice'},'connected'),
    ('pending_auth',{'auth_provider':'managed','managed_connection_id':'n1','managed_integration_id':'freshservice'},'pending_auth'),
    ('error',{'auth_provider':'managed','managed_connection_id':'n1','managed_integration_id':'freshservice'},'auth_expired'),
    ('active',{'auth_provider':'managed','managed_connection_id':'n1','managed_integration_id':'okta'},'misconfigured'),
    ('active',{'auth_provider':'managed','managed_integration_id':'freshservice'},'pending_auth'),
    ('active',{},'pending_auth'),
])
def test_managed_health_is_scoped_and_fails_closed(status,config,expected):
    c = client({'vendor':'freshservice','status':status,'config':config})
    assert managed_auth_status(c,'org1','c1',settings(),environment_name='production') == expected
    calls = c.table.return_value.eq.call_args_list
    assert any(call.args == ('org_id','org1') for call in calls)
    assert any(call.args == ('environment','production') for call in calls)


def test_missing_secret_is_not_connected():
    assert managed_auth_status(client(None),'org1','c1',settings(secret=''),environment_name='production') == 'misconfigured'


def test_remote_validation_can_recover_an_account_marked_error(monkeypatch):
    import httpx
    monkeypatch.setattr(httpx.Client, 'get', lambda self, url, **kwargs: httpx.Response(
        200, json={'connection_id': 'n1', 'provider_config_key': 'freshservice', 'errors': [], 'tags': {'organization_id': 'org1', 'connector_id': 'c1'}},
        request=httpx.Request('GET', url)))
    c = client({'vendor': 'freshservice', 'status': 'error', 'config': {
        'auth_provider': 'managed', 'managed_connection_id': 'n1', 'managed_integration_id': 'freshservice'}})
    assert managed_auth_status(c, 'org1', 'c1', settings(), environment_name='production', validate_remote=True) == 'connected'


@pytest.mark.parametrize('remote_status,body,expected', [
    (200,{'connection_id':'n1','provider_config_key':'freshservice','errors':[]},'connected'),
    (200,{'connection_id':'n1','provider_config_key':'freshservice','tags':{'organization_id':'foreign','connector_id':'c1'}},'auth_expired'),
    (200,{'connection_id':'n1','provider_config_key':'freshservice','tags':{'organization_id':'o1','connector_id':'foreign'}},'auth_expired'),
    (200,{'connection_id':'n1','provider_config_key':'okta','errors':[]},'auth_expired'),
    (200,{'connection_id':'n1','provider_config_key':'freshservice','errors':[{'type':'auth'}]},'auth_expired'),
    (200,{},'auth_expired'),
    (404,{},'auth_expired'),
    (424,{},'auth_expired'),
    (400,{},'misconfigured'),
    (429,{},'unreachable'),
    (503,{},'unreachable'),
])
def test_remote_health_uses_current_api_and_rejects_invalid_metadata(monkeypatch,remote_status,body,expected):
    import httpx
    body = {**body}
    body.setdefault("tags", {"organization_id": "o1", "connector_id": "c1"})
    captured = {}
    def get(self,url,**kwargs):
        captured.update(url=url,**kwargs)
        return httpx.Response(remote_status,json=body,request=httpx.Request('GET',url))
    monkeypatch.setattr(httpx.Client,'get',get)
    c = client({'vendor':'freshservice','status':'active','config':{'auth_provider':'managed','managed_connection_id':'n1','managed_integration_id':'freshservice'}})
    assert managed_auth_status(c,'o1','c1',settings(),environment_name='production',validate_remote=True) == expected
    assert captured['url'] == 'https://api.nango.dev/connections/n1'
    assert captured['params']['provider_config_key'] == 'freshservice'


def test_managed_types_migration_covers_registry():
    migrations = Path(__file__).parents[3] / 'supabase/migrations'
    # Provider types are extended by forward-only migrations; never rewrite history.
    migration = "\n".join(p.read_text() for p in sorted(migrations.glob("*.sql")) if "connector_type" in p.name or "nango_long_tail" in p.name)
    from app.connectors.nango_registry import BUSINESS_CONNECTORS
    business = {r["vendor"] for r in BUSINESS_CONNECTORS}
    assert len(business) == 30
    assert "'custom'" in migration
    for vendor in NANGO_CONNECTOR_REGISTRY.keys() - business:
        assert "'" + vendor + "'" in migration


def test_no_answer_at_all_is_not_a_lost_connection(monkeypatch):
    import httpx

    def get(self, url, **_kwargs):
        raise httpx.ConnectTimeout("no answer")
    monkeypatch.setattr(httpx.Client, 'get', get)
    c = client({'vendor': 'freshservice', 'status': 'active', 'config': {'auth_provider': 'managed', 'managed_connection_id': 'n1', 'managed_integration_id': 'freshservice'}})
    assert managed_auth_status(c, 'o1', 'c1', settings(), environment_name='production', validate_remote=True) == 'unreachable'
