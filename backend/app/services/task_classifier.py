"""Task classification with pipeline routing flags — wraps IntentClassifier / classify_query."""
from __future__ import annotations

import re
from typing import Any

from app.core.logging import get_logger
from app.config import Settings, get_settings
from app.services.confidence_honesty import (
    CONFIDENCE_SOURCE_HEURISTIC,
    CONFIDENCE_SOURCE_MODEL,
    LIVE_PATH_HEURISTIC,
    LIVE_PATH_LOADED_ARTIFACT,
)
from app.services.user_intelligence import classify_query
from app.services.word_match import mentions

REVENUE_PATTERN = re.compile(r"revenue|mrr|arr|churn|forecast|pipeline|deal", re.I)
WORKFLOW_PATTERN = re.compile(r"workflow|run|execute|automation|approve", re.I)
CRM_PATTERN = re.compile(r"contact|deal|account|hubspot|salesforce|crm", re.I)
RELATIONSHIP_PATTERN = re.compile(
    r"\b(how\s+(is|are|does|do).{0,120}(related|connected|linked|tied)|"
    r"relationship\s+between|what\s+connects|connection\s+between)\b",
    re.I | re.DOTALL,
)

# "How did my workflow Close out ticket go?" reads runs that already happened. It asks for no new work.
# Anything said after the question may be a request, so it falls through to the other rules.
RUN_STATUS_QUESTION = re.compile(
    r"^(?![\s\S]*\bplan\b)(?![\s\S]*(?:[?.!,;:\n—–]|\s-|\s[(/]|\b(?:and|then|if|also|but|because|please|so)\b)\s*\w)(?![\s\S]*\b(?:again|re-?run|retry|restart|cancel)\b)"
    r"\W*(?:how\s+did|did|what\s+happened\s+(?:to|with|in)|what(?:'s|\s+is)\s+the\s+(?:status|progress|state)\s+of)\s+"
    r"(?:my|our|the|that|this)\s+(?:[\w-]+\s+){0,3}(?:workflows?|runs?|plays?)\b",
    re.I,
)

logger = get_logger(__name__)

TASK_TYPE_PIPELINE_MAP: dict[str, dict[str, Any]] = {
    "question_answering": {
        "requires_prediction": False,
        "requires_causal": False,
        "requires_graph": False,
        "requires_action": False,
        "requires_web_search": False,
        "risk_level": "low",
        "latency_target": "tier_1",
    },
    "data_analysis": {
        "requires_prediction": True,
        "requires_causal": True,
        "requires_graph": False,
        "requires_action": False,
        "requires_web_search": False,
        "risk_level": "low",
        "latency_target": "tier_2",
    },
    "workflow_execution": {
        "requires_prediction": False,
        "requires_causal": False,
        "requires_graph": False,
        "requires_action": True,
        "requires_approval": True,
        "requires_web_search": False,
        "risk_level": "medium",
        "latency_target": "tier_3",
    },
    "crm_lookup": {
        "requires_prediction": False,
        "requires_causal": False,
        "requires_graph": True,
        "requires_action": False,
        "requires_web_search": False,
        "risk_level": "low",
        "latency_target": "tier_1",
    },
    "analytics": {
        "requires_prediction": True,
        "requires_causal": True,
        "requires_graph": False,
        "requires_action": False,
        "requires_web_search": False,
        "risk_level": "low",
        "latency_target": "tier_2",
    },
    "general": {
        "requires_prediction": False,
        "requires_causal": False,
        "requires_graph": False,
        "requires_action": False,
        "requires_web_search": False,
        "risk_level": "low",
        "latency_target": "tier_1",
    },
    "workflow_planning": {
        "requires_prediction": False,
        "requires_causal": False,
        "requires_graph": False,
        "requires_action": False,
        "requires_web_search": False,
        "risk_level": "low",
        "latency_target": "tier_2",
    },
}

_CATEGORY_TO_INTENT = {
    "workflow_status": "workflow_execution",
    "analytics": "data_analysis",
    "connector_health": "crm_lookup",
    "help": "question_answering",
    "general": "question_answering",
}


def _intent_artifact_ready(classifier: Any) -> bool:
    """True only when a real trained text artifact is loaded (not an empty catalog shell)."""
    return (
        getattr(classifier, "vectorizer", None) is not None
        and getattr(classifier, "model", None) is not None
    )


def _confidence_from_probs(probs: list[dict[str, float]] | None, label: str) -> float:
    """Only the nominated label's own probability can support its route."""
    if not probs or not isinstance(probs[0], dict):
        return 0.0
    value = probs[0].get(label)
    if type(value) not in (int, float) or not 0 <= value <= 1:
        return 0.0
    return float(value)


