"""Installed workflow graph IDs and author-time review-evidence bindings agree."""
import pytest

from app.workflows.binding_validation import validate_bindings
from app.workflows.builder_sync import _remap_step_references


def test_installed_node_ids_preserve_all_review_evidence_references():
    source = {"param_sources": {"id": {"from_step": "analyze", "path": ["selection", "record"]}}}
    stage = {"field": "proposal", "stage": "stage", "pipeline": "pipeline",
             "read": "pipeline", "write": "write", "evidence": "meeting"}
    metadata = {"select_members": {"record": "meeting"}, "select_stage": stage}
    ids = {"analyze": "a-id", "pipeline": "p-id", "write": "w-id", "meeting": "m-id"}

    new_config, new_metadata = _remap_step_references(source, metadata, ids)
    assert new_config["param_sources"]["id"] == {"from_step": "a-id", "path": ["selection", "record"]}
    assert new_metadata["select_members"] == {"record": "m-id"}
    assert new_metadata["select_stage"] == {**stage, "read": "p-id", "write": "w-id", "evidence": "m-id"}
    assert source["param_sources"]["id"]["from_step"] == "analyze"
    assert metadata["select_stage"]["read"] == "pipeline"


@pytest.mark.parametrize(("override", "error_code"), [
    ({}, None),
    ({"evidence": "unrelated"}, "binding.select_stage_evidence_not_upstream"),
    ({"read": "unrelated"}, "binding.select_stage_unknown"),
    ({"read": "write"}, "binding.select_stage_not_upstream"),
    ({"write": "pipeline"}, "binding.select_stage_write_not_downstream"),
])
def test_stage_guard_requires_the_read_before_analysis_and_write_after_it(override, error_code):
    guard = {"field": "proposal", "stage": "stage", "pipeline": "pipeline", "read": "pipeline",
             "write": "write", "evidence": "meeting", **override}
    steps = [
        {"id": "meeting", "type": "invoke_tool", "config": {"action": "hubspot.meetings.search"}},
        {"id": "pipeline", "type": "invoke_tool", "config": {"action": "capability.crm.pipeline.stages.read"}},
        {"id": "analyze", "type": "agent", "metadata": {"select_stage": guard}},
        {"id": "write", "type": "invoke_tool", "config": {"action": "hubspot.deals.create"}},
    ]
    result = validate_bindings({"steps": steps})
    assert [e.code for e in result.errors] == ([error_code] if error_code else [])
