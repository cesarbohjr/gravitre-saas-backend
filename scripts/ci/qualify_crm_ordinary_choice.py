"""Local TestClient contract only. No experiment, outcome history or product route."""
from contextvars import ContextVar
from pathlib import Path

import psycopg
import pytest
from fastapi import Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict
from qualify_crm_deal_preflight import (ACCOUNT, CHANGE, CID, DEAL, ENV, OPEN, ORG, PLAYS,
                                        fx, install, signed_goal)
from app.services import objective_execution_scope as scope
from app.services.objective_continuation import mark_member_input_steps, read_continuation_consent
from app.services.objective_decision_lineage import plan_decision_id
from app.services.objective_research_confirmation import execution_blocker

pytestmark = fx.requires_pg
ORDER = ["deal-risk-review", "pipeline-progression", "stalled-deal-recovery",
         "forecast-hygiene", "meeting-next-step-coach", "meeting-to-opportunity"]


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revisionId: str
    decisionId: str
    playKey: str


def require(valid):
    if not valid:
        raise HTTPException(409, "Ordinary choice unavailable")


def decision(goal, rev, key):
    return plan_decision_id(org_id=ORG, objective_id=goal, revision_id=rev, step_key=key)


def options(client, goal, settings, rev):
    loaded = fx.composer.load_objective(client, ORG, goal)
    require(loaded and loaded["status"] in ("draft", "active") and loaded["plan"]["id"] == rev)
    require(scope.objective_environment_id(client, ORG, ENV, loaded) == fx.ENV_ID)
    plan, metrics = loaded["plan"], loaded["success_metrics"]
    contract = metrics["contract"]
    require(not metrics.get("continuation") and not metrics.get("promotion"))
    require(not contract.get("targetConfirmation") and not execution_blocker(loaded, rev))
    require(plan["estimated_impact"].get("bindingDispatchable") is not False)
    require((contract["metricKey"], contract["sourceSystem"], contract["verificationRecipe"])
            == ("deals_won", "hubspot", "crm-deal-progress"))
    steps = fx.composer.measurement_steps(plan["proposed_steps"], contract)
    require([s["playKey"] for s in steps] == ORDER and steps[0]["measurementEligibility"] == "advisory")
    installs = fx.composer.org_context(client, ORG, environment_name=ENV)["playInstallations"]
    requests = fx.composer.execution_requests(steps, installs, goal)
    mark_member_input_steps(client, settings, ORG, ENV, requests, {"playInstallations": installs})
    full = [r for r in requests if r["state"] == "runnable"]
    require([r["playKey"] for r in full] == list(PLAYS))
    for item in full:
        step = steps[ORDER.index(item["playKey"])]
        require(step["movesPrimary"] and step["measurementEligibility"] == "receipt_required")
        require(step["capabilityActions"]["crm.deal.update"] == "hubspot.deals.update")
    return plan, full


