"""#638 option (a): F1b admits a gate-sealed write only with exactly the sealed arguments.

The seal names the capability the step wrote through; the dispatch arrives as the concrete
provider action plus routing keys. Only a registered binding of the sealed capability, with
the sealed record and values, passes. Anything else falls through to the definition checks,
which refuse an unsealed write as before.
"""
from __future__ import annotations

import pytest

from app.services.gate_write_seal import (
    GATE_SEALS_KEY,
    SEAL_SPENT_KEY,
    _fingerprint,
    gate_seal_is_current,
    matching_gate_seal,
    seal_for_node,
)
from app.services.workflow_approval_scope import (
    APPROVAL_SCOPE_KEY,
    block_invoke_by_approval_scope,
)

_ARGS = {"deal_id": "D-7", "properties": {"hs_next_step": "Call"}, "_capability_fallback": True}
_SEAL = {"node_id": "update-deal", "gate_node_id": "approve", "invoke_action": "capability.crm.deal.update",
         "arguments": _ARGS, "fingerprint": _fingerprint("capability.crm.deal.update", _ARGS)}
# The definition scope names the capability; a concrete provider action fails its action check
# (mismatch) before the argument check (unsealed). Either is a refusal.
_REFUSED = {"approval_scope_mismatch", "approval_scope_args_unsealed"}
_ROUTING = {"_capability_resolved_from": "crm.deal.update", "_capability_resolved_vendor": "hubspot",
            "connector_id": "conn-1"}


def _dispatch(**overrides):
    args = {k: v for k, v in _ARGS.items() if k != "_capability_fallback"}
    return {**args, **_ROUTING, **overrides}


_DEFINITION = {"steps": [
    {"id": "update-deal", "type": "invoke_tool",
     "config": {"action": "capability.crm.deal.update",
                "param_sources": {"deal_id": {"from_step": "analyze", "path": ["selection", "deal_id"]}}}},
    {"id": "other-update", "type": "invoke_tool",
     "config": {"action": "capability.crm.deal.update",
                "param_sources": {"deal_id": {"from_step": "analyze", "path": ["selection", "deal_id"]}}}},
]}


def _block(action: str, params: dict, seals=(_SEAL,), *, step_id="update-deal", backed=lambda _s: True,
           definition=None):
    from app.services.workflow_approval_scope import seal_approval_scope

    definition = definition or _DEFINITION
    scope = {**seal_approval_scope(definition), GATE_SEALS_KEY: list(seals)}
    run_params = {APPROVAL_SCOPE_KEY: scope}
    return block_invoke_by_approval_scope(invoke_action=action, run_row={"required_approvals": 1, "parameters": run_params},
                                          run_parameters=run_params, definition=definition, invoke_params=params,
                                          step_id=step_id, seal_backed=backed)


def test_the_exact_sealed_write_passes_as_the_resolved_provider_action():
    assert _block("hubspot.deals.update", _dispatch()) is None


@pytest.mark.parametrize("vendor_action", ["salesforce.opportunities.update", "pipedrive.deals.update"])
def test_a_fallback_provider_of_the_same_capability_passes(vendor_action):
    assert _block(vendor_action, _dispatch(_capability_resolved_vendor=vendor_action.split(".")[0])) is None


@pytest.mark.parametrize("params", [
    _dispatch(deal_id="D-9"),                                    # another record
    _dispatch(properties={"hs_next_step": "Close lost"}),        # other values
    _dispatch(amount=1),                                         # an extra field
    {k: v for k, v in _dispatch().items() if k != "properties"},  # a field dropped
])
def test_anything_but_the_sealed_arguments_is_refused(params):
    assert _block("hubspot.deals.update", params)["error_code"] in _REFUSED


def test_an_action_outside_the_sealed_capability_is_refused():
    # Same arguments, claimed to come from the sealed capability, but not one of its bindings.
    assert _block("hubspot.contacts.create", _dispatch()) is not None
    # A binding of another capability cannot borrow the seal either.
    assert _block("hubspot.notes.create", _dispatch(_capability_resolved_from="crm.task.create")) is not None


def test_without_a_gate_seal_the_definition_checks_still_refuse():
    assert _block("hubspot.deals.update", _dispatch(), seals=())["error_code"] in _REFUSED


def test_a_seal_with_a_forged_fingerprint_matches_nothing():
    forged = {**_SEAL, "fingerprint": _fingerprint("capability.crm.deal.update", {"deal_id": "D-9"})}
    assert matching_gate_seal({GATE_SEALS_KEY: [forged]}, "hubspot.deals.update", _dispatch(), "update-deal") is None


