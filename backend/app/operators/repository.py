from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from supabase import Client


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def list_operators(client: Client, org_id: str) -> list[dict]:
    r = (
        client.table("operators")
        .select(
            "id, org_id, name, description, status, system_prompt, allowed_environments, "
            "requires_admin, requires_approval, approval_roles, role, capabilities, config, "
            "execution_mode, auto_execute_trusted_scopes, auto_run_max_actions_per_day, auto_run_max_tokens_per_day, auto_run_max_spend_usd_per_day, "
            "active_version_id, environment_id, total_runs, success_rate, avg_duration, icon, avatar_color, avatar_url, "
            "created_at, updated_at"
        )
        .eq("org_id", org_id)
        .is_("deleted_at", "null")
        .order("created_at", desc=True)
        .execute()
    )
    return list(r.data or [])


def get_operator(client: Client, org_id: str, operator_id: str) -> dict | None:
    r = (
        client.table("operators")
        .select(
            "id, org_id, name, description, status, system_prompt, allowed_environments, "
            "requires_admin, requires_approval, approval_roles, role, capabilities, config, "
            "execution_mode, auto_execute_trusted_scopes, auto_run_max_actions_per_day, auto_run_max_tokens_per_day, auto_run_max_spend_usd_per_day, "
            "active_version_id, environment_id, total_runs, success_rate, avg_duration, icon, avatar_color, avatar_url, "
            "created_at, updated_at"
        )
        .eq("org_id", org_id)
        .eq("id", operator_id)
        .is_("deleted_at", "null")
        .limit(1)
        .execute()
    )
    if not r.data:
        return None
    return dict(r.data[0])


def create_operator(
    client: Client,
    org_id: str,
    payload: dict,
    created_by: str | None,
) -> dict:
    row = {
        "org_id": org_id,
        "name": payload["name"],
        "description": payload.get("description"),
        "status": payload.get("status") or "draft",
        "system_prompt": payload.get("system_prompt"),
        "role": payload.get("role"),
        "capabilities": payload.get("capabilities") or [],
        "config": payload.get("config") or {},
        "allowed_environments": payload.get("allowed_environments") or [],
        "requires_admin": bool(payload.get("requires_admin")),
        "requires_approval": bool(payload.get("requires_approval")),
        "approval_roles": payload.get("approval_roles") or [],
        "created_by": created_by,
    }
    # Marketplace installs pass a stable id (marketplace_entity_id) for idempotent reinstall.
    if payload.get("id"):
        row["id"] = payload["id"]
    if payload.get("environment_id"):
        row["environment_id"] = payload.get("environment_id")
    if payload.get("icon") is not None:
        row["icon"] = payload.get("icon")
    if payload.get("avatar_color") is not None:
        row["avatar_color"] = payload.get("avatar_color")
    if payload.get("avatar_url") is not None:
        row["avatar_url"] = payload.get("avatar_url")
    if payload.get("id"):
        existing = (
            client.table("operators")
            .select("*")
            .eq("id", payload["id"])
            .eq("org_id", org_id)
            .limit(1)
            .execute()
        )
        if existing.data:
            update = {
                "name": row["name"],
                "description": row.get("description"),
                "status": row.get("status") or "active",
                "role": row.get("role"),
                "capabilities": row.get("capabilities") or [],
                "config": row.get("config") or {},
                "allowed_environments": row.get("allowed_environments") or [],
                "updated_at": _now_iso(),
            }
            r = (
                client.table("operators")
                .update(update)
                .eq("id", payload["id"])
                .eq("org_id", org_id)
                .execute()
            )
            operator = dict((r.data or existing.data)[0])
            mirror_operator_to_legacy_agents(client, org_id, operator)
            return operator
    r = client.table("operators").insert(row).execute()
    if not r.data:
        raise RuntimeError("operators insert returned no row")
    operator = dict(r.data[0])
    mirror_operator_to_legacy_agents(client, org_id, operator)
    return operator


