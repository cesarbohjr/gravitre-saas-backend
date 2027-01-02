"""What a source said goes to the answer's reader with the answer, and into no record of the turn."""
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.context_compiler import compile_unified_reasoning_context
from app.services.unified_turn_knowledge_context import KnowledgeMeta, _retrieve_business_graph, used_text_of, with_notes
from app.services.unified_turn_reasoning_service import run_unified_turn_shadow
from tests.services.fake_supabase_db import FakeSupabaseDB
from tests.services.test_unified_turn_context_size_breakdown import _mock_narrowed, _mock_stream_client, _settings

ACME, DANA, NOBODY = (f"0b9d5c0e-0000-4000-8000-00000000000{n}" for n in range(3))
LINKS = "Acme has these links, estimated from connected tools:\n"
WORDS = "zebra-crossing tariff of 4.5%"


@pytest.mark.asyncio
async def test_the_words_go_with_the_answer_and_not_with_the_record(caplog):
    router = MagicMock()
    router._openai = _mock_stream_client()
    meta = {"contextRanking": {"mode": "active", "selectedSources": [{"id": "w", "type": "internet", "label": "Rates"}]}}
    meta = KnowledgeMeta(meta)
    meta.used_text = {"w": {"text": WORDS}}
    at = "app.services.unified_turn_reasoning_service."
    with (
        caplog.at_level("DEBUG"),
        patch(at + "get_tool_registry") as registry,
        patch(at + "get_model_router", return_value=router),
        patch(at + "narrow_tools_for_turn", return_value=_mock_narrowed([])),
        patch("app.services.unified_turn_knowledge_context.build_unified_turn_knowledge_context", AsyncMock(return_value=("KNOWLEDGE", meta))),
    ):
        registry.return_value.get_tools_for_agent.return_value = []
        result = await run_unified_turn_shadow(org_id="org", user_id="user", conversation_id="conv", message="What is the tariff rate now?", task_state={},
                                               conversation_history=[], connected_integrations=[], settings=_settings(), client=MagicMock())
    assert result.used_text == {"w": {"text": WORDS}}
    assert result.latency_breakdown["unifiedTurnKnowledge"]["contextRanking"]["selectedSources"][0]["label"] == "Rates"
    assert WORDS not in repr(result.latency_breakdown)
    for keep in (False, True):
        assert WORDS not in repr(result.to_audit_payload(keep_words=keep))
    assert WORDS not in caplog.text


@pytest.mark.asyncio
async def test_the_words_come_through_a_compiled_turn_that_adds_its_own_notes():
    meta = KnowledgeMeta({"contextRanking": {"mode": "active"}})
    meta.used_text = {"w": {"text": WORDS}}
    with (
        patch("app.services.unified_turn_knowledge_context.build_unified_turn_knowledge_context", AsyncMock(return_value=("KNOWLEDGE", meta))),
        patch("app.services.cognitive_turn_kernel.to_prompt_sections", return_value={}),
        patch("app.services.cognitive_turn_kernel.memory_recall_signal", return_value={"ran": True}),
    ):
        compiled = await compile_unified_reasoning_context(org_id="org", user_id="user", conversation_id="conv", message="What is the tariff rate now?", task_state={},
                                                           conversation_history=[], connected_integrations=[], client=MagicMock(), classification={"intent": "knowledge_lookup"},
                                                           cognitive_context=MagicMock(turn_id="t"))
    assert compiled.knowledge_meta["memoryRecall"] == {"ran": True}  # It did add to the record,
    assert used_text_of(compiled.knowledge_meta) == {"w": {"text": WORDS}}  # and the words are still there,
    assert WORDS not in json.dumps(compiled.to_trace_dict(), default=str)  # but not in what is kept.


def test_notes_added_to_a_turn_keep_the_words_apart_and_a_copy_has_none():
    meta = KnowledgeMeta({"pack_ids": []})
    meta.used_text = {"w": {"text": WORDS}}
    noted = with_notes(with_notes(meta, {"memoryRecall": True}), {"workspaceChanges": {}})
    assert used_text_of(noted) == {"w": {"text": WORDS}}
    assert noted == {"pack_ids": [], "memoryRecall": True, "workspaceChanges": {}}
    assert WORDS not in repr(noted) and WORDS not in json.dumps(noted) and used_text_of(dict(noted)) == {}
    assert with_notes(None, {"a": 1}) == {"a": 1} and used_text_of(None) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("edges", "said"),
    [
        ([("contact", DANA, "associated_with"), ("contact", NOBODY, "associated_with"), ("department", "Field sales", "belongs-to")],
         f"{LINKS}- Acme → associated with → Dana Lee (contact)\n- Acme → belongs to → Field sales (department)\n- and 1 more without a name here"),
        ([("company", "3M", "belongs-to")], f"{LINKS}- Acme → belongs to → 3M (company)"),
        ([("company", "3M", "belongs-to", "incoming")], f"{LINKS}- 3M (company) → belongs to → Acme"),
        ([("contact", NOBODY, "associated_with")], None),
        ([], None),
    ],
)
async def test_an_apps_record_is_read_in_words_and_one_with_nothing_to_say_is_no_source(edges, said):
    db = FakeSupabaseDB()
    db.tables["org_knowledge_nodes"] = [{"id": i, "org_id": o, "node_type": t, "name": n} for i, o, t, n in
                                        ((ACME, "org", "company", "Acme"), (DANA, "org", "contact", "Dana Lee"), (NOBODY, "another", "contact", "Not ours"))]
    ends = lambda a, b: {"source_entity_type": a[0], "source_entity_id": a[1], "target_entity_type": b[0], "target_entity_id": b[1]}  # noqa: E731
    db.tables["org_entity_relationships"] = [{"org_id": "org", "relationship_type": r, "confidence": 0.8, "evidence_count": 2, "archived_at": None,
                                              **(ends((t, i), ("company", ACME)) if way else ends(("company", ACME), (t, i)))} for t, i, r, *way in edges]
    db.tables["optimization_suggestions"] = []
    section, meta, rows = await _retrieve_business_graph(org_id="org", query="How is Acme doing?", client=db, settings=_settings())
    assert [r["content"] for r in rows] == ([said] if said else [])
    assert (said in section) if said else section == ""
    for secret in (DANA, NOBODY, "Not ours", "{"):
        assert secret not in section + repr([r["source"] for r in rows])
