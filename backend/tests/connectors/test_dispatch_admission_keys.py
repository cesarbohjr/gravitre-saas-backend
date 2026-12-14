"""The pre-commit admission uses exactly the key each executor module's own token check uses.

Nexus (#638, on 102409022): pin the admitted set to the executors' literal keys. Two forms exist:
``_enforce_tool_rate_limit(ctx, "v", cid)`` (and ``_google_vendor_token(ctx, "v", ...)``) take
``(ctx.step_type or v, v)``; ``enforce_rate_limit(ctx.client, ctx.org_id, "v", "v", cid)`` takes
``(v, v)``. Slack, Zendesk and Microsoft 365 have executors of both forms, so the key follows the
executor's module, not the vendor. A wrong key would let the executor take a second token after
the commit, the failure S2 3c hit.
"""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import managed_service_desk_tools as desk

SERVICES = Path(__file__).resolve().parents[2] / "app" / "services"
CONTEXT_FORMS = (re.compile(r'_enforce_tool_rate_limit\(ctx, "([a-z0-9_]+)"'),
                 re.compile(r'_google_vendor_token\(ctx, "([a-z0-9_]+)"'))
VENDOR_FORM = re.compile(r'enforce_rate_limit\(ctx\.client, ctx\.org_id, "([a-z0-9_]+)", "([a-z0-9_]+)"')
# Read helpers with no registered executors, and the managed desk (admitted on its own row).
NOT_EXECUTOR_MODULES = {"connected_files_tools", "connected_files_browse_service", "managed_service_desk_tools"}


def _scanned() -> dict[str, tuple[str, frozenset[str]]]:
    found: dict[str, tuple[str, frozenset[str]]] = {}
    for path in sorted(SERVICES.glob("*.py")):
        if path.stem in NOT_EXECUTOR_MODULES:
            continue
        text = path.read_text()
        context = {m for form in CONTEXT_FORMS for m in form.findall(text)}
        pairs = VENDOR_FORM.findall(text)
        assert all(a == b for a, b in pairs), f"{path.stem}: a step type differs from its connector type"
        vendor = {a for a, _b in pairs}
        if not context and not vendor:
            continue
        assert not (context and vendor), f"{path.stem} mixes both key forms; admission cannot tell which applies"
        found[f"app.services.{path.stem}"] = ("context", frozenset(context)) if context else ("vendor", frozenset(vendor))
    return found


# Vendors a module passes through a non-literal call, which the regex cannot read. Each is proven
# by running its executors (tests/connectors/test_dispatch_admission_executor_harness.py).
NON_LITERAL_KEYS = {"app.services.priority_connector_tools": frozenset({
    "gmail", "google_analytics", "google_calendar", "google_docs", "google_drive", "google_sheets"})}


def test_the_admission_map_is_exactly_the_executor_modules_own_keys():
    scanned = _scanned()
    expected = {module: (mode, vendors | NON_LITERAL_KEYS.get(module, frozenset()))
                for module, (mode, vendors) in scanned.items()}
    assert desk.DISPATCH_ADMISSION_KEYS == expected


def _executor(module: str):
    fn = lambda ctx, params: None
    fn.__module__ = module
    return fn


@pytest.mark.parametrize("module,action,step_type,expected", [
    ("app.services.tool_service", "hubspot.deals.update", "invoke_tool", ("invoke_tool", "hubspot")),
    ("app.services.tool_service", "slack.chat.postMessage", None, ("slack", "slack")),
    ("app.services.tool_service", "slack.chat.postMessage", "invoke_tool", ("invoke_tool", "slack")),
    ("app.services.priority_connector_tools", "slack.messages.send", "invoke_tool", ("slack", "slack")),
    ("app.services.microsoft365_teams_tools", "microsoft365.teams.messages.send", "invoke_tool",
     ("microsoft365", "microsoft365")),
    ("app.services.clay_tools", "clay.leads.push", "invoke_tool", ("clay", "clay")),
    ("app.services.tool_service", "clay.leads.push", "invoke_tool", None),        # not that module's key
    ("app.connectors.private.runtime", "hubspot.deals.update", "invoke_tool", None),  # private runtime
])
def test_the_key_follows_the_executors_module(module, action, step_type, expected):
    ctx = SimpleNamespace(step_type=step_type)
    assert desk.dispatch_admission_key(ctx, action, _executor(module)) == expected


def test_registered_executors_resolve_to_their_modules_keys():
    from app.services import tool_service

    ctx = SimpleNamespace(step_type="invoke_tool")
    for action, executor in tool_service._TOOL_REGISTRY.items():
        key = desk.dispatch_admission_key(ctx, action, executor)
        if key is None:
            continue
        module = executor.__module__
        mode, vendors = desk.DISPATCH_ADMISSION_KEYS[module]
        assert key[1] in vendors and key[1] == desk._admission_connector_type(action)
        assert key[0] == ("invoke_tool" if mode == "context" else key[1]), (action, module)