def mirror_operator_to_legacy_agents(client: Client, org_id: str, operator: dict) -> None:
    """Keep legacy agents table in sync for pages that still read from it."""
    config = operator.get("config") if isinstance(operator.get("config"), dict) else {}
    row: dict = {
        "id": operator["id"],
        "org_id": org_id,
        "name": operator.get("name") or "Agent",
        "description": operator.get("description"),
        "role": operator.get("role") or operator.get("name") or "Agent",
        "status": operator.get("status") or "active",
        "capabilities": operator.get("capabilities") or [],
        "config": config,
    }
    department = config.get("department")
    if department:
        row["department"] = department
    if operator.get("icon") is not None:
        row["icon"] = operator.get("icon")
    if operator.get("avatar_color") is not None:
        row["avatar_color"] = operator.get("avatar_color")
    if operator.get("avatar_url") is not None:
        row["avatar_url"] = operator.get("avatar_url")
    personality = config.get("personality")
    if isinstance(personality, dict):
        row["personality"] = personality
    try:
        client.table("agents").upsert(row, on_conflict="id").execute()
    except Exception:
        pass


def update_operator(
    client: Client,
    org_id: str,
    operator_id: str,
    payload: dict,
) -> dict | None:
    update: dict = {"updated_at": _now_iso()}
    nullable_fields = {"icon", "avatar_color", "avatar_url"}
    for key in (
        "name",
        "description",
        "status",
        "system_prompt",
        "role",
        "capabilities",
        "config",
        "allowed_environments",
        "requires_admin",
        "requires_approval",
        "approval_roles",
        "environment_id",
        "icon",
        "avatar_color",
        "avatar_url",
        "execution_mode",
        "auto_execute_trusted_scopes",
        "auto_execute_enabled_at",
        "auto_execute_enabled_by",
    ):
        if key in payload and (payload[key] is not None or key in nullable_fields):
            update[key] = payload[key]
    if len(update.keys()) == 1:
        return get_operator(client, org_id, operator_id)
    r = (
        client.table("operators")
        .update(update)
        .eq("org_id", org_id)
        .eq("id", operator_id)
        .execute()
    )
    if not r.data:
        return None
    operator = dict(r.data[0])
    mirror_operator_to_legacy_agents(client, org_id, operator)
    return operator


def list_operator_bindings(
    client: Client,
    org_id: str,
    operator_ids: Iterable[str],
) -> list[dict]:
    op_ids = list(operator_ids)
    if not op_ids:
        return []
    r = (
        client.table("operator_connector_bindings")
        .select("operator_id, connector_id")
        .eq("org_id", org_id)
        .in_("operator_id", op_ids)
        .execute()
    )
    return list(r.data or [])


def list_active_versions(
    client: Client,
    org_id: str,
    operator_ids: Iterable[str],
    environment_name: str,
) -> list[dict]:
    op_ids = list(operator_ids)
    if not op_ids:
        return []
    r = (
        client.table("operator_active_versions")
        .select("operator_id, active_version_id, environment, updated_at")
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .in_("operator_id", op_ids)
        .execute()
    )
    return list(r.data or [])


def get_next_operator_version_number(
    client: Client,
    org_id: str,
    operator_id: str,
    environment_name: str,
) -> int:
    r = (
        client.table("operator_versions")
        .select("version")
        .eq("org_id", org_id)
        .eq("operator_id", operator_id)
        .eq("environment", environment_name)
        .order("version", desc=True)
        .limit(1)
        .execute()
    )
    if not r.data:
        return 1
    return int(r.data[0].get("version") or 0) + 1


def list_operator_versions(
    client: Client,
    org_id: str,
    operator_id: str,
    environment_name: str,
) -> list[dict]:
    r = (
        client.table("operator_versions")
        .select(
            "id, operator_id, environment, version, name, description, system_prompt, "
            "allowed_environments, requires_admin, requires_approval, approval_roles, "
            "connector_ids, role, capabilities, config, created_at, created_by"
        )
        .eq("org_id", org_id)
        .eq("operator_id", operator_id)
        .eq("environment", environment_name)
        .order("version", desc=True)
        .execute()
    )
    return list(r.data or [])


def list_operator_versions_by_ids(
    client: Client,
    org_id: str,
    version_ids: list[str],
) -> list[dict]:
    if not version_ids:
        return []
    r = (
        client.table("operator_versions")
        .select("id, operator_id, environment, version, name, description, role, capabilities, config, created_at")
        .eq("org_id", org_id)
        .in_("id", version_ids)
        .execute()
    )
    return list(r.data or [])


