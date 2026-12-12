"""Signed-in Goal measurement readback: seed Core's three consumer-example states on the disposable stack.

SEEDED EVIDENCE, not outcomes produced by the M1 journey.

* Identities, workspaces, Goals and the workflow come from the product routes of the running backend
  (disposable GoTrue sign-up, ``GET /api/organizations``, ``POST /api/goals/objectives``, ``POST /api/workflows``).
* Per Goal, one approved run and its committed receipt row are inserted exactly as Core's PostgreSQL fixture
  does (``tests/db/test_objective_pending_per_measurement_pg.py``); that is the seeded part.
* The ledger rows are written only by the registered writers, unchanged, through Core's psycopg client:
  ``_record_play_actioned_result`` (ACTIONED), ``record_source_verified_play_result`` (VERIFIED SUCCESS / FAILURE)
  and ``measure_actioned_row`` after the window closes (INCONCLUSIVE).

Writes a session JSON (synthetic login, workspace ids, Goal ids per case) for the readback and browser steps.
Run from ``backend/`` with PYTHONPATH=. ; env MSP_LOCAL_CONFIG, DBURL, BACKEND_URL, OUT.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
from psycopg.types.json import Jsonb

sys.path.insert(0, ".")
from app.outcome_packs.registry import recipes_for_action  # noqa: E402
from app.plays.verification import SourceVerificationEvidence, record_source_verified_play_result  # noqa: E402
from app.services import execution_outcome as eo  # noqa: E402
from app.services import play_outcome_measurement as measurement  # noqa: E402
from app.services.execution_outcome import ExecutionOutcomeEvent  # noqa: E402
from app.services.play_outcome_measurement import claim_key  # noqa: E402
from tests.db.test_objective_progress_assistant_read_pg import Client  # noqa: E402

config = json.loads(Path(os.environ["MSP_LOCAL_CONFIG"]).read_text())
backend = os.environ["BACKEND_URL"]
ACTION = "freshservice.tickets.update_status"
(_PACK, RECIPE), = recipes_for_action(ACTION)
REQUIRED = sorted(c.metric_key for c in RECIPE.contributions)
VALUES = {"tickets_resolved": 1.0, "tickets_resolved_within_sla": 1.0, "tickets_rescued": 1.0, "mttr": 240.0, "mtta": 15.0}
assert REQUIRED == sorted(VALUES), REQUIRED


def identity():
    login = {"email": f"int-{uuid4().hex}@example.test", "password": uuid4().hex}
    with httpx.Client(base_url=config["API_URL"], headers={"apikey": config["ANON_KEY"]}, trust_env=False) as a:
        assert a.post("/auth/v1/signup", json=login).is_success
        tok = a.post("/auth/v1/token", params={"grant_type": "password"}, json=login).json()
    login["userId"] = tok["user"]["id"]
    return login, {"Authorization": "Bearer " + tok["access_token"]}


api = httpx.Client(base_url=backend, trust_env=False, timeout=60)


def workspace(headers):
    orgs = api.get("/api/organizations", headers=headers).json()["organizations"]
    assert len(orgs) == 1, orgs
    return orgs[0]["id"], orgs[0]["name"]


owner, owner_auth = identity()
outsider, outsider_auth = identity()
org, org_name = workspace(owner_auth)
other_org, _ = workspace(outsider_auth)
owner_auth["x-org-id"], outsider_auth["x-org-id"] = org, other_org
for headers in (owner_auth, outsider_auth):  # the user-facing "skip setup" call, so /goals opens directly
    assert api.post("/api/onboarding/skip", headers=headers).is_success
wf = api.post("/api/workflows", headers=owner_auth, json={"name": "SLA rescue (seeded readback)"})
assert wf.is_success, wf.text
wf_id = wf.json().get("id") or wf.json().get("workflow", {}).get("id")

db = psycopg.connect(os.environ["DBURL"], autocommit=True)
client = Client(db)

# Seam observed on the development schema: POST /api/workflows writes workflow_defs, but
# schema_sync's mirror into the contract `workflows` table fails (PGRST204: no 'version'
# column), and workflow_runs.workflow_id references `workflows`. The seed copies the
# created definition into `workflows` so the seeded runs can reference it.
mirrored = db.execute("SELECT 1 FROM workflows WHERE id=%s", (wf_id,)).fetchone()
SEAM_WORKFLOW_MIRROR_MISSING = mirrored is None
if SEAM_WORKFLOW_MIRROR_MISSING:
    db.execute("""INSERT INTO workflows(id,org_id,name,status,environment,created_by)
                  SELECT id,org_id,name,'active','production',created_by FROM workflow_defs WHERE id=%s""", (wf_id,))

CASES = {
    "partial": {"statement": "Resolve 10 more tickets within SLA this month (seeded readback, partial)"},
    "terminal_no_credit": {"statement": "Resolve 10 more tickets within SLA this month (seeded readback, terminal no-credit)"},
    "fully_credited": {"statement": "Resolve 10 more tickets within SLA this month (seeded readback, fully credited)"},
}
TICKETS = {"partial": 4201, "terminal_no_credit": 4202, "fully_credited": 4203}


def seed_run(goal_id, env_id, env_name, ticket):
    run_id, receipt_id = str(uuid4()), str(uuid4())
    definition = {"steps": [{"id": "write-1", "type": "invoke_tool", "config": {"action": ACTION}}],
                  "_core_objective_binding": {"version": 1, "action": ACTION,
                                              "arguments": {"ticket_id": ticket, "status": 4}}}
    # The insert trigger bind_workflow_run_environment_at_insert only admits an
    # Objective run at pending_approval with its bound environment, as the
    # product creates it; the seed then moves it to approved/completed.
    db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,run_type,status,approval_status,definition_snapshot,parameters,
                                            environment,environment_id,triggered_by,run_hash)
                  VALUES (%s,%s,%s,'execute','pending_approval','pending_approval',%s,%s,%s,%s,%s,%s)""",
               (run_id, org, wf_id, Jsonb(definition), Jsonb({
                   "_core_objective_environment": env_id,
                   "play": {"key": "sla-rescue", "version": "1", "objective_id": goal_id}}), env_name, env_id, owner["userId"], f"seeded-readback-{run_id}"))
    db.execute("UPDATE workflow_runs SET approval_status='approved', status='completed', completed_at=now() WHERE id=%s",
               (run_id,))
    db.execute("""INSERT INTO write_invoke_idempotency(id,org_id,idempotency_key,invoke_action,status,claim_generation,
                      authority_run_id,dispatch_claim_generation,dispatch_committed_at)
                  VALUES (%s,%s,%s,%s,'completed',1,%s,1,now() - interval '2 hours')""",
               (receipt_id, org, f"invoke:{run_id}", ACTION, run_id))
    return run_id, receipt_id


