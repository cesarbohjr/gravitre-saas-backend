from decimal import Decimal

from types import SimpleNamespace
from app.services.nexus_outcome_provenance import (
    verified_prediction_outcome, verified_business_outcome, PREDICTION_NAMESPACE,
)
import uuid


class Query:
    def __init__(self, rows):
        self.rows, self.filters = rows, {}
    def select(self, *_):
        return self
    def eq(self, key, value):
        self.filters[key] = value
        return self
    def limit(self, *_):
        return self
    def execute(self):
        return SimpleNamespace(data=[r for r in self.rows if all(r.get(k) == v for k, v in self.filters.items())])


class Ledger:
    def __init__(self, **tables):
        self.tables = tables
    def table(self, name):
        return Query(self.tables.get(name, []))


def test_execution_forecast_is_verified_but_not_business_impact():
    pred = dict(id="p", org_id="a", model_id="model", subject_type="workflow_run", subject_id="run",
                predicted_label="success", predicted_score=.8, horizon_days=2, created_at="2026-12-01T00:00:00Z")
    run = dict(id="run", org_id="a", status="completed", completed_at="2026-12-02T00:00:00Z")
    row = dict(id=str(uuid.uuid5(PREDICTION_NAMESPACE, "prediction:p")), org_id="a",
               entity_type="prediction", entity_id="p", prediction_id="p", model_name="model",
               outcome_event="prediction_validated", before_value=.8, after_value=1.,
               measurement_status="recorded", measured_at="2026-12-02T00:01:00Z",
               metadata={"workflow_run_id":"run", "observed":"success"})
    db = Ledger(model_predictions=[pred], workflow_runs=[run])
    assert verified_prediction_outcome(db, "a", row)
    assert verified_prediction_outcome(db, "a", dict(row, before_value=Decimal("0.8"), after_value=Decimal("1")))
    for malformed in (True, "1", Decimal("NaN"), float("inf")):
        assert not verified_prediction_outcome(db, "a", dict(row, after_value=malformed))
    for malformed in (True, "0.8", Decimal("NaN"), float("inf")):
        assert not verified_prediction_outcome(
            Ledger(model_predictions=[dict(pred, predicted_score=malformed)], workflow_runs=[run]), "a", row,
        )
    for malformed in (True, 2.5, "2"):
        assert not verified_prediction_outcome(
            Ledger(model_predictions=[dict(pred, horizon_days=malformed)], workflow_runs=[run]), "a", row,
        )
    assert not verified_business_outcome(db, "a", row)
    assert not verified_prediction_outcome(db, "b", row)
    assert not verified_prediction_outcome(db, "a", dict(row, outcome_event="prediction_missed"))
    assert not verified_prediction_outcome(Ledger(model_predictions=[pred]), "a", row)
    assert not verified_prediction_outcome(db, "a", dict(row, model_name="other"))


def test_crm_label_requires_protected_readback_and_matching_tenant():
    source = dict(id="c", org_id="a", connector_type="hubspot", external_record_id="deal",
                  outcome_type="won", occurred_at="2026-12-02T00:00:00Z")
    evidence = dict(id="c", org_id="a", connector_type="hubspot", external_record_id="deal",
                    outcome_type="won", verification_method="hubspot_deal_readback",
                    observed_at="2026-12-02T00:00:01Z")
    row = dict(org_id="a", outcome_event="crm_won", entity_type="crm_deal", entity_id="deal",
               recommendation_id="deal", measurement_status="recorded", measured_at=source["occurred_at"],
               metadata={"crm_outcome_id":"c", "connector_type":"hubspot"})
    db = Ledger(crm_recommendation_outcomes=[source], nexus_crm_verified_readbacks=[evidence])
    assert verified_business_outcome(db, "a", row)
    assert not verified_business_outcome(db, "b", row)
    assert not verified_business_outcome(db, "a", dict(row, entity_id="other"))
    assert not verified_business_outcome(db, "a", dict(row, outcome_event="crm_lost"))
    assert not verified_business_outcome(Ledger(crm_recommendation_outcomes=[source]), "a", row)
