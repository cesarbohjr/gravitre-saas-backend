"""M1 G3. A supporting Play's own approved deal edit precedes a dated revenue loss."""
import asyncio
import json
from datetime import UTC, datetime, timedelta
from threading import Lock
from types import SimpleNamespace

import psycopg
import pytest

from app.outcome_packs.registry import get_recipe
from app.plays.outcomes import list_play_business_results
from app.services import objective_capability_composer as composer
from app.services import outcome_attribution_service as attribution
from app.services import strategy_performance_ledger as ranking
from app.services.objective_outcome_receipts import credit_objective_results
from observe import apply_dated_update_lifecycle, later_update_clocks, plan_state, verify_dated_update
from qualify_crm_grant_boundary import receipt
from qualify_sales_target import (
    ACCOUNT, ACTION, BASE, CHANGE, CID, DEAL, ENV, OPEN, ORG, STATEMENT, TARGET,
    MeasurementClient, _ReadClient, application, fx, hubspot, install, plan_decision_id,
    pristine, sales_source, signed, transport, workspace,
)
from scheduler_tick import run_product_tick

pytestmark = fx.requires_pg
SUPPORT = "forecast-hygiene"
ALTERNATIVE = "pipeline-progression"


def progress(http, settings, goal, revision):
    response = http.get(f"{BASE}/{goal}/progress", headers=signed(fx.REQUESTER, settings))
    assert response.status_code == 200
    view = response.json()
    assert (view["objectiveId"], view["revisionId"]) == (goal, revision)
    steps = {s["playKey"]: s for s in view["plan"]}
    for key in (SUPPORT, ALTERNATIVE):
        step = steps[key]
        assert step["status"] == "ready" and step["movesPrimary"] is (key == ALTERNATIVE)
        assert step["capabilityActions"]["crm.deal.update"] == ACTION
        assert {"capability": "crm.deal.update", "approval": "always"} in step["approvals"]
    assert steps[ALTERNATIVE]["measurementEligibility"] == "receipt_required"
    return steps


def read_source(audit):
    """Read the committed fixture through its GET and independently compare to its journal."""
    with pytest.MonkeyPatch.context() as read:
        transport(read, audit, reread=True)
        deal = hubspot._request("GET", f"/crm/v3/objects/deals/{DEAL}", "synthetic-only")
    current, = audit.execute("SELECT to_jsonb(d) FROM fixture_deal d").fetchone()
    journal = audit.execute("""SELECT session_id, previous, recorded FROM fixture_history ORDER BY seq""").fetchall()
    assert journal[-1][2] == current
    for (_, _, after), (_, before, _) in zip(journal, journal[1:]):
        assert after == before
    props = deal["properties"]
    assert (current["account"], current["id"], deal["id"]) == (ACCOUNT, DEAL, DEAL)
    assert (props["amount"], props["deal_currency_code"]) == ("1000", "USD")
    assert (props["dealstage"], props.get("hs_next_step")) == (current["stage"], current["next_step"])
    if current["closed_at"] is None:
        assert "closedate" not in props
    else:
        assert datetime.fromisoformat(props["closedate"]) == datetime.fromisoformat(current["closed_at"])
    return deal, journal