def get_operator_version(
    client: Client,
    org_id: str,
    operator_id: str,
    environment_name: str,
    version_id: str,
) -> dict | None:
    r = (
        client.table("operator_versions")
        .select("*")
        .eq("org_id", org_id)
        .eq("operator_id", operator_id)
        .eq("environment", environment_name)
        .eq("id", version_id)
        .limit(1)
        .execute()
    )
    if not r.data:
        return None
    return dict(r.data[0])


def create_operator_version(
    client: Client,
    org_id: str,
    operator_id: str,
    environment_name: str,
    payload: dict,
    created_by: str | None,
) -> dict:
    version = payload["version"]
    row = {
        "org_id": org_id,
        "operator_id": operator_id,
        "environment": environment_name,
        "version": version,
        "name": payload["name"],
        "description": payload.get("description"),
        "system_prompt": payload.get("system_prompt"),
        "allowed_environments": payload.get("allowed_environments") or [],
        "requires_admin": bool(payload.get("requires_admin")),
        "requires_approval": bool(payload.get("requires_approval")),
        "approval_roles": payload.get("approval_roles") or [],
        "connector_ids": payload.get("connector_ids") or [],
        "role": payload.get("role"),
        "capabilities": payload.get("capabilities") or [],
        "config": payload.get("config") or {},
        "created_by": created_by,
    }
    r = client.table("operator_versions").insert(row).execute()
    if not r.data:
        raise RuntimeError("operator_versions insert returned no row")
    return dict(r.data[0])


def get_active_operator_version(
    client: Client,
    org_id: str,
    operator_id: str,
    environment_name: str,
) -> dict | None:
    r = (
        client.table("operator_active_versions")
        .select("active_version_id")
        .eq("org_id", org_id)
        .eq("operator_id", operator_id)
        .eq("environment", environment_name)
        .limit(1)
        .execute()
    )
    if not r.data:
        return None
    version_id = r.data[0].get("active_version_id")
    if not version_id:
        return None
    v = (
        client.table("operator_versions")
        .select("*")
        .eq("org_id", org_id)
        .eq("operator_id", operator_id)
        .eq("environment", environment_name)
        .eq("id", version_id)
        .limit(1)
        .execute()
    )
    if not v.data:
        return None
    return dict(v.data[0])


def set_active_operator_version(
    client: Client,
    org_id: str,
    operator_id: str,
    environment_name: str,
    version_id: str,
    updated_by: str | None,
) -> None:
    row = {
        "org_id": org_id,
        "operator_id": operator_id,
        "environment": environment_name,
        "active_version_id": version_id,
        "updated_at": _now_iso(),
        "updated_by": updated_by,
    }
    client.table("operator_active_versions").upsert(
        row, on_conflict="org_id,operator_id,environment"
    ).execute()


def set_operator_connectors(
    client: Client,
    org_id: str,
    operator_id: str,
    connector_ids: list[str],
) -> None:
    client.table("operator_connector_bindings").delete().eq("org_id", org_id).eq("operator_id", operator_id).execute()
    if not connector_ids:
        return
    rows = [
        {"org_id": org_id, "operator_id": operator_id, "connector_id": connector_id}
        for connector_id in connector_ids
    ]
    client.table("operator_connector_bindings").insert(rows).execute()


def list_connectors_by_ids(
    client: Client,
    org_id: str,
    connector_ids: list[str],
    environment_name: str,
) -> list[dict]:
    if not connector_ids:
        return []
    r = (
        client.table("connectors")
        .select("id, name, vendor, type, status, config, environment, updated_at")
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .in_("id", connector_ids)
        .execute()
    )
    return list(r.data or [])


def list_operator_sessions(
    client: Client,
    org_id: str,
    operator_id: str,
    environment_name: str,
    created_by: str | None = None,
) -> list[dict]:
    q = (
        client.table("operator_sessions")
        .select("id, operator_id, operator_version_id, title, status, environment, current_task, created_at, updated_at, created_by")
        .eq("org_id", org_id)
        .eq("operator_id", operator_id)
        .eq("environment", environment_name)
        .order("updated_at", desc=True)
    )
    if created_by:
        q = q.eq("created_by", created_by)
    r = q.execute()
    return list(r.data or [])


def list_sessions_for_user(
    client: Client,
    org_id: str,
    environment_name: str,
    created_by: str | None = None,
) -> list[dict]:
    q = (
        client.table("operator_sessions")
        .select(
            "id, operator_id, operator_version_id, title, status, environment, current_task, "
            "context_entity_type, context_entity_id, created_at, updated_at, created_by"
        )
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .order("updated_at", desc=True)
    )
    if created_by:
        q = q.eq("created_by", created_by)
    r = q.execute()
    return list(r.data or [])


