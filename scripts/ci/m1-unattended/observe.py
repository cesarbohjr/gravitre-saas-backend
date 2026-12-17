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
    return {"checks":checks,"passed":all(checks.values()),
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

def observe_adaptation(client, *, org, objective, run, before, successor, repeated, verified, measurement):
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
    verdict=successor["verdict"]
    checks={
        "same_scope":scope,
        "persisted_below_target_replan":scope and revised and successor["reason"]=="below_target" and bool(successor["signal"]),
        "approach_changed":scope and revised and before["approach"]!=successor["approach"],
        "replay_preserved_revision":bool(successor["id"] and successor==repeated),
        "terminal_verdict_against_target":bool(scope and verdict.get("verdict") in ("succeeded","failed","inconclusive")
           and verdict.get("evidenceFingerprint") and verdict.get("target")== (contract.get("target") or {}).get("value")
           and verdict.get("window")== (contract.get("target") or {}).get("window")),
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