def prepare_reopened_deal(db):
    # Before any signed request, two independent source transactions close and
    # reopen the deal. Its existing last activity is the external reopen time.
    db.execute("ALTER TABLE fixture_deal ADD COLUMN closed_at timestamptz, ADD COLUMN reopened_at timestamptz")
    db.execute("""CREATE TABLE fixture_history(seq bigint GENERATED ALWAYS AS IDENTITY,
        session_id integer, previous jsonb, recorded jsonb)""")
    db.execute("""CREATE FUNCTION capture_fixture_change() RETURNS trigger LANGUAGE plpgsql AS $capture$
        BEGIN
            INSERT INTO fixture_history(session_id,previous,recorded)
                VALUES (pg_backend_pid(),to_jsonb(OLD),to_jsonb(NEW));
            RETURN NEW;
        END; $capture$""")
    db.execute("""CREATE TRIGGER fixture_change AFTER UPDATE ON fixture_deal
        FOR EACH ROW EXECUTE FUNCTION capture_fixture_change()""")
    with psycopg.connect(db.info.dsn, autocommit=True) as reader:
        reader.execute("SET default_transaction_read_only=on")
        with psycopg.connect(db.info.dsn, autocommit=True) as origin:
            assert origin.execute("""UPDATE fixture_deal SET stage='closedlost',
                closed_at=last_activity - interval '2 days'
                WHERE account=%s AND id=%s AND stage=%s AND writes=0""", (ACCOUNT, DEAL, OPEN)).rowcount == 1
        historical, first = read_source(reader)
        assert len(first) == 1 and historical["properties"]["dealstage"] == "closedlost"
        with psycopg.connect(db.info.dsn, autocommit=True) as rep:
            assert rep.execute("""UPDATE fixture_deal SET stage=%s, closed_at=NULL, reopened_at=last_activity
                WHERE account=%s AND id=%s AND stage='closedlost' AND closed_at < last_activity AND writes=0""",
                (OPEN, ACCOUNT, DEAL)).rowcount == 1
        reopened, both = read_source(reader)
        assert len(both) == 2 and both[:1] == first and reopened["properties"]["dealstage"] == OPEN
        assert (datetime.fromisoformat(historical["createdAt"])
                < datetime.fromisoformat(historical["properties"]["closedate"])
                < datetime.fromisoformat(reopened["updatedAt"]) < datetime.now(UTC) - timedelta(days=30))
        assert datetime.fromisoformat(both[-1][2]["reopened_at"]) == datetime.fromisoformat(reopened["updatedAt"])


def check_registered_order(audit, client, goal, run, actioned, anchor, earliest, record_property):
    # Supply the real post-edit GET, never the pre-reopen image. This producer
    # requires a historical correction immediately BEFORE its external reopen.
    edited, journal = read_source(audit)
    assert len(journal) == 3
    _, before, after = journal[-1]
    assert before["stage"] == OPEN and before["writes"] == 0 and before["next_step"] is None
    assert after == dict(before, writes=1, next_step=CHANGE["hs_next_step"])
    assert datetime.fromisoformat(after["reopened_at"]) < anchor
    fixture = SimpleNamespace(lock=Lock(), data={"acme": {"deals": [edited]}},
                              snapshot=lambda: {"writes": [r for r in journal if r[1]["writes"] != r[2]["writes"]]})
    with pytest.raises(RuntimeError, match="^not original independently read-back historical correction$") as refusal:
        apply_dated_update_lifecycle(client, org=ORG, objective=goal, run=run, actioned=actioned,
                                     fixture_state=fixture, anchor=anchor, earliest=earliest)
    props = edited["properties"]
    record_property("registered", f"{refusal.value} stage={props['dealstage']} USD={props['amount']}")
    return journal


