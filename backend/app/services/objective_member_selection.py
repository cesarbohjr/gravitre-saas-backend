"""Eligible member choices on ordinary, approval-bound Goal revisions."""
from typing import Any

from app.services.objective_decision_lineage import plan_decision_id


def selection_options(client: Any, settings: Any, org: str, env: str, goal: dict) -> tuple[dict, list]:
    from app.routers.plays import list_play_workflow_bindings
    from app.services.objective_capability_composer import (
        _review_required, execution_requests, measurement_steps, org_context,
    )
    from app.services.objective_continuation import mark_member_input_steps
    from app.services.objective_research_confirmation import execution_blocker

    plan = goal.get("plan") or {}
    revision = plan.get("id")
    metrics = goal.get("success_metrics") or {}
    contract = metrics.get("contract") or {}
    steps = plan.get("proposed_steps") or []
    if (settings.app_env not in {"dev", "test"} or not revision or goal.get("status") not in {"active", "draft"}
            or metrics.get("continuation") or metrics.get("promotion") or contract.get("targetConfirmation")
            or _review_required(plan) or execution_blocker(goal, revision)
            or (plan.get("estimated_impact") or {}).get("bindingDispatchable") is False
            or any(s.get("playKey") == "sla-rescue" for s in steps)):
        return {}, []
    # Older databases do not have the guarded insert contract. Probe without
    # returning any run data. This is only discovery, never admission.
    try:
        client.table("play_runs").select("id").eq("org_id", org).eq(
            "selected_goal_revision", revision).limit(1).execute()
    except Exception:
        return {}, []
    context = org_context(client, org, environment_name=env)
    installs = context["playInstallations"]
    projected = measurement_steps(steps, contract)
    requests = execution_requests(projected, installs, goal["id"])
    mark_member_input_steps(client, settings, org, env, requests, context)
    vector = [r for r in requests if r["state"] == "runnable"]
    options = {}
    for step, item in zip(projected, requests, strict=True):
        play = item["playKey"]
        if (item["state"] != "runnable" or step.get("measurementEligibility") != "receipt_required"
                or not step.get("movesPrimary") or installs[play].get("operating_mode") != "ACT WITH APPROVAL"
                or len(list_play_workflow_bindings(client, org, play)) != 1):
            continue
        if play in options:
            return {}, []
        options[play] = plan_decision_id(org_id=org, objective_id=goal["id"], revision_id=revision, step_key=play)
    return options, vector
