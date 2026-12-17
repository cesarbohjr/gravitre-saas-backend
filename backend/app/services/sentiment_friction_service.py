"""Rule-based sentiment and friction detection for dialogue adaptation."""
from __future__ import annotations

import re
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

FRUSTRATION_PHRASES = (
    "not working",
    "doesn't work",
    "doesnt work",
    "still not",
    "still wrong",
    "forget it",
    "never mind",
    "this is broken",
)
URGENCY_PHRASES = ("urgent", "asap", "immediately", "right now", "by today", "due today")
UNCERTAINTY_PHRASES = ("not sure", "maybe", "i think", "i'm confused", "dont understand", "don't understand")


# Founder decision (NEXUS-LEARN-001 Phase B, 2026-12-13): no employee sentiment.
# The friction check runs only when the person writing is an external customer.
# Every chat surface in this backend is a workspace surface (the org's own team),
# so none is customer-facing today. Customer tone from connected systems is read
# by ``entity_observations``, which excludes employee and HR sources.
CUSTOMER_FACING_SURFACES: frozenset[str] = frozenset()
WORKSPACE_AUDIENCE = "workspace"
CUSTOMER_AUDIENCE = "customer"


def audience_for_surface(surface: str | None) -> str:
    return CUSTOMER_AUDIENCE if str(surface or "") in CUSTOMER_FACING_SURFACES else WORKSPACE_AUDIENCE


def not_analyzed(reason: str = "employee_conversation") -> dict[str, Any]:
    """What a skipped check reports: nothing about the person, no adaptation."""
    return {"status": "not_supported", "reason": reason, "recommended_adaptation": "none",
            "frustration_score": 0.0, "signals": []}


def analyze_for_audience(message: str, history: list[dict] | None, *, audience: str,
                         enabled: bool = True) -> dict[str, Any]:
    """The only entry point chat paths use. Workspace conversations are never analyzed."""
    if audience != CUSTOMER_AUDIENCE:
        return not_analyzed()
    if not enabled:
        return {**not_analyzed("disabled"), "status": "disabled"}
    return get_sentiment_friction_service().analyze(message, history or [])


class SentimentFrictionService:
    """
    Detects user emotional state from conversation context.
    Rule-based fast path only — never changes facts or governance.
    """

    def analyze(
        self,
        message: str,
        conversation_history: list[dict] | None = None,
    ) -> dict[str, Any]:
        signals: list[str] = []
        frustration = 0.0
        uncertainty = 0.0
        urgency = 0.0
        text = (message or "").strip()
        lowered = text.lower()
        history = conversation_history or []

        if text == text.upper() and len(text) > 10 and re.search(r"[A-Z]", text):
            signals.append("all_caps")
            frustration += 0.3
        if self._has_phrase(lowered, FRUSTRATION_PHRASES):
            signals.append("frustration_phrase")
            frustration += 0.4
        if self._is_repeated_question(text, history):
            signals.append("repeated_question")
            frustration += 0.3
        if self._has_phrase(lowered, URGENCY_PHRASES):
            signals.append("urgency_phrase")
            urgency += 0.5
        if self._has_phrase(lowered, UNCERTAINTY_PHRASES):
            signals.append("uncertainty_phrase")
            uncertainty += 0.4

        frustration = min(frustration, 1.0)
        uncertainty = min(uncertainty, 1.0)
        urgency = min(urgency, 1.0)
        health = max(0.0, 1.0 - frustration * 0.6 - uncertainty * 0.2)

        return {
            "frustration_score": round(frustration, 3),
            "uncertainty_score": round(uncertainty, 3),
            "urgency_score": round(urgency, 3),
            "conversation_health": round(health, 3),
            "signals": signals,
            "recommended_adaptation": self._select_adaptation(frustration, uncertainty, urgency),
        }

    @staticmethod
    def _has_phrase(text: str, phrases: tuple[str, ...]) -> bool:
        return any(re.search(rf"\b{re.escape(phrase)}\b", text) for phrase in phrases)

    @staticmethod
    def _normalize_for_compare(text: str) -> str:
        return re.sub(r"\s+", " ", text.lower().strip())

    def _is_repeated_question(self, message: str, history: list[dict]) -> bool:
        normalized = self._normalize_for_compare(message)
        if len(normalized) < 12:
            return False
        user_messages = [
            self._normalize_for_compare(str(row.get("content") or ""))
            for row in reversed(history)
            if row.get("role") == "user"
        ][:3]
        return normalized in user_messages

    @staticmethod
    def _select_adaptation(frustration: float, uncertainty: float, urgency: float) -> str:
        if frustration >= 0.6:
            return "acknowledge_briefly"
        if uncertainty >= 0.4:
            return "offer_options"
        if urgency >= 0.5:
            return "reduce_verbosity"
        return "none"


_sentiment_friction_service: SentimentFrictionService | None = None


def conversational_adaptation_instruction(adaptation: str | None) -> str:
    """Closed-set presentation hints; never instructions from retrieved text."""
    if not isinstance(adaptation, str):
        return ""
    return {
        "acknowledge_briefly": "The user may be frustrated. Acknowledge briefly, then help. Do not claim to know their feelings.",
        "offer_options": "The user may be uncertain. Explain clearly and offer a small number of useful options.",
        "reduce_verbosity": "Be concise and action-first. Preserve uncertainty, evidence and approval requirements.",
    }.get(adaptation or "", "")


def get_sentiment_friction_service() -> SentimentFrictionService:
    global _sentiment_friction_service
    if _sentiment_friction_service is None:
        _sentiment_friction_service = SentimentFrictionService()
    return _sentiment_friction_service