def test_signed_supporting_play_deferral(monkeypatch, record_property):
    with workspace(monkeypatch) as (db, pg, client, settings, http, approver):
        prepare_reopened_deal(db)
        member, reviewer = signed(fx.REQUESTER, settings), signed(fx.REVIEWER, settings)
        workflow = install(db, client, http, member, SUPPORT, None, pack="sales-pipeline")
        calls, history = sales_source(monkeypatch)
        created = http.post(BASE, headers=member, json={"statement": STATEMENT, "continuation": "unattended"})
        assert created.status_code == 200, created.status_code
        goal, rev = (created.json()[key] for key in ("objectiveId", "revisionId"))
        steps = progress(http, settings, goal, rev)
        assert not steps[SUPPORT].get("shortfallReview")
        assert steps[SUPPORT]["capabilityActions"]["crm.pipeline.read"] == "hubspot.deals.search"
        (run, state), = db.execute("SELECT id::text,status FROM workflow_runs WHERE workflow_id=%s", (workflow,)).fetchall()
        assert state == "pending_approval" and not calls
        pristine(db)
        path = f"/api/workflows/runs/{run}"
        research = http.post(path + "/approve", headers=reviewer, json={})
        assert research.status_code == 200 and research.json()["status"] == "awaiting_approval"
        packet = research.json()["objectiveResearch"]["targetResearch"]
        assert packet["status"] == "proposal" and packet["executionAuthorized"] is False
        assert all(("evidence", f"/crm/v3/objects/deals/{rid}") in calls for rid in history)
        shown = http.get(path, headers=approver).json()["run"]["parameters"]["_graph_execution"]["approval_context"]
        offer = shown[TARGET]
        assert (offer["objectiveId"], offer["revisionId"], offer["evidenceFingerprint"]) == (
            goal, rev, packet["evidenceFingerprint"])
        proposed, = shown["proposed_writes"]
        assert proposed["invoke_action"] == ACTION and CHANGE == {"hs_next_step": "Schedule a follow-up"}
        assert proposed["arguments"] == {"connector_id": CID, "deal_id": DEAL, "properties": CHANGE}
        pristine(db)
        approval = {"decision": "approved", "targetConfirmation": {
            key: offer[key] for key in ("gateId", "evidenceFingerprint")}}
        final = http.post(path + "/resume", headers=approver, json=approval)
        assert final.status_code == 200 and final.json()["status"] == "completed", (
            final.status_code, [step.get("error_code") for step in final.json().get("steps", [])])
        assert [p for method, p in calls if method == "PATCH"] == [f"/crm/v3/objects/deals/{DEAL}"]
        assert http.post(path + "/resume", headers=approver, json=approval).status_code == 400

        # The original continuation has already run. Activate an existing ready
        # alternative for the same Goal without launching a second workflow.
        assert install(db, client, http, member, ALTERNATIVE, goal) != workflow
        with psycopg.connect(db.info.dsn, autocommit=True) as audit:
            audit.execute("SET default_transaction_read_only=on")
            assert audit.execute("""SELECT play_key FROM play_installations WHERE org_id=%s AND goal_id=%s
                AND environment_name=%s AND operating_mode='ACT WITH APPROVAL' AND status='active'
                AND play_key=%s""", (ORG, goal, ENV, ALTERNATIVE)).fetchall() == [(ALTERNATIVE,)]
            (key, linked, meta), = audit.execute("""SELECT play_key,to_jsonb(workflow_run_ids),metadata
                FROM play_runs WHERE org_id=%s""", (ORG,)).fetchall()
            decision = plan_decision_id(org_id=ORG, objective_id=goal, revision_id=rev, step_key=SUPPORT)
            assert (key, linked, meta["objective_id"], meta["plan_revision_id"], meta["decision_id"]) == (
                SUPPORT, [run], goal, rev, decision)
            params, = audit.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (run,)).fetchone()
            seal, = params[fx.APPROVAL_SCOPE_KEY][fx.GATE_SEALS_KEY]
            assert all(seal[k] == proposed[k] for k in ("invoke_action", "arguments", "fingerprint"))
            saved = receipt(audit, run)
            (actor, proof), = audit.execute("""SELECT actor_id::text,metadata FROM audit_events
                WHERE org_id=%s AND resource_id=%s AND action='objective.in_run_target_confirmed'""",
                (ORG, run)).fetchall()
            assert actor == fx.SECOND and proof["evidenceFingerprint"] == offer["evidenceFingerprint"]
            assert proof["target"]["value"] == 12000 and proof["target"]["currency"] == "USD"
            record_property("origin", f"goal={goal} revision={rev} decision={decision} run={run} receipt={saved[0]}")
            observe(db, audit, pg, settings, goal, rev, run, saved, proof, record_property)


