"""Nexus 7679960849 follow-ups: the last ambient records paths for unsealed writes are closed.

A ``$records`` / ``$enriched_records`` / ``$clay_records`` alias, and the Clay write safety net,
take records only from their named source steps, never from whatever step produced records.
Plus two pins: no ``would_claim`` for a run-dispatch write, and the gate sweep narrows by
environment before its limit.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services import tool_service

_STRAY = {"some_other_step": {"records": [{"id": "stray"}]}}


@pytest.mark.parametrize("alias", ["$records", "$enriched_records", "$clay_records"])
def test_a_records_alias_is_not_filled_from_an_unnamed_step(alias):
    assert tool_service._resolve_param_source(alias, {}, _STRAY) is None


@pytest.mark.parametrize(("alias", "step"), [("$records", "clay_push"), ("$enriched_records", "clay_outputs"),
                                              ("$clay_records", "apollo_people_search")])
def test_a_records_alias_still_reads_its_named_steps(alias, step):
    outputs = {**_STRAY, step: {"records": [{"id": "named"}]}}
    assert tool_service._resolve_param_source(alias, {}, outputs) == [{"id": "named"}]


def test_the_clay_safety_net_ignores_unnamed_steps():
    params = tool_service.params_for_step("invoke_tool", {"action": "clay.crm.sync", "params": {}}, {},
                                          step_outputs=_STRAY)
    assert "records" not in params


def test_the_clay_safety_net_still_fills_from_a_named_step():
    outputs = {**_STRAY, "apollo_people_search": {"records": [{"email": "p@example.com"}]}}
    params = tool_service.params_for_step("invoke_tool", {"action": "clay.leads.push", "params": {}}, {},
                                          step_outputs=outputs)
    assert params["records"] == [{"email": "p@example.com"}]


# --- pins ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("flag", [False, True])
def test_a_run_dispatch_write_always_takes_its_claim_so_never_logs_would_claim(flag):
    """``would_claim`` is logged only where no claim is taken; a run-dispatch write always claims."""
    ctx = SimpleNamespace(settings=SimpleNamespace(write_invoke_idempotency_enabled=flag))
    assert tool_service._write_takes_claim(ctx, "hubspot.contacts.update", run_dispatch_required=True) is True


def test_a_chat_write_with_the_flag_off_takes_no_claim():
    ctx = SimpleNamespace(settings=SimpleNamespace(write_invoke_idempotency_enabled=False))
    assert tool_service._write_takes_claim(ctx, "hubspot.contacts.update", run_dispatch_required=False) is False


class _Query:
    def __init__(self):
        self.calls: list[tuple] = []

    def __getattr__(self, name):
        def call(*args, **_k):
            self.calls.append((name, *args))
            return self
        return call

    def execute(self):
        return SimpleNamespace(data=[])


def test_the_sweep_narrows_by_environment_before_its_limit():
    from app.workflows import execution_engine_runtime as rt

    query = _Query()
    rt.expire_stale_approval_gates(MagicMock(), query, "org-1", older_than="x", environment_name="staging", limit=5)
    names = [c[0] for c in query.calls]
    assert ("eq", "environment", "staging") in query.calls
    assert names.index("limit") > query.calls.index(("eq", "environment", "staging"))


def test_without_an_environment_the_sweep_takes_every_environment():
    from app.workflows import execution_engine_runtime as rt

    query = _Query()
    rt.expire_stale_approval_gates(MagicMock(), query, "org-1", older_than="x")
    assert not [c for c in query.calls if c[:2] == ("eq", "environment")]
