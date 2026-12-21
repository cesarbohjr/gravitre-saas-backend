"""Four synthetic selection pairs. Preregistered exogenous outcomes, no production claims."""
import asyncio
from datetime import UTC, datetime, timedelta
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import psycopg
from psycopg import sql
import pytest

from app.routers import goal_play_selection
from app.services import handoff_service
from app.services.objective_decision_lineage import plan_decision_id
from qualify_revenue_eligibility import bind_intake_reader
import qualify_revenue_recurrence as base
from qualify_revenue_recurrence import HOUR, PLAY, RIVAL, response
from qualify_sales_next_step_restart import (
    ACCOUNT, ACTION, CHANGE, CID, ENV, ORG, application, durable_outputs, fx, hubspot,
    install, journal_storage, ordinary_setup, signed, signed_goal,
)
from scheduler_tick import run_product_tick
from tests.db import test_autonomous_full_dispatcher_pg as worker

pytestmark = fx.requires_pg
REGISTRATION = "f9d439e9f31a96b8c9b7845609ea74abc4777620"
TRAIN = [str(9310001 + i) for i in range(5)]
PAIRS = range(4)
ARMS = ("off", "on")


def records(i):
    return [str(9320000 + 2 * i + n) for n in range(2)]


def introduce(db, rid, probability, older=False):
    activity = datetime(2025, 1 if older else 2, 1, tzinfo=UTC)
    db.execute("""INSERT INTO pair_source(account,id,stage,last_activity) VALUES (%s,%s,%s,%s)""",
               (ACCOUNT, rid, f"open{probability}", activity))


def source(mp, db):
    """No access to the assigned arm, Play, labels or oracle."""
    reads, writes = [], []

    def record(rid):
        stage, step, activity, closed = db.execute("""
            SELECT stage,next_step,last_activity,closed_at FROM pair_source WHERE account=%s AND id=%s
        """, (ACCOUNT, rid)).fetchone()
        created = (activity - timedelta(days=20)).isoformat()
        props = dict(dealname="Stalled fixture " + rid, pipeline="default", dealstage=stage,
                     createdate=created, amount="1000", deal_currency_code="USD",
                     hs_is_closed=str(closed is not None).lower(), hs_is_closed_won=str(stage == "closedwon").lower())
        if step:
            props["hs_next_step"] = step
        if closed:
            props["closedate"] = closed.isoformat()
        return dict(id=rid, properties=props, createdAt=created, updatedAt=(closed or activity).isoformat())

    def request(method, path, access_token, *, json_body=None, **kwargs):
        assert access_token == "synthetic-only"
        if (method, path) == ("GET", "/crm/v3/pipelines/deals"):
            stages = [(f"open{p}", f"0.{p}") for p in range(2, 8)]
            return {"results": [{"id": "default", "stages": [
                {"id": k, "label": k, "metadata": {"isClosed": str(k.startswith("closed")).lower(),
                                                  "probability": p}}
                for k, p in stages + [("closedwon", "1"), ("closedlost", "0")]]}]}
        if (method, path) == ("POST", "/crm/v3/objects/deals/search"):
            rows = [record(r) for r, in db.execute("SELECT id FROM pair_source ORDER BY id").fetchall()]
            return {"results": rows, "total": len(rows)}
        rid = path.rsplit("/", 1)[-1]
        assert path == f"/crm/v3/objects/deals/{rid}"
        if method == "PATCH":
            assert kwargs["retries"] == 0 and json_body == {"properties": CHANGE}
            writes.append(rid)
            assert db.execute("""UPDATE pair_source SET next_step=%s,writes=writes+1
                WHERE account=%s AND id=%s AND closed_at IS NULL AND writes=0 AND next_step IS NULL""",
                (CHANGE["hs_next_step"], ACCOUNT, rid)).rowcount == 1
        else:
            assert method == "GET"
            reads.append((rid, record(rid)["properties"]["dealstage"]))
        return record(rid)

    async def propose(*args, briefing, **kwargs):
        return {"answer": json.dumps({"deal_id": briefing["deal"]["id"], "properties": CHANGE}),
                "summary": "Follow up", "tool_calls": []}

    mp.setattr(hubspot, "_request", request)
    mp.setattr(fx.handlers, "execute_agent_step_with_handoff", handoff_service.execute_agent_step_with_handoff)
    mp.setattr(handoff_service, "run_agent_task", propose)
    return reads, writes