def observe(db, audit, pg, settings, goal, revision, run, saved, proof, record_property):
    with pytest.MonkeyPatch.context() as patch:
        db.execute("SET request.jwt.claim.role='service_role'")
        client, observer = MeasurementClient(db, pg), _ReadClient(audit)
        client.settlements = []
        reads = transport(patch, db, reread=True)
        patch.setattr(attribution, "get_supabase_client", lambda _: client)
        patch.setattr(ranking, "_ledger", None)
        patch.setattr(ranking, "get_settings", lambda: settings)
        patch.setattr(ranking, "get_supabase_client", lambda profile: client if profile is settings else None)

        def plan():
            return plan_state(observer, ORG, goal)

        def revisions():
            return audit.execute("""SELECT id::text,estimated_impact->>'predecessorId',to_jsonb(p)
                FROM goal_plans p WHERE goal_id=%s AND org_id=%s
                ORDER BY (estimated_impact->>'revision')::int""", (goal, ORG)).fetchall()

        def events():
            return [r for r, in audit.execute("""SELECT to_jsonb(e) FROM intelligence_outcome_events e
                WHERE org_id=%s AND workflow_run_id=%s ORDER BY id""", (ORG, run))]

        def verified_rows():
            return [r for r in events() if "verified_from_actioned_outcome_id" in r["metadata"]]

        def evidence():
            balances = credit_objective_results(
                list_play_business_results(client, ORG, limit=5000, max_limit=5000, paginate=True), goal)
            return dict(credit=balances, rows=events(),
                        writes=audit.execute("SELECT account,id,stage,writes,next_step,closed_at FROM fixture_deal").fetchall(),
                        runs=audit.execute("SELECT id::text,status FROM workflow_runs").fetchall(),
                        claims=audit.execute("""SELECT id::text,original_args,claim_generation,dispatch_committed_at
                            FROM write_invoke_idempotency WHERE status='completed'""").fetchall(),
                        signals=audit.execute("""SELECT id::text,polarity,metadata->>'verified_result_id'
                            FROM intelligence_learning_signals ORDER BY id""").fetchall(),
                        votes=audit.execute("""SELECT id::text,outcome_polarity,metadata->>'verified_result_id'
                            FROM strategy_performance_records ORDER BY id""").fetchall())

        def tick(clock):
            step = asyncio.run(run_product_tick(client=client, org_id=ORG, clock=clock, settings=settings))
            assert all(step[k] for k in ("loop_completed", "measurement_completed_once", "replan_completed_once")), (
                clock, step["summary"].get("errors"), step["summary"].get("learning_pending"))
            assert step["summary"]["verified"] == 0 and step["replan"]["scanned"] == 1
            return step


        prior = plan()
        assert prior["id"] == revision and prior["environment"] == fx.ENV_ID
        assert prior["contract"]["metricKey"] == "won_revenue" and prior["contract"]["target"].get("value") is None
        actioned, = [row for row in events() if row["metadata"].get("verification_state") == "ACTIONED"]
        event = actioned["id"]
        receipt = actioned["metadata"]["governed_receipt"]
        source = saved[1]["_approved_measurement_source"]
        assert receipt["receiptId"] == saved[0] and receipt["source"] == source and source["record_id"] == DEAL
        target = proof["target"]
        window = target["window"]
        start = datetime.fromisoformat(window["start"]).replace(tzinfo=UTC)
        anchor = datetime.fromisoformat(actioned["created_at"])
        recipe = get_recipe("crm-deal-progress")[1]
        earliest = anchor + timedelta(hours=recipe.measure_after_hours)
        lost = max(start + timedelta(hours=2), earliest + timedelta(hours=2))
        due = lost + timedelta(hours=1)
        assert anchor < earliest < lost < due < earliest + timedelta(days=recipe.measure_window_days)
        first = tick(earliest - timedelta(seconds=1))
        early = plan()
        assert early == prior and not verified_rows() and not reads and not client.settlements
        assert not evidence()["signals"] and not evidence()["votes"]

        edited = check_registered_order(audit, client, goal, run, actioned, anchor, earliest, record_property)
        with psycopg.connect(db.info.dsn, autocommit=True) as external:
            assert external.execute("""UPDATE fixture_deal SET stage='closedlost',closed_at=%s
                WHERE account=%s AND id=%s AND stage=%s AND writes=1 AND next_step=%s AND closed_at IS NULL""",
                (lost, ACCOUNT, DEAL, OPEN, CHANGE["hs_next_step"])).rowcount == 1

        closed_deal, journal = read_source(audit)
        assert len(journal) == 4 and journal[:3] == edited
        assert len({pid for pid, _, _ in journal}) == 4 and journal[2][0] == db.info.backend_pid
        assert journal[-1][2] == dict(edited[-1][2], stage="closedlost", closed_at=journal[-1][2]["closed_at"])
        assert datetime.fromisoformat(closed_deal["properties"]["closedate"]) == lost
        assert [row["writes"] for _, _, row in journal] == [0, 0, 1, 1]
        record_property("source", json.dumps([row for _, _, row in journal], separators=(",", ":")))

        measured = tick(due)
        verified = verified_rows()
        assert reads and set(reads) == {"closedlost"} and measured["summary"]["failed"] == len(verified) == 3
        assert {r["metadata"]["metric_key"] for r in verified} == {"won_revenue", "deals_won", "opportunities_created"}
        for row in verified:
            meta = row["metadata"]
            assert meta["governed_receipt"] == receipt and meta["measurement_source"] == source
            assert meta["verified_from_actioned_outcome_id"] == event and meta["objective_id"] == goal
            assert meta["source_of_record_verified"] is True and meta["verification_state"] == "VERIFIED FAILURE"
            assert meta["play_key"] == SUPPORT and meta["recipe_key"] == recipe.key and meta["counted_in_total"] is False
        primary, = [r for r in verified if r["metadata"]["metric_key"] == "won_revenue"]

        before = evidence()
        assert before["claims"] == [saved] and before["runs"] == [(run, "completed")]
        assert before["credit"]["creditedReceipts"] == 0
        confirmed = plan()
        assert confirmed["contract"]["target"] == target
        assert len(client.settlements) == 1 and client.settlements[0][1]["status"] == "confirmed"
        confirmation = confirmed["contract"]["targetConfirmation"]
        assert {k: confirmation[k] for k in proof} == proof
        record_property("loss", f"actioned={event} primary={primary['id']} closed={lost.isoformat()} "
                        f"observed={due.isoformat()} confirmed={confirmed['id']}")

        def read_review(current):
            with pytest.MonkeyPatch.context() as p, application(p, client, settings) as http:
                steps = progress(http, settings, goal, current["id"])
            review = current["shortfall_review"]
            support = review["supportingReview"]
            assert support["deferredPlayKeys"] == [SUPPORT]
            assert ALTERNATIVE in support["alternativePlayKeys"]
            assert review["executionAuthorized"] is False and review["causalSuperiorityEstablished"] is False
            for key, disposition in ((SUPPORT, "defer_failed_supporting_approach"),
                                     (ALTERNATIVE, "review_unfailed_alternative")):
                stored, = [s for s in revisions()[-1][2]["proposed_steps"] if s["playKey"] == key]
                assert stored["shortfallReview"] == steps[key]["shortfallReview"] == {
                    "disposition": disposition, "evidenceFingerprint": review["evidenceFingerprint"],
                    "executionAuthorized": False}
            return review["evidenceFingerprint"]

        def advance(clock, reason):
            previous = revisions()
            step = tick(clock)
            current, rows = plan(), revisions()
            assert current["reason"] == reason and step["replan"]["replanned"] == 1, (
                reason, current["reason"], step["replan"])
            assert rows[:-1] == previous and rows[-1][:2] == (current["id"], previous[-1][0])
            if reason != "dated_outcome_verdict":
                fingerprint = read_review(current)
            replay = tick(clock + timedelta(minutes=1))
            stable = plan()
            assert replay["replan"]["replanned"] == 0 and stable == current and revisions() == rows
            if reason != "dated_outcome_verdict":
                assert read_review(stable) == fingerprint
            assert evidence() == before
            return current, stable, [step, replay]

        shortfall_time = due + timedelta(hours=1)
        successor, replayed, shortfall_ticks = advance(shortfall_time, "below_target")
        fp = successor["shortfall_review"]["evidenceFingerprint"]
        assert successor["dated_progress"]["evidenceRefs"] == [{"receiptId": saved[0], "resultId": primary["id"]}]
        record_property("deferral", f"revision={successor['id']} fingerprint={fp} deferred={SUPPORT} ready={ALTERNATIVE}")
        later_time, _, closed, _ = later_update_clocks(
            successor, shortfall_time + timedelta(minutes=1), composer.REPLAN_EVERY)
        later, _, _ = advance(later_time, "scheduled")
        assert later["shortfall_review"]["evidenceFingerprint"] == fp
        verdict, final_replay, close_ticks = advance(closed, "dated_outcome_verdict")
        checks = verify_dated_update(
            original=prior, confirmed=confirmed, successor=successor, replay=replayed,
            terminal=verdict, terminal_replay=final_replay,
            lifecycle=dict(day=str(lost.date()), target=target, source=source, receipt=receipt),
            decisions=verified, actioned=actioned, ticks=[first, measured, *shortfall_ticks, *close_ticks],
            before=before, after=evidence())["checks"]
        assert read_source(audit) == (closed_deal, journal)
        # The separate rep reopened BEFORE the edit. Never supply a substitute "proved" flag.
        record_property("checks", json.dumps(checks, sort_keys=True))
        assert checks["declared_external_reopen_and_loss"] is False
        assert checks["persisted_changed_supporting_approach"] is True
        assert {k for k, ok in checks.items() if not ok} == {"declared_external_reopen_and_loss"}
        assert audit.execute("SELECT count(*) FROM play_runs").fetchone() == (1,)
        assert audit.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (1,)
        record_property("result", f"scheduled={later['id']} verdict={verdict['id']} ticks=8 replay=stable "
                        "persisted_changed_supporting_approach=true pre_edit_reopen=true declared_external_reopen_and_loss=false positive_credit=0")
