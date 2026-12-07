"""Evidence eligibility applies independently to each mixed catalog slot contribution."""
import json
from unittest.mock import AsyncMock

import pytest

from app.services.intelligence_router import intelligence_context_block
from tests.services.test_phase2_intelligence_coordination import router


@pytest.mark.asyncio
@pytest.mark.parametrize("ineligible_status,fallback", [
    ("dormant", True), ("pending_consent", True), ("ok", True), ("ok", None),
])
async def test_ineligible_catalog_sibling_does_not_enter_available_predictive_slot(ineligible_status, fallback):
    r = router()
    r._get_predictions.return_value = {"status": "revoked", "fixture_unused_service_value": "ignore"}
    excluded = {"status": ineligible_status, "fixture_unused_model_value": [0.99]}
    if fallback is not None:
        excluded["used_fallback"] = fallback
    r._run_catalog_capabilities = AsyncMock(return_value={
        "world_model": excluded,
        "revenue_forecaster": {"status": "ok", "used_fallback": False, "predictions": [0.7]},
    })
    result = await r._run_enrichments("synthetic-org", "Assess risk", {"requires_prediction": True}, {
        "catalog_model_inputs": {"world_model": {}, "revenue_forecaster": {}},
    })
    slot = result["capabilities"]["predictive"]
    assert slot["status"] == "available"
    assert slot["data"]["service_evidence"] == {"status": "revoked"}
    assert slot["data"]["catalog_models"]["revenue_forecaster"]["predictions"] == [0.7]
    assert "fixture_unused_model_value" not in json.dumps(slot)
    block = intelligence_context_block(result)
    assert "fixture_unused_model_value" not in block and "fixture_unused_service_value" not in block
    assert '"predictions": [0.7]' in block
