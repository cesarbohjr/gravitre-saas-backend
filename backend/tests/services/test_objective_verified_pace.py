from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.plays.outcomes import PLAY_BUSINESS_RESULT_EVENT
from app.services.objective_verified_pace import scoped_target_pace


class Query:
    def __init__(self, rows):
        self.storage = rows
        self.rows = list(rows)

    def select(self, fields):
        return self

    def eq(self, field, value):
        parts = field.split("->>")
        if len(parts) == 2:
            self.rows = [row for row in self.rows if (row.get(parts[0]) or {}).get(parts[1]) == value]
        else:
            self.rows = [row for row in self.rows if row.get(field) == value]
        return self

    def in_(self, field, values):
        self.rows = [row for row in self.rows if row.get(field) in values]
        return self

    def limit(self, size):
        self.rows = self.rows[:size]
        return self

    def insert(self, row):
        row = {**row, "id": f"result-{len(self.storage)}"}
        self.storage.append(row)
        self.rows = [row]
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows)


@pytest.fixture()
def sales_observation():
    goal = {"id": "goal", "success_metrics": {"contract": {
        "metricKey": "won_revenue", "environmentId": "workspace", "unit": "currency", "direction": "increase",
        "target": {"window": {"start": "2026-12-01", "end": "2026-12-31", "timezone": "UTC"}},
        "measurement": {"recipe": "crm-deal-progress", "sourceSystem": "hubspot"},
    }}}
    source = {"environment": "staging", "connector_id": "connector", "account": "tenant", "record_id": "123"}
    receipt = {"receiptId": "receipt", "runId": "run", "source": source}
    common = {"org_id": "org", "workflow_run_id": "run", "outcome_event": PLAY_BUSINESS_RESULT_EVENT}
    action = {**common, "id": "action", "metadata": {
        "objective_id": "goal", "verification_state": "ACTIONED", "governed_receipt": receipt,
    }}
    decision = {**common, "id": "decision", "measured_at": "2026-12-16T00:00:00+00:00", "metadata": {
        "objective_id": "goal", "verification_state": "VERIFIED SUCCESS", "governed_receipt": receipt,
        "verified_from_actioned_outcome_id": "action", "measurement_source": source,
        "metric_key": "won_revenue", "recipe_key": "crm-deal-progress", "counted_in_total": True,
        "business_effective_date": "2026-12-15", "delta_value": 20.25, "currency": "CAD",
    }}
    proposal = {"status": "proposal", "metricKey": "won_revenue", "sourceSystem": "hubspot",
                "measurementRecipe": "crm-deal-progress", "currency": "CAD",
                "target": {"value": "200.00", "start": "2026-12-01", "endExclusive": "2027-01-01"}}
    tables = {
        "intelligence_outcome_events": [action, decision],
        "workflow_runs": [{"id": "run", "org_id": "org", "environment_id": "workspace",
                           "approval_status": "approved", "run_type": "execute"}],
        "audit_events": [{"org_id": "org", "action": "objective.approved_research", "resource_type": "workflow_run",
                          "resource_id": "run", "metadata": {"objectiveId": "goal", "environmentId": "workspace",
                                                              "targetProposal": proposal}}],
    }
    client = SimpleNamespace(table=lambda name: Query(tables[name]))
    return client, goal, tables, decision["metadata"]


def test_approved_research_proposal_is_used_only_as_advice(sales_observation):
    client, goal, _, _ = sales_observation
    seen = scoped_target_pace(client, "org", goal, "staging", datetime(2026, 12, 17, tzinfo=timezone.utc))
    assert seen["status"] == "behind" and seen["targetAdvisory"] is True
    assert seen["measured"] == 20.25 and seen["target"] == 200 and seen["currency"] == "CAD"
    assert "value" not in goal["success_metrics"]["contract"]["target"]


@pytest.mark.parametrize("field,value", [
    ("business_effective_date", "2026-11-30"), ("business_effective_date", None),
    ("currency", "USD"), ("metric_key", "opportunities_created"),
])
def test_revenue_comparison_refuses_the_wrong_month_currency_or_metric(sales_observation, field, value):
    client, goal, _, decision = sales_observation
    decision[field] = value
    assert scoped_target_pace(client, "org", goal, "staging", datetime(2026, 12, 17, tzinfo=timezone.utc)) is None


def test_unapproved_research_cannot_set_a_comparison_target(sales_observation):
    client, goal, tables, _ = sales_observation
    tables["workflow_runs"][0]["approval_status"] = "pending_approval"
    assert scoped_target_pace(client, "org", goal, "staging", datetime(2026, 12, 17, tzinfo=timezone.utc)) is None


