"""What publishing one version of a workflow would change, compared with the version that's published now."""
from __future__ import annotations

import json
import re
from typing import Any

from app.workflows.branching import edge_branches
from app.workflows.builder_sync import edge_endpoints
from app.workflows.definition_resolver import _normalize_edges

# What a step has on it that changes nothing that runs. Anything else that differs is a change.
_HARMLESS = {"id", "org_id", "workflow_id", "environment", "position", "position_x", "position_y", "created_at", "updated_at", "created_by", "order_index", "status"}
_ELSEWHERE = {"config", "metadata", "name", "title", "type", "node_type"}
_NOTHING = (None, "", [], {})
_MISSING = object()
_SECRET = re.compile(r"secret|token(?!s$)|(?:access|refresh|auth|api|bearer)tokens|^tokens$|passw|pwd|passphrase|apikey|accesskey|authorization|bearer|cookie|credential|privatekey|signature|sessionid|signingkey|encryptionkey|subscriptionkey|^jwt$|^key$|^(?:x|basic|http)?auth(?:header)?$")
# Bounded on purpose: a value can be 256 KiB with no break in it, and these run on every one.
_SAID_SECRET = re.compile(r"(\b(?:bearer|basic)\s+|(?:api[-_]?key|token|secret|password|cookie|authorization)[\w-]{0,40}[\"']?\s*[:=]\s*[\"']?(?:(?:bearer|basic|token)\s+)?|\bx-auth\s*:\s*)[^\s,;]+", re.I)
_KEY = re.compile(r"\b(?:sk|pk|rk|xox[a-z]|gh[a-z]|github_pat|glpat)[-_][\w-]{8,}")
_URL = re.compile(r"(\b\w[\w+.-]{0,30}://)([^\s/?#\"'<>]*)([^\s?#\"'<>]*)([^\s\"'<>]*)", re.I)
_LONGEST = 160
_HIDDEN = "(hidden)"
_CALLED = ("name", "key", "header", "header_name", "field")


def _flat(value: Any, at: str = "") -> dict[str, Any]:
    """Each setting under its dotted name. A list is one value, since its order counts."""
    if not isinstance(value, dict) or (at and not value):
        return {at: value}
    out: dict[str, Any] = {}
    for key, held in value.items():
        out.update(_flat(held, f"{at}.{key}" if at else str(key)))
    return out


def _part(row: dict[str, Any], name: str) -> dict[str, Any]:
    return row[name] if isinstance(row.get(name), dict) else {}


def _other(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in _HARMLESS | _ELSEWHERE and v not in _NOTHING and v is not False}


def _graph(definition: dict[str, Any] | None, part: str) -> list[dict[str, Any]]:
    return [row for row in _part(definition or {}, "graph").get(part) or [] if isinstance(row, dict)]


