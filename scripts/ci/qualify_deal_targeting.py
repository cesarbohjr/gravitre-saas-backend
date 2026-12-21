"""One locked two-deal preview, then separate signed starts. No outcome labels."""
import asyncio
from copy import deepcopy
from datetime import UTC, datetime
import json
from pathlib import Path

import psycopg
import pytest

from app.connectors.open_pipeline_evidence import filter_open_pipeline
from app.outcome_packs.deal_targeting import AGE, RISK, choose_deal, matches_proposal
from app.routers import goal_play_selection
from app.services import handoff_service
from app.services.objective_decision_lineage import plan_decision_id
from qualify_revenue_eligibility import bind_intake_reader
import qualify_revenue_recurrence as historical
from qualify_revenue_recurrence import PLAY, RIVAL, response
from qualify_sales_next_step_restart import (
    ACCOUNT, ACTION, CHANGE, CID, DEAL, ENV, OPEN, ORG, durable_outputs, fx, hubspot,
    install, journal_storage, ordinary_setup, signed_goal,
)

pytestmark = fx.requires_pg
OLDER = "9001001"
OTHER_STAGE = "qualifiedtobuy"
SNAPSHOT = ((DEAL, OPEN, "2025-02-01"), (OLDER, OTHER_STAGE, "2025-01-01"))
PIPELINES = {"results": [{"id": "default", "stages": [
    {"id": OPEN, "metadata": {"isClosed": "false", "probability": "0.2"}},
    {"id": OTHER_STAGE, "metadata": {"isClosed": "false", "probability": "0.7"}},
]}]}


def source(mp, db):
    # Use the original reader and old analysis over two historical training IDs.
    # No prior held-out row, histories, new votes or outcome handling.
    mp.setattr(historical, "IDS", [DEAL, OLDER])
    historical.fixture_records(mp, db)
    for rid, stage, date in SNAPSHOT:
        assert db.execute("""UPDATE fixture_deal SET stage=%s, last_activity=%s
            WHERE id=%s AND account=%s AND writes=0""",
            (stage, date + "T00:00:00Z", rid, ACCOUNT)).rowcount == 1
    original = hubspot._request
    patches = []

    def request(method, path, access_token, *, json_body=None, **kwargs):
        assert access_token == "synthetic-only"
        if (method, path) == ("GET", "/crm/v3/pipelines/deals"):
            return deepcopy(PIPELINES)
        if method == "PATCH":
            rid = path.split("/")[-1]
            assert rid in (DEAL, OLDER) and path == f"/crm/v3/objects/deals/{rid}"
            assert kwargs["retries"] == 0 and json_body == {"properties": CHANGE}
            patches.append(rid)
            assert db.execute("""UPDATE fixture_deal SET writes=writes+1,next_step=%s
                    WHERE id=%s AND account=%s AND stage IN (%s,%s) AND writes=0 AND next_step IS NULL""",
                    (CHANGE["hs_next_step"], rid, ACCOUNT, OPEN, OTHER_STAGE)).rowcount == 1
            return original("GET", path, access_token)
        return original(method, path, access_token, json_body=json_body, **kwargs)

    mp.setattr(hubspot, "_request", request)
    return patches


def read_snapshot():
    page = hubspot._request("POST", "/crm/v3/objects/deals/search", "synthetic-only")
    assert [(r["id"], r["properties"]["dealstage"], r["updatedAt"][:10]) for r in page["results"]] == list(SNAPSHOT)
    read = filter_open_pipeline(dict(page, coverage={"complete": True}, truncated=False), PIPELINES)
    return dict(read, invoke_action="hubspot.deals.search", record_read_source={"connector_id": CID},
                stage_catalog={"connector_id": CID, "vendor": "hubspot"})


