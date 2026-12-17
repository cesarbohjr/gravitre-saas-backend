"""NEXUS-DG-001: outcome learning credits only enrichments that contributed.

The route strategy key is the arm that outcome learning (strategy ledger,
org learning profile, outcome coordinator) credits. A failed, timed-out or
ineligible enrichment returns a status stub; crediting it as "graph", "pred"
or "causal" would attribute outcomes to capabilities that never ran.
"""
from __future__ import annotations

import pytest

from app.services.learning_strategy_keys import build_route_strategy_key, enrichment_contributed

SELECTION = {"primary_model": "llm", "llm_tier": "standard"}
CLS = {"intent": "question_answering"}
NONE = "route:question_answering:llm:standard:no_graph:no_pred:no_causal:no_web"


@pytest.mark.parametrize("stub", [
    {"status": "unavailable", "reason": "timeout", "advisory_only": True},
    {"status": "unavailable", "reason": "provider_error", "advisory_only": True},
    {"status": "not_available", "reason": "unsupported_domain", "advisory_only": True},
    {"status": "insufficient_data", "advisory_only": True},
    {"status": "insufficient_entity_match", "advisory_only": True},
    {"status": "correlational_insufficient_data", "advisory_only": True},
    {"status": "missing_entity"}, {"status": "deferred"}, {"status": "disabled"},
], ids=lambda s: f"{s['status']}:{s.get('reason', '')}")
def test_status_stubs_are_not_credited(stub):
    key = build_route_strategy_key(SELECTION, CLS, {"graph": stub, "prediction": stub, "causal": stub, "web": stub})
    assert key == NONE


def test_delivered_evidence_is_credited():
    enrichments = {
        "graph": {"entityType": "deal", "entityId": "d1", "relatedEntities": [], "advisory_only": True},
        "prediction": {"status": "available", "predictions": {"m": {"status": "ok"}}},
        "causal": {"status": "correlational_fallback", "model": "outcome_attribution_v8"},
        "web": {"findings": [{"url": "https://example.test"}]},
    }
    assert build_route_strategy_key(SELECTION, CLS, enrichments) == (
        "route:question_answering:llm:standard:graph:pred:causal:web")


def test_each_dimension_is_attributed_independently():
    key = build_route_strategy_key(SELECTION, CLS, {
        "graph": {"status": "unavailable"}, "prediction": {"status": "available"},
        "causal": {"status": "ok"}, "web": None})
    assert key == "route:question_answering:llm:standard:no_graph:pred:causal:no_web"


def test_contribution_rule():
    assert enrichment_contributed({"nodes": 1}) and enrichment_contributed(True)
    assert not enrichment_contributed({}) and not enrichment_contributed(None)
    assert not enrichment_contributed({"status": None})

@pytest.mark.parametrize("stub", [
    {"status": ["available"]}, {"status": {"name": "ok"}},
    {"status": 7}, {"status": None},
    {"status": "ok", "used_fallback": True},
    {"status": "available", "used_fallback": True},
    {"status": "not_verified", "predictions": {"m": {"status": "ok"}}},
])
def test_malformed_or_fallback_status_cannot_receive_learning_credit(stub):
    assert not enrichment_contributed(stub)
    assert build_route_strategy_key(SELECTION, CLS,
        {k: stub for k in ("graph", "prediction", "causal", "web")}) == NONE


def test_invalid_enrichment_isolated_from_other_real_evidence():
    assert build_route_strategy_key(SELECTION, CLS, {
        "graph": {"status": ["ok"]},
        "prediction": {"status": "available", "predictions": {"m": {"status": "ok"}}},
        "causal": {"status": "correlational_fallback", "model": "outcome_attribution_v8"},
        "web": {"status": "unavailable", "findings": [{"url": "https://example.test"}]},
    }) == "route:question_answering:llm:standard:no_graph:pred:causal:no_web"
