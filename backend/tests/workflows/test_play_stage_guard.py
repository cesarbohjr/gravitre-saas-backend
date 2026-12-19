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

import pytest

from app.connectors.hubspot_evidence import stage_catalog
from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.outcome_packs.manifests import growth_pipeline
from app.services.capability_availability import Block
from app.workflows import handlers
from app.workflows.binding_validation import validate_bindings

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


def _guard(properties, read, write_connector=CONN, **write):
    # The meeting read names the opportunity it evidences (development's evidence rule): the stage
    # guard is what these cases exercise, so the candidate always qualifies.
    candidate = {"vendor": "hubspot", "connector_id": CONN, "contact_id": "C-1", "baseline_deals": 0,
                 "title": OPEN["dealname"]}
    outputs = {"read-meeting-context": {"results": [{"id": "M-1"}], "opportunity_candidate": candidate}}
    if read is not None:
        outputs["read-pipeline-stages"] = read
    return handlers._analysis_selection_and_guard(ANALYZE, _answer(properties), outputs,
                                                  _write_for(write_connector=write_connector, **write))


OPEN = {"dealname": "Acme expansion", "pipeline": "default", "dealstage": "appointmentscheduled"}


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
                                                   "write": "create-opportunity",
                                                   "evidence": "read-meeting-context"}
    assert "is_closed false" in handlers._with_selection_instruction(ANALYZE)["metadata"]["task"]


@pytest.mark.parametrize(("change", "code"), [
    ({"read": "no-such-step"}, "binding.select_stage_unknown"),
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
