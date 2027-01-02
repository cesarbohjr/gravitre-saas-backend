"""Admission keys proven by running each registered write executor (Nexus #638 LOW on 88b77651d).

The regex pin in ``test_dispatch_admission_keys`` reads each module's literal key; it cannot see a
multi-line call or a vendor passed as a variable. Here every registered write executor of a mapped
module is run with its connector lookup stubbed and the limiter replaced by a recorder that stops
at the first token taken. The full key it records (org, step type, connector type, connector id)
must equal what the dispatch boundary admits: ``dispatch_admission_key`` on the connector dispatch
resolved (``params.connector_id``, else the run's). A different key would take a second token
after the commit, and None would leave the write unadmitted until after the commit (S2 3c).

The run's, the params' and the by-type connector ids are distinct, so a token on the wrong one
fails (Nexus F1 on 197808666). Nothing is sent: no network, no provider.
"""
from __future__ import annotations

import inspect
import re
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.connectors import rate_limit
from app.services import managed_service_desk_tools as desk
from app.services import tool_service
from app.services.outcome_verification import is_write_action

# Every registered write executor of a mapped module is driven: the connector lookups are stubbed
# where the module resolves them (``get_connector``/``get_connector_by_type`` or its vendor
# ``ensure_*``/``resolve_*`` helper), with minimal arguments where a check precedes the session.
# A new executor these stubs cannot drive fails the pin below instead of being skipped silently.
MIN_DRIVEN = 220
UNDRIVEN: dict[str, tuple[str, ...]] = {}


class _Token(BaseException):
    """Raised by the recorder: the executor reached its token check."""


class _Row(dict):
    def __missing__(self, key):
        return "x"


# Distinct ids, so a token taken on the wrong connector cannot pass (Nexus F1 on 197808666).
ORG, CTX_CID, PARAM_CID, BY_TYPE_CID = "org-h", "ctx-cid", "param-cid", "by-type-cid"
# Vendor lookups this module stubs: ``(client, org_id, connector_id, settings, ...)`` resolvers that
# return the resolved connector id first. tool_service and priority_connector_tools resolve through
# ``get_connector`` (stubbed below); their resolvers return tokens, not ids, and are left alone.
_RESOLVER = re.compile(r"^(ensure|resolve)_[a-z0-9_]+$")
_RESOLVER_SKIP_MODULES = {"app.services.tool_service", "app.services.priority_connector_tools"}
# Executors that check a required argument before their session: the least that reaches it.
# Provider calls an executor makes before its token check, stubbed so nothing leaves the process.
# Odoo authenticates (one provider request) before it takes its token: reported to Nexus as LOW.
_PRE_TOKEN_STUBS: dict[str, dict] = {"app.services.odoo_tools": {"authenticate": lambda *a, **k: 1}}
_ODOO_PAYLOAD = {"payload": {"partner_id": 1, "product_id": 1, "name": "Harness"}}
MINIMAL_PARAMS: dict[str, dict] = {
    "email.batch.send": {"messages": [{"to": "lead@example.test", "subject": "s", "body": "b"}]},
    "googleads.campaigns.update_budget_split": {"from_campaign_id": "1", "to_campaign_id": "2", "daily_amount": 5,
                                                "from_budget_micros": 50_000_000, "to_budget_micros": 50_000_000},
    "odoo.batch.partners": {"partners": [{"name": "Harness"}]},
    "odoo.crm.leads.convert": {"lead_id": 1},
    "odoo.invoices.create": _ODOO_PAYLOAD,
    "odoo.invoices.post": {"move_id": 1},
    "odoo.manufacturing.orders.create": _ODOO_PAYLOAD,
    "odoo.partners.create": _ODOO_PAYLOAD,
    "odoo.partners.update": {"partner_id": 1, **_ODOO_PAYLOAD},
    "odoo.sales.orders.confirm": {"order_id": 1},
    "odoo.sales.orders.create": _ODOO_PAYLOAD,
}


