"""Pre-approval Nexus options from a saved Core Objective revision.

Workflow approval nodes are not write capabilities. Only the published Play's
declared writes, resolved by the same catalogue as Core, can be proposed.
"""
from uuid import UUID, uuid5


def _build_shortlist(*, target, saved_goal, selected_play, runnable_keys,
                           play_writes, option_type, canonical_action, is_governed_write,
                           diagnostics=None, minimum_options):
    counts = dict(ready_runnable=0, mapped_writes=0, eligible_options=0, selected_matches=False)
    if diagnostics is not None:
        diagnostics.update(counts)
        counts = diagnostics
    if not isinstance(saved_goal, dict) or (saved_goal.get("id"), saved_goal.get("org_id")) != (
        target.objective_id, target.org_id,
    ):
        return None
    plan = saved_goal.get("plan") or {}
    if not isinstance(plan, dict) or plan.get("id") != target.plan_revision:
        return None
    if ((saved_goal.get("success_metrics") or {}).get("contract") or {}).get("environmentId") != target.environment_id:
        return None
    if (plan.get("estimated_impact") or {}).get("environmentId") != target.environment_id:
        return None
    try:
        namespace = UUID(target.plan_revision)
    except (ValueError, TypeError, AttributeError):
        return None
    rows = plan.get("proposed_steps")
    if not isinstance(rows, list):
        return None
    options, seen = {}, set()
    for row in rows:
        if not isinstance(row, dict) or row.get("status") != "ready":
            continue
        key = row.get("playKey")
        if not isinstance(key, str) or not 0 < len(key) <= 120 or key not in runnable_keys:
            continue
        counts["ready_runnable"] += 1
        if key in seen:
            return None
        seen.add(key)
        bindings, approvals = row.get("capabilityActions"), row.get("approvals")
        if not isinstance(bindings, dict) or not isinstance(approvals, list):
            continue
        # No two-write ambiguity, even when the second write is policy-approved.
        declarations = play_writes(key)
        if not isinstance(declarations, (tuple, list)) or len(declarations) != 1:
            continue
        declaration = declarations[0]
        if not isinstance(declaration, dict) or declaration.get("approval") != "always":
            continue
        capability = declaration.get("capability") or declaration.get("action")
        if not isinstance(capability, str) or not capability:
            continue
        declared = [a for a in approvals if isinstance(a, dict) and a.get("capability") == capability]
        if len(declared) != 1 or declared[0].get("approval") != "always":
            continue
        action = bindings.get(capability)
        if not isinstance(action, str) or not action or action.startswith("capability."):
            continue
        action = canonical_action(action)
        if not isinstance(action, str) or action.startswith("capability.") or not is_governed_write(action):
            continue
        counts["mapped_writes"] += 1
        options[key] = option_type(
            org_id=target.org_id, recommendation_id=str(uuid5(namespace, key)), action_key=action,
            evidence_summary=f"Ready Objective play {key}; provider action {action}; separate approval required.",
        )
    counts["eligible_options"] = len(options)
    picked = options.get(selected_play)
    counts["selected_matches"] = bool(picked and picked.action_key == target.action_key)
    if not minimum_options <= len(options) <= 5 or not counts["selected_matches"]:
        return None
    return tuple(options.values()), picked


def build_review_shortlist(**server_inputs):
    """Learned comparative review still needs two or more eligible options."""
    return _build_shortlist(**server_inputs, minimum_options=2)


def build_policy_default_shortlist(**server_inputs):
    """Bind an existing card even when the prepared Goal has one runnable Play.

    One option is identity confirmation, never proof of comparative review.
    """
    return _build_shortlist(**server_inputs, minimum_options=1)