# --- Nexus HOLD (7675884219) ----------------------------------------------------------

def test_a_seal_not_on_the_settled_gate_decision_is_refused():
    """Finding 1: a seal merged into run parameters by any other path is never trusted."""
    assert _block("hubspot.deals.update", _dispatch(), backed=lambda _s: False)["error_code"] == \
        "approval_scope_seal_unverified"


def test_callers_without_a_provenance_check_never_use_a_seal():
    """Agent ReAct calls pass no seal check, so the same approved arguments are refused there."""
    assert _block("hubspot.deals.update", _dispatch(), backed=None)["error_code"] in _REFUSED
    assert _block("hubspot.deals.update", _dispatch(), step_id=None)["error_code"] in _REFUSED


def test_a_seal_covers_only_its_own_write_step():
    """Finding 5: another node in the same run with the same arguments cannot borrow it."""
    assert _block("hubspot.deals.update", _dispatch(), step_id="other-update")["error_code"] in _REFUSED


def test_a_seal_never_widens_the_definition_allowlist():
    """Finding 2: a seal for an action the definition does not allow is refused."""
    args = {"contact_id": "C-1"}
    planted = {"node_id": "update-deal", "gate_node_id": "approve", "invoke_action": "capability.crm.contact.create",
               "arguments": args, "fingerprint": _fingerprint("capability.crm.contact.create", args)}
    params = {**args, "_capability_resolved_from": "crm.contact.create", "_capability_resolved_vendor": "hubspot"}
    assert _block("hubspot.contacts.create", params, seals=(planted,))["error_code"] == "approval_scope_mismatch"


def test_a_seal_must_name_the_definitions_own_write_at_that_step():
    definition = {"steps": [{"id": "update-deal", "type": "invoke_tool", "config": {"action": "hubspot.notes.create"}},
                            {"id": "x", "type": "invoke_tool", "config": {"action": "capability.crm.deal.update"}}]}
    assert _block("hubspot.deals.update", _dispatch(), definition=definition)["error_code"] == "approval_scope_mismatch"


class _Rows:
    """``workflow_steps`` as PostgREST serves it: filtered reads and a conditional update."""

    def __init__(self, rows):
        self.rows, self.filters, self.unset, self.patch = rows, {}, [], None

    def select(self, *_a):
        return self

    def update(self, patch):
        self.patch = patch
        return self

    def eq(self, key, value):
        self.filters[key] = value
        return self

    def is_(self, key, value):
        assert value == "null" and key.startswith("output_snapshot->>")
        self.unset.append(key.removeprefix("output_snapshot->>"))
        return self

    def limit(self, _n):
        return self

    def execute(self):
        held = lambda r, k: str((r.get("output_snapshot") or {}).get(k.split("->>")[1])) if "->>" in k else r.get(k)  # noqa: E731
        data = [r for r in self.rows if all(held(r, k) == v for k, v in self.filters.items())
                and all((r.get("output_snapshot") or {}).get(k) is None for k in self.unset)]
        if self.patch is not None:
            for r in data:
                r.update(self.patch)
        return type("R", (), {"data": data})()


def _client(rows):
    return type("C", (), {"table": lambda _self, _t: _Rows(rows)})()


def _decision_row(**over):
    shown = {k: v for k, v in _SEAL.items() if k != "gate_node_id"}
    row = {"id": f"gate-{over.get('step_index', 2)}", "org_id": "o", "run_id": "r", "step_id": "approve",
           "status": "completed", "step_index": 2,
           "output_snapshot": {"approved": True, "decision": "approved", "approval_context": {"proposed_writes": [shown]}}}
    row.update(over)
    return row


def _write_row(**over):
    return {"id": f"write-{over.get('step_index', 3)}", "org_id": "o", "run_id": "r", "step_id": "update-deal",
            "status": "running", "step_index": 3, **over}


def test_the_current_gate_decision_vouches_for_exactly_its_seal():
    assert gate_seal_is_current(_client([_decision_row(), _write_row()]), "o", "r", _SEAL)
    other = {**_SEAL, "arguments": {**_ARGS, "deal_id": "D-9"}}
    assert not gate_seal_is_current(_client([_decision_row()]), "o", "r", other)
    assert not gate_seal_is_current(_client([_decision_row(run_id="r2")]), "o", "r", _SEAL)  # another run
    assert not gate_seal_is_current(_client([_decision_row(org_id="o2")]), "o", "r", _SEAL)  # another org
    assert not gate_seal_is_current(_client([_decision_row(status="running")]), "o", "r", _SEAL)
    rejected = _decision_row(output_snapshot={"approved": False, "decision": "rejected",
                                              "approval_context": {"proposed_writes": [_SEAL]}})
    assert not gate_seal_is_current(_client([rejected]), "o", "r", _SEAL)
    assert not gate_seal_is_current(_client([]), "o", "r", _SEAL)


