"""Server-only receiver for one observed recommendation on a persisted pending step."""
from dataclasses import dataclass

from fastapi import Request


@dataclass(frozen=True)
class PendingGoalStep:
    org_id: str
    actor_id: str
    environment: str
    environment_id: str
    objective_id: str
    plan_revision: str
    play_run_id: str
    workflow_id: str
    workflow_version_id: str
    run_hash: str
    run_id: str
    step_row_id: str
    step_key: str
    action_key: str


_PROCESS_REVIEWER = None


def install_process_reviewer(reviewer) -> None:
    """The reviewer used where no request exists (unattended continuation, event and schedule alike)."""
    global _PROCESS_REVIEWER
    _PROCESS_REVIEWER = reviewer


def process_reviewer():
    return _PROCESS_REVIEWER


def goal_recommendation_reviewer(request: Request):
    """The request path's reviewer: an app-level override (tests), else the process
    reviewer, so one installed reviewer serves manual Execute and continuation alike."""
    override = getattr(request.app.state, "goal_recommendation_reviewer", None)
    return override if override is not None else process_reviewer()


async def receive_pending_recommendation(client, reviewer, target: PendingGoalStep):
    """The reviewer must select for this target; the DB independently checks its attestation."""
    decision = await reviewer(target)
    observation = getattr(decision, "_observation", None)
    if observation is None:
        return
    scope = decision.scope
    if (scope.org_id != target.org_id or scope.environment != target.environment
            or decision.environment_id != target.environment_id or observation.scope != scope
            or observation.environment_id != target.environment_id or observation.action_key != target.action_key
            or observation.decision_id != decision.decision_id or observation.model != decision.requested_model):
        return
    client.rpc("register_nexus_observed_handoff", {
        **scope.rpc_args(), "p_environment_id": target.environment_id, "p_run_id": target.run_id,
        "p_step_row_id": target.step_row_id, "p_action_key": target.action_key,
        "p_decision_id": observation.decision_id, "p_model_call_id": observation.model_call_id,
        "p_model": observation.model, "p_provider": observation.provider,
        "p_recommendation_id": observation.recommendation_id,
    }).execute()
