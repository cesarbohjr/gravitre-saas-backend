"""Lineage rule for a prepared Objective whose frozen plan has exactly one governed write.

A write from a prepared Objective (``_core_objective_binding`` in the run's sealed
definition) normally needs an observed planner handoff for its step: Nexus reviews a
2-5 option shortlist of the plan's governed writes and registers the handoff. A plan
with only **one** governed write has no shortlist, so Nexus review does not apply and
no handoff can ever exist (founder decision, issue #638 comments 7662938778 and
7663005512: "N/A (one governed write in the catalog)", never a Nexus pass).

This module decides that narrow case from server-side state only. The confirmed
exception covers the **frozen SLA Objective only** (7663005512: "do not make N/A a
generic fallback"), so write counts are necessary, never sufficient. It is **not** a
fallback for an absent or failing reviewer, and no other Objective or Play, one-option
or not, is exempt. A multi-option plan with no handoff still refuses, whatever the
reviewer's state. Every condition below must hold:

* the sealed binding names this org, a scope, and exactly this write action;
* the frozen SLA identity: the sealed scope's Play is the catalog ``sla-rescue`` Play,
  the run's sealed tool steps are exactly that frozen catalog Play's (step ids and
  actions), and the catalog holds no other governed write for that vendor;
* the run is an Objective run, approved, requiring at least one approval, and holds
  an approval from someone other than its requester; its sealed revision is current;
* the frozen plan revision (``goal_plans``) belongs to the sealed Objective and
  environment and offers exactly one distinct ready ``(playKey, governed write)``
  option, which is this Play and this action (the reviewer's shortlist counting);
* the run's sealed graph has exactly one governed write step, and it is this step.

When it holds, :func:`record_single_write_exemption` writes the decision to
``audit_events`` for the run before anything is dispatched. If that record cannot
be written the caller refuses, so a waived lineage check is never silent.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from functools import lru_cache
from typing import Any

REASON = "single_eligible_governed_write"
AUDIT_ACTION = "objective.nexus_review.not_applicable"
FROZEN_PLAY_KEY = "sla-rescue"
FROZEN_PLAY_ASSET = "msp3-play-sla-rescue"
BASIS = "frozen_sla_objective"


def _rows(response: Any) -> list[dict[str, Any]]:
    data = getattr(response, "data", None)
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def _governed(action: Any) -> bool:
    from app.services.catalog_write_authority import (
        invoke_action_requires_write_approval,
    )

    return isinstance(action, str) and bool(action) and invoke_action_requires_write_approval(action)


def plan_write_options(plan: dict[str, Any]) -> set[tuple[str, str]]:
    """Distinct ready ``(playKey, governed write action)`` options in one frozen plan revision."""
    options: set[tuple[str, str]] = set()
    for step in plan.get("proposed_steps") or []:
        if not isinstance(step, dict) or step.get("status") != "ready" or not step.get("playKey"):
            continue
        actions = step.get("capabilityActions") if isinstance(step.get("capabilityActions"), dict) else {}
        options.update((str(step["playKey"]), a) for a in actions.values() if _governed(a))
    return options


def _graph_writes(definition: dict[str, Any]) -> list[tuple[str, str]]:
    from app.services.canvas_write_gate import (
        _invoke_action_from_step,
        _iter_definition_steps,
    )

    seen: dict[str, str] = {}
    for step in _iter_definition_steps(definition):
        action = _invoke_action_from_step(step)
        if _governed(action):
            seen.setdefault(str(step.get("id") or ""), str(action))
    return list(seen.items())


def _tool_steps(definition: Any) -> list[str]:
    """The action of every tool step (``invoke_tool``) in a definition, sorted. Graph
    nodes are ``connector`` nodes this does not recognise; the identity checks the
    executed graph through the runtime's own ``_node_to_step`` instead.

    Actions only: storage renames step ids (canvas rows get UUIDs) and preparation
    replaces bindings with the sealed arguments, so neither is stable between the
    catalog and a prepared run.
    """
    from app.services.canvas_write_gate import (
        _invoke_action_from_step,
        _iter_definition_steps,
    )

    found = []
    for step in _iter_definition_steps(definition):
        action = _invoke_action_from_step(step)
        if isinstance(action, str) and action:
            found.append(action)
    return sorted(found)


def _top_level_tool_steps(definition: Any) -> list[str]:
    """The same for the executable steps only (no graph copies)."""
    steps = definition.get("steps") if isinstance(definition, dict) else None
    return _tool_steps({"steps": steps if isinstance(steps, list) else []})


@lru_cache(maxsize=1)
def _frozen_catalog_bindings() -> tuple[tuple[str, tuple[tuple[str, Any], ...]], ...]:
    """(action, catalog param_sources) of the frozen catalog SLA Play's tool steps."""
    from app.marketplace.seed_catalog import catalog_assets_by_slug

    asset = catalog_assets_by_slug().get(FROZEN_PLAY_ASSET)
    steps = (getattr(asset, "config", None) or {}).get("workflow_steps") if asset is not None else None
    found = []
    for step in steps if isinstance(steps, list) else []:
        config = step.get("config") if isinstance(step, dict) and isinstance(step.get("config"), dict) else {}
        if isinstance(step, dict) and step.get("type") == "invoke_tool" and config.get("action"):
            sources = config.get("param_sources") if isinstance(config.get("param_sources"), dict) else {}
            found.append((str(config["action"]), tuple(sorted(sources.items()))))
    return tuple(sorted(found))


