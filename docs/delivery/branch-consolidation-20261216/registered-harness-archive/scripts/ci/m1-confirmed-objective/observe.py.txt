"""Read-only evidence for the positive signed-in recovery journey; no outcome mutation."""
from __future__ import annotations
from datetime import datetime
import hashlib
import json

SOURCE = "source_of_record_verified_play_result"

def observe_recovery(client, *, org, environment, run, record, preview, outcome, restart, duplicates,
                     arm, stages, separate, same_run, safety):
    run_rows = (client.table("workflow_runs").select("id,org_id,environment_id,status,parameters,error_message")
        .eq("org_id",org).eq("id",run).eq("environment_id",environment).limit(2).execute().data or [])
    receipts = (client.table("write_invoke_idempotency").select("id,status,verified_record_id,result,dispatch_committed_at")
        .eq("org_id",org).eq("authority_run_id",run).limit(2).execute().data or [])
    step_rows = (client.table("workflow_steps").select("step_id,status,step_index,output_snapshot").eq("org_id",org)
        .eq("run_id",run).limit(501).execute().data or [])
    node = preview[0].get("node_id") if len(preview)==1 else None
    write = [s for s in step_rows if node and s.get("step_id")==node]
    after = [s for s in step_rows if len(write)==1 and type(s.get("step_index")) is int
             and type(write[0].get("step_index")) is int and s["step_index"]>write[0]["step_index"]]
    receipt = receipts[0] if len(receipts)==1 else {}
    indices = [s.get("step_index") for s in step_rows]
    canonical = bool(indices) and all(type(i) is int and i>=0 for i in indices) and len(indices)==len(set(indices))
    readbacks = [s for s in after if s.get("step_id")=="confirm-created-opportunity"]
    rb = (readbacks[0].get("output_snapshot") or {}) if len(readbacks)==1 else {}
    readback_ok = bool(len(readbacks)==1 and readbacks[0].get("status")=="completed"
        and rb.get("receipt_readback") is True and rb.get("receipt_id")==str(receipt.get("id"))
        and rb.get("entity_id")==str(record) and rb.get("success") is True
        and rb.get("outcome_effect")=="read_only")
    result = receipt.get("result") or {}
    params = (run_rows[0].get("parameters") or {}) if len(run_rows)==1 else {}
    checks = {
        "same_workspace_run": len(run_rows)==1 and same_run,
        "one_original_complete_receipt": len(receipts)==1 and receipt.get("status")=="completed"
            and receipt.get("verified_record_id")==str(record) and bool(receipt.get("dispatch_committed_at")),
        "write_step_once": len(write)==1 and write[0].get("status")=="completed",
        "post_write_steps_completed": canonical and bool(after) and all(s.get("status")=="completed" for s in after),
        "receipt_readback_matches": readback_ok,
        "no_step_reexecution": canonical and len(step_rows)<501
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
            "diagnostics":{"canonical_step_indices":canonical,"step_rows":len(step_rows),"post_write_rows":len(after),"receipt_readback_rows":len(readbacks)},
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
        "contract":contract,"reason":impact.get("reason"),"signal":impact.get("shortfallSignal"),
        "strategy":impact.get("strategySelection") or {},
        "verdict":impact.get("datedVerdict") or {},
        "approach":[(s.get("playKey"),s.get("status"),s.get("executionState"),s.get("capabilityActions")) for s in steps],
        "candidates":sorted({c for s in steps for c in (s.get("strategyEvidence") or {}).get("learningCandidateIds",[]) if isinstance(c,str)})}

def observe_adaptation(client, *, org, objective, run, before, successor, repeated, verified, measurement, terminal, terminal_replay):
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
    verdict=terminal.get("verdict") or {}
    terminal_scope=bool(terminal and terminal.get("org")==org and terminal.get("environment")==before["environment"] and terminal.get("contract")==contract and terminal.get("id")!=successor.get("id"))
    checks={
        "same_scope":scope,
        "persisted_below_target_replan":scope and revised and successor["reason"]=="below_target" and bool(successor["signal"]),
        "approach_changed":scope and revised and before["approach"]!=successor["approach"],
        "replay_preserved_revision":bool(successor["id"] and successor==repeated),
        "terminal_verdict_against_target":bool(scope and terminal_scope and terminal==terminal_replay and verdict.get("verdict") in ("succeeded","failed","inconclusive")
           and verdict.get("evidenceFingerprint") and verdict.get("target")== (contract.get("target") or {}).get("value")
           and verdict.get("window")== (contract.get("target") or {}).get("window")),
        "one_scoped_shadow_candidate":bool(len(matching)==1 and len(ids)==1 and meta.get("objective_id")==objective
           and meta.get("measurement_environment_id")==before["environment"] and candidate.get("id")
           and candidate.get("policy")=="verified-play-ranking/v1" and candidate.get("state")=="shadow"),
        "later_saved_plan_references_candidate":bool(scope and revised and candidate.get("id")
           and candidate["id"] not in before["candidates"] and candidate["id"] in successor["candidates"]),
    }
    # Observation only: a fresh account need not have five qualified votes, and
    # an unconfirmed target can never justify a terminal verdict. Neither is waived.
    return {"checks":checks,"passed":all(checks.values()),"verified_rows":len(ids),
            "scope_bound":scope,"revision_changed":revised,
            "source_business_date_present": bool(verified and all((r.get("metadata") or {}).get("business_effective_date") for r in verified)),
            "terminal_revision_saved": bool(terminal_scope),
            "terminal_replay_identical": bool(terminal and terminal == terminal_replay),
            "target_established": type((contract.get("target") or {}).get("value")) in (int,float),
            "definition_confirmed": contract.get("definitionConfirmed") is True,
            "dated_window_present": bool((contract.get("target") or {}).get("window"))}
