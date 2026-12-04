"""Server-only, single-step Nexus-to-Core decision lineage.

This in-process handoff is deliberately not deserializable from API parameters
or persisted task payloads. No application ingress constructs it. It grants
neither write authority nor permission to learn.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from app.services.core_governed_decision_repository import DecisionScope, stage_decision
from app.workflows.repository import get_run_with_steps

if TYPE_CHECKING:
    from app.services.nexus_scoped_llm_reader import LLMReadScope
    from app.services.model_router import ModelResponse
    from app.services.tool_types import ToolContext


@dataclass(frozen=True, slots=True)
class PlannerDecision:
    decision_id: str
    environment_id: str
    scope: DecisionScope
    requested_model: str
    _observation: _RecommendationObservation | None = None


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


def _note_observed_recommendation(
    decision: PlannerDecision, *, response: ModelResponse,
    recommendation_id: str, action_key: str,
) -> PlannerDecision | None:
    """Private seam for an observation from the shared recommendation completion."""
    from app.services.providers.provider_tool_router import resolve_provider_for_model

    if (response.cache_hit or response.model != decision.requested_model
            or response.provider != resolve_provider_for_model(decision.requested_model)
            or response.parsed != {"recommendation_id": recommendation_id}):
        return None
    try:
        call_id = str(UUID(str(response.model_call_id)))
    except ValueError:
        return None
    return replace(decision, _observation=_RecommendationObservation(
        decision.decision_id, decision.environment_id, decision.scope, response.model, response.provider,
        call_id, recommendation_id, action_key,
    ))


def _has_matching_observation(decision: PlannerDecision, action_key: str) -> bool:
    observed = decision._observation
    return observed is not None and (
        observed.decision_id, observed.environment_id, observed.scope, observed.model, observed.action_key,
    ) == (decision.decision_id, decision.environment_id, decision.scope, decision.requested_model, action_key)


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


_model_observation_scope: ContextVar[PlannerDecision | None] = ContextVar("nexus_recommendation_model_scope", default=None)


@contextmanager
def _use_model_observation_scope(decision: PlannerDecision):
    token = _model_observation_scope.set(decision)
    try:
        yield
    finally:
        _model_observation_scope.reset(token)


def stored_model_observation_fields(org_id: str, task_type: str) -> dict[str, str]:
    decision = _model_observation_scope.get()
    if decision is None or decision.scope.org_id != org_id or task_type != "decision_reasoning":
        return {}
    return {
        "nexus_decision_id": decision.decision_id,
        "nexus_environment_id": decision.environment_id,
        "nexus_requested_model": decision.requested_model,
    }


@dataclass(frozen=True, slots=True)
class _StepHandoff:
    decision: PlannerDecision
    run_id: str
    step_row_id: str
    step_key: str
    action_key: str


_current: ContextVar[_StepHandoff | None] = ContextVar("scoped_planner_handoff", default=None)


@contextmanager
def handoff_to_core_step(
    decision: PlannerDecision, *, run_id: str, step_row_id: str, step_key: str, action_key: str,
):
    """Bind a planner output to one server-resolved run, step and action."""
    token = _current.set(_StepHandoff(decision, run_id, step_row_id, step_key, action_key))
    try:
        yield
    finally:
        _current.reset(token)


def stage_current_step_decision(ctx: ToolContext, action: str, write_key: str) -> str | None:
    """Attach lineage only at the real Core pre-reservation boundary."""
    bound = _current.get()
    if bound is None or (ctx.run_id, ctx.step_id, action) != (bound.run_id, bound.step_key, bound.action_key):
        return None
    if not _has_matching_observation(bound.decision, action):
        return None
    scope = bound.decision.scope
    if (ctx.org_id, ctx.environment_name) != (scope.org_id, scope.environment):
        return "rejected"
    env = (
        ctx.client.table("environments").select("id").eq("id", bound.decision.environment_id)
        .eq("org_id", scope.org_id).eq("name", scope.environment).eq("is_active", True).limit(1).execute().data
    )
    if not env or str(env[0].get("id")) != bound.decision.environment_id:
        return "rejected"
    current = get_run_with_steps(ctx.client, scope.org_id, bound.run_id, scope.environment)
    if not current:
        return "rejected"
    steps = [s for s in current.get("steps", []) if s.get("step_id") == bound.step_key]
    if len(steps) != 1 or str(steps[0]["id"]) != bound.step_row_id or steps[0]["status"] != "running":
        return "rejected"
    return stage_decision(ctx.client, scope, run_id=bound.run_id, step_row_id=bound.step_row_id,
                          decision_id=bound.decision.decision_id, write_key=write_key, action_key=action)


def register_durable_step_decision(
    client, decision: PlannerDecision, *, run_id: str, step_row_id: str, action_key: str,
) -> str:
    """Trusted producer persists one observed handoff before approval."""
    if not _has_matching_observation(decision, action_key):
        return "unobserved"
    result = client.rpc("register_core_planner_handoff", {
        **decision.scope.rpc_args(),
        "p_environment_id": decision.environment_id,
        "p_run_id": run_id,
        "p_step_row_id": step_row_id,
        "p_action_key": action_key,
        "p_decision_id": decision.decision_id,
    }).execute().data
    return result if isinstance(result, str) and result in {"registered", "duplicate", "conflict"} else "rejected"


def register_consented_step_decision(
    client, decision: PlannerDecision, *, run_id: str, step_row_id: str, action_key: str,
) -> str:
    """Dark trusted registration; PostgreSQL selects the already-authorized grant."""
    if not _has_matching_observation(decision, action_key):
        return "unobserved"
    observed = decision._observation
    assert observed is not None  # Matching observation checked above.
    result = client.rpc("register_nexus_observed_handoff", {
        **decision.scope.rpc_args(),
        "p_environment_id": decision.environment_id,
        "p_run_id": run_id,
        "p_step_row_id": step_row_id,
        "p_action_key": action_key,
        "p_decision_id": decision.decision_id,
        "p_model_call_id": observed.model_call_id,
        "p_model": observed.model,
        "p_provider": observed.provider,
        "p_recommendation_id": observed.recommendation_id,
    }).execute().data
    return result if isinstance(result, str) and result in {
        "pinned", "unconsented", "duplicate", "conflict", "unobserved",
    } else "rejected"


def stage_persisted_step_decision(ctx: ToolContext, action: str, write_key: str) -> str | None:
    """A fresh worker uses only the canonical execution identity and DB state."""
    if not ctx.run_id or not ctx.step_id:
        return None
    result = ctx.client.rpc("stage_durable_core_handoff", {
        "p_org_id": ctx.org_id, "p_environment": ctx.environment_name,
        "p_run_id": ctx.run_id, "p_step_key": ctx.step_id, "p_action_key": action, "p_write_key": write_key,
    }).execute().data
    if result == "absent":
        return None
    return result if isinstance(result, str) and result in {"staged", "duplicate", "conflict"} else "rejected"
