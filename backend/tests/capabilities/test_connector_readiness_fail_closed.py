"""Core M1: registered readiness uses verified executable availability, never stored status alone.

``connected_vendors`` feeds Play readiness, the Play run gate (used by Objective
execute), Objective composition and the org capability view. These cases run
the real canonical availability evaluation (``connector_availability_service``
and ``managed_health``) over stored connector rows; only the database is a
stand-in. No provider call is made: the check runs with ``force_live=False``
and any outbound HTTP would fail the test.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.capabilities.registry import connected_vendors
from app.config import Settings
from app.connectors import connection_health
from app.services.objective_capability_composer import org_context

ORG, OTHER_ORG = "org-1", "org-2"


class _Query:
    def __init__(self, rows):
        self.rows, self.filters = rows, []

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self.filters.append(lambda r, c=col, v=val: r.get(c) == v)
        return self

    def is_(self, col, val):
        self.filters.append(lambda r, c=col: r.get(c) is None if val == "null" else True)
        return self

    def in_(self, col, vals):
        self.filters.append(lambda r, c=col, v=tuple(vals): r.get(c) in v)
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, *_a):
        return self

    def execute(self):
        return SimpleNamespace(data=[r for r in self.rows if all(f(r) for f in self.filters)])


class DB:
    def __init__(self, connectors):
        self.tables = {"connectors": connectors}

    def table(self, name):
        return _Query(self.tables.get(name, []))


def _settings(nango=True) -> Settings:
    return Settings(
        app_env="dev", supabase_url="https://test.supabase.co", supabase_anon_key="anon",
        supabase_service_role_key="service", supabase_jwt_secret="jwt",
        nango_secret_key="nango-secret" if nango else "", nango_webhook_signing_key="signing" if nango else "",
    )


def _freshservice(cid="fs-1", *, status="active", org=ORG, env="production", bound=True, integration="freshservice"):
    config = {"auth_provider": "managed", "managed_integration_id": integration, "managed_connection_id": f"conn-{cid}"}
    return {"id": cid, "org_id": org, "vendor": "freshservice", "type": "freshservice", "name": "Freshservice",
            "status": status, "environment": env, "deleted_at": None, "config": config if bound else {}}


@pytest.fixture(autouse=True)
def _no_network_and_fresh_cache():
    connection_health._auth_status_cache.clear()
    with patch("httpx.Client", side_effect=AssertionError("readiness must not call a provider")):
        yield
    connection_health._auth_status_cache.clear()


def test_verified_managed_binding_is_executable():
    assert connected_vendors(DB([_freshservice()]), ORG, settings=_settings()) == {"freshservice"}


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(_freshservice(bound=False), id="config-only-active-row"),
        pytest.param(_freshservice(integration="someone-else"), id="binding-for-another-integration"),
        pytest.param(_freshservice(status="error"), id="stored-error"),
        pytest.param(_freshservice(status="disconnected"), id="disconnected-with-stale-binding"),
        pytest.param(_freshservice(status="pending_auth"), id="pending-auth"),
    ],
)
def test_active_looking_rows_without_a_verified_binding_are_not_executable(row):
    assert connected_vendors(DB([row]), ORG, settings=_settings()) == set()


def test_platform_not_configured_fails_closed_even_with_a_bound_row():
    assert connected_vendors(DB([_freshservice()]), ORG, settings=_settings(nango=False)) == set()


def test_vendor_with_no_credential_verifier_is_not_trusted_on_stored_status():
    row = {"id": "x-1", "org_id": ORG, "vendor": "acme_crm", "type": "acme_crm", "status": "active",
           "environment": "production", "deleted_at": None, "config": {}}
    assert connected_vendors(DB([row]), ORG, settings=_settings()) == set()


def test_evaluation_failure_is_not_executable():
    with patch("app.connectors.connector_availability_service.resolve_connector_auth_status",
               side_effect=RuntimeError("store unavailable")):
        assert connected_vendors(DB([_freshservice()]), ORG, settings=_settings()) == set()


def test_scoped_to_org_and_environment():
    rows = [_freshservice("fs-other", org=OTHER_ORG), _freshservice("fs-staging", env="staging")]
    assert connected_vendors(DB(rows), ORG, settings=_settings()) == set()
    assert connected_vendors(DB(rows), ORG, "staging", settings=_settings()) == {"freshservice"}


def test_objective_composition_context_uses_the_same_verdict():
    db = DB([_freshservice(bound=False)])
    with patch("app.config.get_settings", return_value=_settings()):
        assert org_context(db, ORG)["connected"] == []
    connection_health._auth_status_cache.clear()
    with patch("app.config.get_settings", return_value=_settings()):
        assert org_context(DB([_freshservice()]), ORG)["connected"] == ["freshservice"]


def test_play_readiness_and_run_gate_read_the_verified_set():
    """The Play readiness resolver and the run gate both call connected_vendors."""
    import inspect

    from app.routers import plays

    assert plays.connected_vendors is connected_vendors
    # The actual run delegates to the centralized preflight; verify the chain
    # rather than depending on the duplicated inline implementation.
    source = inspect.getsource(plays._run_play)
    preflight = inspect.getsource(plays.play_start_preflight)
    assert "bindings = play_start_preflight(" in source
    assert "connected = connected_vendors(client, org_id, environment_name)" in preflight
    assert "act_with_approval_ready" in preflight
