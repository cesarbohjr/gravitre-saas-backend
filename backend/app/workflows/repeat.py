"""A loop step: the steps after it are done once for each item of a list the run was started with.

The list is known when the run starts, so the steps are written out then, one set per item, before anyone is asked to approve. What is
approved and kept with the run is exactly what runs: each item's step has its own ID, its own request to the app and its own
receipt. The run stops at the first item that fails. An approval is good for one try of each change it showed, so the rest need a new
run, started with only what is left.

Nothing is repeated in name only. A list that is missing, isn't a list or is longer than the loop allows stops the run from starting.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from app.services.gate_write_seal import ROUTING_KEYS
from app.workflows.builder_sync import restore_node_type
from app.workflows.schema import WorkflowValidationError, validate_definition

DEFAULT_ITEMS = 10
WRITTEN_OUT = "repeated"  # On a loop step whose steps are written out: how many items there were.


def _refuse(message: str, code: str) -> WorkflowValidationError:
    return WorkflowValidationError(message, errors=[code])


def _object(value: Any, key: str) -> dict[str, Any]:
    held = value.get(key) if isinstance(value, dict) else None
    return held if isinstance(held, dict) else {}


def _ends(edge: dict[str, Any]) -> tuple[str, str]:
    return tuple(str(edge.get(f"{end}_node_id") or edge.get(end) or "") for end in ("from", "to"))  # type: ignore[return-value]


def loops_in(definition: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The loop steps that aren't written out yet."""
    nodes = _object(definition, "graph").get("nodes")
    return [n for n in nodes if isinstance(n, dict) and restore_node_type(n) == "loop" and WRITTEN_OUT not in _object(n, "config")] if isinstance(nodes, list) else []


def _items(loop: dict[str, Any], parameters: dict[str, Any], name: str) -> tuple[list[str], list[Any]]:
    from app.services.step_values import event_path

    config = {**_object(loop, "metadata"), **_object(loop, "config")}
    wanted = str(config.get("collection") or "").strip()
    path = [part.strip() for part in wanted.split(".")]
    if not wanted or event_path({"from_event": path}) is None:
        raise _refuse(f"“{name}” doesn't say which list to go through. Choose the list in the builder and publish again.", "loop_list_not_chosen")
    found: Any = parameters
    for part in path:
        found = found.get(part) if isinstance(found, dict) else None
    if not isinstance(found, list):
        raise _refuse(f"“{name}” goes through a list called “{wanted}”, and this run wasn't started with one.", "loop_list_missing")
    try:
        most = int(config.get("max_iterations") or DEFAULT_ITEMS)
    except (TypeError, ValueError):
        most = DEFAULT_ITEMS
    if len(found) > most:
        raise _refuse(f"“{name}” may go through {most} items at most, and “{wanted}” has {len(found)}. Nothing was started.", "loop_list_too_long")
    return path, found


def _for_item(step: dict[str, Any], ids: dict[str, str], path: list[str], number: int, total: int) -> dict[str, Any]:
    config = dict(_object(step, "config"))
    for key in ("param_sources", "paramSources"):
        if not isinstance(config.get(key), dict):
            continue
        sources = {}
        for param, spec in config[key].items():
            if isinstance(spec, dict) and "from_item" in spec:
                # Read from the run's own list each time, never pasted in: text in an item can't become part of the step.
                spec = {"from_event": [*path, str(number), *spec["from_item"]]}
            elif isinstance(spec, dict):
                spec = {k: ids.get(str(v), v) if k in ("from_step", "fromStep") else v for k, v in spec.items()}
            sources[param] = spec
        config[key] = sources
    return {**step, "id": ids[str(step["id"])], "name": f"{step.get('name') or step.get('title') or 'Step'} ({number + 1} of {total})", "config": config}


def _sources(step: dict[str, Any]) -> list[dict[str, Any]]:
    config = _object(step, "config")
    return [spec for key in ("param_sources", "paramSources") for spec in _object(config, key).values() if isinstance(spec, dict)]


def _producers(step: dict[str, Any]) -> set[str]:
    return {str(spec.get("from_step") or spec.get("fromStep")) for spec in _sources(step) if spec.get("from_step") or spec.get("fromStep")}


def _nothing_left(steps: list[Any]) -> None:
    for step in steps:
        if isinstance(step, dict) and any("from_item" in spec for spec in _sources(step)):
            raise _refuse(f"“{step.get('name') or 'A step'}” uses a value from an item, and no loop leads to it.", "loop_item_without_loop")


