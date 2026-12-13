"""ID carry-through: objective, plan revision and decision ids reach the run and its governed receipt."""
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.routers.goals import ObjectiveExecuteRequest
from app.routers.plays import RunPlayRequest, _run_lineage
from app.services import objective_outcome_receipts as receipts
from app.services.objective_execution_scope import ObjectiveClaimConflict

OBJECTIVE = str(UUID(int=1))
REVISION = str(UUID(int=2))
DECISION = "3f2a9c4e-7b1d-4e8a-9c0f-a1b2c3d4e5f6"
RECEIPT = {"receiptId": str(UUID(int=4)), "runId": str(UUID(int=5)), "action": "x.y", "dispatchGeneration": 1,
           "committedAt": "2026-12-13T00:00:00Z"}


def _claim(revision=REVISION):
    return SimpleNamespace(revision=revision, objective_id=OBJECTIVE)


def _body(**ids):
    return RunPlayRequest(installationId="i", objectiveId=OBJECTIVE, **ids)


# --- run lineage ---------------------------------------------------------------

def test_objective_run_carries_claim_revision_and_decision():
    assert _run_lineage(_body(planRevisionId=REVISION, decisionId=DECISION), _claim()) == {
        "plan_revision_id": REVISION, "decision_id": DECISION}


def test_objective_run_without_supplied_ids_still_records_claim_revision():
    assert _run_lineage(_body(), _claim()) == {"plan_revision_id": REVISION}


@pytest.mark.parametrize("ids", [{"planRevisionId": REVISION}, {"decisionId": DECISION}])
def test_manual_play_run_cannot_attach_lineage(ids):
    with pytest.raises(HTTPException) as exc:
        _run_lineage(_body(**ids), None)
    assert exc.value.status_code == 400


def test_manual_play_run_without_ids_has_no_lineage():
    assert _run_lineage(_body(), None) == {}


def test_plan_revision_other_than_claim_is_refused():
    with pytest.raises(ObjectiveClaimConflict):
        _run_lineage(_body(planRevisionId=str(UUID(int=9))), _claim())


@pytest.mark.parametrize("value", ["not-a-uuid", DECISION.upper(), DECISION.replace("-", "")])
def test_non_canonical_ids_are_refused(value):
    with pytest.raises(HTTPException) as exc:
        _run_lineage(_body(decisionId=value), _claim())
    assert exc.value.status_code == 400


@pytest.mark.parametrize("value", ["not-a-uuid", DECISION.upper(), DECISION + "0"])
def test_execute_request_validates_decision_id_before_any_claim(value):
    with pytest.raises(ValidationError):
        ObjectiveExecuteRequest(decisionId=value)
    assert ObjectiveExecuteRequest(decisionId=DECISION).decision_id == DECISION


# --- receipt lineage -----------------------------------------------------------

def _params(**play):
    return {"_core_objective_environment": "e", "play": {"objective_id": OBJECTIVE, **play}}


def _marker(objective=OBJECTIVE, revision=REVISION):
    return {"_core_objective_binding": {"version": 2, "scope": {"objective_id": objective, "revision_id": revision}}}


def test_receipt_lineage_from_server_built_play_parameters():
    params = _params(plan_revision_id=REVISION, decision_id=DECISION)
    assert receipts.receipt_lineage({}, params) == {
        "objectiveId": OBJECTIVE, "planRevisionId": REVISION, "decisionId": DECISION}
    assert receipts.receipt_lineage(_marker(), params)["planRevisionId"] == REVISION


def test_receipt_lineage_drops_revision_that_disagrees_with_sealed_scope():
    lineage = receipts.receipt_lineage(_marker(revision=str(UUID(int=7))), _params(plan_revision_id=REVISION))
    assert lineage == {"objectiveId": OBJECTIVE}


def test_receipt_lineage_empty_when_objective_disagrees_with_sealed_scope():
    assert receipts.receipt_lineage(_marker(objective=str(UUID(int=8))), _params(plan_revision_id=REVISION)) == {}


def test_receipt_lineage_ignores_malformed_parameters():
    assert receipts.receipt_lineage(None, None) == {}
    assert receipts.receipt_lineage({}, {"play": "x"}) == {}


def test_governed_receipt_carries_lineage(monkeypatch):
    monkeypatch.setattr(receipts, "committed_run_receipt", lambda *_: dict(RECEIPT))
    monkeypatch.setattr(receipts, "bound_record_ids", lambda *_: None)
    meta = receipts.objective_receipt_metadata(
        None, "o", RECEIPT["runId"], "x.y", [], {}, _params(plan_revision_id=REVISION, decision_id=DECISION))
    assert meta["governed_receipt"] == {**RECEIPT, "lineage": {
        "objectiveId": OBJECTIVE, "planRevisionId": REVISION, "decisionId": DECISION}}
    assert meta["objective_credit_basis"] == receipts.CREDIT_BASIS_RECEIPT


def test_non_objective_run_gets_no_receipt_or_lineage(monkeypatch):
    monkeypatch.setattr(receipts, "committed_run_receipt", lambda *_: dict(RECEIPT))
    meta = receipts.objective_receipt_metadata(
        None, "o", RECEIPT["runId"], "x.y", [], {}, {"play": {"objective_id": OBJECTIVE, "decision_id": DECISION}})
    assert meta["governed_receipt"] is None
