"""The settings an agent had when a run started, so a change made while the run waits doesn't change what was asked for.

The database copies them with the run (``workflow_run_agents``). Instructions, model and the like come from that copy. Access is
the stricter of then and now: what was added since isn't gained, what was taken away since is gone.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

logger = logging.getLogger(__name__)

KEPT = ("name", "purpose", "role", "model", "config", "trained_model_id", "department", "capabilities", "voice_profile")
AGENT_KEY = "_as_started"  # On the agent a step runs with. Never read from a stored agent.
_TOOL_KEYS = ("permitted_tools", "permittedTools", "tools")
_bound: ContextVar[dict[str, Any] | None] = ContextVar("agent_as_started", default=None)


class AgentSettingsUnknown(ValueError):
    """The run's copy doesn't have this agent, so what it was started with isn't known."""


def _read(client: Any, org_id: str, run_id: str) -> dict[str, Any] | None:
    rows = (client.table("workflow_run_agents").select("agents,instructions,approval").eq("org_id", org_id).eq("run_id", run_id).limit(1).execute().data)
    row = rows[0] if isinstance(rows, list) and rows else None
    return row if isinstance(row, dict) and isinstance(row.get("agents"), dict) else None


def settings_at_start(client: Any, org_id: str, run_id: str | None) -> dict[str, Any] | None:
    """The run's copy. A run from before copies were kept gets one the first time it is asked for. None: copies aren't kept here yet."""
    from app.services.training_service import is_schema_unavailable_error

    if not run_id:
        return None
    try:
        saved = _read(client, org_id, run_id)
        if saved is None:
            run = client.table("workflow_runs").select("id,definition_snapshot").eq("org_id", org_id).eq("id", run_id).limit(1).execute().data
            if not isinstance(run, list) or not run or not isinstance(run[0], dict):
                return None
            client.rpc("copy_workflow_run_agents", {"p_run": run_id, "p_org": org_id, "p_definition": run[0].get("definition_snapshot")}).execute()
            saved = _read(client, org_id, run_id) or {"agents": {}, "instructions": []}  # It names no agent there is a record of.
        return saved
    except Exception as exc:  # noqa: BLE001
        if is_schema_unavailable_error(exc):  # The database change isn't applied yet: as before it.
            logger.warning("run_agent_settings_unavailable run_id=%s", run_id)
            return None
        raise


def _allowed_then_and_now(now: list[str], then: list[str]) -> list[str]:
    """What both lists allow. A list may name a whole app ("hubspot") or one of its tools ("hubspot_create_deal")."""
    from app.services.tool_registry import get_tool_registry

    lists = [{str(item).strip().lower() for item in names} for names in (now, then)]
    if any(everything & {"*", "all"} for everything in lists):
        open_now = bool(lists[0] & {"*", "all"})
        return then if open_now else now
    registry = get_tool_registry()

    def covered(item: str, by: set[str]) -> bool:  # As the registry reads a list. Another tool whose name starts the same isn't it.
        spec = registry.get_spec(item)
        return item in by or item.split("_", 1)[0] in by or (spec is not None and spec.integration in by)

    both = sorted({i for i in lists[0] if covered(i, lists[1])} | {i for i in lists[1] if covered(i, lists[0])})
    return both or [registry.EXACT_SCOPE]  # Nothing in common: an empty list would mean everything.


def as_started(agent: dict[str, Any], saved: dict[str, Any] | None) -> dict[str, Any]:
    """``agent`` (as it is now) with the settings it had when the run started. ``saved`` is ``settings_at_start``."""
    from app.operators.react_engine import resolve_permitted_tools

    if saved is None:
        return agent
    then = saved["agents"].get(str(agent.get("id")))
    if not isinstance(then, dict):
        raise AgentSettingsUnknown("This run doesn't have a record of this agent's settings from when it started. Start the workflow again.")
    merged = {**agent, **{key: then.get(key) for key in KEPT}}
    config = {k: v for k, v in (then.get("config") if isinstance(then.get("config"), dict) else {}).items() if k not in _TOOL_KEYS}
    merged["config"] = {**config, "permitted_tools": _allowed_then_and_now(resolve_permitted_tools(agent), resolve_permitted_tools(then))}
    guardrails = [list(side) if isinstance(side, list) else [side] if side else [] for side in (then.get("guardrails"), agent.get("guardrails"))]
    merged["guardrails"] = guardrails[0] + [item for item in guardrails[1] if item not in guardrails[0]]
    systems = [str(s).strip().lower() for s in agent.get("systems") or []]
    saved_systems = list(then.get("systems") or [])
    merged["systems"] = [s for s in saved_systems if not systems or str(s).strip().lower() in systems] if saved_systems else list(agent.get("systems") or [])
    merged[AGENT_KEY] = {**then, "org_id": str(agent.get("org_id") or ""), "instructions": list(saved.get("instructions") or []), "saved": saved}
    return merged


@contextmanager
def working_as_started(agent: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """The agent to work with, its permissions and limits also checked as they were. A task it hands on, to itself too, stays
    under the same run's copy."""
    around = _bound.get()
    if AGENT_KEY not in agent and around and around["org_id"] == str(agent.get("org_id") or ""):
        agent = as_started(agent, around["saved"])
    then = agent.get(AGENT_KEY)
    token = _bound.set({"org_id": then["org_id"], "saved": then["saved"]} if then else None)
    try:
        yield agent
    finally:
        _bound.reset(token)


def settings_then(org_id: Any, agent_id: Any) -> dict[str, Any] | None:
    """What this agent was set to when the run being worked on started. None outside such a run."""
    around = _bound.get()
    return around["saved"]["agents"].get(str(agent_id)) if around and around["org_id"] == str(org_id) else None


def permissions_at_start(org_id: Any, agent_id: Any) -> list[dict[str, Any]] | None:
    then = settings_then(org_id, agent_id)
    return None if then is None else [{**row, "org_id": org_id, "agent_id": agent_id} for row in then.get("tool_permissions") or []]


def approval_at_start(org_id: Any) -> dict[str, Any] | None:
    """The workspace's approval rules and policies when the run being worked on started. None outside such a run."""
    around = _bound.get()
    kept = around["saved"].get("approval") if around and around["org_id"] == str(org_id) else None
    return kept if isinstance(kept, dict) else None


def knowledge_at_start(then: dict[str, Any], rows_now: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The knowledge assigned then, less what was unassigned since. It steers the search; who may read a document is checked live.

    If all of it was unassigned the folders and such are kept: no assignments would mean searching everything shared. Packs aren't,
    because they are quoted as they are.
    """
    had = [row for row in then.get("knowledge") or [] if isinstance(row, dict)]
    still = {str(row.get("id")) for row in rows_now}
    return [row for row in had if str(row.get("id")) in still] or [row for row in had if row.get("source_type") != "knowledge_pack"]


def instructions_at_start(agent: dict[str, Any], rows_now: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Guidance as it was. Guardrails as they were, and any added since."""
    rows = list(agent[AGENT_KEY]["instructions"])
    had = {(str(row.get("id")), row.get("content")) for row in rows}
    return rows + [row for row in rows_now if row.get("kind") == "guardrail" and (str(row.get("id")), row.get("content")) not in had]
