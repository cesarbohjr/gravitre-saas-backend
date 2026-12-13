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
    _fingerprint,
    gate_seal_allows,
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


def _block(action: str, params: dict, seals=(_SEAL,)):
    definition = {"steps": [{"id": "update-deal", "type": "invoke_tool",
                             "config": {"action": "capability.crm.deal.update",
                                        "param_sources": {"deal_id": {"from_step": "analyze", "path": ["selection", "deal_id"]}}}}]}
    from app.services.workflow_approval_scope import seal_approval_scope

    scope = {**seal_approval_scope(definition), GATE_SEALS_KEY: list(seals)}
    run_params = {APPROVAL_SCOPE_KEY: scope}
    return block_invoke_by_approval_scope(invoke_action=action, run_row={"required_approvals": 1, "parameters": run_params},
                                          run_parameters=run_params, definition=definition, invoke_params=params)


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
    assert not gate_seal_allows({GATE_SEALS_KEY: [forged]}, "hubspot.deals.update", _dispatch())


def test_seal_for_node_needs_exactly_one_seal():
    scope = {GATE_SEALS_KEY: [_SEAL, {**_SEAL}]}
    assert seal_for_node({APPROVAL_SCOPE_KEY: scope}, "update-deal") is None
    assert seal_for_node({APPROVAL_SCOPE_KEY: {GATE_SEALS_KEY: [_SEAL]}}, "update-deal") == _SEAL
    assert seal_for_node({}, "update-deal") is None


def test_run_creation_scope_carries_no_gate_seals():
    """A seal planted in run parameters is replaced when the run's scope is sealed from its definition."""
    from app.services.workflow_approval_scope import seal_approval_scope

    assert GATE_SEALS_KEY not in seal_approval_scope({"steps": [], GATE_SEALS_KEY: [_SEAL]})
