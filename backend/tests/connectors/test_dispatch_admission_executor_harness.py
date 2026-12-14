"""Admission keys proven by running each registered write executor (Nexus #638 LOW on 88b77651d).

The regex pin in ``test_dispatch_admission_keys`` reads each module's literal key; it cannot see a
multi-line call or a vendor passed as a variable. Here every registered write executor of a mapped
module is run with its connector lookup stubbed and the limiter replaced by a recorder that stops
at the first token taken. The key it records must equal ``dispatch_admission_key``: a different
key would take a second token after the commit, and None would leave the write unadmitted until
after the commit (the S2 3c failure).

Executors the generic stubs cannot drive to their token call are pinned by name below, so a new
one shows up here instead of being skipped silently. Nothing is sent: no network, no provider.
"""
from __future__ import annotations

import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.connectors import rate_limit
from app.services import managed_service_desk_tools as desk
from app.services import tool_service
from app.services.outcome_verification import is_write_action

# Not yet driven by the generic stubs (connector lookup through a module helper, or required
# params checked first). Their keys rest on the module map and the regex pin alone.
UNDRIVEN: dict[str, tuple[str, ...]] = {
    "ahrefs_tools": ("ahrefs.brand_radar.prompts.track", "ahrefs.projects.create", "ahrefs.rank_tracker.add",),
    "ai_visibility_ui_tools": ("ai_visibility_ui.prompts.batch",),
    "apollo_tools": ("apollo.contacts.create", "apollo.contacts.delete", "apollo.contacts.update", "apollo.enrichment.bulk", "apollo.lists.add", "apollo.lists.create", "apollo.sequences.add", "apollo.sequences.remove", "apollo.tasks.create",),
    "asana_tools": ("asana.batch.tasks", "asana.sections.move", "asana.stories.create", "asana.tasks.add_project", "asana.tasks.create", "asana.tasks.delete", "asana.tasks.update",),
    "canva_tools": ("canva.autofill.create", "canva.batch.exports", "canva.designs.create", "canva.designs.delete", "canva.exports.create",),
    "clay_tools": ("clay.crm.sync", "clay.enrichments.request", "clay.leads.push",),
    "clickup_tools": ("clickup.comments.create", "clickup.goals.update", "clickup.tasks.bulk_update", "clickup.tasks.create", "clickup.tasks.delete", "clickup.tasks.update", "clickup.time_entries.create", "clickup.webhooks.create",),
    "clio_tools": ("clio.conflict.checklist", "clio.intake.tasks",),
    "constant_contact_tools": ("constant_contact.campaigns.create", "constant_contact.campaigns.schedule", "constant_contact.contacts.create", "constant_contact.contacts.delete", "constant_contact.contacts.update", "constant_contact.lists.add_contacts", "constant_contact.tags.apply",),
    "engagebay_tools": ("engagebay.contacts.create", "engagebay.contacts.update", "engagebay.tasks.create",),
    "fhir_tools": ("fhir.prior_auth.checklist",),
    "figma_tools": ("figma.comments.create", "figma.comments.delete", "figma.dev_resources.create",),
    "finseo_tools": ("finseo.prompts.track",),
    "intercom_tools": ("intercom.contacts.create", "intercom.contacts.delete", "intercom.conversations.reply", "intercom.notes.create", "intercom.series.trigger", "intercom.tags.apply", "intercom.tickets.create",),
    "monday_tools": ("monday.automations.trigger", "monday.batch.items", "monday.items.create", "monday.items.delete", "monday.items.update", "monday.updates.create",),
    "odoo_tools": ("odoo.batch.partners", "odoo.crm.leads.convert", "odoo.invoices.create", "odoo.invoices.post", "odoo.manufacturing.orders.create", "odoo.partners.create", "odoo.partners.update", "odoo.sales.orders.confirm", "odoo.sales.orders.create",),
    "pipedrive_tools": ("pipedrive.deals.create", "pipedrive.deals.update", "pipedrive.deals.update_stage", "pipedrive.persons.create", "pipedrive.persons.update",),
    "semrush_tools": ("semrush.exports.run", "semrush.position_tracking.add", "semrush.projects.create",),
    "tool_service": ("email.batch.send",),
}


class _Token(BaseException):
    """Raised by the recorder: the executor reached its token check."""


