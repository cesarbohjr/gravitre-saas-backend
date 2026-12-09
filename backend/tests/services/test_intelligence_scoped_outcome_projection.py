"""Exercise the Nexus read adapter with the real Core durable outcome client wrapper."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.services.intelligence_projection_service import _recent_scoped_outcome_events


def uid(n):
    return str(UUID(int=n))


ORG, ENV, OLD_ENV, RUN, OLD_RUN, RECEIPT = map(uid, range(1, 7))
NOW = datetime(2026, 12, 7, 1, tzinfo=timezone.utc)
RECENT = (NOW - timedelta(minutes=1)).isoformat()


class ReadSpy:
    def __init__(self, environments, runs, events, effects):
        self.fixtures = {
            "environments": environments, "workflow_runs": runs, "intelligence_outcome_events": events,
        }
        self.effects = effects
        self.queries = {}
        self.rpc_calls = []

    def table(self, name):
        filters = self.queries[name] = {}

        class Query:
            def select(self, field):
                filters["select"] = field
                return self

            def eq(self, key, value):
                filters[key] = value
                return self

            def in_(self, key, values):
                filters[key] = values
                return self

            def gte(self, key, value):
                filters[("gte", key)] = value
                return self

            def lte(self, key, value):
                filters[("lte", key)] = value
                return self

            def limit(self, limit):
                filters["limit"] = limit
                return self

            def order(self, *args, **kwargs):
                return self

            def execute(self_):
                return SimpleNamespace(data=self.fixtures[name])

        return Query()

    def rpc(self, name, args):
        self.rpc_calls.append((name, args))
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=self.effects))


@pytest.mark.parametrize("availability", ["available", "revoked", "unknown_env", "ambiguous_env", "deactivated_during_read"])
def test_outcomes_require_matching_run_and_core_readback(availability):
    environment = {"id": ENV, "name": "sandbox", "is_active": True, "org_id": ORG}
    active = [environment] if availability in {"available", "revoked", "deactivated_during_read"} else (
        [] if availability == "unknown_env" else [environment, {**environment, "id": OLD_ENV}]
    )
    run = {"id": RUN, "org_id": ORG, "environment": "sandbox", "environment_id": ENV, "run_type": "execute"}

    def row(n, event, *, run_id=RUN, org_id=ORG, stamp=RECENT, attested=False):
        return {"id": uid(n), "outcome_event": event, "department": "sales", "org_id": org_id,
                "workflow_run_id": run_id, "created_at": stamp, "core_measurement_attested": attested}

    client = ReadSpy(active, [run, {**run, "id": OLD_RUN, "environment_id": OLD_ENV}], [
        row(11, "approval_granted"), row(12, "crm_won"), row(13, "play_business_result"),
        row(14, "play_business_result", attested=True), row(15, "play_business_result", attested=True),
        row(16, "play_business_result", run_id=OLD_RUN, attested=True),
        row(17, "approval_granted", org_id=uid(100)),
        row(18, "workflow_executed", stamp=(NOW - timedelta(days=2)).isoformat()),
        row(19, "play_business_result", attested=True),
        row(20, "business_metric_improved"),
    ], [
        {"outcomeId": uid(14), "receiptId": RECEIPT, "verifiedAt": RECENT, "result": "success"},
        {"outcomeId": uid(15), "receiptId": RECEIPT, "verifiedAt": RECENT, "result": "failure"},
        {"outcomeId": uid(19), "receiptId": RECEIPT, "verifiedAt": (NOW - timedelta(days=2)).isoformat(),
         "result": "success"},
    ] if availability == "available" else [])
    if availability == "deactivated_during_read":
        previous = client.rpc

        def deactivate(name, args):
            client.fixtures["environments"] = [{**environment, "id": OLD_ENV}]
            return previous(name, args)

        client.rpc = deactivate
    env, rows = _recent_scoped_outcome_events(client, ORG, "sandbox", NOW, 24)
    if availability == "deactivated_during_read":
        assert env is None and not rows and len(client.rpc_calls) == 1
        assert "id" not in client.queries["environments"]
        return
    if availability in {"unknown_env", "ambiguous_env"}:
        assert env is None and not rows and not client.rpc_calls
        assert "workflow_runs" not in client.queries
        return
    assert env == ENV
    assert client.queries["workflow_runs"]["environment_id"] == ENV
    assert client.queries["workflow_runs"]["id"] == sorted([RUN, OLD_RUN])
    assert client.rpc_calls == [("read_core_durable_outcome", {
        "p_org_id": ORG, "p_environment": "sandbox", "p_environment_id": ENV, "p_run_id": RUN,
    })]
    expected = {uid(11): "approval_granted"}
    if availability == "available":
        expected |= {uid(14): "business_metric_improved", uid(15): "business_metric_declined"}
    assert {row["id"]: row["outcome_event"] for row in rows} == expected


@pytest.mark.parametrize("overflow_table", ["workflow_runs", "intelligence_outcome_events"])
def test_bounded_reads_refuse_truncated_evidence_windows(overflow_table):
    from app.services.intelligence_projection_service import _MAX_OUTCOME_EVENTS, _MAX_OUTCOME_RUNS

    class LimitedRead(ReadSpy):
        def table(self, name):
            query = super().table(name)
            execute = query.execute

            def execute_limited():
                response = execute()
                ids = self.queries[name].get("id") if name == "workflow_runs" else None
                data = [row for row in response.data if ids is None or row["id"] in ids]
                limit = self.queries[name].get("limit")
                return SimpleNamespace(data=data[:limit] if limit is not None else data)

            query.execute = execute_limited
            return query

    environments = [{"id": ENV, "name": "sandbox", "is_active": True, "org_id": ORG}]
    run = {"id": RUN, "org_id": ORG, "environment": "sandbox", "environment_id": ENV, "run_type": "execute"}
    event = {"id": uid(100), "outcome_event": "play_business_result", "department": "sales",
             "org_id": ORG, "workflow_run_id": RUN, "created_at": RECENT, "core_measurement_attested": True}
    proof = {"outcomeId": uid(100), "receiptId": RECEIPT, "verifiedAt": RECENT, "result": "success"}
    runs = [run]
    events = [event]
    if overflow_table == "workflow_runs":
        runs += [{**run, "id": uid(n)} for n in range(1000, 1000 + _MAX_OUTCOME_RUNS)]
        events += [{**event, "id": uid(i + 2000), "workflow_run_id": row["id"],
                    "outcome_event": "workflow_executed"} for i, row in enumerate(runs[1:])]
        # Without those recent references, unrelated historical runs cannot
        # crowd the qualifying run out of the bounded read.
        client = LimitedRead(environments, runs, [event], [proof])
        assert _recent_scoped_outcome_events(client, ORG, "sandbox", NOW, 24)[0] == ENV
        assert client.queries["workflow_runs"]["id"] == [RUN]
    else:
        events += [{**event, "id": uid(n), "outcome_event": "workflow_executed"}
                   for n in range(1000, 1000 + _MAX_OUTCOME_EVENTS)]
    client = LimitedRead(environments, runs, events, [proof])
    assert _recent_scoped_outcome_events(client, ORG, "sandbox", NOW, 24) == (None, [])
    assert not client.rpc_calls

    # The same read admits complete evidence at the configured boundary.
    client.fixtures[overflow_table].pop()
    assert _recent_scoped_outcome_events(client, ORG, "sandbox", NOW, 24)[0] == ENV
    assert len(client.rpc_calls) == 1
