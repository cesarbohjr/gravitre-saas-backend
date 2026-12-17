"""Signed-in review of a failed primary approach; no direct product data mutation."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import time


def exercise_positive(*, http, requester, reviewer, client, org, workspace, oid, rev, contract,
                      pending, state, required, diagnostics):
    from app.config import get_settings
    from app.services import objective_capability_composer as composer, play_outcome_measurement as measurement
    from app.services.objective_outcome_receipts import credit_objective_results
    from app.plays.impact import counts_in_total
    from s2_crm_dataset_p import CONTACT_ID, MEETING_TITLE

    def stage(name):
        diagnostics["stage"] = name

    def rows():
        return client.table(measurement.LEDGER).select("id,metadata,created_at,workflow_run_id").eq(
            "org_id", org).eq("workflow_run_id", rid).execute().data or []

    def run():
        found = client.table("workflow_runs").select("id,status,parameters,environment_id").eq(
            "org_id", org).eq("id", rid).limit(2).execute().data or []
        return found[0] if len(found) == 1 else {}

    def wait_for(status):
        end = time.monotonic() + 40
        while time.monotonic() < end:
            current = run()
            if current.get("status") == status:
                return current
            if current.get("status") in {"failed", "cancelled", "rejected"}:
                break
            time.sleep(1)
        return {}

    def find(obj, key):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k == key:
                    yield v
                yield from find(v, key)
        elif isinstance(obj, list):
            for v in obj:
                yield from find(v, key)

    stage("select_ready_primary_approach")
    baseline = composer.load_objective(client, org, oid)
    old_plan = baseline["plan"]
    steps = old_plan["proposed_steps"]
    keys = [s["playKey"] for s in steps]
    eligible = [s["playKey"] for s in steps if s.get("status") == "ready" and s.get("movesPrimary") is True]
    # Observe actual product eligibility and installation, not a synthetic change to plan order.
    listed = http.get("/api/plays", headers=requester)
    by_key = {r.get("play", {}).get("key"): r for r in (listed.json().get("plays") or [])} if listed.is_success else {}
    diagnostic = {}
    for key in eligible:
        entry = by_key.get(key) or {}
        b = http.get(f"/api/plays/{key}/workflow-bindings", headers=requester)
        binding_count = len(b.json().get("workflowBindings") or []) if b.is_success else 0
        ready = entry.get("readiness") or {}
        diagnostic[key] = {"action_mode_earned": ready.get("act_with_approval_ready") is True,
                           "binding_count": binding_count,
                           "pending_run": any((r.get("parameters") or {}).get("play", {}).get("key") == key for r in pending)}
    diagnostics["primary_readiness"] = diagnostic
    required("two_ready_primary_alternatives", len(eligible) >= 2)
    matching = [r for r in pending if (r.get("parameters") or {}).get("play", {}).get("key") == eligible[0]]
    required("leading_primary_has_bound_pending_workflow", len(matching) == 1)
    selected = eligible[0]
    rid = matching[0]["id"]
    base = f"/api/workflows/runs/{rid}"
    required("initial_run_approval_required", run().get("status") == "pending_approval")
    stage("separate_run_approval")
    self_approval = http.post(base + "/approve", headers=requester, json={})
    required("requester_cannot_self_approve", not self_approval.is_success and not state.snapshot()["writes"]
             and run().get("status") == "pending_approval")
    approved = http.post(base + "/approve", headers=reviewer, json={})
    required("reviewer_approves_run", approved.is_success)
    required("separate_write_gate", bool(wait_for("awaiting_approval")) and not state.snapshot()["writes"])
    stage("exact_write_approval")
    detail = http.get(base, headers=reviewer)
    req = {w.get("fingerprint"): w for ws in find(detail.json(), "proposed_writes")
           if isinstance(ws, list) for w in ws if isinstance(w, dict) and w.get("fingerprint")}
    required("one_fingerprinted_write", detail.is_success and len(req) == 1)
    fp, shown = next(iter(req.items()))
    args = shown.get("arguments") or {}
    props = args.get("properties") or {}
    required("approved_fixture_update_only", shown.get("invoke_action") in
             {"capability.crm.deal.update", "capability.crm.deal.update_stage", "hubspot.deals.update", "hubspot.deals.update_stage"}
             and bool(args.get("deal_id")) and bool(props))
    expected_record = str(args["deal_id"])
    with state.lock:
        original = [r for r in state.data["acme"]["deals"] if r["id"] == expected_record]
        required("approved_update_record_exists_once", len(original) == 1)
        required("approved_update_record_is_open", original[0]["properties"].get("dealstage") not in {"closedwon", "closedlost"})
    batch = http.get(base + "/approval-batch", headers=reviewer)
    items = (batch.json().get("batch") or {}).get("items") if batch.is_success else None
    if items:
        decision = http.post(base + "/approval-batch/decide", headers=reviewer,
                             json={"decisions": [{"itemKey": item["itemKey"], "decision": "approved"} for item in items], "resume": True})
    else:
        decision = http.post(base + "/resume", headers=reviewer, json={"decision": "approved"})
    diagnostics["http"]["reviewer_approves_exact_write"] = decision.status_code
    required("reviewer_approves_exact_write", decision.is_success)
    final = wait_for("completed")
    required("run_completed", bool(final) and final.get("environment_id") == workspace)
    stage("receipt_and_exact_source")
    captured = state.snapshot()
    writes = captured["writes"]
    required("exactly_one_provider_update", len(writes) == 1 and writes[0].get("tenant") == "acme"
             and writes[0].get("method") == "PATCH" and writes[0].get("object_type") == "deals"
             and len(writes[0].get("record_ids") or []) == 1
             and (writes[0].get("request_body") or {}).get("properties") == props)
    record = str(writes[0]["record_ids"][0])
    required("updated_approved_record", record == expected_record)
    receipts = client.table("write_invoke_idempotency").select("id,status,connector_id,verified_record_id,original_args,dispatch_committed_at,dispatch_claim_generation,claim_generation").eq(
        "org_id", org).eq("authority_run_id", rid).execute().data or []
    actioned = [r for r in rows() if r["metadata"].get("verification_state") == "ACTIONED"]
    required("one_receipt_and_action", len(receipts) == len(actioned) == 1)
    action = actioned[0]
    receipt = receipts[0]
    source = action["metadata"].get("governed_receipt") or {}
    # This scenario updates an existing record. verified_record_id is reserved
    # for creates; the immutable dispatch arguments bind update provenance.
    from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG, sealed_record_id
    sealed = receipt.get("original_args") or {}
    receipt_source = sealed.get(RECEIPT_SOURCE_ARG)
    required("receipt_bound_to_approved_update", receipt["status"] == "completed"
             and receipt["verified_record_id"] is None and bool(receipt["dispatch_committed_at"])
             and receipt["dispatch_claim_generation"] == receipt["claim_generation"]
             and sealed_record_id(writes[0].get("action") or "hubspot.deals.update", sealed) == record
             and sealed.get("properties") == props and bool(args.get("connector_id"))
             and args["connector_id"] == sealed.get("connector_id") == receipt["connector_id"])
    required("receipt_bound_to_exact_action_source", isinstance(receipt_source, dict)
             and receipt_source == source.get("source") and source.get("receiptId") == receipt["id"]
             and receipt_source.get("record_id") == record
             and receipt_source.get("connector_id") == receipt["connector_id"])
    # The declared external CRM event takes place in the existing confirmed
    # future target window. Do not mutate any product ledger or objective.
    anchor = datetime.fromisoformat(action["created_at"].replace("Z", "+00:00"))
    target = contract["target"]
    start = datetime.fromisoformat(target["window"]["start"]).replace(tzinfo=timezone.utc)
    clock = start + timedelta(hours=12)
    required("future_event_in_target_window", clock.date() > anchor.date() and clock.date().isoformat() <= target["window"]["end"])
    settings = get_settings()
    def revenue():
        return [r for r in rows() if r["metadata"].get("metric_key") == "won_revenue"
                and r["metadata"].get("verification_state") == "VERIFIED SUCCESS"
                and counts_in_total(r["metadata"])]
    def losses():
        return [r for r in rows() if r["metadata"].get("metric_key") == "won_revenue"
                and r["metadata"].get("verification_state") == "VERIFIED FAILURE"
                and r["metadata"].get("counted_in_total") is False]
    stage("before_external_business_event")
    measurement.measure_pending_play_results(client, org_id=org, settings=settings, now=anchor+timedelta(hours=25))
    required("no_revenue_or_loss_from_update_alone", not revenue() and not losses())
    stage("synthetic_external_lost_event")
    with state.lock:
        matches = [r for r in state.data["acme"]["deals"] if r["id"] == record]
        assert len(matches) == 1 and matches[0]["properties"].get("dealstage") != "closedwon"
        matches[0]["properties"].update(dealstage="closedlost", amount="125.00", deal_currency_code="USD",
                                        closedate=clock.isoformat(), hs_lastmodifieddate=clock.isoformat())
    cursor = len(state.snapshot()["requests"])
    measurement.measure_pending_play_results(client, org_id=org, settings=settings, now=clock+timedelta(hours=1))
    measured = losses()
    stage("independent_verified_loss")
    required("one_verified_noncredited_loss", len(measured) == 1 and not revenue()
             and measured[0]["metadata"].get("currency") == "USD"
             and measured[0]["metadata"].get("business_effective_date") == clock.date().isoformat())
    meta = measured[0]["metadata"]
    required("same_receipt_and_source", meta.get("governed_receipt") == source
             and meta.get("measurement_source") == source.get("source")
             and meta.get("verified_from_actioned_outcome_id") == action["id"])
    required("actual_independent_record_read", any(r.get("tenant") == "acme" and r.get("method") == "GET"
        and r.get("object_type") == "deals" and r.get("status") == 200 and r.get("record_ids") == [record]
        for r in state.snapshot()["requests"][cursor:]))
    stage("signed_in_shortfall_and_scheduler")
    due = clock+timedelta(hours=1)
    with patch.object(composer, "_now", return_value=due):
        progress = http.get(f"/api/goals/objectives/{oid}/progress", headers=requester).json()
        dated = progress.get("datedOutcome") or {}
        required("signed_in_verified_shortfall", progress.get("currentStatus") == "verified"
                 and progress.get("current") == 0 and dated.get("status") == "behind"
                 and dated.get("failedPlayKeys") == [selected] and dated.get("environmentId") == workspace
                 and progress.get("revisionId") == rev)
        original = composer.load_objective(client, org, oid)
        required("scheduler_input_revision_exact", original["plan"]["id"] == rev)
        tick = composer.replan_due_objectives(client, org_id=org, now=due, settings=settings)
        successor = composer.load_objective(client, org, oid)
        plan = successor["plan"]
        after = [s["playKey"] for s in plan["proposed_steps"]]
        review = plan["estimated_impact"].get("strategyComparison", {}).get("shortfallAdaptation") or {}
        required("scheduler_saved_changed_strategy", tick["replanned"] == 1 and plan["id"] != rev
                 and after != keys and set(after) == set(keys) and after.index(selected) > after.index(eligible[1])
                 and review.get("deferredPlayKeys") == [selected]
                 and review.get("evidenceFingerprint") == dated.get("evidenceFingerprint")
                 and review.get("executionAuthorized") is False)
        required("same_contract_and_workspace_after_review", successor["success_metrics"]["contract"] == contract
                 and plan["estimated_impact"].get("environmentId") == workspace)
        # Keep this a shadow observation, not a promotion or a fifth-sample
        # ranking waiver. Match the precise verified outcome and workspace.
        learned = (client.table("strategy_performance_records").select("id,metadata")
            .eq("org_id", org).eq("metadata->>measurement_environment_id", workspace)
            .eq("metadata->>learning_source", "source_of_record_verified_play_result")
            .eq("metadata->>verified_result_id", str(measured[0]["id"])).limit(2).execute().data or [])
        lm = (learned[0].get("metadata") or {}) if len(learned) == 1 else {}
        shadow = lm.get("learning_candidate") or {}
        required("one_scoped_shadow_candidate", len(learned) == 1 and lm.get("objective_id") == oid
                 and lm.get("measurement_environment_id") == workspace and bool(shadow.get("id"))
                 and shadow.get("state") == "shadow" and shadow.get("policy") == "verified-play-ranking/v1")
        def candidate_ids(saved):
            return {i for row in saved["proposed_steps"] for i in
                    (row.get("strategyEvidence") or {}).get("learningCandidateIds", [])}
        required("successor_references_new_shadow_candidate",
                 shadow["id"] not in candidate_ids(original["plan"]) and shadow["id"] in candidate_ids(plan))
        measurement.measure_pending_play_results(client, org_id=org, settings=settings, now=due+timedelta(hours=1))
        second = composer.replan_due_objectives(client, org_id=org, now=due, settings=settings)
        required("replay_no_duplicate_loss_or_revision", losses() == measured and not revenue()
                 and second["replanned"] == 0 and composer.load_objective(client, org, oid)["plan"]["id"] == plan["id"])
    # Close the same explicitly confirmed dated target using the real
    # scheduler entry point and a declared fixture-only clock. A measured
    # contribution shortfall is not proof the entire business missed target.
    stage("terminal_verdict_and_replay")
    closed = datetime.fromisoformat(target["window"]["end"]).replace(tzinfo=timezone.utc) + timedelta(days=1, hours=1)
    with patch.object(composer, "_now", return_value=closed):
        terminal_progress = http.get(f"/api/goals/objectives/{oid}/progress", headers=requester).json()
        terminal_outcome = terminal_progress.get("datedOutcome") or {}
        terminal_tick = composer.replan_due_objectives(client, org_id=org, now=closed, settings=settings)
        terminal = composer.load_objective(client, org, oid)
        terminal_plan = terminal["plan"]
        impact = terminal_plan["estimated_impact"]
        verdict = impact.get("datedVerdict") or {}
        required("terminal_verdict_preserved_target", terminal_tick["replanned"] == 1
                 and terminal_plan["id"] != plan["id"]
                 and terminal["success_metrics"]["contract"] == contract and impact.get("environmentId") == workspace
                 and terminal_outcome.get("status") == "missed"
                 and verdict.get("verdict") == "inconclusive" and verdict.get("contributionStatus") == "missed"
                 and verdict.get("target") == target["value"] and verdict.get("window") == target["window"]
                 and verdict.get("currency") == target["currency"]
                 and verdict.get("evidenceFingerprint") == terminal_outcome.get("evidenceFingerprint")
                 and bool(verdict.get("evidenceFingerprint")))
        replay = composer.replan_due_objectives(client, org_id=org, now=closed, settings=settings)
        required("terminal_verdict_replay_no_extra_revision", replay["replanned"] == 0
                 and composer.load_objective(client, org, oid)["plan"]["id"] == terminal_plan["id"]
                 and losses() == measured and not revenue())
    required("no_extra_provider_write", state.snapshot()["writes"] == writes)