def test_preview(monkeypatch, record_property):
    bind_intake_reader(monkeypatch)
    with signed_goal(monkeypatch, dated_sales=True) as setup:
        db, client, settings, http, member, _, _, _, goal, _ = setup
        ordinary_setup(db, settings)
        patches = source(monkeypatch, db)
        evidence = read_snapshot()
        clock = datetime(2026, 1, 1, tzinfo=UTC)
        old, new = [], []
        for key in (PLAY, RIVAL):
            wf = install(db, client, http, member, key, goal)
            definition, = db.execute("SELECT definition FROM workflow_defs WHERE id=%s", (wf,)).fetchone()
            step, = [s for s in definition["steps"] if s["type"] == "agent"]
            task = step["metadata"]
            assert task.get("briefing_from_steps") is True and task.get("agent_id")
            assert task.get("deal_target_policy") in (RISK, AGE)
            assert task["select_members"]["deal_id"] in {s["id"] for s in definition["steps"]}
            prior = asyncio.run(fx.handlers.execute_agent_step_with_handoff(step_def=step))
            old.append(json.loads(prior["source_output"]["answer"])["deal_id"])
            new.append(choose_deal(task["deal_target_policy"], evidence, now=clock)["id"])
        assert old == [DEAL, DEAL] and new == [DEAL, OLDER]
        assert not patches and db.execute("SELECT count(*) FROM play_runs").fetchone() == (0,)
        record_property("checked", f"prior disposable analysis {old}, registered policies {new}, no starts")

        def pick(policy, data):
            return choose_deal(policy, data, now=clock)

        for policy in (AGE, RISK):
            reverse = deepcopy(evidence)
            reverse["results"].reverse()
            assert pick(policy, reverse) == pick(policy, evidence)
            for invalid in (dict(evidence, truncated=True), dict(evidence, record_read_source={}),
                            dict(evidence, results=evidence["results"] * 2)):
                assert pick(policy, invalid) is None
            mixed = deepcopy(evidence)
            mixed["results"][1]["properties"]["deal_currency_code"] = "EUR"
            assert pick(policy, mixed) is None
            del mixed["results"][1]["properties"]["amount"]
            mixed["results"][1]["properties"]["deal_currency_code"] = "USD"
            assert pick(policy, mixed) is None
            tied = deepcopy(reverse)
            tied["stage_win_probability_by_deal"][OLDER] = "0.2"
            tied["results"][0]["updatedAt"] = tied["results"][1]["updatedAt"]
            assert pick(policy, tied)["id"] == DEAL
            tied["results"][0]["properties"]["amount"] = "2000"
            assert pick(policy, tied)["id"] == OLDER
        for unknown in (None, "", "NaN", "1.01", "-0.1", True):
            changed = deepcopy(evidence)
            changed["stage_win_probability_by_deal"][DEAL] = unknown
            assert pick(RISK, changed) is None
        assert pick(RISK, dict(evidence, stage_win_probability_by_deal={})) is None
        for bad_time in (None, "2024-01-01", "2027-01-01T00:00:00Z"):
            changed = deepcopy(evidence)
            changed["results"][0]["updatedAt"] = bad_time
            assert pick(AGE, changed) is None
        for rid, edits in [(OLDER, CHANGE), (DEAL, {"hs_next_step": " "}), (DEAL, {"other": "x"})]:
            assert not matches_proposal(json.dumps({"deal_id": rid, "properties": edits}), pick(RISK, evidence))


