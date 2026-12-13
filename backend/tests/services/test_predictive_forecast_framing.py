"""Owner decision 2026-12-13: admitted forecasts reach chat prompts framed as projections."""
import json

from app.services.intelligence_router import FORECAST_READING, intelligence_context_block


def _payload(block: str) -> dict:
    inner = block.split("<intelligence_evidence>", 1)[1].split("</intelligence_evidence>", 1)[0]
    return json.loads(inner)


def test_available_forecast_is_framed_as_not_a_fact():
    forecast = {"status": "available", "source": "predictive_operations", "advisory_only": True,
                "data": {"domain": "sales", "predictions": {"pipeline_forecast": {"status": "ok"}}}}
    slot = _payload(intelligence_context_block({"capabilities": {"predictive": forecast}}))["predictive"]
    assert slot["is_fact"] is False
    assert slot["reading"] == FORECAST_READING
    assert slot["data"] == forecast["data"]  # values pass through unchanged; nothing invented


def test_status_only_forecast_is_not_given_a_reading():
    block = intelligence_context_block({"capabilities": {"predictive": {
        "status": "insufficient_data", "source": "predictive_operations", "advisory_only": True}}})
    slot = _payload(block)["predictive"]
    assert "reading" not in slot
    assert "data" not in slot


def test_other_capabilities_are_unchanged():
    adaptive = {"status": "available", "source": "adaptive_learning", "advisory_only": True, "data": {"x": 1}}
    slot = _payload(intelligence_context_block({"capabilities": {"adaptive": adaptive}}))["adaptive"]
    assert slot == adaptive


def test_oversized_forecast_keeps_the_disclosure_in_the_excerpt():
    forecast = {"status": "available", "source": "predictive_operations", "advisory_only": True,
                "data": {"rows": ["x" * 50] * 80}}
    slot = _payload(intelligence_context_block({"capabilities": {"predictive": forecast}}))["predictive"]
    assert slot["truncated"] is True
    assert '"is_fact": false' in slot["excerpt"] and FORECAST_READING in slot["excerpt"]