class TaskClassifier:
    """
    Extends IntentClassifier output with pipeline routing flags.
    Does NOT replace IntentClassifier — wraps loaded artifact + rule fallback.

    Module C / STA-331: never treat catalog TRAINED as a live model score.
    Confidence and live_inference_path reflect the real inference path only.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def classify(
        self,
        org_id: str,
        request: str,
        conversation_history: list[dict] | None = None,
        understanding: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        _ = conversation_history
        base = await self._classify_with_ml(org_id, request)
        intent = str(base.get("intent") or "question_answering")
        if understanding:
            dept = understanding.get("department_inference")
            if dept and not base.get("department"):
                base["department"] = dept
            if understanding.get("conversational_create"):
                intent = "workflow_planning"
            elif understanding.get("expected_output_format") == "plan":
                intent = "workflow_planning"
            elif understanding.get("expected_output_format") == "action":
                pipeline_action = TASK_TYPE_PIPELINE_MAP["workflow_execution"]
                base.update(pipeline_action)
                intent = "workflow_execution"
        pipeline_source = (
            TASK_TYPE_PIPELINE_MAP[intent]
            if intent in TASK_TYPE_PIPELINE_MAP
            else TASK_TYPE_PIPELINE_MAP["general"]
        )
        pipeline_flags = dict(pipeline_source)
        if understanding and understanding.get("conversational_create"):
            workflow_planning_flags = TASK_TYPE_PIPELINE_MAP["workflow_planning"]
            pipeline_flags = dict(workflow_planning_flags)
            intent = "workflow_planning"
        elif RELATIONSHIP_PATTERN.search(request):
            pipeline_flags["requires_graph"] = True
            intent = "relationship_lookup"
            pipeline_flags.setdefault("requires_causal", True)
        elif REVENUE_PATTERN.search(request):
            pipeline_flags.update(TASK_TYPE_PIPELINE_MAP["data_analysis"])
            intent = "data_analysis"
        elif RUN_STATUS_QUESTION.search(request):
            # Reading a past run is not an action, so the turn needs no plan and no approval.
            pipeline_flags = {**TASK_TYPE_PIPELINE_MAP["question_answering"], "requires_approval": False}
            intent = "question_answering"
        elif WORKFLOW_PATTERN.search(request) and "what should" not in request.lower():
            if not (understanding and understanding.get("conversational_create")):
                pipeline_flags.update(TASK_TYPE_PIPELINE_MAP["workflow_execution"])
                intent = "workflow_execution"
        elif CRM_PATTERN.search(request):
            pipeline_flags.setdefault("requires_graph", True)
            if intent == "question_answering":
                intent = "crm_lookup"
                pipeline_flags.update(TASK_TYPE_PIPELINE_MAP["crm_lookup"])

        from app.services.assistant_availability import is_external_or_general_question, is_web_search_configured

        if is_external_or_general_question(request) and is_web_search_configured(self.settings):
            pipeline_flags["requires_web_search"] = True

        department = base.get("department")
        domain_context = (understanding or {}).get("domain") if understanding else None
        if domain_context:
            base["domain"] = domain_context
            if domain_context.get("routing_active") and domain_context.get("department_key"):
                department = domain_context.get("department_key")
            elif domain_context.get("department_key") and not department:
                department = domain_context.get("department_key")
        if not department and understanding:
            department = understanding.get("department_inference")
        if not department:
            for dept in ("finance", "sales", "marketing", "hr", "engineering", "support"):
                if mentions(request, dept):
                    department = dept
                    break

        return {
            **base,
            **pipeline_flags,
            "intent": intent,
            "department": department,
            "request": request,
            "understanding": understanding or {},
            "domain": domain_context or base.get("domain"),
        }

    async def _classify_with_ml(self, org_id: str, request: str) -> dict[str, Any]:
        category = classify_query(request)
        intent = _CATEGORY_TO_INTENT.get(category, "question_answering")
        confidence = 0.55
        source = "rule_based_classify_query"
        confidence_is_estimate = True
        live_path = LIVE_PATH_HEURISTIC
        artifact_loaded = False

        try:
            from app.ml.model_catalog import load_org_trained_catalog_model

            classifier = await load_org_trained_catalog_model(
                org_id, "intent_classifier", settings=self.settings
            )
            if _intent_artifact_ready(classifier):
                artifact_loaded = True
                preds, probs = await classifier.predict_text(
                    [request], return_probabilities=True
                )
                if preds and isinstance(preds[0], str) and preds[0]:
                    from app.services.clarification_engine import ClarificationEngine

                    predicted = preds[0]
                    score = _confidence_from_probs(probs, predicted)
                    # Keep the complete rule result below the router's ambiguity
                    # threshold. Loading a model and using its label are distinct.
                    if score >= ClarificationEngine.CLARIFICATION_THRESHOLD:
                        category = predicted
                        intent = _CATEGORY_TO_INTENT.get(predicted, predicted)
                        if intent not in TASK_TYPE_PIPELINE_MAP:
                            intent = "question_answering"
                        confidence = score
                        source = CONFIDENCE_SOURCE_MODEL
                        confidence_is_estimate = False
                        live_path = LIVE_PATH_LOADED_ARTIFACT
        except Exception as exc:  # noqa: BLE001 - the rules answer
            logger.warning("intent_model_not_used org_id=%s error=%s", org_id, type(exc).__name__)

        return {
            "intent": intent,
            "query_category": category,
            "classification_confidence": confidence,
            "classification_source": source,
            "confidence_is_estimate": confidence_is_estimate,
            "confidence_source": (
                CONFIDENCE_SOURCE_MODEL if artifact_loaded and not confidence_is_estimate
                else CONFIDENCE_SOURCE_HEURISTIC
            ),
            "live_inference_path": live_path,
            "artifact_loaded": artifact_loaded,
        }


_task_classifier: TaskClassifier | None = None


def get_task_classifier(settings: Settings | None = None) -> TaskClassifier:
    global _task_classifier
    if _task_classifier is None or settings is not None:
        _task_classifier = TaskClassifier(settings)
    return _task_classifier
