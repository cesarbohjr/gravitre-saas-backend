from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.optimization_suggestion_service import OptimizationSuggestionService


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["preview", "apply"])
@pytest.mark.parametrize("suggestion_type", ["duplicate_step", "process_bottleneck", "low_reliability_source"])
async def test_other_suggestions_have_no_one_click_write(operation, suggestion_type):
    service = OptimizationSuggestionService(settings=MagicMock())
    row = {"status": "pending_review", "suggestion_type": suggestion_type}
    with (
        patch.object(service, "_load_suggestion", AsyncMock(return_value=row)),
        patch.object(service, "_client") as client,
    ):
        with pytest.raises(ValueError, match="No one-click"):
            if operation == "preview":
                await service.generate_apply_preview("org-1", "s-1")
            else:
                await service.apply_suggestion("org-1", "s-1", preview_token="fixture", reviewed_by="admin")
        client.assert_not_called()


@pytest.mark.asyncio
async def test_completed_suggestion_does_not_issue_a_preview():
    service = OptimizationSuggestionService(settings=MagicMock())
    with (
        patch.object(service, "_load_suggestion", AsyncMock(return_value={"status": "applied", "suggestion_type": "slow_step"})),
        patch.object(service, "_client") as client,
    ):
        with pytest.raises(ValueError, match="pending_review"):
            await service.generate_apply_preview("org-1", "s-1")
        client.assert_not_called()
