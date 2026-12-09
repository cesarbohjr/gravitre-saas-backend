from __future__ import annotations

from unittest.mock import AsyncMock, Mock

import pytest

from app.services.knowledge_intelligence_service import identify_knowledge_gaps, suggest_gap_content


@pytest.mark.asyncio
async def test_serving_does_not_turn_unscoped_cluster_into_gap_advice():
    client = Mock()
    router = Mock(complete=AsyncMock())
    assert await identify_knowledge_gaps(
        Mock(), "org-1",
        [{"id": "cluster-1", "cluster_label": "QBR materials", "failed_search_count": 12,
          "representative_queries": ["Where is the QBR deck?"]}],
        client=client, router=router, min_failed=3,
    ) == []
    client.table.assert_not_called()
    router.complete.assert_not_awaited()


@pytest.mark.asyncio
async def test_historical_advisory_formatter_remains_available_in_isolated_replay():
    router = Mock(complete=AsyncMock(return_value=Mock(content="Add an approved QBR runbook.")))
    assert await suggest_gap_content(
        "QBR materials", ["Where is the QBR deck?"], org_id="org-1", router=router,
    ) == "Add an approved QBR runbook."
    router.complete.assert_awaited_once()
