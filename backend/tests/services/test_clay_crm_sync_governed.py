"""A governed clay.crm.sync: bound CRM destination, every CRM request admitted before the commit.

Nexus ruling on Core #638 7684202908:
* in a governed run the CRM connector and target must be the Clay connector's configured ones or
  ones the run's sealed approval binds; another same-org CRM named in params is refused;
* every record that would be sent is admitted under the CRM connector's key before the dispatch
  commits, all-or-nothing, capped at a maximum batch; the executor sends at most that many and
  meters nothing mid-sync.

Synthetic: the CRM is a recorder, nothing leaves the process.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.connectors import rate_limit
from app.connectors.rate_limit import RateLimitError
from app.services import clay_tools
from app.services import managed_service_desk_tools as desk
from app.services.tool_types import ToolValidationError

CONFIG = {"crm_connector_id": "crm-A", "crm_sync_target": "hubspot"}


def _records(n: int) -> list[dict]:
    return [{"email": f"lead{i}@example.test", "first_name": f"L{i}"} for i in range(n)]


def _ctx():
    return SimpleNamespace(client=object(), org_id="org-1", connector_id="clay-1", step_type="invoke_tool",
                           environment_name="default", run_id="run-1", step_id="sync",
                           settings=SimpleNamespace(disable_connectors=False))


@pytest.fixture
def crm(monkeypatch):
    """The Clay connector and its CRM, and a recorder of every CRM request and every token taken."""
    sent: list[dict] = []
    tokens: list[tuple] = []
    monkeypatch.setattr(clay_tools, "resolve_clay_connector", lambda *a, **k: ("clay-1", "key", dict(CONFIG)))
    monkeypatch.setattr(clay_tools, "_session", lambda ctx, params: ("clay-1", "key", dict(CONFIG)))
    monkeypatch.setattr(clay_tools, "get_connector", lambda _c, _o, cid, **k: {"id": cid})
    monkeypatch.setattr(clay_tools, "ensure_hubspot_access_token", lambda *a, **k: ("token", None))
    monkeypatch.setattr(clay_tools, "hubspot_create_contact",
                        lambda _t, props: sent.append(props) or {"id": f"h{len(sent)}"})
    monkeypatch.setattr(clay_tools, "_crm_destination_bound_by_approval", lambda *a, **k: False)
    from app.services import canvas_write_gate

    # run-1 is a governed run: its writes need approval scope.
    monkeypatch.setattr(canvas_write_gate, "load_run_for_write_gate",
                        lambda *a, **k: {"required_approvals": 1, "parameters": {}})

    def take(_ctx, step_type, connector_type, connector_id):
        tokens.append((step_type, connector_type, connector_id))

    rate_limit.clear_connector_admission()
    yield SimpleNamespace(sent=sent, tokens=tokens, take=take)
    rate_limit.clear_connector_admission()


def _governed_sync(crm, params: dict, take=None):
    """Admission before the commit, then the executor, as one governed dispatch."""
    ctx = _ctx()
    clay_tools.admit_crm_sync_before_dispatch(ctx, params, take or crm.take)
    return clay_tools._exec_crm_sync(ctx, params)


def test_an_admitted_batch_sends_exactly_n_on_the_crm_key(crm):
    result = _governed_sync(crm, {"records": _records(3)})
    assert len(crm.sent) == 3
    assert crm.tokens == [("invoke_tool", "hubspot", "crm-A")] * 3
    assert result.success and result.data["crm_connector_id"] == "crm-A"


def test_an_over_limit_batch_sends_no_crm_request_and_takes_no_token(crm):
    with pytest.raises(ToolValidationError) as exc:
        clay_tools.admit_crm_sync_before_dispatch(_ctx(), {"records": _records(clay_tools.CLAY_CRM_SYNC_MAX_BATCH + 1)},
                                                  crm.take)
    assert exc.value.code == "clay_crm_batch_too_large"
    assert crm.sent == [] and crm.tokens == []


@pytest.mark.parametrize("params", [
    {"crm_connector_id": "crm-B"},          # another same-org CRM connector
    {"crmConnectorId": "crm-B"},
    {"crm": "salesforce"},                  # another CRM target on the configured connector
])
def test_a_crm_named_in_params_in_a_governed_run_is_refused(crm, params):
    with pytest.raises(ToolValidationError) as exc:
        _governed_sync(crm, {"records": _records(2), **params})
    assert exc.value.code == "clay_crm_destination_unbound"
    assert crm.sent == [] and crm.tokens == []


def test_a_crm_the_approval_binds_is_allowed(crm, monkeypatch):
    monkeypatch.setattr(clay_tools, "_crm_destination_bound_by_approval", lambda *a, **k: True)
    _governed_sync(crm, {"records": _records(2), "crm_connector_id": "crm-B"})
    assert len(crm.sent) == 2 and crm.tokens == [("invoke_tool", "hubspot", "crm-B")] * 2


def test_without_a_configured_crm_only_an_approval_bound_one_is_used(crm, monkeypatch):
    monkeypatch.setattr(clay_tools, "resolve_clay_connector", lambda *a, **k: ("clay-1", "key", {}))
    with pytest.raises(ToolValidationError):
        _governed_sync(crm, {"records": _records(1), "crm_connector_id": "crm-B"})
    assert crm.sent == []


def test_a_token_not_granted_refuses_the_whole_sync(crm):
    granted: list = []

    def second_declines(ctx, step_type, connector_type, connector_id):
        if granted:
            raise RateLimitError("Rate limit exceeded")
        granted.append(connector_id)

    with pytest.raises(RateLimitError):
        clay_tools.admit_crm_sync_before_dispatch(_ctx(), {"records": _records(3)}, second_declines)
    assert crm.sent == [] and rate_limit.crm_sync_admission() is None


def test_knockout_the_executor_never_sends_more_than_or_elsewhere_than_admitted(crm):
    """If the arguments the executor sees differ from what was admitted, nothing is sent."""
    ctx = _ctx()
    clay_tools.admit_crm_sync_before_dispatch(ctx, {"records": _records(2)}, crm.take)
    with pytest.raises(ToolValidationError) as exc:
        clay_tools._exec_crm_sync(ctx, {"records": _records(3)})
    assert exc.value.code == "clay_crm_admission_mismatch" and crm.sent == []

    clay_tools.admit_crm_sync_before_dispatch(ctx, {"records": _records(2)}, crm.take)
    rate_limit.note_crm_sync_admitted("hubspot", "crm-other", 2)  # admitted for another destination
    with pytest.raises(ToolValidationError):
        clay_tools._exec_crm_sync(ctx, {"records": _records(2)})
    assert crm.sent == []


def test_per_record_failures_are_an_honest_partial_with_no_retry(crm, monkeypatch):
    calls: list = []

    def flaky(_t, props):
        calls.append(props)
        if len(calls) == 2:
            raise clay_tools.HubSpotAPIError("boom", status_code=500)
        return {"id": f"h{len(calls)}"}

    monkeypatch.setattr(clay_tools, "hubspot_create_contact", flaky)
    result = _governed_sync(crm, {"records": _records(3)})
    assert len(calls) == 3 and not result.success and len(result.data["errors"]) == 1


def test_the_dispatch_boundary_admits_clay_then_every_crm_request(crm, monkeypatch):
    """Through ``admit_write_before_dispatch``: the Clay token is noted for the executor, then one
    CRM token per record is taken under the CRM key, before the commit."""
    taken: list[tuple] = []
    monkeypatch.setattr(desk, "enforce_rate_limit",
                        lambda _c, _o, step_type, vendor, cid: taken.append((step_type, vendor, cid)))
    executor = clay_tools.CLAY_TOOL_EXECUTORS["clay.crm.sync"]
    desk.admit_write_before_dispatch(_ctx(), "clay.crm.sync", {"connector_id": "clay-1", "records": _records(2)},
                                     executor)
    assert taken == [("clay", "clay", "clay-1"), ("invoke_tool", "hubspot", "crm-A"), ("invoke_tool", "hubspot", "crm-A")]
    assert rate_limit.crm_sync_admission() == ("hubspot", "crm-A", 2)


def test_a_governed_run_without_an_admission_sends_nothing(crm):
    """Nexus change on c92bcbd68: the executor never falls back to the ungoverned path in a governed run."""
    with pytest.raises(ToolValidationError) as exc:
        clay_tools._exec_crm_sync(_ctx(), {"records": _records(2), "crm_connector_id": "crm-B"})
    assert exc.value.code == "clay_crm_not_admitted" and crm.sent == [] and crm.tokens == []


def test_a_run_that_cannot_be_read_without_an_admission_sends_nothing(crm, monkeypatch):
    from app.services import canvas_write_gate

    def boom(*_a, **_k):
        raise RuntimeError("db down")

    monkeypatch.setattr(canvas_write_gate, "load_run_for_write_gate", boom)
    with pytest.raises(ToolValidationError) as exc:
        clay_tools._exec_crm_sync(_ctx(), {"records": _records(2)})
    assert exc.value.code == "clay_crm_not_admitted" and crm.sent == []


@pytest.mark.parametrize("run", ["no_run", "no_approval_scope"])
def test_outside_a_governed_dispatch_the_sync_is_unchanged(crm, monkeypatch, run):
    from app.services import canvas_write_gate

    ctx = _ctx()
    if run == "no_run":
        ctx.run_id = None
    else:
        monkeypatch.setattr(canvas_write_gate, "load_run_for_write_gate",
                            lambda *a, **k: {"required_approvals": 0, "parameters": {}})
    result = clay_tools._exec_crm_sync(ctx, {"records": _records(2), "crm_connector_id": "crm-B"})
    assert len(crm.sent) == 2 and result.data["crm_connector_id"] == "crm-B" and crm.tokens == []


def _run_with_scope(fingerprint: str | None, required: int = 1) -> dict:
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY

    targets = [] if fingerprint is None else [{"invoke_action": "clay.crm.sync", "fingerprint": fingerprint}]
    return {"required_approvals": required, "parameters": {APPROVAL_SCOPE_KEY: {"allowed_write_targets": targets}}}


@pytest.mark.parametrize(("sealed", "required", "bound"), [
    ("exact", 1, True),          # the reviewed arguments, CRM id included, are sealed
    ("other", 1, False),         # a sealed target for other arguments
    ("__UNSEALED__", 1, False),  # a dynamic binding sealed nothing
    (None, 1, False),
    ("exact", 0, False),         # no approval required: nothing is bound by an approval
])
def test_approval_binding_needs_these_exact_arguments_sealed(monkeypatch, sealed, required, bound):
    from app.services import canvas_write_gate
    from app.services.write_approval_fingerprints import write_target_fingerprint

    params = {"records": _records(1), "crm_connector_id": "crm-B"}
    exact = write_target_fingerprint(invoke_action="clay.crm.sync", payload={**params, "connector_id": "clay-1"})
    other = write_target_fingerprint(invoke_action="clay.crm.sync",
                                     payload={**params, "crm_connector_id": "crm-A", "connector_id": "clay-1"})
    fingerprint = {"exact": exact, "other": other}.get(sealed, sealed)
    monkeypatch.setattr(canvas_write_gate, "load_run_for_write_gate",
                        lambda *a, **k: _run_with_scope(fingerprint, required))
    assert clay_tools._crm_destination_bound_by_approval(_ctx(), params, "clay-1") is bound


def test_an_unreadable_approval_binds_nothing(monkeypatch):
    from app.services import canvas_write_gate

    def boom(*_a, **_k):
        raise RuntimeError("db down")

    monkeypatch.setattr(canvas_write_gate, "load_run_for_write_gate", boom)
    assert clay_tools._crm_destination_bound_by_approval(_ctx(), {"crm_connector_id": "crm-B"}, "clay-1") is False
