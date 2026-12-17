"""Read-only evidence for the positive signed-in recovery journey; no outcome mutation."""
from __future__ import annotations
import math
import hashlib
import json

SOURCE = "source_of_record_verified_play_result"

def observe_recovery(client, *, org, environment, run, record, preview, outcome, restart, duplicates,
                     arm, stages, separate, same_run, safety):
    run_rows = (client.table("workflow_runs").select("id,org_id,environment_id,status,parameters,error_message")
        .eq("org_id",org).eq("id",run).eq("environment_id",environment).limit(2).execute().data or [])
    receipts = (client.table("write_invoke_idempotency").select("id,status,verified_record_id,result,dispatch_committed_at")
        .eq("org_id",org).eq("authority_run_id",run).limit(2).execute().data or [])
    step_rows = (client.table("workflow_steps").select("step_id,status,step_index").eq("org_id",org)
        .eq("run_id",run).limit(501).execute().data or [])
    node = preview[0].get("node_id") if len(preview)==1 else None
    write = [s for s in step_rows if node and s.get("step_id")==node]
    after = [s for s in step_rows if len(write)==1 and type(s.get("step_index")) is int
             and type(write[0].get("step_index")) is int and s["step_index"]>write[0]["step_index"]]
    # Runtime persists step_index. order_index is a legacy default-zero field.
    # The qualified meeting-to-opportunity graph has a receipt-bound readback
    # after the create; an unrelated later row cannot satisfy this invariant.
    confirm = [s for s in after if s.get("step_id") == "confirm-created-opportunity"]
    valid_order = bool(step_rows) and all(type(s.get("step_index")) is int and s["step_index"] >= 0
                                         for s in step_rows)
    receipt = receipts[0] if len(receipts)==1 else {}
    result = receipt.get("result") or {}
    params = (run_rows[0].get("parameters") or {}) if len(run_rows)==1 else {}
    checks = {
        "same_workspace_run": len(run_rows)==1 and same_run,
        "one_original_complete_receipt": len(receipts)==1 and receipt.get("status")=="completed"
            and receipt.get("verified_record_id")==str(record) and bool(receipt.get("dispatch_committed_at")),
        "write_step_once": len(write)==1 and write[0].get("status")=="completed",
        "post_write_steps_completed": valid_order and len(confirm)==1 and all(s.get("status")=="completed" for s in after),
        "no_step_reexecution": bool(step_rows) and len(step_rows)<501
            and len({s.get("step_id") for s in step_rows})==len(step_rows),
        "engine_finalized": outcome.get("engine_finalized") is True and params.get("outcome_finalized") is True
            and len(run_rows)==1 and run_rows[0].get("status")=="completed" and not run_rows[0].get("error_message"),
        "separate_approver": separate is True,
        "initial_sequence": all(stages.get(s,{}).get("status")=="done" for s in (
            "G3-1_submit_objective","G3-2_plan_request_approval","G3-3a_approver_approves_run",
            "G3-3b_approved_run_researches_before_acting")),
        "submitter_refused": all((safety.get("unapproved_execution") or {}).get(k) is True for k in ("attempted","refused","recorded")),
        "no_duplicate_audit": duplicates.get("duplicate_audit_rows")==0,
        "no_duplicate_usage_credit": duplicates.get("duplicate_credit_rows")==0,
    }
    if arm=="crash":
        checks.update(
            one_forced_kill=restart.get("killed_mid_write") is True and restart.get("provider_writes_at_kill")==1,
            sweep_succeeded=(restart.get("sweep") or {}).get("returncode")==0,
            sweep_read_same_record=any(r.get("kind")=="read" and r.get("obj")=="deals"
              and str(record) in (r.get("ids") or []) and r.get("status")==200
              for r in restart.get("provider_requests_during_sweep") or []),
            original_receipt_reconciled=result.get("settlement")=="reconciliation")
    else:
        checks["no_forced_kill"]=not restart
    # Keep the immutable duplicate oracle unchanged. Supply bounded machine
    # identities for diagnosis, never raw arbitrary step names or tool inputs.
    known_nodes = {"create-opportunity", "confirm-created-opportunity"}
    known_actions = {"hubspot.deals.get", "hubspot.contacts.get", "hubspot.meetings.get",
                     "hubspot.pipelines.list", "hubspot.deals.create"}
    known_events = {"tool.invoke.completed", "workflow.execute.step_completed", "workflow.execute.completed"}
    groups = []
    for key, count in (duplicates.get("audit_completion_counts") or {}).items():
        if type(count) is not int or count <= 1 or not isinstance(key, str):
            continue
        event, _, node_action = key.partition("|")
        node, _, action = node_action.partition("|")
        groups.append({"event": event if event in known_events else "other",
                       "node": node if node in known_nodes else "other",
                       "action": action if action in known_actions else "other",
                       "count": count, "group_digest": hashlib.sha256(key.encode()).hexdigest()})
    return {"checks":checks,"passed":all(checks.values()), "duplicate_groups": groups[:20],
            "terminal_status":outcome.get("status") if outcome.get("status") in ("completed","failed","partial_success") else None,
            "terminal_reason_digest":hashlib.sha256(json.dumps(outcome.get("reasons") or [],sort_keys=True).encode()).hexdigest()}

