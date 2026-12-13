"""Read one run's rows from the disposable DB and run m1_acceptance.evaluate (SELF-TEST SHAPE CHECK, NOT ACCEPTANCE).

Usage: python m1_readback_check.py <run_id> <this folder> <stand-in writes JSON> <self-test switches JSON>
The replay readback here is a second read of the same rows, not a replayed approve/execute.
"""
import json
import sys

import psycopg

sys.path.insert(0, sys.argv[2])
from m1_acceptance import evaluate

RUN = sys.argv[1]
with psycopg.connect("postgresql://postgres:postgres@127.0.0.1:54322/postgres") as db:
    def rows(q, *a):
        cur = db.execute(q, a); cols = [c.name for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    run = rows("select id::text, org_id::text, status, triggered_by::text as requested_by from workflow_runs where id=%s", RUN)[0]
    def read():
        return {
          "receipts": rows("select id::text, authority_run_id::text, invoke_action, status, claim_generation, dispatch_claim_generation, dispatch_committed_at::text, result from write_invoke_idempotency where authority_run_id=%s", RUN),
          "ledger": rows("select id::text, outcome_event, recommendation_id::text, workflow_run_id::text, metadata from intelligence_outcome_events where org_id=%s", run["org_id"]),
        }
    first = read()
    act = [r for r in first["ledger"] if r["metadata"].get("verification_state") == "ACTIONED" and r["workflow_run_id"] == RUN]
    run["objective_id"] = act[0]["metadata"]["objective_id"] if act else None
    rb = {"source": "fixture", "selftest_switches": json.loads(sys.argv[4]),
          "candidate": {}, "run": run,
          "approvals": rows("select run_id::text, approver_id::text, status from run_approvals where run_id=%s", RUN),
          "handoffs": rows("select h.run_id::text, h.step_key, h.observed_recommendation_id from core_planner_step_handoffs h where h.run_id=%s", RUN),
          "provider_writes": json.loads(sys.argv[3]), **first, "replay": {"provider_writes": json.loads(sys.argv[3]), **read()}}
    v = evaluate(rb)
    print(json.dumps({k: v[k] for k in ("label", "failed", "recommendation_binding", "evidence_class", "diagnostic_substitutes")}, indent=1))
    for k, c in v["assertions"].items(): print(k, c)
