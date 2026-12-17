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

# This is an analysis-boundary test, not a signed-in mutation or sandbox proof.
def test_pipeline_progression_stage_proposal_is_bound_to_the_researched_record(monkeypatch):
    from app.workflows.handlers import _analysis_selection_and_guard
    from app.outcome_packs.manifests import growth_pipeline
    import copy
    import json

    # Pull the actual Play declaration; a forgotten manifest binding must fail.
    plays = growth_pipeline.PLAYS
    play = next(p for p in plays if p["key"] == "pipeline-progression")
    step = next(s for s in play["workflow_steps"] if s["id"] == "pipeline-progression-analyze")
    assert step["metadata"]["select_stage"]["record"] == "deal_id"
    rows = [
        {"id": "1", "properties": {"pipeline": "default", "dealstage": "appointmentscheduled"}},
        {"id": "2", "properties": {"pipeline": "default", "dealstage": "closedlost"}},
        {"id": "3", "properties": {"pipeline": "default", "dealstage": "qualifiedtobuy"}},
    ]
    monkeypatch.setattr(tool_service, "_hubspot_connector_and_token", lambda ctx, params: (CONN, "token"))
    monkeypatch.setattr(tool_service, "_resolve_hubspot_search", lambda *a: None)
    monkeypatch.setattr(tool_service, "hubspot_search_crm_objects_all",
                        lambda *a, **k: {"results": rows, "total": len(rows), "pages": 1, "truncated": False})
    monkeypatch.setattr(tool_service, "list_deal_pipelines", lambda token: HUBSPOT_PIPELINES)
    read = tool_service._exec_hubspot_deals_search(SimpleNamespace(), {"max_records": 2000, "open_only": True}).to_step_output()
    read["record_read_source"] = {"connector_id": CONN}

    def select(properties, *, evidence=read, record="1", connector=CONN, vendors=None):
        result = {"answer": json.dumps({"deal_id": record, "properties": properties})}
        return _analysis_selection_and_guard(step, result, {"read-pipeline": evidence},
                    lambda _: {"vendor": "hubspot", "vendors": vendors or ["hubspot"], "connector_id": connector})

    stage = {"dealstage": "qualifiedtobuy"}
    selection, guard = select(stage)
    assert selection == {"deal_id": "1", "properties": stage} and guard["verdict"] == "accepted"
    for properties in ({"dealstage": "invented"}, {"dealstage": "closedwon"},
                       {"dealstage": "legacy"}, {"dealstage": "appointmentscheduled"},
                       {"dealstage": "qualifiedtobuy", "amount": "100"},
                       {"pipeline": "other"}, {"dealstage": " qualifiedtobuy "}, {"dealstage": ["qualifiedtobuy"]}):
        selection, guard = select(properties)
        assert "properties" not in selection and guard["verdict"] != "accepted"
    assert "properties" not in select(stage, record="2")[0]
    assert "properties" not in select({"dealstage": "appointmentscheduled"}, record="3")[0]
    assert "properties" not in select(stage, connector="another")[0]
    assert "properties" not in select(stage, vendors=["hubspot", "salesforce"])[0]
    for variant in ("partial", "missing_catalog", "duplicate_record", "foreign_source", "duplicate_pipeline"):
        bad = copy.deepcopy(read)
        if variant == "partial":
            bad["coverage"]["complete"] = False
        elif variant == "missing_catalog":
            bad.pop("stage_catalog")
        elif variant == "duplicate_record":
            bad["results"] *= 2
        elif variant == "foreign_source":
            bad["record_read_source"]["connector_id"] = "another"
        elif variant == "duplicate_pipeline":
            bad["stage_catalog"]["pipelines"] *= 2
        assert "properties" not in select(stage, evidence=bad)[0], variant
    # Non-stage proposals keep the pre-existing provider-specific contract, with
    # no fabricated stage-guard success.
    selection, guard = select({"hs_next_step": "Confirm requirements"})
    assert selection["properties"] == {"hs_next_step": "Confirm requirements"}
    assert guard["verdict"] == "not_applicable"
