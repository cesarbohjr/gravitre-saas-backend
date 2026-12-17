"""Exercise the installed Play graph up to the approval gate with disposable provider responses."""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

from tests.workflows.terminal_outcome_fixture import acknowledge_test_terminal

import pytest

from app.connectors.hubspot_evidence import stage_catalog
from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.outcome_packs.manifests import growth_pipeline
from app.services.capability_availability import invoke_capability_with_fallback
from app.services.tool_types import NormalizedResult
from app.workflows import handlers
from app.workflows.constants import RUN_STATUS_AWAITING_APPROVAL, RUN_STATUS_FAILED
from app.workflows.definition_resolver import _overlay_step_bindings_onto_graph_nodes
from app.workflows.execution_engine import execute_workflow_graph
from app.workflows.registry import get_handler
from tests.connectors.test_pipeline_stage_evidence import CONN, HUBSPOT_PIPELINES

PLAY = next(p for p in growth_pipeline.PLAYS if p["key"] == "meeting-to-opportunity")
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


OPEN = {"dealname": "Acme expansion", "pipeline": "default", "dealstage": "appointmentscheduled"}


_RUNTIME = "app.workflows.execution_engine_runtime"


@pytest.fixture
def run(monkeypatch):
    def go(properties, *, vendor="hubspot", pipelines=None, read_connector=CONN, write_connector=CONN,
           connected=None, plan_vendors=None, journal_ok=True):
        connected = list(connected or [vendor])
        calls, ran = [], []
        claimed = {}
        client = MagicMock()

        def create_step_row(**kw):
            row_id = f"row-{kw['step_index']}-{kw['step_id']}"
            claimed[row_id] = kw['step_id']
            return {"id": row_id}

        def rpc(name, args):
            if name != "journal_graph_dispatch":
                return MagicMock()
            assert args["p_run_id"] == "run-1" and args["p_org_id"] == "org-1"
            step_uuid = args["p_step_uuid"]
            assert step_uuid in claimed
            checkpoint = {**args["p_checkpoint"], "journal_step_uuid": step_uuid,
                          "journal_step_id": claimed[step_uuid]}
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={
                "accepted": journal_ok, "checkpoint": checkpoint,
            }))

        client.rpc.side_effect = rpc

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
            "create_step": create_step_row,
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
        monkeypatch.setattr("app.services.execution_outcome.finalize_execution_outcome", acknowledge_test_terminal)
        definition = definition_with_sequential_graph(PLAY["workflow_steps"])
        nodes = _overlay_step_bindings_onto_graph_nodes(definition["graph"]["nodes"], definition["steps"])
        status, _, errors, _ = execute_workflow_graph(
            MagicMock(), "org-1", "user-1", "run-1", nodes, definition["graph"]["edges"], {},
            client)
        assert any(call.args[0] == "journal_graph_dispatch" for call in client.rpc.call_args_list)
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


def test_unacknowledged_graph_dispatch_never_reaches_provider(run):
    status, errors, calls, ran = run(OPEN, journal_ok=False)
    assert status == RUN_STATUS_FAILED
    assert "graph_dispatch_journal_unavailable" in errors
    assert not calls
    assert "create-opportunity" not in ran
