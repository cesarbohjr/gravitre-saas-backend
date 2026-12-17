from types import SimpleNamespace
from uuid import UUID

import pytest

from app.plays import verification
from app.services import execution_outcome

ORG, RUN, RECEIPT, ACTIONED = (str(UUID(int=i)) for i in range(1, 5))


@pytest.mark.parametrize("case", ["accepted", "unavailable", "different_attestation", "different_record",
                                  "different_source", "different_receipt", "wrong_tenant", "no_original", "different_play"])
def test_verified_event_uses_only_matching_attested_recommendation(monkeypatch, case):
    source = {"connector_id": "fixture", "environment": "synthetic", "account": "fixture", "record_id": "5"}
    receipt = {"receiptId": RECEIPT, "runId": RUN, "source": source}
    actioned = {"id": ACTIONED, "org_id": ORG, "workflow_run_id": RUN, "recommendation_id": "rec",
                "metadata": {"objective_id": "fixture", "play_key": "original-play", "verification_state": "ACTIONED", "governed_receipt": receipt}}
    metadata = {"verified_from_actioned_outcome_id": ACTIONED, "governed_receipt": receipt, "measurement_source": source, "play_key": "original-play"}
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
    if case == "different_play":
        metadata["play_key"] = "other-play"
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


@pytest.mark.parametrize("basis", [None, "policy_default"])
@pytest.mark.parametrize("source_matches", [True, False])
def test_public_bridge_sets_canonical_play_before_receipt_attestation(monkeypatch, basis, source_matches):
    from app.outcome_packs.memory_store import MemoryStore
    from app.plays.outcomes import PLAY_BUSINESS_RESULT_EVENT

    db = MemoryStore()
    source = {"connector_id": "fixture", "environment": "synthetic", "account": "fixture", "record_id": "5"}
    receipt = {"receiptId": RECEIPT, "runId": RUN, "source": source}
    original = str(UUID(int=20)) if basis else "rec"
    db.table("intelligence_outcome_events").insert({
        "id": ACTIONED, "org_id": ORG, "workflow_run_id": RUN,
        "outcome_event": PLAY_BUSINESS_RESULT_EVENT, "recommendation_id": original,
        "metadata": {"objective_id": "fixture", "verification_state": "ACTIONED",
                     "play_key": "original-play", "play_version": "1", "governed_receipt": receipt,
                     **({"recommendation_selection_basis": basis} if basis else {})},
    }).execute()
    calls = []

    def lookup(client, org, run, bound):
        calls.append((org, run, bound))
        return original

    def unexpected(*args):
        pytest.fail("Recommendation provenance must not switch selection basis")

    monkeypatch.setattr(execution_outcome, "_observed_recommendation", unexpected if basis else lookup)
    monkeypatch.setattr(execution_outcome, "_policy_default_recommendation", lookup if basis else unexpected)
    evidence = verification.SourceVerificationEvidence(
        "freshservice", "ticket", "5", "service_desk_ticket_reread",
        "2026-12-09T00:00:00+00:00", 0, 1, "business_metric", "tickets_resolved", "count",
    )
    result = verification.record_source_verified_play_result(
        db, org_id=ORG, actioned_outcome_id=ACTIONED, evidence=evidence, success=True,
        extra_metadata={"objective_id": "fixture", "governed_receipt": receipt,
                        "measurement_source": source if source_matches else {**source, "account": "wrong"},
                        "play_key": "caller-override", "recommendation_selection_basis": "untrusted"},
    )
    assert result["metadata"]["play_key"] == "original-play"
    assert result.get("recommendation_id") == (original if source_matches else None)
    assert result["metadata"].get("recommendation_selection_basis") == (basis if source_matches else None)
    assert calls == ([(ORG, RUN, receipt)] if source_matches else [])
