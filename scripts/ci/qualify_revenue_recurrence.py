"""Synthetic won_revenue recurrence only. Protocol frozen at 1a51bc8f, no rival execution."""
import asyncio
import json
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from app.services import objective_capability_composer as composer
from app.services import strategy_performance_ledger as ranking
from tests.db.test_nexus_signed_goal_decision_proof_pg import _ReadClient
from qualify_sales_next_step_restart import (
    ACCOUNT, ACTION, CHANGE, CID, DEAL, ENV, OPEN, ORG, PLAY, application,
    attribution, durable_outputs, fx, hubspot, install, journal_storage,
    ordinary_setup, plan_decision_id, signed, signed_goal,
)
from scheduler_tick import run_product_tick

pytestmark = fx.requires_pg
RIVAL = "stalled-deal-recovery"
ORDER = [PLAY, RIVAL, "deal-risk-review", "forecast-hygiene", "meeting-next-step-coach",
         "meeting-to-opportunity"]
IDS = [str(9001000 + n) for n in range(6)]
GOAL = dict(statement="Win USD 10000 in revenue next week", metricKey="won_revenue",
            target=10000, targetCurrency="USD", period="week")
HOUR = timedelta(hours=1)


class EvidenceClient(fx.InstalledClient):
    """Same SQL transport for the ledger and dated joins as verify_loss."""
    def table(self, name):
        if name in {"intelligence_outcome_events", "intelligence_learning_signals",
                    "strategy_performance_records"}:
            return _ReadClient(self.db).table(name)
        return super().table(name)


def bind_reader(mp, client, settings):
    mp.setattr(ranking, "_ledger", None)
    mp.setattr(ranking, "get_settings", lambda: settings)
    mp.setattr(ranking, "get_supabase_client", lambda profile: client if profile is settings else None)
    mp.setattr(attribution, "get_supabase_client", lambda _: client)


def fixture_records(mp, db):
    """Extend the ordinary single synthetic source to six separately addressable deals."""
    assert DEAL == IDS[0] and CHANGE == {"hs_next_step": "Schedule a follow-up"}
    db.execute("ALTER TABLE fixture_deal ADD COLUMN closed_at timestamptz")
    for rid in IDS[1:]:
        db.execute("""INSERT INTO fixture_deal(account,id,stage,writes,last_activity)
            SELECT account,%s,stage,0,last_activity FROM fixture_deal WHERE account=%s AND id=%s""",
                   (rid, ACCOUNT, DEAL))
    original = hubspot._request
    searches, reads, writes = [], [], []

    def record(rid):
        stage, step, activity, closed = db.execute("""
            SELECT stage,next_step,last_activity,closed_at FROM fixture_deal WHERE account=%s AND id=%s
        """, (ACCOUNT, rid)).fetchone()
        created = (activity - timedelta(days=20)).isoformat()
        props = dict(dealname="Stalled fixture " + rid, pipeline="default", dealstage=stage,
                     createdate=created, amount="1000", deal_currency_code="USD",
                     hs_is_closed=str(stage != OPEN).lower(), hs_is_closed_won="false")
        if step:
            props["hs_next_step"] = step
        if closed:
            props["closedate"] = closed.isoformat()
        return dict(id=rid, properties=props, createdAt=created, updatedAt=(closed or activity).isoformat())

    def request(method, path, access_token, *, json_body=None, **kwargs):
        assert access_token == "synthetic-only"
        if (method, path) == ("GET", "/crm/v3/pipelines/deals"):
            return original(method, path, access_token)
        if (method, path) == ("POST", "/crm/v3/objects/deals/search"):
            rows = [record(rid) for rid in IDS]
            searches.append(rows)
            return {"results": rows, "total": len(rows)}
        rid = path.rsplit("/", 1)[-1]
        assert rid in IDS and path == f"/crm/v3/objects/deals/{rid}"
        if method == "PATCH":
            assert kwargs["retries"] == 0 and json_body == {"properties": CHANGE}
            writes.append(rid)
            assert db.execute("""UPDATE fixture_deal SET next_step=%s,writes=writes+1
                WHERE account=%s AND id=%s AND stage=%s AND writes=0 AND next_step IS NULL""",
                (CHANGE["hs_next_step"], ACCOUNT, rid, OPEN)).rowcount == 1
        else:
            assert method == "GET"
            reads.append((rid, record(rid)["properties"]["dealstage"]))
        return record(rid)

    async def analysis(*args, **kwargs):
        # Same synthetic agent boundary as the ordinary fixture. Only select an
        # observed open, inactive deal still missing its next step.
        row = next(r for r in searches[-1] if r["properties"]["dealstage"] == OPEN
                   and not r["properties"].get("hs_next_step")
                   and datetime.fromisoformat(r["updatedAt"]) < datetime.now(UTC) - timedelta(days=30))
        answer = json.dumps({"deal_id": row["id"], "properties": CHANGE})
        return {"source_output": {"answer": answer, "summary": "Follow up", "tool_calls": []},
                "summary": "Follow up"}

    mp.setattr(hubspot, "_request", request)
    mp.setattr(fx.handlers, "execute_agent_step_with_handoff", analysis)
    return reads, writes


