"""Chat without a chosen agent works as a stand-in agent that is in no table. Its document search used to fail every time, and
only a debug line said so. It must find what is assigned to nobody, and never what is kept to one agent or department."""
from __future__ import annotations

import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.operators.agent_prompts import build_synthetic_agent_for_task
from app.rag.department import NOBODY, resolve_department_id_for_agent, search_limits
from app.rag.retrieval import fetch_bm25_corpus, search_chunks
from tests.db.pg_harness import pg_cluster, requires_pg

AGENT, DEPARTMENT, OTHER = (f"{n}" * 8 + "-0000-4000-8000-" + f"{n}" * 12 for n in "123")
STAND_IN = build_synthetic_agent_for_task("How is my goal doing?")["id"]
SETTINGS = MagicMock(supabase_url="https://x.supabase.co", supabase_service_role_key="key")


def test_only_a_stand_in_is_limited_to_nobody():
    assert STAND_IN.startswith("synthetic-")
    assert search_limits(None, STAND_IN) == (NOBODY, NOBODY)
    assert search_limits(DEPARTMENT, STAND_IN) == (DEPARTMENT, NOBODY)  # A department asked for by the caller still counts.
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
    assert (sent["p_department_id"], sent["p_agent_id"]) == (NOBODY, NOBODY)


def test_the_keyword_search_reads_only_sources_assigned_to_nobody():
    client = MagicMock()
    sources, chunks = MagicMock(), MagicMock()
    for table in (sources, chunks):
        for step in ("select", "eq", "is_", "limit", "in_", "text_search", "order"):
            getattr(table, step).return_value = table
    sources.execute.return_value.data = [{"id": "shared", "department_id": None, "agent_id": None}, {"id": "agent's", "department_id": None, "agent_id": AGENT},
                                         {"id": "department's", "department_id": DEPARTMENT, "agent_id": None}]
    chunks.execute.return_value.data = []
    client.table.side_effect = lambda name: sources if name == "rag_sources" else chunks
    with patch("app.rag.retrieval.create_client", return_value=client):
        fetch_bm25_corpus(SETTINGS, "org", query_text="refund policy", agent_id=STAND_IN)
    assert chunks.in_.call_args_list and all(call.args == ("source_id", ["shared"]) for call in chunks.in_.call_args_list)


@pytest.mark.asyncio
@pytest.mark.parametrize("agent, allowed", [(STAND_IN, ["shared"]), (AGENT, ["shared", "agent's", "department's"]), (OTHER, ["shared", "department's"]), (None, None)])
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
            for step in ("select", "eq", "is_", "limit", "in_", "or_"):
                getattr(made, step).return_value = made
            made.execute.return_value.data = [{"id": "shared", "department_id": None, "agent_id": None}, {"id": "agent's", "department_id": None, "agent_id": AGENT},
                                              {"id": "department's", "department_id": DEPARTMENT, "agent_id": None}] if name == "rag_sources" else []
        return tables[name]

    monkeypatch.setattr(rag_service, "get_supabase_client", lambda *_a, **_k: SimpleNamespace(table=table))
    monkeypatch.setattr(rag_service, "embed_with_failover", refuse)
    monkeypatch.setattr(rag_service, "get_org_learning_profile_service", lambda *_a: SimpleNamespace(current_private_outcome_opt_in=AsyncMock(return_value=None)))
    rows, metrics = await rag_service.RAGService().retrieve_hybrid_rows("org", f"refund policy {uuid4()}", agent_id=agent, filters={"document_id": "chosen"})
    chunks = tables["rag_chunks"]
    assert rows == [] and metrics["fallback"] == "voyage_dimension_mismatch"
    assert [call.args for call in chunks.in_.call_args_list] == ([("source_id", allowed)] if allowed else [])
    chunks.is_.assert_called_once_with("rag_sources.deleted_at", "null")
    assert ("document_id", "chosen") in [call.args for call in chunks.eq.call_args_list]


@requires_pg
def test_the_database_rule_with_these_ids():
    """The condition of ``rag_search`` itself, taken from its migration, over sources of each kind."""
    from tests.db.pg_harness import MIGRATIONS

    text = (MIGRATIONS / "20261013030000_retrieval_excludes_dead_sources.sql").read_text()
    rule = text[text.index("    AND (\n      p_department_id IS NULL"):text.index("  ORDER BY e.embedding")]
    with pg_cluster(f"""
        CREATE TABLE s (title text, department_id uuid, agent_id uuid);
        INSERT INTO s VALUES ('shared', NULL, NULL), ('agent', NULL, '{AGENT}'), ('department', '{DEPARTMENT}', NULL), ('other', '{OTHER}', '{OTHER}');
        CREATE FUNCTION found(p_department_id uuid, p_agent_id uuid) RETURNS text LANGUAGE sql AS
          $$ SELECT string_agg(title, ',' ORDER BY title) FROM s WHERE true {rule} $$;""") as pg:
        def found(department, agent):
            return pg.value("SELECT found({}, {})".format(*("NULL" if x is None else f"'{x}'" for x in (department, agent))))
        assert found(*search_limits(None, STAND_IN)) == "shared"
        assert found(*search_limits(DEPARTMENT, STAND_IN)) == "department,shared"
        assert found(None, None) == "agent,department,other,shared"  # Why the limit can't just be left out.
        with pytest.raises(subprocess.CalledProcessError) as refused:
            found(None, STAND_IN)
        assert "invalid input syntax for type uuid" in refused.value.stderr


