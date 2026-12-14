"""Meeting to Opportunity: the proposed stage must be one this run's stage read lists as open.

Owner decisions (#638 7686472659, 7686605693). The Play reads the authorized CRM pipeline through
``crm.pipeline.stages.read`` before its analysis. The Play declares the guard (``select_stage``). The
guard reads only the read's vendor-neutral ``stage_catalog`` and accepts a stage only when that read,
on the connection the write resolves to, lists it as open in the pipeline the analysis named.
Anything else drops the selection, and the approval gate is not offered: nothing is approved or
written. The approval seal, dispatcher and verifier are unchanged.

Disposable: the provider transport is stubbed and the model's answer is a fixed string. No live CRM,
credentials or managed data.
"""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.capability_ontology.registry import get_capability
from app.connectors.hubspot_evidence import stage_catalog
from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.outcome_packs.manifests import growth_pipeline
from app.services import tool_service
from app.services.capability_availability import Block, invoke_capability_with_fallback
from app.services.tool_types import NormalizedResult, ToolValidationError
from app.workflows import handlers
from app.workflows.binding_validation import validate_bindings
from app.workflows.constants import RUN_STATUS_AWAITING_APPROVAL, RUN_STATUS_FAILED
from app.workflows.definition_resolver import _overlay_step_bindings_onto_graph_nodes
from app.workflows.execution_engine import execute_workflow_graph
from app.workflows.registry import get_handler

CONN = "conn-hs"
PLAY = next(p for p in growth_pipeline.PLAYS if p["key"] == "meeting-to-opportunity")
ANALYZE = next(s for s in PLAY["workflow_steps"] if s["id"] == "meeting-to-opportunity-analyze")

# HubSpot's GET /crm/v3/pipelines/deals shape: string booleans, displayOrder, archived flags.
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
RENEWALS = {"id": "renewals", "label": "Renewals", "archived": False, "stages": [
    {"id": "9100", "label": "Renewal open", "displayOrder": 0, "metadata": {"isClosed": "false"}}]}


def _read(payload=None, connector=CONN, vendor="hubspot"):
    payload = HUBSPOT_PIPELINES if payload is None else payload
    return {**payload, "stage_catalog": {"vendor": vendor, "connector_id": connector,
                                         "pipelines": stage_catalog(payload)}}


def _answer(properties):
    return {"answer": f"Proposed opportunity.\n{json.dumps({'properties': properties})}"}


def _write_for(connected=("hubspot",), plan_vendors=None, write_connector=CONN, blocks=()):
    """The guard's write resolver over the real ``_write_resolution``: the Play's own write step config,
    the connected CRMs, the plan's preferred vendor and the environment connection per vendor."""
    configs = {s["id"]: s["config"] for s in PLAY["workflow_steps"] if s.get("config")}

    def resolve(step_id):
        if step_id not in configs:
            return {"reason": "write_step_missing"}
        return handlers._write_resolution(configs[step_id], connected=list(connected), blocks=list(blocks),
                                          plan_vendors=plan_vendors or {},
                                          connector_for=lambda v: write_connector if v == "hubspot" else f"conn-{v}")
    return resolve


def _meeting(connector=CONN, title="Acme expansion"):
    return {"results": [{"id": "700"}], "opportunity_candidate": {
        "meeting_id": "700", "contact_id": "123", "title": title, "connector_id": connector,
        "vendor": "hubspot", "baseline_deals": 0}}


def _guard(properties, read, write_connector=CONN, **write):
    outputs = {"read-meeting-context": _meeting()}
    if read is not None:
        outputs["read-pipeline-stages"] = read
    return handlers._analysis_selection_and_guard(ANALYZE, _answer(properties), outputs,
                                                  _write_for(write_connector=write_connector, **write))


OPEN = {"dealname": "Acme expansion", "pipeline": "default", "dealstage": "appointmentscheduled"}


# --- the vendor-neutral read -------------------------------------------------------------------------------------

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


# --- the guard: only an open stage from this run's read, on the write's connection ------------------------------

def test_an_authorized_open_stage_is_kept():
    selection, guard = _guard(OPEN, _read())
    assert selection == {"properties": OPEN}
    assert guard == {"field": "properties", "read": "read-pipeline-stages", "verdict": "accepted",
                     "connector_id": CONN, "pipeline": "default", "stage": "appointmentscheduled"}


