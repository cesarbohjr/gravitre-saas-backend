"""F1b: a managed write's pre-dispatch admission waits a bounded time for the bucket's refill."""
from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from app.connectors.rate_limit import RateLimitError
from app.services import managed_service_desk_tools as desk
from app.services.tool_types import ToolError

ACTION = desk.FRESHSERVICE_STATUS_WRITE


class _Clock:
    def __init__(self):
        self.now, self.sleeps = 100.0, []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def world(monkeypatch):
    clock = _Clock()
    state = {"free_at": None, "attempts": 0, "admitted": []}

    def enforce(_client, org, step_type, connector_type, cid):
        state["attempts"] += 1
        if state["free_at"] is None or clock.now < state["free_at"]:
            raise RateLimitError("Rate limit exceeded")

    monkeypatch.setattr(desk, "_clock", clock)
    monkeypatch.setattr(desk, "_sleep", clock.sleep)
    monkeypatch.setattr(desk, "enforce_rate_limit", enforce)
    monkeypatch.setattr(desk, "note_connector_admitted", lambda *a: state["admitted"].append(a))
    monkeypatch.setattr(desk, "_managed_connector_row", lambda *_a: (None, "conn-1", {}, "nc-1", "freshservice"))
    monkeypatch.setattr(desk, "scoped_connection", lambda *_a, **_k: state["connection"]())
    state["connection"] = dict
    ctx = SimpleNamespace(client=object(), org_id="org-1", settings=object())
    return clock, state, ctx


def _admit(ctx):
    desk.admit_write_before_dispatch(ctx, ACTION, {}, desk.MANAGED_SERVICE_DESK_TOOL_EXECUTORS[ACTION])


def test_a_free_token_is_admitted_without_waiting(world):
    clock, state, ctx = world
    state["free_at"] = clock.now
    _admit(ctx)
    assert clock.sleeps == [] and state["attempts"] == 1 and state["admitted"] == [("org-1", "freshservice", "freshservice", "conn-1")]


def test_admission_waits_for_the_refill_then_takes_one_token(world):
    clock, state, ctx = world
    state["free_at"] = clock.now + 1.0  # refill 1/s after the sealed read took the only token
    _admit(ctx)
    assert clock.sleeps == [1.0] and state["attempts"] == 2 and len(state["admitted"]) == 1


def test_a_throttle_that_never_frees_refuses_within_the_window(world):
    clock, state, ctx = world
    start = clock.now
    with pytest.raises(RateLimitError):
        _admit(ctx)
    assert sum(clock.sleeps) <= desk.ADMISSION_MAX_WAIT_S and clock.now - start <= desk.ADMISSION_MAX_WAIT_S
    assert state["admitted"] == []  # nothing admitted, so nothing is committed or sent


def test_no_wait_window_refuses_at_once(world, monkeypatch):
    clock, state, ctx = world
    monkeypatch.setattr(desk, "ADMISSION_MAX_WAIT_S", 0.0)
    state["free_at"] = clock.now + 1.0
    with pytest.raises(RateLimitError):
        _admit(ctx)
    assert clock.sleeps == [] and state["attempts"] == 1


def test_another_executor_is_never_admitted_or_delayed(world):
    clock, state, ctx = world
    desk.admit_write_before_dispatch(ctx, ACTION, {}, object())
    assert state["attempts"] == 0 and clock.sleeps == []


@pytest.mark.parametrize("refills", [True, False])
def test_forecast_write_admission_uses_the_real_executors_token_before_dispatch(monkeypatch, refills):
    from app.connectors import rate_limit
    from app.services import tool_service

    clock = _Clock()
    events = []
    ctx = SimpleNamespace(client=object(), org_id="org-forecast", step_type="invoke_tool", connector_id="decoy")

    def consume(_client, org_id, step_type, vendor, connector_id):
        assert (org_id, step_type, vendor, connector_id) == ("org-forecast", "invoke_tool", "hubspot", "resolved")
        if not refills or clock.now < 101:
            raise RateLimitError("Rate limit exceeded")
        events.append("token")

    monkeypatch.setattr(rate_limit, "_consume", consume)
    monkeypatch.setattr(desk, "_clock", clock)
    monkeypatch.setattr(desk, "_sleep", clock.sleep)
    monkeypatch.setattr(desk, "connector_capacity", lambda _: (1, 1.0))
    action = "hubspot.deals.update"
    params = {"connector_id": "resolved"}
    executor = tool_service._exec_hubspot_deals_update

    def dispatch():
        desk.admit_write_before_dispatch(ctx, action, params, executor)
        events.append("commit")
        tool_service._enforce_tool_rate_limit(ctx, "hubspot", "resolved")

    if refills:
        dispatch()
        assert events == ["token", "commit"]
        assert clock.sleeps == [1.0]
    else:
        with pytest.raises(RateLimitError):
            dispatch()
        assert not events
        assert clock.now == 103


# --- every governed run write, not only the managed service desk (#638 Nexus 7681501626) ----------

def test_a_hubspot_write_is_admitted_on_its_resolved_connector_under_the_executors_key(world):
    clock, state, _ctx = world
    state["free_at"] = clock.now + 1.0
    ctx = SimpleNamespace(client=object(), org_id="org-1", step_type="invoke_tool", connector_id=None)
    from app.services import tool_service

    desk.admit_write_before_dispatch(ctx, "hubspot.deals.update", {"connector_id": "conn-h"},
                                     tool_service._exec_hubspot_deals_update)
    assert clock.sleeps == [1.0]
    assert state["admitted"] == [("org-1", "invoke_tool", "hubspot", "conn-h")]  # = _enforce_tool_rate_limit's key


def test_a_write_falls_back_to_the_context_connector_and_the_vendor_step_type(world):
    clock, state, _ctx = world
    state["free_at"] = clock.now
    ctx = SimpleNamespace(client=object(), org_id="org-1", step_type=None, connector_id="conn-ctx")
    executor = lambda c, p: None
    executor.__module__ = "app.services.tool_service"
    desk.admit_write_before_dispatch(ctx, "salesforce.opportunities.update", {}, executor)
    assert state["admitted"] == [("org-1", "salesforce", "salesforce", "conn-ctx")]


@pytest.mark.parametrize("action,params", [
    ("hubspot.deals.update", {"connector_id": "c"}),   # an executor outside the module map (e.g. private runtime)
    ("hubspot.deals.update", {}),                        # no resolved connector
])
def test_other_writes_are_not_admitted_or_delayed(world, action, params):
    clock, state, _ctx = world
    ctx = SimpleNamespace(client=object(), org_id="org-1", step_type=None, connector_id=None)
    executor = object() if params else __import__("app.services.tool_service", fromlist=["x"])._exec_hubspot_deals_update
    desk.admit_write_before_dispatch(ctx, action, params, executor)
    assert state["attempts"] == 0 and clock.sleeps == [] and state["admitted"] == []


@pytest.mark.parametrize("lost,code", [
    (lambda: (_ for _ in ()).throw(httpx.ConnectError("down")), "connector_unavailable"),
    (lambda: {"errors": ["refused"]}, "auth_expired"),
])
def test_a_connection_already_lost_is_refused_before_the_write_is_committed(world, lost, code):
    """After the commit, the executor's own lookup failing would leave a write that was never sent as unconfirmed."""
    clock, state, ctx = world
    state.update(free_at=clock.now, connection=lost)
    with pytest.raises(ToolError) as refused:
        _admit(ctx)
    assert refused.value.code == code and state["attempts"] == 0 and state["admitted"] == []