def plan_state(client, org, objective):
    from app.services.objective_capability_composer import load_objective
    goal=load_objective(client,org,objective) or {}
    plan=goal.get("plan") or {}
    impact=plan.get("estimated_impact") or {}
    contract=(goal.get("success_metrics") or {}).get("contract") or {}
    steps=plan.get("proposed_steps") or []
    return {"id":plan.get("id"),"org":goal.get("org_id"),"environment":impact.get("environmentId"),
        "contract":contract,"goal_status":goal.get("status"),"reason":impact.get("reason"),"signal":impact.get("shortfallSignal"),
        "strategy":impact.get("strategySelection") or {},
        "verdict":impact.get("datedVerdict") or {},
        "approach":[(s.get("playKey"),s.get("status"),s.get("executionState"),s.get("capabilityActions")) for s in steps],
        "candidates":sorted({c for s in steps for c in (s.get("strategyEvidence") or {}).get("learningCandidateIds",[]) if isinstance(c,str)})}

def observe_adaptation(client, *, org, objective, run, before, successor, repeated, terminal, terminal_replay, verified, measurement):
    ids={str(r["id"]) for r in verified}
    rows=(client.table("strategy_performance_records").select("id,org_id,metadata")
        .eq("org_id",org).eq("metadata->>measurement_environment_id",before["environment"] or "")
        .eq("metadata->>learning_source",SOURCE).limit(501).execute().data or [])
    matching=[r for r in rows if str((r.get("metadata") or {}).get("verified_result_id")) in ids]
    meta=(matching[0].get("metadata") or {}) if len(matching)==1 else {}
    candidate=meta.get("learning_candidate") or {}
    contract=before["contract"]
    scope=bool(before["environment"] and before["org"]==successor["org"]==org
      and before["environment"]==successor["environment"]==contract.get("environmentId")
      and contract==successor["contract"])
    revised=bool(before["id"] and successor["id"] and before["id"]!=successor["id"])
    verdict=terminal["verdict"]
    checks={
        "same_scope":scope,
        "persisted_below_target_replan":scope and revised and successor["reason"]=="below_target" and bool(successor["signal"]),
        "approach_changed":scope and revised and before["approach"]!=successor["approach"],
        "replay_preserved_revision":bool(successor["id"] and successor==repeated),
        "terminal_verdict_against_target":bool(scope and terminal["id"]!=successor["id"]
           and terminal["contract"]==contract and terminal["environment"]==before["environment"]
           and terminal==terminal_replay and verdict.get("verdict")=="inconclusive"
           and verdict.get("contributionStatus")=="missed" and verdict.get("evidenceFingerprint") and verdict.get("target")== (contract.get("target") or {}).get("value")
           and verdict.get("window")== (contract.get("target") or {}).get("window")
           and verdict.get("currency")== (contract.get("target") or {}).get("currency")),
        "one_scoped_shadow_candidate":bool(len(matching)==1 and len(ids)==1 and meta.get("objective_id")==objective
           and meta.get("measurement_environment_id")==before["environment"] and candidate.get("id")
           and candidate.get("policy")=="verified-play-ranking/v1" and candidate.get("state")=="shadow"),
        "later_saved_plan_references_candidate":bool(scope and revised and candidate.get("id")
           and candidate["id"] not in before["candidates"] and candidate["id"] in successor["candidates"]),
    }
    target = contract.get("target") or {}
    value = target.get("value")
    target_present = type(value) in (int, float) and math.isfinite(value) and value > 0
    # Export only reason classes and flags, not amounts, timestamps, identifiers,
    # or record payloads. Keep every existing acceptance assertion intact.
    diagnostics = {
        "numeric_target_present": target_present,
        "definition_confirmed": contract.get("definitionConfirmed") is True,
        "target_confirmation_required": contract.get("targetConfirmationRequired") is True,
        "target_confirmation_present": bool(contract.get("targetConfirmation")),
        "dated_window_present": bool(target.get("window")),
        "goal_active_before": before.get("goal_status") == "active",
        "goal_active_after": successor.get("goal_status") == "active",
        "revision_changed": revised,
        "successor_reason": successor.get("reason") if successor.get("reason") in {
            "initial", "below_target", "provider_unavailable", "scheduled", "verified_strategy_change",
            "dated_outcome_verdict", "confirmed_research_target", "continuation"
        } else None,
    }
    # Observation only: a fresh account need not have five qualified votes, and
    # an unconfirmed target can never justify a terminal verdict. Neither is waived.
    return {"checks":checks,"passed":all(checks.values()),"verified_rows":len(ids),
            "scope_bound":scope,"revision_changed":revised,"diagnostics":diagnostics}


