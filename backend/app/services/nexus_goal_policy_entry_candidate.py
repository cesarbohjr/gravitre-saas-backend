"""Isolated composition candidate for Core's existing pending-Goal reviewer dependency."""
import asyncio
from dataclasses import dataclass
from typing import Any

from app.services.objective_review_shortlist import build_policy_default_shortlist
from app.services.nexus_policy_default_attest_candidate import attest_default_review


@dataclass(frozen=True, slots=True)
class PendingReviewRoute:
    org_id: str
    environment: str
    environment_id: str
    approved_default_model: str
    approved_default_provider: str
    selected_model: str
    # A real PlannerDecision belongs exclusively to the preexisting reader.
    learned_decision: Any = None


def compose_goal_review(*, resolve_route, load_shortlist_inputs, learned_review,
                        complete_advisory, attestor):
    """The policy/shortlist resolvers run server-side; missing permission stays dark."""
    if attestor is None:
        return None
    in_flight = set()

    async def review(target):
        key = (target.org_id, target.environment_id, target.run_id, target.step_row_id)
        if not all(key) or key in in_flight:
            return None
        in_flight.add(key)
        try:
            route = await resolve_route(target)
            if not isinstance(route, PendingReviewRoute) or (
                route.org_id, route.environment, route.environment_id
            ) != (target.org_id, target.environment, target.environment_id):
                return None
            if route.learned_decision is not None:
                # Never retry a rejected learned review with default provenance.
                return await learned_review(target, route.learned_decision)
            if (not route.approved_default_model or not route.approved_default_provider
                    or route.selected_model != route.approved_default_model):
                return None
            inputs = await load_shortlist_inputs(target)
            if not isinstance(inputs, dict):
                return None
            evidence = build_policy_default_shortlist(target=target, **inputs)
            if evidence is None:
                return None
            _options, selected = evidence
            # The policy-default path confirms the identity Core already chose.
            # It does not rank competing recommendations: keep the full scoped
            # shortlist in the attestation inputs but send only the selected
            # advisory identity to the confirmation adapter.
            moderated = await complete_advisory(
                target.org_id, route.approved_default_model, (selected,),
            )
            await asyncio.to_thread(
                attest_default_review, attestor, target=target,
                response=moderated, approved_model=route.approved_default_model,
                approved_provider=route.approved_default_provider, **inputs,
            )
            # Useful evidence is persisted by the attestor. The existing Core
            # receiver must not see this as a learned observation/approval.
            return None
        finally:
            in_flight.remove(key)

    return review

