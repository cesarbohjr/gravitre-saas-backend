"""Server-owned workspace fence for a confirmed, advisory opportunity handoff."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from app.services.objective_execution_scope import active_environment_id

OPPORTUNITY_ENVIRONMENT_MARKER = "_core_opportunity_environment"


def _uuid(value: Any) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Opportunity execution identity unavailable") from None


def require_opportunity_workspace(
    client: Any, *, org_id: str, environment_name: str,
    source_run_ids: dict[str, str], agent_run_id: str | None = None,
) -> str:
    """Refuse historical/unbound, foreign, incomplete, or replaced-workspace evidence."""
    if not isinstance(source_run_ids, dict) or set(source_run_ids) != {"crm", "analytics"}:
        raise ValueError("Two scoped source runs required")
    run_ids = [_uuid(source_run_ids["crm"]), _uuid(source_run_ids["analytics"])]
    if agent_run_id is not None:
        run_ids.append(_uuid(agent_run_id))
    if len(set(run_ids)) != len(run_ids):
        raise ValueError("Distinct completed evidence runs required")
    environment_id = active_environment_id(client, org_id, environment_name)
    if not environment_id:
        raise ValueError("Opportunity workspace unavailable")
    rows = (
        client.table("workflow_runs").select("id,org_id,environment,environment_id,run_type,status")
        .eq("org_id", org_id).eq("environment", environment_name)
        .in_("id", run_ids).execute().data or []
    )
    if (
        not isinstance(rows, list) or len(rows) != len(run_ids)
        or any(not isinstance(row, dict) for row in rows)
        or {str(row.get("id")) for row in rows} != set(run_ids)
        or any(
            str(row.get("org_id")) != str(org_id)
            or row.get("environment") != environment_name
            or str(row.get("environment_id")) != environment_id
            or row.get("run_type") != "execute" or row.get("status") != "completed"
            for row in rows
        )
    ):
        raise ValueError("Opportunity evidence is not bound to the current workspace")
    return environment_id
