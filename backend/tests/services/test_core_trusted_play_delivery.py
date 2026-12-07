from types import SimpleNamespace as NS
from unittest.mock import Mock, call

import pytest

from app.services import core_trusted_play_delivery as delivery
from app.services import nexus_trusted_outcome_recorder as recorder


ORG = "00000000-0000-0000-0000-000000000001"
TEST_ENV = "00000000-0000-0000-0000-000000000002"
RUN = "00000000-0000-0000-0000-000000000004"
RECEIPT = "00000000-0000-0000-0000-000000000008"
OUTCOME = "00000000-0000-0000-0000-000000000009"


def settings(**overrides):
    return NS(**({
        "app_env": "test", "supabase_url": "http://127.0.0.1:54321",
        "core_trusted_play_delivery_enabled": True, "disable_connectors": True,
        "domain_adaptive_learning_enabled": False, "outcome_learning_handler_enabled": False,
        "nexus_durable_core_handoff_enabled": False, "core_partial_play_step_outcomes_enabled": False,
    } | overrides))


def event(status="completed"):
    return {"aggregate_type": "workflow_run", "org_id": ORG, "aggregate_id": RUN,
            "payload": {"status": status, "receipt_id": OUTCOME, "environment": "production"}}


@pytest.mark.parametrize("override", [
    {"app_env": "production"}, {"disable_connectors": False},
    {"supabase_url": "https://gravitre.example.invalid"}, {"supabase_url": "http://127.0.0.1:1234@outside.invalid"},
    {"supabase_url": "http://127.0.0.1:1234/api"}, {"outcome_learning_handler_enabled": True},
    {"domain_adaptive_learning_enabled": True}, {"nexus_durable_core_handoff_enabled": True},
    {"core_partial_play_step_outcomes_enabled": True}, {"core_trusted_play_delivery_enabled": False},
])
def test_fixture_gate(override):
    assert delivery.eligible(settings())
    assert not delivery.eligible(settings(**override))


def test_relay_uses_persisted_identity_and_never_uses_the_payload_receipt(monkeypatch):
    client = Mock()
    item = {"receiptId": RECEIPT, "action": "hubspot.contacts.create", "candidates": [{"recipe_key": "test"}]}
    prepare = Mock(return_value=item)
    monkeypatch.setattr(recorder, "prepare_trusted_play_action", prepare)
    plan = {"environmentId": TEST_ENV, "receipts": [RECEIPT]}

    def request(name, _params):
        return NS(execute=lambda: NS(data=plan if name == "read_core_offline_play_delivery" else {RECEIPT: OUTCOME}))

    client.rpc.side_effect = request
    delivery.deliver(client, event("partial_success"), settings=settings())
    prepare.assert_not_called()
    client.rpc.assert_not_called()
    delivery.deliver(client, event(), settings=settings())
    assert client.rpc.call_args_list == [
        call("read_core_offline_play_delivery", {"p_org": ORG, "p_run": RUN}),
        call("record_core_offline_play_delivery", {
            "p_org": ORG, "p_run": RUN, "p_environment_id": TEST_ENV, "p_items": [item],
        }),
    ]
    prepare.assert_called_once_with(client, org_id=ORG, receipt_id=RECEIPT)


def test_relay_never_starts_a_partially_valid_receipt_set(monkeypatch):
    client = Mock()
    response = client.rpc.return_value.execute.return_value
    prepare = Mock()
    monkeypatch.setattr(recorder, "prepare_trusted_play_action", prepare)
    for receipts in ([RECEIPT, RECEIPT], []):
        response.data = {"environmentId": TEST_ENV, "receipts": receipts}
        with pytest.raises(RuntimeError):
            delivery.deliver(client, event(), settings=settings())
    response.data = {"environmentId": TEST_ENV, "receipts": [RECEIPT, "bogus"]}
    with pytest.raises(ValueError):
        delivery.deliver(client, event(), settings=settings())
    prepare.assert_not_called()
    prepare.side_effect = [{"receiptId": RECEIPT}, None]
    response.data = {"environmentId": TEST_ENV, "receipts": [RECEIPT, OUTCOME]}
    client.rpc.reset_mock()
    with pytest.raises(RuntimeError, match="canonical Play recipe"):
        delivery.deliver(client, event(), settings=settings())
    client.rpc.assert_called_once_with("read_core_offline_play_delivery", {"p_org": ORG, "p_run": RUN})


def test_elected_receipt_writer_never_falls_back_if_reservation_or_ready_mark_is_missing(monkeypatch):
    from app.services.execution_outcome import ExecutionOutcomeEvent, _record_play_actioned_result

    client = Mock()
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [{
        "parameters": {delivery.MODE_KEY: delivery.MODE, "play": {"key": "fixture"}},
    }]
    legacy = Mock(side_effect=AssertionError("elected receipt path fell through to legacy writes"))
    monkeypatch.setattr("app.services.execution_outcome._play_writes", legacy)
    result = _record_play_actioned_result(
        client, ExecutionOutcomeEvent(org_id=ORG, run_id=RUN, source="api", status="completed"),
        "completed", "2026-12-06T00:00:00+00:00",
    )
    assert result is False
    legacy.assert_not_called()
    assert client.table.call_args_list == [call("workflow_runs")]
