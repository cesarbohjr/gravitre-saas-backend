"""Strategic conversational planning — goals, risks, dependencies, approvals."""
from __future__ import annotations

import re
from typing import Any

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.chat_connector_models import LIST_CREATE_INTENT
from app.services.decision_intelligence_service import get_decision_intelligence_service
from app.services.reasoning_planner_service import get_reasoning_planner_service
from app.services.task_classifier import RUN_STATUS_QUESTION

logger = get_logger(__name__)

# Concrete single-action connector writes already have a governed path
# (ReAct write gate / chat connector awaiting_confirm). Advisory strategic
# scaffolding for these intents dead-ends: create_plan writes current_plan
# with "Clarify → Gather → Draft → Execute after approval" steps, ReAct never
# calls the write tool, and pending_task stays null.
_DIRECT_CONNECTOR_WRITE_INTENT = re.compile(
    r"(?:"
    r"\b(?:create|add|update|delete|remove)\s+(?:a\s+|an\s+|the\s+)?(?:hubspot\s+|salesforce\s+|apollo\s+)?"
    r"(?:contact|deal|company|ticket|issue|page|event|task|note)\b"
    r"|\b(?:send|post)\s+(?:a\s+|an\s+|the\s+)?(?:slack\s+)?(?:message|email|dm)\b"
    r"|\b(?:invite|add)\s+(?:\w+\s+){0,4}(?:to|into)\s+(?:a\s+|the\s+)?(?:channel|slack|list)\b"
    r")",
    re.I,
)

# Multi-step advisory planning — keep specific phrases; bare "plan"/"strategy"
# false-trigger concrete writes ("please plan the steps before executing").
_STRATEGIC_PLAN_PHRASES = (
    "improve",
    "increase",
    "reduce",
    "optimize",
    "strategic plan",
    "make a plan",
    "draft a plan",
    "build a plan",
    "create a plan",
    "multi-step plan",
    "planning roadmap",
    "how can we",
    "what should we",
    "roadmap",
    "prioritize",
)


# Plan-first / advisory language — do not treat as execute-now connector write.
ADVISORY_PLAN_FIRST = re.compile(
    r"(?:show the plan first|do not execute(?:\s+yet)?|don'?t execute(?:\s+yet)?"
    r"|\bplan only\b|\badvisory\b|without executing|before executing)",
    re.I,
)


# "How is my goal reduce SLA breaches doing?" reads a saved Goal. The Goal's own name
# holds the planning words, and a plan staged for it would sit open over the next turn.
_GOAL_STATUS_QUESTION = re.compile(
    r"^(?!.*\bplan\b)\W*(?:how(?:'s|\s+is|\s+are)|what(?:'s|\s+is)\s+the\s+(?:status|progress|state)|"
    r"any\s+(?:update|progress|news)|where\s+(?:is|are))\s+(?:(?:of|on|with|for)\s+)?(?:my|our|the)\s+(?:[\w-]+\s+){0,3}(?:goals?|objectives?)\b",
    re.I,
)


def is_advisory_plan_first(query: str) -> bool:
    """True when the user asked for a plan without execution."""
    return bool(ADVISORY_PLAN_FIRST.search(query or ""))


def is_direct_connector_write_intent(query: str) -> bool:
    """True when the query is a concrete connector write, not multi-step strategy."""
    text = (query or "").strip()
    if not text:
        return False
    if LIST_CREATE_INTENT.search(text):
        # Imperative list-create ("Create a contact list…") is execute-now even with plan-first phrasing.
        if re.match(r"^\s*(?:create|add)\b", text, re.I):
            return True
        if is_advisory_plan_first(text):
            return False
        return True
    if is_advisory_plan_first(text):
        return False
    return bool(_DIRECT_CONNECTOR_WRITE_INTENT.search(text))


