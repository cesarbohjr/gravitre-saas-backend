"""The registered measurement reader compiles its F1 read preflight (M1 finding F5).

invoke_tool refuses an F1 READ without a bound, sealed proof (PREFLIGHT_REQUIRED).
The outcome measurement has no ReAct turn, so its reader must compile the proof
itself, as workflow steps and reconciliation do. Before the fix every Freshservice
ticket re-read was refused and every measurement stayed undecided.

The provider call is the only stand-in: the proof check is the product's own
``verify_bound_preflight``, and the proof comes from the real read compiler.
"""
from __future__ import annotations

from types import SimpleNamespace

from app.marketplace.marketplace3.msp_service_desk import _MSP_RECIPES
from app.marketplace.schemas import VerificationRecipeConfig
from app.services import play_outcome_measurement as measurement
from app.services import read_preflight, tool_service
from app.services.tool_types import ToolValidationError

RECIPE = VerificationRecipeConfig(**next(r for r in _MSP_RECIPES if r["key"] == "freshservice-ticket-resolution"))
TICKET = {"ticket": {"id": 4242, "status": 4, "stats": {"resolved_at": "2026-12-12T22:00:00Z"},
                     "due_by": "2026-12-13T00:00:00Z"}}
WINDOWS = {k: "2026-12-12T00:00:00Z" for k in (
    "window_start", "window_end", "baseline_start", "baseline_end")} | {
    f"{w}{s}": "x" for w in ("window_start", "window_end", "baseline_start", "baseline_end") for s in ("_date", "_ms")}


def _provider(calls, *, data=TICKET):
    def invoke(ctx, action, params):
        try:
            read_preflight.verify_bound_preflight(ctx, action, params)  # the product's own gate
        except ToolValidationError as exc:
            calls.append(("refused", exc.code))
            return SimpleNamespace(success=False, data=None, error_code=exc.code)
        assert ctx.environment_name == "fixture"
        calls.append(("read", action, dict(params)))
        return SimpleNamespace(success=True, data=data, error_code=None)
    return invoke


def test_registered_reader_reads_the_ticket_through_a_compiled_proof(monkeypatch):
    calls: list = []
    monkeypatch.setattr(tool_service, "invoke_tool", _provider(calls))
    read = measurement.tool_reader(client=None, org_id="org-1", settings=SimpleNamespace(), environment_name="fixture")
    out = read(RECIPE, "4242", WINDOWS)
    assert out["current"] == TICKET
    assert calls == [("read", "freshservice.tickets.get", {"include": "stats", "ticket_id": "4242"})]


def test_a_read_the_compiler_blocks_is_a_failed_read_not_a_provider_call(monkeypatch):
    calls: list = []
    monkeypatch.setattr(tool_service, "invoke_tool", _provider(calls))

    def refuse(**_kw):
        return SimpleNamespace(ok=False, error_class="PERMISSION_BLOCKED", user_message=lambda: "blocked")
    monkeypatch.setattr("app.services.sealed_read_execution.preflight_read_action", refuse)
    read = measurement.tool_reader(client=None, org_id="org-1", settings=SimpleNamespace(), environment_name="fixture")
    assert read(RECIPE, "4242", WINDOWS)["current"] is None
    assert calls == []


def test_the_gate_still_refuses_a_read_without_a_proof(monkeypatch):
    """Control: the stand-in enforces the real gate, so a bare invoke is refused."""
    calls: list = []
    invoke = _provider(calls)
    ctx = SimpleNamespace(org_id="org-1", preflight_result=None)
    assert invoke(ctx, "freshservice.tickets.get", {"ticket_id": "4242"}).success is False
    assert calls == [("refused", "PREFLIGHT_REQUIRED")]


def test_bound_reader_rejects_substituted_current_and_baseline(monkeypatch):
    """No credit from a successful read served by a different connection."""
    from unittest.mock import Mock

    recipe = RECIPE.model_copy(update={"baseline_read": True})
    for current_id, baseline_id, expected_calls, expected in (
        ("foreign", "bound", 1, {"current": None, "baseline": None}),
        (None, "bound", 1, {"current": None, "baseline": None}),
        ("bound", "foreign", 2, {"current": None, "baseline": None}),
        ("bound", None, 2, {"current": None, "baseline": None}),
        ("bound", "bound", 2, {"current": TICKET, "baseline": TICKET}),
    ):
        invoke = Mock(side_effect=[
            SimpleNamespace(success=True, connector_id=current_id, data=TICKET),
            SimpleNamespace(success=True, connector_id=baseline_id, data=TICKET),
        ])
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", invoke)
        read = measurement.tool_reader(None, "org-1", SimpleNamespace(),
                                       environment_name="fixture", connector_id="bound")
        assert read(recipe, "4242", WINDOWS) == expected
        assert invoke.call_count == expected_calls