@pytest.mark.parametrize(("write", "verdict"), [
    # HubSpot and Salesforce connected, the create steered to Salesforce: a HubSpot stage is refused.
    ({"connected": ("hubspot", "salesforce"), "plan_vendors": {"crm.deal.create": "salesforce"}},
     "write_other_vendor"),
    # Both connected and no preference: the write is ambiguous, so nothing is guessed.
    ({"connected": ("hubspot", "salesforce")}, "write_unresolved"),
    # Preferring HubSpot, but a capability write may fall back to Salesforce: refused.
    ({"connected": ("hubspot", "salesforce"), "plan_vendors": {"crm.deal.create": "hubspot"}},
     "write_other_vendor"),
    # Only Salesforce can take the write (HubSpot not connected for it): refused.
    ({"connected": ("salesforce",)}, "write_other_vendor"),
    # No CRM can take the write.
    ({"connected": ()}, "write_unresolved"),
])
def test_the_write_must_resolve_to_the_stage_read_s_vendor_and_connection(write, verdict):
    selection, guard = _guard(OPEN, _read(), **write)
    assert guard["verdict"] == verdict and guard["write_step"] == "create-opportunity"
    assert "properties" not in selection


def test_a_guard_naming_a_write_step_the_run_does_not_have_refuses():
    step = {**ANALYZE, "metadata": {**ANALYZE["metadata"],
                                    "select_stage": {**ANALYZE["metadata"]["select_stage"], "write": "nope"}}}
    outputs = {"read-pipeline-stages": _read()}
    selection, guard = handlers._analysis_selection_and_guard(step, _answer(OPEN), outputs, _write_for())
    assert guard["verdict"] == "write_step_missing" and "properties" not in selection


def test_the_write_resolution_follows_the_dispatch_rules():
    config = next(s["config"] for s in PLAY["workflow_steps"] if s["id"] == "create-opportunity")
    one = handlers._write_resolution(config, connected=["hubspot"], blocks=[], plan_vendors={},
                                     connector_for=lambda v: CONN)
    assert one == {"vendor": "hubspot", "vendors": ["hubspot"], "connector_id": CONN}
    blocked = Block(vendor="salesforce", action="*", state="plan_limit", reason=None, expires_at=None)
    only_hs = handlers._write_resolution(config, connected=["hubspot", "salesforce"], blocks=[blocked],
                                         plan_vendors={}, connector_for=lambda v: CONN)
    assert only_hs["vendor"] == "hubspot" and only_hs["vendors"] == ["hubspot"]  # a blocked vendor is not tried
    pinned = handlers._write_resolution({**config, "params": {"connector_id": "conn-pinned"}}, connected=["hubspot"],
                                        blocks=[], plan_vendors={}, connector_for=lambda v: CONN)
    assert pinned["connector_id"] == "conn-pinned"
    concrete = handlers._write_resolution({"action": "hubspot.deals.create"}, connected=[], blocks=[],
                                          plan_vendors={}, connector_for=lambda v: CONN)
    assert concrete == {"vendor": "hubspot", "vendors": ["hubspot"], "connector_id": CONN}


def test_the_runtime_resolver_reads_the_write_step_from_the_run_s_definition(monkeypatch):
    definition = definition_with_sequential_graph(PLAY["workflow_steps"])
    monkeypatch.setattr("app.services.canvas_write_gate.load_run_for_write_gate",
                        lambda *_a: {"definition_snapshot": definition})
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    registry = SimpleNamespace(list_connected_integrations=lambda *_a, **_k: ["hubspot", "salesforce"])
    monkeypatch.setattr("app.services.tool_registry.get_tool_registry", lambda: registry)
    monkeypatch.setattr("app.connectors.repository.get_connector_by_type",
                        lambda _c, _o, vendor, environment_name=None: {"id": f"conn-{vendor}"})
    ctx = SimpleNamespace(client=object(), org_id="org-1", run_id="run-1", environment_name="production",
                          parameters={"play": {"capability_vendors": {"crm.deal.create": "salesforce"}}})
    resolve = handlers._run_write_resolver(ctx)
    assert resolve("create-opportunity")["vendor"] == "salesforce"
    assert resolve("no-such-step") == {"reason": "write_step_missing"}
    monkeypatch.setattr("app.services.capability_availability.load_blocks",
                        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("unreadable")))
    assert resolve("create-opportunity") == {"reason": "write_unresolved"}  # refusals unreadable: refuse


