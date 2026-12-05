from types import SimpleNamespace as NS
from unittest.mock import Mock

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
    client.rpc.return_value.execute.return_value.data = {"environmentId": TEST_ENV, "receipts": [RECEIPT]}
    record = Mock(return_value=OUTCOME)
    monkeypatch.setattr(recorder, "record_trusted_play_action", record)
    delivery.deliver(client, event("partial_success"), settings=settings())
    record.assert_not_called()
    client.rpc.assert_not_called()
    delivery.deliver(client, event(), settings=settings())
    client.rpc.assert_called_once_with("read_core_offline_play_delivery", {"p_org": ORG, "p_run": RUN})
    record.assert_called_once_with(client, org_id=ORG, environment_id=TEST_ENV,
                                   environment="synthetic", receipt_id=RECEIPT)
    record.return_value = None
    with pytest.raises(RuntimeError, match="not acknowledged"):
        delivery.deliver(client, event(), settings=settings())


def test_relay_never_starts_a_partially_valid_receipt_set(monkeypatch):
    client = Mock()
    response = client.rpc.return_value.execute.return_value
    record = Mock()
    monkeypatch.setattr(recorder, "record_trusted_play_action", record)
    for receipts in ([RECEIPT, RECEIPT], []):
        response.data = {"environmentId": TEST_ENV, "receipts": receipts}
        with pytest.raises(RuntimeError):
            delivery.deliver(client, event(), settings=settings())
    response.data = {"environmentId": TEST_ENV, "receipts": [RECEIPT, "bogus"]}
    with pytest.raises(ValueError):
        delivery.deliver(client, event(), settings=settings())
    record.assert_not_called()
