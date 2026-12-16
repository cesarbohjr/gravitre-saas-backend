"""Declared connector dependencies only; never infers or grants tool authority."""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from app.intelligence_packs.shared.auth_mode import canonical_connector_vendor

# Catalog-only spellings not already covered by the canonical runtime normalizer.
_ALIASES = {
    "ga4": "google_analytics", "googleadwords": "google_ads",
    "microsoft_365": "microsoft365", "teams": "microsoft_teams",
    "google_searchconsole": "google_search_console",
    "halo": "halo_psa", "halopsa": "halo_psa", "connectwise_psa": "connectwise",
}
_LIST_KEYS = frozenset({
    "systems", "connectors", "required_connectors", "requiredConnectors",
    "required_connector_groups", "optional_connectors", "demo_systems",
    "connector_types", "connectorTypes", "vendors", "connector_alternatives",
})
_VENDOR_KEYS = frozenset({
    "connectorType", "connector_type", "requires_connector", "vendor",
    "connector", "source_system",
})
_ACTION_KEYS = frozenset({
    "action", "tool_action", "invoke_action", "tool", "actionId", "action_id",
    "selectedAction", "selected_action", "read_action", "write_action", "action_tool",
})
_ACTION_GROUP_KEYS = frozenset({
    "actions", "tools", "read_actions", "write_actions", "match_actions",
    "read_action_groups", "required_read_action_groups", "write_action_groups",
    "required_actions", "always_approve_actions", "capability_groups",
})
# These are real configuration containers that may be stored as encoded JSON.
_JSON_CONTAINER_KEYS = frozenset({"config", "definition", "workflow_definition", "asset_config"})
# Do not scan message bodies, prompts, provider payloads, arbitrary parameters or
# schemas as if they were workflow / connector declarations.
_OPAQUE_KEYS = frozenset({
    "prompt", "system_prompt", "instructions", "description", "name", "title",
    "body", "content", "message", "messages", "text", "credentials", "secrets",
    "params", "parameters", "arguments", "payload", "input", "output",
    "input_schema", "output_schema", "inputSchema", "outputSchema", "read_params",
    "metadata", "knowledge", "documents", "rag_sources",
})
_TOKEN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_ACTION = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+$")


def normalize_dependency(value: str) -> str:
    key = re.sub(r"[\s-]+", "_", value.strip().lower())
    return _ALIASES.get(key, canonical_connector_vendor(key))


def declared_dependencies(
    payload: Any,
    *,
    action_vendors: set[str] | frozenset[str] = frozenset(),
    redact_paths: bool = False,
) -> dict[str, list[str]]:
    """Extract structured declarations, not prose, URLs, UUIDs or credentials.

    Action prefixes count only when present in the canonical vendor catalog.
    Explicit vendor declarations may be unknown, so the audit can identify gaps.
    OR groups are inventoried, not interpreted as requiring every alternative.
    For sanitized live exports, redact arbitrary object keys in reference paths.
    """
    known_actions = {normalize_dependency(vendor) for vendor in action_vendors}
    found: dict[str, set[str]] = {}
    structural_keys = (_LIST_KEYS | _VENDOR_KEYS | _ACTION_KEYS | _ACTION_GROUP_KEYS
                       | _JSON_CONTAINER_KEYS | {"steps", "workflow_steps", "plays", "agents",
                                                  "runtime_profiles", "verification_recipes", "provider"})

    def child_path(path: str, key: Any) -> str:
        key = str(key)
        return f"{path}.{key if not redact_paths or key in structural_keys else '<field>'}"

    def add(value: Any, path: str, depth: int = 0) -> None:
        if depth > 64:
            return
        if isinstance(value, str):
            key = normalize_dependency(value)
            if _TOKEN.fullmatch(key):
                found.setdefault(key, set()).add(path)
        elif isinstance(value, (list, tuple)):
            for index, item in enumerate(value):
                add(item, f"{path}[{index}]", depth + 1)
        elif isinstance(value, Mapping):
            for key in _VENDOR_KEYS:
                if key in value:
                    add(value[key], child_path(path, key), depth + 1)

    def add_action(value: Any, path: str, depth: int = 0) -> None:
        if depth > 64:
            return
        if isinstance(value, str):
            value = value.strip().lower()
            if _ACTION.fullmatch(value):
                vendor = normalize_dependency(value.partition(".")[0])
                if vendor in known_actions:
                    add(vendor, path)
        elif isinstance(value, (list, tuple)):
            for index, item in enumerate(value):
                add_action(item, f"{path}[{index}]", depth + 1)

    def walk(value: Any, path: str, *, decode: bool = False, depth: int = 0) -> None:
        # A bounded walk also protects the CLI against cyclic Python fixtures and
        # unexpectedly deep live exports.
        if depth > 64:
            return
        if decode and isinstance(value, str) and value.lstrip().startswith(("{", "[")):
            try:
                walk(json.loads(value), path, depth=depth + 1)
            except (ValueError, RecursionError):
                pass
        elif isinstance(value, Mapping):
            for key, item in value.items():
                if key in _OPAQUE_KEYS:
                    continue
                child = child_path(path, key)
                if key in _LIST_KEYS or key in _VENDOR_KEYS:
                    add(item, child)
                elif key in _ACTION_KEYS or key in _ACTION_GROUP_KEYS:
                    add_action(item, child)
                elif key == "runtime_profiles" and isinstance(item, (list, tuple)):
                    for index, profile in enumerate(item):
                        if isinstance(profile, Mapping):
                            add(profile.get("provider"), f"{child}[{index}].provider")
                walk(item, child, decode=key in _JSON_CONTAINER_KEYS, depth=depth + 1)
        elif isinstance(value, (list, tuple)):
            for index, item in enumerate(value):
                walk(item, f"{path}[{index}]", depth=depth + 1)

    walk(payload, "$", decode=True)
    return {key: sorted(paths) for key, paths in sorted(found.items())}