@pytest.mark.parametrize(("properties", "read", "write_connector", "verdict"), [
    ({**OPEN, "dealstage": "closedwon"}, _read(), CONN, "stage_closed"),
    ({**OPEN, "dealstage": "closedlost"}, _read(), CONN, "stage_closed"),
    ({**OPEN, "dealstage": "legacy"}, _read(), CONN, "stage_open_state_unknown"),
    ({**OPEN, "dealstage": "retired"}, _read(), CONN, "stage_not_in_pipeline"),       # archived
    ({**OPEN, "dealstage": "contractsent"}, _read(), CONN, "stage_not_in_pipeline"),  # never read
    ({k: v for k, v in OPEN.items() if k != "dealstage"}, _read(), CONN, "stage_missing"),
    ({**OPEN, "dealstage": "9100"},                                                   # another pipeline's stage
     _read({"results": [*HUBSPOT_PIPELINES["results"], RENEWALS]}), CONN, "stage_not_in_pipeline"),
    ({**OPEN, "pipeline": "renewals"}, _read(), CONN, "pipeline_not_read"),
    ({k: v for k, v in OPEN.items() if k != "pipeline"}, _read(), CONN, "pipeline_missing"),   # never defaulted
    ({k: v for k, v in OPEN.items() if k != "pipeline"},
     _read({"results": [*HUBSPOT_PIPELINES["results"], RENEWALS]}), CONN, "pipeline_ambiguous"),
    (OPEN, None, CONN, "stage_read_missing"),                                         # no read in this run
    (OPEN, {"results": []}, CONN, "stage_read_missing"),                              # no vendor-neutral catalog
    (OPEN, _read({"results": []}), CONN, "no_pipelines"),
    (OPEN, _read(connector="conn-other"), CONN, "stage_read_other_connection"),
    (OPEN, _read(), None, "stage_read_other_connection"),                             # no write connection
    (OPEN, _read(connector=""), CONN, "stage_read_connection_unknown"),
])
def test_anything_but_an_open_stage_read_on_the_write_s_connection_drops_the_selection(
        properties, read, write_connector, verdict):
    selection, guard = _guard(properties, read, write_connector)
    assert guard["verdict"] == verdict
    assert "properties" not in selection  # unresolved: the gate is not offered


def test_a_misdeclared_guard_refuses_rather_than_passing():
    step = {**ANALYZE, "metadata": {**ANALYZE["metadata"], "select_stage": {"field": "properties", "read": "x"}}}
    selection, guard = handlers._analysis_selection_and_guard(step, _answer(OPEN), {"x": _read()}, _write_for())
    assert guard["verdict"] == "guard_misdeclared" and "properties" not in selection


def test_a_play_without_a_declared_guard_is_unchanged():
    step = {**ANALYZE, "metadata": {k: v for k, v in ANALYZE["metadata"].items() if k != "select_stage"}}
    selection, guard = handlers._analysis_selection_and_guard(step, _answer({"dealstage": "closedwon"}), {}, None)
    assert guard is None and selection == {"properties": {"dealstage": "closedwon"}}


def test_the_play_declares_the_guard_and_the_read_runs_before_the_analysis():
    ids = [s["id"] for s in PLAY["workflow_steps"]]
    assert ids.index("read-pipeline-stages") < ids.index("meeting-to-opportunity-analyze") \
        < ids.index("approve-opportunity") < ids.index("create-opportunity")
    read = PLAY["workflow_steps"][ids.index("read-pipeline-stages")]
    assert read["config"]["action"] == "capability.crm.pipeline.stages.read" and read["config"]["require_records"]
    assert ANALYZE["metadata"]["select_stage"] == {"field": "properties", "pipeline": "pipeline",
                                                   "stage": "dealstage", "read": "read-pipeline-stages",
                                                   "write": "create-opportunity", "evidence": "read-meeting-context"}
    assert "is_closed false" in handlers._with_selection_instruction(ANALYZE)["metadata"]["task"]


