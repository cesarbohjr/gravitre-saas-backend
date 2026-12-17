"""A declared synthetic post-action won event, never a customer or causal-lift claim."""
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

    stage("select_actual_meeting_play")
    matching = [r for r in pending if (r.get("parameters") or {}).get("play", {}).get("key") == "meeting-to-opportunity"]
    required("one_bound_meeting_workflow", len(matching) == 1)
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
    required("approved_fixture_create_only", shown.get("invoke_action") in
             {"capability.crm.deal.create", "hubspot.deals.create"}
             and str(args.get("contact_id")) == CONTACT_ID and props.get("dealname") == MEETING_TITLE
             and bool(props.get("pipeline") and props.get("dealstage")))
    batch = http.get(base + "/approval-batch", headers=reviewer)
    items = (batch.json().get("batch") or {}).get("items") if batch.is_success else None
    if items:
        decision = http.post(base + "/approval-batch/decide", headers=reviewer,
                             json={"decisions": [{"itemKey": item["itemKey"], "decision": "approved"} for item in items], "resume": True})
    else:
        decision = http.post(base + "/resume", headers=reviewer, json={"decision": "approved"})
    required("reviewer_approves_exact_write", decision.is_success)
    final = wait_for("completed")
    required("run_completed", bool(final) and final.get("environment_id") == workspace)
    stage("receipt_and_exact_source")
    captured = state.snapshot()
    writes = captured["writes"]
    required("exactly_one_provider_create", len(writes) == 1 and writes[0].get("tenant") == "acme"
             and writes[0].get("method") == "POST" and writes[0].get("object_type") == "deals"
             and len(writes[0].get("record_ids") or []) == 1
             and (writes[0].get("request_body") or {}).get("properties") == props)
    record = str(writes[0]["record_ids"][0])
    receipts = client.table("write_invoke_idempotency").select("id,status,connector_id,verified_record_id").eq(
        "org_id", org).eq("authority_run_id", rid).execute().data or []
    actioned = [r for r in rows() if r["metadata"].get("verification_state") == "ACTIONED"]
    required("one_receipt_and_action", len(receipts) == len(actioned) == 1)
    action = actioned[0]
    receipt = receipts[0]
    source = action["metadata"].get("governed_receipt") or {}
    required("receipt_bound_to_created_record", receipt["status"] == "completed" and receipt["verified_record_id"] == record
             and source.get("receiptId") == receipt["id"] and source.get("source", {}).get("record_id") == record
             and source.get("source", {}).get("connector_id") == receipt["connector_id"])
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
    stage("before_external_business_event")
    measurement.measure_pending_play_results(client, org_id=org, settings=settings, now=anchor+timedelta(hours=25))
    required("no_revenue_from_approved_create_alone", not revenue())
    stage("synthetic_external_won_event")
    with state.lock:
        matches = [r for r in state.data["acme"]["deals"] if r["id"] == record]
        assert len(matches) == 1 and matches[0]["properties"].get("dealstage") != "closedwon"
        matches[0]["properties"].update(dealstage="closedwon", amount="125.00", deal_currency_code="USD",
                                        closedate=clock.isoformat(), hs_lastmodifieddate=clock.isoformat())
    cursor = len(state.snapshot()["requests"])
    measurement.measure_pending_play_results(client, org_id=org, settings=settings, now=clock+timedelta(hours=1))
    measured = revenue()
    stage("positive_independent_revenue")
    required("one_positive_verified_won_revenue", len(measured) == 1 and measured[0]["metadata"].get("delta_value") == 125
             and measured[0]["metadata"].get("currency") == "USD"
             and measured[0]["metadata"].get("business_effective_date") == clock.date().isoformat())
    meta = measured[0]["metadata"]
    required("same_receipt_and_source", meta.get("governed_receipt") == source
             and meta.get("measurement_source") == source.get("source")
             and meta.get("verified_from_actioned_outcome_id") == action["id"])
    required("actual_independent_record_read", any(r.get("tenant") == "acme" and r.get("method") == "GET"
        and r.get("object_type") == "deals" and r.get("status") == 200 and r.get("record_ids") == [record]
        for r in state.snapshot()["requests"][cursor:]))
    stage("signed_in_progress_and_replay")
    with patch.object(composer, "_now", return_value=clock+timedelta(hours=1)):
        result = http.get(f"/api/goals/objectives/{oid}/progress", headers=requester)
        progress = result.json()
        dated = progress.get("datedOutcome") or {}
        required("signed_in_scoped_revenue_progress", result.is_success and progress.get("currentStatus") == "verified"
                 and progress.get("current") == 125 and dated.get("measured") == 125
                 and dated.get("currency") == "USD" and dated.get("environmentId") == workspace
                 and dated.get("metricKey") == "won_revenue" and progress.get("revisionId") == rev)
        credit = credit_objective_results(rows(), oid)
        measurement.measure_pending_play_results(client, org_id=org, settings=settings, now=clock+timedelta(hours=2))
        required("replay_no_duplicate_credit", revenue() == measured and credit_objective_results(rows(), oid) == credit)
    required("no_extra_provider_write", state.snapshot()["writes"] == writes)
