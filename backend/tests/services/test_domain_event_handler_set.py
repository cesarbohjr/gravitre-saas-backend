"""Nexus N4 gap 8: an outbox replay can never reach a provider write.

The relay redelivers an event until a handler marks it delivered, so a handler runs again on
replay, and replay never implies approval (R6). Today no registered handler uses a write path.
This pins the handler set the relay registers and fails if a handler's module reaches a governed
write path (invoke_tool, the tenant provider proxy, a tool executor), or widens the provider calls
it already makes: two HubSpot reads (customer observations) and token revocation on disconnect
(source lifecycle). A new handler, or a new provider call in one, is then a reviewed change.
"""
from __future__ import annotations

import ast
import inspect
from types import SimpleNamespace

from app.services import domain_events

EXPECTED_HANDLERS = {
    ("objective.sla_rescue_requested", "sla_rescue.reserve_v1"),
    ("source.disconnected", "source_lifecycle.purge_derived_data"),
    ("customer.message_received", "entity_observations.observe_customer_message"),
    ("execution.chat_notification_elected", "chat_completion_inbox_v1"),
    ("execution.outcome_finalized", "outcome_learning.record_run_outcome"),
}

HANDLER_MODULES = (
    "app.services.objective_ticket_trigger",
    "app.services.source_lifecycle",
    "app.services.customer_observation_feed",
    "app.services.elected_chat_delivery",
    "app.services.outcome_learning_handler",
)

# Names that reach a governed provider write.
WRITE_PATH_NAMES = {"invoke_tool", "proxy_request", "_resolve_tool_executor", "run_dispatch_required",
                    "commit_run_write_dispatch"}
WRITE_PATH_MODULE_PREFIXES = ("app.services.tool_service", "app.connectors.nango_client")

# The provider calls the handlers make today: reads and revocation, no writes.
ALLOWED_PROVIDER_CALLS = {
    "app.services.customer_observation_feed": {"hs.get_email", "hs.email_company_associations"},
    "app.services.source_lifecycle": {"revoke_provider_tokens"},
}


def _register_all(monkeypatch):
    from app.services.customer_observation_feed import (
        register_customer_observation_handlers,
    )
    from app.services.elected_chat_delivery import register_elected_chat_delivery
    from app.services.outcome_learning_handler import register_outcome_learning_handlers
    from app.services.source_lifecycle import register_source_lifecycle_handlers
    from app.services.objective_ticket_trigger import register_ticket_admission_handler

    monkeypatch.setattr(domain_events, "_handlers", {})
    # The relay's own registration order (domain_event_relay_scheduler.start_domain_event_relay_scheduler),
    # with the outcome learning handler switched on so every handler that can register does.
    register_source_lifecycle_handlers()
    register_ticket_admission_handler()
    register_customer_observation_handlers()
    register_elected_chat_delivery()
    register_outcome_learning_handlers(SimpleNamespace(outcome_learning_handler_enabled=True))
    return {(event, reg.name) for event, regs in domain_events._handlers.items() for reg in regs}


def test_the_relay_registers_exactly_the_pinned_handlers(monkeypatch):
    assert _register_all(monkeypatch) == EXPECTED_HANDLERS


def test_the_relay_scheduler_registers_only_these_modules():
    from app.schedulers import domain_event_relay_scheduler as scheduler

    source = inspect.getsource(scheduler.start_domain_event_relay_scheduler)
    registered = {node.func.id for node in ast.walk(ast.parse(source.lstrip()))
                  if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                  and node.func.id.startswith("register_")}
    assert registered == {"register_ticket_admission_handler", "register_source_lifecycle_handlers", "register_customer_observation_handlers",
                          "register_elected_chat_delivery", "register_outcome_learning_handlers"}


def _module_tree(name: str) -> ast.Module:
    import importlib

    return ast.parse(inspect.getsource(importlib.import_module(name)))


def test_no_handler_module_reaches_a_provider_write_path():
    for name in HANDLER_MODULES:
        tree = _module_tree(name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                assert node.id not in WRITE_PATH_NAMES, (name, node.id)
            elif isinstance(node, ast.Attribute):
                assert node.attr not in WRITE_PATH_NAMES, (name, node.attr)
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                assert not module.startswith(WRITE_PATH_MODULE_PREFIXES), (name, module)
                assert not module.endswith("_tools"), (name, module)
                assert not {a.name for a in node.names} & WRITE_PATH_NAMES, (name, module)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(WRITE_PATH_MODULE_PREFIXES), (name, alias.name)


def test_the_provider_calls_handlers_make_are_pinned():
    for name, allowed in ALLOWED_PROVIDER_CALLS.items():
        tree = _module_tree(name)
        calls: set[str] = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "hs":
                calls.add(f"hs.{func.attr}")
            elif isinstance(func, ast.Name) and func.id.startswith("revoke_"):
                calls.add(func.id)
        assert calls == allowed, (name, calls)