def actioned(run_id, ticket):
    event = ExecutionOutcomeEvent(org_id=org, status="completed", source="api", run_id=run_id, workflow_id=wf_id,
                                  metadata={"connector_output_refs": [
                                      {"success": True, "invoke_action": ACTION, "ticket_id": ticket}]})
    assert eo._record_play_actioned_result(client, event, "completed",
                                           (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()) is True
    row, = [r[0] for r in db.execute("""SELECT to_jsonb(e.*) FROM intelligence_outcome_events e
        WHERE metadata->>'verification_state'='ACTIONED' AND workflow_run_id=%s""", (run_id,)).fetchall()]
    return row


def decide(row, goal_id, metric, success=True):
    meta = row["metadata"]
    cand = meta["source_record_candidates"][0]
    ck = claim_key(metric, cand["system"], cand["record_type"], cand["record_id"])
    record_source_verified_play_result(
        client, org_id=org, actioned_outcome_id=row["id"],
        evidence=SourceVerificationEvidence(system=cand["system"], record_type=cand["record_type"],
                                            record_id=cand["record_id"], method=RECIPE.verification_method,
                                            observed_at=datetime.now(timezone.utc).isoformat(), baseline_value=0.0,
                                            result_value=VALUES[metric], outcome_type="business_metric",
                                            metric_key=metric, unit="count"),
        success=success,
        extra_metadata={"claim_key": ck, "decision_key": f"{row['id']}|{ck}", "recipe_key": RECIPE.key,
                        "objective_id": goal_id, "governed_receipt": meta["governed_receipt"],
                        "counted_in_total": bool(success), "measurement_engine": "outcome_pack_recipe/v1"})


def close_window(row):
    """Window closed with no source record: the engine decides every still-undecided measurement INCONCLUSIVE."""
    created = datetime.fromisoformat(str(row["created_at"]).replace("Z", "+00:00"))
    late = created + timedelta(days=RECIPE.measure_window_days + 1)
    measurement.measure_actioned_row(client, org, row, reader=lambda *_a, **_k: {"current": None}, now=late)


out = {"seeded": True, "seamWorkflowMirrorMissing": SEAM_WORKFLOW_MIRROR_MISSING, "owner": owner, "outsider": outsider, "orgId": org, "orgName": org_name,
       "otherOrgId": other_org, "workflowId": wf_id, "cases": {}}
for case, spec in CASES.items():
    created = api.post("/api/goals/objectives", headers=owner_auth, json={"statement": spec["statement"]})
    assert created.is_success, created.text
    body = created.json()
    goal_id, env_id = body["objectiveId"], body["contract"]["environmentId"]
    env_name = db.execute("SELECT name FROM environments WHERE id=%s", (env_id,)).fetchone()[0]
    run_id, receipt_id = seed_run(goal_id, env_id, env_name, TICKETS[case])
    row = actioned(run_id, TICKETS[case])
    if case == "partial":
        for m in ("tickets_resolved", "tickets_resolved_within_sla", "tickets_rescued", "mttr"):
            decide(row, goal_id, m)
    elif case == "terminal_no_credit":
        for m in ("tickets_resolved", "tickets_rescued", "mttr"):
            decide(row, goal_id, m)
        decide(row, goal_id, "tickets_resolved_within_sla", success=False)
        close_window(row)
    else:
        for m in REQUIRED:
            decide(row, goal_id, m)
    out["cases"][case] = {"goalId": goal_id, "statement": spec["statement"], "metricKey": body["contract"]["metricKey"], "runId": run_id,
                          "receiptId": receipt_id, "actionedId": row["id"]}
    print("SEEDED", case, goal_id, flush=True)

Path(os.environ["OUT"]).write_text(json.dumps(out, indent=2))
print("SESSION_WRITTEN", os.environ["OUT"])