@pytest.mark.parametrize("verification_state,expected,measured", [
    ("VERIFIED SUCCESS", "met", 250.0),
    ("VERIFIED FAILURE", "missed", 0.0),
])
def test_currency_window_counts_late_independent_readback_of_in_window_business_event(
    sales_observation, verification_state, expected, measured,
):
    client, goal, tables, decision = sales_observation
    goal["success_metrics"]["contract"]["target"].update(value=200, currency="CAD")
    tables["intelligence_outcome_events"][1]["measured_at"] = "2027-01-02T00:00:00+00:00"
    decision.update(verification_state=verification_state, business_effective_date="2026-12-30",
                    delta_value=250.0)
    result = scoped_target_pace(client, "org", goal, "staging", datetime(2027, 1, 3, tzinfo=timezone.utc))
    assert result is not None
    assert result["status"] == expected and result["measured"] == measured
    assert result["targetAdvisory"] is False and result["evidenceCount"] == 1


@pytest.mark.parametrize("effective,readback,now", [
    ("2027-01-01", "2027-01-02", "2027-01-03"),  # outside the business window
    ("2026-12-30", "2026-12-29", "2027-01-03"),  # readback precedes the stated business event
    ("2026-12-30", "2027-01-04", "2027-01-03"),  # future readback
])
def test_currency_window_rejects_out_of_window_or_temporally_inconsistent_evidence(
    sales_observation, effective, readback, now,
):
    client, goal, tables, decision = sales_observation
    goal["success_metrics"]["contract"]["target"].update(value=200, currency="CAD")
    decision.update(business_effective_date=effective, delta_value=250.0)
    tables["intelligence_outcome_events"][1]["measured_at"] = readback + "T00:00:00+00:00"
    assert scoped_target_pace(client, "org", goal, "staging",
                              datetime.fromisoformat(now + "T00:00:00+00:00")) is None


@pytest.mark.parametrize("advisory,verification,verdict,order", [
    (False, "VERIFIED SUCCESS", "succeeded", ["measured-play", "rival"]),
    (True, "VERIFIED SUCCESS", "inconclusive", ["measured-play", "rival"]),
    (False, "VERIFIED FAILURE", "failed", ["rival", "measured-play"]),
])
def test_scheduler_refresh_retains_verified_verdict_and_replays_without_revision(
    sales_observation, monkeypatch, advisory, verification, verdict, order,
):
    """Exercise real pace, scheduler, compositor and persistence fields with a local store."""
    from copy import deepcopy
    from datetime import timedelta
    from uuid import UUID
    from app.services import capability_availability, objective_capability_composer as composer
    from app.services import objective_execution_scope

    _, goal, tables, decision = sales_observation
    now = datetime(2027, 1, 3, tzinfo=timezone.utc)
    contract = goal["success_metrics"]["contract"]
    if not advisory:
        contract["target"].update(value=200, currency="CAD")
    decision.update(verification_state=verification, business_effective_date="2026-12-30",
                    delta_value=250.0, play_key="measured-play")
    tables["intelligence_outcome_events"][1]["measured_at"] = "2027-01-02T00:00:00+00:00"
    steps = [{"playKey": key, "capabilityVendors": {}, "approvals": [],
              "status": "ready", "movesPrimary": True} for key in ("measured-play", "rival")]
    goal["plan"] = {"id": str(UUID(int=1)), "proposed_steps": deepcopy(steps),
                    "estimated_impact": {"revision": 1, "planned_at": (now - timedelta(hours=1)).isoformat()}}
    tables["goals"] = [{"id": "goal", "org_id": "org", "status": "active", "category": composer.GOAL_CATEGORY}]
    tables["environments"] = [{"name": "staging", "id": "workspace", "org_id": "org", "is_active": True}]
    saved = []

    class StoreQuery(Query):
        def insert(self, row):
            assert self.name == "goal_plans"
            assert row["org_id"] == "org" and row["goal_id"] == "goal"
            row = {**deepcopy(row), "id": str(UUID(int=len(saved) + 2))}
            saved.append(row)
            goal["plan"] = row
            self.rows = [row]
            return self

    def table(name):
        query = StoreQuery(tables.get(name, []))
        query.name = name
        return query

    client = SimpleNamespace(table=table)
    monkeypatch.setattr(composer, "load_objective", lambda *_: deepcopy(goal))
    monkeypatch.setattr(composer, "plan_objective", lambda *_a, **_k: {
        "contract": deepcopy(contract), "resources": [], "plan": {"steps": deepcopy(steps), "unlocks": []},
    })
    monkeypatch.setattr(capability_availability, "load_blocks", lambda *_a, **_k: [])
    monkeypatch.setattr(objective_execution_scope, "active_environment_id", lambda *_a: "workspace")
    assert composer.replan_due_objectives(client, now=now)["replanned"] == 1
    first = saved[-1]["estimated_impact"]["measuredVsTarget"]
    assert first["verdict"] == verdict and first["environmentId"] == "workspace"
    assert [s["playKey"] for s in saved[-1]["proposed_steps"]] == order
    assert composer.replan_due_objectives(client, now=now)["replanned"] == 0

    later = now + composer.REPLAN_EVERY + timedelta(seconds=1)
    assert composer.replan_due_objectives(client, now=later)["replanned"] == 1
    refreshed = saved[-1]
    assert refreshed["estimated_impact"]["measuredVsTarget"]["verdict"] == verdict
    assert refreshed["estimated_impact"]["measuredVsTarget"]["evidenceFingerprint"] == first["evidenceFingerprint"]
    assert [s["playKey"] for s in refreshed["proposed_steps"]] == order
    assert composer.replan_due_objectives(client, now=later)["replanned"] == 0
    assert len(saved) == 2

    # The signed-in "replan" action must also retain a current verified verdict,
    # without silently treating research's proposed target as authorized.
    result = composer.replan_objective(client, "org", "goal", environment_name="staging",
                                       reason="requested", force=True, planned_at=later)
    assert result["revisionId"] == saved[-1]["id"]
    assert saved[-1]["estimated_impact"]["measuredVsTarget"]["verdict"] == verdict
    assert [s["playKey"] for s in saved[-1]["proposed_steps"]] == order
    assert composer.replan_due_objectives(client, now=later)["replanned"] == 0
    assert len(saved) == 3


