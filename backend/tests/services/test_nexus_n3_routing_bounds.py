"""Nexus N3: routing is bounded, runs providers in parallel, and is deterministic. No network."""
import asyncio
import json
import time
from unittest.mock import patch

import pytest

from app.services.intelligence_router import CAPABILITY_NAMES, intelligence_context_block
from tests.services.test_phase2_intelligence_coordination import router

ALL = {"requires_prediction": True, "requires_causal": True, "requires_graph": True,
       "department": "sales", "entity_type": "account", "entity_id": "acct-1"}


async def _hang(*_a, **_k):
    await asyncio.Event().wait()


@pytest.mark.asyncio
async def test_every_provider_hanging_costs_one_timeout_not_the_sum(monkeypatch):
    monkeypatch.setattr("app.services.intelligence_router.ENRICHMENT_TIMEOUT_SECONDS", 0.2)
    service = router()
    service._get_predictions.side_effect = _hang
    service._get_causal_analysis.side_effect = _hang
    service._get_adaptive_context.side_effect = _hang
    with patch("app.services.intelligence_router.get_knowledge_graph_service") as graph:
        graph.return_value.explain_entity.side_effect = _hang
        started = time.monotonic()
        result = await service._run_enrichments("org-a", "review account", ALL,
                                                {"understanding": {"goal": "review"}, "retrieval_plan": {"x": 1}})
        elapsed = time.monotonic() - started
    # Four providers at 0.2 s each would take 0.8 s in sequence; in parallel it is one timeout.
    assert elapsed < 0.6, elapsed
    caps = result["capabilities"]
    assert set(caps) == set(CAPABILITY_NAMES)
    assert caps["predictive"]["data"]["reason"] == "timeout"
    assert caps["causal"]["data"]["reason"] == "timeout"
    assert caps["contextual"]["status"] == "available"


@pytest.mark.asyncio
async def test_same_turn_gives_the_same_routing_and_evidence():
    context = {"understanding": {"goal": "review", "temporal_references": ["last month"]},
               "graph_context": {"relatedEntities": [{"id": "customer-1"}]}}
    outputs = []
    for _ in range(3):
        with patch("app.services.intelligence_router.get_knowledge_graph_service"):
            result = await router()._run_enrichments("org-a", "review", ALL, dict(context))
        outputs.append((json.dumps(result["capabilities"], sort_keys=True, default=str),
                        intelligence_context_block(result)))
    assert outputs[0] == outputs[1] == outputs[2]


@pytest.mark.asyncio
async def test_a_slow_provider_never_delays_the_turn_beyond_the_bound(monkeypatch):
    monkeypatch.setattr("app.services.intelligence_router.ENRICHMENT_TIMEOUT_SECONDS", 0.1)
    service = router()

    async def slow(*_a):
        await asyncio.sleep(5)
        return {"status": "available"}

    service._get_causal_analysis.side_effect = slow
    started = time.monotonic()
    result = await service._run_enrichments("org-a", "why", {"requires_causal": True}, {"understanding": {}})
    assert time.monotonic() - started < 0.5
    assert result["capabilities"]["causal"]["data"]["reason"] == "timeout"
