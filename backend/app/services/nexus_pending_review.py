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


def build_pending_goal_reviewer(*, resolve_decision, resolve_shortlist, reviewer, router, attestor_client):
    """Compose already-authorized server dependencies for the persisted Goal step.

    The scope decision and shortlist must come from existing product readers.
    Missing eligibility or a scoped attestor is not permission to guess a decision.
    """
    if attestor_client is None:
        return None

    async def review(target):
        decision = await resolve_decision(target)
        if (
            decision is None or decision.scope.org_id != target.org_id
            or decision.scope.environment != target.environment
            or decision.environment_id != target.environment_id
        ):
            return None
        evidence = await resolve_shortlist(target)
        if evidence is None:
            return None
        options, selected = evidence
        if not isinstance(options, tuple) or not 2 <= len(options) <= 5:
            return None
        return await bind_pending_review(
            target, decision, selected, options,
            reviewer=reviewer, router=router, attestor_client=attestor_client,
        )(target)

    return review


def scoped_pending_decision_resolver(selector, load_review_policy):
    """Ask the existing scoped selector; never manufacture a decision for a default pick."""
    from app.services.nexus_scoped_llm_reader import LLMReadScope

    async def resolve(target):
        resolved = await load_review_policy(target)
        if resolved is None:
            return None
        scope, classification = resolved
        if (
            not isinstance(scope, LLMReadScope)
            or scope.environment != target.environment or scope.environment_id != target.environment_id
            or not isinstance(classification, dict) or classification.get("intent") != "objective_review"
            or classification.get("risk_level") != "low"
        ):
            return None
        _, decision = await selector.select_scoped_llm_with_decision(target.org_id, classification, scope)
        if (
            decision is None or decision.scope.org_id != target.org_id
            or decision.scope.environment != target.environment or decision.environment_id != target.environment_id
            or decision.scope.policy_version != scope.policy_version
        ):
            return None
        return decision

    return resolve