def rebind(db, http, member, goal):
    rows = db.execute("""SELECT play_key,play_version,id::text FROM play_installations
        WHERE org_id=%s AND environment_name=%s AND status='active'""", (ORG, ENV)).fetchall()
    assert sorted(k for k, _, _ in rows) == sorted([PLAY, RIVAL])
    for key, version, installation in rows:
        result = response(http.put(f"/api/plays/{key}/installation", headers=member, json={
            "playVersion": version, "goalId": goal, "operatingMode": "ACT WITH APPROVAL", "status": "active"}))
        assert result["installation"]["id"] == installation


def prepare(mp, http, client):
    http.app.include_router(goal_play_selection.router)
    mp.setattr(goal_play_selection, "shared_service_client", lambda *_: client)
    durable_outputs(mp, client)


def act(http, route, actors, audit, goal, rev, workflows):
    member, reviewer, approver = actors
    url = f"{route}/{goal}"
    view = response(http.get(url + "/progress", headers=member))
    order = base.check_plan(view, goal, rev)
    key = order[0]
    assert set(view["singlePlayDecisions"]) == {PLAY, RIVAL}
    decision = plan_decision_id(org_id=ORG, objective_id=goal, revision_id=rev, step_key=key)
    assert view["singlePlayDecisions"][key] == decision
    assert base.read_plan(audit, goal, rev)[1] == view["plan"]

    def execute():
        data = response(http.post(url + "/execute-one", headers={**member, "Idempotency-Key": "pair-" + goal},
                                  json=dict(playKey=key, decisionId=decision, revisionId=rev)))
        step, = data["steps"]
        return data["started"], step

    started, step = execute()
    assert started == [key] and step["state"] == "started"
    play = step["playRunId"]
    (runs, meta), = audit.execute("""SELECT to_jsonb(workflow_run_ids),metadata FROM play_runs
        WHERE id=%s AND org_id=%s AND created_by=%s AND play_key=%s AND selected_goal_revision=%s""",
        (play, ORG, fx.REQUESTER, key, rev)).fetchall()
    workflow = workflows[key]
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
    rid = shown["arguments"]["deal_id"]
    assert shown["arguments"] == {"connector_id": CID, "deal_id": rid, "properties": CHANGE}
    approval = {"decision": "approved"}
    assert http.post(path + "/resume", headers=member, json=approval).status_code == 403
    opened, = audit.execute("SELECT stage FROM pair_source WHERE id=%s AND closed_at IS NULL", (rid,)).fetchone()
    assert opened.startswith("open")
    assert audit.execute("SELECT stage,writes,next_step FROM pair_source WHERE id=%s", (rid,)).fetchone() == (opened, 0, None)
    assert response(http.post(path + "/resume", headers=approver, json=approval))["status"] == "completed"
    status, params = state()
    assert status == "completed"
    seal, = params[fx.APPROVAL_SCOPE_KEY][fx.GATE_SEALS_KEY]
    assert all(seal[k] == shown[k] for k in ("invoke_action", "arguments", "fingerprint"))
    repeated, previous = execute()
    assert repeated == [] and previous["state"] == "existing_execution" and previous["playRunId"] == play
    assert http.post(path + "/resume", headers=approver, json=approval).status_code == 400
    assert audit.execute("SELECT stage,writes,next_step FROM pair_source WHERE id=%s", (rid,)).fetchone() == (
        opened, 1, CHANGE["hs_next_step"])
    (receipt, source), = audit.execute("""SELECT id::text,original_args->'_approved_measurement_source'
        FROM write_invoke_idempotency WHERE org_id=%s AND authority_run_id=%s AND status='completed'
        AND invoke_action=%s AND connector_id=%s AND dispatch_committed_at IS NOT NULL
        AND dispatch_claim_generation=claim_generation""", (ORG, run, ACTION, CID)).fetchall()
    assert source == dict(account=ACCOUNT, connector_id=CID, environment=ENV, record_id=rid)
    (event, fact), = audit.execute("""SELECT id::text,metadata FROM intelligence_outcome_events
        WHERE workflow_run_id=%s AND metadata->>'verification_state'='ACTIONED'""", (run,)).fetchall()
    assert fact["governed_receipt"]["receiptId"] == receipt and fact["governed_receipt"]["source"] == source
    return dict(goal=goal, rev=rev, decision=decision, run=run, play=play, event=event, receipt=receipt,
                source=source, key=key, order=order)