def frozen_sla_tool_steps() -> tuple[str, ...]:
    """The actions of the frozen catalog SLA Play's tool steps, sorted."""
    return tuple(action for action, _sources in _frozen_catalog_bindings())


def _sealed_params_match_catalog(steps: Any, arguments: Any) -> bool:
    """Each sealed tool step carries exactly its catalog parameters.

    A catalog literal (``include: stats``) is unchanged; a ``$NAME`` input is
    present and has one value across every step that binds it (the same ticket);
    and the write's sealed parameters are the approved arguments.
    """
    catalog = dict(_frozen_catalog_bindings())
    if len(catalog) != len(_frozen_catalog_bindings()):
        return False  # catalog actions must identify their steps
    from app.services.canvas_write_gate import _invoke_action_from_step

    inputs: dict[str, Any] = {}
    for step in steps if isinstance(steps, list) else []:
        action = _invoke_action_from_step(step)
        if not (isinstance(action, str) and action):
            continue
        config = step.get("config") if isinstance(step.get("config"), dict) else {}
        params = config.get("params") if isinstance(config.get("params"), dict) else None
        expected = dict(catalog[action]) if action in catalog else {}
        if params is None or set(params) - {"connector_id"} != set(expected):
            return False
        for key, source in expected.items():
            value = params.get(key)
            if isinstance(source, str) and source.startswith("$"):
                if value in (None, "") or inputs.setdefault(source, value) != value:
                    return False
            elif value != source:
                return False
        if _governed(action) and params != arguments:
            return False
    return bool(inputs)


@lru_cache(maxsize=16)
def catalog_governed_writes(vendor: str) -> frozenset[str]:
    """Every governed write the action catalog offers for one vendor."""
    from app.connectors.action_catalog.registry import all_catalog_action_specs

    keys = {str(getattr(spec, "id", "") or "") for spec in all_catalog_action_specs()}
    return frozenset(k for k in keys if k and k.split(".", 1)[0] == vendor and _governed(k))