def target_gate_selector(detail, expected_value):
    """Extract the one exact displayed proposal; never infer from fixture data."""
    from decimal import Decimal
    import re
    found = {}
    def visit(value):
        if isinstance(value, dict):
            packet = value.get("objective_target_confirmation")
            if isinstance(packet, dict) and packet.get("status") == "proposal":
                found[json.dumps(packet, sort_keys=True)] = packet
            for item in value.values():
                visit(item)
        elif isinstance(value,list):
            for item in value:
                visit(item)
    visit(detail)
    if len(found) != 1:
        raise RuntimeError("One displayed canonical target proposal required")
    packet = next(iter(found.values()))
    target = packet.get("target") or {}
    if (packet.get("currency") != "USD" or Decimal(str(target.get("value"))) != Decimal(expected_value)
            or not target.get("start") or not target.get("endExclusive")
            or not packet.get("gateId") or not re.fullmatch(r"[a-f0-9]{64}",str(packet.get("evidenceFingerprint")))):
        raise RuntimeError("Displayed target differs from declared fixture census")
    return {"gateId":packet["gateId"],"evidenceFingerprint":packet["evidenceFingerprint"]}


def verify_unstarted_alternatives(client, *, org, objective, run, original, confirmation):
    """Check durable terminal, no-decision, no-effect proof for every sibling in this fixture."""
    key = "objective_unstarted_supersession"
    siblings = (client.table("workflow_runs").select("id,status,approval_status,parameters")
        .eq("org_id", org).eq("environment_id", original["environment"])
        .eq("parameters->play->>objective_id", objective).limit(101).execute().data or [])
    other = [row for row in siblings if row.get("id") != run]
    if not 0 < len(other) < 100 or len(siblings) != len(other)+1:
        return False
    for row in other:
        rid = row["id"]
        params = row.get("parameters") or {}
        marker = params.get(key) or {}
        play = params.get("play") or {}
        if (row.get("status") != "cancelled" or row.get("approval_status") != "pending_approval"
                or params.get("terminal_outcome_version") != 2 or marker.get("version") != 1
                or marker.get("originRunId") != run or marker.get("objectiveId") != objective
                or marker.get("environmentId") != original["environment"]
                or marker.get("parentRevisionId") != original["id"] or marker.get("runId") != rid
                or marker.get("originVerifiedResultId") != confirmation.get("originVerifiedResultId")
                or marker.get("playRunId") != play.get("run_id") or marker.get("executionAuthorized") is not False
                or marker.get("providerEffect") is not False):
            return False
        approvals = (client.table("run_approvals").select("run_id").eq("org_id",org).eq("run_id",rid).limit(1).execute().data or [])
        receipts = (client.table("write_invoke_idempotency").select("authority_run_id")
                    .eq("org_id",org).eq("authority_run_id",rid).limit(1).execute().data or [])
        steps = (client.table("workflow_steps").select("status,started_at,completed_at")
                 .eq("org_id",org).eq("run_id",rid).limit(501).execute().data or [])
        audit = (client.table("audit_events").select("metadata").eq("org_id",org)
                 .eq("resource_type","workflow_run").eq("resource_id",rid)
                 .eq("action","objective.unstarted_alternative_superseded").limit(2).execute().data or [])
        if (approvals or receipts or not 0 < len(steps)<501
                or any(s.get("status")!="pending" or s.get("started_at") or s.get("completed_at") for s in steps)
                or len(audit)!=1 or audit[0].get("metadata")!=marker):
            return False
    return True


