"""Seal a write's resolved arguments at the in-run approval gate (owner decision, #638 option a).

A write whose arguments come from earlier steps of the same run (``param_sources``) has no
reviewed payload in the definition, so F1b leaves it unsealed and refuses it. With this seal:

1. When the run halts at an approval gate, Core computes the exact arguments of each write
   downstream of the gate whose inputs are all produced before the gate. The approver sees
   exactly those arguments (``proposed_writes`` in the approval context).
2. When the gate is approved, Core recomputes them from the run's verified node outputs (never
   from the stored approval context) and records one seal per write in the run's approval
   scope: gate, write node, invoke action, arguments, fingerprint.
3. The write step then sends exactly the sealed arguments: no ambient run parameters. A
   difference is refused before the provider is called.
4. F1b admits the dispatch only when its arguments, minus provider-routing keys, match a seal.
   A capability write dispatches as a concrete provider action; F1b admits it only when that
   action is a registered binding of the sealed capability.

Writes sealed from the definition keep their existing F1b behavior.
"""
from __future__ import annotations

from typing import Any

GATE_SEALS_KEY = "gate_sealed_writes"
# Keys that choose which connected provider runs the write, not what is written. The
# approver approves the record and values; routing stays inside the org's own bindings.
ROUTING_KEYS = frozenset({
    "connector_id", "preferred_vendor", "_capability_fallback",
    "_capability_resolved_from", "_capability_resolved_vendor",
})


def _bound_specs(config: dict[str, Any]) -> dict[str, Any]:
    specs: dict[str, Any] = {}
    static = config.get("params")
    if isinstance(static, dict):
        specs.update(static)
    dynamic = config.get("param_sources")
    if isinstance(dynamic, dict):
        specs.update(dynamic)
    return specs


def exact_write_arguments(config: dict[str, Any], parameters: dict[str, Any],
                          step_outputs: dict[str, Any] | None) -> dict[str, Any] | None:
    """The write's own arguments: its static params and its resolved sources, nothing ambient.

    None when any bound input does not resolve, so the write cannot be sealed.
    """
    from app.services.tool_service import _resolve_param_source

    arguments: dict[str, Any] = {}
    for key, spec in _bound_specs(config).items():
        value = _resolve_param_source(spec, parameters, step_outputs)
        if value in (None, "", [], {}):
            return None
        arguments[str(key)] = value
    return arguments or None


def _fingerprint(action: str, arguments: dict[str, Any]) -> str | None:
    from app.services.write_approval_fingerprints import write_target_fingerprint

    return write_target_fingerprint(
        invoke_action=action, payload={k: v for k, v in arguments.items() if k not in ROUTING_KEYS})


def _write_action(config: dict[str, Any]) -> str | None:
    from app.services.catalog_write_authority import (
        invoke_action_requires_write_approval,
    )

    action = str(config.get("action") or config.get("tool_action") or "").strip()
    return action if action and invoke_action_requires_write_approval(action) else None


def proposed_writes(graph: Any, edge_dicts: list[dict[str, Any]], gate: str,
                    node_outputs: dict[str, Any], parameters: dict[str, Any]) -> list[dict[str, Any]]:
    """Each sealable write after ``gate``: its node, action, exact arguments and fingerprint.

    A write is sealable only when every step it takes input from ran before the gate. A write
    whose inputs come later, or do not resolve, is left out and stays refused.
    """
    from app.workflows.builder_sync import _node_to_step
    from app.workflows.execution_engine_runtime import (
        _ancestor_node_ids,
        _downstream_node_ids,
    )

    before = _ancestor_node_ids(graph, gate)
    out: list[dict[str, Any]] = []
    for node_id in sorted(_downstream_node_ids(graph, gate)):
        step = _node_to_step(graph.nodes_by_id[node_id], graph.nodes_by_id, edge_dicts)
        config = step.get("config") if isinstance(step, dict) and isinstance(step.get("config"), dict) else {}
        if not isinstance(step, dict) or step.get("type") != "invoke_tool" or not (action := _write_action(config)):
            continue
        producers = {str(spec["from_step"]) for spec in _bound_specs(config).values()
                     if isinstance(spec, dict) and spec.get("from_step")}
        if not producers <= before:
            continue
        arguments = exact_write_arguments(config, parameters, node_outputs)
        fingerprint = _fingerprint(action, arguments) if arguments else None
        if fingerprint:
            out.append({"node_id": node_id, "invoke_action": action, "arguments": arguments,
                        "fingerprint": fingerprint})
    return out


def seal_gate_writes(client: Any, run_id: str, parameters: dict[str, Any], gate: str,
                     writes: list[dict[str, Any]]) -> dict[str, Any]:
    """Record the approved gate's seals in the run's approval scope; returns the new scope."""
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY
    from app.workflows.repository import merge_run_parameters

    scope = dict(parameters.get(APPROVAL_SCOPE_KEY) or {})
    kept = [s for s in (scope.get(GATE_SEALS_KEY) or []) if isinstance(s, dict)
            and s.get("node_id") not in {w["node_id"] for w in writes}]
    scope[GATE_SEALS_KEY] = kept + [{**w, "gate_node_id": gate} for w in writes]
    merge_run_parameters(client, run_id, {APPROVAL_SCOPE_KEY: scope})
    return scope


def seal_for_node(parameters: dict[str, Any] | None, node_id: str) -> dict[str, Any] | None:
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY

    scope = (parameters or {}).get(APPROVAL_SCOPE_KEY) if isinstance(parameters, dict) else None
    seals = scope.get(GATE_SEALS_KEY) if isinstance(scope, dict) else None
    matches = [s for s in (seals or []) if isinstance(s, dict) and s.get("node_id") == node_id]
    return matches[0] if len(matches) == 1 else None


def _sealed_actions(invoke_action: str, params: dict[str, Any]) -> set[str]:
    """The sealed action names this dispatch may match: itself, and its capability when the
    concrete action is a registered binding of that capability."""
    from app.capability_ontology.registry import CAPABILITY_REGISTRY

    names = {invoke_action}
    capability = str(params.get("_capability_resolved_from") or "")
    definition = CAPABILITY_REGISTRY.get(capability)
    if definition is not None:
        from app.connectors.action_catalog.tool_aliases import resolve_registry_action
        from app.services.tool_service import list_registered_actions

        registered = set(list_registered_actions())
        bound = {b.action_key for b in definition.bindings}
        bound |= {resolve_registry_action(key, registered) for key in bound}
    if definition is not None and invoke_action in bound:
        names.add(f"capability.{capability}")
    return names


def gate_seal_allows(scope: dict[str, Any] | None, invoke_action: str, params: dict[str, Any] | None) -> bool:
    """True when a gate seal in ``scope`` covers this dispatch exactly (routing keys aside)."""
    seals = scope.get(GATE_SEALS_KEY) if isinstance(scope, dict) else None
    if not seals:
        return False
    runtime = params if isinstance(params, dict) else {}
    for action in _sealed_actions(invoke_action, runtime):
        fingerprint = _fingerprint(action, runtime)
        if fingerprint and any(isinstance(s, dict) and s.get("invoke_action") == action
                               and s.get("fingerprint") == fingerprint for s in seals):
            return True
    return False
