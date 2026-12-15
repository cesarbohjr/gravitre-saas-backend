"""Persist an already moderated cold-start reply through the scoped attestor only."""
from uuid import UUID

from app.services.nexus_policy_default_shortlist import resolve_policy_default_review


def attest_default_review(attestor, *, target, approved_model, approved_provider, **owned_inputs):
    """No executor credential fallback. A DB refusal leaves no provenance."""
    if attestor is None:
        return None
    advisory = resolve_policy_default_review(
        target=target, approved_model=approved_model, approved_provider=approved_provider,
        **owned_inputs,
    )
    if advisory is None:
        return None
    try:
        ids = {"p_org": target.org_id, "p_env": target.environment_id,
               "p_goal": target.objective_id, "p_rev": target.plan_revision,
               "p_play": target.play_run_id, "p_run": target.run_id, "p_step": target.step_row_id,
               "p_call": advisory.model_call_id, "p_rec": advisory.recommendation_id}
        cleaned = {k:str(UUID(str(v))) for k,v in ids.items()}
        if any(UUID(v).int == 0 for v in cleaned.values()):
            return None
        result = attestor.rpc("attest_nexus_policy_default", {
            **cleaned, "p_action": target.action_key, "p_model": approved_model,
            "p_provider": approved_provider,
        }).execute().data
        return advisory if result is True else None
    except (AttributeError, ValueError, TypeError):
        return None
    except Exception:  # noqa: BLE001 - advisory review cannot change Core approval
        return None

