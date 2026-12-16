"""Resolve cold-start advisory provenance through the canonical Goals shortlist.

This seam deliberately returns no execution authority. A consuming route must
supply freshly loaded server-side state, not request options or a client choice.
"""
from app.services.objective_review_shortlist import build_policy_default_shortlist
from app.services.nexus_policy_default_provenance import observe_policy_default


def resolve_policy_default_review(*, target, saved_goal, selected_play, runnable_keys,
                                  play_writes, option_type, canonical_action,
                                  is_governed_write, response, approved_model,
                                  approved_provider):
    resolved = build_policy_default_shortlist(
        target=target, saved_goal=saved_goal, selected_play=selected_play,
        runnable_keys=runnable_keys, play_writes=play_writes, option_type=option_type,
        canonical_action=canonical_action, is_governed_write=is_governed_write,
    )
    if resolved is None:
        return None
    shortlist, selected = resolved
    return observe_policy_default(
        target, shortlist, selected, response, approved_model=approved_model,
        approved_provider=approved_provider,
    )

