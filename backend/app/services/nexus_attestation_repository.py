"""Database boundary for a server-selected, post-moderation recommendation."""
from uuid import UUID

from postgrest.exceptions import APIError


def attest_observed_recommendation(
    attestor_client, *, model_call_id: UUID, org_id: UUID, environment_id: UUID,
    decision_id: UUID, model: str, provider: str, recommendation_id: str, action_key: str,
) -> bool:
    """A missing mapping or denied RPC yields no observation for registration."""
    if attestor_client is None:
        return False
    try:
        result = attestor_client.rpc("attest_nexus_moderated_model_call", {
            "p_model_call_id": str(model_call_id), "p_org_id": str(org_id),
            "p_environment_id": str(environment_id), "p_decision_id": str(decision_id),
            "p_model": model, "p_provider": provider, "p_recommendation_id": recommendation_id,
            "p_action_key": action_key,
        }).execute()
    except APIError as error:
        if error.code in {"42501", "PGRST202", "PGRST301", "PGRST302"}:
            return False
        raise
    return result.data is True