@pytest.mark.parametrize("key,expected", [(PLAY, DEAL), (RIVAL, OLDER)], ids=["risk", "age"])
def test_signed_target(monkeypatch, key, expected, record_property):
    bind_intake_reader(monkeypatch)
    with signed_goal(monkeypatch, dated_sales=True) as setup:
        db, client, settings, http, member, reviewer, _, route, goal, plan = setup
        http.app.include_router(goal_play_selection.router)
        monkeypatch.setattr(goal_play_selection, "shared_service_client", lambda *_: client)
        db.execute((fx.MIGRATIONS / "20261207050000_objective_play_key_replay_fence.sql").read_text())
        journal_storage(monkeypatch, db)
        durable_outputs(monkeypatch, client)
        approver = ordinary_setup(db, settings)
        workflows = {k: install(db, client, http, member, k, goal) for k in (PLAY, RIVAL)}
        assert len(set(workflows.values())) == 2
        db.execute(Path(__file__).with_name("ordinary_goal_selection.sql").read_text())
        patches = source(monkeypatch, db)
        proposed = []

        async def propose(*args, briefing, **kwargs):
            # Only the agent text is simulated. No Play label or expected ID is used.
            target = briefing["deal"]["id"]
            proposed.append(target)
            return {"answer": json.dumps({"deal_id": target, "properties": CHANGE}),
                    "summary": "Follow up", "tool_calls": []}

        monkeypatch.setattr(fx.handlers, "execute_agent_step_with_handoff",
                            handoff_service.execute_agent_step_with_handoff)
        monkeypatch.setattr(handoff_service, "run_agent_task", propose)
        rev = plan["id"]
        url = f"{route}/{goal}"
        decision = plan_decision_id(org_id=ORG, objective_id=goal, revision_id=rev, step_key=key)
        view = response(http.get(url + "/progress", headers=member))
        assert set(view["singlePlayDecisions"]) == {PLAY, RIVAL}
        assert view["singlePlayDecisions"][key] == decision

        def start():
            return response(http.post(url + "/execute-one", headers={**member, "Idempotency-Key": "one-target"},
                                     json=dict(playKey=key, decisionId=decision, revisionId=rev)))

        answer = start()
        assert answer["started"] == [key]
        step, = answer["steps"]
        play = step["playRunId"]
        with psycopg.connect(db.info.dsn, autocommit=True) as audit:
            audit.execute("SET default_transaction_read_only=on")
            def binding():
                (row,) = audit.execute("""SELECT p.id::text,p.play_key,p.selected_goal_revision::text,
                        p.metadata->>'decision_id', w.id::text, w.workflow_id::text
                    FROM play_runs p JOIN workflow_runs w ON w.id=ANY(p.workflow_run_ids)
                    WHERE p.org_id=%s AND w.org_id=p.org_id AND p.metadata->>'objective_id'=%s
                       AND w.environment=%s AND p.created_by=%s""", (ORG, goal, ENV, fx.REQUESTER)).fetchall()
                assert row[:4] == (play, key, rev, decision) and row[5] == workflows[key]
                assert audit.execute("SELECT (SELECT count(*) FROM play_runs),count(*) FROM workflow_runs").fetchone() == (1, 1)
                return row[4]

            run = binding()
            path = f"/api/workflows/runs/{run}"

            def replay():
                retry = start()
                same, = retry["steps"]
                assert retry["started"] == [] and same["playRunId"] == play and same["state"] == "existing_execution"
                assert binding() == run

            def state():
                return audit.execute("SELECT status,parameters FROM workflow_runs WHERE id=%s", (run,)).fetchone()

            assert state()[0] == "pending_approval"
            replay()
            assert http.post(path + "/approve", headers=member, json={}).status_code == 403
            assert response(http.post(path + "/approve", headers=reviewer, json={}))["status"] == "awaiting_approval"
            shown, = state()[1]["_graph_execution"]["approval_context"]["proposed_writes"]
            assert proposed == [expected] and shown["invoke_action"] == ACTION
            assert shown["arguments"] == dict(connector_id=CID, deal_id=expected, properties=CHANGE)
            approval = {"decision": "approved"}
            assert http.post(path + "/resume", headers=member, json=approval).status_code == 403
            assert not patches
            assert response(http.post(path + "/resume", headers=approver, json=approval))["status"] == "completed"
            seal, = state()[1][fx.APPROVAL_SCOPE_KEY][fx.GATE_SEALS_KEY]
            assert all(seal[k] == shown[k] for k in ("invoke_action", "arguments", "fingerprint"))

            def verify():
                assert patches == [expected]
                assert audit.execute("SELECT id,stage,writes,next_step FROM fixture_deal ORDER BY id").fetchall() == [
                    (rid, stage, int(rid == expected), CHANGE["hs_next_step"] if rid == expected else None)
                    for rid, stage, _ in SNAPSHOT]
                (receipt, origin), = audit.execute("""SELECT id::text,original_args->'_approved_measurement_source'
                    FROM write_invoke_idempotency WHERE org_id=%s AND authority_run_id=%s
                      AND status='completed' AND invoke_action=%s AND connector_id=%s
                      AND dispatch_committed_at IS NOT NULL AND dispatch_claim_generation=claim_generation""",
                    (ORG, run, ACTION, CID)).fetchall()
                assert origin == dict(account=ACCOUNT, connector_id=CID, environment=ENV, record_id=expected)
                assert audit.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (1,)
                return receipt

            saved = verify()
            replay()
            assert http.post(path + "/resume", headers=approver, json=approval).status_code == 400
            assert verify() == saved
            record_property("checked", f"{key} approved {expected}, run {run}, receipt {saved}, one edit, no sibling")
