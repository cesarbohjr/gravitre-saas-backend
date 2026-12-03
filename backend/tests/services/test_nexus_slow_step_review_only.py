"""Slow-step advice cannot claim a supported workflow change."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.optimization_suggestion_service import OptimizationSuggestionService


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["preview", "apply"])
async def test_slow_step_one_click_is_review_only_even_with_old_valid_token(operation):
    service = OptimizationSuggestionService(settings=MagicMock())
    token = "legacy-preview-fixture"
    stored = {
        "id": "suggestion-1", "org_id": "org-1", "status": "pending_review",
        "suggestion_type": "slow_step", "target_entity_id": "Inspect account",
        "evidence": {"apply_preview": {
            "token_hash": sha256(token.encode()).hexdigest(),
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat(),
            "node_id": "historical-node", "before_config": {}, "after_config": {"cache_ttl_seconds": 300},
        }},
    }
    with (
        patch.object(service, "_load_suggestion", AsyncMock(return_value=stored)),
        patch.object(service, "_client") as client,
        patch.object(service, "_record_recommendation_outcome", AsyncMock()) as outcome,
    ):
        with pytest.raises(ValueError, match="review only"):
            if operation == "preview":
                await service.generate_apply_preview("org-1", "suggestion-1")
            else:
                await service.apply_suggestion("org-1", "suggestion-1", preview_token=token, reviewed_by="admin")
        client.assert_not_called()
        outcome.assert_not_awaited()
