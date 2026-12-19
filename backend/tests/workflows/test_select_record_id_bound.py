"""C04 a6: an analysis that selects a record id must bind it to a read of the run.

Otherwise the analysis could name any record for a later write. The definition is refused at
save and install, and at run time an unbound record id is never selected, so the write's
unresolved-input refusal stops the run.
"""
import copy
import json

import pytest

from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.outcome_packs.manifests.growth_pipeline import PLAYS as GROWTH_PLAYS
from app.outcome_packs.manifests.sales_pipeline import PLAYS as SALES_PLAYS
from app.workflows.binding_validation import is_record_id_field, validate_bindings
from app.workflows.handlers import _analysis_selection


def _play(key):
    play, = [item for item in (*GROWTH_PLAYS, *SALES_PLAYS) if item["key"] == key]
    return copy.deepcopy(play["workflow_steps"])


def _unbind(steps, *, members):
    _read, analysis, _approval, _write = steps
    analysis.setdefault("metadata", {})["select_members"] = members
    return steps


@pytest.mark.parametrize("members", [{}, {"deal_id": ""}, None])
def test_unbound_selected_record_id_is_refused_at_save(members):
    steps = _unbind(_play("pipeline-progression"), members=members)
    if members is None:
        steps[1]["metadata"].pop("select_members")
    errors = validate_bindings(definition_with_sequential_graph(steps)).errors
    assert [(e.code, e.param) for e in errors if e.code == "binding.select_id_unbound"] == [
        ("binding.select_id_unbound", "deal_id")
    ]


def test_every_shipped_play_binds_its_selected_record_ids():
    for play in (*GROWTH_PLAYS, *SALES_PLAYS):
        result = validate_bindings(definition_with_sequential_graph(play["workflow_steps"]))
        assert not [e for e in result.errors if e.code == "binding.select_id_unbound"], play["key"]


def test_unbound_record_id_is_never_selected_at_run_time():
    steps = _unbind(_play("pipeline-progression"), members={})
    read, analysis, _approval, _write = steps
    answer = {"answer": json.dumps({"deal_id": "999", "properties": {"amount": "16000"}})}
    selection = _analysis_selection(analysis, answer, {read["id"]: {"results": [{"id": "999"}]}})
    assert "deal_id" not in selection
    assert selection == {"properties": {"amount": "16000"}}  # content fields are unaffected


def test_record_id_field_names():
    assert all(is_record_id_field(n) for n in ("id", "ID", "deal_id", "contact_ids", "dealId", "recordIds"))
    assert not any(is_record_id_field(n) for n in ("paid", "valid", "note", "properties", "video", "", None))


def test_record_id_names_nexus_found_missing_are_caught():
    """Nexus review of a6: unambiguous id spellings, and every plain record-id name a
    registered verification recipe declares (``page_url``/``url`` for Search Console)."""
    caught = ("dealID", "contactIDs", "uuid", "record_uuid", "recordUuid", "gid", "task_gid", "page_url", "url")
    assert all(is_record_id_field(n) for n in caught)
    # Still content, not record ids: ambiguous words stay out of the name rule.
    assert not any(is_record_id_field(n) for n in ("rigid", "fluid", "squid", "phone_number", "link", "urls_note"))


def test_every_recipe_declared_record_id_name_is_a_record_id_field():
    from app.outcome_packs.registry import verification_recipes

    declared = {
        name
        for _pack, recipe in verification_recipes()
        for name in (*recipe.record_id_fields, recipe.record_id_param or "")
        if name and "." not in name
    }
    assert declared and all(is_record_id_field(name) for name in declared)