def counts(db, actions):
    n = len(actions)
    assert db.execute("""SELECT (SELECT count(*) FROM play_runs), (SELECT count(*) FROM workflow_runs),
        (SELECT count(*) FROM write_invoke_idempotency), (SELECT sum(writes) FROM pair_source),
        (SELECT count(*) FROM intelligence_outcome_events WHERE metadata->>'verification_state'='ACTIONED')
    """).fetchone() == (n,) * 5
    assert db.execute("SELECT id,writes,next_step FROM pair_source WHERE writes>0 ORDER BY id").fetchall() == [
        (rid, 1, CHANGE["hs_next_step"]) for rid in sorted(actions)]
    for field in ("goal", "rev", "decision", "run", "play", "event", "receipt"):
        assert len({a[field] for a in actions.values()}) == n


def settle(dsn, stages, at):
    # Independent of the selected record. Both records close in both copies.
    with psycopg.connect(dsn) as external:
        for rid, stage in stages.items():
            assert external.execute("""UPDATE pair_source SET stage=%s,closed_at=%s
                WHERE account=%s AND id=%s AND closed_at IS NULL""",
                (stage, at, ACCOUNT, rid)).rowcount == 1


def observe(db, actions, expected, clock):
    counts(db, actions)
    rows = db.execute("""SELECT id::text,metadata,after_value FROM intelligence_outcome_events
        WHERE metadata ? 'verified_from_actioned_outcome_id' AND metadata->>'metric_key'='won_revenue'
        AND org_id=%s""", (ORG,)).fetchall()
    votes = db.execute("""SELECT id::text,metadata,created_at,strategy_key,outcome_polarity
        FROM strategy_performance_records WHERE segment_key='objective:won_revenue' AND org_id=%s""",
        (ORG,)).fetchall()
    assert len(rows) == len(votes) == len(expected), (len(rows), len(votes), len(expected))
    observed = {}
    for result, meta, after in rows:
        rid = meta["measurement_source"]["record_id"]
        assert rid not in observed
        a = actions[rid]
        stage, closed = expected[rid]
        assert db.execute("SELECT stage,closed_at FROM pair_source WHERE account=%s AND id=%s",
                          (ACCOUNT, rid)).fetchone() == (stage, closed)
        won = stage == "closedwon"
        assert meta["verified_from_actioned_outcome_id"] == a["event"]
        assert meta["governed_receipt"]["receiptId"] == a["receipt"]
        assert meta["measurement_source"] == a["source"] and meta["objective_id"] == a["goal"]
        assert meta["play_key"] == a["key"] and meta["recipe_key"] == "crm-deal-progress"
        assert meta["verification_state"] == ("VERIFIED SUCCESS" if won else "VERIFIED FAILURE")
        assert meta["source_of_record_verified"] is True and meta["counted_in_total"] is won
        assert meta["currency"] == "USD" and meta["business_effective_date"] == closed.date().isoformat()
        if won:
            assert after == 1000
        (signal, polarity), = db.execute("""SELECT id::text,polarity FROM intelligence_learning_signals
            WHERE metadata->>'verified_result_id'=%s AND org_id=%s""", (result, ORG)).fetchall()
        assert polarity == ("positive" if won else "negative")
        (vote, evidence, measured, strategy, outcome), = [v for v in votes if v[1]["verified_result_id"] == result]
        assert strategy == "play:" + a["key"] and outcome == ("win" if won else "loss")
        assert evidence["objective_id"] == a["goal"] and evidence["plan_revision_id"] == a["rev"]
        assert evidence["governed_receipt_id"] == a["receipt"]
        assert evidence["measurement_environment_id"] == fx.ENV_ID and evidence["measurement_environment"] == ENV
        assert closed <= measured <= clock and datetime.fromisoformat(evidence["delivered_at"]) <= clock
        item = dict(result=result, vote=vote, signal=signal, usd=int(after) if won else 0)
        if rid in TRAIN:
            shadow = evidence["learning_candidate"]
            assert shadow["state"] == "shadow" and shadow["policy"] == "verified-play-ranking/v1"
            item["candidate"] = shadow["id"]
        observed[rid] = item
    assert set(observed) == set(expected)
    return observed


def tick(client, profile, clock, actions, expected):
    proof = asyncio.run(run_product_tick(client=client, org_id=ORG, clock=clock, settings=profile))
    assert all(proof[k] for k in ("loop_completed", "measurement_completed_once", "replan_completed_once")), proof
    with psycopg.connect(client.db.info.dsn) as audit:
        audit.read_only = True
        return observe(audit, actions, expected, clock)