def _executed_steps(definition: Any) -> list[dict[str, Any]] | None:
    """The steps the runtime actually executes, through its own functions.

    The runtime runs ``graph.nodes``, else a top-level ``nodes`` copy
    (``_graph_from_run``), turning each node into a step with ``_node_to_step``;
    otherwise it runs ``steps``.
    None when the graph cannot be read (the identity then refuses).
    """
    if not isinstance(definition, dict):
        return None
    graph = definition.get("graph") if isinstance(definition.get("graph"), dict) else {}
    # Same source order as _graph_from_run: graph.nodes, else top-level nodes, else steps.
    if not (graph.get("nodes") or definition.get("nodes")):
        steps = definition.get("steps")
        return [s for s in steps if isinstance(s, dict)] if isinstance(steps, list) else []
    try:
        from app.workflows.execution_engine_runtime import (
            _graph_from_run,
            _node_to_step,
        )

        runtime_graph, _batches = _graph_from_run({"definition_snapshot": definition})
        edges = [{"from_node_id": a, "to_node_id": b} for a, b in runtime_graph.edges]
        out = []
        for node_id in runtime_graph.node_ids:
            step = _node_to_step(runtime_graph.nodes_by_id[node_id], runtime_graph.nodes_by_id, edges)
            if isinstance(step, dict):
                out.append(step)
        return out
    except Exception:  # noqa: BLE001 - an unreadable executed graph is never the frozen plan
        return None


def _tool_params_by_action(steps: list[dict[str, Any]]) -> dict[str, Any] | None:
    """action -> sealed params for tool steps; None if an action repeats with different params."""
    from app.services.canvas_write_gate import _invoke_action_from_step

    found: dict[str, Any] = {}
    for step in steps:
        action = _invoke_action_from_step(step)
        if not (isinstance(action, str) and action):
            continue
        config = step.get("config") if isinstance(step.get("config"), dict) else {}
        params = config.get("params")
        if action in found and found[action] != params:
            return None
        found[action] = params
    return found


def frozen_sla_identity(definition: Any, play_key: str, action: str) -> bool:
    """The run is the frozen SLA Objective's Play, its sealed tool steps unedited, one write in the catalog."""
    frozen = list(frozen_sla_tool_steps())
    if play_key != FROZEN_PLAY_KEY or not frozen or _top_level_tool_steps(definition) != frozen:
        return False
    # Step ids are renamed by storage, so names alone are not the proof: the
    # approved, digest-sealed parameters must be the catalog Play's own, on the
    # sealed steps and on the copy the runtime executes (graph nodes when present).
    marker = definition.get("_core_objective_binding") if isinstance(definition, dict) else None
    arguments = marker.get("arguments") if isinstance(marker, dict) else None
    steps = definition.get("steps") if isinstance(definition.get("steps"), list) else []
    executed = _executed_steps(definition)
    if not isinstance(arguments, dict) or executed is None:
        return False
    if _tool_steps({"steps": executed}) != frozen:
        return False
    if not (_sealed_params_match_catalog(steps, arguments) and _sealed_params_match_catalog(executed, arguments)):
        return False
    sealed, run = _tool_params_by_action(steps), _tool_params_by_action(executed)
    if sealed is None or run is None or sealed != run:
        return False
    return catalog_governed_writes(action.split(".", 1)[0]) == frozenset({action})