def mount(patch, db, client, settings, app):
    # Only this signed test request can supply a selected claim to the adapter.
    selected = ContextVar("ordinary_choice", default=None)
    reserve = fx.plays.reserve_objective_play

    def insert(store, row, claim):
        try:
            if selected.get() is None:
                return reserve(store, row, claim)  # legacy bulk, trigger still mandatory
            require(store is client and selected.get() == claim)
            with db.transaction():
                require(db.execute("SELECT id FROM goals WHERE org_id=%s AND id=%s FOR UPDATE",
                                   (ORG, claim.objective_id)).fetchone())
                require(db.execute("""SELECT role FROM organization_members WHERE org_id=%s
                    AND user_id=%s FOR SHARE""", (ORG, claim.actor_id)).fetchall() == [("admin",)])
                require(db.execute("""SELECT id::text,config->>'hub_id' FROM connectors
                    WHERE org_id=%s AND environment=%s AND vendor='hubspot' AND status='active'
                      AND deleted_at IS NULL FOR SHARE""", (ORG, ENV)).fetchall() == [(CID, ACCOUNT)])
                require(db.execute("""SELECT id FROM fixture_deal WHERE account=%s AND stage=%s
                    AND writes=0 FOR SHARE""", (ACCOUNT, OPEN)).fetchall() == [(DEAL,)])
                for table in ("play_installations", "workflow_active_versions", "workflow_versions", "goal_plans"):
                    db.execute(f"SELECT 1 FROM {table} WHERE org_id=%s FOR SHARE", (ORG,)).fetchall()
                plan, full = options(client, claim.objective_id, settings, claim.revision)
                require(full[claim.index]["installationId"] == row["installation_id"])
                require(scope.objective_claims(org_id=ORG, environment_id=fx.ENV_ID,
                    actor_id=claim.actor_id, objective_id=claim.objective_id, plan=plan, requests=full,
                    key=None)[claim.index].request_digest == claim.request_digest)
                require(not db.execute("""SELECT id FROM play_runs WHERE org_id=%s
                        AND metadata->>'objective_id'=%s""", (ORG, claim.objective_id)).fetchall())
                db.execute("""INSERT INTO fixture_intent VALUES
                    (%s,%s,%s,%s,%s,%s,%s,%s,pg_current_xact_id())""",
                    (ORG, fx.ENV_ID, claim.objective_id, claim.revision, claim.actor_id,
                     claim.key_digest, claim.request_digest, claim.run_id))
                require(reserve(store, row, claim) is None)
        except psycopg.Error as exc:
            if exc.sqlstate not in ("P7601", "23505"):
                raise
            raise scope.ObjectiveClaimConflict("Revision already elected") from exc

    patch.setattr(fx.plays, "reserve_objective_play", insert)

    @app.post("/api/goals/objectives/{goal}/execute-one")
    async def choose(goal: str, body: Choice, member=Depends(fx.goals.require_org_member),
                     env=Depends(fx.goals.get_environment_context), key: str = Header(alias="Idempotency-Key"),
                     reviewer=Depends(fx.goals.goal_recommendation_reviewer)):
        user, org, role = member
        require(org == ORG and env == ENV and role == "admin")
        rev, play = body.revisionId, body.playKey
        plan, full = options(client, goal, settings, rev)
        require(body.decisionId == decision(goal, rev, play))
        try:
            claims = scope.objective_claims(org_id=org, environment_id=fx.ENV_ID,
                actor_id=user["user_id"], objective_id=goal, plan=plan, requests=full, key=key)
            matches = [(r, c) for r, c in zip(full, claims, strict=True) if r["playKey"] == play]
            require(len(matches) == 1)
            request, claim = matches[0]
            prior = db.execute("""SELECT i.selected::text,i.actor::text,i.key_hash,i.vector,
                p.metadata,to_jsonb(p.workflow_run_ids),p.play_key FROM fixture_intent i
                LEFT JOIN play_runs p ON p.id=i.selected WHERE i.org=%s AND i.workspace=%s
                AND i.goal=%s AND i.revision=%s""", (org, fx.ENV_ID, goal, rev)).fetchall()
            if prior:
                row, = prior
                require(row[:4] == (claim.run_id, claim.actor_id, claim.key_digest, claim.request_digest))
                require(row[4]["objective_execution"] == {**claim.marker(), "mode": "single"}
                        and row[4]["decision_id"] == body.decisionId and row[6] == play and len(row[5]) == 1)
                return {"playRunId": claim.run_id, "workflow": row[5][0], "replay": True}
            token = selected.set(claim)
            try:
                result = await fx.plays._run_play(play, fx.plays.RunPlayRequest(
                    installationId=request["installationId"], objectiveId=goal, capabilityVendors=request["capabilityVendors"],
                    planRevisionId=rev, decisionId=body.decisionId), member=member, environment_name=env,
                    settings=settings, objective_claim=claim, reviewer=reviewer)
            finally:
                selected.reset(token)
            require(not result.get("objectiveReplay") and result["status"] == "awaiting_approval")
            workflow, = result["workflowRuns"]
            require(workflow["approvalRequired"] and result["playRunId"] == claim.run_id)
            return {"playRunId": claim.run_id, "workflow": workflow["runId"], "replay": False}
        except scope.ObjectiveClaimConflict as exc:
            raise HTTPException(409, "Conflicting ordinary choice") from exc


