"""Compile one reviewable capability write into the immutable run snapshot."""
from copy import deepcopy


class ObjectiveWriteBindingError(ValueError):
    pass


def freeze_objective_write(definition, plan_vendors, *, is_write, resolve_for_vendor):
    """Use the server-composed plan's vendor; never infer from an approval or alias.

    The runtime's approval and connector checks still run. This changes only the
    approval-bound snapshot, not the shared Marketplace definition.
    """
    if not isinstance(definition, dict) or not isinstance(plan_vendors, dict):
        raise ObjectiveWriteBindingError("Missing canonical Objective definition or vendor plan")
    steps = definition.get("steps")
    if not isinstance(steps, list):
        raise ObjectiveWriteBindingError("Missing canonical workflow steps")
    writes = []
    for step in steps:
        if not isinstance(step, dict) or step.get("type") != "invoke_tool":
            continue
        cfg = step.get("config")
        if isinstance(cfg, dict) and isinstance(cfg.get("action"), str) and is_write(cfg["action"]):
            writes.append(step)
    if len(writes) != 1:
        return definition  # no single-action Nexus recommendation on this run
    candidate = writes[0]
    aid = candidate["config"]["action"]
    if not aid.startswith("capability."):
        return definition
    cap = aid.removeprefix("capability.")
    step_id = candidate.get("id")
    if not step_id or sum(isinstance(x, dict) and x.get("id") == step_id for x in steps) != 1:
        raise ObjectiveWriteBindingError("Ambiguous governed step identity")
    vendor = plan_vendors.get(cap)
    if not isinstance(vendor, str) or not vendor.strip() or vendor != vendor.strip():
        raise ObjectiveWriteBindingError("The Objective has no exact proposed provider for this write")
    resolved = resolve_for_vendor(cap, vendor)
    if not isinstance(resolved, str) or not resolved or resolved.startswith("capability.") or not is_write(resolved):
        raise ObjectiveWriteBindingError("The proposed provider has no registered write for this capability")
    output = deepcopy(definition)
    graph = output.get("graph")
    nodes = graph.get("nodes") if isinstance(graph, dict) else None
    if nodes:
        if not isinstance(nodes, list):
            raise ObjectiveWriteBindingError("Invalid approval graph")
        graph_copies = [n for n in nodes if isinstance(n, dict) and n.get("id") == step_id]
        if len(graph_copies) != 1:
            raise ObjectiveWriteBindingError("Graph does not match the guarded step")
        cfg = graph_copies[0].get("config")
        if not isinstance(cfg, dict) or cfg.get("action") != aid or cfg.get("tool_action") not in (None, "", aid):
            raise ObjectiveWriteBindingError("Graph action differs from guarded step")
        if cfg.get("tool_action"):
            cfg["tool_action"] = resolved
        cfg["action"] = resolved
    cfg = next(x["config"] for x in output["steps"] if isinstance(x, dict) and x.get("id") == step_id)
    if cfg.get("tool_action") not in (None, "", aid):
        raise ObjectiveWriteBindingError("Step action aliases disagree")
    if cfg.get("tool_action"):
        cfg["tool_action"] = resolved
    cfg["action"] = resolved
    return output


def compile_objective_write(definition, plan_vendors):
    """Resolve only through the same capability registry and concrete catalog as Core."""
    from app.capability_ontology.resolver import resolve_capability
    from app.connectors.action_catalog.tool_aliases import resolve_registry_action
    from app.services.catalog_write_authority import invoke_action_requires_write_approval
    from app.services.tool_service import list_registered_actions

    def resolve_for_vendor(cap, vendor):
        decision = resolve_capability(cap, connected_integrations=[vendor])
        if not decision.ok or decision.ambiguous or decision.resolved_vendor != vendor or not decision.resolved_action:
            return None
        registered = set(list_registered_actions())
        canonical = resolve_registry_action(decision.resolved_action, registered)
        return canonical if canonical in registered else None

    return freeze_objective_write(definition, plan_vendors, is_write=invoke_action_requires_write_approval,
                                  resolve_for_vendor=resolve_for_vendor)
