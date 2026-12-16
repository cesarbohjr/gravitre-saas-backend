"""Read-only provenance for a policy-default advisory review.

This is not a learned PlannerDecision, an approval, or a credit. It deliberately
cannot be used by the existing learned-model handoff RPC.
"""
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class PolicyDefaultReview:
    org_id: str
    environment_id: str
    objective_id: str
    revision_id: str
    run_id: str
    step_row_id: str
    action_key: str
    recommendation_id: str
    model_call_id: str
    option_count: int
    selection_basis: str = "policy_default"
    learned_model_choice: bool = False


def observe_policy_default(target, shortlist, selected, response, *, approved_model, approved_provider):
    """Identify the advisory decision only after the existing router moderated its output."""
    if (not isinstance(shortlist, tuple) or not 1 <= len(shortlist) <= 5
            or selected not in shortlist or not approved_model or not approved_provider):
        return None
    keys = set()
    for option in shortlist:
        value = getattr(option, "recommendation_id", None)
        if (getattr(option, "org_id", None) != target.org_id or not isinstance(value, str)
                or not 0 < len(value) <= 120 or value != value.strip() or value in keys):
            return None
        keys.add(value)
    if (selected.action_key != target.action_key or getattr(response, "cache_hit", None) is not False
            or getattr(response, "used_fallback", False) is not False
            or getattr(response, "model", None) != approved_model or getattr(response, "provider", None) != approved_provider
            or getattr(response, "parsed", None) != {"recommendation_id": selected.recommendation_id}):
        return None
    try:
        call_id = str(UUID(str(response.model_call_id)))
        if UUID(call_id).int == 0:
            return None
    except (AttributeError, TypeError, ValueError):
        return None
    return PolicyDefaultReview(target.org_id, target.environment_id, target.objective_id,
                               target.plan_revision, target.run_id, target.step_row_id, target.action_key,
                               selected.recommendation_id, call_id, len(shortlist))