def create_operator_session(
    client: Client,
    org_id: str,
    operator_id: str,
    environment_name: str,
    operator_version_id: str,
    title: str,
    current_task: str | None,
    context_entity_type: str | None,
    context_entity_id: str | None,
    created_by: str | None,
) -> dict:
    row = {
        "org_id": org_id,
        "operator_id": operator_id,
        "operator_version_id": operator_version_id,
        "environment": environment_name,
        "title": title,
        "status": "planning",
        "current_task": current_task,
        "context_entity_type": context_entity_type,
        "context_entity_id": context_entity_id,
        "created_by": created_by,
    }
    r = client.table("operator_sessions").insert(row).execute()
    if not r.data:
        raise RuntimeError("operator_sessions insert returned no row")
    return dict(r.data[0])


def get_operator_session(client: Client, org_id: str, session_id: str) -> dict | None:
    r = (
        client.table("operator_sessions")
        .select("id, operator_id, operator_version_id, title, status, environment, current_task, created_at, updated_at, created_by")
        .eq("org_id", org_id)
        .eq("id", session_id)
        .limit(1)
        .execute()
    )
    if not r.data:
        return None
    return dict(r.data[0])


def update_operator_session_status(
    client: Client,
    org_id: str,
    session_id: str,
    status: str,
) -> None:
    client.table("operator_sessions").update(
        {"status": status, "updated_at": _now_iso()}
    ).eq("org_id", org_id).eq("id", session_id).execute()


def create_operator_action_plan(
    client: Client,
    org_id: str,
    operator_id: str,
    session_id: str,
    operator_version_id: str,
    environment_name: str,
    title: str,
    summary: str,
    prompt: str | None,
    primary_context: dict,
    related_contexts: list[dict],
    steps: list[dict],
    guardrails: dict,
    created_by: str | None,
) -> dict:
    row = {
        "org_id": org_id,
        "operator_id": operator_id,
        "session_id": session_id,
        "operator_version_id": operator_version_id,
        "environment": environment_name,
        "title": title,
        "summary": summary,
        "prompt": prompt,
        "primary_context": primary_context,
        "related_contexts": related_contexts,
        "steps": steps,
        "guardrails": guardrails,
        "status": "draft",
        "created_by": created_by,
    }
    r = client.table("operator_action_plans").insert(row).execute()
    if not r.data:
        raise RuntimeError("operator_action_plans insert returned no row")
    return dict(r.data[0])


