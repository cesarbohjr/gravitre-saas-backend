"""Tests for expanded assistant tools (STA-148)."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.config import Settings
from app.services import assistant_tools as tools_module


def _settings(**overrides) -> Settings:
    base = dict(
        app_env="dev",
        supabase_url="https://test.supabase.co",
        supabase_anon_key="anon-test",
        supabase_service_role_key="service-role-test",
        supabase_jwt_secret="jwt-secret-test",
        openai_api_key="sk-test-openai",
    )
    base.update(overrides)
    return Settings(**base)


@pytest.mark.asyncio
async def test_search_web_without_api_key():
    output = await tools_module.tool_search_web("latest AI news", _settings())
    assert output["totalResults"] == 0
    assert "not enabled" in output["error"].lower()


@pytest.mark.asyncio
async def test_search_web_parses_tavily_response():
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "results": [
            {"title": "Example", "url": "https://example.com", "content": "Snippet text"},
        ]
    }

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_response)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    with patch("app.services.web_research.httpx.AsyncClient", return_value=mock_client):
        output = await tools_module.tool_search_web(
            "latest AI news",
            _settings(tavily_api_key="tvly-test", internet_research_enabled=True),
        )

    assert output["totalResults"] == 1
    assert output["results"][0]["title"] == "Example"


def test_workflow_runs_applies_status_filter(monkeypatch):
    client = MagicMock()
    query = MagicMock()
    query.select.return_value = query
    query.eq.return_value = query
    query.in_.return_value = query
    query.order.return_value = query
    query.limit.return_value = query
    query.execute.return_value = MagicMock(data=[])
    client.table.return_value = query
    monkeypatch.setattr(tools_module, "get_supabase_client", lambda _s: client)

    tools_module.tool_workflow_runs("org-1", _settings(), status_filter="failed")

    assert query.eq.call_args_list[0][0] == ("org_id", "org-1")
    query.in_.assert_called_once_with("status", ["failed", "partial_success"])  # A partly done run also failed.
    tools_module.tool_workflow_runs("org-1", _settings(), status_filter="running")
    assert any(call.args == ("status", "running") for call in query.eq.call_args_list)


def test_analytics_returns_snapshot_counts(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(tools_module, "get_supabase_client", lambda _s: client)
    monkeypatch.setattr(
        tools_module,
        "get_org_context_service",
        lambda: MagicMock(
            get_snapshot=lambda *_a, **_k: {
                "orgName": "Acme",
                "counts": {"agents": 2, "workflows": 3},
                "connectedIntegrations": ["hubspot"],
                "alerts": [],
            }
        ),
    )
    client.table.return_value.select.return_value.eq.return_value.gte.return_value.execute.return_value = MagicMock(
        data=[{"status": "completed"}, {"status": "failed"}]
    )

    output = tools_module.tool_analytics("org-1", _settings(), user_id="user-1")

    assert output["orgName"] == "Acme"
    assert output["last7Days"]["totalRuns"] == 2
    assert output["last7Days"]["statusBreakdown"]["failed"] == 1


def test_create_workflow_inserts_draft(monkeypatch):
    client = MagicMock()
    insert_builder = MagicMock()
    insert_builder.execute.return_value = MagicMock(
        data=[
            {
                "id": "wf-1",
                "org_id": "org-1",
                "name": "Weekly pipeline review automation",
                "status": "draft",
                "created_by": "user-1",
                "definition": {"schema_version": "2025.1", "steps": []},
            }
        ]
    )
    table = MagicMock()
    table.insert.return_value = insert_builder
    upsert_builder = MagicMock()
    upsert_builder.execute.return_value = MagicMock(data=[{"id": "wf-1"}])
    table.upsert.return_value = upsert_builder
    client.table.return_value = table
    monkeypatch.setattr(tools_module, "get_supabase_client", lambda _s: client)
    monkeypatch.setattr("app.workflows.audit.write_audit_event", MagicMock())

    output = tools_module.tool_create_workflow(
        "org-1",
        "Weekly pipeline review automation",
        _settings(),
        user_id="user-1",
    )

    assert output["id"] == "wf-1"
    assert output["status"] == "draft"
    payload = table.insert.call_args[0][0]
    assert payload["org_id"] == "org-1"
    assert payload["status"] == "draft"


def test_tool_create_workflow_duplicate_name_emits_failed_audit(monkeypatch: pytest.MonkeyPatch):
    client = MagicMock()
    insert_builder = MagicMock()
    insert_builder.execute.side_effect = Exception(
        "{'message': 'duplicate key value violates unique constraint idx_workflow_defs_org_name_version', "
        "'code': '23505'}"
    )
    table = MagicMock()
    table.insert.return_value = insert_builder
    client.table.return_value = table
    monkeypatch.setattr(tools_module, "get_supabase_client", lambda _s: client)
    audit = MagicMock()
    monkeypatch.setattr("app.workflows.audit.write_audit_event", audit)

    output = tools_module.tool_create_workflow(
        "org-1",
        "PartD P1 live gate create verification 2026-07-12",
        _settings(),
        user_id="user-1",
    )

    assert "already exists" in output["error"]
    actions = [c.kwargs.get("action") for c in audit.call_args_list]
    assert "tool.invoke.requested" in actions
    assert "tool.invoke.failed" in actions
    failed = next(c for c in audit.call_args_list if c.kwargs.get("action") == "tool.invoke.failed")
    assert failed.kwargs["metadata"]["error"] == "duplicate_name"



@pytest.mark.asyncio
async def test_run_assistant_tools_skips_unknown_ids():
    results = await tools_module.run_assistant_tools(
        ["unknown_tool", "connector_status"],
        "org-1",
        "hello",
        _settings(),
    )
    assert len(results) == 1
    assert results[0]["name"] == "connector_status"
    assert results[0]["displayName"] == "getConnectorStatus"


def test_tool_connector_status_uses_production_environment(monkeypatch: pytest.MonkeyPatch):
    seen: list[str] = []

    def _list_availability(_client, _org_id, _settings, *, environment_name="production", force_live=False, action_key=None):
        seen.append(environment_name)
        if environment_name == "production":
            return [
                {
                    "connector_id": "c-hubspot",
                    "name": "HubSpot",
                    "vendor": "hubspot",
                    "type": "hubspot",
                    "display_status": "connected",
                    "status": "connected",
                    "connected": True,
                    "auth_status": "connected",
                    "execution_available": True,
                    "source_of_truth": "connector_availability_service",
                }
            ]
        return []

    monkeypatch.setattr(
        "app.connectors.connector_availability_service.list_connector_availability",
        _list_availability,
    )
    monkeypatch.setattr(tools_module, "get_supabase_client", lambda _s: MagicMock())

    output = tools_module.tool_connector_status("org-1", _settings())
    assert seen == ["production"]
    assert output["connectors"][0]["vendor"] == "hubspot"
    assert output["connectors"][0]["status"] == "connected"
    assert output["connectors"][0]["connected"] is True


def test_tool_connector_status_prefers_live_auth_over_stale_error(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "app.connectors.connector_availability_service.list_connector_availability",
        lambda *_args, **_kwargs: [
            {
                "connector_id": "c-hubspot",
                "name": "HubSpot",
                "vendor": "hubspot",
                "display_status": "connected",
                "status": "connected",
                "connected": True,
                "auth_status": "connected",
                "raw_status": "error",
                "execution_available": True,
                "source_of_truth": "connector_availability_service",
            }
        ],
    )
    monkeypatch.setattr(tools_module, "get_supabase_client", lambda _s: MagicMock())

    output = tools_module.tool_connector_status("org-1", _settings())
    connector = output["connectors"][0]
    assert connector["status"] == "connected"
    assert connector["connected"] is True
    assert connector["auth_status"] == "connected"
    assert connector["raw_status"] == "error"
