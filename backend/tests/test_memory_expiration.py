from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.memory_promotion_service import (
    AUTO_GLOSSARY_PROVENANCE,
    MemoryPromotionService,
)


@pytest.mark.asyncio
async def test_auto_promoted_memory_expires_after_90_days_if_unused():
    service = MemoryPromotionService(settings=MagicMock())
    now = datetime.now(timezone.utc)
    expired_at = (now - timedelta(days=1)).isoformat()
    created_at = (now - timedelta(days=100)).isoformat()
    client = MagicMock()

    def table(name):
        t = MagicMock()
        if name == "agent_memories":
            t.select.return_value.eq.return_value.eq.return_value.like.return_value.execute.return_value = MagicMock(
                data=[
                    {
                        "id": "mem-1",
                        "provenance": AUTO_GLOSSARY_PROVENANCE,
                        "expires_at": expired_at,
                        "usage_count": 0,
                        "created_at": created_at,
                        "last_retrieved_at": created_at,
                        "content": "Company term 'OLDTERM'",
                    }
                ]
            )
            t.update.return_value.eq.return_value.execute.return_value = MagicMock(data=[{}])
        elif name == "org_glossary_terms":
            t.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
                data=[{"frequency": 5}]
            )
        elif name == "user_query_patterns":
            t.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(data=[])
        elif name == "agent_memory_promotion_audit":
            t.insert.return_value.execute.return_value = MagicMock(data=[{"id": "audit-1"}])
        return t

    client.table.side_effect = table
    with patch.object(service, "_client", return_value=client):
        result = await service.run_expiration_check("org-1")
    assert result["expired"] == 1


@pytest.mark.asyncio
async def test_human_approved_memory_has_no_default_ttl():
    service = MemoryPromotionService(settings=MagicMock())
    captured: dict = {}
    client = MagicMock()

    def table(name):
        t = MagicMock()
        if name == "agents":
            t.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
                data=[{"id": "agent-1"}]
            )
        elif name == "agent_memories":
            def insert(payload):
                captured.update(payload)
                chain = MagicMock()
                chain.execute.return_value = MagicMock(data=[{"id": "mem-1"}])
                return chain

            t.insert.side_effect = insert
        elif name == "agent_memory_promotion_audit":
            t.insert.return_value.execute.return_value = MagicMock(data=[{"id": "audit-1"}])
        elif name == "memory_promotion_candidates":
            def update(change):
                chain = MagicMock()
                chain.eq.return_value = chain
                chain.execute.return_value = MagicMock(data=[{**candidate, **change}])
                return chain

            t.update.side_effect = update
        return t

    client.table.side_effect = table
    candidate = {
        "id": "c1",
        "candidate_type": "workflow_pattern",
        "content": "pattern",
        "memory_category": "pattern",
        "source_table": "workflow_pattern",
        "source_id": None,
        "metadata": {"departments": ["Ops"]},
    }
    with patch.object(service, "_client", return_value=client), patch(
        "app.services.memory_promotion_service.get_embedding",
        return_value=[0.1] * 8,
    ):
        service._promote_candidate(
            client,
            candidate,
            org_id="org-1",
            promotion_path="manual_approval",
            decision_reasoning="approved by admin",
            threshold_snapshot={},
            provenance="v4:manual:workflow_pattern",
            expires_at=None,
            decided_by="user-1",
            status_at_decision="approved",
            if_it_fails="pending_approval",
        )
    assert captured.get("expires_at") is None


@pytest.mark.asyncio
async def test_usage_resets_expiration_clock():
    service = MemoryPromotionService(settings=MagicMock())
    now = datetime.now(timezone.utc)
    client = MagicMock()

    def table(name):
        t = MagicMock()
        if name == "agent_memories":
            t.select.return_value.eq.return_value.eq.return_value.like.return_value.execute.return_value = MagicMock(
                data=[
                    {
                        "id": "mem-2",
                        "provenance": AUTO_GLOSSARY_PROVENANCE,
                        "expires_at": (now + timedelta(days=10)).isoformat(),
                        "usage_count": 3,
                        "created_at": (now - timedelta(days=10)).isoformat(),
                        "last_retrieved_at": now.isoformat(),
                        "content": "Company term 'QBR'",
                    }
                ]
            )
        return t

    client.table.side_effect = table
    with patch.object(service, "_client", return_value=client):
        result = await service.run_expiration_check("org-1")
    assert result["expired"] == 0