@pytest.mark.parametrize(("change", "code"), [
    ({"read": "no-such-step"}, "binding.select_stage_unknown"),
    ({"evidence": "no-such-step"}, "binding.select_stage_evidence_not_upstream"),
    ({"read": "create-opportunity"}, "binding.select_stage_not_upstream"),
    ({"stage": ""}, "binding.select_stage_incomplete"),
    ({"write": ""}, "binding.select_stage_incomplete"),
    ({"write": "no-such-step"}, "binding.select_stage_write_unknown"),
    ({"write": "read-pipeline-stages"}, "binding.select_stage_write_not_downstream"),
])
def test_a_guard_naming_no_earlier_read_is_refused_at_save(change, code):
    steps = [dict(s) for s in PLAY["workflow_steps"]]
    for s in steps:
        if s["id"] == ANALYZE["id"]:
            s["metadata"] = {**s["metadata"], "select_stage": {**s["metadata"]["select_stage"], **change}}
    result = validate_bindings(definition_with_sequential_graph(steps))
    assert code in {e.code for e in result.errors}


# --- through the real runtime: refused before the approval gate, or offered with the approved stage -------------

_RUNTIME = "app.workflows.execution_engine_runtime"


@pytest.fixture
def run(monkeypatch):
    def go(properties, *, vendor="hubspot", pipelines=None, read_connector=CONN, write_connector=CONN,
           connected=None, plan_vendors=None):
        connected = list(connected or [vendor])
        calls, ran = [], []

        def runtime_handler(step_type):
            real = get_handler(step_type)

            class Recording:
                supports_execute = True

                def execute(self, context):
                    ran.append(context.step_id)
                    if step_type == "agent":  # the model's answer is fixed; selection and guard are the real code
                        step_def = handlers._step_def_from_config(context.config or {})
                        selection, guard = handlers._analysis_selection_and_guard(
                            step_def, _answer(properties), context.step_outputs,
                            _write_for(connected, plan_vendors, write_connector))
                        return {"summary": "analysis", "selection": selection, "selection_guard": guard}
                    return real.execute(context)

            return Recording()

        def concrete(_ctx, action, _params):
            calls.append(action)
            if action == "hubspot.pipelines.list":
                return NormalizedResult(success=True, action=action, data=_read(pipelines, connector=read_connector))
            return NormalizedResult(success=False, action=action, error_code="unexpected", error_message=action)

        def provider(_ctx, action, params, **_k):
            if action == "capability.crm.meeting.read":  # the meeting evidence is not under test here
                calls.append(action)
                return SimpleNamespace(success=True, action=action,
                                       to_step_output=lambda: _meeting())
            if str(action).startswith("capability."):
                return invoke_capability_with_fallback(
                    SimpleNamespace(client=None, org_id="org-1", settings=None), action,
                    {**params, "_connected_integrations": connected}, invoke=concrete)
            calls.append(action)  # anything else would be the write
            return SimpleNamespace(success=True, action=action, to_step_output=dict)

        monkeypatch.setattr(handlers, "_invoke_canvas_registered_tool", provider)
        monkeypatch.setattr(handlers, "_enforce_canvas_write_authority", lambda _ctx: None)
        monkeypatch.setattr("app.services.action_selection_gate.gate_workflow_invoke",
                            lambda *, action, args: action)
        monkeypatch.setattr(handlers, "_attach_step_verification", lambda _c, _a, _p, _r, snapshot: snapshot)
        for name, value in {
            "get_handler": runtime_handler,
            "enforce_interrupt": lambda *a, **k: None,
            "resolve_active_branch": lambda _o: None,
            "should_skip_for_branch": lambda *a, **k: False,
            "create_step": lambda **kw: {"id": f"row-{kw['step_index']}-{kw['step_id']}"},
            "claim_pending_step": lambda *a, **k: None,
            "set_step_running": lambda *a, **k: None,
            "update_step": lambda *a, **k: None,
            "emit_execute_step_completed": lambda *a, **k: None,
            "emit_execute_step_failed": lambda *a, **k: None,
            "write_audit_event": lambda *a, **k: None,
            "get_run_with_steps": lambda *a, **k: {"steps": []},
            "update_run": lambda *a, **k: None,
            "merge_run_parameters": lambda *a, **k: {},
            "try_transition_run": lambda *a, **k: True,
        }.items():
            monkeypatch.setattr(f"{_RUNTIME}.{name}", value)
        monkeypatch.setattr("app.services.execution_outcome.finalize_execution_outcome", lambda *a, **k: None)
        definition = definition_with_sequential_graph(PLAY["workflow_steps"])
        nodes = _overlay_step_bindings_onto_graph_nodes(definition["graph"]["nodes"], definition["steps"])
        status, _, errors, _ = execute_workflow_graph(
            MagicMock(), "org-1", "user-1", "run-1", nodes, definition["graph"]["edges"], {},
            MagicMock())
        return status, errors, calls, ran

    return go


