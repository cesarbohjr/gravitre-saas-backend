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
4. F1b admits the dispatch only from the sealed write step itself (``node_id``), only when the
   definition's action allowlist admits the sealed action, only when its arguments (routing keys
   aside) match the seal, and only when the run's settled gate-decision row carries that seal:
   a seal merged into run parameters by any other path is never trusted (Nexus HOLD finding 1).
   A capability write dispatches as a concrete provider action; F1b admits it only when that
   action is a registered binding of the sealed capability.

A write with an ambient ``$NAME`` input is never sealable: its value was not produced in the
run, so the approver cannot be shown where it came from (Nexus finding 4). An input that names a
value of the event that started the run (``from_event``) says where it came from, so the approver
is shown the value and that it came with the event.

Writes sealed from the definition keep their existing F1b behavior.
"""
from __future__ import annotations

from typing import Any

from app.core.safe_dict import safe_normalize_stored_dict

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
    from app.services.step_values import set_value, whole_before_part
    from app.services.tool_service import _resolve_param_source

    arguments: dict[str, Any] = {}
    for key, spec in whole_before_part(_bound_specs(config)):
        value = _resolve_param_source(spec, parameters, step_outputs)
        if value in (None, "", [], {}):
            return None
        set_value(arguments, str(key), value)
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
    return _gate_writes(graph, edge_dicts, gate, node_outputs, parameters)[0]


def unresolved_writes(graph: Any, edge_dicts: list[dict[str, Any]], gate: str,
                      node_outputs: dict[str, Any], parameters: dict[str, Any]) -> list[str]:
    """The node ids of writes after ``gate`` whose inputs all ran before it but did not resolve.

    Such a write can never be shown or sealed at this gate, e.g. when the analysis it reads
    selected nothing. Writes fed by steps after the gate, or by ambient inputs, are not listed.
    """
    return _gate_writes(graph, edge_dicts, gate, node_outputs, parameters)[1]


def _gate_writes(graph: Any, edge_dicts: list[dict[str, Any]], gate: str, node_outputs: dict[str, Any],
                 parameters: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    from app.services.step_values import event_path, is_event_value
    from app.workflows.builder_sync import _node_to_step
    from app.workflows.execution_engine_runtime import (
        _ancestor_node_ids,
        _downstream_node_ids,
    )

    before = _ancestor_node_ids(graph, gate)
    out: list[dict[str, Any]] = []
    unresolved: list[str] = []
    for node_id in sorted(_downstream_node_ids(graph, gate)):
        step = _node_to_step(graph.nodes_by_id[node_id], graph.nodes_by_id, edge_dicts)
        config = step.get("config") if isinstance(step, dict) and isinstance(step.get("config"), dict) else {}
        if not isinstance(step, dict) or step.get("type") != "invoke_tool" or not (action := _write_action(config)):
            continue
        if any(isinstance(spec, str) and spec.startswith("$") for spec in _bound_specs(config).values()):
            continue  # an ambient input (in params or param_sources): not produced in this run
        if any(is_event_value(spec) and (key in ROUTING_KEYS or event_path(spec) is None)
               for key, spec in _bound_specs(config).items()):
            continue  # whoever sent the event never chooses the connection
        producers = {str(spec["from_step"]) for spec in _bound_specs(config).values()
                     if isinstance(spec, dict) and spec.get("from_step")}
        if not producers <= before:
            continue
        arguments = exact_write_arguments(config, parameters, node_outputs)
        fingerprint = _fingerprint(action, arguments) if arguments else None
        if fingerprint:
            out.append({"node_id": node_id, "invoke_action": action, "arguments": arguments,
                        "fingerprint": fingerprint, **_named_event_values(config)})
        elif _a_produced_input_is_empty(config, parameters, node_outputs):
            unresolved.append(node_id)
    return out, unresolved


def _named_event_values(config: dict[str, Any]) -> dict[str, list[str]]:
    """Which arguments came with the event that started the run, so the approver is told."""
    from app.services.step_values import is_event_value

    named = sorted(str(key) for key, spec in _bound_specs(config).items() if is_event_value(spec))
    return {"from_event": named} if named else {}


def _a_produced_input_is_empty(config: dict[str, Any], parameters: dict[str, Any],
                               node_outputs: dict[str, Any]) -> bool:
    """True when an input the write takes from an earlier step, or from the event, resolved to nothing.

    A write that is unsealable for another reason (an empty static parameter, no bound
    parameters) is not "unresolved": its gate is still offered, as F1b's scope allows.
    """
    from app.services.step_values import is_event_value
    from app.services.tool_service import _resolve_param_source

    return any(isinstance(spec, dict) and (spec.get("from_step") or is_event_value(spec))
               and _resolve_param_source(spec, parameters, node_outputs) in (None, "", [], {})
               for spec in _bound_specs(config).values())


def seal_gate_writes(client: Any, run_id: str, parameters: dict[str, Any], gate: str,
                     writes: list[dict[str, Any]]) -> dict[str, Any]:
    """Record the approved gate's seals in the run's approval scope; returns the new scope."""
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY
    from app.workflows.repository import merge_run_parameters

    raw_scope = parameters.get(APPROVAL_SCOPE_KEY)
    if raw_scope is not None and not isinstance(raw_scope, dict):
        raise ValueError("Approval scope must be a stored object")
    scope = safe_normalize_stored_dict(parameters, key=APPROVAL_SCOPE_KEY)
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
    from app.capability_ontology.registry import get_capability

    names = {invoke_action}
    capability = str(params.get("_capability_resolved_from") or "")
    # Resolve the same live, trusted bindings used by the planner. Keep the
    # exact canonical ID constraint even though lookup also normalizes input.
    definition = get_capability(capability)
    if definition is not None and definition.capability_id == capability:
        from app.connectors.action_catalog.tool_aliases import resolve_registry_action
        from app.services.tool_service import list_registered_actions

        registered = set(list_registered_actions())
        bound = {b.action_key for b in definition.bindings}
        bound |= {resolve_registry_action(key, registered) for key in bound}
        if invoke_action in bound:
            names.add(f"capability.{capability}")
    return names


def matching_gate_seal(scope: dict[str, Any] | None, invoke_action: str, params: dict[str, Any] | None,
                       step_id: str | None) -> dict[str, Any] | None:
    """The seal of write step ``step_id`` that covers this dispatch exactly (routing keys aside).

    A seal covers only its own write step, so another node or an agent call in the same run
    cannot borrow it (Nexus finding 5).
    """
    seals = scope.get(GATE_SEALS_KEY) if isinstance(scope, dict) else None
    if not seals or not step_id:
        return None
    runtime = params if isinstance(params, dict) else {}
    for action in _sealed_actions(invoke_action, runtime):
        fingerprint = _fingerprint(action, runtime)
        for seal in seals:
            if (fingerprint and isinstance(seal, dict) and seal.get("node_id") == step_id
                    and seal.get("invoke_action") == action and seal.get("fingerprint") == fingerprint
                    and (not (seal.get("arguments") or {}).get("connector_id")
                         or (seal.get("arguments") or {}).get("connector_id") == runtime.get("connector_id"))):
                return seal
    return None


SEAL_SPENT_KEY = "seal_spent_by"
# An approval that showed several writes (a loop's items): which attempt spent it for each of them, and how many have.
SEALS_SPENT_KEY, SEALS_SPENT_COUNT_KEY = "seals_spent_by", "seals_spent"
SPENDING_KEYS = frozenset({SEAL_SPENT_KEY, SEALS_SPENT_KEY, SEALS_SPENT_COUNT_KEY})


def _gate_rows(client: Any, org_id: str, run_id: str, step_id: str) -> list[dict[str, Any]]:
    return (client.table("workflow_steps").select("id,step_index,status,output_snapshot").eq("org_id", org_id)
            .eq("run_id", run_id).eq("step_id", step_id).execute().data or [])


def _index(row: dict[str, Any]) -> int:
    try:
        return int(row.get("step_index"))
    except (TypeError, ValueError):
        return -1


def _spend_on(client: Any, org_id: str, run_id: str, decision_row: dict[str, Any],
              decision: dict[str, Any], attempt_id: str, one_of_several: str | None = None) -> bool:
    """Bind the approval to this one write attempt, once (a conditional update of the decision row).

    The binding lives on the gate's decision row, which a retry of the write never deletes, so
    a retried or re-routed attempt (a new step row) finds the approval already spent.

    ``one_of_several``: the write's node, when the approver was shown more than one write. Each of them is then
    approved for one attempt of its own. An approval spent before that was kept for each write stays spent for all.
    """
    spent, each = decision.get(SEAL_SPENT_KEY), decision.get(SEALS_SPENT_KEY)
    if spent and not (one_of_several and isinstance(each, dict)):
        return str(spent) == attempt_id
    if not decision_row.get("id"):
        return False
    bound: dict[str, Any] = {SEAL_SPENT_KEY: attempt_id}
    if one_of_several:
        each = each if isinstance(each, dict) else {}
        if one_of_several in each:
            return str(each[one_of_several]) == attempt_id
        bound = {SEAL_SPENT_KEY: spent or attempt_id, SEALS_SPENT_KEY: {**each, one_of_several: attempt_id}, SEALS_SPENT_COUNT_KEY: len(each) + 1}
    claim = (client.table("workflow_steps").update({"output_snapshot": {**decision, **bound}})
             .eq("id", decision_row["id"]).eq("org_id", org_id).eq("run_id", run_id))
    # The row is written whole, so it must still hold exactly the bindings that were read.
    claim = claim.eq(f"output_snapshot->>{SEALS_SPENT_COUNT_KEY}", str(len(each))) if spent else claim.is_(f"output_snapshot->>{SEAL_SPENT_KEY}", "null")
    return len(claim.execute().data or []) == 1


def gate_seal_is_current(client: Any, org_id: str, run_id: str, seal: dict[str, Any]) -> bool:
    """True when the seal comes from the gate's current decision and backs this write attempt.

    - The gate's newest decision row (by step index, any status) must be a completed approval
      that shows exactly this write. An older approval, superseded by a later rejection, skip
      or re-approval of the same gate, vouches for nothing (Nexus 7676533747, item 1).
    - One approval, one write attempt (Nexus 7676939960, N1): after that decision the write
      step must have exactly one row, the running current attempt. Any other row, completed,
      skipped or failed, means an earlier attempt already used the approval.
    - An approval that showed several writes is spent for each of them on its own, by the same rule.
    - The first admitted dispatch binds the approval to its attempt on the decision row. A
      retry of the write deletes and recreates the write's rows, so the new attempt finds the
      approval bound to another row and is refused. A repeated dispatch inside the same attempt
      is still that one write.

    Only the approved-resume path writes these rows. Run parameters can be edited; step rows
    cannot.
    """
    gate, node = str(seal.get("gate_node_id") or ""), str(seal.get("node_id") or "")
    if not (client and org_id and run_id and gate and node):
        return False
    try:
        decisions = _gate_rows(client, org_id, run_id, gate)
        writes = _gate_rows(client, org_id, run_id, node)
        if not decisions:
            return False
        newest = max(decisions, key=_index)
        if [d for d in decisions if _index(d) == _index(newest)] != [newest] or newest.get("status") != "completed":
            return False
        decision = newest.get("output_snapshot") if isinstance(newest.get("output_snapshot"), dict) else {}
        context = decision.get("approval_context") if isinstance(decision.get("approval_context"), dict) else {}
        shown = {k: v for k, v in seal.items() if k != "gate_node_id"}
        if not (decision.get("approved") is True and decision.get("decision") == "approved"
                and any(isinstance(w, dict) and w == shown for w in context.get("proposed_writes") or [])):
            return False
        several = len({w.get("node_id") for w in context["proposed_writes"] if isinstance(w, dict)}) > 1
        attempts = [w for w in writes if _index(w) > _index(newest)]
        if len(attempts) != 1 or attempts[0].get("status") != "running" or not attempts[0].get("id"):
            return False
        return _spend_on(client, org_id, run_id, newest, decision, str(attempts[0]["id"]), node if several else None)
    except Exception:  # noqa: BLE001 - an unreadable or unwritable record cannot vouch for a write
        return False