def _connector_type(action: str) -> str:
    """The stub row's connector type: the executor checks it before taking a token."""
    prefix = action.split(".", 1)[0]
    return getattr(desk, "ACTION_PREFIX_CONNECTOR_TYPES", {}).get(prefix, prefix)


def _write_executors() -> list[tuple[str, object]]:
    return [(action, ex) for action, ex in sorted(tool_service._TOOL_REGISTRY.items())
            if is_write_action(action) and ex.__module__ in desk.DISPATCH_ADMISSION_KEYS]


def _top_level_types(annotation: str) -> list[str] | None:
    """``tuple[str, dict[str, Any]]`` -> ``["str", "dict[str, Any]"]``; None if not a tuple."""
    text = str(annotation).replace(" ", "")
    if not text.startswith("tuple[") or not text.endswith("]"):
        return None
    parts, depth, current = [], 0, ""
    for ch in text[len("tuple["):-1]:
        if ch == "," and depth == 0:
            parts.append(current)
            current = ""
            continue
        depth += {"[": 1, "]": -1}.get(ch, 0)
        current += ch
    return [*parts, current]


def _requested(args: tuple, kwargs: dict, name: str = "connector_id") -> str | None:
    value = kwargs.get(name, args[2] if len(args) > 2 else None)
    return str(value) if value else None


def _resolver_stubs(module) -> dict:
    if module.__name__ in _RESOLVER_SKIP_MODULES:
        return {}
    stubs = {}
    for name, fn in vars(module).items():
        if not (_RESOLVER.match(name) and callable(fn) and str(getattr(fn, "__module__", "")).startswith("app.connectors")):
            continue
        signature = inspect.signature(fn)
        types = _top_level_types(signature.return_annotation)
        if list(signature.parameters)[2:3] != ["connector_id"] or not types or types[0] != "str":
            continue
        rest = tuple(_Row() if t.startswith("dict") else True if t == "bool" else "x" for t in types[1:])
        stubs[name] = lambda *a, _rest=rest, **k: (_requested(a, k) or BY_TYPE_CID, *_rest)
    return stubs


def _observe(executors, params: dict, *, knockout=None) -> dict:
    """Run each executor once; record the full key of the first token it takes, or why it did not.

    ``knockout(action, key)`` may rewrite the recorded key, to prove the comparison catches it.
    """
    original = rate_limit.enforce_rate_limit
    seen: dict = {}

    def recorder(_client, org_id, step_type, connector_type, connector_id):
        seen["key"] = (org_id, step_type, connector_type, connector_id)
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

                def row(cid, _vendor=vendor):
                    return _Row(id=cid, connector_type=_vendor, type=_vendor, status="active", config=_Row(),
                                environment="default", org_id=ORG)

                stubs = {**_resolver_stubs(module), **_PRE_TOKEN_STUBS.get(module.__name__, {})}
                if hasattr(module, "get_connector"):
                    stubs["get_connector"] = lambda *a, _row=row, **k: _row(_requested(a, k) or BY_TYPE_CID)
                if hasattr(module, "get_connector_by_type"):
                    stubs["get_connector_by_type"] = lambda *a, _row=row, **k: _row(BY_TYPE_CID)
                ctx = SimpleNamespace(step_type="invoke_tool", client=MagicMock(), org_id=ORG, connector_id=CTX_CID,
                                      environment_name="default", settings=SimpleNamespace(disable_connectors=False),
                                      run_id="r-1", user_id="u-1")
                seen.clear()
                with patch.multiple(module, create=False, **stubs) if stubs else patch.dict({}):
                    try:
                        executor(ctx, {**MINIMAL_PARAMS.get(action, {}), **params})
                        out[action] = "returned without taking a token"
                    except _Token:
                        out[action] = knockout(action, seen["key"]) if knockout else seen["key"]
                    except Exception as exc:  # noqa: BLE001 - recorded as not driven
                        out[action] = f"{type(exc).__name__}: {exc}"[:160]
        finally:
            for m, fn in saved:
                m.enforce_rate_limit = fn
    return out


