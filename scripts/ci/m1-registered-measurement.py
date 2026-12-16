"""Drive an isolated S2 measurement through the product scheduler's tick."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, local
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch


def plant_later_loss(fixture, record_id, target_window):
    """Set only the synthetic CRM's later business result, after the approved write is settled."""
    start = date.fromisoformat(target_window["start"])
    end = date.fromisoformat(target_window["end"])
    if end < start + timedelta(days=5) or target_window.get("timezone") != "UTC":
        raise ValueError("The registered sales result needs the expected dated calendar window")
    lost_on = start + timedelta(days=2)
    with fixture.lock:
        matches = [row for row in fixture.data["acme"]["deals"] if str(row["id"]) == str(record_id)]
        if len(matches) != 1:
            raise ValueError("Synthetic result did not identify the approved deal")
        matches[0]["properties"].update(dealstage="closedlost", closedate=lost_on.isoformat())
    return datetime.combine(start + timedelta(days=5), time(12), timezone.utc)


def closed_loop_checks(original, revised, replayed, final):
    """Require the stored approach and verdict, with an idempotent measurement replay."""
    contract = (original.get("success_metrics") or {}).get("contract") or {}
    scope = contract.get("environmentId")
    first = original.get("plan") or {}
    new, replay, last = (goal.get("plan") or {} for goal in (revised, replayed, final))
    impact = new.get("estimated_impact") or {}
    adaptation = impact.get("measuredVsTarget") or {}
    last_impact = last.get("estimated_impact") or {}
    latest = last_impact.get("measuredVsTarget") or {}

    def ready_order(plan):
        return [step.get("playKey") for step in plan.get("proposed_steps") or []
                if step.get("status") == "ready" and step.get("movesPrimary") is True]

    first_order, new_order = ready_order(first), ready_order(new)
    preserved = all(goal.get("id") == original.get("id")
                    and ((goal.get("success_metrics") or {}).get("contract") or {}).get("environmentId") == scope
                    for goal in (revised, replayed, final))
    return {
        "changed_saved_revenue_plan": (
            bool(scope and first.get("id") and new.get("id") and new["id"] != first["id"])
            and preserved and impact.get("environmentId") == scope
            and impact.get("reason") == "behind_proposed_target" and adaptation.get("metricKey") == "won_revenue"
            and adaptation.get("targetAdvisory") is True and adaptation.get("measured") == 0
            and adaptation.get("adjustment") == "prioritize_verified_alternative"
            and bool(first_order and new_order and first_order[0] != new_order[0])
        ),
        "replay_kept_revenue_revision": bool(new.get("id")) and new.get("id") == replay.get("id"),
        "revenue_verdict_recorded_at_window_end": (
            preserved and last_impact.get("environmentId") == scope
            and last_impact.get("reason") == "proposed_target_missed"
            and latest.get("status") == "missed" and latest.get("verdict") == "inconclusive"
            and latest.get("targetAdvisory") is True and bool(latest.get("evidenceFingerprint"))
        ),
    }


def versioned_learning_checks(client, *, org_id, objective_id, actions, decisions, final_goal):
    """Read the stored workspace candidate and the later saved plan that consumed it."""
    contract = (final_goal.get("success_metrics") or {}).get("contract") or {}
    workspace = contract.get("environmentId")
    receipt = ((actions[0].get("metadata") or {}).get("governed_receipt") or {}) if len(actions) == 1 else {}
    receipt_id = receipt.get("receiptId")
    verified = {row.get("id") for row in decisions if (row.get("metadata") or {}).get("metric_key") == "won_revenue"
                and (row.get("metadata") or {}).get("verification_state") in ("VERIFIED SUCCESS", "VERIFIED FAILURE")}
    if not workspace or not receipt_id or not verified:
        return {"shadow_learning_candidate_admitted": False, "later_saved_plan_reads_shadow_candidate": False}
    rows = (client.table("strategy_performance_records").select("id,metadata").eq("org_id", org_id)
            .eq("segment_key", "objective:won_revenue").eq("metadata->>objective_id", objective_id)
            .eq("metadata->>measurement_environment_id", workspace).eq("metadata->>governed_receipt_id", receipt_id)
            .limit(2).execute().data or [])
    if len(rows) == 1:
        meta = rows[0].get("metadata") or {}
        shadow = meta.get("learning_candidate") or {}
        candidate = shadow.get("id")
        admitted = (bool(candidate) and candidate == rows[0].get("id") and meta.get("verified_result_id") in verified
                    and shadow.get("state") == "shadow" and shadow.get("policy") == "verified-play-ranking/v1")
    else:
        candidate, admitted = None, False
    impact = (final_goal.get("plan") or {}).get("estimated_impact") or {}
    selection = impact.get("strategySelection") or {}
    return {"shadow_learning_candidate_admitted": admitted,
            "later_saved_plan_reads_shadow_candidate": admitted and impact.get("environmentId") == workspace
            and candidate in (selection.get("learningCandidateIds") or [])}