def test_a_later_decision_of_the_same_gate_supersedes_the_approval():
    """Nexus 7676533747 item 1: a reroute, then a rejection or skip of the gate, leaves the old seal stale."""
    later_reject = _decision_row(step_index=6, status="skipped",
                                 output_snapshot={"approved": False, "decision": "rejected"})
    assert not gate_seal_is_current(_client([_decision_row(), later_reject]), "o", "r", _SEAL)
    expired = _decision_row(step_index=6, output_snapshot={"approved": False, "decision": "expired"})
    assert not gate_seal_is_current(_client([_decision_row(), expired]), "o", "r", _SEAL)


def test_a_rerun_of_the_write_cannot_reuse_the_approval():
    """Item 1: after the write completed, re-running it (a route_upstream between gate and write)
    needs the gate approved again; a retry inside the running step is still that one write."""
    done = _write_row(status="completed")
    rerun = _write_row(step_index=5)
    assert not gate_seal_is_current(_client([_decision_row(), done, rerun]), "o", "r", _SEAL)


def test_approving_the_gate_again_admits_one_more_write():
    """The reverse case: a second approval of the same gate backs the write once more."""
    first_write = _write_row(status="completed")
    reapproved = _decision_row(step_index=6)
    assert gate_seal_is_current(_client([_decision_row(), first_write, reapproved, _write_row(step_index=7)]),
                                "o", "r", _SEAL)
    assert not gate_seal_is_current(
        _client([_decision_row(), first_write, reapproved, _write_row(step_index=7, status="completed")]),
        "o", "r", _SEAL)


@pytest.mark.parametrize("earlier", ["skipped", "failed", "running", "pending"])
def test_any_earlier_attempt_of_the_write_spends_the_approval(earlier):
    """Nexus 7676939960 N1: an on_failure=skip timeout (the provider may have applied it) or a
    failed attempt used the approval; a re-routed run of the write cannot dispatch on it again."""
    rows = [_decision_row(), _write_row(status=earlier), _write_row(step_index=5)]
    assert not gate_seal_is_current(_client(rows), "o", "r", _SEAL)


def test_the_approval_binds_to_its_first_attempt_and_a_retry_cannot_reuse_it():
    """N1, admin retry: ``retry_workflow_step`` deletes the write's row and runs a new one. The
    approval stays bound, on the decision row, to the attempt that first dispatched."""
    rows = [_decision_row(), _write_row()]
    assert gate_seal_is_current(_client(rows), "o", "r", _SEAL)
    assert rows[0]["output_snapshot"][SEAL_SPENT_KEY] == "write-3"
    assert gate_seal_is_current(_client(rows), "o", "r", _SEAL)  # the same attempt dispatching again
    rows[1] = _write_row(id="write-3-retry")  # the retry's new row, same index
    assert not gate_seal_is_current(_client(rows), "o", "r", _SEAL)


def test_without_a_running_attempt_or_an_unwritable_decision_row_nothing_is_admitted():
    assert not gate_seal_is_current(_client([_decision_row()]), "o", "r", _SEAL)
    assert not gate_seal_is_current(_client([_decision_row(), _write_row(id=None)]), "o", "r", _SEAL)
    assert not gate_seal_is_current(_client([_decision_row(id=None), _write_row()]), "o", "r", _SEAL)

    class Broken(_Rows):
        def update(self, _patch):
            raise RuntimeError("update refused")

    broken = type("C", (), {"table": lambda _self, _t: Broken([_decision_row(), _write_row()])})()
    assert not gate_seal_is_current(broken, "o", "r", _SEAL)


def test_malformed_approval_scope_cannot_be_replaced_by_new_seals():
    from unittest.mock import MagicMock
    from app.services.gate_write_seal import seal_gate_writes
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY
    client = MagicMock()
    with pytest.raises(ValueError, match="Approval scope"):
        seal_gate_writes(client, "run", {APPROVAL_SCOPE_KEY: ["malformed"]}, "gate", [])
    client.table.assert_not_called()