def test_runtime_an_authorized_open_stage_reaches_the_approval_gate_and_nothing_is_written(run):
    status, errors, calls, ran = run(OPEN)
    assert status == RUN_STATUS_AWAITING_APPROVAL, errors
    assert calls == ["capability.crm.meeting.read", "hubspot.pipelines.list"]  # reads only
    assert "create-opportunity" not in ran


@pytest.mark.parametrize(("properties", "kwargs"), [
    ({k: v for k, v in OPEN.items() if k != "dealstage"}, {}),                     # missing stage
    ({**OPEN, "dealstage": "closedwon"}, {}),                                      # closed stage
    ({**OPEN, "dealstage": "9100"}, {"pipelines": {"results": [*HUBSPOT_PIPELINES["results"], RENEWALS]}}),
    ({**OPEN, "pipeline": "renewals"}, {}),                                        # pipeline not read
    (OPEN, {"read_connector": "conn-other"}),                                      # read on another connection
    (OPEN, {"connected": ["hubspot", "salesforce"],                                # write steered to Salesforce
            "plan_vendors": {"crm.deal.create": "salesforce"}}),
])
def test_runtime_a_refused_stage_stops_before_the_approval_gate(run, properties, kwargs):
    status, errors, calls, ran = run(properties, **kwargs)
    assert status == RUN_STATUS_FAILED
    assert any("nothing was written" in e or "not offered" in e for e in errors), errors
    assert calls == ["capability.crm.meeting.read", "hubspot.pipelines.list"]
    assert "create-opportunity" not in ran


@pytest.mark.parametrize("pipelines", [{"results": []}])
def test_runtime_an_empty_stage_read_stops_at_the_read(run, pipelines):
    status, errors, _calls, ran = run(OPEN, pipelines=pipelines)
    assert status == RUN_STATUS_FAILED and any("returned no records" in e for e in errors), errors
    assert ran[-1] == "read-pipeline-stages" and "meeting-to-opportunity-analyze" not in ran


@pytest.mark.parametrize("vendor", ["salesforce", "pipedrive"])
def test_runtime_a_crm_without_a_stage_read_stops_at_the_read(run, vendor):
    status, errors, calls, ran = run(OPEN, vendor=vendor)
    assert status == RUN_STATUS_FAILED and any("could not be resolved" in e for e in errors), errors
    assert ran[-1] == "read-pipeline-stages" and calls == ["capability.crm.meeting.read"]



@pytest.mark.parametrize("alter", ["missing", "different_connection", "different_title", "extra_amount", "existing_deal"])
def test_opportunity_requires_bound_meeting_evidence_at_the_stage_gate(alter):
    source = _meeting()
    chosen = dict(OPEN)
    if alter == "missing":
        source = {}
    elif alter == "different_connection":
        source = _meeting(connector="foreign")
    elif alter == "different_title":
        chosen["dealname"] = "Different from CRM meeting"
    elif alter == "extra_amount":
        chosen["amount"] = 100000
    else:
        source["opportunity_candidate"]["baseline_deals"] = 1
    selection, guard = handlers._analysis_selection_and_guard(
        ANALYZE, _answer(chosen),
        {"read-meeting-context": source, "read-pipeline-stages": _read()}, _write_for())
    assert guard["verdict"] in {"opportunity_evidence_unqualified", "opportunity_payload_differs_from_evidence"}
    assert "properties" not in selection


def test_preview_uses_exact_contact_from_the_read_not_ambient_input():
    from app.services.gate_write_seal import exact_write_arguments

    create = next(s for s in PLAY["workflow_steps"] if s["id"] == "create-opportunity")
    outputs = {"read-meeting-context": _meeting(), "meeting-to-opportunity-analyze": {
        "selection": {"properties": OPEN}}}
    args = exact_write_arguments(create["config"], {"CONTACT_ID": "999", "contact_id": "888"}, outputs)
    assert args == {"properties": OPEN, "contact_id": "123", "connector_id": CONN}
    assert exact_write_arguments(create["config"], {"CONTACT_ID": "999"},
                                 {"meeting-to-opportunity-analyze": outputs["meeting-to-opportunity-analyze"]}) is None
    assert PLAY["runtime_inputs"] == []