def _compiled(definition: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [row for row in (definition or {}).get("steps") or [] if isinstance(row, dict)]


def _steps(definition: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Each step's ID, name and settings. The canvas and the compiled steps each keep some of them, and where both do, a run
    uses the canvas's unless it is empty (definition_resolver)."""
    canvas = {str(n.get("id")): n for n in _graph(definition, "nodes")}
    compiled = _compiled(definition)
    out = []
    for row in compiled + [n for key, n in canvas.items() if key not in {str(s.get("id")) for s in compiled}]:
        node = canvas.get(str(row.get("id")), {})

        def both(read: Any, node: dict[str, Any] = node, row: dict[str, Any] = row) -> dict[str, Any]:
            drawn, step = read(node), read(row)
            return {**drawn, **step, **{k: v for k, v in drawn.items() if v not in _NOTHING}}

        config, metadata = both(lambda r: _part(r, "config")), both(lambda r: _part(r, "metadata"))
        settings = {**both(_other), **config, "type": row.get("type") or row.get("node_type")}
        for key, value in metadata.items():
            # Most are a copy of a setting. One that isn't can be what runs.
            if _told(settings.get(key, _MISSING)) != _told(value):
                settings[f"metadata.{key}" if key in settings else key] = value
        out.append({"id": str(row.get("id") or ""), "name": str(row.get("name") or row.get("title") or "Step"), "settings": settings})
    return out


def _told(value: Any) -> str:
    """To compare by: unlike ==, it tells True from 1, and nothing set from set to nothing."""
    return "missing" if value is _MISSING else json.dumps(value, sort_keys=True, default=str)


def _renamed(value: Any, names: dict[str, str]) -> Any:
    """The same value with step IDs replaced by what the steps are called in both versions: a save gives steps new IDs."""
    if isinstance(value, dict):
        return {k: _renamed(v, names) for k, v in value.items()}
    if isinstance(value, list):
        return [_renamed(v, names) for v in value]
    return names.get(value, value) if isinstance(value, str) else value


def _is_secret(name: str) -> bool:
    return any(_SECRET.search(re.sub(r"[^a-z]", "", part.lower())) for part in name.split("."))


def _safe(value: Any, name: str = "") -> Any:
    """The value without what can be recognised as a way to sign in somewhere, however deep it is. In free text that can't be all of it."""
    if value is None:
        return None
    if _is_secret(name):
        return _HIDDEN
    if isinstance(value, dict):
        # A header may be kept as {"name": "Authorization", "value": ...}.
        called = " ".join(str(value.get(k) or "") for k in _CALLED)
        return {k: _HIDDEN if k not in _CALLED and _is_secret(called) else _safe(v, "" if k in _CALLED and len(value) > 1 else str(k)) for k, v in value.items()}
    if isinstance(value, list):
        if len(value) == 2 and isinstance(value[0], str) and _is_secret(value[0]):  # A header kept as a pair.
            return [value[0], _HIDDEN]
        return [_safe(v, name) for v in value]
    if not isinstance(value, str):
        return value

    def address(found: re.Match[str]) -> str:
        scheme, host, path, rest = found.groups()
        host = f"{_HIDDEN}@{host.rpartition('@')[2]}" if "@" in host else host
        if path.strip("/") and "hook" in f"{name}{host}{path}".lower():
            path, rest = f"/{_HIDDEN}", ""
        return f"{scheme}{host}{path}{f'{rest[0]}{_HIDDEN}' if len(rest) > 1 else rest}"

    return _KEY.sub(_HIDDEN, _SAID_SECRET.sub(rf"\1{_HIDDEN}", _URL.sub(address, value)))


def _said(name: str, before: Any, after: Any) -> tuple[str | None, str | None]:
    """Both values as a person can read them. Of long ones, the part where they start to differ."""
    def text(value: Any) -> str | None:
        if value is _MISSING:
            return None
        value = _safe(value, name)
        if value in _NOTHING and value is not False:
            return "empty"
        if isinstance(value, bool):
            return "Yes" if value else "No"
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)

    was, will = text(before), text(after)
    start = 0
    if was and will and max(len(was), len(will)) > _LONGEST:
        alike = next((i for i, (a, b) in enumerate(zip(was, will)) if a != b), min(len(was), len(will)))
        start = max(0, alike - 40) if alike > _LONGEST // 2 else 0

    def cut(value: str | None) -> str | None:
        if value is None:
            return None
        return f"{'…' if start else ''}{value[start : start + _LONGEST]}{'…' if len(value) > start + _LONGEST else ''}"

    return cut(was), cut(will)


def _links(definition: dict[str, Any] | None, names: dict[str, str]) -> list[tuple[str, ...]]:
    out = []
    # With no lines drawn, a run goes by the order the steps are kept in.
    for edge in _graph(definition, "edges") or _normalize_edges([], _graph(definition, "nodes")):
        ends = [names.get(end, end) for end in edge_endpoints(edge)]
        branches = edge_branches(edge)
        when = {k: v for k, v in edge["condition"].items() if k not in ("branch", "branches")} if isinstance(edge.get("condition"), dict) else edge.get("condition")
        out.append((*ends, *sorted(branches), _told([v or None for v in (when, edge.get("label"))])))
    return sorted(out)


def _everything(definition: dict[str, Any] | None, names: dict[str, str]) -> str:
    """All that is saved, but for what changes nothing that runs. Two versions that do the same have the same."""
    def kept(row: dict[str, Any]) -> dict[str, Any]:
        said = {k: _renamed(v, names) for k, v in row.items() if k not in _HARMLESS and v not in _NOTHING and v is not False}
        return {"id": names.get(str(row.get("id")), row.get("id")), **said}

    nodes = sorted((kept(n) for n in _graph(definition, "nodes")), key=lambda n: str(n["id"]))
    rest = {k: _renamed(v, names) for k, v in (definition or {}).items() if k not in ("graph", "steps") and v not in _NOTHING}
    return _told([nodes, [kept(s) for s in _compiled(definition)], rest])


def version_changes(now: dict[str, Any] | None, then: dict[str, Any] | None) -> dict[str, Any]:
    """What is different in ``then``. Steps are matched by ID, then by name and type."""
    old, new = _steps(now), _steps(then)
    pairs, left = [], list(old)
    for match in (lambda a, b: a["id"] and a["id"] == b["id"], lambda a, b: a["name"] == b["name"] and a["settings"]["type"] == b["settings"]["type"]):
        for step in new:
            if any(step is b for _, b in pairs):
                continue
            twin = next((a for a in left if match(a, step)), None)
            if twin is not None:
                left.remove(twin)
                pairs.append((twin, step))
    old_names = {a["id"]: f"step {i}" for i, (a, _) in enumerate(pairs) if a["id"]}
    new_names = {b["id"]: f"step {i}" for i, (_, b) in enumerate(pairs) if b["id"]}
    shown = {f"step {i}": b["name"] for i, (_, b) in enumerate(pairs)}
    for names, steps in ((old_names, left), (new_names, [s for s in new if s["id"] not in new_names])):
        for step in steps:
            shown[mark := f"unpaired {step['id']}"] = step["name"]
            names[step["id"]] = mark
    changed = []
    for before, after in pairs:
        was, will = _flat(_renamed(before["settings"], old_names)), _flat(_renamed(after["settings"], new_names))
        settings = []
        for key in sorted({*was, *will}):
            a, b = was.get(key, _MISSING), will.get(key, _MISSING)
            if _told(a) != _told(b):
                said = _said(key, *(v if v is _MISSING else _renamed(v, shown) for v in (a, b)))
                settings.append({"setting": key, "from": said[0], "to": said[1]})
        if before["name"] != after["name"]:
            settings.insert(0, {"setting": "name", "from": before["name"], "to": after["name"]})
        if settings:
            changed.append({"step": after["name"], "settings": settings})
    added = [step["name"] for step in new if not any(step is b for _, b in pairs)]
    removed = [step["name"] for step in left]
    kept = {id(a): i for i, (a, _) in enumerate(pairs)}, {id(b): i for i, (_, b) in enumerate(pairs)}
    order = [kept[0][id(a)] for a in old if id(a) in kept[0]] != [kept[1][id(b)] for b in new if id(b) in kept[1]]
    order = order or _links(now, old_names) != _links(then, new_names)
    listed = bool(added or removed or changed or order)
    other = not listed and _everything(now, old_names) != _everything(then, new_names)
    return {"added": added, "removed": removed, "changed": changed, "order_changed": order, "other": other, "same": not (listed or other)}