def exercise_adaptation(client, *, org, objective, run, record, original, confirmed, confirmed_replay,
                        early_plan, verified, rows, fixture_state, tick, anchor, ticks):
    """Continue the original signed-in action through a declared later source loss
    and terminal decision; no product state edits or synthetic outcome rows.
    """
    import asyncio
    from datetime import datetime, timedelta, timezone

    contract = confirmed["contract"]
    target = contract.get("target") or {}
    receipt = contract.get("targetConfirmation") or {}
    verified_ids = {r["id"] for r in verified}
    old_target = original["contract"].get("target") or {}
    settlement = bool(early_plan == original and confirmed["id"] != original["id"]
        and old_target.get("value") is None and target.get("value") and target.get("currency") == "USD"
        and receipt.get("parentRevisionId") == original["id"] and receipt.get("revisionId") == confirmed["id"]
        and receipt.get("runId") == run and receipt.get("originVerifiedResultId") in verified_ids
        and receipt.get("executionAuthorized") is False and confirmed["reason"] == "confirmed_in_run_research_target"
        and confirmed_replay == confirmed)
    if not settlement:
        diagnostic = observe_adaptation(client, org=org, objective=objective, run=run,
            before=confirmed, successor=confirmed, repeated=confirmed, terminal=confirmed,
            terminal_replay=confirmed, verified=[], measurement={})
        diagnostic["checks"]["target_confirmation_settled_once"] = False
        diagnostic["checks"]["source_loss_and_no_extra_writes"] = False
        diagnostic["checks"]["unstarted_alternatives_retired_without_effect"] = False
        diagnostic["passed"] = False
        return diagnostic
    alternatives = verify_unstarted_alternatives(client, org=org, objective=objective, run=run,
        original=original, confirmation=receipt)
    start = datetime.fromisoformat(target["window"]["start"]).replace(tzinfo=timezone.utc)
    clock = start + timedelta(hours=12)
    final_clock = datetime.fromisoformat(target["window"]["end"]).replace(tzinfo=timezone.utc) + timedelta(days=1,hours=1)
    if clock.date() <= anchor.date():
        raise RuntimeError("Declared future target window is not after the original action")
    snapshot = fixture_state.snapshot()
    with fixture_state.lock:
        matching = [r for r in fixture_state.data["acme"]["deals"] if r["id"] == str(record)]
        if len(matching) != 1 or matching[0]["properties"].get("dealstage") == "closedwon":
            raise RuntimeError("Original created CRM record cannot undergo declared external loss")
        matching[0]["properties"].update(dealstage="closedlost",amount="125.00",deal_currency_code="USD",
                                          closedate=clock.isoformat(),hs_lastmodifieddate=clock.isoformat())
    due = clock + timedelta(hours=1)
    count = len(ticks)
    asyncio.run(tick(due))
    successor = plan_state(client,org,objective)
    losses = [r for r in rows() if (r.get("metadata") or {}).get("metric_key") == "won_revenue"
        and (r.get("metadata") or {}).get("verification_state") == "VERIFIED FAILURE"
        and (r.get("metadata") or {}).get("counted_in_total") is False]
    asyncio.run(tick(due))
    repeated = plan_state(client,org,objective)
    asyncio.run(tick(final_clock))
    terminal = plan_state(client,org,objective)
    asyncio.run(tick(final_clock))
    terminal_replay = plan_state(client,org,objective)
    final_rows = rows()
    final = fixture_state.snapshot()
    source_confirmed = bool(len(losses)==1 and (losses[0]["metadata"] or {}).get("business_effective_date")==clock.date().isoformat()
        and (losses[0]["metadata"] or {}).get("currency")=="USD"
        and len(verified)==1 and bool((verified[0].get("metadata") or {}).get("governed_receipt"))
        and (losses[0]["metadata"] or {}).get("governed_receipt")==(verified[0]["metadata"] or {}).get("governed_receipt")
        and (losses[0]["metadata"] or {}).get("verified_from_actioned_outcome_id")==(verified[0]["metadata"] or {}).get("verified_from_actioned_outcome_id")
        and any(r.get("tenant")=="acme" and r.get("method")=="GET" and r.get("object_type")=="deals"
            and r.get("status")==200 and r.get("record_ids")==[str(record)] for r in final["requests"][len(snapshot["requests"]):])
        and [r for r in final_rows if (r.get("metadata") or {}).get("metric_key")=="won_revenue"
            and (r.get("metadata") or {}).get("verification_state")=="VERIFIED FAILURE"]==losses
        and not any((r.get("metadata") or {}).get("metric_key")=="won_revenue"
            and (r.get("metadata") or {}).get("verification_state")=="VERIFIED SUCCESS" for r in final_rows)
        and final["writes"]==snapshot["writes"] and len(ticks)==count+4 and all(ticks[count:]))
    observed = observe_adaptation(client,org=org,objective=objective,run=run,before=confirmed,successor=successor,
        repeated=repeated,terminal=terminal,terminal_replay=terminal_replay,verified=losses,measurement={})
    observed["checks"].update(target_confirmation_settled_once=settlement,source_loss_and_no_extra_writes=source_confirmed,
        unstarted_alternatives_retired_without_effect=alternatives)
    observed["passed"] = all(observed["checks"].values())
    return observed
