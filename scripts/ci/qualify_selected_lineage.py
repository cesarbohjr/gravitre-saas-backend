"""Historical claim and signed training checks. Never evaluate held-out records."""
from copy import deepcopy
from dataclasses import replace
import json
from uuid import NAMESPACE_URL, uuid5

import psycopg
import pytest

from app.services.objective_decision_lineage import plan_decision_id
from app.services.objective_execution_scope import objective_claims
from app.services.objective_performance_intelligence import _lineage
from tests.services import test_objective_performance_intelligence as history
import qualify_revenue_pairs as pairs


def test_claim_identity():
    db, contract = history.fixture()
    _, run_id, _ = history.add_result(db, contract, 1, won=False, dated=True)
    workflow, = db.table("workflow_runs").select("*").eq("id", run_id).execute().data
    bulk, = db.table("play_runs").select("*").execute().data
    plan, = db.table("goal_plans").select("*").execute().data
    key, revision = bulk["play_key"], plan["id"]
    original = history.OBJ, revision, key

    def read(row, run=workflow):
        return _lineage(run, row, plan, history.ENV, "synthetic")

    assert read(bulk) == original
    assert read(dict(bulk, selected_goal_revision=None)) == original
    selected = deepcopy(bulk)
    claim, = objective_claims(org_id=history.ORG, environment_id=history.ENV, actor_id=history.ACTOR,
                              objective_id=history.OBJ, plan=plan, requests=[{"playKey": key}], key=None)
    selected.update(selected_goal_revision=revision, operating_mode="ACT WITH APPROVAL", trigger_type="manual")
    decision = plan_decision_id(org_id=history.ORG, objective_id=history.OBJ, revision_id=revision, step_key=key)
    binding = dict(decision_id=decision, plan_revision_id=revision)
    selected["metadata"].update(objective_execution=replace(claim, single=True).marker(), **binding)
    workflow["parameters"]["play"].update(**binding)
    assert read(selected) == original
    assert read(dict(bulk, selected_goal_revision=revision)) is None
    for changes in ({"selected_goal_revision": None}, {"selected_goal_revision": history.uid(99)},
                    {"workflow_run_ids": [run_id, history.uid(99)]}, {"trigger_type": "webhook"},
                    {"operating_mode": "OBSERVE"}):
        assert read(dict(selected, **changes)) is None
    for field in binding:
        altered = deepcopy(selected)
        altered["metadata"][field] = history.uid(99)
        assert read(altered) is None
        altered_run = deepcopy(workflow)
        altered_run["parameters"]["play"][field] = history.uid(99)
        assert read(selected, altered_run) is None
        assert read(altered, altered_run) is None
    for changes in ({"mode": "other"}, {"index": 42}, {"intervention_slot": "unknown"}, {"extra": True}):
        altered = deepcopy(selected)
        altered["metadata"]["objective_execution"].update(changes)
        assert read(altered) is None


@pairs.fx.requires_pg
def test_original_training_receipts(monkeypatch, record_property):
    def report(name, data):
        record_property(name, json.dumps(data, sort_keys=True))

    pairs.bind_intake_reader(monkeypatch)
    with pairs.signed_goal(monkeypatch, dated_sales=True) as case:
        _, _, _, _, _, actions, _, five = pairs.train(monkeypatch, case, report)
        with psycopg.connect(case[0].info.dsn) as audit:
            audit.read_only = True
            pairs.counts(audit, actions)
            assert set(five) == set(actions) == set(pairs.TRAIN)
            for rid, action in actions.items():
                # Derive the expected shadow identity from the original receipt, independently of the reader.
                identity = json.dumps(["verified-play-ranking/v1", pairs.ORG, pairs.fx.ENV_ID,
                                       "objective:won_revenue", action["receipt"]], separators=(",", ":"))
                assert five[rid]["candidate"] == str(uuid5(NAMESPACE_URL, identity))
                (row,) = audit.execute("""SELECT p.selected_goal_revision::text, p.play_key,
                          p.metadata->>'decision_id', r.id::text, v.metadata->>'plan_revision_id',
                          v.metadata->>'governed_receipt_id', v.metadata->>'verified_result_id',
                          v.metadata->>'verified_recommendation_id'
                    FROM play_runs p JOIN write_invoke_idempotency r
                      ON r.authority_run_id::text=ANY(p.workflow_run_ids::text[]) AND r.org_id=p.org_id
                    JOIN strategy_performance_records v ON v.org_id=p.org_id
                      AND v.metadata->>'governed_receipt_id'=r.id::text
                    WHERE p.id=%s AND p.org_id=%s AND r.status='completed' AND v.id=%s""",
                    (action["play"], pairs.ORG, five[rid]["vote"])).fetchall()
                assert row == (action["rev"], action["key"], action["decision"], action["receipt"],
                               action["rev"], action["receipt"], five[rid]["result"], None)
    report("lineage", dict(receipts=5, originalRevisions=5, shadowCandidates=5,
                           duplicateVotes=0, holdout="not run"))
