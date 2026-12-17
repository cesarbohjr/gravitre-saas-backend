"""Stage evidence remains a connection-scoped, read-only capability."""
from types import SimpleNamespace

import pytest

from app.capability_ontology.registry import get_capability
from app.connectors.hubspot_evidence import stage_catalog
from app.services import tool_service
from app.services.capability_availability import invoke_capability_with_fallback
from app.services.tool_types import ToolValidationError

CONN = "conn-hs"
HUBSPOT_PIPELINES = {"results": [
    {"id": "default", "label": "Sales Pipeline", "archived": False, "stages": [
        {"id": "appointmentscheduled", "label": "Appointment Scheduled", "displayOrder": 0,
         "metadata": {"isClosed": "false", "probability": "0.2"}},
        {"id": "qualifiedtobuy", "label": "Qualified To Buy", "displayOrder": 1,
         "metadata": {"isClosed": "false", "probability": "0.4"}},
        {"id": "closedwon", "label": "Closed Won", "displayOrder": 5,
         "metadata": {"isClosed": "true", "probability": "1.0"}},
        {"id": "closedlost", "label": "Closed Lost", "displayOrder": 6,
         "metadata": {"isClosed": "true", "probability": "0.0"}},
        {"id": "legacy", "label": "Legacy", "displayOrder": 7, "metadata": {}},  # closed state unknown
        {"id": "retired", "label": "Retired", "displayOrder": 8, "archived": True,
         "metadata": {"isClosed": "false"}},
    ]},
]}


def test_the_stage_catalog_names_identity_closed_state_and_order_without_inference():
    (pipeline,) = stage_catalog(HUBSPOT_PIPELINES)
    by_id = {s["id"]: s for s in pipeline["stages"]}
    assert pipeline["id"] == "default" and "retired" not in by_id  # archived stages are not offered
    assert by_id["appointmentscheduled"] == {"id": "appointmentscheduled", "label": "Appointment Scheduled",
                                             "is_closed": False, "order": 0}
    assert by_id["closedwon"]["is_closed"] is True and by_id["closedlost"]["is_closed"] is True
    assert by_id["legacy"]["is_closed"] is None  # no metadata: unknown, not inferred from id or label
    assert set(by_id["closedwon"]) == {"id", "label", "is_closed", "order"}  # no vendor field names


def test_the_hubspot_pipelines_read_carries_the_catalog_and_its_connection(monkeypatch):
    monkeypatch.setattr(tool_service, "_hubspot_connector_and_token", lambda ctx, params: (CONN, "token"))
    monkeypatch.setattr(tool_service, "list_deal_pipelines", lambda token: HUBSPOT_PIPELINES)
    monkeypatch.setattr(tool_service, "_hubspot_hub_id", lambda ctx, cid: None)
    out = tool_service._exec_hubspot_pipelines_list(SimpleNamespace(), {})
    assert out.success and out.data["results"] == HUBSPOT_PIPELINES["results"]
    assert out.data["stage_catalog"] == {"vendor": "hubspot", "connector_id": CONN,
                                         "pipelines": stage_catalog(HUBSPOT_PIPELINES)}



@pytest.mark.parametrize("truncated", [False, True])
def test_open_pipeline_read_retains_stage_identity_on_its_own_connection(monkeypatch, truncated):
    """The Play does not have to guess stage values or read a second account."""
    rows = [
        {"id": "1", "properties": {"pipeline": "default", "dealstage": "appointmentscheduled"}},
        {"id": "2", "properties": {"pipeline": "default", "dealstage": "qualifiedtobuy"}},
        {"id": "3", "properties": {"pipeline": "default", "dealstage": "closedlost"}},
        {"id": "4", "properties": {"pipeline": "default", "dealstage": "legacy"}},
    ]
    calls = []

    def census(token, object_type, **kwargs):
        assert token == "token" and object_type == "deals" and kwargs["max_records"] == 2000
        calls.append("census")
        return {"results": rows, "total": len(rows), "pages": 1, "truncated": truncated}

    def stages(token):
        assert token == "token"
        calls.append("stages")
        return HUBSPOT_PIPELINES

    monkeypatch.setattr(tool_service, "_hubspot_connector_and_token", lambda ctx, params: (CONN, "token"))
    monkeypatch.setattr(tool_service, "_resolve_hubspot_search", lambda *a: None)
    monkeypatch.setattr(tool_service, "hubspot_search_crm_objects_all", census)
    monkeypatch.setattr(tool_service, "list_deal_pipelines", stages)
    out = tool_service._exec_hubspot_deals_search(SimpleNamespace(), {"max_records": 2000, "open_only": True})
    assert out.success and out.connector_id == CONN
    assert out.data["results"] == rows[:2]
    assert out.data["coverage"]["complete"] is not truncated
    assert out.data["total"] == (None if truncated else 2)
    assert out.data["stage_catalog"] == {"vendor": "hubspot", "connector_id": CONN,
                                         "pipelines": stage_catalog(HUBSPOT_PIPELINES)}
    assert calls == ["census", "stages"]
    # Ordinary census does not silently acquire a new provider read or contract.
    calls.clear()
    ordinary = tool_service._exec_hubspot_deals_search(SimpleNamespace(), {"max_records": 2000})
    assert ordinary.data["results"] == rows
    assert "stage_catalog" not in ordinary.data and calls == ["census"]


def test_the_capability_is_read_only_with_hubspot_as_its_only_binding():
    cap = get_capability("crm.pipeline.stages.read")
    assert cap is not None and cap.kind == "read" and cap.chat_tool is False
    assert [(b.vendor, b.action_key, b.kind) for b in cap.bindings] == [("hubspot", "hubspot.pipelines.list", "read")]


@pytest.mark.parametrize("vendor", ["salesforce", "pipedrive"])
def test_a_crm_without_a_stage_read_binding_fails_closed(vendor):
    invoked = []
    with pytest.raises(ToolValidationError) as err:
        invoke_capability_with_fallback(
            SimpleNamespace(client=None, org_id="org-1", settings=None), "capability.crm.pipeline.stages.read",
            {"_connected_integrations": [vendor], "_capability_fallback": True},
            invoke=lambda *a: invoked.append(a))
    assert getattr(err.value, "code", "") == "CAPABILITY_UNRESOLVED" and invoked == []
