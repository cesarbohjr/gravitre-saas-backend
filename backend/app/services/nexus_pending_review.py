"""Internal one-target bridge from a scoped reviewer to Core's pending-step receiver."""
from dataclasses import replace

from app.services.nexus_planner_decision import _RecommendationObservation

from app.services.providers.provider_tool_router import resolve_provider_for_model


def bind_pending_review(target, decision, selected, shortlist, *, reviewer, router, attestor_client):
    """Bind server-owned inputs for one receiver invocation on its event loop."""
    attempted = False

    async def review(candidate_target):
        nonlocal attempted
        if (candidate_target != target or attempted or decision._observation is not None
                or decision.scope.org_id != target.org_id or decision.scope.environment != target.environment
                or decision.environment_id != target.environment_id or selected.org_id != target.org_id
                or selected.action_key != target.action_key or selected not in shortlist):
            return None
        attempted = True
        call_id = await reviewer.review_scoped_recommendation(
            target.org_id, decision, shortlist, selected=selected, router=router,
            attestor_client=attestor_client,
        )
        if call_id is None:
            return None
        observation = _RecommendationObservation(
            decision.decision_id, decision.environment_id, decision.scope, decision.requested_model,
            resolve_provider_for_model(decision.requested_model), call_id,
            selected.recommendation_id, selected.action_key,
        )
        return replace(decision, _observation=observation)

    return review
