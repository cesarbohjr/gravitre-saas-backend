"""M1 G3. A supporting Play's own approved deal edit precedes a dated revenue loss."""
import asyncio
import json
from datetime import UTC, datetime, timedelta
from threading import Lock
from types import SimpleNamespace

import psycopg
import pytest

from app.core.durable_insert import outcome_delivery_id
from app.outcome_packs.registry import get_recipe
from app.plays.outcomes import list_play_business_results
from app.services import objective_capability_composer as composer
from app.services import outcome_attribution_service as attribution
from app.services import strategy_performance_ledger as ranking
from app.services import sealed_read_execution
from app.services.objective_outcome_receipts import _required_decisions, credit_objective_results
from app.services.objective_performance_intelligence import qualified_objective_decisions
from observe import (
    DATED_LEARNING_KEYS, DATED_UPDATE_KEYS, apply_dated_update_lifecycle, later_update_clocks,
    observe_update_learning, plan_state, read_update_learning, verify_dated_learning, verify_dated_update,
)
from qualify_crm_grant_boundary import receipt
from qualify_sales_next_step_restart import durable_snapshot
from qualify_sales_target import (
    ACCOUNT, ACTION, BASE, CHANGE, CID, DEAL, ENV, OPEN, ORG, STATEMENT, TARGET,
    MeasurementClient, _ReadClient, application, fx, hubspot, install, plan_decision_id,
    interrupt_and_recover, pristine, sales_source, signed, transport, workspace,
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
        session_id integer, previous jsonb, recorded jsonb, changed_at timestamptz NOT NULL DEFAULT clock_timestamp())""")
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
        return historical, reopened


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
    return edited, journal


SAFE_ORDER = "outside_rep_reopen_before_approved_next_step_then_independent_loss"


def grade_safe_reopen_next_step_loss(*, snapshots, journal, recorded_at, run, saved,
                                    actioned, primary, observed_at, checks):
    """Grade the ordinary open-deal edit independently of the historical correction."""
    assert len(DATED_UPDATE_KEYS) == 11 and set(checks) == set(DATED_UPDATE_KEYS)
    legacy, *shared = DATED_UPDATE_KEYS
    assert legacy == "declared_external_reopen_and_loss"
    assert len(snapshots) == len(journal) == len(recorded_at) == 4
    assert all(a < b for a, b in zip(recorded_at, recorded_at[1:]))
    assert len({pid for pid, _, _ in journal}) == 4
    for deal, (_, before, after) in zip(snapshots, journal):
        assert deal["id"] == before["id"] == after["id"] == DEAL
        assert before["account"] == after["account"] == ACCOUNT
        props = deal["properties"]
        assert (props["amount"], props["deal_currency_code"]) == ("1000", "USD")
        assert (props["dealstage"], props.get("hs_next_step")) == (after["stage"], after["next_step"])

    original, reopened, edited, lost = [row for _, _, row in journal]
    assert original["stage"] == lost["stage"] == "closedlost"
    assert reopened == dict(original, stage=OPEN, closed_at=None, reopened_at=original["last_activity"])
    assert reopened["writes"] == 0 and reopened["next_step"] is None
    assert edited == dict(reopened, writes=1, next_step=CHANGE["hs_next_step"])
    assert lost == dict(edited, stage="closedlost", closed_at=lost["closed_at"])
    # Journal time orders the four transactions. The later simulated close and
    # observation have their own business clock, independent of the test duration.
    previous = datetime.fromisoformat(original["closed_at"])
    opening = datetime.fromisoformat(reopened["reopened_at"])
    edit = recorded_at[2]
    loss = datetime.fromisoformat(lost["closed_at"])
    assert previous < opening < edit < loss < observed_at
    receipt = actioned["metadata"]["governed_receipt"]
    source = dict(account=ACCOUNT, connector_id=CID, environment=ENV, record_id=DEAL)
    assert receipt["runId"] == run and receipt["receiptId"] == saved[0]
    assert receipt["source"] == saved[1]["_approved_measurement_source"] == source
    meta = primary["metadata"]
    assert meta["verified_from_actioned_outcome_id"] == actioned["id"]
    assert meta["source_of_record_verified"] is True and meta["measurement_source"] == source
    assert meta["governed_receipt"] == receipt and meta["business_effective_date"] == str(loss.date())
    assert meta["verification_state"] == "VERIFIED FAILURE" and meta["counted_in_total"] is False
    return {SAFE_ORDER: True, **{key: checks[key] for key in shared}}


def test_signed_supporting_play_deferral(monkeypatch, record_property):
    exercise_supporting_play(monkeypatch, record_property, interrupt=False)


def test_signed_supporting_play_recovery(monkeypatch, record_property):
    exercise_supporting_play(monkeypatch, record_property, interrupt=True)


def actioned_receipt(reader, run):
    (event, link), = reader.execute("""SELECT id::text, metadata->'governed_receipt'
        FROM intelligence_outcome_events WHERE org_id=%s AND workflow_run_id=%s
        AND metadata->>'verification_state'='ACTIONED'""", (ORG, run)).fetchall()
    assert link["runId"] == run
    return event, link


def exercise_supporting_play(monkeypatch, record_property, *, interrupt):
    with workspace(monkeypatch) as (db, pg, client, settings, http, approver):
        prior_reads = prepare_reopened_deal(db)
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
        assert http.post(path + "/approve", headers=member, json={}).status_code == 403
        assert not calls
        pristine(db)
        research = http.post(path + "/approve", headers=reviewer, json={})
        assert research.status_code == 200 and research.json()["status"] == "awaiting_approval"
        research_result = research.json()["objectiveResearch"]
        assert db.execute("""SELECT actor_id::text,metadata FROM audit_events WHERE org_id=%s
            AND resource_id=%s AND action='objective.approved_research'""", (ORG, run)).fetchall() == [
                (fx.REVIEWER, research_result)]
        packet = research_result["targetResearch"]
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
        resume = path + "/resume"
        before = list(calls)
        assert http.post(resume, headers=member, json=approval).status_code == 403
        selection = approval["targetConfirmation"]
        for choice in (None, {**selection, "evidenceFingerprint": "0"*64}, {**selection, "gateId": "other"}):
            body = {"decision": "approved"} if choice is None else {**approval, "targetConfirmation": choice}
            reply = http.post(resume, headers=approver, json=body)
            assert reply.status_code == 400 and reply.json()["detail"] == "Explicit research target confirmation required"
            pending = http.get(path, headers=approver).json()["run"]
            assert pending["status"] == "awaiting_approval" and calls == before
            assert pending["parameters"]["_graph_execution"]["approval_context"] == shown
            assert not db.execute("SELECT id FROM audit_events WHERE action='objective.in_run_target_confirmed'").fetchall()
            pristine(db)

        if interrupt:
            # Reuse the signed worker and the actual bucket, scheduler and receipt
            # reconciler. The parent keeps the independent source journal alive.
            interrupt_and_recover(pg, db, settings, run, calls, approval, record_property)
            final = http.get(path, headers=approver)
            assert final.status_code == 200 and final.json()["run"]["status"] == "completed"
        else:
            final = http.post(resume, headers=approver, json=approval)
            assert final.status_code == 200 and final.json()["status"] == "completed", (
                final.status_code, [step.get("error_code") for step in final.json().get("steps", [])])
        detail = f"/crm/v3/objects/deals/{DEAL}"
        assert [p for method, p in calls if method == "PATCH"] == [detail]
        if interrupt:
            assert calls[calls.index(("PATCH", detail)) + 1:] == [("GET", detail)]
        terminal = durable_snapshot(db.info.dsn, run, workflow, recovered=interrupt)
        original = actioned_receipt(db, run)
        prior_calls = list(calls)
        assert http.post(resume, headers=approver, json=approval).status_code == 400
        assert calls == prior_calls
        assert durable_snapshot(db.info.dsn, run, workflow, recovered=interrupt) == terminal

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
            assert actioned_receipt(audit, run) == original
            assert original[1]["receiptId"] == saved[0]
            (actor, proof), = audit.execute("""SELECT actor_id::text,metadata FROM audit_events
                WHERE org_id=%s AND resource_id=%s AND action='objective.in_run_target_confirmed'""",
                (ORG, run)).fetchall()
            assert actor == fx.SECOND and proof["evidenceFingerprint"] == offer["evidenceFingerprint"]
            assert proof["target"]["value"] == 12000 and proof["target"]["currency"] == "USD"
            record_property("origin", f"goal={goal} revision={rev} decision={decision} run={run} receipt={saved[0]}")
            observe(db, audit, pg, settings, goal, rev, run, saved, actor, proof, prior_reads,
                    record_property, completion_actor=fx.REQUESTER if interrupt else fx.SECOND)
            if interrupt:
                baseline, reconciled, _, _, completed = terminal
                assert audit.execute("SELECT id::text FROM agent_action_outcomes").fetchall() == [(baseline["id"],)]
                assert audit.execute("""SELECT to_jsonb(l) FROM audit_logs l
                    WHERE action='workflow.run.write_reconciled'""").fetchall() == [(reconciled,)]
                assert audit.execute("""SELECT to_jsonb(e) FROM intelligence_outcome_events e
                    WHERE outcome_event='workflow_executed'""").fetchall() == [(completed,)]
                assert actioned_receipt(audit, run) == original
                record_property("recovery", json.dumps(dict(
                    run=run, receipt=saved[0], generation=saved[2], baseline=baseline["id"],
                    reconciliation=reconciled["id"], completion=completed["id"], actioned=original[0],
                ), sort_keys=True))


def measurement_logs(audit):
    # This scheduler has no member or workflow principal. Its generic tool
    # records use the nullable actor contract, with the org as resource.
    return audit.execute("""SELECT id::text, action, actor_id, org_id::text, resource_id::text,
                                   details->>'action', details->>'connector_id',
                                   details->>'execution_actor_source'
        FROM audit_logs WHERE action LIKE 'tool.invoke.%'
        ORDER BY created_at, id""").fetchall()


def verify_measurement_delta(previous, current, count):
    assert current[:len(previous)] == previous
    fresh = current[len(previous):]
    assert len(fresh) == 2 * count, (count, len(fresh))
    for index, (_, action, *scope) in enumerate(fresh):
        assert action == ("tool.invoke.requested", "tool.invoke.completed")[index % 2]
        assert scope == [None, ORG, ORG, "hubspot.deals.get", CID, "unattributable_label"]
    return [row[0] for row in fresh]


def lifecycle_audits(audit, goal, run, proof, confirmation, completion_actor):
    # The signed lifecycle and the generic scheduler reads have different identities.
    delivery = outcome_delivery_id(ORG, run, "completed", "audit")
    for table, column in (("audit_events", "metadata"), ("audit_logs", "details")):
        assert audit.execute(f"""SELECT id::text, actor_id::text, {column}->>'status' FROM {table}
            WHERE org_id=%s AND resource_id=%s AND resource_type='workflow_run'
            AND action='workflow.execute.completed'""", (ORG, run)).fetchall() == [
                (delivery, completion_actor, "completed")]
    (confirmed, actor, details), = audit.execute("""SELECT id::text, actor_id::text, metadata FROM audit_events
        WHERE org_id=%s AND resource_id=%s AND action='objective.in_run_target_confirmed'""",
        (ORG, run)).fetchall()
    assert actor == fx.SECOND and details == proof
    (settled, actor, details), = audit.execute("""SELECT id::text, actor_id::text, metadata FROM audit_events
        WHERE org_id=%s AND resource_id=%s AND action='goal.in_run_target_settled'""",
        (ORG, goal)).fetchall()
    assert actor == fx.SECOND and details == dict(
        revisionId=confirmation["revisionId"], parentRevisionId=confirmation["parentRevisionId"],
        environmentId=fx.ENV_ID, originRunId=run, originVerifiedResultId=confirmation["originVerifiedResultId"],
        evidenceFingerprint=proof["evidenceFingerprint"])
    return dict(completed=delivery, confirmed=confirmed, settled=settled)


def observe(db, audit, pg, settings, goal, revision, run, saved, actor, proof, prior_reads, record_property, *, completion_actor):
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

        assert audit.info.backend_pid != db.info.backend_pid
        # Signed research already read the deal, sometimes using the same org
        # resource. Compare actual UUID rows across measurement, including replay.
        def member_reads():
            return audit.execute("""SELECT id::text, org_id::text, actor_id::text, action, resource_id::text
                FROM audit_events WHERE action LIKE 'tool.invoke.%'
                AND metadata->>'action'='hubspot.deals.get' ORDER BY id""").fetchall()

        signed_reads = member_reads()
        assert signed_reads and all(org == ORG and user in {fx.REQUESTER, fx.REVIEWER, fx.SECOND}
                                    for _, org, user, _, _ in signed_reads)
        initial_logs = measurement_logs(audit)
        tool_ids, per_tick, calls = [], [], []
        # One compiled read fetches the deal and its normalized evidence.
        # Observe the real invocation and its two deal GETs independently.
        invoke = sealed_read_execution.invoke_compiled_read

        def observe_read(ctx, action, params, **kwargs):
            start = len(reads)
            result = invoke(ctx, action, params, **kwargs)
            calls.append((ctx.actor_id, ctx.org_id, ctx.environment_name, ctx.connector_id,
                          action, params.get("deal_id"), params.get("include_evidence"),
                          result.success, len(reads) - start))
            return result

        patch.setattr(sealed_read_execution, "invoke_compiled_read", observe_read)

        def tick(clock):
            previous = measurement_logs(audit)
            start = len(calls)
            step = asyncio.run(run_product_tick(client=client, org_id=ORG, clock=clock, settings=settings))
            assert all(step[k] for k in ("loop_completed", "measurement_completed_once", "replan_completed_once")), (
                clock, step["summary"].get("errors"), step["summary"].get("learning_pending"))
            assert step["summary"]["verified"] == 0 and step["replan"]["scanned"] == 1
            count = len(calls) - start
            for observed in calls[start:]:
                assert observed == ("outcome-measurement", ORG, ENV, CID, "hubspot.deals.get",
                                    DEAL, True, True, 2)
            tool_ids.extend(verify_measurement_delta(previous, measurement_logs(audit), count))
            assert member_reads() == signed_reads
            per_tick.append(count)
            return step

        prior = plan()
        assert prior["id"] == revision and prior["environment"] == fx.ENV_ID and not prior["candidates"]
        initial, = revisions()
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

        open_deal, edited = check_registered_order(audit, client, goal, run, actioned, anchor, earliest, record_property)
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

        matching, excluded = qualified_objective_decisions(
            client, ORG, ENV, fx.ENV_ID, {goal}, list_play_business_results(client, ORG, limit=5000, max_limit=5000),
            datetime.min.replace(tzinfo=UTC), due)
        ids = {r["id"] for r in verified}
        assert not excluded and {d["resultId"] for d in matching} == ids
        assert all(d["receiptId"] == saved[0] and d["revisionId"] == revision and d["workflowRunId"] == run
                   and d["won"] is False for d in matching)
        assert len(matching) == len(ids) == 3
        before = evidence()
        assert before["claims"] == [saved] and before["runs"] == [(run, "completed")]
        credit = before["credit"]
        assert credit["creditedReceipts"] == credit["verifiedWithoutReceipt"] == 0
        assert credit["measurementsClosedWithoutCredit"] == 3
        for key, polarity in (("signals", "negative"), ("votes", "loss")):
            assert len(before[key]) == 3 and {r[2] for r in before[key]} == ids
            assert all(r[1] == polarity for r in before[key])
        confirmed = plan()
        assert confirmed["contract"]["target"] == target
        assert len(client.settlements) == 1 and client.settlements[0][1]["status"] == "confirmed"
        confirmation = confirmed["contract"]["targetConfirmation"]
        assert {k: confirmation[k] for k in proof} == proof
        stamps = lifecycle_audits(audit, goal, run, proof, confirmation, completion_actor)
        args, settlement = client.settlements[0]
        assert confirmed["id"] == settlement["revisionId"] == confirmation["revisionId"]
        assert confirmation["originVerifiedResultId"] in ids
        original_row, settled_row = revisions()
        assert original_row == initial and settled_row[1] == revision
        # Replay the exact captured transaction against the now-advanced Goal.
        assert client.rpc("settle_objective_in_run_target", args).execute().data == {
            "status": "deferred", "reason": "goal_cas_or_consent"}
        repeated = plan()
        assert repeated == confirmed and revisions() == [initial, settled_row]

        def candidates():
            return read_update_learning(observer, org=ORG, environment=fx.ENV_ID, verified=verified)

        learning_rows = candidates()
        observation = observe_update_learning(
            observer, org=ORG, objective=goal, run=run, original=prior, early=early,
            confirmed=confirmed, repeated=repeated, verified=verified, actioned=actioned,
            settings=settings, decision_at=due, due_learning=learning_rows)
        assert observation["target_confirmation_settled_once"]
        assert observation["one_scoped_shadow_per_eligible_verified_loss"]
        assert len(learning_rows) == len(ids)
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
            assert evidence() == before and candidates() == learning_rows
            return current, stable, [step, replay]

        shortfall_time = due + timedelta(hours=1)
        successor, replayed, shortfall_ticks = advance(shortfall_time, "below_target")
        fp = successor["shortfall_review"]["evidenceFingerprint"]
        assert successor["dated_progress"]["evidenceRefs"] == [{"receiptId": saved[0], "resultId": primary["id"]}]
        record_property("deferral", f"revision={successor['id']} fingerprint={fp} deferred={SUPPORT} ready={ALTERNATIVE}")
        later_time, _, closed, _ = later_update_clocks(
            successor, shortfall_time + timedelta(minutes=1), composer.REPLAN_EVERY)
        later, later_replay, scheduled_ticks = advance(later_time, "scheduled")
        assert later["shortfall_review"]["evidenceFingerprint"] == fp
        verdict, final_replay, close_ticks = advance(closed, "dated_outcome_verdict")
        checks = verify_dated_update(
            original=prior, confirmed=confirmed, successor=successor, replay=replayed,
            terminal=verdict, terminal_replay=final_replay,
            lifecycle=dict(day=str(lost.date()), target=target, source=source, receipt=receipt),
            decisions=verified, actioned=actioned, ticks=[first, measured, *shortfall_ticks, *close_ticks],
            before=before, after=evidence())["checks"]
        learning = verify_dated_learning(
            original=prior, successor=successor, later=later, replay=later_replay, terminal=verdict,
            decision_observation=observation, learning_rows=learning_rows, final_learning_rows=candidates(),
            ticks=scheduled_ticks, before=before, after=evidence())
        selection = later["strategy"]
        record_property("learning", json.dumps(dict(
            checks=learning["checks"], receipt=receipt["receiptId"], primary=primary["id"],
            revision=later["id"], source=selection.get("source"), evidence_used=selection.get("evidenceUsed"),
            selected=selection.get("learningCandidateIds"), stored=later["candidates"],
            shadows={r["metadata"]["metric_key"]: dict(
                result=r["metadata"]["verified_result_id"], candidate=r["metadata"]["learning_candidate"]["id"])
                for r in learning_rows}), sort_keys=True))

        # A lost opportunity supplies no won-only duration/amount or qualified
        # open value. Only the original measurement engine can close those keys.
        pending = _required_decisions(event, actioned["metadata"]) - {r["metadata"]["decision_key"] for r in verified}
        assert len(pending) == credit["measurementsAwaitingVerification"] == 3
        recipes = [get_recipe(c["recipe_key"])[1] for c in actioned["metadata"]["source_record_candidates"]]
        deadlines = {anchor + timedelta(hours=r.measure_after_hours, days=r.measure_window_days) for r in recipes}
        deadline, = deadlines
        saved_rows = revisions()
        assert deadline > closed + timedelta(minutes=2)
        assert tick(deadline - timedelta(seconds=1))["summary"]["inconclusive"] == 0
        assert evidence() == before
        read_offset = len(reads)
        expired = tick(deadline + timedelta(seconds=1))
        assert expired["summary"]["inconclusive"] == 3 and set(reads[read_offset:]) == {"closedlost"}
        final = evidence()
        extra = [r["metadata"] for r in final["rows"] if r not in before["rows"]]
        assert len(extra) == 3 and all(r in final["rows"] for r in before["rows"])
        assert {m["decision_key"] for m in extra} == pending
        metrics = {m["metric_key"] for m in extra}
        assert metrics == {"qualified_pipeline_value", "sales_cycle_days", "average_deal_size"}
        for meta in extra:
            assert meta["verified_from_actioned_outcome_id"] == event
            assert meta["verification_state"] == "INCONCLUSIVE" and meta["inconclusive_reason"]
            assert meta["source_of_record_verified"] is False and meta["counted_in_total"] is False
        balances = final["credit"]
        assert balances["measurementsClosedWithoutCredit"] == 6
        assert balances["measurementsAwaitingVerification"] == balances["actionsAwaitingVerification"] == 0
        assert balances["creditedReceipts"] == balances["verifiedWithoutReceipt"] == 0
        assert all(before[k] == final[k] for k in ("signals", "votes", "writes", "runs", "claims"))
        assert revisions() == saved_rows and candidates() == learning_rows
        assert tick(deadline + timedelta(minutes=1))["summary"]["inconclusive"] == 0
        assert evidence() == final and revisions() == saved_rows and candidates() == learning_rows
        assert plan() == final_replay
        record_property("expiry", json.dumps(dict(
            deadline=deadline.isoformat(), inconclusive=sorted(metrics),
            pending=balances["measurementsAwaitingVerification"], closed_without_credit=balances["measurementsClosedWithoutCredit"],
            credited=balances["creditedReceipts"], signals=len(final["signals"]), votes=len(final["votes"]))))
        assert read_source(audit) == (closed_deal, journal)
        assert lifecycle_audits(audit, goal, run, proof, confirmation, completion_actor) == stamps
        assert sum(per_tick) == len(calls) > 0 and per_tick[0] == 0
        assert len(reads) == 2 * len(calls)
        assert len(set(tool_ids)) == 2 * len(calls)
        assert verify_measurement_delta(initial_logs, measurement_logs(audit), len(calls)) == tool_ids
        assert member_reads() == signed_reads
        record_property("measurement_audit", json.dumps(dict(
            reads_by_tick=per_tick, deal_gets=len(reads), log_ids=tool_ids,
            existing_member_events=len(signed_reads), lifecycle=stamps), sort_keys=True))
        # The separate rep reopened BEFORE the edit. Never supply a substitute "proved" flag.
        record_property("checks", json.dumps(checks, sort_keys=True))
        assert checks["declared_external_reopen_and_loss"] is False
        assert checks["persisted_changed_supporting_approach"] is True
        assert {k for k, ok in checks.items() if not ok} == {"declared_external_reopen_and_loss"}
        assert audit.execute("SELECT count(*) FROM play_runs").fetchone() == (1,)
        assert audit.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (1,)
        recorded_at = [ts for ts, in audit.execute("SELECT changed_at FROM fixture_history ORDER BY seq")]
        snapshots = (*prior_reads, open_deal, closed_deal)
        inputs = dict(
            snapshots=snapshots, journal=journal, recorded_at=recorded_at, run=run, saved=saved,
            actioned=actioned, primary=primary, observed_at=due, checks=checks)
        safe = grade_safe_reopen_next_step_loss(**inputs)
        # Falsify copies only. These controls never submit another action.
        reversed_edit = [recorded_at[i] for i in (0, 2, 1, 3)]
        drift = dict(open_deal, properties=dict(open_deal["properties"], amount="16000"))
        for change in (dict(recorded_at=reversed_edit),
                       dict(snapshots=(*prior_reads, drift, closed_deal)),
                       dict(saved=("different-receipt", *saved[1:]))):
            with pytest.raises(AssertionError):
                grade_safe_reopen_next_step_loss(**{**inputs, **change})
        record_property("safe_checks", json.dumps(safe, sort_keys=True))
        record_property("safe_order", json.dumps({
            "deal": DEAL, "account": ACCOUNT, "journal_times": [t.isoformat() for t in recorded_at],
            "usd": [d["properties"]["amount"] for d in snapshots], "field": "hs_next_step",
            "approved_by": actor, "receipt": saved[0], "primary": primary["id"],
        }, sort_keys=True))
        assert len(safe) == 11 and all(value is True for value in safe.values())
        assert set(learning["checks"]) == set(DATED_LEARNING_KEYS)
        assert all(v is True for v in learning["checks"].values()), learning["checks"]
        record_property("result", f"scheduled={later['id']} verdict={verdict['id']} ticks={len(per_tick)} replay=stable "
                        "persisted_changed_supporting_approach=true pre_edit_reopen=true declared_external_reopen_and_loss=false positive_credit=0")