def write_out_repeats(definition: dict[str, Any], parameters: dict[str, Any] | None) -> dict[str, Any]:
    """The same definition with each loop's steps written out for this run's list. Without a loop it is returned as it is."""
    loops = loops_in(definition)
    if not loops:
        _nothing_left(definition.get("steps") or [])
        return definition
    nodes: list[dict[str, Any]] = [n for n in definition["graph"]["nodes"] if isinstance(n, dict)]
    edges: list[dict[str, Any]] = [e for e in definition["graph"].get("edges") or [] if isinstance(e, dict)]
    steps: list[dict[str, Any]] = [s for s in definition.get("steps") or [] if isinstance(s, dict)]
    by_id = {str(n["id"]): n for n in nodes}
    after: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        start, end = _ends(edge)
        after[start].append(end)

    for loop in loops:
        loop_id, name = str(loop["id"]), str(loop.get("name") or loop.get("title") or "Loop")
        path, items = _items(loop, parameters or {}, name)
        body: set[str] = set()
        waiting = list(after[loop_id])
        while waiting:
            node_id = waiting.pop()
            if node_id in body or node_id not in by_id or restore_node_type(by_id[node_id]) == "merge":
                continue
            body.add(node_id)
            waiting += after[node_id]
        if not body:
            raise _refuse(f"“{name}” has no steps to repeat. Connect a step after it.", "loop_has_no_steps")
        uses: set[str] = set()
        for node_id in body:
            label = str(by_id[node_id].get("name") or by_id[node_id].get("title") or "A step")
            if restore_node_type(by_id[node_id]) not in {"connector", "tool"}:
                raise _refuse(f"“{label}” can't be repeated. Only steps in a connected app can. Put an approval or a condition before “{name}”, "
                              "or add a Merge step to say where the repeating ends.", "loop_step_not_repeatable")
            config = _object(by_id[node_id], "config")
            if any("from_item" in spec and (key in {*ROUTING_KEYS, "connectorId"} or not isinstance(spec["from_item"], list) or not all(isinstance(p, str) and p.strip() for p in spec["from_item"]))
                   for held in ("param_sources", "paramSources") for key, spec in _object(config, held).items() if isinstance(spec, dict)):
                raise _refuse(f"“{label}” doesn't say which part of the item to use.", "loop_item_value_invalid")
            if any(isinstance(value, dict) and "from_item" in value for value in _object(config, "params").values()):
                raise _refuse(f"“{label}” has a value from the item in the wrong place, so it would be sent as it is written.", "loop_item_value_invalid")
            if any("from_item" in s for s in _sources(by_id[node_id])):
                uses.add(node_id)
        while more := {n for n in body - uses if _producers(by_id[n]) & uses}:
            uses |= more
        if same := sorted(str(by_id[n].get("name") or by_id[n].get("title") or "A step") for n in body - uses):
            raise _refuse(f"“{same[0]}” uses nothing from the item, so it would do the same thing each time. Give it a value from the item, "
                          f"or put it outside “{name}”.", "loop_step_ignores_item")
        for edge in edges:
            start, end = _ends(edge)
            if end in body and start not in body and start != loop_id:
                raise _refuse(f"A step that isn't part of “{name}” leads into the steps it repeats.", "loop_entered_from_outside")
        for node in nodes:
            if str(node["id"]) not in body and _producers(node) & body:
                raise _refuse(f"“{node.get('name') or node.get('title') or 'A step'}” comes after “{name}” and asks for one repeated step's result, but there is one for each item.", "loop_result_ambiguous")

        # Each begins with its item's number, as steps that could run in any order run by ID.
        ids = [{node_id: f"{number:08x}{str(uuid.uuid5(uuid.NAMESPACE_OID, f'{loop_id}:{node_id}:{number}'))[8:]}" for node_id in body} for number in range(len(items))]

        def written(held: list[dict[str, Any]], body: set[str] = body, ids: list[dict[str, str]] = ids, path: list[str] = path,  # noqa: B006
                    loop_id: str = loop_id, total: int = len(items)) -> list[dict[str, Any]]:
            kept = [({**s, "config": {**_object(s, "config"), WRITTEN_OUT: total}} if str(s.get("id")) == loop_id else s) for s in held if str(s.get("id")) not in body]
            one = [s for s in held if str(s.get("id")) in body]
            at = next((n for n, s in enumerate(kept) if str(s.get("id")) == loop_id), len(kept) - 1) + 1
            return kept[:at] + [_for_item(s, names, path, number, total) for number, names in enumerate(ids) for s in one] + kept[at:]

        kept_edges, joined = [], set()
        for edge in edges:
            start, end = _ends(edge)
            if start not in body and end not in body:
                kept_edges.append(edge)
                continue
            if end not in body and end not in joined:
                joined.add(end)
                if not items:  # Nothing to do: what comes after still does.
                    kept_edges.append({"from_node_id": loop_id, "to_node_id": end})
            plain = {k: v for k, v in edge.items() if k not in {"id", "from", "to", "from_node_id", "to_node_id"}}
            kept_edges += [{**plain, "from_node_id": names.get(start, start), "to_node_id": names.get(end, end)} for names in ids]
        nodes, steps, edges = written(nodes), written(steps), kept_edges
        by_id = {str(n["id"]): n for n in nodes}
        after = defaultdict(list)
        for edge in edges:
            start, end = _ends(edge)
            after[start].append(end)

    _nothing_left(steps)
    return validate_definition({**definition, "steps": steps, "graph": {**definition["graph"], "nodes": nodes, "edges": edges}})
