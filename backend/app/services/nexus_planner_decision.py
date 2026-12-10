"""Internal decision value issued only after the scoped selector changes the policy-approved concrete model."""
from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4
from app.services.nexus_scoped_llm_reader import LLMReadScope

@dataclass(frozen=True, slots=True)
class DecisionScope:
    org_id: str
    environment: str
    consumer: str
    policy_version: str
    segment_key: str
    selected_key: str

    def rpc_args(self) -> dict[str, str]:
        return {
            "p_org_id": self.org_id, "p_environment": self.environment,
            "p_consumer": self.consumer, "p_policy_version": self.policy_version,
            "p_segment_key": self.segment_key, "p_selected_key": self.selected_key,
        }


@dataclass(frozen=True, slots=True)
class _RecommendationObservation:
    decision_id: str
    environment_id: str
    scope: DecisionScope
    model: str
    provider: str
    model_call_id: str
    recommendation_id: str
    action_key: str


@dataclass(frozen=True, slots=True)
class PlannerDecision:
    decision_id: str
    environment_id: str
    scope: DecisionScope
    requested_model: str
    _observation: _RecommendationObservation | None = None


def issue_planner_decision(
    org_id: str, read_scope: LLMReadScope, segment_key: str, selected_key: str, requested_model: str,
) -> PlannerDecision:
    """Called by the selector only after a scoped choice survives policy."""
    return PlannerDecision(
        str(uuid4()), read_scope.environment_id,
        DecisionScope(org_id, read_scope.environment, "model-selector",
                      read_scope.policy_version, segment_key, selected_key),
        requested_model,
    )
