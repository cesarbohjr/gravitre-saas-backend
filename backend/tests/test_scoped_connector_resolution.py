"""Capability discovery must use the same server-bound workspace as invocation."""
from types import SimpleNamespace

from app.services import tool_registry
from app.services.capability_availability import scoped_connected_hint


def test_staging_only_queries_staging(monkeypatch):
    calls = []
    def list_connected(client, org_id, environment_name="production"):
        calls.append((client, org_id, environment_name))
        return ["hubspot"] if environment_name == "staging" else []
    monkeypatch.setattr(tool_registry, "get_tool_registry",
                        lambda: SimpleNamespace(list_connected_integrations=list_connected))
    ctx = SimpleNamespace(client=object(), org_id="test-org", environment_name="staging")
    assert scoped_connected_hint(ctx, {"environment_name": "production"}) == ["hubspot"]
    assert calls == [(ctx.client, "test-org", "staging")]


def test_empty_staging_does_not_try_production(monkeypatch):
    calls = []
    def list_connected(_client, _org_id, environment_name="production"):
        calls.append(environment_name)
        return ["hubspot"] if environment_name == "production" else []
    monkeypatch.setattr(tool_registry, "get_tool_registry",
                        lambda: SimpleNamespace(list_connected_integrations=list_connected))
    ctx = SimpleNamespace(client=object(), org_id="test-org", environment_name="staging")
    assert scoped_connected_hint(ctx, {}) == []
    assert calls == ["staging"]


def test_legacy_default_retains_production_behavior(monkeypatch):
    calls = []
    def list_connected(_client, _org_id, environment_name="production"):
        calls.append(environment_name)
        return ["hubspot"]
    monkeypatch.setattr(tool_registry, "get_tool_registry",
                        lambda: SimpleNamespace(list_connected_integrations=list_connected))
    assert scoped_connected_hint(SimpleNamespace(client=object(), org_id="test-org"), {}) == ["hubspot"]
    assert scoped_connected_hint(SimpleNamespace(client=object(), org_id="test-org", environment_name="default"), {}) == ["hubspot"]
    assert calls == ["production", "production"]
