"""One synthetic CRM objective: real measurement, scoped learning, persisted adaptation and closure.

The provider read, candidate inventory, and pre-existing approved run/receipt are fixtures.
No live tenant, hosted sign-in, paid model, provider dispatch or independent M1 verdict is implied.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as measurement
from app.services import strategy_performance_ledger as ledger
from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG
from app.services.objective_execution_scope import objective_claims
from app.services.objective_outcome_receipts import committed_run_receipt
from app.services.objective_research_lifecycle import new_dispatch_blocker
from app.services.objective_progress_read import assistant_objective_progress
from app.services.verified_play_learning import deliver_verified_play_learning
from tests.services.test_objective_performance_intelligence import (
    fixture, add_plan, NOW, ORG, OBJ, ENV, ACTOR, REVIEWER, CONN, uid,
)

METRIC = "won_revenue"
PLAY = "b"
RIVAL = "a"


def resource(key):
    return {"playKey": key, "name": key, "objective": key, "status": "ready",
            "movesPrimary": True, "capabilities": [], "approvals": [], "measurement": {}}


def approved_action(db, plan, n, acted, *, environment="synthetic", play=PLAY):
    """Fixture boundary: one distinct, approval-bound, already committed CRM write."""
    run, receipt_id, action_id, installation = (uid(n*10+i+20000) for i in range(4))
    claim = objective_claims(org_id=ORG, environment_id=ENV, actor_id=ACTOR, objective_id=OBJ,
                             plan=plan, requests=[{"playKey": play}], key=f"synthetic-lifecycle-{n}")[0]
    db.table("play_runs").insert({"started_at": (acted-timedelta(minutes=5)).isoformat(),
        "id": claim.run_id, "org_id": ORG, "play_key": play, "created_by": ACTOR,
        "installation_id": installation, "workflow_run_ids": [run],
        "metadata": {"objective_id": OBJ, "objective_execution": claim.marker(),
                     "execution_authority": "canonical_workflow_runtime"}}).execute()
    db.table("workflow_runs").insert({"id": run, "org_id": ORG, "environment": environment,
        "environment_id": ENV, "created_at": (acted-timedelta(minutes=4)).isoformat(),
        "completed_at": acted.isoformat(), "status": "completed", "triggered_by": ACTOR,
        "approval_status": "approved", "required_approvals": 1,
        "parameters": {"_core_objective_environment": ENV, "play": {
            "run_id": claim.run_id, "key": play, "installation_id": installation,
            "objective_id": OBJ, "execution_authority": "canonical_workflow_runtime"}}}).execute()
    db.table("run_approvals").insert({"org_id": ORG, "run_id": run, "approver_id": REVIEWER,
        "status": "approved", "created_at": (acted-timedelta(minutes=2)).isoformat()}).execute()
    record = str(9000+n)
    source = {"connector_id": CONN, "environment": environment, "account": "test-account", "record_id": record}
    db.table("write_invoke_idempotency").insert({"id": receipt_id, "org_id": ORG, "authority_run_id": run,
        "invoke_action": "hubspot.deals.update", "status": "completed", "claim_generation": 1,
        "dispatch_claim_generation": 1, "dispatch_committed_at": (acted-timedelta(minutes=1)).isoformat(),
        "connector_id": CONN, "original_args": {"connector_id": CONN, "deal_id": record,
                                                RECEIPT_SOURCE_ARG: source}}).execute()
    receipt = committed_run_receipt(db, ORG, run, "hubspot.deals.update")
    assert receipt["source"] == source
    action = db.table("intelligence_outcome_events").insert({"id": action_id, "org_id": ORG,
        "outcome_event": "play_business_result", "workflow_run_id": run, "created_at": acted.isoformat(),
        "metadata": {"verification_state": "ACTIONED", "objective_id": OBJ, "objective_environment_id": ENV,
            "play_key": play, "play_version": "1", "governed_receipt": receipt,
            "source_record_candidates": [{"recipe_key": "crm-deal-progress", "system": "hubspot",
                                                "record_type": "deal", "record_id": record}]}}).execute().data[0]
    return action, source


def measure(db, action, source, amount, at, *, stage="won"):
    reads = []
    # Existing-record updates require a later independently dated won event.
    business_date = (datetime.fromisoformat(action["created_at"]).date() + timedelta(days=1)).isoformat()
    assert business_date <= at.date().isoformat()
    def reader(_recipe, record, _windows):
        assert record == source["record_id"]
        reads.append(record)
        return {"current": {"evidence": {"stage_outcome": stage, "amount": amount,
            "currency": "USD", "closedate": business_date}}, "measurement_source": source}
    summary = measurement.measure_actioned_row(db, ORG, action, reader=reader, now=at)
    assert summary.verified and not summary.errors, summary.as_dict()
    assert reads
    # Distinguish source observation time from the actual wall clock of the test.
    rows = [row for row in db.rows("intelligence_outcome_events")
            if row["outcome_event"] == "play_business_result" and
            (row.get("metadata") or {}).get("verified_from_actioned_outcome_id") == action["id"]]
    result, = [row for row in rows if row["metadata"].get("metric_key") == METRIC and
                row["metadata"].get("verification_state") == ("VERIFIED SUCCESS" if stage == "won" else "VERIFIED FAILURE")]
    for row in rows:
        db.table("intelligence_outcome_events").update({"created_at": at.isoformat()}).eq("id", row["id"]).execute()
    assert deliver_verified_play_learning(db, ORG, result["id"]) == "complete"
    return reader, result


def test_one_agreed_crm_objective_learns_replans_completes_without_duplicate_credit(monkeypatch):
    db, contract = fixture()
    contract.update(metricKey=METRIC, unit="currency", sourceSystem="hubspot",
        verificationRecipe="crm-deal-progress", definition="Won revenue", direction="increase",
        target={"value": 200, "currency": "USD", "period": "month", "window": {
            "kind":"dated", "timezone":"UTC", "start":"2026-12-01", "end":"2026-12-31"}})
    db.table("goals").update({"success_metrics":{"contract":contract}}).eq("id", OBJ).execute()
    clock = [NOW-timedelta(days=7)]
    db.table("goals").update({"created_at":(clock[0]-timedelta(days=1)).isoformat()}).eq("id",OBJ).execute()
    initial = add_plan(db, contract, 1)
    db.table("goal_plans").update({"estimated_impact":{**initial["estimated_impact"],
        "planned_at":clock[0].isoformat()}}).eq("id",initial["id"]).execute()
    monkeypatch.setattr(composer,"_now",lambda:clock[0])
    monkeypatch.setattr(ledger,"_now",lambda:NOW-timedelta(days=30))
    monkeypatch.setattr(ledger,"get_supabase_client",lambda *_a,**_k:db)
    monkeypatch.setattr(ledger,"get_strategy_performance_ledger",lambda *_a,**_k:ledger.StrategyPerformanceLedger())
    monkeypatch.setattr("app.services.capability_availability.load_blocks",lambda *_a,**_k:[])
    monkeypatch.setattr(composer,"org_context",lambda *_a,**_k:{"connected":[],"blocks":[],"webResearch":{},"plan":{}})
    monkeypatch.setattr(composer,"discover_resources",lambda *_a,**_k:[resource(RIVAL),resource(PLAY)])
    monkeypatch.setattr(composer,"compose",lambda *_a,**_k:{})
    monkeypatch.setattr(composer,"assess_feasibility",lambda *_a,**_k:{})
    monkeypatch.setattr(composer,"summarize",lambda *_a,**_k:"")
    monkeypatch.setattr("app.services.objective_progress_read._require_member",lambda *_:None)
    settings=SimpleNamespace(app_env="test",objective_verified_reuse_qualification_enabled=True)
    def current():
        return composer.load_objective(db,ORG,OBJ)["plan"]
    def tick():
        result = composer.replan_due_objectives(db,settings=settings,org_id=ORG,now=clock[0])
        if result["replanned"]:
            # Emulate the database server timestamp for the in-memory adapter.
            db.table("goal_plans").update({"created_at":clock[0].isoformat()}).eq("id",current()["id"]).execute()
        return result
    def approve(n):
        acted=clock[0]+timedelta(minutes=5)
        pair=approved_action(db,current(),n,acted)
        clock[0]=acted+timedelta(hours=25)
        return pair
    def progress():
        return composer.objective_progress(db,ORG,OBJ)
    def votes():
        return [r for r in db.rows("strategy_performance_records")
                if r["segment_key"]=="objective:"+METRIC and r["strategy_key"]=="play:"+PLAY]
    assert ledger.MIN_SAMPLES_FOR_UCB==5
    for n in range(1,5):
        action,source=approve(n)
        measure(db,action,source,10,clock[0])
        assert tick()["replanned"]==1
        assert [s["playKey"] for s in current()["proposed_steps"]]==[RIVAL,PLAY]
        assert tick()["replanned"]==0
    assert progress()["current"]==40 and len(votes())==4
    baseline=current()
    assert [s["playKey"] for s in baseline["proposed_steps"]]==[RIVAL,PLAY]
    assert baseline["estimated_impact"]["reason"]=="below_target"
    assert tick()["replanned"]==0

    action,source=approve(5)
    assert progress()["current"]==40 and len(votes())==4
    reader,result=measure(db,action,source,10,clock[0])
    assert progress()["current"]==50 and len(votes())==5
    assert tick()["replanned"]==1
    learned=current()
    assert learned["estimated_impact"]["predecessorId"]==baseline["id"]
    assert [s["playKey"] for s in learned["proposed_steps"]]==[PLAY,RIVAL]
    assert learned["proposed_steps"][0]["strategyEvidence"]["decidedSamples"]==5
    assert len({r["metadata"]["governed_receipt_id"] for r in votes()})==5
    before=deepcopy(progress()["attributedToObjective"])
    measurement.measure_actioned_row(db,ORG,action,reader=reader,now=clock[0])
    assert deliver_verified_play_learning(db,ORG,result["id"])=="complete"
    assert tick()["replanned"]==0 and current()["id"]==learned["id"]
    assert progress()["attributedToObjective"]==before and len(votes())==5

    # A further separately approved action under the learned saved plan reaches the agreed target.
    action,source=approve(6)
    measure(db,action,source,150,clock[0])
    p=progress()
    assert p["current"]==200 and p["completionLifecycle"]["status"]=="verified_target_met"
    assert p["attributedToObjective"][METRIC]==contract["target"]["value"]==200 and len(votes())==6
    assert new_dispatch_blocker(composer.load_objective(db,ORG,OBJ),now=clock[0],progress=p)
    assert tick()["replanned"]==0 and current()["id"]==learned["id"]

    clock[0]=datetime(2027,1,2,tzinfo=timezone.utc)
    assert tick()["replanned"]==1
    final=current()
    assert final["estimated_impact"]["datedVerdict"]["verdict"]=="succeeded"
    assert final["estimated_impact"]["datedVerdict"]["evidence"]["evidenceCount"]==6
    assert final["estimated_impact"]["predecessorId"]==learned["id"]
    assert composer.load_objective(db,ORG,OBJ)["success_metrics"]["contract"]==contract
    assert tick()["replanned"]==0 and current()["id"]==final["id"]
    shared=assistant_objective_progress(db,org_id=ORG,environment_name="synthetic",actor_id=ACTOR,
        conversation_id="test-conversation",turn_id="test-turn",objective_id=OBJ)
    assert shared["completionLifecycle"]["status"]=="window_closed_target_met"
    assert shared["completionLifecycle"]["executionAuthorized"] is False
    assert "revisionId" not in shared["completionLifecycle"]
    assert composer.strategy_evidence(ORG,METRIC,[PLAY,RIVAL],environment_name="synthetic",
        environment_id="foreign-workspace",settings=settings)[PLAY]["decidedSamples"]==0


def test_fixture_exact_count_reflects_filtered_inventory_before_limit():
    from app.outcome_packs.memory_store import MemoryStore
    db=MemoryStore()
    for i in range(5):
        db.table("fixture").insert({"id":str(i),"tenant":"a" if i<4 else "b"}).execute()
    result=db.table("fixture").select("id",count="exact").eq("tenant","a").order("id").limit(2).execute()
    assert len(result.data)==2 and result.count==4
    next_page=db.table("fixture").select("id",count="exact").eq("tenant","a").gt("id","1").limit(2).execute()
    assert next_page.count==2


def test_staging_loss_replan_references_exact_shadow_candidate_at_scheduler_decision_clock(monkeypatch):
    """Reproduce the hosted clock split with real receipt/measurement/learner/plan."""
    db, contract = fixture()
    db.table("environments").update({"name": "staging"}).eq("id", ENV).execute()
    contract.update(metricKey=METRIC, unit="currency", sourceSystem="hubspot",
        verificationRecipe="crm-deal-progress", definition="Won revenue", direction="increase",
        target={"value": 200, "currency": "USD", "period": "month", "window": {
            "kind": "dated", "timezone": "UTC", "start": "2027-01-01", "end": "2027-01-31"}})
    # A previous definition-confirmed, same-workspace metric; the qualification
    # separately proves explicit researched target confirmation.
    db.table("goals").update({"success_metrics": {"contract": contract},
                             "created_at": NOW.isoformat()}).eq("id", OBJ).execute()
    initial = add_plan(db, contract, 1)
    acted = NOW + timedelta(hours=1)
    due = datetime(2027, 1, 1, 13, tzinfo=timezone.utc)
    db.table("goal_plans").update({"estimated_impact": {**initial["estimated_impact"],
        "planned_at": due.isoformat()}}).eq("id", initial["id"]).execute()

    settings = SimpleNamespace(app_env="test", supabase_url="http://127.0.0.1:54321",
        objective_verified_reuse_qualification_enabled=True,
        objective_verified_reuse_qualification_org_id=ORG,
        objective_verified_reuse_qualification_environment_id=ENV)
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    monkeypatch.setattr(ledger, "_now", lambda: NOW)
    monkeypatch.setattr(ledger, "get_supabase_client", lambda *_a, **_k: db)
    monkeypatch.setattr(ledger, "get_strategy_performance_ledger",
                        lambda *_a, **_k: ledger.StrategyPerformanceLedger(settings))
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    monkeypatch.setattr(composer, "org_context", lambda *_a, **_k: {"connected": [], "blocks": [], "webResearch": {}, "plan": {}})
    monkeypatch.setattr(composer, "discover_resources", lambda *_a, **_k: [resource(RIVAL), resource(PLAY)])
    monkeypatch.setattr(composer, "compose", lambda *_a, **_k: {})
    monkeypatch.setattr(composer, "assess_feasibility", lambda *_a, **_k: {})
    monkeypatch.setattr(composer, "summarize", lambda *_a, **_k: "")

    action, source = approved_action(db, initial, 21, acted, environment="staging", play=RIVAL)
    # Fixture source clock: the loss occurs in the future target window,
    # not on the day the original existing-record update ran.
    def reader(_recipe, record, _windows):
        assert record == source["record_id"]
        return {"current": {"evidence": {"stage_outcome": "lost", "amount": 125,
            "currency": "USD", "closedate": "2027-01-01"}}, "measurement_source": source}
    summary = measurement.measure_actioned_row(db, ORG, action, reader=reader, now=due)
    assert not summary.errors
    rows = [r for r in db.rows("intelligence_outcome_events")
            if r.get("metadata", {}).get("verified_from_actioned_outcome_id") == action["id"]]
    loss, = [r for r in rows if r["metadata"].get("metric_key") == METRIC
             and r["metadata"].get("verification_state") == "VERIFIED FAILURE"]
    for row in rows:
        db.table("intelligence_outcome_events").update({"created_at": due.isoformat()}).eq("id", row["id"]).execute()
    assert deliver_verified_play_learning(db, ORG, loss["id"]) == "complete"
    learned, = [r for r in db.rows("strategy_performance_records") if r["segment_key"] == "objective:"+METRIC]
    shadow = learned["metadata"]["learning_candidate"]
    assert shadow["state"] == "shadow" and learned["metadata"]["governed_receipt_id"] == action["metadata"]["governed_receipt"]["receiptId"]
    assert learned["metadata"]["measurement_environment_id"] == ENV
    before = composer.strategy_evidence(ORG, METRIC, [RIVAL, PLAY], environment_name="staging",
        environment_id=ENV, settings=settings, decision_at=NOW)
    assert before[RIVAL]["decidedSamples"] == 0 and "learningCandidateIds" not in before[RIVAL]

    # Negative controls: a future row and a foreign workspace/metric cannot
    # contribute votes or candidate IDs at the exact decision instant.
    for i, overrides in enumerate((
        {"created_at": (due+timedelta(seconds=1)).isoformat()},
        {"metadata": {**learned["metadata"], "measurement_environment_id": uid(999)}},
        {"segment_key": "objective:deals_won"},
        {"org_id": uid(998)},
    ), start=1):
        fake = deepcopy(learned)
        fake.update({"id": uid(88000+i), **overrides})
        fake["metadata"].update({"governed_receipt_id": uid(88100+i),
                                 "verified_result_id": uid(88200+i),
                                 "learning_candidate": {**shadow, "id": uid(88300+i)}})
        db.table("strategy_performance_records").insert(fake).execute()

    assert composer.replan_due_objectives(db, org_id=ORG, settings=settings, now=due)["replanned"] == 1
    goal = composer.load_objective(db, ORG, OBJ)
    successor = goal["plan"]
    assert successor["id"] != initial["id"] and goal["success_metrics"]["contract"] == contract
    impact = successor["estimated_impact"]
    assert impact["reason"] == "below_target" and impact["predecessorId"] == initial["id"]
    assert impact["environmentId"] == ENV and impact["planned_at"] == due.isoformat()
    assert impact["strategySelection"]["decisionAt"] == due.isoformat()
    assert impact["strategySelection"]["evidenceUsed"] is False  # one loss is not a promoted preference
    assert impact["strategySelection"]["learningCandidateIds"] == [shadow["id"]]
    assert [s["playKey"] for s in successor["proposed_steps"]] == [PLAY, RIVAL]
    step = successor["proposed_steps"][1]["strategyEvidence"]
    assert step["decidedSamples"] == 1 and step["winRate"] == 0
    assert step["learningCandidateIds"] == [shadow["id"]]
    assert impact["strategyComparison"]["shortfallAdaptation"]["executionAuthorized"] is False
    assert impact["verifiedProgress"]["datedOutcome"]["evidenceRefs"] == [
        {"receiptId": action["metadata"]["governed_receipt"]["receiptId"], "resultId": loss["id"]}]

    assert deliver_verified_play_learning(db, ORG, loss["id"]) == "complete"
    assert composer.replan_due_objectives(db, org_id=ORG, settings=settings, now=due)["replanned"] == 0
    assert composer.load_objective(db, ORG, OBJ)["plan"]["id"] == successor["id"]
    assert len([r for r in db.rows("strategy_performance_records")
                if r["metadata"].get("verified_result_id") == loss["id"]]) == 1
    # Final verdict uses the same contract, not the outcome contribution as a
    # census: missed receipted contribution stays an inconclusive business result.
    closed = datetime(2027, 2, 1, 1, tzinfo=timezone.utc)
    assert composer.replan_due_objectives(db, org_id=ORG, settings=settings, now=closed)["replanned"] == 1
    terminal = composer.load_objective(db, ORG, OBJ)["plan"]
    verdict = terminal["estimated_impact"]["datedVerdict"]
    assert verdict["verdict"] == "inconclusive" and verdict["contributionStatus"] == "missed"
    assert verdict["target"] == 200 and verdict["evidenceFingerprint"]
    assert terminal["estimated_impact"]["predecessorId"] == successor["id"]
    assert composer.replan_due_objectives(db, org_id=ORG, settings=settings, now=closed)["replanned"] == 0