@pytest.mark.parametrize("first", [*PLAYS, "bulk"])
def test_ordinary(monkeypatch, record_property, first):
    with signed_goal(monkeypatch) as case:
        db, client, settings, http, member, reviewer, _, route, goal, plan = case
        workflows = {k: install(db, client, http, member, k, goal) for k in PLAYS}
        rev = plan["id"]
        _, full = options(client, goal, settings, rev)
        assert not read_continuation_consent(fx.composer.load_objective(client, ORG, goal), environment_id=fx.ENV_ID)
        key = first if first in PLAYS else list(PLAYS)[1]
        other, = [k for k in PLAYS if k != key]
        body = dict(revisionId=rev, playKey=key, decisionId=decision(goal, rev, key))
        headers = {**member, "Idempotency-Key": "ordinary-bound"}
        url = f"{route}/{goal}/execute"
        single = url + "-one"
        assert http.post(single, headers=headers, json=body).status_code == 404
        # Exercise the production ticket gate with IDs from this actual plan.
        version, = db.execute("SELECT active_version_id FROM workflow_active_versions WHERE workflow_id=%s",
                              (workflows[key],)).fetchone()
        trigger = fx.admission.TicketTrigger(fx.admission.RescueScope(objective_id=goal, revision_id=rev,
            installation_id=full[list(PLAYS).index(key)]["installationId"], version_id=version,
            connector_id=CID, environment_id=fx.ENV_ID, environment=ENV),
            fx.admission.ThresholdEvent(workflow_id=workflows[key], event_id="fixture", ticket_id="42",
                                        sla_minutes_remaining=60), fx.REQUESTER, ORG, "fixture")
        for vector in (full, *([r] for r in full)):
            with pytest.raises(HTTPException) as refusal:
                trigger.check_plan(vector, fx.ENV_ID, rev)
            assert refusal.value.status_code == 409
        db.execute((fx.MIGRATIONS / "20261207050000_objective_play_key_replay_fence.sql").read_text())
        db.execute(Path(__file__).with_name("crm_ordinary_fixture.sql").read_text())
        mount(monkeypatch, db, client, settings, http.app)
        assert http.post(single, json=body).status_code == 401
        assert http.post(single, headers={**headers, "x-org-id": fx.OTHER_ORG}, json=body).status_code == 403
        for bad in ({"playKey": other}, {"revisionId": fx.OTHER_ORG},
                    {"playKey": ORDER[0], "decisionId": decision(goal, rev, ORDER[0])}):
            assert http.post(single, headers=headers, json={**body, **bad}).status_code == 409
        with psycopg.connect(db.info.dsn, autocommit=True) as fresh:
            def counts():
                return fresh.execute("""SELECT (SELECT count(*) FROM fixture_intent),
                  (SELECT count(*) FROM play_runs),(SELECT count(*) FROM workflow_runs),
                  (SELECT count(*) FROM write_invoke_idempotency),(SELECT writes FROM fixture_deal),
                  (SELECT count(*) FROM strategy_performance_records),
                  (SELECT count(*) FROM domain_event_outbox WHERE event_type=%s)""",
                  (fx.admission.ADMISSION,)).fetchone()

            assert counts() == (0,)*7
            record_property("ordinary", "saved six, two ready, no continuation or prepared revision, ticket rejected")
            bulk = dict(revisionId=rev, decisionId=body["decisionId"])
            if first == "bulk":
                result = http.post(url, headers=headers, json=bulk)
                assert result.status_code == 200 and result.json()["started"] == list(PLAYS)
                assert http.post(single, headers=headers, json=body).status_code == 409
                assert http.post(url, headers=headers, json=bulk).json()["started"] == []
                assert counts() == (1, 2, 2, 0, 0, 0, 0)
                assert fresh.execute("SELECT status FROM workflow_runs").fetchall() == [("pending_approval",)]*2
                record_property("ordinary", "bulk first preserves both pending, single refused and bulk replay stable")
                return

            result = http.post(single, headers=headers, json=body)
            assert result.status_code == 200 and not result.json()["replay"]
            play, run = result.json()["playRunId"], result.json()["workflow"]
            assert counts() == (1, 1, 1, 0, 0, 0, 0)
            (meta,) = fresh.execute("""SELECT metadata FROM play_runs WHERE id=%s AND play_key=%s
                AND created_by=%s AND to_jsonb(workflow_run_ids)->>0=%s""", (play,key,fx.REQUESTER,run)).fetchone()
            assert meta["objective_execution"]["index"] == list(PLAYS).index(key)
            assert meta["decision_id"] == body["decisionId"] and meta["plan_revision_id"] == rev
            assert fresh.execute("SELECT id::text,workflow_id::text,status FROM workflow_runs").fetchall() == [
                (run, workflows[key], "pending_approval")]
            alternate = dict(body, playKey=other, decisionId=decision(goal, rev, other))
            assert http.post(single, headers=headers, json=alternate).status_code == 409
            for actor in (headers, {**headers, "Idempotency-Key": "changed"},
                          {**reviewer, "Idempotency-Key": "ordinary-bound"}):
                assert http.post(url, headers=actor, json=bulk).status_code == 409
                if actor != headers:
                    assert http.post(single, headers=actor, json=body).status_code == 409
            assert counts() == (1, 1, 1, 0, 0, 0, 0)
            path = f"/api/workflows/runs/{run}"
            assert http.post(path+"/approve", headers=member, json={}).status_code == 403
            assert http.post(path+"/approve", headers=reviewer, json={}).json()["status"] == "awaiting_approval"
            def params():
                return fresh.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (run,)).fetchone()[0]
            shown, = params()["_graph_execution"]["approval_context"]["proposed_writes"]
            assert shown["arguments"] == {"connector_id": CID, "deal_id": DEAL, "properties": CHANGE}
            assert shown["invoke_action"] == "hubspot.deals.update"
            approved = {"decision": "approved"}
            assert http.post(path+"/resume", headers=member, json=approved).status_code == 403
            assert counts() == (1, 1, 1, 0, 0, 0, 0)
            assert http.post(path+"/resume", headers=reviewer, json=approved).json()["status"] == "completed"
            seal, = params()[fx.APPROVAL_SCOPE_KEY][fx.GATE_SEALS_KEY]
            assert all(shown[k] == seal[k] for k in ("arguments", "invoke_action", "fingerprint"))
            def receipt():
                (identity, source), = fresh.execute("""SELECT id,original_args->'_approved_measurement_source'
                    FROM write_invoke_idempotency WHERE authority_run_id=%s AND status='completed' AND org_id=%s
                    AND connector_id=%s AND invoke_action='hubspot.deals.update' AND dispatch_committed_at IS NOT NULL
                    AND dispatch_claim_generation=claim_generation""", (run, ORG, CID)).fetchall()
                assert source == dict(account=ACCOUNT, connector_id=CID, environment=ENV, record_id=DEAL)
                assert fresh.execute("SELECT stage,next_step FROM fixture_deal").fetchone() == (OPEN, CHANGE["hs_next_step"])
                assert counts() == (1, 1, 1, 1, 1, 0, 0)
                assert fresh.execute("SELECT proposed_steps FROM goal_plans").fetchall() == [(plan["proposed_steps"],)]
                return identity
            saved = receipt()
            assert http.post(single, headers=headers, json=body).json() == {**result.json(), "replay": True}
            assert http.post(path+"/resume", headers=reviewer, json=approved).status_code == 400
            assert receipt() == saved
            record_property("ordinary", "single original slot, conflicting bulk refused, separate approval and stable receipt")