def burst_accounted_for(results, provider_read_count, writes_unchanged):
    """A successful retry is a deferral only when an actual token denial preceded it."""
    admitted = sum(ok and grants == 1 for ok, code, grants, denials in results)
    throttled = sum(not ok and code == "rate_limited" and grants == 0 and denials > 0
                    for ok, code, grants, denials in results)
    deferred = sum(ok and grants == 1 and denials > 0 for ok, code, grants, denials in results)
    return {
        "connector_burst_accounted_for": (admitted > 0 and throttled + deferred > 0
                                          and admitted + throttled == len(results)
                                          and provider_read_count == admitted and writes_unchanged),
        "connector_burst_requests": len(results), "connector_burst_admitted": admitted,
        "connector_burst_throttled": throttled, "connector_burst_deferred": deferred,
        "connector_burst_token_denials": sum(denials for _, _, _, denials in results),
        "connector_burst_provider_reads": provider_read_count,
    }



def burst_provider_observations(requests, record_id):
    """Account for HubSpot's admitted GET and its remote token validation.

    The real connector validates its OAuth token after the DB admission and
    before the record GET. Both must be tenant-scoped, successful and one per
    admitted request. Unrelated reads, extra validations, failed auth, writes
    and cross-tenant calls are not excused.
    """
    reads = auth = unexpected = 0
    for row in requests:
        own = row.get("tenant") == "acme" and not row.get("cross_tenant")
        success = row.get("method") == "GET" and row.get("status") == 200
        if (own and success and row.get("kind") == "read"
                and row.get("object_type") == "deals" and row.get("record_ids") == [str(record_id)]
                and row.get("path") == f"/crm/v3/objects/deals/{record_id}"):
            reads += 1
        elif (own and success and row.get("kind") == "oauth_introspect"
              and row.get("object_type") is None and row.get("record_ids") == []
              and str(row.get("path", "")).startswith("/oauth/v1/access-tokens/")):
            auth += 1
        else:
            unexpected += 1
    return {"connector_burst_provider_reads": reads,
            "connector_burst_oauth_validations": auth,
            "connector_burst_unexpected_provider_requests": unexpected,
            "connector_burst_provider_trace_pass": unexpected == 0 and auth == reads}


