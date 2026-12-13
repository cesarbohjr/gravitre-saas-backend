"""Nexus N4 gap 4: a provider write reaches the tenant proxy only through a tool executor.

``invoke_tool`` is where approval, write authority, the idempotency claim and the run dispatch
fence apply. A module that calls ``proxy_request`` directly is a write path around all of them.
Two such Play modules (direct HubSpot/Smartlead enrollment, no callers) were removed; this pins
the remaining callers so a new direct path is a reviewed change, not a silent one.
"""
from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"

# Each is a tool executor registered with, and reached only through, tool_service.invoke_tool.
ALLOWED = {
    "connectors/nango_client.py",  # defines proxy_request
    "connectors/partners/smartlead_outreach.py",
    "services/managed_business_tools.py",
    "services/managed_security_tools.py",
    "services/managed_service_desk_tools.py",
}


def _calls_proxy_request(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if name == "proxy_request":
                return True
    return False


def test_only_tool_executors_call_the_provider_proxy():
    callers = {str(p.relative_to(APP)) for p in APP.rglob("*.py") if _calls_proxy_request(p)}
    assert callers - {"connectors/nango_client.py"} == ALLOWED - {"connectors/nango_client.py"}


def test_the_removed_direct_enrollment_modules_stay_removed():
    for name in ("prospecting_authorized_writes", "prospecting_smartlead_enrollment",
                 "prospecting_runtime_bridge", "prospecting_outbound_runner"):
        assert not (APP / "plays" / f"{name}.py").exists()
