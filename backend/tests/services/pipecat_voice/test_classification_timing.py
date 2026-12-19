"""Core V2 and V4: the acceptance sink's classification stage timing."""
from __future__ import annotations

import time
from types import SimpleNamespace

from app.services.pipecat_voice.backchannel_turn_strategy import (
    BackchannelClassification,
    BackchannelDecision,
)
from app.services.pipecat_voice.pipeline import classification_timing


def _decision(started, decided=2.0):
    return BackchannelDecision(
        classification=BackchannelClassification.INTERRUPTION, text='', bot_was_speaking=True,
        decision_latency_ms=decided, resolved_by_timeout=False, pending_started_at=started)


def test_latency_is_measured_when_the_sink_stamps_not_at_the_decision():
    # Core V4: turn-start handlers ran after the decision; the stamp is later
    # by their time, so the latency must be too.
    payload = classification_timing(_decision(time.monotonic() - 0.030), SimpleNamespace())
    assert payload['decided_latency_ms'] == 2.0
    assert 30.0 <= payload['decision_latency_ms'] < 1000.0
    assert 'provider_receipt_age_ms' not in payload


def test_without_an_opening_time_the_decided_latency_is_used():
    assert classification_timing(_decision(None, 7.5), SimpleNamespace())['decision_latency_ms'] == 7.5
    future = time.monotonic() + 10
    assert classification_timing(_decision(future, 7.5), SimpleNamespace())['decision_latency_ms'] == 7.5


def test_provider_receipt_age_is_reported_only_for_this_turn():
    # Core V2: the time from the provider's cancel event to the graded stamp.
    received = time.monotonic_ns() - 12_000_000
    stt = SimpleNamespace(_dispatch_turn_index=4,
                          control_timing={'turn_index': 4, 'provider_cancel_received_ns': received})
    payload = classification_timing(_decision(time.monotonic()), stt)
    assert 12.0 <= payload['provider_receipt_age_ms'] < 1000.0
    stt.control_timing = {'turn_index': 3, 'provider_cancel_received_ns': received}
    assert 'provider_receipt_age_ms' not in classification_timing(_decision(time.monotonic()), stt)
    stt.control_timing = {'turn_index': 4, 'provider_cancel_received_ns': None}
    assert 'provider_receipt_age_ms' not in classification_timing(_decision(time.monotonic()), stt)