def window(contract, earliest):
    bounds = contract["target"]["window"]
    start = datetime.fromisoformat(bounds["start"]).replace(tzinfo=UTC)
    end = datetime.fromisoformat(bounds["end"]).replace(tzinfo=UTC) + timedelta(days=1)
    at = max(start + 2 * HOUR, earliest)
    assert start < at and at + 10 * HOUR < end
    return at


def train(mp, case, report):
    db, client, settings, http, member, reviewer, _, route, first, plan = case
    db.execute((fx.MIGRATIONS / "20261207050000_objective_play_key_replay_fence.sql").read_text())
    db.execute("""CREATE TABLE pair_source(account text,id text PRIMARY KEY,stage text,writes int DEFAULT 0,
        next_step text,last_activity timestamptz,closed_at timestamptz)""")
    journal_storage(mp, db)
    prepare(mp, http, client)
    actors = member, reviewer, ordinary_setup(db, settings)
    workflows = {k: install(db, client, http, member, k, first) for k in (PLAY, RIVAL)}
    assert len(set(workflows.values())) == 2
    db.execute(Path(__file__).with_name("ordinary_goal_selection.sql").read_text())
    reads, writes = source(mp, db)
    actions = {}
    dsn = db.info.dsn
    with psycopg.connect(dsn, autocommit=True) as audit:
        audit.execute("SET default_transaction_read_only=on")
        goal, rev = first, plan["id"]
        for i, rid in enumerate(TRAIN):
            introduce(db, rid, 6 - i)
            if i:
                result = response(http.post(route, headers=member, json={**base.GOAL, "definitionConfirmed": True}))
                goal, rev = result["objectiveId"], result["revisionId"]
                rebind(db, http, member, goal)
            action = act(http, route, actors, audit, goal, rev, workflows)
            assert action["order"] == base.ORDER and action["source"]["record_id"] == rid
            actions[rid] = action
            assert writes == TRAIN[:i + 1]
            counts(audit, actions)
        contracts = [base.read_plan(audit, a["goal"], a["rev"])[0] for a in actions.values()]
        assert all(c["target"] == contracts[0]["target"] for c in contracts)
    report("actions", actions)
    http.close()
    reader = base.EvidenceClient(db, client.pg)
    base.bind_reader(mp, reader, settings)
    now = datetime.now(UTC)
    loss = window(contracts[0], now + 48 * HOUR)
    expected = {}
    assert tick(reader, settings, now + HOUR, actions, expected) == {}
    reads.clear()
    settle(dsn, dict.fromkeys(TRAIN[:4], "closedlost"), loss)
    expected.update(dict.fromkeys(TRAIN[:4], ("closedlost", loss)))
    four = tick(reader, settings, loss + HOUR, actions, expected)
    assert all((rid, "closedlost") in reads for rid in TRAIN[:4])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(base.composer, "_now", lambda: loss + 2 * HOUR)
        with application(patch, reader, settings) as signed_http:
            created = response(signed_http.post(route, headers=member, json=base.GOAL))
            goal, rev = created["objectiveId"], created["revisionId"]
            assert goal not in {a["goal"] for a in actions.values()}
            rebind(db, signed_http, member, goal)
            view = response(signed_http.get(f"{route}/{goal}/progress", headers=member))
            assert base.check_plan(view, goal, rev) == base.ORDER
    before = base.read_plan(db, goal, rev)
    base.check_evidence(before, four)
    report("below_floor", dict(goal=goal, revision=rev, selection=before[2]["strategySelection"]))
    settle(dsn, {TRAIN[4]: "closedlost"}, loss + 3 * HOUR)
    expected[TRAIN[4]] = ("closedlost", loss + 3 * HOUR)
    reads.clear()
    five = tick(reader, settings, loss + 4 * HOUR, actions, expected)
    assert (TRAIN[4], "closedlost") in reads and all(five[r] == four[r] for r in four)
    assert len({x["candidate"] for x in five.values()}) == 5
    assert tick(reader, settings, loss + 5 * HOUR, actions, expected) == five and writes == TRAIN
    assert db.execute("SELECT count(*) FROM goal_plans WHERE goal_id=%s", (goal,)).fetchone() == (1,)
    report("training", five)
    return goal, rev, before, loss, workflows, actions, expected, five


