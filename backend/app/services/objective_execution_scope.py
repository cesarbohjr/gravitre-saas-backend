"""Read active Goal environment scope without changing the record."""

from typing import Any
from uuid import UUID


def _id(value: Any) -> str | None:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError):
        return None


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _rows(query: Any) -> list[dict]:
    rows = query.execute().data
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def active_environment_id(client: Any, org_id: str, environment_name: str) -> str | None:
    rows = _rows(client.table("environments").select("id").eq("org_id", org_id)
                 .eq("name", environment_name).eq("is_active", True).limit(2))
    return _id(rows[0].get("id")) if len(rows) == 1 else None


def objective_environment_id(
    client: Any, org_id: str, environment_name: str, goal: dict[str, Any],
) -> str | None:
    """Require the current workspace to match both durable objective and plan."""
    bound = _dict(_dict(goal.get("success_metrics")).get("contract")).get("environmentId")
    planned = _dict(_dict(goal.get("plan")).get("estimated_impact")).get("environmentId")
    if not bound or bound != planned:
        return None
    return bound if active_environment_id(client, org_id, environment_name) == bound else None