def test_an_approval_edit_cannot_set_the_approval_scope_or_what_the_gate_shows():
    """Finding 1 (and Nexus 16:36): ``approval_scope`` and ``approval_context`` are platform-owned."""
    from app.services.decision_queue_actions import _edit_run, _platform_owned

    assert _platform_owned(APPROVAL_SCOPE_KEY) and _platform_owned("approval_context")
    written: list[dict] = []

    class Table:
        def update(self, row):
            written.append(row)
            return self

        def eq(self, *_a):
            return self

        def execute(self):
            return type("R", (), {"data": [{"id": "r"}]})()

    client = type("C", (), {"table": lambda _s, _t: Table()})()
    stored = {"approval_scope": {"gate_sealed_writes": []}, "approval_context": {"proposed_writes": [1]}, "note": "a"}
    _edit_run(client, "o", {"id": "r", "parameters": stored},
              {"approval_scope": {"gate_sealed_writes": [_SEAL]}, "approval_context": {"proposed_writes": [2]}, "note": "b"})
    assert written == [{"parameters": {**stored, "note": "b"}}]


def test_seal_for_node_needs_exactly_one_seal():
    scope = {GATE_SEALS_KEY: [_SEAL, {**_SEAL}]}
    assert seal_for_node({APPROVAL_SCOPE_KEY: scope}, "update-deal") is None
    assert seal_for_node({APPROVAL_SCOPE_KEY: {GATE_SEALS_KEY: [_SEAL]}}, "update-deal") == _SEAL
    assert seal_for_node({}, "update-deal") is None


def test_run_creation_scope_carries_no_gate_seals():
    """A seal planted in run parameters is replaced when the run's scope is sealed from its definition."""
    from app.services.workflow_approval_scope import seal_approval_scope

    assert GATE_SEALS_KEY not in seal_approval_scope({"steps": [], GATE_SEALS_KEY: [_SEAL]})


def test_the_carried_state_check_sets_aside_only_the_spend_binding():
    """Nexus 7677396862: the binding is the seal's bookkeeping; every other part of the decision still counts."""
    from app.workflows.execution_engine_runtime import _same_json, _without_seal_binding

    decision = {"approved": True, "decision": "approved", "comment": None}
    bound = {**decision, SEAL_SPENT_KEY: "write-3"}
    assert _same_json(_without_seal_binding(decision), _without_seal_binding(bound))
    assert not _same_json(_without_seal_binding({**decision, "approved": False}), _without_seal_binding(bound))
    assert not _same_json(_without_seal_binding({**decision, "extra": 1}), _without_seal_binding(bound))
    assert _without_seal_binding("not a decision") == "not a decision"


def _three_writes():
    """One approval that showed three items' changes, and the step of each."""
    seals = [{**_SEAL, "node_id": f"item-{n}", "arguments": {**_ARGS, "deal_id": f"D-{n}"}} for n in range(3)]
    gate = _decision_row()
    gate["output_snapshot"]["approval_context"]["proposed_writes"] = [{k: v for k, v in s.items() if k != "gate_node_id"} for s in seals]
    return seals, gate, [_write_row(id=f"write-{n}", step_id=f"item-{n}", step_index=3 + n) for n in range(3)]


def test_an_approval_that_showed_several_writes_is_good_for_one_attempt_of_each():
    from app.workflows.execution_engine_runtime import _without_seal_binding

    seals, gate, writes = _three_writes()
    decision = dict(gate["output_snapshot"])
    for n in range(3):
        db = _client([gate, *writes[:n + 1]])
        assert gate_seal_is_current(db, "o", "r", seals[n])
        assert gate_seal_is_current(db, "o", "r", seals[n])  # The same attempt again.
        writes[n]["status"] = "completed"
    assert gate["output_snapshot"]["seals_spent_by"] == {"item-0": "write-0", "item-1": "write-1", "item-2": "write-2"}
    assert _without_seal_binding(gate["output_snapshot"]) == decision  # Nothing else of the decision changed.
    again = _write_row(id="write-1-retry", step_id="item-1", step_index=4)
    assert not gate_seal_is_current(_client([gate, writes[0], again, writes[2]]), "o", "r", seals[1])


def test_an_approval_spent_before_each_write_was_kept_apart_stays_spent():
    seals, gate, writes = _three_writes()
    gate["output_snapshot"][SEAL_SPENT_KEY] = "write-0"
    assert not gate_seal_is_current(_client([gate, {**writes[0], "status": "completed"}, writes[1]]), "o", "r", seals[1])


def test_a_write_the_approver_was_not_shown_is_refused_beside_ones_they_were():
    seals, gate, writes = _three_writes()
    gate["output_snapshot"]["approval_context"]["proposed_writes"].pop()
    assert not gate_seal_is_current(_client([gate, writes[2]]), "o", "r", seals[2])
