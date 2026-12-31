"""What the Approvals page needs, asked in as few questions as the database allows.

The page asked fifteen, one after another, and in a busy moment every wait is longer. These are the same rows, read anew for
every request and still limited to the workspace. Each part is None when the database can't answer it this way (an older
schema, say); the page then asks as it did before, with the same rules for what may be missing.
"""
from __future__ import annotations

import logging
from typing import Any

from app.core.asked_once import asked_together

logger = logging.getLogger(__name__)

APPROVAL_COLUMNS = ("id, title, description, type, priority, status, requested_by, "
                    "requested_at, reviewed_by, reviewed_at, context, run_id")
CHAT_TYPES, EXTENSION_TYPES = ("connector_chat", "mcp_tool"), ("extension_write", "extension_workflow")
SHOWN = 50


def _one(value: Any) -> dict[str, Any] | None:
    if isinstance(value, list):
        return value[0] if value else None
    return value


def workspace_facts(client: Any, org_id: str, viewer_id: str | None) -> dict[str, Any] | None:
    """The workspace's plan, settings and approval policies, and this viewer's own role in it."""
    if not viewer_id or not asked_together(client):
        return None
    try:
        rows = (client.table("organizations")
                .select("id,settings,org_billing!org_id(*),org_billing_overrides(*),organization_members(role),"
                        "approval_policies(id,workflow_id,required_approvals,approver_roles,run_types)")
                .eq("id", org_id).eq("organization_members.user_id", viewer_id).limit(1).execute().data)
        row = rows[0]
        parts = ("org_billing", "org_billing_overrides", "organization_members", "approval_policies")
        if len(rows) != 1 or row["id"] != org_id or any(part not in row for part in parts) or not isinstance(row["approval_policies"], list):
            return None
        member = _one(row["organization_members"]) or {}
        return {"billing": _one(row["org_billing"]), "overrides": _one(row["org_billing_overrides"]),
                "settings": row["settings"] if isinstance(row["settings"], dict) else {},
                "role": str(member.get("role") or "").strip().lower() or None, "policies": row["approval_policies"]}
    except Exception as exc:  # noqa: BLE001 - asked one by one instead, where each answer has its own rule
        logger.info("approvals_page_facts_apart error=%s", type(exc).__name__)
        return None


def paused_partway(runs: list[dict[str, Any]], names: dict[str, str]) -> list[dict[str, Any]]:
    """Runs that started and then stopped at an approval step of their own.

    Listed apart from the requests: approving a request starts a run, and an app that doesn't know the difference must not
    offer that here. These are decided on the run's own page, which shows what has run and what comes next.
    """
    shown = []
    for run in runs:
        params = run.get("parameters") if isinstance(run.get("parameters"), dict) else {}
        snapshot = run.get("definition_snapshot") if isinstance(run.get("definition_snapshot"), dict) else {}
        graph = snapshot.get("graph") if isinstance(snapshot.get("graph"), dict) else {}
        nodes = graph.get("nodes") if isinstance(graph.get("nodes"), list) else []
        step = next((n.get("name") or n.get("title") for n in nodes
                     if isinstance(n, dict) and params.get("paused_at_node") and str(n.get("id")) == str(params["paused_at_node"])), None)
        play = params.get("play") if isinstance(params.get("play"), dict) else {}
        shown.append({"run_id": str(run["id"]), "name": names.get(str(run.get("workflow_id") or "")) or "Workflow run", "step": step,
                      "started_at": run.get("created_at"),
                      "goal_id": str(play["objective_id"]) if params.get("_core_objective_environment") and play.get("objective_id") else None})
    return shown


def queued_writes(ask: Any) -> list[dict[str, Any]] | None:
    """Chat's and the browser extension's waiting writes. ``ask(types, most)`` is the page's own filtered question.

    The newest fifty of each are shown, so a full answer may hide some of one kind: None, and each is asked for itself.
    """
    try:
        rows = ask([*CHAT_TYPES, *EXTENSION_TYPES], 2 * SHOWN)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(rows, list) or len(rows) >= 2 * SHOWN:
        return None
    return [row for kinds in (CHAT_TYPES, EXTENSION_TYPES) for row in [r for r in rows if r.get("type") in kinds][:SHOWN]]
