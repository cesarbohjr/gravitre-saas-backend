from __future__ import annotations

from types import SimpleNamespace

from app.connectors.google_analytics_oauth import (
    google_analytics_authorize_url,
    google_analytics_oauth_configured,
    google_analytics_redirect_uri,
    link_ga4_property,
    normalize_vendor,
)


def test_normalize_vendor_google_analytics():
    assert normalize_vendor("Google Analytics") == "google_analytics"
    assert normalize_vendor("ga4") == "google_analytics"


def test_google_analytics_oauth_configured():
    settings = SimpleNamespace(
        google_analytics_client_id="cid",
        google_analytics_client_secret="sec",
    )
    assert google_analytics_oauth_configured(settings) is True
    assert google_analytics_oauth_configured(SimpleNamespace(
        google_analytics_client_id="",
        google_analytics_client_secret="",
    )) is False


def test_google_analytics_redirect_and_authorize():
    settings = SimpleNamespace(api_public_url="https://api.example.com", public_app_url="")
    redirect = google_analytics_redirect_uri(settings)
    assert redirect == "https://api.example.com/api/connectors/oauth/google/callback"
    url = google_analytics_authorize_url("cid", redirect, "state123")
    assert "accounts.google.com" in url
    assert "analytics.readonly" in url
    assert "access_type=offline" in url
    assert "prompt=select_account" in url
    assert "prompt=consent" not in url


def test_link_ga4_property_sets_connected_status():
    updates: list[dict] = []

    class _FakeQuery:
        def __init__(self, client, table):
            self._client = client
            self._table = table
            self._filters = {}
            self._payload = None

        def select(self, *_a, **_k):
            return self

        def eq(self, key, value):
            self._filters[key] = value
            return self

        def limit(self, *_a, **_k):
            return self

        def update(self, payload):
            self._payload = payload
            return self

        def execute(self):
            if self._payload is not None:
                updates.append(dict(self._payload))
                return SimpleNamespace(data=[])
            return SimpleNamespace(data=[{"config": {"oauth_provider": "google_analytics"}}])

    class _FakeClient:
        def table(self, name):
            return _FakeQuery(self, name)

    link_ga4_property(
        _FakeClient(),
        "org",
        "conn",
        property_id="545453247",
        property_name="Gravitre",
        property_resource="properties/545453247",
    )
    assert updates
    assert updates[0]["status"] == "connected"
    assert updates[0]["config"]["property_id"] == "545453247"
    assert updates[0]["config"]["health"]["authStatus"] == "connected"


class _Connectors:
    """One connector row; records each update so the test can read what the callback stored."""

    def __init__(self):
        self.config: dict = {}
        self.updates: list[dict] = []
        self._update: dict | None = None

    def table(self, _name):
        return self

    def select(self, *_a, **_k):
        self._update = None
        return self

    def update(self, payload):
        self._update = payload
        return self

    def eq(self, *_a, **_k):
        return self

    def limit(self, *_a, **_k):
        return self

    def execute(self):
        if self._update is not None:
            self.updates.append(self._update)
            self.config = dict(self._update.get("config") or self.config)
            self._update = None
        return SimpleNamespace(data=[{"config": dict(self.config)}])


def _callback(monkeypatch, properties):
    """Run the registered Google sign-in completion for Analytics with Google's endpoints stubbed."""
    from app.connectors import google_analytics, google_oauth_tokens
    from app.connectors import google_vendor_oauth as vendor_oauth

    exchanged: list[dict] = []
    stored: list[dict] = []

    def token_request(*, client_id, client_secret, body):
        exchanged.append({"client_id": client_id, "client_secret": client_secret, **body})
        return {"access_token": "access-1", "refresh_token": "refresh-1", "expires_in": 3600}

    monkeypatch.setattr(google_oauth_tokens, "token_request", token_request)
    monkeypatch.setattr(vendor_oauth, "store_oauth_tokens", lambda _c, org, connector, tokens, _s: stored.append(
        {"org": org, "connector": connector, "tokens": tokens}))
    monkeypatch.setattr(vendor_oauth, "mark_connector_oauth_success", lambda *_a, **_k: None)
    monkeypatch.setattr(google_analytics, "list_ga4_properties",
                        lambda access: properties if access == "access-1" else [])
    client = _Connectors()
    settings = SimpleNamespace(google_analytics_client_id="cid", google_analytics_client_secret="sec",
                               api_public_url="https://api.example.com", public_app_url="")
    linked = vendor_oauth.complete_google_vendor_oauth_connection(
        client, "org-1", "conn-1", "google_analytics", "auth-code", settings, environment_name="production")
    return linked, exchanged, stored, client


def test_sign_in_callback_exchanges_the_code_and_links_the_only_property(monkeypatch):
    linked, exchanged, stored, client = _callback(monkeypatch, [
        {"property_id": "123", "display_name": "Site", "property_resource": "properties/123",
         "property_type": "PROPERTY_TYPE_ORDINARY"}])

    assert exchanged == [{"client_id": "cid", "client_secret": "sec", "grant_type": "authorization_code",
                          "code": "auth-code",
                          "redirect_uri": "https://api.example.com/api/connectors/oauth/google/callback"}]
    assert stored == [{"org": "org-1", "connector": "conn-1",
                       "tokens": {"access_token": "access-1", "refresh_token": "refresh-1", "expires_in": 3600}}]
    assert linked is True
    assert client.config["oauth_provider"] == "google_analytics"
    assert client.config["property_id"] == "123"
    assert client.config["property_resource"] == "properties/123"
    assert client.updates[-1]["status"] == "connected"


def test_sign_in_callback_with_several_properties_stores_tokens_and_links_none(monkeypatch):
    linked, exchanged, stored, client = _callback(monkeypatch, [
        {"property_id": "123", "property_type": "PROPERTY_TYPE_ORDINARY"},
        {"property_id": "456", "property_type": "PROPERTY_TYPE_ORDINARY"}])

    assert len(exchanged) == 1 and len(stored) == 1
    assert linked is False
    assert "property_id" not in client.config
    assert all("status" not in update for update in client.updates)


def test_sign_in_callback_without_oauth_credentials_is_refused_before_any_exchange(monkeypatch):
    import pytest

    from app.connectors import google_oauth_tokens
    from app.connectors import google_vendor_oauth as vendor_oauth

    monkeypatch.setattr(google_oauth_tokens, "token_request",
                        lambda **_k: pytest.fail("no exchange without credentials"))
    monkeypatch.setattr(vendor_oauth, "google_oauth_credentials", lambda *_a, **_k: ("", ""))
    with pytest.raises(ValueError, match="not configured"):
        vendor_oauth.complete_google_vendor_oauth_connection(
            _Connectors(), "org-1", "conn-1", "google_analytics", "auth-code", SimpleNamespace(),
            environment_name="production")


def test_the_analytics_module_keeps_no_second_sign_in_completion():
    from app.connectors import google_analytics_oauth as ga

    assert not hasattr(ga, "complete_google_analytics_oauth_connection")