def response(req):
    assert req.status_code == 200, (req.request.url.path, req.status_code)
    return req.json()


def check_plan(view, goal, rev):
    assert (view["objectiveId"], view["revisionId"], view["metricKey"]) == (goal, rev, "won_revenue")
    by_key = {s["playKey"]: s for s in view["plan"]}
    assert len(view["plan"]) == len(by_key) == len(ORDER) and set(by_key) == set(ORDER)
    for key in (PLAY, RIVAL):
        s = by_key[key]
        assert s["status"] == "ready" and s["movesPrimary"] and s["measurementEligibility"] == "receipt_required"
        assert s["capabilityActions"]["crm.deal.update"] == ACTION
        assert s["capabilityActions"]["crm.pipeline.open.read"] == "hubspot.deals.search"
        assert {"approval": "always", "capability": "crm.deal.update"} in s["approvals"]
    return list(by_key)


def act(http, route, actors, audit, goal, rev, rid, workflow):
    member, reviewer, approver = actors
    url = f"{route}/{goal}"
    view = response(http.get(url + "/progress", headers=member))
    assert check_plan(view, goal, rev) == ORDER
    decision = plan_decision_id(org_id=ORG, objective_id=goal, revision_id=rev, step_key=PLAY)
    body = {"revisionId": rev, "decisionId": decision}

    def execute():
        data = response(http.post(url + "/execute", headers={**member, "Idempotency-Key": "revenue-" + rid},
                                  json=body))
        step, = [s for s in data["steps"] if s["playKey"] == PLAY]
        return data["started"], step

    started, step = execute()
    assert started == [PLAY] and step["state"] == "started"
    play = step["playRunId"]
    (runs, meta), = audit.execute("""SELECT to_jsonb(workflow_run_ids),metadata FROM play_runs
        WHERE id=%s AND org_id=%s AND created_by=%s AND play_key=%s""", (play, ORG, fx.REQUESTER, PLAY)).fetchall()
    run, = runs
    assert (meta["objective_id"], meta["plan_revision_id"], meta["decision_id"]) == (goal, rev, decision)
    assert meta["objective_execution"]["environment_id"] == fx.ENV_ID
    path = f"/api/workflows/runs/{run}"

    def state():
        return audit.execute("""SELECT status,parameters FROM workflow_runs
            WHERE id=%s AND org_id=%s AND workflow_id=%s AND environment=%s AND triggered_by=%s""",
            (run, ORG, workflow, ENV, fx.REQUESTER)).fetchone()

    assert state()[0] == "pending_approval"
    assert http.post(path + "/approve", headers=member, json={}).status_code == 403
    assert response(http.post(path + "/approve", headers=reviewer, json={}))["status"] == "awaiting_approval"
    shown, = state()[1]["_graph_execution"]["approval_context"]["proposed_writes"]
    assert shown["invoke_action"] == ACTION
    assert shown["arguments"] == {"connector_id": CID, "deal_id": rid, "properties": CHANGE}
    approval = {"decision": "approved"}
    assert http.post(path + "/resume", headers=member, json=approval).status_code == 403
    assert audit.execute("SELECT stage,writes,next_step FROM fixture_deal WHERE id=%s", (rid,)).fetchone() == (OPEN, 0, None)
    assert response(http.post(path + "/resume", headers=approver, json=approval))["status"] == "completed"
    status, params = state()
    assert status == "completed"
    seal, = params[fx.APPROVAL_SCOPE_KEY][fx.GATE_SEALS_KEY]
    assert all(seal[k] == shown[k] for k in ("invoke_action", "arguments", "fingerprint"))
    repeated, previous = execute()
    assert repeated == [] and previous["state"] == "existing_execution" and previous["playRunId"] == play
    assert http.post(path + "/resume", headers=approver, json=approval).status_code == 400
    assert audit.execute("SELECT stage,writes,next_step FROM fixture_deal WHERE id=%s", (rid,)).fetchone() == (
        OPEN, 1, CHANGE["hs_next_step"])
    (receipt, source), = audit.execute("""SELECT id::text,original_args->'_approved_measurement_source'
        FROM write_invoke_idempotency WHERE org_id=%s AND authority_run_id=%s AND status='completed'
        AND invoke_action=%s AND connector_id=%s AND dispatch_committed_at IS NOT NULL
        AND dispatch_claim_generation=claim_generation""", (ORG, run, ACTION, CID)).fetchall()
    assert source == dict(account=ACCOUNT, connector_id=CID, environment=ENV, record_id=rid)
    (event, fact), = audit.execute("""SELECT id::text,metadata FROM intelligence_outcome_events
        WHERE workflow_run_id=%s AND metadata->>'verification_state'='ACTIONED'""", (run,)).fetchall()
    assert fact["governed_receipt"]["receiptId"] == receipt and fact["governed_receipt"]["source"] == source
    return dict(goal=goal, rev=rev, decision=decision, run=run, play=play, event=event, receipt=receipt,
                source=source)


