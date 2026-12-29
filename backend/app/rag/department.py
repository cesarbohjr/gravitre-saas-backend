"""Department-scoped RAG helpers (STA-20)."""
from __future__ import annotations

from typing import Any

from app.services.agent_tool_permissions import is_persisted_agent_id


# Matches no agent and no department, so a search limited to it finds only what is assigned to nobody.
NOBODY = "00000000-0000-0000-0000-000000000000"


def search_limits(department_id: str | None, agent_id: str | None) -> tuple[str | None, str | None]:
    """The department and agent a document search is limited to.

    Chat without a chosen agent works as a stand-in ("synthetic-default") that is in no table. Its name in a uuid column is
    an error, which left those answers without any document. No limit at all would be worse: the search takes a missing
    agent or department as "everything", documents kept to one agent or department included.
    """
    if not agent_id or is_persisted_agent_id(agent_id):
        return department_id, agent_id
    return department_id or NOBODY, NOBODY


def resolve_department_id_for_agent(
    client: Any,
    org_id: str,
    agent_id: str | None,
) -> tuple[str | None, str | None]:
    """Return (department_id, agent_id) for RAG filtering from an agent row."""
    if not agent_id:
        return None, None
    if not is_persisted_agent_id(agent_id):
        return None, agent_id
    r = (
        client.table("agents")
        .select("id, department")
        .eq("org_id", org_id)
        .eq("id", agent_id)
        .limit(1)
        .execute()
    )
    if not r.data:
        return None, agent_id
    row = r.data[0]
    dept_name = (row.get("department") or "").strip()
    if not dept_name:
        return None, agent_id
    dept_r = (
        client.table("departments")
        .select("id")
        .eq("org_id", org_id)
        .eq("name", dept_name)
        .limit(1)
        .execute()
    )
    if not dept_r.data:
        return None, agent_id
    return str(dept_r.data[0]["id"]), agent_id


def resolve_department_id_by_name(client: Any, org_id: str, department_name: str | None) -> str | None:
    if not department_name or not str(department_name).strip():
        return None
    r = (
        client.table("departments")
        .select("id")
        .eq("org_id", org_id)
        .eq("name", str(department_name).strip())
        .limit(1)
        .execute()
    )
    if not r.data:
        return None
    return str(r.data[0]["id"])