def bind_rpc_database(mp, db, pg, i, enabled):
    """Use the same disposable clone for worker.SqlRpc as for signed request storage."""
    name = f"paired_{i}_{'on' if enabled else 'off'}"
    assert i in PAIRS and name == db.info.dbname == db.execute("SELECT current_database()").fetchone()[0]
    psql = worker.subprocess.run
    calls = []

    def run(argv, **kwargs):
        # SqlRpc fixes its database to the training DB. Change only that
        # connection target. The shipped RPC, SQL role and arguments are intact.
        assert argv[:5] == [str(worker.PG_BIN / "psql"), "-h", pg.host, "-p", pg.port]
        assert argv[5:9] == ["-U", "postgres", "-d", "postgres"]
        calls.append(name)
        return psql([*argv[:8], name, *argv[9:]], **kwargs)

    mp.setattr(worker, "subprocess", SimpleNamespace(run=run))
    return calls


def start_arm(db, pg, profile, execution, route, i, enabled, training):
    goal, previous, before, loss, workflows, actions, expected, five = training
    clock = loss + (6 + i) * HOUR
    risk, older = records(i)
    introduce(db, risk, 2)
    introduce(db, older, 7, older=True)
    initial = db.execute("SELECT * FROM pair_source ORDER BY id").fetchall()
    with pytest.MonkeyPatch.context() as mp, psycopg.connect(db.info.dsn, autocommit=True) as audit:
        audit.execute("SET default_transaction_read_only=on")
        assert base.read_plan(audit, goal, previous) == before
        assert observe(audit, actions, expected, clock) == five
        member = signed(fx.REQUESTER, profile)
        assert profile == execution.model_copy(update={"objective_verified_reuse_qualification_enabled": enabled})
        client = fx.InstalledClient(db, pg)
        reader = base.EvidenceClient(db, pg)
        with application(mp, client, profile) as http:
            prepare(mp, http, client)
            base.bind_reader(mp, reader, profile)
            mp.setattr(base.composer, "_now", lambda: clock)
            source(mp, db)
            url = f"{route}/{goal}"
            assert http.get(url + "/progress", headers={**member, "x-org-id": fx.OTHER_ORG}).status_code == 403
            revision = response(http.post(url + "/replan", headers=member, json={}))["revisionId"]
            assert revision != previous
            snapshot = base.read_plan(audit, goal, revision)
            contract, steps, impact = snapshot
            assert contract == before[0]
            assert impact["predecessorId"] == previous and impact["reason"] == "requested"
            assert datetime.fromisoformat(impact["planned_at"]) == clock
            assert impact["strategyComparison"]["decisionAuthority"] == "recommendation_only"
            assert impact["strategyComparison"]["policy"] == before[2]["strategyComparison"]["policy"]
            if enabled:
                base.check_evidence(snapshot, five)
                assert datetime.fromisoformat(impact["strategySelection"]["decisionAt"]) == clock
            else:
                assert not impact.get("strategySelection") and all("strategyEvidence" not in s for s in steps)
            assert [s["playKey"] for s in steps] == [s["playKey"] for s in impact["strategyComparison"]["candidates"]]
            counts(audit, actions)
        # The disposable qualification flag also compiles concrete approval actions.
        # Vary reuse only until the decision is saved. Every
        # saved recommendation gets the same ordinary training execution setup.
        assert execution.objective_verified_reuse_qualification_enabled
        with application(mp, client, execution) as http:
            prepare(mp, http, client)
            base.bind_reader(mp, reader, execution)
            _, writes = source(mp, db)
            calls = bind_rpc_database(mp, db, pg, i, enabled)
            actors = tuple(signed(actor, execution) for actor in (fx.REQUESTER, fx.REVIEWER, fx.SECOND))
            assert base.read_plan(audit, goal, revision) == snapshot
            action = act(http, route, actors, audit, goal, revision, workflows)
            assert base.read_plan(audit, goal, revision) == snapshot
            assert calls and len(set(calls)) == 1
            assert action["key"] == (RIVAL if enabled else PLAY)
            rid = action["source"]["record_id"]
            assert rid == (older if enabled else risk) and writes == [rid]
            counts(audit, {**actions, rid: action})
            assert observe(audit, {**actions, rid: action}, expected, clock) == five
            return initial, snapshot, dict(**action, selection=impact.get("strategySelection"),
                                           decisionAt=clock.isoformat(), siblings=0, effects=1, rpcDatabase=calls[0])


