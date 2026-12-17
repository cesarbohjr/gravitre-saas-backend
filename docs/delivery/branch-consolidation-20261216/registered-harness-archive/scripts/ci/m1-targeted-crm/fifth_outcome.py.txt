"""Check that a single verified outcome accounts for the saved ranking change."""
from __future__ import annotations


def recommendation_order(plan):
    return tuple(step["playKey"] for step in plan.get("steps", ()))


def select_evidence(before, actual, play, floor):
    """Return whether the selected Play gained exactly one winning observation."""
    if not isinstance(actual, dict) or set(before) != set(actual) or play not in before:
        return False
    if any(before[key] != actual[key] for key in before if key != play):
        return False
    old, new = before[play], actual[play]
    old_ids, new_ids = (set(result.get("learningCandidateIds") or ()) for result in (old, new))
    if (old_ids or new_ids) and (not old_ids <= new_ids or len(new_ids - old_ids) != 1):
        return False
    compared = {"decidedSamples", "learningCandidateIds"}
    return (
        old.get("decidedSamples") == floor - 1
        and new.get("decidedSamples") == floor
        and old.get("winRate") == new.get("winRate") == 1.0
        and {k: v for k, v in old.items() if k not in compared}
        == {k: v for k, v in new.items() if k not in compared}
    )


def bindings(steps):
    return {
        s["playKey"]: tuple(s.get(k) for k in (
            "status", "movesPrimary", "capabilityVendors", "capabilityActions",
            "approvals", "measurement",
        ))
        for s in steps
    }


def judge(before, after, baseline, paired, play):
    """Require exact scope, equal inputs and a persisted ordering explained by the vote."""
    old_order, new_order = before["order"], after["order"]
    inputs_match = before["binding"] == after["binding"]
    same_scope = before["goal_contract"] == after["goal_contract"]
    pairs = [entry for entry in paired if entry["live"] == tuple(new_order)]
    causal = len(pairs) == 1 and (
        pairs[0]["only_fifth"]
        and pairs[0]["uses_evidence"]
        and pairs[0]["control"] == tuple(old_order)
    )
    rival = old_order[0] if old_order else None
    equal_tier = (
        rival is not None and rival != play and play in before["binding"]
        and before["binding"][rival][:2] == before["binding"][play][:2] == ("ready", True)
    )
    return {
        "only_fifth_verified_vote_changes_rank": bool(
            same_scope and inputs_match and bool(new_order) and new_order[0] == play
            and equal_tier and causal and baseline
        ),
        "replan_scope_and_bindings_stable": same_scope and inputs_match,
    }
