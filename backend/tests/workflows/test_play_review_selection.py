"""Only evidence from the selected connection can support a reviewed opportunity."""
import json

import pytest

from app.workflows.handlers import _analysis_selection_and_guard, _write_resolution


@pytest.mark.parametrize(("case", "verdict"), [
    ("valid", "accepted"), ("closed", "stage_closed"), ("unknown", "stage_open_state_unknown"),
    ("other_connection", "stage_read_other_connection"), ("other_vendor", "write_other_vendor"),
    ("missing_meeting", "opportunity_evidence_unqualified"),
    ("wrong_title", "opportunity_payload_differs_from_evidence"),
    ("ambiguous_text", "selection_missing"),
])
def test_opportunity_selection_depends_on_matching_open_stage_and_meeting(case, verdict):
    step = {"metadata": {"select": ["proposal"], "select_stage": {
        "field": "proposal", "stage": "dealstage", "pipeline": "pipeline",
        "read": "stage-read", "write": "create", "evidence": "meeting",
    }}}
    proposal = {"pipeline": "p", "dealstage": "s", "dealname": "Fixture meeting"}
    response = json.dumps({"proposal": {**proposal, "dealname": "Wrong"} if case == "wrong_title" else proposal})
    if case == "ambiguous_text":
        response += "\n" + response
    read = {"stage_catalog": {"vendor": "hubspot", "connector_id": "connection-1", "pipelines": [
        {"id": "p", "stages": [{"id": "s", "is_closed": {"closed": True, "unknown": None}.get(case, False)}]},
    ]}}
    evidence = {"opportunity_candidate": {
        "vendor": "hubspot", "connector_id": "connection-1", "contact_id": "123",
        "title": proposal["dealname"], "baseline_deals": 0,
    }}
    write = {"vendor": "hubspot", "connector_id": "connection-2" if case == "other_connection" else "connection-1",
             "vendors": ["hubspot", "salesforce"] if case == "other_vendor" else ["hubspot"]}
    result, guard = _analysis_selection_and_guard(
        step, {"answer": response}, {"stage-read": read, "meeting": {} if case == "missing_meeting" else evidence},
        lambda step_id: write if step_id == "create" else {"reason": "write_step_missing"},
    )
    assert guard["verdict"] == verdict
    assert result == ({"proposal": proposal} if verdict == "accepted" else {})


def test_resolved_connection_and_vendor_match_the_selected_write():
    result = _write_resolution({"action": "capability.crm.deal.create"}, connected=["hubspot"], blocks=[],
                               plan_vendors={}, connector_for=lambda vendor: "connection-1")
    assert result == {"vendor": "hubspot", "vendors": ["hubspot"], "connector_id": "connection-1"}


def test_meeting_play_links_exact_meeting_and_stage_reads_before_approval():
    from app.marketplace.pack_prewiring import definition_with_sequential_graph
    from app.outcome_packs.manifests.growth_pipeline import PLAYS
    from app.workflows.binding_validation import validate_bindings

    play, = [play for play in PLAYS if play["key"] == "meeting-to-opportunity"]
    steps = play["workflow_steps"]
    ids = [s["id"] for s in steps]
    assert ids == ["read-meeting-context", "read-pipeline-stages", "meeting-to-opportunity-analyze",
                   "approve-opportunity", "create-opportunity", "confirm-created-opportunity"]
    assert all(step["config"]["require_records"] is True for step in steps[:2])
    assert steps[2]["metadata"]["select_stage"]["evidence"] == ids[0]
    assert steps[2]["metadata"]["select_stage"]["read"] == ids[1]
    assert steps[-2]["config"]["param_sources"] == {
        "properties": {"from_step": ids[2], "path": ["selection", "properties"]},
        "contact_id": {"from_step": ids[0], "path": ["opportunity_candidate", "contact_id"]},
        "connector_id": {"from_step": ids[0], "path": ["opportunity_candidate", "connector_id"]},
    }
    # The newer continuation must be a read of the exact created record,
    # not an unapproved second mutation or an ambient identifier.
    assert steps[-1]["config"]["action"] == "capability.crm.deal.read"
    assert steps[-1]["config"]["receipt_readback_from"] == ids[-2]
    assert not validate_bindings(definition_with_sequential_graph(steps)).errors


@pytest.mark.parametrize("play_key", ["forecast-hygiene", "pipeline-progression", "stalled-deal-recovery"])
def test_deal_updates_are_autonomous_only_with_same_run_deal_evidence(play_key):
    from app.marketplace.pack_prewiring import definition_with_sequential_graph
    from app.outcome_packs.manifests.growth_pipeline import PLAYS as GROWTH_PLAYS
    from app.outcome_packs.manifests.sales_pipeline import PLAYS as SALES_PLAYS
    from app.workflows.binding_validation import validate_bindings
    from app.workflows.handlers import _analysis_selection

    play, = [item for item in (*GROWTH_PLAYS, *SALES_PLAYS) if item["key"] == play_key]
    read, analysis, approval, write = play["workflow_steps"]
    assert play["runtime_inputs"] == []
    assert read["config"]["require_records"] is True
    assert approval["type"] == "approval"
    assert write["config"]["param_sources"] == {
        **{k: {"from_step": analysis["id"], "path": ["selection", k]}
           for k in ("deal_id", "properties")},
        "connector_id": {"from_step": read["id"], "path": ["record_read_source", "connector_id"]},
    }
    assert not validate_bindings(definition_with_sequential_graph(play["workflow_steps"])).errors
    proposal = {"deal_id": "123", "properties": {"amount": "16000"}}
    answer = {"answer": json.dumps(proposal)}
    assert _analysis_selection(analysis, answer, {read["id"]: {"results": [{"id": "123"}]}}) == proposal
    for evidence in ({}, {"results": [{"id": "999"}]}):
        assert "deal_id" not in _analysis_selection(analysis, answer, {read["id"]: evidence})


def test_approved_connection_cannot_be_substituted_at_dispatch():
    from app.services.gate_write_seal import GATE_SEALS_KEY, _fingerprint, matching_gate_seal

    action = "capability.crm.deal.update"
    approved = {"deal_id": "123", "properties": {"amount": "16000"}, "connector_id": "crm-a"}
    seal = {"node_id": "write", "invoke_action": action, "arguments": approved,
            "fingerprint": _fingerprint(action, approved)}
    assert seal["fingerprint"]
    scope = {GATE_SEALS_KEY: [seal]}
    assert matching_gate_seal(scope, action, approved, "write") == seal
    assert matching_gate_seal(scope, action, {**approved, "connector_id": "crm-b"}, "write") is None
    assert matching_gate_seal(scope, action, {k: v for k, v in approved.items() if k != "connector_id"}, "write") is None