def _expected(action: str, connector_id: str) -> tuple | None:
    """The full key the dispatch boundary admits: its org, its key, the connector dispatch resolved."""
    key = desk.dispatch_admission_key(SimpleNamespace(step_type="invoke_tool"), action, tool_service._TOOL_REGISTRY[action])
    return None if key is None else (ORG, *key, connector_id)


def _mismatches(observed: dict, connector_id: str) -> dict:
    return {a: (k, _expected(a, connector_id)) for a, k in observed.items()
            if isinstance(k, tuple) and k != _expected(a, connector_id)}


@pytest.fixture(scope="module")
def executors():
    return _write_executors()  # loads every executor module before the limiter is replaced


@pytest.fixture(scope="module")
def observed(executors) -> dict:
    """Dispatch puts the resolved connector in params: the token must be on it, not on the run's."""
    return _observe(executors, {"connector_id": PARAM_CID})


@pytest.fixture(scope="module")
def observed_from_context(executors) -> dict:
    return _observe(executors, {})


def test_every_driven_write_executor_is_admitted_on_its_own_full_key(observed):
    driven = {a: k for a, k in observed.items() if isinstance(k, tuple)}
    assert not _mismatches(observed, PARAM_CID), _mismatches(observed, PARAM_CID)
    assert len(driven) >= MIN_DRIVEN


def test_without_a_connector_in_params_the_token_is_on_the_run_connector(observed_from_context):
    assert not _mismatches(observed_from_context, CTX_CID), _mismatches(observed_from_context, CTX_CID)


@pytest.mark.parametrize("field", [3, 1, 0])
def test_knockout_a_token_on_another_connector_key_or_org_is_caught(executors, field):
    """An executor that took its token on ``"WRONG-" + cid`` (or another step type or org) fails."""
    one = [(a, e) for a, e in executors if a == "asana.tasks.create"]

    def wrong(_action, key):
        return tuple(("WRONG-" + v) if i == field else v for i, v in enumerate(key))

    clean = _observe(one, {"connector_id": PARAM_CID})
    knocked = _observe(one, {"connector_id": PARAM_CID}, knockout=wrong)
    assert isinstance(clean["asana.tasks.create"], tuple) and not _mismatches(clean, PARAM_CID)
    assert set(_mismatches(knocked, PARAM_CID)) == {"asana.tasks.create"}


def test_write_executors_that_cannot_be_driven_are_pinned(observed):
    undriven: dict[str, list[str]] = {}
    for action, key in observed.items():
        if not isinstance(key, tuple):
            undriven.setdefault(tool_service._TOOL_REGISTRY[action].__module__.rsplit(".", 1)[-1], []).append(action)
    assert {m: tuple(sorted(a)) for m, a in undriven.items()} == {m: tuple(sorted(a)) for m, a in UNDRIVEN.items()}, {
        a: observed[a] for m, acts in undriven.items() for a in acts}


def test_alias_prefixes_are_admitted_on_the_connector_type():
    """``calendar.*``, ``sheets.*``, ``microsoft_teams.*`` and the like key on their connector type."""
    ctx = SimpleNamespace(step_type="invoke_tool")
    registry = tool_service._TOOL_REGISTRY
    assert desk.dispatch_admission_key(ctx, "calendar.events.create", registry["calendar.events.create"]) == (
        "invoke_tool", "google_calendar")
    assert desk.dispatch_admission_key(ctx, "microsoft_teams.messages.send", registry["microsoft_teams.messages.send"]) == (
        "microsoft365", "microsoft365")
    assert desk.dispatch_admission_key(ctx, "gmail.drafts.create", registry["gmail.drafts.create"]) == ("gmail", "gmail")