def single_write_exemption(client: Any, org_id: str, run_row: dict[str, Any] | None, *,
                           run_id: str, step_key: str, action: str) -> dict[str, Any] | None:
    """The evidence that this write is the plan's only governed write, or None (keep refusing)."""
    from app.services.objective_review_eligibility import (
        is_objective_run,
        objective_revision_current,
    )

    if not isinstance(run_row, dict) or not run_id or not step_key or not _governed(action):
        return None
    definition = run_row.get("definition_snapshot")
    marker = definition.get("_core_objective_binding") if isinstance(definition, dict) else None
    scope = marker.get("scope") if isinstance(marker, dict) else None
    if (not isinstance(scope, dict) or marker.get("version") != 1 or marker.get("action") != action
            or str(scope.get("org_id") or "") != str(org_id)):
        return None
    objective_id, revision_id = str(scope.get("objective_id") or ""), str(scope.get("revision_id") or "")
    environment_id, play_key = str(scope.get("environment_id") or ""), str(scope.get("play_key") or "")
    if not (objective_id and revision_id and environment_id and play_key):
        return None
    # The confirmed exception is the frozen SLA Objective, nothing broader.
    if not frozen_sla_identity(definition, play_key, action):
        return None

    # Separate human approval: approved, at least one required, from someone other than the requester.
    if (not is_objective_run(run_row) or str(run_row.get("approval_status") or "").lower() != "approved"
            or int(run_row.get("required_approvals") or 0) < 1):
        return None
    runs = _rows(client.table("workflow_runs").select("id,org_id,triggered_by")
                 .eq("id", run_id).eq("org_id", org_id).limit(2).execute())
    if len(runs) != 1:
        return None
    requester = str(runs[0].get("triggered_by") or "")
    approvals = _rows(client.table("run_approvals").select("approver_id,status").eq("run_id", run_id).execute())
    reviewers = sorted({str(a.get("approver_id")) for a in approvals
                        if a.get("status") == "approved" and a.get("approver_id")
                        and str(a.get("approver_id")) != requester})
    if not requester or not reviewers:
        return None
    if not objective_revision_current(client, org_id, run_row):
        return None

    # The frozen plan: this Objective and environment, exactly one governed write option, and it is this one.
    plans = _rows(client.table("goal_plans").select("id,org_id,goal_id,proposed_steps,estimated_impact")
                  .eq("id", revision_id).eq("org_id", org_id).limit(2).execute())
    if len(plans) != 1 or str(plans[0].get("goal_id") or "") != objective_id:
        return None
    plan = plans[0]
    impact = plan.get("estimated_impact") if isinstance(plan.get("estimated_impact"), dict) else {}
    if str(impact.get("environmentId") or "") != environment_id:
        return None
    if plan_write_options(plan) != {(play_key, action)}:
        return None

    # The sealed graph: exactly one governed write step, and it is the step being dispatched.
    if _graph_writes(definition) != [(step_key, action)]:
        return None

    digest = hashlib.sha256(json.dumps(
        ["plan-steps/v1", revision_id, plan.get("proposed_steps")], sort_keys=True, default=str,
    ).encode()).hexdigest()
    return {"reason": REASON, "objective_id": objective_id, "revision_id": revision_id,
            "environment_id": environment_id, "play_key": play_key, "action": action,
            "step_key": step_key, "run_id": run_id, "approvers": reviewers, "plan_steps_digest": digest,
            "nexus_review": "not_applicable", "basis": BASIS, "catalog_options": [action]}


def waiver_record_id(org_id: str, exemption: dict[str, Any]) -> str:
    """Deterministic audit row id for one waiver decision (stable across worker restarts)."""
    key = json.dumps(["objective-single-write-waiver/v1", str(org_id), exemption.get("run_id"),
                      exemption.get("step_key"), exemption.get("action"), exemption.get("plan_steps_digest")],
                     separators=(",", ":"))
    return str(uuid.uuid5(uuid.NAMESPACE_URL, key))


def record_single_write_exemption(client: Any, org_id: str, actor_id: str | None,
                                  exemption: dict[str, Any]) -> bool:
    """Record the decision on the run before dispatch. False if it could not be written (caller refuses)."""
    actor = str(actor_id or "") or (exemption.get("approvers") or [""])[0]
    if not actor:
        return False
    try:
        # One decision per run/step/action/plan: a resumed worker re-entering the write path (kill/restart)
        # re-derives the same exemption and must not record a second waiver. Different evidence -> new id.
        client.table("audit_events").upsert({
            "id": waiver_record_id(org_id, exemption),
            "org_id": org_id, "action": AUDIT_ACTION, "resource_type": "workflow_run",
            "resource_id": exemption["run_id"], "actor_id": actor, "metadata": exemption,
        }, on_conflict="id", ignore_duplicates=True).execute()
    except Exception:  # noqa: BLE001 - an unrecorded waiver must not dispatch
        return False
    return True