class _Row(dict):
    def __missing__(self, key):
        return "x"


def _connector_type(action: str) -> str:
    """The stub row's connector type: the executor checks it before taking a token."""
    prefix = action.split(".", 1)[0]
    return getattr(desk, "ACTION_PREFIX_CONNECTOR_TYPES", {}).get(prefix, prefix)


def _write_executors() -> list[tuple[str, object]]:
    return [(action, ex) for action, ex in sorted(tool_service._TOOL_REGISTRY.items())
            if is_write_action(action) and ex.__module__ in desk.DISPATCH_ADMISSION_KEYS]


@pytest.fixture(scope="module")
def observed() -> dict[str, tuple[str, str] | str]:
    executors = _write_executors()  # loads every executor module before the limiter is replaced
    original = rate_limit.enforce_rate_limit
    seen: dict = {}

    def recorder(_client, _org_id, step_type, connector_type, _connector_id):
        seen["key"] = (step_type, connector_type)
        raise _Token

    holders = [m for n, m in list(sys.modules.items())
               if n.startswith("app.") and m is not None and getattr(m, "enforce_rate_limit", None) is original]
    out: dict = {}
    with patch.multiple(rate_limit, enforce_rate_limit=recorder):
        saved = [(m, m.enforce_rate_limit) for m in holders]
        for m in holders:
            m.enforce_rate_limit = recorder
        try:
            for action, executor in executors:
                module = sys.modules[executor.__module__]
                vendor = _connector_type(action)
                row = _Row(id="c-1", connector_type=vendor, type=vendor, status="active", config=_Row(),
                           environment="default", org_id="o-1")
                stubs = {name: (lambda *a, _r=row, **k: _r)
                         for name in ("get_connector", "get_connector_by_type") if hasattr(module, name)}
                ctx = SimpleNamespace(step_type="invoke_tool", client=MagicMock(), org_id="o-1", connector_id="c-1",
                                      environment_name="default", settings=SimpleNamespace(disable_connectors=False),
                                      run_id="r-1", user_id="u-1")
                seen.clear()
                with patch.multiple(module, create=False, **stubs) if stubs else patch.dict({}):
                    try:
                        executor(ctx, {"connector_id": "c-1"})
                        out[action] = "returned without taking a token"
                    except _Token:
                        out[action] = seen["key"]
                    except Exception as exc:  # noqa: BLE001 - recorded as not driven
                        out[action] = f"{type(exc).__name__}"
        finally:
            for m, fn in saved:
                m.enforce_rate_limit = fn
    return out


def test_every_driven_write_executor_is_admitted_on_its_own_key(observed):
    ctx = SimpleNamespace(step_type="invoke_tool")
    driven = {a: k for a, k in observed.items() if isinstance(k, tuple)}
    wrong = {a: (k, desk.dispatch_admission_key(ctx, a, tool_service._TOOL_REGISTRY[a]))
             for a, k in driven.items() if desk.dispatch_admission_key(ctx, a, tool_service._TOOL_REGISTRY[a]) != k}
    assert not wrong, wrong
    assert len(driven) >= 136


def test_write_executors_that_cannot_be_driven_are_pinned(observed):
    undriven: dict[str, list[str]] = {}
    for action, key in observed.items():
        if not isinstance(key, tuple):
            undriven.setdefault(tool_service._TOOL_REGISTRY[action].__module__.rsplit(".", 1)[-1], []).append(action)
    assert {m: tuple(sorted(a)) for m, a in undriven.items()} == {m: tuple(sorted(a)) for m, a in UNDRIVEN.items()}


def test_alias_prefixes_are_admitted_on_the_connector_type():
    """``calendar.*``, ``sheets.*``, ``microsoft_teams.*`` and the like key on their connector type."""
    ctx = SimpleNamespace(step_type="invoke_tool")
    registry = tool_service._TOOL_REGISTRY
    assert desk.dispatch_admission_key(ctx, "calendar.events.create", registry["calendar.events.create"]) == (
        "invoke_tool", "google_calendar")
    assert desk.dispatch_admission_key(ctx, "microsoft_teams.messages.send", registry["microsoft_teams.messages.send"]) == (
        "microsoft365", "microsoft365")
    assert desk.dispatch_admission_key(ctx, "gmail.drafts.create", registry["gmail.drafts.create"]) == ("gmail", "gmail")
