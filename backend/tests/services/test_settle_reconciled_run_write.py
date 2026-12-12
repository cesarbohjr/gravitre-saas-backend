"""settle_reconciled_run_write: only one committed, uncertain receipt of this run is ever settled."""
from types import SimpleNamespace

import pytest

from app.services.write_invoke_idempotency import settle_reconciled_run_write

ORG, RUN, OTHER = "org-1", "run-1", "run-2"
ACTION = "freshservice.tickets.update_status"


def _row(**over):
    row = {"idempotency_key": "k1", "org_id": ORG, "status": "uncertain", "claim_generation": 2,
           "dispatch_claim_generation": 2, "dispatch_committed_at": "2026-12-12T00:00:00Z",
           "authority_run_id": RUN, "invoke_action": ACTION}
    row.update(over)
    return row


class _Client:
    def __init__(self, rows, rpc_data=None, rpc_error=False):
        self.rows, self.rpc_data, self.rpc_error, self.calls = rows, rpc_data, rpc_error, []

    def table(self, _name):
        query = SimpleNamespace()
        query.select = lambda *_: query
        query.eq = lambda *_: query
        query.execute = lambda: SimpleNamespace(data=self.rows)
        return query

    def rpc(self, name, args):
        self.calls.append((name, args))
        if self.rpc_error:
            raise RuntimeError("ledger unavailable")
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=self.rpc_data))


SETTLED = {"outcome": "reconciled", "status": "completed"}


def test_one_committed_uncertain_receipt_is_settled_with_a_replayable_result():
    client = _Client([_row()], SETTLED)
    assert settle_reconciled_run_write(client, org_id=ORG, run_id=RUN, invoke_action=ACTION,
                                       evidence={"read_action": "freshservice.tickets.get"}) == "settled"
    (name, args), = client.calls
    assert name == "reconcile_write_invoke_idempotency"
    assert (args["p_key"], args["p_status"]) == ("k1", "completed")
    assert args["p_result"]["success"] is True and args["p_result"]["action"] == ACTION
    assert args["p_result"]["settlement"] == "reconciliation"


@pytest.mark.parametrize("rows", [
    [],
    [_row(dispatch_committed_at=None)],          # never crossed the dispatch fence
    [_row(dispatch_claim_generation=1)],         # committed by an older, reclaimed generation
    [_row(dispatch_claim_generation=None)],
    [_row(status="completed")],
    [_row(status="in_progress")],
    [_row(authority_run_id=OTHER)],
    [_row(org_id="org-2")],
    [_row(), _row(idempotency_key="k2")],        # ambiguous: never guess between receipts
])
def test_anything_else_is_left_untouched(rows):
    client = _Client(rows, SETTLED)
    assert settle_reconciled_run_write(client, org_id=ORG, run_id=RUN, invoke_action=ACTION, evidence={}) == "no_receipt"
    assert client.calls == []


def test_missing_run_or_unconfirmed_transition_is_not_settled():
    assert settle_reconciled_run_write(_Client([_row()], SETTLED), org_id=ORG, run_id=None,
                                       invoke_action=ACTION, evidence={}) == "no_receipt"
    assert settle_reconciled_run_write(_Client([_row()], {"outcome": "rejected"}), org_id=ORG, run_id=RUN,
                                       invoke_action=ACTION, evidence={}) == "unconfirmed"
    assert settle_reconciled_run_write(_Client([_row()], rpc_error=True), org_id=ORG, run_id=RUN,
                                       invoke_action=ACTION, evidence={}) == "unconfirmed"