def assert_effects(db, actions):
    assert db.execute("""SELECT (SELECT count(*) FROM play_runs), (SELECT count(*) FROM workflow_runs),
        (SELECT count(*) FROM write_invoke_idempotency), (SELECT sum(writes) FROM fixture_deal),
        (SELECT count(*) FROM intelligence_outcome_events WHERE metadata->>'verification_state'='ACTIONED')
    """).fetchone() == (6,) * 5
    assert db.execute("SELECT id,writes,next_step FROM fixture_deal ORDER BY id").fetchall() == [
        (rid, 1, CHANGE["hs_next_step"]) for rid in IDS]
    assert set(db.execute("""SELECT id::text,authority_run_id::text,original_args->'_approved_measurement_source'->>'record_id'
        FROM write_invoke_idempotency WHERE status='completed' AND invoke_action=%s""", (ACTION,)).fetchall()) == {
        (a["receipt"], a["run"], rid) for rid, a in actions.items()}


def observe(db, actions, closed, now):
    """Reopen the source, verified event, signal and scoped vote. Never write learning rows."""
    assert_effects(db, actions)
    results = db.execute("""SELECT id::text,metadata FROM intelligence_outcome_events
        WHERE metadata ? 'verified_from_actioned_outcome_id' AND metadata->>'metric_key'='won_revenue'
        ORDER BY id""").fetchall()
    votes = db.execute("""SELECT id::text,metadata,created_at FROM strategy_performance_records
        WHERE segment_key='objective:won_revenue' AND strategy_key='play:pipeline-progression'
        AND outcome_polarity='loss' AND org_id=%s ORDER BY id""", (ORG,)).fetchall()
    assert len(results) == len(votes) == len(closed)
    assert db.execute("""SELECT count(*) FROM strategy_performance_records
        WHERE segment_key='objective:won_revenue'""").fetchone() == (len(closed),)
    assert db.execute("""SELECT id,closed_at FROM fixture_deal WHERE stage='closedlost'
        ORDER BY id""").fetchall() == sorted(closed.items())
    by_record = {}
    for result, meta in results:
        rid = meta["measurement_source"]["record_id"]
        a = actions[rid]
        assert rid in closed and rid not in by_record
        assert meta["verified_from_actioned_outcome_id"] == a["event"]
        assert meta["governed_receipt"]["receiptId"] == a["receipt"]
        assert meta["measurement_source"] == a["source"] and meta["objective_id"] == a["goal"]
        assert meta["play_key"] == PLAY and meta["recipe_key"] == "crm-deal-progress"
        assert meta["verification_state"] == "VERIFIED FAILURE" and meta["source_of_record_verified"] is True
        assert meta["currency"] == "USD" and meta["business_effective_date"] == closed[rid].date().isoformat()
        assert meta["counted_in_total"] is False
        (signal,), = db.execute("""SELECT id::text FROM intelligence_learning_signals
            WHERE metadata->>'verified_result_id'=%s AND polarity='negative' AND org_id=%s""",
            (result, ORG)).fetchall()
        (vote, evidence, measured), = [v for v in votes if v[1]["verified_result_id"] == result]
        assert evidence["objective_id"] == a["goal"] and evidence["plan_revision_id"] == a["rev"]
        assert evidence["governed_receipt_id"] == a["receipt"]
        assert evidence["measurement_environment_id"] == fx.ENV_ID and evidence["measurement_environment"] == ENV
        assert closed[rid] <= measured <= now and datetime.fromisoformat(evidence["delivered_at"]) <= now
        shadow = evidence["learning_candidate"]
        assert shadow["state"] == "shadow" and shadow["policy"] == "verified-play-ranking/v1"
        by_record[rid] = dict(result=result, vote=vote, signal=signal, candidate=shadow["id"])
    assert set(by_record) == set(closed)
    assert len({x["candidate"] for x in by_record.values()}) == len(closed)
    return by_record


