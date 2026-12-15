"""Read-only projection of Core's existing run preflight for customer surfaces."""
from typing import Any

MAX_PUBLIC_STEPS = 100
_PUBLIC_STATES = {"not_started", "needs_setup", "needs_action_mode", "runnable"}


def public_execution_readiness(client: Any, *, org_id: str, environment_name: str,
                               objective_id: str, goal: dict, actor_id: str | None,
                               disabled: bool = False) -> dict:
    from app.services.objective_capability_composer import execution_requests
    from app.services.objective_continuation import current_execution_role
    from app.services.objective_execution_scope import objective_environment_id

    def unavailable(code):
        return {"status": "unavailable", "reason": code, "steps": []}

    if disabled:
        return unavailable("execution_disabled")
    if not actor_id:
        return unavailable("actor_not_eligible")
    plan = goal.get("plan") or {}
    items = plan.get("proposed_steps") or []
    if not isinstance(items, list) or len(items) > MAX_PUBLIC_STEPS:
        return unavailable("plan_unavailable")
    if any(not isinstance(step, dict) or not step.get("playKey") or not step.get("name") for step in items):
        return unavailable("plan_unavailable")
    if (plan.get("estimated_impact") or {}).get("bindingDispatchable") is False:
        return unavailable("confirmed_inputs_require_bound_start")
    try:
        if not objective_environment_id(client, org_id, environment_name, goal):
            return unavailable("workspace_not_bound")
        if not current_execution_role(client, org_id, actor_id):
            return unavailable("actor_not_eligible")
        keys=sorted({str(step["playKey"]) for step in items})
        rows=(client.table("play_installations").select("id,play_key,operating_mode,status")
              .eq("org_id",org_id).eq("environment_name",environment_name)
              .in_("play_key",keys).limit(len(keys)+1).execute().data or []) if keys else []
        installs={str(row["play_key"]):row for row in rows if row.get("play_key")}
        if len(installs) != len(rows) or not set(installs) <= set(keys):
            return unavailable("installations_unavailable")
        requests=execution_requests(items,installs,objective_id)
        return {"status":"available","steps":[{"playKey":r["playKey"],"state":r["state"]}
                for r in requests if r["state"] in _PUBLIC_STATES]}
    except Exception:  # noqa: BLE001 - optional projection cannot be used as a grant
        return unavailable("readiness_unavailable")