def safety_controls(client, settings, http, *, org_id, environment, requester_id, other,
                    objective_id, run_id, record_id, fixture):
    """Exercise the scoped approval and connector controls after the registered action settles."""
    from app.connectors.dispatch import connector_capacity
    from app.connectors import rate_limit
    from app.connectors.rate_limit import RateLimitError
    from app.services.write_authority import WriteAuthorityError
    from app.services.tool_service import invoke_tool
    from app.services.tool_types import ToolContext, ToolError

    if not record_id:
        return {}
    boundary = fixture.snapshot()
    foreign = http.get(f"/api/goals/objectives/{objective_id}/progress", headers=other)
    foreign_run = http.get(f"/api/workflows/runs/{run_id}", headers=other)
    context = ToolContext(settings=settings, client=client, org_id=org_id, actor_id=requester_id,
                          environment_name=environment, autonomous_write_guarded=True, step_type="invoke_tool")
    try:
        response = invoke_tool(context, "hubspot.deals.update",
                               {"deal_id": record_id, "properties": {"dealname": "unapproved fixture change"}})
        refusal = response.error_code if not response.success else None
    except ToolError as exc:
        refusal = exc.code
    after_denial = fixture.snapshot()
    denied_without_effect = (
        refusal in ("PREFLIGHT_REQUIRED", "autonomous_write_approval_required", "APPROVAL_REQUIRED", "APPROVAL_SCOPE_BLOCKED",
                    WriteAuthorityError.code)
        and after_denial["writes"] == boundary["writes"]
    )
    bucket, _ = connector_capacity("hubspot")
    submitted = int(bucket) + 6
    # Exercise a real concurrent burst. Observe the existing DB token admission;
    # do not change capacity, refill, retry policy or the outcome of any call.
    rendezvous = Barrier(submitted, timeout=15)
    state = local()
    consume = rate_limit._consume

    def observe_consume(*args, **kwargs):
        try:
            result = consume(*args, **kwargs)
        except RateLimitError:
            state.denials += 1
            raise
        state.grants += 1
        return result

    def read_once(_):
        state.grants = state.denials = 0
        rendezvous.wait()
        try:
            response = invoke_tool(context, "hubspot.deals.get", {"deal_id": record_id})
            ok, code = response.success, response.error_code
        except RateLimitError:
            ok, code = False, "rate_limited"
        except ToolError as exc:
            ok, code = False, exc.code
        return ok, code, state.grants, state.denials

    with patch.object(rate_limit, "_consume", observe_consume):
        with ThreadPoolExecutor(max_workers=submitted) as pool:
            results = list(pool.map(read_once, range(submitted)))
    after = fixture.snapshot()
    burst_requests = after["requests"][len(after_denial["requests"]):]
    observations = burst_provider_observations(burst_requests, record_id)
    isolated = not any(request.get("tenant") == "other" or request.get("cross_tenant")
                       for request in after["requests"][len(boundary["requests"]):])
    return {
        "second_tenant_refused": isolated and foreign.status_code in (403, 404) and foreign_run.status_code in (403, 404),
        "outside_approval_write_refused": denied_without_effect,
        "outside_approval_refusal_code": refusal,
        "outside_approval_write_count_unchanged": after_denial["writes"] == boundary["writes"],
        **burst_accounted_for(results, observations["connector_burst_provider_reads"],
                              after["writes"] == boundary["writes"] and observations["connector_burst_provider_trace_pass"]),
        **observations,
    }


def measurement_tick(client, settings, *, org_id, clock):
    from app.schedulers import memory_promotion_scheduler as promotion
    from app.services import objective_capability_composer as composer, play_outcome_measurement
    from app.services import outcome_attribution_service as attribution

    summary = {}

    async def memory_evaluation(own_org):
        if own_org != org_id:
            raise RuntimeError("Unexpected organization in the isolated measurement tick")
        return summary

    service = attribution.OutcomeAttributionService(settings)
    # Scope and clock come from the disposable fixture; provider reads,
    # attribution, plan handling, and persistence are the actual services.
    with (
        patch.object(promotion, "get_active_org_ids", return_value=[org_id]),
        patch.object(promotion, "get_memory_promotion_service", return_value=SimpleNamespace(run_evaluation=memory_evaluation)),
        patch.object(attribution, "get_outcome_attribution_service", return_value=service),
        patch.object(service, "_client", return_value=client),
        patch.object(service, "_now", return_value=clock),
        patch.object(play_outcome_measurement, "_now", return_value=clock),
        patch.object(composer, "_now", return_value=clock),
    ):
        asyncio.run(promotion._run_promotion_eval(settings))
    return {"scheduler_tick_completed": "outcome_measurements_completed" in summary,
            "outcome_measurements_completed": summary.get("outcome_measurements_completed")}