def read_plan(db, goal, rev):
    (contract, steps, impact), = db.execute("""SELECT g.success_metrics->'contract',p.proposed_steps,p.estimated_impact
        FROM goals g JOIN goal_plans p ON p.goal_id=g.id AND p.org_id=g.org_id
        WHERE g.id=%s AND p.id=%s AND g.org_id=%s""", (goal, rev, ORG)).fetchall()
    assert contract["environmentId"] == impact["environmentId"] == fx.ENV_ID
    assert contract["metricKey"] == "won_revenue" and contract["verificationRecipe"] == "crm-deal-progress"
    assert contract["sourceSystem"] == "hubspot"
    assert contract["target"]["value"] == 10000 and contract["target"]["currency"] == "USD"
    assert contract["target"]["period"] == "week"
    return contract, steps, impact


def check_evidence(snapshot, expected):
    _, steps, impact = snapshot
    selection = impact["strategySelection"]
    assert selection["evidenceUsed"] is (len(expected) >= 5)
    assert sorted(selection["learningCandidateIds"]) == sorted(v["candidate"] for v in expected.values())
    step, = [s for s in steps if s["playKey"] == PLAY]
    e = step["strategyEvidence"]
    assert e["decidedSamples"] == len(expected) and e["winRate"] == 0
    assert sorted(e["learningCandidateIds"]) == sorted(selection["learningCandidateIds"])
    rows = {s["playKey"]: s for s in impact["strategyComparison"]["candidates"]}
    assert rows[PLAY]["evidenceState"] == ("qualified" if len(expected) == 5 else "insufficient")
    assert rows[RIVAL]["decidedSamples"] == 0 and rows[RIVAL]["evidenceState"] == "insufficient"


