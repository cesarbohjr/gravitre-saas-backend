"""Where one value of a workflow step goes, and how a value from the event that started the run is found.

A step's ``param_sources`` may name one field of a record as ``properties.<field>`` (HubSpot) or
``fields.<field>`` (Salesforce). A customer's own fields are set the same way as built-in ones.
"""
from __future__ import annotations

from typing import Any

RECORD_FIELDS = frozenset({"properties", "fields"})

# What Gravitre itself keeps with a run. It didn't come with the event, so a step can't ask for it as if it had.
_NOT_FROM_THE_EVENT = frozenset({
    "approval_scope", "approval_context", "paused_at_node", "play", "route_upstream", "work_object_type", "work_object_id",
})


def _record_field(key: str) -> tuple[str, str] | None:
    head, dot, name = str(key).partition(".")
    return (head, name) if dot and name and head in RECORD_FIELDS else None


def set_value(params: dict[str, Any], key: str, value: Any) -> None:
    """Put a value where the connector expects it. The saved step is never changed."""
    field = _record_field(key)
    if field is None:
        params[key] = value
        return
    head, name = field
    held = params.get(head)
    params[head] = {**(held if isinstance(held, dict) else {}), name: value}


def get_value(params: dict[str, Any], key: str) -> Any:
    field = _record_field(key)
    if field is None:
        return params.get(key)
    held = params.get(field[0])
    return held.get(field[1]) if isinstance(held, dict) else None


def top_level_names(keys: Any) -> set[str]:
    return {field[0] if (field := _record_field(key)) else str(key) for key in keys}


def whole_before_part(items: dict[str, Any]) -> list[tuple[str, Any]]:
    """A whole ``properties`` value first, then single fields, so a field set on its own is never overwritten."""
    return sorted(items.items(), key=lambda item: _record_field(item[0]) is not None)


def is_event_value(spec: Any) -> bool:
    """A value the run was started with. ``from_item`` becomes one when its loop is written out (workflows/repeat.py); until then it gives
    nothing, so a write that needs it is refused."""
    return isinstance(spec, dict) and ("from_event" in spec or "from_item" in spec)


def event_path(spec: Any) -> list[str] | None:
    """The names leading to the value, or None when the step doesn't name one an event can carry."""
    path = spec.get("from_event") if is_event_value(spec) else None
    if (not isinstance(path, list) or not path or set(spec) != {"from_event"}
            or not all(isinstance(part, str) and part.strip() for part in path)):
        return None
    return None if path[0] in _NOT_FROM_THE_EVENT or path[0].startswith("_") else path


def event_value(spec: Any, parameters: dict[str, Any] | None) -> Any:
    """One plain value from what started the run. A list or an object isn't one value, so it gives nothing."""
    path = event_path(spec)
    if path is None:
        return None
    value: Any = parameters or {}
    for part in path:
        if isinstance(value, list) and part.isdecimal() and int(part) < len(value):  # One item of a list, for a step a loop repeats.
            value = value[int(part)]
        elif isinstance(value, dict):
            value = value.get(part)
        else:
            return None
    return value if isinstance(value, (str, int, float, bool)) else None
