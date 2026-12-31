"""Chat without a chosen agent works as a stand-in agent that is in no table. Its document search used to fail every time, and
only a debug line said so. It must find Workspace shared documents, and a restricted one only for somebody who may read it.
The database's own side of this is in tests/db/test_document_access_pg.py."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.operators.agent_prompts import build_synthetic_agent_for_task
from app.rag.access import DocumentReader
from app.rag.department import resolve_department_id_for_agent, search_limits
from app.rag.retrieval import fetch_bm25_corpus, search_chunks

AGENT, DEPARTMENT, OTHER = (f"{n}" * 8 + "-0000-4000-8000-" + f"{n}" * 12 for n in "123")
STAND_IN = build_synthetic_agent_for_task("How is my goal doing?")["id"]
SETTINGS = MagicMock(supabase_url="https://x.supabase.co", supabase_service_role_key="key")


def test_a_stand_in_is_no_limit_and_a_real_agent_or_department_is():
    assert STAND_IN.startswith("synthetic-")
    assert search_limits(None, STAND_IN) == (None, None)
    assert search_limits(DEPARTMENT, STAND_IN) == (DEPARTMENT, None)  # A department asked for by the caller still counts.
    assert search_limits(None, AGENT) == (None, AGENT)
    assert search_limits(DEPARTMENT, None) == (DEPARTMENT, None)
    assert search_limits(None, None) == (None, None)


def test_a_stand_in_is_not_looked_up_as_an_agent():
    client = MagicMock()
    assert resolve_department_id_for_agent(client, "org", STAND_IN) == (None, STAND_IN)
    client.table.assert_not_called()


def test_the_vector_search_gets_ids_the_database_accepts():
    with patch("app.rag.retrieval.create_client") as made:
        made.return_value.rpc.return_value.execute.return_value.data = []
        search_chunks(SETTINGS, "org", [0.1], agent_id=STAND_IN)
        sent = made.return_value.rpc.call_args[0][1]
    assert (sent["p_department_id"], sent["p_agent_id"], sent["p_readable_source_ids"]) == (None, None, [])  # Shared only.


def _chunks(*sources):
    return [{"id": f"chunk {name}", "content": f"refund policy {name}", "document_id": f"doc {name}", "source_id": name,
             "rag_documents": {"is_active": True}, "rag_sources": {"deleted_at": None, "access": access}} for name, access in sources]


BOTH = _chunks(("shared", "workspace"), ("kept", "restricted"))


@pytest.mark.parametrize("reader, found", [(None, ["shared"]), (DocumentReader(("kept",), version="1"), ["shared", "kept"]),
                                           (DocumentReader(("another",), version="1"), ["shared"]), (DocumentReader(everything=True, version="1"), ["shared", "kept"])])
def test_the_keyword_search_drops_what_the_person_may_not_read_even_if_the_database_returns_it(reader, found):
    client = MagicMock()
    table = client.table.return_value
    for step in ("select", "eq", "is_", "limit", "in_", "or_", "text_search", "order"):
        getattr(table, step).return_value = table
    table.execute.return_value.data = BOTH
    with patch("app.rag.retrieval.create_client", return_value=client):
        rows, _how = fetch_bm25_corpus(SETTINGS, "org", query_text="refund policy", agent_id=STAND_IN, **({"reader": reader} if reader else {}))
    assert [row["content"].split()[-1] for row in rows] == found
    if reader is None:
        assert ("rag_sources.access", "workspace") in [call.args for call in table.eq.call_args_list]


@pytest.mark.asyncio
@pytest.mark.parametrize("agent, allowed", [(STAND_IN, None), (AGENT, ["shared", "agent's", "department's"]), (OTHER, ["shared", "department's"]), (None, None)])
async def test_the_fallback_without_embeddings_is_limited_the_same_way(monkeypatch, agent, allowed):
    """It used to look at every document of the workspace, for a real agent too."""
    from app.rag.embedding import EmbeddingDimensionMismatchError
    from app.services import rag_service

    def refuse(*_args, **_kwargs):
        raise EmbeddingDimensionMismatchError("1024 is not 1536")

    tables: dict[str, MagicMock] = {}

    def table(name):
        if name not in tables:
            made = tables[name] = MagicMock()
            for step in ("select", "eq", "is_", "limit", "in_", "or_", "text_search"):
                getattr(made, step).return_value = made
            made.execute.return_value.data = [{"id": "shared", "department_id": None, "agent_id": None}, {"id": "agent's", "department_id": None, "agent_id": AGENT},
                                              {"id": "department's", "department_id": DEPARTMENT, "agent_id": None}] if name == "rag_sources" else BOTH
        return tables[name]

    client = SimpleNamespace(table=table, rpc=MagicMock(side_effect=RuntimeError("no database")))
    monkeypatch.setattr(rag_service, "get_supabase_client", lambda *_a, **_k: client)
    monkeypatch.setattr("app.rag.retrieval.create_client", lambda *_a, **_k: client)
    monkeypatch.setattr(rag_service, "embed_with_failover", refuse)
    monkeypatch.setattr(rag_service, "get_org_learning_profile_service", lambda *_a: SimpleNamespace(current_private_outcome_opt_in=AsyncMock(return_value=None)))
    rows, metrics = await rag_service.RAGService().retrieve_hybrid_rows("org", f"refund policy {uuid4()}", agent_id=agent, filters={"document_id": "chosen"})
    chunks = tables["rag_chunks"]
    # The access check failed, so nobody is known to have access: the shared document only, never an error or everything.
    assert [row["source_id"] for row in rows] == ["shared"] and metrics["fallback"] == "voyage_dimension_mismatch"
    assert [call.args for call in chunks.in_.call_args_list] == [("environment", ["production", "default"])] + ([("source_id", allowed)] if allowed else [])
    chunks.is_.assert_called_once_with("rag_sources.deleted_at", "null")
    assert ("rag_sources.access", "workspace") in [call.args for call in chunks.eq.call_args_list]
    assert ("document_id", "chosen") in [call.args for call in chunks.eq.call_args_list]