def arm(dsn, pg, settings, name, clock, goal, predecessor, route, before, actions, expected, closed):
    enabled = name == "reuse_on"
    profile = settings.model_copy(update={"objective_verified_reuse_qualification_enabled": enabled})
    with psycopg.connect(dsn, dbname=name, autocommit=True) as db, pytest.MonkeyPatch.context() as mp:
        db.execute("SET request.jwt.claim.role='service_role'")
        client = EvidenceClient(db, pg)
        bind_reader(mp, client, profile)
        mp.setattr(composer, "_now", lambda: clock)
        assert read_plan(db, goal, predecessor) == before
        assert observe(db, actions, closed, clock) == expected
        member = signed(fx.REQUESTER, profile)
        url = f"{route}/{goal}"
        with application(mp, client, profile) as http:
            assert http.get(url + "/progress", headers={**member, "x-org-id": fx.OTHER_ORG}).status_code == 403
            result = response(http.post(url + "/replan", headers=member, json={}))
            revision = result["revisionId"]
            assert revision != predecessor
            view = response(http.get(url + "/progress", headers=member))
        order = check_plan(view, goal, revision)
        with psycopg.connect(dsn, dbname=name) as audit:
            audit.read_only = True
            snapshot = read_plan(audit, goal, revision)
            contract, steps, impact = snapshot
            assert contract == before[0] and steps == view["plan"]
            assert impact["predecessorId"] == predecessor and impact["reason"] == "requested"
            assert datetime.fromisoformat(impact["planned_at"]) == clock
            assert impact["strategyComparison"]["decisionAuthority"] == "recommendation_only"
            assert impact["strategyComparison"]["policy"] == before[2]["strategyComparison"]["policy"]
            assert [r["playKey"] for r in impact["strategyComparison"]["candidates"]] == order
            assert observe(audit, actions, closed, clock) == expected
            if enabled:
                check_evidence(snapshot, expected)
                assert datetime.fromisoformat(impact["strategySelection"]["decisionAt"]) == clock
            else:
                assert not impact.get("strategySelection") and all("strategyEvidence" not in s for s in steps)
            installs = {k: v for k, v in audit.execute("""SELECT play_key,to_jsonb(i)
                FROM play_installations i WHERE org_id=%s AND environment_name=%s AND status='active'""",
                (ORG, ENV)).fetchall()}
            requests = composer.execution_requests(composer.measurement_steps(steps, contract), installs, goal)
            runnable = [r["playKey"] for r in requests if r["state"] == "runnable"]
            starts = audit.execute("""SELECT play_key FROM play_runs WHERE metadata->>'objective_id'=%s""",
                                   (goal,)).fetchall()
            assert not starts
            assert audit.execute("SELECT count(*) FROM workflow_runs WHERE parameters->>'objective_id'=%s", (goal,)).fetchone() == (0,)
            log = dict(goal=goal, predecessor=predecessor, revision=revision, at=clock.isoformat(),
                       order=order, selectedRecommendation=order[0], runnable=runnable,
                       startedPlays=starts, starts=len(starts), siblings=sum(k != order[0] for k, in starts),
                       reviewRequired=view.get("strategyReviewRequired", False),
                       selection=impact.get("strategySelection"), approvalGates=steps[0]["approvals"])
            return snapshot, log


