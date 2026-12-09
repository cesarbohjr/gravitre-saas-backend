from types import SimpleNamespace
from uuid import UUID

from app.services.objective_execution_scope import objective_verified_attribution

ORG, OTHER, RUN, WRONG, YES, FAIL, FAKE, SWAPPED = [str(UUID(int=i)) for i in range(1, 9)]


class Query:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def __getattr__(self, name):
        def method(*args):
            self.calls.append((name, args))
            return self
        return method

    def execute(self):
        return SimpleNamespace(data=self.rows)


def test_attribution_counts_exact_verified_run_outcome_pair_only():
    def row(outcome_id, run=RUN, org=ORG, delta=7):
        return {"id": outcome_id, "org_id": org, "workflow_run_id": run, "delta": delta, "metric_key": "saved"}
    query = Query([row(YES, org=OTHER), row(YES, run=WRONG), row(YES), row(YES),
                   row(FAIL), row(FAKE), row(SWAPPED, run=WRONG)])
    client = SimpleNamespace(table=lambda name: query if name == "intelligence_outcome_events" else None)
    links = {"status": "available", "runs": [
        {"runId": RUN, "status": "completed", "verifiedOutcomes": [
            {"outcomeId": YES, "result": "success"}, {"outcomeId": FAIL, "result": "failure"},
            {"outcomeId": SWAPPED, "result": "success"},
        ]},
        {"runId": WRONG, "status": "verifying", "verifiedOutcomes": None},
    ]}
    assert objective_verified_attribution(client, org_id=ORG, links=links) == {
        "attributedToObjective": {"saved": 7.0}, "actionsAwaitingVerification": 1, "attributionStatus": "partial",
    }
    assert ("eq", ("core_measurement_attested", True)) in query.calls
    assert ("in_", ("id", [YES, SWAPPED])) in query.calls


def test_missing_proof_is_unavailable_without_querying_events():
    assert objective_verified_attribution(None, org_id=ORG, links={"status": "unavailable"}) == {
        "attributedToObjective": {}, "actionsAwaitingVerification": 0, "attributionStatus": "unavailable",
    }
