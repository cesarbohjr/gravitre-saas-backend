"""O1: the ACTIONED bridge stamps the attested recommendation, or records none.

The database read (``observed_recommendation_for_receipt``) is proven in
``tests/db/test_objective_actioned_observed_recommendation_pg.py``. These tests
pin the bridge: it asks only for a durable receipt, writes the ledger column
only with a bounded value, and never drops the ACTIONED row because the read
failed.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.plays.outcomes import BusinessResultStatus, PlayBusinessResult
from app.services import execution_outcome as eo

RECEIPT = {"receiptId": "11111111-1111-4111-8111-111111111111", "runId": "r", "action": "a"}


class _Client:
    def __init__(self, data=None, error=None):
        self.data, self.error, self.calls = data, error, []

    def rpc(self, name, args):
        self.calls.append((name, args))
        if self.error:
            raise self.error
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=self.data))


@pytest.mark.parametrize("data,expected", [
    ("rec-1", "rec-1"),
    ([{"observed_recommendation_for_receipt": "rec-1"}], "rec-1"),
    (None, None),
    ("", None),
    ("   ", None),
    ("x" * 121, None),
    (["rec-1", "rec-2"], None),
    (7, None),
])
def test_read_value_is_bounded(data, expected):
    client = _Client(data)
    assert eo._observed_recommendation(client, "org", "run", RECEIPT) == expected
    assert client.calls == [("observed_recommendation_for_receipt",
                             {"p_org_id": "org", "p_run_id": "run", "p_receipt_id": RECEIPT["receiptId"]})]


@pytest.mark.parametrize("receipt", [None, {}, {"receiptId": "not-a-uuid"}, "receipt"])
def test_no_durable_receipt_asks_nothing(receipt):
    client = _Client("rec-1")
    assert eo._observed_recommendation(client, "org", "run", receipt) is None
    assert client.calls == []


def test_a_failed_read_records_no_recommendation():
    assert eo._observed_recommendation(_Client(error=RuntimeError("down")), "org", "run", RECEIPT) is None


def _result(**kw):
    return PlayBusinessResult(org_id="o", play_key="p", play_version="1", outcome_type="action_execution",
                              status=BusinessResultStatus.ACTIONED, **kw)


def test_storage_row_carries_the_column_only_when_known():
    assert _result(recommendation_id="rec-1").to_storage_row()["recommendation_id"] == "rec-1"
    assert "recommendation_id" not in _result().to_storage_row()