class ConversationalPlanningEngine:
    """Structured strategic plans over ReasoningPlannerService + decision intelligence."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._planner = get_reasoning_planner_service(self.settings)
        self._decision = get_decision_intelligence_service(self.settings)

    async def should_plan(self, classification: dict[str, Any], query: str) -> bool:
        # Shape (b): do not detour governed writes into advisory scaffolding.
        if is_direct_connector_write_intent(query):
            return False
        if _GOAL_STATUS_QUESTION.search(query or "") or RUN_STATUS_QUESTION.search(query or ""):
            return False
        # Business objectives ("reduce SLA breaches", "150 qualified leads a month")
        # are planned once, by the kernel's objective planner, and persisted as the
        # conversation's active objective. Staging a second advisory current_plan for
        # the same turn would give the user two plans for one objective.
        from app.services.objective_capability_composer import looks_like_objective

        if looks_like_objective(query):
            return False
        # Plan-first / advisory language stages current_plan when paired with a strategic goal.
        if is_advisory_plan_first(query):
            lowered = query.lower()
            return any(phrase in lowered for phrase in _STRATEGIC_PLAN_PHRASES)
        intent = str(classification.get("intent") or "")
        if classification.get("requires_action") and intent in {"workflow_execution", "optimization"}:
            return True
        lowered = query.lower()
        return any(phrase in lowered for phrase in _STRATEGIC_PLAN_PHRASES)

    async def create_plan(
        self,
        org_id: str,
        user_id: str,
        conversation_id: str,
        goal: str,
        context: dict[str, Any],
    ) -> dict[str, Any]:
        plan = await self._planner.create_plan(org_id, user_id, conversation_id, goal, context)
        risks_payload = await self._decision.recommend_next_action(org_id, goal)
        recommendations = risks_payload.get("recommendations") or []
        plan["risks"] = [
            {
                "title": row.get("title") or row.get("action"),
                "summary": row.get("rationale") or row.get("description"),
                "severity": row.get("estimated_impact") or "medium",
                "confidence": row.get("confidence"),
            }
            for row in recommendations
        ]
        plan["dependencies"] = self._extract_dependencies(plan.get("steps") or [])
        plan["approvals_required"] = [
            step.get("step_id")
            for step in (plan.get("steps") or [])
            if step.get("requires_approval") or step.get("risk_level") in {"high", "critical"}
        ]
        plan["expected_outcomes"] = [
            row.get("estimated_impact")
            for row in recommendations
            if row.get("estimated_impact")
        ]
        from app.services.confidence_honesty import (
            CONFIDENCE_SOURCE_HEURISTIC,
            CONFIDENCE_SOURCE_INSUFFICIENT,
            label_confidence,
        )

        if recommendations:
            scores = [
                float(row["confidence"])
                for row in recommendations
                if row.get("confidence") is not None
            ]
            if scores:
                labeled = label_confidence(
                    round(sum(scores) / len(scores), 4),
                    source=CONFIDENCE_SOURCE_HEURISTIC,
                    is_estimate=True,
                )
            else:
                labeled = label_confidence(None, source=CONFIDENCE_SOURCE_INSUFFICIENT)
        elif plan.get("confidence") is not None:
            labeled = label_confidence(
                float(plan["confidence"]),
                source=str(plan.get("confidence_source") or CONFIDENCE_SOURCE_HEURISTIC),
                is_estimate=bool(plan.get("confidence_is_estimate", True)),
            )
        else:
            labeled = label_confidence(None, source=CONFIDENCE_SOURCE_INSUFFICIENT)
        plan.update(labeled)
        plan["goal"] = goal
        return plan

    def format_plan_section(self, plan: dict[str, Any]) -> str:
        if not plan:
            return ""
        lines = [f"Goal: {plan.get('goal') or plan.get('title') or 'Strategic plan'}"]
        steps = plan.get("steps") or []
        if steps:
            lines.append("Steps:")
            for step in steps[:8]:
                lines.append(
                    f"- {step.get('step_id') or step.get('title')}: {step.get('description') or step.get('action') or ''}"
                )
        risks = plan.get("risks") or []
        if risks:
            lines.append("Risks:")
            for risk in risks[:5]:
                lines.append(f"- {risk.get('title')}: {risk.get('summary') or risk.get('severity')}")
        if plan.get("approvals_required"):
            lines.append(f"Approvals required: {', '.join(plan['approvals_required'])}")
        if plan.get("confidence") is not None:
            lines.append(f"Plan confidence: {plan['confidence']}")
        return "\n".join(lines)

    @staticmethod
    def _extract_dependencies(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        deps: list[dict[str, Any]] = []
        for step in steps:
            step_deps = step.get("dependencies") or []
            if step_deps:
                deps.append({"step_id": step.get("step_id"), "depends_on": step_deps})
        return deps


_engine: ConversationalPlanningEngine | None = None


def get_conversational_planning_engine(settings: Settings | None = None) -> ConversationalPlanningEngine:
    global _engine
    if _engine is None or settings is not None:
        _engine = ConversationalPlanningEngine(settings)
    return _engine