def test_signed_revenue_recurrence(monkeypatch, record_property):
    assert ranking.MIN_SAMPLES_FOR_UCB == 5

    def report(key, data):
        record_property(key, json.dumps(data, sort_keys=True))
        print("REVENUE", key, json.dumps(data, sort_keys=True), flush=True)

    with signed_goal(monkeypatch, dated_sales=True) as case:
        db, initial, settings, http, member, reviewer, _, route, first, plan = case
        pg, dsn = initial.pg, db.info.dsn
        db.execute((fx.MIGRATIONS / "20261207050000_objective_play_key_replay_fence.sql").read_text())
        journal_storage(monkeypatch, db)
        durable_outputs(monkeypatch, initial)
        approver = ordinary_setup(db, settings)
        reads, writes = fixture_records(monkeypatch, db)
        workflow = install(db, initial, http, member, PLAY, None)
        actions = {}
        with psycopg.connect(dsn, autocommit=True) as audit:
            audit.execute("SET default_transaction_read_only=on")
            for i, rid in enumerate(IDS):
                goal, rev = first, plan["id"]
                if i:
                    created = response(http.post(route, headers=member, json={**GOAL, "definitionConfirmed": True}))
                    goal, rev = created["objectiveId"], created["revisionId"]
                a = act(http, route, (member, reviewer, approver), audit, goal, rev, rid, workflow)
                actions[rid] = a
                report("action", a)
                assert writes == IDS[:i + 1]
            for field in ("goal", "rev", "decision", "run", "play", "event", "receipt"):
                assert len({a[field] for a in actions.values()}) == 6
            windows = [read_plan(audit, a["goal"], a["rev"])[0]["target"]["window"] for a in actions.values()]
            assert all(w == windows[0] for w in windows)
            assert_effects(audit, actions)
        http.close()
        client = EvidenceClient(db, pg)
        bind_reader(monkeypatch, client, settings)
        start = datetime.fromisoformat(windows[0]["start"]).replace(tzinfo=UTC)
        end = datetime.fromisoformat(windows[0]["end"]).replace(tzinfo=UTC) + timedelta(days=1)
        now = datetime.now(UTC)
        loss = max(start + 2 * HOUR, now + 48 * HOUR)
        assert start < loss and loss + 10 * HOUR < end
        closed = {}

        def close(records, time):
            with psycopg.connect(dsn) as external:
                for rid in records:
                    assert external.execute("""UPDATE fixture_deal SET stage='closedlost',closed_at=%s
                        WHERE account=%s AND id=%s AND stage=%s AND writes=1 AND next_step=%s AND closed_at IS NULL""",
                        (time, ACCOUNT, rid, OPEN, CHANGE["hs_next_step"])).rowcount == 1
                    closed[rid] = time

        def tick(clock):
            reads.clear()
            proof = asyncio.run(run_product_tick(client=client, org_id=ORG, clock=clock, settings=settings))
            assert all(proof[k] for k in ("loop_completed", "measurement_completed_once", "replan_completed_once")), proof
            assert writes == IDS
            with psycopg.connect(dsn) as audit:
                audit.read_only = True
                return observe(audit, actions, closed, clock)

        assert tick(now + HOUR) == {} and not reads
        close(IDS[:4], loss)
        four = tick(loss + HOUR)
        assert all((rid, "closedlost") in reads for rid in IDS[:4])
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(composer, "_now", lambda: loss + 2 * HOUR)
            with application(mp, client, settings) as signed_http:
                # Keep this later Goal a draft so only the signed member requests its replan.
                created = response(signed_http.post(route, headers=member, json=GOAL))
                goal, rev = created["objectiveId"], created["revisionId"]
                assert goal not in {a["goal"] for a in actions.values()}
                view = response(signed_http.get(f"{route}/{goal}/progress", headers=member))
                assert check_plan(view, goal, rev) == ORDER
        before = read_plan(db, goal, rev)
        check_evidence(before, four)
        report("below_floor", dict(goal=goal, revision=rev, selection=before[2]["strategySelection"]))
        close(IDS[4:5], loss + 3 * HOUR)
        five = tick(loss + 4 * HOUR)
        assert (IDS[4], "closedlost") in reads and all(five[r] == four[r] for r in four)
        assert tick(loss + 5 * HOUR) == five
        assert db.execute("SELECT stage,closed_at FROM fixture_deal WHERE id=%s", (IDS[5],)).fetchone() == (OPEN, None)
        report("training", five)
        assert db.execute("SELECT count(*) FROM goal_plans WHERE goal_id=%s", (goal,)).fetchone() == (1,)
        db.execute("CREATE DATABASE reuse_off TEMPLATE postgres")
        db.execute("CREATE DATABASE reuse_on TEMPLATE postgres")
        frozen = {}
        for name in ("reuse_off", "reuse_on"):
            frozen[name] = arm(dsn, pg, settings, name, loss + 6 * HOUR, goal, rev, route, before, actions, five, closed)
            report(name, frozen[name][1])

        def bindings(snap):
            return {s["playKey"]: {k: v for k, v in s.items() if k != "strategyEvidence"} for s in snap[1]}

        off, on = frozen["reuse_off"], frozen["reuse_on"]
        assert bindings(off[0]) == bindings(on[0]) == bindings(before)
        assert off[1]["runnable"] == on[1]["runnable"]
        assert off[1]["order"] == ORDER
        assert on[1]["selectedRecommendation"] == RIVAL
        close(IDS[5:], loss + 7 * HOUR)
        six = tick(loss + 8 * HOUR)
        assert (IDS[5], "closedlost") in reads and all(six[r] == five[r] for r in five)
        assert tick(loss + 9 * HOUR) == six
        for name, (snapshot, log) in frozen.items():
            with psycopg.connect(dsn, dbname=name) as audit:
                audit.read_only = True
                assert read_plan(audit, goal, log["revision"]) == snapshot
                assert_effects(audit, actions)
        exposure = [int(item[1]["selectedRecommendation"] == PLAY and IDS[5] in six) for item in (off, on)]
        assert exposure == [1, 0]
        report("holdout", dict(record=IDS[5], closed=closed[IDS[5]].isoformat(), **six[IDS[5]],
                               exposure=exposure, actionBenefit="inconclusive", replay="stable"))
