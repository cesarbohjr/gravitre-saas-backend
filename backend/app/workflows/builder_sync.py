"""STA-19: Persist visual builder graph and compile to workflow_defs steps."""
from __future__ import annotations

import logging
import uuid
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any

from app.workflows.branching import edge_branches, normalize_paths, slug as branch_slug
from app.workflows.constants import SCHEMA_VERSION
from app.workflows.repository import (
    create_workflow_edge,
    create_workflow_node,
    create_workflow_version,
    get_next_workflow_version_number,
    set_active_workflow_version,
)
from app.workflows.binding_validation import assert_bindings_valid
from app.workflows.schema import validate_definition
from app.workflows.schema_sync import (
    _builder_nodes_from_contract,
    contract_edges_from_builder,
    contract_nodes_from_builder,
    sync_legacy_workflow_to_contract,
)
from app.core.safe_dict import safe_normalize_stored_dict

logger = logging.getLogger(__name__)

PERSISTED_GRAPH_NODE_TYPES = frozenset(
    {
        "agent",
        "task",
        "connector",
        "tool",
        "source",
        "approval",
        "council",
        "decision",
        "if",
        "switch",
        "merge",
        "loop",
    }
)
# Canvas-only types stored as task + builder_node_type until DB enum expands.
BUILDER_ONLY_NODE_TYPES = frozenset({"council", "decision", "if", "switch", "merge", "loop"})
LEGACY_PERSISTED_NODE_TYPES = frozenset({"agent", "task", "connector", "tool", "source", "approval"})


def persist_node_type(canvas_type: str) -> tuple[str, dict[str, Any]]:
    """Map builder-only node types to DB-safe types while preserving canvas type in metadata."""
    from app.workflows.definition_resolver import normalize_legacy_node_type

    normalized = normalize_legacy_node_type(canvas_type)
    if normalized in BUILDER_ONLY_NODE_TYPES:
        return "task", {"builder_node_type": normalized}
    if normalized in LEGACY_PERSISTED_NODE_TYPES:
        return normalized, {}
    return "task", {}


def restore_node_type(node: dict[str, Any]) -> str:
    from app.workflows.definition_resolver import normalize_legacy_node_type

    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    builder_type = metadata.get("builder_node_type")
    if isinstance(builder_type, str) and builder_type in PERSISTED_GRAPH_NODE_TYPES:
        return builder_type
    stored = normalize_legacy_node_type(
        str(node.get("node_type") or node.get("type") or "task")
    )
    if stored in PERSISTED_GRAPH_NODE_TYPES:
        return stored
    return "task"


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError):
        return False


def _remap_step_reference(spec: Any, node_ids: dict[str, str]) -> Any:
    """A ``from_step`` binding with its producer renamed to the stored node id.

    An unknown producer is left as written, so binding validation still refuses it."""
    if not isinstance(spec, dict):
        return spec
    out = dict(spec)
    for key in ("from_step", "fromStep"):
        producer = str(out.get(key) or "").strip()
        if producer in node_ids:
            out[key] = node_ids[producer]
    return out