@pytest.mark.parametrize("stage,currency,expected", [
    ("won", "CAD", 800.0), ("won", None, None), ("lost", "CAD", 0.0), ("open", "CAD", None),
])
def test_provider_decision_to_receipt_credit_and_scoped_pace(monkeypatch, sales_observation, stage, currency, expected):
    """Synthetic source response, real recipe, ledger append, credit, pace and replay."""
    from app.services import play_outcome_measurement as measurement
    from app.services.objective_outcome_receipts import credit_objective_results

    client, goal, tables, _ = sales_observation
    events = tables["intelligence_outcome_events"]
    events.pop()
    action = events[0]
    action["created_at"] = "2026-12-14T00:00:00+00:00"
    action["metadata"].update(play_key="deal-progress", play_version="1",
        source_record_candidates=[{"system": "hubspot", "record_type": "deal", "record_id": "123",
                                   "recipe_key": "crm-deal-progress", "pack_id": "growth_pipeline"}])
    goal["success_metrics"]["contract"]["target"].update(value=1000, currency="CAD")
    source = action["metadata"]["governed_receipt"]["source"]
    reads = []
    def reader(recipe, record, windows):
        assert record == "123" and windows[measurement.READ_EXPECTED_SOURCE] == source
        reads.append(record)
        return {"current": {"evidence": {"stage_outcome": stage, "amount": 800, "currency": currency,
                                          "closedate": "2026-12-15"}}, "measurement_source": source}

    monkeypatch.setattr("app.services.cognitive_metrics.get_org_metric_semantics", lambda *_: {})
    monkeypatch.setattr(measurement, "_emit_learning", lambda *_a, **_k: None)
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    summary = measurement.measure_actioned_row(client, "org", action, reader=reader, now=now)
    assert summary.errors == 0, summary.exceptions
    original = len(events)
    measurement.measure_actioned_row(client, "org", action, reader=reader, now=now)
    assert len(events) == original
    credit = credit_objective_results(events, "goal")
    pace = scoped_target_pace(client, "org", goal, "staging", now)
    if expected is None:
        assert "won_revenue" not in credit["attributedToObjective"] and pace is None
    else:
        assert pace is not None and pace["measured"] == expected
        assert pace["evidenceCount"] == 1
        if expected:
            assert credit["attributedToObjective"]["won_revenue"] == expected
            assert credit["attributedCurrencies"]["won_revenue"] == "CAD"
        else:
            assert "won_revenue" not in credit["attributedToObjective"]
    assert reads