@pytest.mark.asyncio
async def test_other_requests_go_on_while_memories_are_checked():
    import asyncio
    import threading

    service, let_go = MemoryPromotionService(settings=MagicMock()), threading.Event()
    with patch.object(service, "_client", side_effect=lambda: let_go.wait(5) and MagicMock()):
        check = asyncio.create_task(service.run_expiration_check("org-1"))
        await asyncio.sleep(0.05)
        assert not check.done()
        let_go.set()  # Reached only because the event loop is free.
        assert (await check)["expired"] == 0


@pytest.mark.asyncio
async def test_a_memory_someone_else_just_switched_off_is_not_counted_or_audited_again():
    service, client = MemoryPromotionService(settings=MagicMock()), MagicMock()
    long_ago = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat()
    memories = client.table.return_value
    memories.select.return_value.eq.return_value.eq.return_value.like.return_value.execute.return_value = MagicMock(
        data=[{"id": "mem-1", "provenance": AUTO_GLOSSARY_PROVENANCE, "usage_count": 0, "created_at": long_ago}]
    )
    guarded = memories.update.return_value.eq.return_value.eq
    guarded.return_value.execute.return_value = MagicMock(data=[])
    with patch.object(service, "_client", return_value=client), patch.object(service, "_record_audit") as audit:
        result = await service.run_expiration_check("org-1")
    guarded.assert_called_once_with("is_active", True)
    assert result["expired"] == 0 and not audit.called


@pytest.mark.asyncio
async def test_no_periodic_memory_or_outcome_step_asks_the_database_on_the_event_loop():
    import threading
    from types import SimpleNamespace

    from app.services import outcome_attribution_service as outcomes

    asked, loop_thread = [], threading.get_ident()
    long_ago = "2020-01-01T00:00:00+00:00"
    rows = {
        "approvals": [{"id": n, "type": "refund", "status": "approved"} for n in range(20)],
        "agents": [{"id": "a", "name": "A"}],
        "workflow_runs": [{"workflow_id": "w", "status": "failed"}] * 3,
        "agent_action_outcomes": [{"id": "o", "action_taken_at": long_ago, "target_entity_type": "deal",
                                   "target_entity_id": "d", "metric_name": "deal_amount"}],
    }

    class Asked:
        def __init__(self, table):
            self.table = table

        def __getattr__(self, name):
            return self if name == "not_" else lambda *a, **k: self

        def execute(self):
            asked.append((self.table, threading.get_ident()))
            return SimpleNamespace(data=rows.get(self.table, []), count=0)

    client = SimpleNamespace(table=Asked, rpc=lambda *a, **k: Asked("rpc"))
    service = MemoryPromotionService(settings=MagicMock())
    measured = outcomes.OutcomeAttributionService(settings=MagicMock())

    def slow_provider(*_a, **_k):
        asked.append(("provider", threading.get_ident()))
        return {"properties": {"amount": "5"}}

    with patch.object(service, "_client", return_value=client), patch.object(measured, "_client", return_value=client), \
            patch.object(outcomes, "get_outcome_attribution_service", return_value=measured), \
            patch.object(measured, "_measure_play_results_due", AsyncMock(return_value=0)), \
            patch.object(outcomes, "_hubspot_token_for_org", slow_provider), patch.object(outcomes, "get_deal", slow_provider):
        await service.run_evaluation("org-1")
        await service.run_expiration_check("org-1")
        await measured.measure_outcomes_due("org-1")
    seen = {table for table, _ in asked}
    assert {"org_glossary_terms", "workflow_runs", "user_query_patterns", "agents", "approvals", "agent_memories",
            "agent_action_outcomes", "provider"} <= seen
    assert [table for table, thread in asked if thread == loop_thread] == []
