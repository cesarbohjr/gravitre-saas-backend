from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import UUID

import psycopg
import pytest
from psycopg.types.json import Jsonb
from postgrest.exceptions import APIError

from app.services import objective_execution_scope as scope
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

ORG, ENV, ACTOR, OBJECTIVE, REVISION, RUN, PLAY, APPROVAL = (
    str(UUID(int=i)) for i in range(1, 9)
)


def claims(key=None, **overrides):
    values = dict(org_id=ORG, environment_id=ENV, actor_id=ACTOR, objective_id=OBJECTIVE,
                  plan={"id": REVISION, "proposed_steps": []}, requests=[{"playKey": "safe"}], key=key)
    return scope.objective_claims(**(values | overrides))


def test_claim_matches_across_tabs_but_isolates_actor_scope_revision_and_steps():
    assert claims()[0].run_id == claims("unique-browser-key")[0].run_id
    assert claims()[0].run_id != claims(actor_id=PLAY)[0].run_id
    assert claims()[0].run_id != claims(environment_id=PLAY)[0].run_id
    assert claims()[0].run_id != claims(plan={"id": PLAY})[0].run_id
    assert claims()[0].request_digest != claims(requests=[{"playKey": "other"}])[0].request_digest


class Rows:
    def __init__(self, source):
        self.source = source

    def execute(self):
        return SimpleNamespace(data=self.source)

    def __getattr__(self, _):
        return lambda *args, **kwargs: self


def test_objective_links_require_canonical_binding_and_independent_receipt(monkeypatch):
    params = {"play": {"objective_id": OBJECTIVE, "run_id": PLAY}}
    run = {"id": RUN, "org_id": ORG, "environment": "staging", "environment_id": ENV, "parameters": params}
    play = {"id": PLAY, "org_id": ORG, "workflow_run_ids": [RUN],
            "metadata": {"execution_authority": "canonical_workflow_runtime", "objective_id": OBJECTIVE}}
    fixture = {
        "environments": [{"id": ENV}],
        "workflow_runs": [run, {**run, "org_id": ACTOR}, {**run, "environment_id": ACTOR},
                          {**run, "id": str(UUID(int=101))}],
        "play_runs": [play],
        "run_approvals": [{"id": APPROVAL, "org_id": ORG, "run_id": RUN, "status": "approved",
                           "comment": "private"}, {"id": ACTOR, "org_id": ACTOR, "run_id": RUN, "status": "approved"}],
    }
    client = SimpleNamespace(table=lambda name: Rows(fixture[name]))
    monkeypatch.setattr(scope, "read_core_durable_outcome", lambda *_a, **kw: {"effects": [{"receiptId": PLAY}]})

    def read():
        return scope.objective_linked_records(client, org_id=ORG, objective_id=OBJECTIVE, environment_name="staging")

    result = read()
    assert len(result["runs"]) == 1
    assert result["runs"][0]["approvals"] == [{"approvalId": APPROVAL, "status": "approved"}]
    assert result["runs"][0]["verifiedOutcomes"] == [{"receiptId": PLAY}]
    monotonic = iter([ENV, ACTOR])
    monkeypatch.setattr(scope, "active_environment_id", lambda *_: next(monotonic))
    assert read()["status"] == "unavailable"


@requires_pg
def test_play_primary_key_arbitrates_concurrent_claim_and_restart():
    from tests.db.test_run_environment_binding_pg import connect

    ddl = "CREATE TABLE play_runs(id uuid PRIMARY KEY, org_id uuid, created_by uuid, metadata jsonb, row_data jsonb)"
    fence_sql = (MIGRATIONS / "20261207050000_objective_play_key_replay_fence.sql").read_text()
    with pg_cluster(ddl, fence_sql) as pg:
        class Query(Rows):
            def __init__(self):
                super().__init__([])
                self.payload = None
                self.filters = {}

            def insert(self, payload):
                self.payload = payload
                return self

            def eq(self, key, value):
                self.filters[key] = value
                return self

            def execute(self):
                try:
                    with connect(pg) as db:
                        if self.payload is not None:
                            row = db.execute("INSERT INTO play_runs VALUES (%s,%s,%s,%s,%s) RETURNING row_data",
                                             (self.payload["id"], self.payload["org_id"], self.payload["created_by"],
                                              Jsonb(self.payload["metadata"]), Jsonb(self.payload))).fetchone()
                        else:
                            row = db.execute("SELECT row_data FROM play_runs WHERE id=%s AND row_data->>'org_id'=%s",
                                             (self.filters["id"], self.filters["org_id"])).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise APIError({"code": "23505", "message": "duplicate"}) from exc
                return SimpleNamespace(data=[row[0]] if row else [])

        def reserve(key, **kwargs):
            claim = claims(key, **kwargs)[0]
            row = {"id": claim.run_id, "org_id": claim.org_id, "created_by": claim.actor_id, "play_key": "safe",
                   "status": "running", "workflow_run_ids": [],
                   "metadata": {"objective_id": OBJECTIVE, "objective_execution": claim.marker()}}
            return scope.reserve_objective_play(SimpleNamespace(table=lambda _: Query()), row, claim)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(reserve, ["same-tab-key", "same-tab-key"]))
        assert sum(row is None for row in results) == 1
        winning_id = claims("same-tab-key")[0].run_id
        # A restarted worker or timed-out client only sees the original claim.
        assert reserve("same-tab-key")["id"] == winning_id
        assert reserve(None)["workflow_run_ids"] == []
        with pytest.raises(scope.ObjectiveClaimConflict):
            reserve("different-tab-key")
        with pytest.raises(scope.ObjectiveClaimConflict):
            reserve("same-tab-key", plan={"id": PLAY})
        assert reserve("new-revision-key", plan={"id": PLAY}) is None
        assert reserve("same-tab-key", actor_id=PLAY) is None
        assert reserve("same-tab-key", environment_id=PLAY) is None
        changed = claims("same-tab-key", requests=[{"playKey": "changed"}])[0]
        with pytest.raises(scope.ObjectiveClaimConflict):
            scope.existing_objective_claim(SimpleNamespace(table=lambda _: Query()), changed, play_key="safe")


def test_objective_workflow_admission_detects_msp_and_general_external_inputs():
    from fastapi import HTTPException

    from app.marketplace.marketplace3.msp_service_desk import build_msp_service_desk_outcome_pack_config
    from app.routers.workflows import _require_objective_workflow_inputs

    rescue = next(p for p in build_msp_service_desk_outcome_pack_config()["plays"] if p["key"] == "sla-rescue")
    definition = {"steps": rescue["workflow_steps"]}
    with pytest.raises(HTTPException) as err:
        _require_objective_workflow_inputs(definition, {})
    assert err.value.status_code == 422
    assert err.value.detail == {"code": "objective_inputs_required", "missingInputs": ["TARGET_STATUS", "TICKET_ID"]}
    _require_objective_workflow_inputs(definition, {"TICKET_ID": "synthetic", "TARGET_STATUS": 0})

    logistics = {"steps": [{"type": "invoke_tool", "config": {
        "params": {"shipment": "$OLD", "verified": "$IS_VERIFIED"},
        "param_sources": {"shipment": "$SHIPMENT", "tracking": {"from_step": "lookup"}},
    }}]}
    with pytest.raises(HTTPException) as err:
        _require_objective_workflow_inputs(logistics, {"IS_VERIFIED": False})
    assert err.value.detail["missingInputs"] == ["SHIPMENT"]
    _require_objective_workflow_inputs(logistics, {"IS_VERIFIED": False, "SHIPMENT": "synthetic"})
