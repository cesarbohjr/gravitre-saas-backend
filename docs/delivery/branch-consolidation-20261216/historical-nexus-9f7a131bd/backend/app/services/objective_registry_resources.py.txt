"""Saved workflows and agents as objective-composer resources (D06).

The composer covers an objective's required capabilities with connected
resources. Before this module it saw only connectors and built-in web
research, so a workflow or agent the org had already saved was never reused.

Both come from the shared capability registry (``list_saved_workflows`` and
``list_agents``). A saved asset serves a capability only through an action
that the capability ontology binds to it, and only when that action's system
is connected. Nothing here executes, approves or writes. A selected resource is
an execution candidate; every write still goes through the governed runtime.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from app.services.objective_capability_composer import CapabilityResource

WORKFLOW_PRIORITY = 5   # prefer the org's own saved, governed workflow at equal coverage
AGENT_PRIORITY = 20     # after direct connectors (10); before public web research (90)
_PLATFORM_VENDORS = frozenset({"email", "webhook", "gravitre"})


def _vendor(action: str) -> str:
    from app.connectors.action_catalog.tool_aliases import REGISTRY_VENDOR_PREFIX_ALIASES

    prefix = str(action or "").split(".", 1)[0].strip().lower()
    inverse = {short: long for long, short in REGISTRY_VENDOR_PREFIX_ALIASES.items()}
    return inverse.get(prefix, prefix)


def _canonical(action: str) -> str:
    from app.connectors.action_catalog.action_id_aliases import resolve_canonical_action_id

    return resolve_canonical_action_id(str(action or "").strip())


@lru_cache(maxsize=1)
def action_capabilities() -> dict[str, tuple[tuple[str, str, str], ...]]:
    """Canonical action key -> ((capability_id, vendor, kind), ...), from the ontology bindings."""
    from app.capability_ontology.registry import CAPABILITY_REGISTRY
    from app.connectors.action_catalog.tool_aliases import registry_keys_for_catalog_tool

    index: dict[str, list[tuple[str, str, str]]] = {}
    for capability_id, definition in CAPABILITY_REGISTRY.items():
        for binding in definition.bindings:
            for key in {binding.action_key, *registry_keys_for_catalog_tool(binding.action_key)}:
                entry = (capability_id, binding.vendor, binding.kind)
                bucket = index.setdefault(_canonical(key), [])
                if entry not in bucket:
                    bucket.append(entry)
    return {k: tuple(v) for k, v in index.items()}


def _catalog_vendor(vendor: str) -> bool:
    from app.capabilities.registry import list_actions

    return bool(list_actions(vendor=vendor))


def workflow_resource(
    workflow: dict[str, Any], *, connected: set[str], capabilities: set[str]
) -> CapabilityResource | None:
    """A saved workflow serves the required capabilities its steps' actions are bound to.

    It counts as connected only when every catalog system its steps call is
    connected: a workflow that would fail on a disconnected step is not offered.
    """
    from app.capabilities.registry import get_action

    if str(workflow.get("status") or "").lower() != "active" or not workflow.get("id"):
        return None
    actions = [str(a) for a in workflow.get("actions") or [] if str(a).strip()]
    if not actions:
        return None
    index = action_capabilities()
    serves: set[str] = set()
    writes: set[str] = set()
    for action in actions:
        for capability_id, _vendor_name, kind in index.get(_canonical(action), ()):
            if capability_id in capabilities:
                serves.add(capability_id)
                if kind == "write":
                    writes.add(capability_id)
    if not serves:
        return None
    vendors = {_vendor(a) for a in actions}
    reachable = all(v in connected or v in _PLATFORM_VENDORS or not _catalog_vendor(v) for v in vendors)
    caps = [get_action(a) or get_action(_canonical(a)) for a in actions]
    verified = all(
        cap is not None and cap.implemented and (cap.access != "write" or (cap.verification_mode or "none") != "none")
        for cap in caps
    )
    return CapabilityResource(
        resource_id=f"workflow:{workflow['id']}",
        kind="workflow",
        capabilities=frozenset(serves),
        connected=reachable,
        writable=bool(writes),
        verified=verified,
        priority=WORKFLOW_PRIORITY,
    )


def agent_resource(
    agent: dict[str, Any], *, connected: set[str], capabilities: set[str]
) -> CapabilityResource | None:
    """A saved agent serves the capabilities it declares, through a connected binding.

    ``capabilities`` on the operator may hold ontology ids or catalog action keys.
    A plan-only agent never serves a write capability. Agent outcomes are
    delegated, so the resource is never marked verified.
    """
    from app.capability_ontology.registry import get_capability

    if str(agent.get("status") or "").lower() != "active" or not agent.get("id"):
        return None
    declared = [str(c).strip() for c in agent.get("capabilities") or [] if isinstance(c, str) and str(c).strip()]
    index = action_capabilities()
    reads: set[str] = set()
    writes: set[str] = set()
    for item in declared:
        definition = get_capability(item)
        if definition is not None:
            pairs = [(definition.capability_id, b.vendor, b.kind) for b in definition.bindings]
        else:
            pairs = list(index.get(_canonical(item), ()))
        for capability_id, vendor, kind in pairs:
            if capability_id in capabilities and (vendor in connected or vendor in _PLATFORM_VENDORS):
                (writes if kind == "write" else reads).add(capability_id)
    if str(agent.get("executionMode") or "plan_only") == "plan_only":
        writes = set()  # a plan-only agent serves only what a read binding reaches
    serves = reads | writes
    if not serves:
        return None
    return CapabilityResource(
        resource_id=f"agent:{agent['id']}",
        kind="agent",
        capabilities=frozenset(serves),
        connected=True,
        writable=bool(writes),
        verified=False,
        priority=AGENT_PRIORITY,
    )


def saved_resources(context: dict[str, Any], capabilities: set[str]) -> list[CapabilityResource]:
    connected = set(context.get("connected") or [])
    out: list[CapabilityResource] = []
    for workflow in context.get("savedWorkflows") or []:
        resource = workflow_resource(workflow, connected=connected, capabilities=capabilities)
        if resource is not None:
            out.append(resource)
    for agent in context.get("savedAgents") or []:
        resource = agent_resource(agent, connected=connected, capabilities=capabilities)
        if resource is not None:
            out.append(resource)
    return out


def reused_assets(composition: dict[str, Any], context: dict[str, Any]) -> list[dict[str, Any]]:
    """The saved workflows and agents the composition selected, by name, for the brief."""
    from app.capability_ontology.registry import get_capability

    names: dict[str, str] = {}
    for workflow in context.get("savedWorkflows") or []:
        names[f"workflow:{workflow.get('id')}"] = str(workflow.get("name") or "Saved workflow")
    for agent in context.get("savedAgents") or []:
        names[f"agent:{agent.get('id')}"] = str(agent.get("name") or "Saved agent")
    reused: list[dict[str, Any]] = []
    for selected in composition.get("selected") or []:
        rid = str(selected.get("resource_id") or "")
        if selected.get("kind") not in {"workflow", "agent"} or rid not in names:
            continue
        labels = []
        for capability_id in selected.get("serves") or []:
            definition = get_capability(capability_id)
            labels.append(definition.label if definition is not None else capability_id)
        reused.append(
            {
                "resourceId": rid,
                "kind": selected["kind"],
                "name": names[rid],
                "serves": list(selected.get("serves") or []),
                "servesLabels": labels,
                "verified": bool(selected.get("verified")),
            }
        )
    return reused


def reuse_lines(reused: list[dict[str, Any]]) -> list[str]:
    lines = []
    for item in reused:
        what = ", ".join(label.lower() for label in item["servesLabels"]) or "part of the plan"
        noun = "workflow" if item["kind"] == "workflow" else "agent"
        lines.append(f"Reuses your saved {noun} “{item['name']}” to {what}.")
    return lines
