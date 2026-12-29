"""ECO-003: cross-tenant and fallback behavior through real ContextAssembler."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.services import context_assembler as module


def bundle_for(org: str):
    return SimpleNamespace(
        rag_sources=[{"content": f"row:{org}", "document_id": f"doc:{org}", "score": 1.0}],
        memory_context={"owner": org},
        graph_context={"owner": org},
        sources=[{"owner": org}],
        org_context={"owner": org},
        retrieval_plan={"scope": org},
        retrieval_effectiveness={"owner": org},
    )


@pytest.mark.asyncio
async def test_two_tenants_do_not_share_context_or_retrieval_parameters(monkeypatch):
    captured = []

    async def retrieve(**kwargs):
        captured.append(kwargs)
        return bundle_for(kwargs["org_id"])

    retrieval = SimpleNamespace(retrieve=AsyncMock(side_effect=retrieve))
    company = SimpleNamespace(get_context_for_prompt=AsyncMock(side_effect=lambda org_id: {"owner": org_id}))
    monkeypatch.setattr(module, "get_unified_retrieval_service", lambda: retrieval)
    monkeypatch.setattr(module, "get_company_intelligence_orchestrator", lambda: company)

    assembler = module.ContextAssembler(settings=SimpleNamespace())
    db_client = object()
    a = await assembler.assemble(
        "tenant-A", "user-A", "request A", {"intent": "question", "requires_web_search": False},
        client=db_client, agent={"id": "agent-A"}, environment_name="qa-A",
    )
    b = await assembler.assemble(
        "tenant-B", "user-B", "request B", {"intent": "question", "requires_web_search": False},
        client=db_client, agent={"id": "agent-B"}, environment_name="qa-B",
    )

    assert [call["org_id"] for call in captured] == ["tenant-A", "tenant-B"]
    assert [call["user_id"] for call in captured] == ["user-A", "user-B"]
    assert [call["environment_name"] for call in captured] == ["qa-A", "qa-B"]
    assert [call["agent"]["id"] for call in captured] == ["agent-A", "agent-B"]
    assert all(call["client"] is db_client for call in captured)
    assert all(call["scopes"].org_context and call["scopes"].agent_memory and call["scopes"].knowledge for call in captured)
    assert a["memory_context"]["owner"] == "tenant-A"
    assert b["memory_context"]["owner"] == "tenant-B"
    assert a["company_intelligence"]["owner"] == "tenant-A"
    assert b["company_intelligence"]["owner"] == "tenant-B"
    assert a["rag_context"][0]["documentId"] != b["rag_context"][0]["documentId"]
    assert not a["external_context"] and not b["external_context"]


@pytest.mark.asyncio
async def test_retrieval_error_keeps_existing_empty_fallback(monkeypatch):
    retrieval = SimpleNamespace(retrieve=AsyncMock(side_effect=RuntimeError("downstream unavailable")))
    company = SimpleNamespace(get_context_for_prompt=AsyncMock(return_value={"status": "available"}))
    monkeypatch.setattr(module, "get_unified_retrieval_service", lambda: retrieval)
    monkeypatch.setattr(module, "get_company_intelligence_orchestrator", lambda: company)

    result = await module.ContextAssembler(settings=SimpleNamespace()).assemble(
        "tenant-A", "user-A", "non-sensitive test request",
        {"requires_web_search": False}, client=object(), environment_name="qa",
    )
    assert result["rag_context"] == []
    assert result["memory_context"] == {}
    assert result["org_context"] == {}
    assert result["retrieval_plan"] == {}
    assert result["company_intelligence"] == {"status": "available"}


@pytest.mark.asyncio
async def test_research_only_for_classification_request_and_same_tenant(monkeypatch):
    retrieval = SimpleNamespace(retrieve=AsyncMock(return_value=bundle_for("tenant-A")))
    company = SimpleNamespace(get_context_for_prompt=AsyncMock(return_value={}))
    research = SimpleNamespace(research=AsyncMock(return_value={"findings": ["non-sensitive"]}))
    monkeypatch.setattr(module, "get_unified_retrieval_service", lambda: retrieval)
    monkeypatch.setattr(module, "get_company_intelligence_orchestrator", lambda: company)
    monkeypatch.setattr(module, "get_research_service", lambda settings: research)

    assembler = module.ContextAssembler(settings=SimpleNamespace())
    result = await assembler.assemble(
        "tenant-A", "user-A", "search allowed", {"requires_web_search": True},
        client=object(), environment_name="qa",
    )
    assert result["external_context"] == {"findings": ["non-sensitive"]}
    research.research.assert_awaited_once_with("tenant-A", "search allowed", depth="standard", user_id="user-A")


@pytest.mark.asyncio
async def test_permission_denial_is_not_downgraded_to_empty_context(monkeypatch):
    """Fail-closed tenant denial must remain visible to the caller."""
    retrieval = SimpleNamespace(retrieve=AsyncMock(side_effect=PermissionError("tenant scope denied")))
    company = SimpleNamespace(get_context_for_prompt=AsyncMock())
    monkeypatch.setattr(module, "get_unified_retrieval_service", lambda: retrieval)
    monkeypatch.setattr(module, "get_company_intelligence_orchestrator", lambda: company)

    with pytest.raises(PermissionError, match="tenant scope denied"):
        await module.ContextAssembler(settings=SimpleNamespace()).assemble(
            "tenant-A", "user-A", "private resource",
            {"requires_web_search": False},
            client=object(), environment_name="isolated",
        )
    company.get_context_for_prompt.assert_not_awaited()


@pytest.mark.asyncio
async def test_permission_denial_survives_telemetry_sink_failure(monkeypatch):
    """Telemetry failure never hides a tenant boundary violation."""
    from unittest.mock import Mock
    from app.services import context_stage_metrics as metrics

    monkeypatch.setenv("ECO003_CONTEXT_LATENCY_TRACE", "true")
    monkeypatch.setattr(
        metrics.CONTEXT_STAGE_SECONDS, "labels",
        Mock(side_effect=RuntimeError("metrics exporter unavailable")),
    )
    retrieval = SimpleNamespace(retrieve=AsyncMock(side_effect=PermissionError("access denied")))
    monkeypatch.setattr(module, "get_unified_retrieval_service", lambda: retrieval)
    monkeypatch.setattr(module, "get_company_intelligence_orchestrator",
                        lambda: SimpleNamespace(get_context_for_prompt=AsyncMock()))
    with pytest.raises(PermissionError, match="access denied"):
        await module.ContextAssembler(settings=SimpleNamespace()).assemble(
            "tenant-B", "user-B", "unauthorized query",
            {"requires_web_search": False},
            client=object(), environment_name="isolated",
        )


@pytest.mark.asyncio
async def test_company_intelligence_permission_denial_survives_optional_fallback(monkeypatch):
    """An inaccessible snapshot must not become an innocuous empty context."""
    from app.services.company_intelligence_orchestrator import CompanyIntelligenceOrchestrator

    orchestrator = CompanyIntelligenceOrchestrator(settings=SimpleNamespace())
    monkeypatch.setattr(
        orchestrator, "_load_latest_snapshot",
        AsyncMock(side_effect=PermissionError("tenant-scoped snapshot denied")),
    )
    with pytest.raises(PermissionError, match="tenant-scoped snapshot denied"):
        await orchestrator.get_context_for_prompt("tenant-A")


@pytest.mark.asyncio
async def test_company_intelligence_non_permission_outage_retains_existing_fallback(monkeypatch):
    from app.services.company_intelligence_orchestrator import CompanyIntelligenceOrchestrator

    orchestrator = CompanyIntelligenceOrchestrator(settings=SimpleNamespace())
    monkeypatch.setattr(
        orchestrator, "_load_latest_snapshot",
        AsyncMock(side_effect=RuntimeError("snapshot store temporarily unavailable")),
    )
    assert await orchestrator.get_context_for_prompt("tenant-A") == ""


@pytest.mark.asyncio
async def test_context_assembler_propagates_company_intelligence_scope_denial(monkeypatch):
    """Retrieval success cannot mask a downstream tenant authorization error."""
    retrieval = SimpleNamespace(retrieve=AsyncMock(return_value=bundle_for("tenant-A")))
    company = SimpleNamespace(
        get_context_for_prompt=AsyncMock(side_effect=PermissionError("company scope denied")),
    )
    monkeypatch.setattr(module, "get_unified_retrieval_service", lambda: retrieval)
    monkeypatch.setattr(module, "get_company_intelligence_orchestrator", lambda: company)

    with pytest.raises(PermissionError, match="company scope denied"):
        await module.ContextAssembler(settings=SimpleNamespace()).assemble(
            "tenant-A", "user-A", "private company context",
            {"requires_web_search": False},
            client=object(), environment_name="isolated",
        )
    retrieval.retrieve.assert_awaited_once()
    company.get_context_for_prompt.assert_awaited_once_with("tenant-A")


@pytest.mark.asyncio
async def test_company_snapshot_sync_db_read_does_not_block_event_loop(monkeypatch):
    """ECO-003: slow scoped PostgREST reads must not delay concurrent turns."""
    import asyncio
    import threading
    from app.services.company_intelligence_orchestrator import CompanyIntelligenceOrchestrator

    started = threading.Event()
    release = threading.Event()
    caller_thread = threading.get_ident()
    worker_threads = []
    db = Mock()

    def slow_read():
        worker_threads.append(threading.get_ident())
        started.set()
        assert release.wait(timeout=3), "test fixture did not release read"
        return SimpleNamespace(data=[{"org_id": "tenant-A", "context_markdown": "scoped"}])

    db.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.side_effect = slow_read
    orchestrator = CompanyIntelligenceOrchestrator(settings=SimpleNamespace())
    monkeypatch.setattr(orchestrator, "_client", lambda: db)

    lookup = asyncio.create_task(orchestrator._load_latest_snapshot("tenant-A"))
    try:
        assert await asyncio.wait_for(asyncio.to_thread(started.wait, 2), timeout=3)
        assert not lookup.done()
        # The event loop can service another coroutine while the synchronous
        # database request is still held in its own worker thread.
        turn_alive = asyncio.create_task(asyncio.sleep(0.01, result="turn-progress"))
        assert await asyncio.wait_for(turn_alive, timeout=0.2) == "turn-progress"
    finally:
        release.set()
    result = await asyncio.wait_for(lookup, timeout=3)
    assert result["org_id"] == "tenant-A"
    assert worker_threads and all(t != caller_thread for t in worker_threads)
    db.table.assert_called_once_with("org_intelligence_snapshots")
    db.table.return_value.select.return_value.eq.assert_called_once_with("org_id", "tenant-A")
    db.table.return_value.select.return_value.eq.return_value.limit.assert_called_once_with(1)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 404])
async def test_http_scope_denial_stops_downstream_context(monkeypatch, status):
    from fastapi import HTTPException
    retrieval = SimpleNamespace(retrieve=AsyncMock(side_effect=HTTPException(status_code=status, detail="scope denied")))
    company = SimpleNamespace(get_context_for_prompt=AsyncMock())
    research = SimpleNamespace(research=AsyncMock())
    monkeypatch.setattr(module, "get_unified_retrieval_service", lambda: retrieval)
    monkeypatch.setattr(module, "get_company_intelligence_orchestrator", lambda: company)
    monkeypatch.setattr(module, "get_research_service", lambda *_: research)
    with pytest.raises(HTTPException) as exc:
        await module.ContextAssembler(settings=SimpleNamespace()).assemble(
            "tenant-A", "user-A", "request", {"requires_web_search": True},
            client=object(), environment_name="isolated")
    assert exc.value.status_code == status
    company.get_context_for_prompt.assert_not_awaited()
    research.research.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 404])
async def test_unified_knowledge_scope_denial_reaches_assembler(monkeypatch, status):
    """Optional knowledge does not turn explicit HTTP denial into an empty bundle."""
    from fastapi import HTTPException
    from app.services.unified_retrieval_service import UnifiedRetrievalService

    rag = Mock()
    rag.retrieve_hybrid_rows = AsyncMock(side_effect=HTTPException(status_code=status, detail="scope denied"))
    service = UnifiedRetrievalService(settings=SimpleNamespace(rag_top_k=5), rag_service=rag)
    from app.services import unified_retrieval_service as unified

    org = Mock()
    org.get_snapshot.return_value = {}
    monkeypatch.setattr(unified, "get_org_context_service", lambda: org)
    monkeypatch.setattr(unified, "build_task_retrieval_context", lambda *a, **kw: {})
    monkeypatch.setattr(unified, "format_retrieval_prompt_section", lambda _: "")
    monkeypatch.setattr(module, "get_unified_retrieval_service", lambda: service)
    company = SimpleNamespace(get_context_for_prompt=AsyncMock())
    monkeypatch.setattr(module, "get_company_intelligence_orchestrator", lambda: company)
    with pytest.raises(HTTPException) as exc:
        await module.ContextAssembler(settings=SimpleNamespace()).assemble(
            "tenant-A", "user-A", "knowledge", {}, client=Mock(), environment_name="isolated",
        )
    assert exc.value.status_code == status
    rag.retrieve_hybrid_rows.assert_awaited_once()
    company.get_context_for_prompt.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 404])
async def test_company_http_denial_survives_optional_fallback(monkeypatch, status):
    from fastapi import HTTPException
    from app.services.company_intelligence_orchestrator import CompanyIntelligenceOrchestrator

    orchestrator = CompanyIntelligenceOrchestrator(settings=SimpleNamespace())
    monkeypatch.setattr(
        orchestrator, "_load_latest_snapshot",
        AsyncMock(side_effect=HTTPException(status_code=status, detail="scope denied")),
    )
    with pytest.raises(HTTPException) as exc:
        await orchestrator.get_context_for_prompt("tenant-A")
    assert exc.value.status_code == status


@pytest.mark.asyncio
async def test_context_observer_preserves_cancellation_when_sink_fails(monkeypatch):
    import asyncio
    from app.services import context_stage_metrics as metrics

    monkeypatch.setenv("ECO003_CONTEXT_LATENCY_TRACE", "true")
    monkeypatch.setattr(metrics, "logger", Mock(info=Mock(side_effect=RuntimeError("sink failed"))))

    async def cancelled():
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await metrics.measure("unified_retrieval", cancelled())