def _remap_step_references(
    config: dict[str, Any], metadata: dict[str, Any], node_ids: dict[str, str]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Every step-id reference in a node, renamed with the node ids it is stored under.

    A Play binds write inputs ``from_step`` its analysis, and the analysis binds each id field
    to a read (``select_members``). Install gives non-UUID step ids new UUIDs, so these must
    move with them or the stored version references steps that no longer exist (#638 S2)."""
    config = dict(config)
    for key in ("param_sources", "paramSources"):
        sources = config.get(key)
        if isinstance(sources, dict):
            config[key] = {param: _remap_step_reference(spec, node_ids) for param, spec in sources.items()}
    if "message_from_step" in config:
        config["message_from_step"] = _remap_step_reference(config["message_from_step"], node_ids)
    metadata = dict(metadata)
    members = metadata.get("select_members")
    if isinstance(members, dict):
        metadata["select_members"] = {
            field: node_ids.get(str(step), step) if isinstance(step, str) else step
            for field, step in members.items()
        }
    stage = metadata.get("select_stage")
    if isinstance(stage, dict):
        metadata["select_stage"] = {**stage, **{k: node_ids.get(stage[k], stage[k]) for k in ("read", "write", "evidence")
                                                if isinstance(stage.get(k), str)}}
    return config, metadata


def _node_position(node: dict[str, Any]) -> dict[str, int]:
    position = node.get("position")
    if isinstance(position, dict):
        return {"x": int(position.get("x") or 0), "y": int(position.get("y") or 0)}
    return {
        "x": int(
            node.get("position_x")
            or node.get("positionX")
            or 0
        ),
        "y": int(
            node.get("position_y")
            or node.get("positionY")
            or 0
        ),
    }


def edge_endpoints(raw: dict[str, Any]) -> tuple[str, str]:
    """Normalize builder edge endpoints from snake_case, camelCase, or contract keys.

    PUT /builder dumps Pydantic models with ``by_alias=True`` (``fromNodeId`` /
    ``toNodeId``). Sync must accept those keys or every edge is silently skipped
    after ``delete_workflow_graph`` — the Phase 0 canvas-wiring persistence bug.
    """
    from_id = str(
        raw.get("from_node_id")
        or raw.get("fromNodeId")
        or raw.get("from")
        or raw.get("source")
        or raw.get("source_node_id")
        or ""
    ).strip()
    to_id = str(
        raw.get("to_node_id")
        or raw.get("toNodeId")
        or raw.get("to")
        or raw.get("target")
        or raw.get("target_node_id")
        or ""
    ).strip()
    return from_id, to_id


def _outgoing_targets(node_id: str, edges: list[dict[str, Any]]) -> list[str]:
    return [str(e["to_node_id"]) for e in edges if str(e.get("from_node_id")) == str(node_id)]


def _topological_node_order(node_ids: list[str], edges: list[dict[str, Any]]) -> list[str]:
    indegree: dict[str, int] = {nid: 0 for nid in node_ids}
    adjacency: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        src = str(edge.get("from_node_id") or "")
        dst = str(edge.get("to_node_id") or "")
        if src not in indegree or dst not in indegree:
            continue
        adjacency[src].append(dst)
        indegree[dst] += 1
    queue = deque([nid for nid in node_ids if indegree[nid] == 0])
    ordered: list[str] = []
    while queue:
        current = queue.popleft()
        ordered.append(current)
        for nxt in adjacency.get(current, []):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    for nid in node_ids:
        if nid not in ordered:
            ordered.append(nid)
    return ordered


def _resolve_agent_ids(node: dict[str, Any], nodes_by_id: dict[str, dict], edges: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    config = node.get("config") if isinstance(node.get("config"), dict) else {}
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    agent_id = (
        metadata.get("agent_id")
        or metadata.get("agentId")
        or config.get("agent_id")
        or config.get("agentId")
        or node.get("operator_id")
    )
    next_agent_id = metadata.get("next_agent_id") or metadata.get("nextAgentId") or config.get("next_agent_id")
    if not next_agent_id:
        for target_id in _outgoing_targets(str(node["id"]), edges):
            target = nodes_by_id.get(target_id)
            if not target or (target.get("node_type") or "") != "agent":
                continue
            t_cfg = target.get("config") if isinstance(target.get("config"), dict) else {}
            t_meta = target.get("metadata") if isinstance(target.get("metadata"), dict) else {}
            candidate = (
                t_meta.get("agent_id")
                or t_meta.get("agentId")
                or t_cfg.get("agent_id")
                or t_cfg.get("agentId")
                or target.get("operator_id")
            )
            if candidate:
                next_agent_id = str(candidate)
                break
    return (str(agent_id) if agent_id else None, str(next_agent_id) if next_agent_id else None)


def _normalize_tool_action(config: dict[str, Any]) -> str | None:
    action = config.get("tool_action") or config.get("action")
    if action is None:
        return None
    text = str(action).strip()
    return text or None


def _invoke_tool_step(
    step_id: str,
    name: str,
    config: dict[str, Any],
    *,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = {k: v for k, v in config.items() if k not in {"tool_action", "action"}}
    action = _normalize_tool_action(config)
    if action:
        cfg["action"] = action
    step: dict[str, Any] = {"id": step_id, "name": name, "type": "invoke_tool", "config": cfg}
    if metadata:
        step["metadata"] = metadata
    return step


def _node_to_step(node: dict[str, Any], nodes_by_id: dict[str, dict], edges: list[dict[str, Any]]) -> dict[str, Any] | None:
    node_type = restore_node_type(node)
    step_id = str(node["id"])
    name = str(node.get("name") or node.get("title") or step_id)
    config = node.get("config") if isinstance(node.get("config"), dict) else {}
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}

    if node_type in {"source", "trigger"}:
        return None
    if node_type == "agent":
        agent_id, next_agent_id = _resolve_agent_ids(node, nodes_by_id, edges)
        step_metadata: dict[str, Any] = {
            "task": metadata.get("task") or config.get("task") or node.get("instruction") or name,
        }
        if agent_id:
            step_metadata["agent_id"] = agent_id
        if next_agent_id:
            step_metadata["next_agent_id"] = next_agent_id
            step_metadata["receiver_task"] = (
                metadata.get("receiver_task")
                or config.get("receiver_task")
                or "Continue workflow using the handoff briefing"
            )
        if metadata.get("role"):
            step_metadata["role"] = metadata.get("role")
        # The fields a write takes from this analysis, and the read each id must come from.
        if "deal_target_policy" in metadata:
            # Preserve the declared ranking and its input together across install
            # and Canvas save. Missing briefing must stay missing (abstention).
            step_metadata["deal_target_policy"] = metadata["deal_target_policy"]
            if metadata.get("briefing_from_steps") is True:
                step_metadata["briefing_from_steps"] = True
        for key in ("select", "select_members", "select_stage"):
            if metadata.get(key):
                step_metadata[key] = metadata[key]
        return {"id": step_id, "name": name, "type": "agent", "metadata": step_metadata, "config": {}}
    if node_type == "connector":
        tool_action = config.get("tool_action") or config.get("action")
        if not tool_action:
            vendor = (
                config.get("vendor")
                or config.get("connector")
                or metadata.get("vendor")
            )
            selected = (
                config.get("selected_action")
                or config.get("selectedAction")
                or metadata.get("selectedAction")
            )
            if vendor and selected:
                selected_text = str(selected).strip()
                vendor_text = str(vendor).strip()
                tool_action = (
                    selected_text
                    if selected_text.startswith(f"{vendor_text}.")
                    else f"{vendor_text}.{selected_text}"
                )
                config = {**config, "action": tool_action, "tool_action": tool_action}
        if tool_action in {"slack.post_message", "slack_post_message"}:
            return {
                "id": step_id,
                "name": name,
                "type": "slack_post_message",
                "config": {k: v for k, v in config.items() if k != "tool_action"},
            }
        if tool_action in {"email.send", "email_send"}:
            return {"id": step_id, "name": name, "type": "email_send", "config": dict(config)}
        if tool_action in {"webhook.post", "webhook_post"}:
            return {"id": step_id, "name": name, "type": "webhook_post", "config": dict(config)}
        if tool_action:
            return _invoke_tool_step(step_id, name, config, metadata=metadata or None)
    if node_type == "tool":
        mapped = config.get("step_type") or config.get("tool_action")
        if mapped in {"slack_post_message", "email_send", "webhook_post", "rag_retrieve", "noop"}:
            return {"id": step_id, "name": name, "type": str(mapped), "config": dict(config)}
        if mapped == "invoke_tool" or (mapped and "." in str(mapped)):
            return _invoke_tool_step(step_id, name, config, metadata=metadata or None)
    if node_type == "council":
        council_cfg = metadata.get("councilConfig") if isinstance(metadata.get("councilConfig"), dict) else {}
        if not council_cfg and isinstance(config.get("councilConfig"), dict):
            council_cfg = config.get("councilConfig")
        return {
            "id": step_id,
            "name": name,
            "type": "council",
            "config": {
                "objective": council_cfg.get("objective") or metadata.get("objective"),
                "options": council_cfg.get("options") or ["enroll", "nurture"],
                "output_paths": council_cfg.get("outputPaths") or council_cfg.get("output_paths") or {},
                "decision_method": council_cfg.get("decisionMethod") or council_cfg.get("decision_method"),
                "confidence_threshold": council_cfg.get("confidenceThreshold")
                or council_cfg.get("confidence_threshold"),
                "source_step_id": council_cfg.get("sourceStepId") or council_cfg.get("source_step_id"),
                "agent_ids": council_cfg.get("agentIds") or council_cfg.get("agent_ids") or [],
                "max_rounds": council_cfg.get("maxRounds") or council_cfg.get("max_rounds"),
            },
            "metadata": metadata or {},
        }
    if node_type in {"decision", "if", "switch"}:
        decision_cfg = metadata.get("decisionConfig") if isinstance(metadata.get("decisionConfig"), dict) else {}
        if not decision_cfg and isinstance(config.get("decisionConfig"), dict):
            decision_cfg = config.get("decisionConfig")
        strategy = str(decision_cfg.get("strategy") or config.get("strategy") or "rule-based")
        # The decision-level text is the expression for rules and the instructions for AI.
        decision_text = str(decision_cfg.get("conditions") or "").strip()
        expression = (
            config.get("expression")
            or config.get("condition")
            or decision_cfg.get("expression")
            or (decision_text if strategy == "rule-based" else "")
        )
        raw_paths = (
            metadata.get("outputPaths")
            or decision_cfg.get("outputPaths")
            or decision_cfg.get("output_paths")
            or config.get("outputPaths")
            or config.get("branches")
            or []
        )
        paths = normalize_paths(raw_paths)
        if node_type == "if" and str(expression or "").strip():
            # IF keeps its test on the node; the non-default path is "taken when it holds".
            for path in paths:
                if not path["is_default"] and not path["condition"]:
                    path["condition"] = str(expression).strip()
        node_aliases: dict[str, str] = {}
        for other_id, other in nodes_by_id.items():
            other_name = other.get("name") or other.get("title")
            if other_name:
                node_aliases.setdefault(branch_slug(other_name), str(other_id))
        return {
            "id": step_id,
            "name": name,
            "type": "condition",
            "config": {
                "builder_node_type": node_type,
                "expression": expression,
                "strategy": strategy,
                "paths": paths,
                "objective": decision_cfg.get("objective") or "",
                "instructions": decision_text if strategy != "rule-based" else "",
                "node_aliases": node_aliases,
                "default_branch": decision_cfg.get("defaultPath")
                or decision_cfg.get("default_branch")
                or config.get("default_branch")
                or "default",
            },
            "metadata": metadata or {},
        }
    if node_type == "merge":
        return {
            "id": step_id,
            "name": name,
            "type": "noop",
            "config": {
                "builder_node_type": "merge",
                "merge_mode": config.get("merge_mode") or metadata.get("merge_mode") or "wait_all",
            },
            "metadata": {**(metadata or {}), "logic_node": "merge"},
        }
    if node_type == "loop":
        return {
            "id": step_id,
            "name": name,
            "type": "noop",
            "config": {
                "builder_node_type": "loop",
                "collection": config.get("collection") or metadata.get("collection"),
                "max_iterations": config.get("max_iterations") or metadata.get("max_iterations") or 10,
                **({"repeated": config["repeated"]} if "repeated" in config else {}),  # Set by repeat.py when its steps are written out.
            },
            "metadata": {**(metadata or {}), "logic_node": "loop"},
        }
    if node_type in {"approval", "task"}:
        if node_type == "approval":
            return {
                "id": step_id,
                "name": name,
                "type": "approval",
                "config": dict(config),
                "metadata": metadata or {},
            }
        return {
            "id": step_id,
            "name": name,
            "type": "noop",
            "config": {"builder_node_type": node_type},
            "metadata": metadata or {"simulated": True},
        }
    return {"id": step_id, "name": name, "type": "noop", "config": dict(config)}


def prepare_builder_edge(edge: dict[str, Any], workflow_id: str, environment_name: str) -> dict[str, Any]:
    """Normalize canvas/contract edges so API responses always include id + workflow_id."""
    from_id = edge.get("from_node_id") or edge.get("from")
    to_id = edge.get("to_node_id") or edge.get("to")
    if not from_id or not to_id:
        raise ValueError("Builder edge missing from/to node ids")
    edge_id = edge.get("id") or f"{from_id}->{to_id}"
    return {
        **edge,
        "id": str(edge_id),
        "workflow_id": str(edge.get("workflow_id") or workflow_id),
        "environment": edge.get("environment") or environment_name,
        "from_node_id": str(from_id),
        "to_node_id": str(to_id),
    }


def _contract_builder_graph(client: Any, org_id: str, workflow_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    contract_row = (
        client.table("workflows")
        .select("nodes, edges")
        .eq("org_id", org_id)
        .eq("id", str(workflow_id))
        .limit(1)
        .execute()
    )
    if not contract_row.data:
        return [], []
    row = contract_row.data[0]
    contract_nodes = row.get("nodes") if isinstance(row.get("nodes"), list) else []
    contract_edges = row.get("edges") if isinstance(row.get("edges"), list) else []
    if not contract_nodes:
        return [], contract_edges
    return _builder_nodes_from_contract(contract_nodes, contract_edges)


def _builder_nodes_are_thin(nodes: list[dict[str, Any]]) -> bool:
    """True when canvas stubs lack config/metadata/instructions (marketplace thin contract)."""
    if not nodes:
        return True
    for node in nodes:
        config = node.get("config") if isinstance(node.get("config"), dict) else {}
        metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
        description = str(node.get("description") or node.get("instruction") or "").strip()
        task = str(
            metadata.get("task")
            or config.get("task")
            or config.get("instruction")
            or config.get("instructions")
            or ""
        ).strip()
        action = str(
            config.get("action")
            or config.get("tool_action")
            or config.get("selectedAction")
            or config.get("selected_action")
            or ""
        ).strip()
        agent_id = str(
            metadata.get("agent_id")
            or metadata.get("agentId")
            or config.get("agent_id")
            or config.get("agentId")
            or ""
        ).strip()
        if description or task or action or agent_id or len(config) > 0 or len(metadata) > 0:
            return False
    return True


def bind_agent_seeds_on_builder_nodes(
    client: Any,
    org_id: str,
    nodes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Resolve lingering ``agent_seed`` values against org agents (install / re-open)."""
    seeds: set[str] = set()
    for node in nodes:
        metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
        config = node.get("config") if isinstance(node.get("config"), dict) else {}
        agent_id = metadata.get("agent_id") or metadata.get("agentId") or config.get("agent_id")
        seed = metadata.get("agent_seed") or config.get("agent_seed")
        if seed and not agent_id:
            seeds.add(str(seed))
        next_seed = metadata.get("next_agent_seed")
        if next_seed and not (metadata.get("next_agent_id") or config.get("next_agent_id")):
            seeds.add(str(next_seed))
    if not seeds:
        return nodes

    by_seed: dict[str, str] = {}
    try:
        rows = (
            client.table("agents")
            .select("id, name, config")
            .eq("org_id", org_id)
            .limit(200)
            .execute()
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("builder agent seed lookup skipped: %s", exc)
        return nodes

    for row in rows.data or []:
        agent_id = str(row.get("id") or "")
        if not agent_id:
            continue
        config = row.get("config") if isinstance(row.get("config"), dict) else {}
        slug = str(
            config.get("marketplaceSlug")
            or config.get("slug")
            or config.get("marketplace_slug")
            or ""
        ).strip()
        name = str(row.get("name") or "").strip().lower()
        if slug:
            by_seed[f"agent:{slug}"] = agent_id
            by_seed[slug] = agent_id
        if name:
            by_seed[f"agent:{name.replace(' ', '-')}"] = agent_id
            by_seed[name] = agent_id
        # Marketplace demo agents: match common display names when slug config is missing.
        _name_seed_aliases: list[tuple[str, str]] = [
            ("lead enrichment", "lead-enrichment-coordinator"),
            ("msp prospecting", "msp-prospecting-coordinator"),
            ("prospecting coordinator", "msp-prospecting-coordinator"),
            ("seo marketing", "seo-marketing-analyst"),
            ("revenue ops", "revenue-ops-analyst"),
            ("ai visibility", "ai-visibility-analyst"),
            ("cash flow", "cash-flow-analyst"),
            ("recruiting talent", "recruiting-talent-analyst"),
            ("sales pipeline", "sales-pipeline-analyst"),
            ("lead scouting", "lead-scouting-analyst"),
            ("cs health", "cs-health-analyst"),
            ("customer success health", "cs-health-analyst"),
            ("executive analyst", "executive-analyst"),
            ("platform reliability", "platform-reliability-analyst"),
            ("support queue", "support-queue-analyst"),
        ]
        for needle, seed_slug in _name_seed_aliases:
            if needle in name:
                by_seed[f"agent:{seed_slug}"] = agent_id
                by_seed[seed_slug] = agent_id

    if not by_seed:
        return nodes

    hydrated: list[dict[str, Any]] = []
    for node in nodes:
        row = dict(node)
        metadata = safe_normalize_stored_dict(row, key='metadata')
        config = safe_normalize_stored_dict(row, key='config')
        seed = metadata.get("agent_seed") or config.get("agent_seed")
        if seed and not (metadata.get("agent_id") or config.get("agent_id")):
            seed_key = str(seed)
            slug = seed_key[6:] if seed_key.startswith("agent:") else seed_key
            resolved = by_seed.get(seed_key) or by_seed.get(slug)
            if resolved:
                metadata["agent_id"] = resolved
                config["agent_id"] = resolved
                config["agentId"] = resolved
                metadata.pop("agent_seed", None)
                config.pop("agent_seed", None)
        next_seed = metadata.get("next_agent_seed")
        if next_seed and not metadata.get("next_agent_id"):
            next_key = str(next_seed)
            next_slug = next_key[6:] if next_key.startswith("agent:") else next_key
            resolved_next = by_seed.get(next_key) or by_seed.get(next_slug)
            if resolved_next:
                metadata["next_agent_id"] = resolved_next
                metadata.pop("next_agent_seed", None)
        row["metadata"] = metadata
        row["config"] = config
        hydrated.append(row)
    return hydrated


def resolve_builder_graph(
    client: Any,
    *,
    org_id: str,
    workflow_id: str,
    environment_name: str,
    wf: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load builder canvas from graph tables, falling back to contract JSON.

    Marketplace installs often leave thin ``workflows.nodes`` stubs. When those
    stubs lack config/metadata, prefer the rich ``workflow_defs.definition``.
    """
    from app.workflows.repository import list_workflow_edges, list_workflow_nodes

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    try:
        nodes = list_workflow_nodes(client, org_id, str(workflow_id), environment_name)
        edges = list_workflow_edges(client, org_id, str(workflow_id), environment_name)
    except Exception as exc:  # noqa: BLE001
        logger.warning("builder graph tables unavailable for %s: %s", workflow_id, exc)
        nodes = []
        edges = []

    definition = wf.get("definition") if isinstance(wf.get("definition"), dict) else {}
    definition_steps = definition.get("steps") if isinstance(definition.get("steps"), list) else []

    if not nodes:
        contract_nodes, contract_edges = _contract_builder_graph(client, org_id, workflow_id)
        if contract_nodes and not _builder_nodes_are_thin(contract_nodes):
            nodes, edges = contract_nodes, contract_edges
        elif definition_steps:
            nodes, edges = definition_to_builder_nodes(definition)
        elif contract_nodes:
            nodes, edges = contract_nodes, contract_edges
    elif _builder_nodes_are_thin(nodes) and definition_steps:
        # Persisted graph rows can also be thin stubs — recover from definition.
        nodes, edges = definition_to_builder_nodes(definition)
    elif not edges:
        _, contract_edges = _contract_builder_graph(client, org_id, workflow_id)
        if contract_edges:
            edges = contract_edges

    nodes = bind_agent_seeds_on_builder_nodes(client, org_id, nodes)

    for node in nodes:
        node["workflow_id"] = str(workflow_id)
        node["environment"] = environment_name

    prepared_edges: list[dict[str, Any]] = []
    for edge in edges:
        from_id, to_id = edge_endpoints(edge) if isinstance(edge, dict) else ("", "")
        if not from_id or not to_id:
            continue
        try:
            prepared = dict(edge)
            prepared["from_node_id"] = from_id
            prepared["to_node_id"] = to_id
            prepared_edges.append(prepare_builder_edge(prepared, str(workflow_id), environment_name))
        except ValueError:
            continue
    return nodes, prepared_edges


def definition_to_builder_nodes(definition: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Hydrate a canvas from stored step definitions (marketplace / pack installs)."""
    steps = definition.get("steps") if isinstance(definition.get("steps"), list) else []
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    x = 120
    prev_id: str | None = None
    step_ids: list[str] = []
    for idx, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        step_id = str(step.get("id") or f"step-{idx + 1}")
        step_ids.append(step_id)
        step_type = str(step.get("type") or "noop")
        metadata = step.get("metadata") if isinstance(step.get("metadata"), dict) else {}
        config = step.get("config") if isinstance(step.get("config"), dict) else {}
        from app.workflows.definition_resolver import normalize_legacy_node_type

        mapped_type = normalize_legacy_node_type(step_type)
        node_metadata = dict(metadata)
        requires_connector = step.get("requires_connector")
        if mapped_type == "invoke_tool" or step_type == "invoke_tool":
            node_type = "connector"
            tool_config = dict(config)
            if tool_config.get("action") and not tool_config.get("tool_action"):
                tool_config["tool_action"] = tool_config["action"]
            if requires_connector:
                tool_config.setdefault("vendor", str(requires_connector))
                tool_config.setdefault("connector", str(requires_connector))
                tool_config.setdefault("requires_connector", str(requires_connector))
            action = str(tool_config.get("action") or tool_config.get("tool_action") or "")
            if action and "." in action and not tool_config.get("selectedAction"):
                vendor, selected = action.split(".", 1)
                tool_config.setdefault("vendor", vendor)
                tool_config.setdefault("selectedAction", selected)
                tool_config.setdefault("selected_action", selected)
        elif step_type in {"slack_post_message", "email_send", "webhook_post", "rag_retrieve"}:
            node_type = "tool"
            tool_config = dict(config)
        elif mapped_type == "approval":
            # GoalService/Meson emit human_approval — must not hydrate as task.
            node_type = "approval"
            tool_config = dict(config)
            node_metadata["has_approval_gate"] = True
        elif mapped_type in {"decision", "if", "switch", "council"}:
            node_type = mapped_type
            tool_config = dict(config)
        else:
            node_type = "agent" if step_type == "agent" else "task"
            tool_config = dict(config)

        task = str(node_metadata.get("task") or tool_config.get("task") or "").strip()
        instruction = str(
            tool_config.get("instruction")
            or tool_config.get("instructions")
            or step.get("instruction")
            or step.get("description")
            or ""
        ).strip()
        description = task or instruction
        if task:
            tool_config.setdefault("task", task)
            if node_type == "task":
                tool_config.setdefault("instruction", task)
                tool_config.setdefault("instructions", task)
        elif instruction and node_type in {"task", "connector", "tool"}:
            tool_config.setdefault("instruction", instruction)
            tool_config.setdefault("instructions", instruction)
        agent_id = node_metadata.get("agent_id") or node_metadata.get("agentId")
        if agent_id:
            tool_config.setdefault("agent_id", agent_id)
            tool_config.setdefault("agentId", agent_id)
        if node_metadata.get("agent_seed") and not agent_id:
            tool_config.setdefault("agent_seed", node_metadata.get("agent_seed"))

        pos = node_metadata.get("position") if isinstance(node_metadata.get("position"), dict) else {}
        px = int(pos.get("x") or x)
        py = int(pos.get("y") or (160 + (idx % 3) * 40))
        nodes.append(
            {
                "id": step_id,
                "node_type": node_type,
                "title": str(step.get("name") or step_id),
                "name": str(step.get("name") or step_id),
                "description": description or None,
                "instruction": description or None,
                "config": tool_config,
                "metadata": node_metadata,
                "position": {"x": px, "y": py},
                "position_x": px,
                "position_y": py,
            }
        )
        x += 260

    # Prefer declared edges (Meson/builder) over sequential fallback.
    id_set = set(step_ids)
    declared = definition.get("edges") if isinstance(definition.get("edges"), list) else []
    graph = definition.get("graph") if isinstance(definition.get("graph"), dict) else {}
    if not declared and isinstance(graph.get("edges"), list):
        declared = graph.get("edges") or []
    for raw in declared:
        if not isinstance(raw, dict):
            continue
        src, dst = edge_endpoints(raw)
        if src in id_set and dst in id_set:
            edges.append({"from_node_id": src, "to_node_id": dst})
    if not edges:
        for i in range(len(step_ids) - 1):
            edges.append({"from_node_id": step_ids[i], "to_node_id": step_ids[i + 1]})
    return nodes, edges


def graph_to_definition(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, Any]:
    nodes_by_id = {str(n["id"]): n for n in nodes}
    order = _topological_node_order(list(nodes_by_id.keys()), edges)
    steps: list[dict[str, Any]] = []
    for node_id in order:
        step = _node_to_step(nodes_by_id[node_id], nodes_by_id, edges)
        if step:
            steps.append(step)
    return {"schema_version": SCHEMA_VERSION, "steps": steps}


def delete_workflow_graph(
    client: Any,
    org_id: str,
    workflow_id: str,
    environment_name: str,
) -> None:
    try:
        client.table("workflow_edges").delete().eq("org_id", org_id).eq("workflow_id", workflow_id).eq(
            "environment", environment_name
        ).execute()
    except Exception as exc:  # noqa: BLE001
        logger.warning("workflow_edges delete skipped for %s: %s", workflow_id, exc)
    try:
        client.table("workflow_nodes").delete().eq("org_id", org_id).eq("workflow_id", workflow_id).eq(
            "environment", environment_name
        ).execute()
    except Exception as exc:  # noqa: BLE001
        logger.warning("workflow_nodes delete skipped for %s: %s", workflow_id, exc)


def _preflight_builder_definition(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    declared_parameters: set[str] | None = None,
) -> dict[str, Any]:
    """Compile + binding-validate from the client payload before wiping the DB graph.

    ``declared_parameters`` are run/install inputs the caller vouches for (a
    Play's published runtime inputs at install). Callers that pass none get the
    default: no ``$`` input is declared, so any ``$NAME`` binding is refused.
    """
    from app.workflows.schema import WorkflowValidationError

    fake_nodes: list[dict[str, Any]] = []
    id_map: dict[str, str] = {}
    for raw in nodes:
        if not isinstance(raw, dict):
            continue
        client_id = str(raw.get("id") or "").strip()
        if not client_id:
            continue
        canvas_type = str(raw.get("type") or raw.get("node_type") or "task")
        node_type, type_metadata = persist_node_type(canvas_type)
        metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
        if type_metadata:
            metadata = {**metadata, **type_metadata}
        position = _node_position(raw)
        fake_nodes.append(
            {
                "id": client_id,
                "node_type": node_type,
                "title": str(raw.get("name") or raw.get("title") or "Node"),
                "name": raw.get("name"),
                "description": raw.get("description"),
                "config": raw.get("config") if isinstance(raw.get("config"), dict) else {},
                "metadata": metadata,
                "position": position,
                "position_x": position["x"],
                "position_y": position["y"],
            }
        )
        id_map[client_id] = client_id

    fake_edges: list[dict[str, Any]] = []
    dropped = 0
    for raw in edges:
        if not isinstance(raw, dict):
            dropped += 1
            continue
        src, dst = edge_endpoints(raw)
        if src not in id_map or dst not in id_map:
            dropped += 1
            continue
        fake_edges.append(
            {
                "from_node_id": src,
                "to_node_id": dst,
                "edge_type": raw.get("edge_type") or raw.get("edgeType") or "sequence",
            }
        )
    if edges and not fake_edges:
        raise WorkflowValidationError(
            "Builder save included edges but none could be resolved before persist.",
            errors=["builder.edges_not_persisted"],
        )
    if dropped:
        raise WorkflowValidationError(
            f"Builder save would drop {dropped} of {len(edges)} edges.",
            errors=["builder.edges_partially_dropped"],
        )
    definition = validate_definition(graph_to_definition(fake_nodes, fake_edges))
    definition["graph"] = {
        "nodes": fake_nodes,
        "edges": [
            {"from_node_id": e["from_node_id"], "to_node_id": e["to_node_id"]}
            for e in fake_edges
        ],
    }
    assert_bindings_valid(definition, declared_parameters=declared_parameters)
    return definition


def _links(raw: dict[str, Any]) -> dict[str, str | None]:
    """The records a node points to, by its own columns."""
    config = raw.get("config") if isinstance(raw.get("config"), dict) else {}
    found = {
        "operator_id": raw.get("operator_id") or config.get("agent_id") or config.get("agentId"),
        "connector_id": raw.get("connector_id") or config.get("connector_id"),
        "source_id": raw.get("source_id"),
    }
    return {column: str(value).lower() if value and _is_uuid(str(value)) else None for column, value in found.items()}


def _links_that_exist(client: Any, org_id: str, nodes: list[dict[str, Any]]) -> dict[str, set[str]]:
    """Which of those this workspace has. The database refuses a node that points to anything else, such as an agent deleted
    since, and by then the saved canvas would be gone. The step's own config still names it, and running it says what's missing."""
    links = [_links(raw) for raw in nodes]
    known: dict[str, set[str]] = {}
    for column, table in (("operator_id", "operators"), ("connector_id", "connectors"), ("source_id", "rag_sources")):
        ids = sorted({link[column] for link in links if link[column]})
        rows = client.table(table).select("id").eq("org_id", org_id).in_("id", ids).execute().data if ids else []
        known[column] = {str(row["id"]).lower() for row in rows or []}
    return known


def sync_builder_graph(
    client: Any,
    *,
    org_id: str,
    workflow_id: str,
    environment_name: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    created_by: str | None,
    declared_parameters: set[str] | None = None,
    published: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Replace workflow graph, compile definition, publish active version. ``published`` is given that version's id and number.

    ``declared_parameters`` is only for server-side materialization that knows
    the workflow's published per-run inputs (Marketplace Play install). Canvas
    and assistant saves pass none, so their binding rules are unchanged.
    """
    declared = {str(p).strip() for p in declared_parameters or () if str(p).strip()} or None
    # Phase 1 durability: validate compile + bindings BEFORE wiping prior graph.
    _preflight_builder_definition(nodes, edges, declared_parameters=declared)
    known = _links_that_exist(client, org_id, nodes)
    delete_workflow_graph(client, org_id, workflow_id, environment_name)

    # Each node's stored id is fixed before any is written, so the step references inside
    # node configs (from_step, select_members) can be renamed with it.
    node_ids: dict[str, str] = {}
    for raw in nodes:
        client_id = str(raw.get("id") or "")
        if client_id and client_id not in node_ids:
            node_ids[client_id] = client_id if _is_uuid(client_id) else str(uuid.uuid4())

    id_map: dict[str, str] = {}
    stored_nodes: list[dict[str, Any]] = []
    for raw in nodes:
        client_id = str(raw.get("id") or "")
        if not client_id:
            continue
        position = _node_position(raw)
        canvas_type = str(raw.get("type") or raw.get("node_type") or "task")
        node_type, type_metadata = persist_node_type(canvas_type)
        config = raw.get("config") if isinstance(raw.get("config"), dict) else {}
        metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
        if type_metadata:
            metadata = {**metadata, **type_metadata}
        if not metadata:
            for key in ("decisionConfig", "councilConfig", "outputPaths"):
                if key in raw:
                    metadata[key] = raw[key]
        if canvas_type == "approval":
            metadata = {**metadata, "has_approval_gate": True}
        config, metadata = _remap_step_references(config, metadata, node_ids)
        payload = {
            "node_type": node_type,
            "title": str(raw.get("name") or raw.get("title") or "Node"),
            "name": raw.get("name"),
            "description": raw.get("description"),
            "instruction": raw.get("description"),
            "config": config,
            "metadata": metadata,
            "position": position,
            "position_x": position["x"],
            "position_y": position["y"],
            **{column: value if value in known[column] else None for column, value in _links(raw).items()},
        }
        payload["id"] = node_ids[client_id]
        created = create_workflow_node(
            client,
            org_id=org_id,
            workflow_id=workflow_id,
            environment_name=environment_name,
            payload=payload,
            created_by=created_by,
        )
        id_map[client_id] = str(created["id"])
        stored_nodes.append(created)

    stored_edges: list[dict[str, Any]] = []
    dropped_edges = 0
    for raw in edges:
        if not isinstance(raw, dict):
            dropped_edges += 1
            continue
        client_from, client_to = edge_endpoints(raw)
        from_id = id_map.get(client_from)
        to_id = id_map.get(client_to)
        if not from_id or not to_id:
            dropped_edges += 1
            logger.warning(
                "builder_edge_dropped workflow_id=%s from=%r to=%r keys=%s",
                workflow_id,
                client_from,
                client_to,
                sorted(raw.keys()),
            )
            continue
        edge = create_workflow_edge(
            client,
            org_id=org_id,
            workflow_id=workflow_id,
            environment_name=environment_name,
            payload={
                "from_node_id": from_id,
                "to_node_id": to_id,
                "edge_type": raw.get("edge_type")
                or raw.get("edgeType")
                or ("branch" if edge_branches(raw) else None),
                "condition": raw.get("condition")
                or ({"branches": edge_branches(raw)} if edge_branches(raw) else None),
            },
            created_by=created_by,
        )
        stored_edges.append(edge)

    if edges and not stored_edges:
        from app.workflows.schema import WorkflowValidationError

        raise WorkflowValidationError(
            "Builder save included edges but none could be persisted "
            "(unrecognized edge keys or unknown node ids). "
            "Refusing to wipe the graph into a silently disconnected state.",
            errors=["builder.edges_not_persisted"],
        )
    if dropped_edges:
        from app.workflows.schema import WorkflowValidationError

        raise WorkflowValidationError(
            f"Builder save dropped {dropped_edges} of {len(edges)} edges "
            "(unrecognized keys or unknown node ids).",
            errors=["builder.edges_partially_dropped"],
        )

    definition = validate_definition(graph_to_definition(stored_nodes, stored_edges))
    definition["graph"] = {
        "nodes": stored_nodes,
        "edges": [
            {
                "from_node_id": str(edge["from_node_id"]),
                "to_node_id": str(edge["to_node_id"]),
                **(
                    {"edge_type": edge.get("edge_type"), "condition": edge["condition"]}
                    if isinstance(edge.get("condition"), dict) and edge.get("condition")
                    else {}
                ),
            }
            for edge in stored_edges
        ],
    }
    assert_bindings_valid(definition, declared_parameters=declared)
    client.table("workflow_defs").update(
        {
            "definition": definition,
            "schema_version": definition.get("schema_version") or SCHEMA_VERSION,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    ).eq("id", workflow_id).eq("org_id", org_id).execute()

    version_number = get_next_workflow_version_number(client, org_id, workflow_id, environment_name)
    version_row = create_workflow_version(
        client,
        org_id=org_id,
        workflow_id=workflow_id,
        environment_name=environment_name,
        version=version_number,
        definition=definition,
        schema_version=definition.get("schema_version") or SCHEMA_VERSION,
        created_by=created_by,
    )
    set_active_workflow_version(
        client,
        org_id=org_id,
        workflow_id=workflow_id,
        environment_name=environment_name,
        version_id=str(version_row["id"]),
        updated_by=created_by,
    )
    if published is not None:
        published.update(version_id=str(version_row["id"]), version=version_number)
    wf_meta = (
        client.table("workflow_defs")
        .select("name, description, status, config, version, created_by")
        .eq("id", workflow_id)
        .eq("org_id", org_id)
        .limit(1)
        .execute()
    )
    meta = dict(wf_meta.data[0]) if wf_meta.data else {}
    sync_legacy_workflow_to_contract(
        client,
        workflow_id=workflow_id,
        org_id=org_id,
        name=str(meta.get("name") or "Workflow"),
        description=meta.get("description"),
        status=meta.get("status"),
        definition=definition,
        config=meta.get("config") if isinstance(meta.get("config"), dict) else {},
        environment_name=environment_name,
        created_by=str(meta["created_by"]) if meta.get("created_by") else created_by,
        version=str(meta.get("version")) if meta.get("version") else None,
        nodes=contract_nodes_from_builder(stored_nodes),
        edges=contract_edges_from_builder(stored_edges),
    )
    return stored_nodes, stored_edges, definition