def get_latest_action_plan(client: Client, org_id: str, session_id: str) -> dict | None:
    r = (
        client.table("operator_action_plans")
        .select("*")
        .eq("org_id", org_id)
        .eq("session_id", session_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    if not r.data:
        return None
    return dict(r.data[0])


def update_action_plan_status(
    client: Client,
    org_id: str,
    plan_id: str,
    status: str,
) -> None:
    client.table("operator_action_plans").update(
        {"status": status, "updated_at": _now_iso()}
    ).eq("org_id", org_id).eq("id", plan_id).execute()


def list_operator_actions(client: Client, org_id: str, session_id: str) -> list[dict]:
    r = (
        client.table("operator_actions")
        .select("*")
        .eq("org_id", org_id)
        .eq("session_id", session_id)
        .order("created_at", desc=True)
        .execute()
    )
    return list(r.data or [])


def create_operator_action(
    client: Client,
    org_id: str,
    operator_id: str,
    session_id: str,
    plan_id: str,
    operator_version_id: str,
    step_id: str,
    action_type: str,
    status: str,
    workflow_run_id: str | None,
    created_by: str | None,
) -> dict:
    row = {
        "org_id": org_id,
        "operator_id": operator_id,
        "session_id": session_id,
        "plan_id": plan_id,
        "operator_version_id": operator_version_id,
        "step_id": step_id,
        "action_type": action_type,
        "status": status,
        "workflow_run_id": workflow_run_id,
        "created_by": created_by,
    }
    r = client.table("operator_actions").insert(row).execute()
    if not r.data:
        raise RuntimeError("operator_actions insert returned no row")
    return dict(r.data[0])


class OperatorStepAlreadyClaimed(RuntimeError):
    """A plan step already has an execution receipt; never replay blindly."""


def claim_operator_action(client: Client, *, org_id: str, operator_id: str, session_id: str,
                          plan_id: str, operator_version_id: str, step_id: str,
                          action_type: str, created_by: str) -> dict:
    """One durable dispatch claim shared by automatic and confirmed execution.

    Recognize historical actions and use the existing primary key as the
    concurrency fence. An ambiguous insert is never permission to dispatch.
    """
    from uuid import NAMESPACE_URL, uuid5

    prior = (client.table("operator_actions").select("id").eq("org_id", org_id)
             .eq("plan_id", plan_id).eq("step_id", step_id).limit(1).execute().data)
    if not isinstance(prior, list):
        raise RuntimeError("Operator action history unavailable")
    if prior:
        raise OperatorStepAlreadyClaimed("Plan step already has an execution receipt")
    action_id = str(uuid5(NAMESPACE_URL, f"gravitre:operator-step:v1:{org_id}:{plan_id}:{step_id}"))
    row = {"id": action_id, "org_id": org_id, "operator_id": operator_id, "session_id": session_id,
           "plan_id": plan_id, "operator_version_id": operator_version_id, "step_id": step_id,
           "action_type": action_type, "created_by": created_by, "status": "requested", "workflow_run_id": None}
    try:
        data = client.table("operator_actions").insert(row).execute().data
    except Exception as exc:
        if (getattr(exc, "code", None) or getattr(exc, "sqlstate", None)) == "23505":
            raise OperatorStepAlreadyClaimed("Plan step already claimed") from exc
        raise
    if not isinstance(data, list) or len(data) != 1 or any(data[0].get(k) != v for k, v in row.items()):
        raise RuntimeError("Operator dispatch claim not acknowledged")
    return data[0]


def finalize_operator_action(client: Client, claim: dict, *, status: str, workflow_run_id: str | None) -> dict:
    """Attach outcome to the existing dispatch receipt, never insert another."""
    data = (client.table("operator_actions").update({"status": status, "workflow_run_id": workflow_run_id})
            .eq("id", claim["id"]).eq("org_id", claim["org_id"]).eq("operator_id", claim["operator_id"])
            .eq("plan_id", claim["plan_id"]).eq("step_id", claim["step_id"]).eq("status", "requested")
            .execute().data or [])
    if len(data) != 1:
        raise RuntimeError("Operator dispatch outcome requires reconciliation")
    return data[0]


def list_operator_links(
    client: Client,
    org_id: str,
    operator_id: str,
    environment_name: str,
    direction: str = "outgoing",
) -> list[dict]:
    if direction == "incoming":
        r = (
            client.table("operator_links")
            .select(
                "id, from_operator_id, to_operator_id, environment, link_type, task, notes, created_by, created_at"
            )
            .eq("org_id", org_id)
            .eq("environment", environment_name)
            .eq("to_operator_id", operator_id)
            .order("created_at", desc=True)
            .execute()
        )
        return list(r.data or [])
    if direction == "all":
        outgoing = list_operator_links(client, org_id, operator_id, environment_name, "outgoing")
        incoming = list_operator_links(client, org_id, operator_id, environment_name, "incoming")
        return outgoing + incoming
    r = (
        client.table("operator_links")
        .select(
            "id, from_operator_id, to_operator_id, environment, link_type, task, notes, created_by, created_at"
        )
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .eq("from_operator_id", operator_id)
        .order("created_at", desc=True)
        .execute()
    )
    return list(r.data or [])


def create_operator_link(
    client: Client,
    org_id: str,
    environment_name: str,
    from_operator_id: str,
    to_operator_id: str,
    link_type: str,
    task: str | None,
    notes: str | None,
    created_by: str | None,
) -> dict:
    row = {
        "org_id": org_id,
        "environment": environment_name,
        "from_operator_id": from_operator_id,
        "to_operator_id": to_operator_id,
        "link_type": link_type,
        "task": task,
        "notes": notes,
        "created_by": created_by,
    }
    r = client.table("operator_links").insert(row).execute()
    if not r.data:
        raise RuntimeError("operator_links insert returned no row")
    return dict(r.data[0])


def delete_operator_link(client: Client, org_id: str, link_id: str) -> bool:
    r = (
        client.table("operator_links")
        .delete()
        .eq("org_id", org_id)
        .eq("id", link_id)
        .execute()
    )
    return bool(r.data)