def finish_arm(db, pg, profile, frozen, training, stages, at, i, enabled):
    goal, _, _, _, _, actions, expected, five = training
    _, snapshot, action = frozen
    when = datetime.fromisoformat(action["decisionAt"])
    assert at >= when + 24 * HOUR and at.date() > when.date()
    rid = action["source"]["record_id"]
    combined = {**actions, rid: action}
    closed = {**expected, rid: (stages[rid], at)}
    settle(db.info.dsn, stages, at)
    with pytest.MonkeyPatch.context() as mp:
        bind_rpc_database(mp, db, pg, i, enabled)
        client = base.EvidenceClient(db, pg)
        base.bind_reader(mp, client, profile)
        reads, writes = source(mp, db)
        result = tick(client, profile, at + HOUR, combined, closed)
        assert (rid, stages[rid]) in reads
        assert all(result[k] == five[k] for k in TRAIN)
        assert tick(client, profile, at + 2 * HOUR, combined, closed) == result and not writes
    with psycopg.connect(db.info.dsn) as audit:
        audit.read_only = True
        assert base.read_plan(audit, goal, action["rev"]) == snapshot
        for r, stage in stages.items():
            assert audit.execute("""SELECT stage,closed_at,writes,next_step FROM pair_source
                WHERE id=%s AND account=%s""", (r, ACCOUNT)).fetchone() == (
                    stage, at, int(r == rid), CHANGE["hs_next_step"] if r == rid else None)
    return dict(**result[rid], selected=rid, recordStates=stages, closed=at.isoformat(),
                receipt=action["receipt"], replay="stable")


def bindings(snapshot):
    return {s["playKey"]: {k: v for k, v in s.items() if k != "strategyEvidence"} for s in snapshot[1]}


def test_revenue_pairs(monkeypatch, record_property):
    def report(key, data):
        value = json.dumps(data, sort_keys=True)
        record_property(key, value)
        print("PAIR", key, value, flush=True)

    assert base.ranking.MIN_SAMPLES_FOR_UCB == 5
    report("registration", REGISTRATION)
    bind_intake_reader(monkeypatch)
    with signed_goal(monkeypatch, dated_sales=True) as case:
        db, client, profile, _, _, _, _, route, _, _ = case
        training = train(monkeypatch, case, report)
        profiles = {arm: profile.model_copy(update={"objective_verified_reuse_qualification_enabled": arm == "on"})
                    for arm in ARMS}
        frozen = {}
        for i in PAIRS:
            for arm in ARMS:
                name = f"paired_{i}_{arm}"
                db.execute(sql.SQL("CREATE DATABASE {} TEMPLATE postgres").format(sql.Identifier(name)))
                with psycopg.connect(db.info.dsn, dbname=name, autocommit=True) as branch:
                    branch.execute("SET request.jwt.claim.role='service_role'")
                    frozen[i, arm] = start_arm(branch, client.pg, profiles[arm], profile,
                                               route, i, arm == "on", training)
                report(name, frozen[i, arm][2])
            off, on = (frozen[i, arm] for arm in ARMS)
            assert off[0] == on[0] and off[2]["decisionAt"] == on[2]["decisionAt"]
            assert bindings(off[1]) == bindings(on[1]) == bindings(training[2])
            assert off[2]["order"] == base.ORDER and on[2]["order"][0] == RIVAL
            assert off[2]["source"]["record_id"] != on[2]["source"]["record_id"]

        # Label boundary. Neither assignment nor prior outcome is available to a planner.
        assert len(frozen) == 8
        report("locked", len(frozen))
        close = window(training[2][0], training[3] + 60 * HOUR)
        amounts = {arm: [] for arm in ARMS}
        for i in PAIRS:
            seed = f"revenue-source-v1/{REGISTRATION}/{i}".encode("ascii")
            winner = hashlib.sha256(seed).digest()[0] & 1
            stages = {r: "closedwon" if j == winner else "closedlost" for j, r in enumerate(records(i))}
            for arm in ARMS:
                name = f"paired_{i}_{arm}"
                with psycopg.connect(db.info.dsn, dbname=name, autocommit=True) as branch:
                    branch.execute("SET request.jwt.claim.role='service_role'")
                    outcome = finish_arm(branch, client.pg, profile, frozen[i, arm], training,
                                         stages, close + i * HOUR, i, arm == "on")
                    report("result_" + name, outcome)
                    amounts[arm].append(outcome["usd"])
        score = {arm: dict(usd=sum(values), wins=values.count(1000), losses=values.count(0))
                 for arm, values in amounts.items()}
        benefit = score["on"]["usd"] > score["off"]["usd"]
        report("score", dict(arms=score, mechanism="pass", syntheticBenefit=benefit, realWorld="not run"))
        assert benefit, "Strict synthetic selection benefit failed. Retain score without regrading."
