from types import SimpleNamespace
from uuid import UUID

import pytest

from app.plays import verification
from app.services import execution_outcome

ORG, RUN, RECEIPT, ACTIONED = (str(UUID(int=i)) for i in range(1, 5))


@pytest.mark.parametrize("case", ["accepted", "unavailable", "different_attestation", "different_record",
                                  "different_source", "different_receipt", "wrong_tenant", "no_original"])
def test_verified_event_uses_only_matching_attested_recommendation(monkeypatch, case):
    source = {"connector_id": "fixture", "environment": "synthetic", "account": "fixture", "record_id": "5"}
    receipt = {"receiptId": RECEIPT, "runId": RUN, "source": source}
    actioned = {"id": ACTIONED, "org_id": ORG, "workflow_run_id": RUN, "recommendation_id": "rec",
                "metadata": {"objective_id": "fixture", "verification_state": "ACTIONED", "governed_receipt": receipt}}
    metadata = {"verified_from_actioned_outcome_id": ACTIONED, "governed_receipt": receipt, "measurement_source": source}
    record = "5"
    attested = "rec"
    if case == "unavailable":
        attested = None
    if case == "different_attestation":
        attested = "other"
    if case == "different_record":
        record = "6"
    if case == "different_source":
        metadata["measurement_source"] = {**source, "account": "other"}
    if case == "different_receipt":
        metadata["governed_receipt"] = {**receipt, "receiptId": str(UUID(int=9))}
    if case == "wrong_tenant":
        actioned["org_id"] = "other"
    if case == "no_original":
        actioned.pop("recommendation_id")
    calls = []

    def lookup(client, org, run, original):
        calls.append((org, run, original))
        return attested

    monkeypatch.setattr(execution_outcome, "_observed_recommendation", lookup)
    assert verification._verified_recommendation(object(), ORG, actioned, SimpleNamespace(record_id=record), metadata) == (
        "rec" if case == "accepted" else None
    )
    assert calls == ([(ORG, RUN, receipt)] if case in {"accepted", "unavailable", "different_attestation"} else [])
