"""Pin the historical catalog's mapped advisory consumers without a fallback route."""

from unittest.mock import AsyncMock

import pytest

from app.ml.model_catalog import GRAVITRE_ML_CATALOG
from app.services.intelligence_router import CAPABILITY_NAMES, CATALOG_CAPABILITIES, IntelligenceRouter


def test_all_original_catalog_entries_have_a_named_consumer():
    assert len(GRAVITRE_ML_CATALOG) == 26
    assert set(CATALOG_CAPABILITIES) == set(GRAVITRE_ML_CATALOG)
    assert set(CATALOG_CAPABILITIES.values()) <= set(CAPABILITY_NAMES)


@pytest.mark.asyncio
async def test_unknown_catalog_result_never_becomes_predictive_evidence():
    router = object.__new__(IntelligenceRouter)
    router._run_catalog_capabilities = AsyncMock(return_value={
        "unmapped_fixture_model": {"status": "ok", "used_fallback": False, "finding": "uncatalogued"},
        "graph_neural_network": {"status": "ok", "used_fallback": False, "finding": "scoped relationship"},
    })
    packet = await router._run_enrichments("org-a", "Review", {}, {
        "catalog_model_inputs": {"graph_neural_network": {"features": []}},
        "sentiment_detection_enabled": False,
    })
    assert packet["capabilities"]["predictive"]["status"] == "not_requested"
    assert "unmapped_fixture_model" not in str(packet["capabilities"])
    assert packet["capabilities"]["relational"]["status"] == "available"
    assert "scoped relationship" in str(packet["capabilities"]["relational"])
