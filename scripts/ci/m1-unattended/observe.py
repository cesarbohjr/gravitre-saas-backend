"""Read-only evidence for the positive signed-in recovery journey; no outcome mutation."""
from __future__ import annotations
import math
import hashlib
import json

SOURCE = "source_of_record_verified_play_result"


def observe_exact_create(client, *, org, run, preview, seals, receipts, fingerprints, capture, submitted_at):
    """Independently compare the approved create with the fixture's complete POST.

    The registered update oracle is unchanged. This observer emits only fixed
    booleans for the separate create arm, including durable gate-to-POST order.
    """
    from datetime import datetime

    def epoch(value):
        if type(value) in (int, float) and math.isfinite(value):
            return value
        if isinstance(value, str):
            try:
                stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
                return stamp.timestamp() if stamp.tzinfo is not None else None
            except (ValueError, OverflowError, OSError):
                pass
        return None

    shown = preview[0] if len(preview) == 1 else {}
    seal = seals[0] if len(seals) == 1 else {}
    receipt = receipts[0] if len(receipts) == 1 else {}
    args = shown.get("arguments") or {}
    props = args.get("properties")
    contact = str(args.get("contact_id") or "").strip()
    expected = {"properties": {str(k): str(v) for k, v in props.items()},
                "associations": [{"to": {"id": contact}, "types": [
                    {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 3}]}]} if (
                    isinstance(props, dict) and props and contact) else None
    gate_node = seal.get("gate_node_id")
    gate_rows = (client.table("workflow_steps").select("step_id,step_type,status,output_snapshot,completed_at")
        .eq("org_id", org).eq("run_id", run).eq("step_id", gate_node).limit(2).execute().data or []) if gate_node else []
    gate = gate_rows[0] if len(gate_rows) == 1 else {}
    decision = gate.get("output_snapshot") or {}
    gate_at = epoch(gate.get("completed_at"))
    dispatch_at = epoch(receipt.get("dispatch_committed_at"))
    since = epoch(submitted_at)

    def since_submission(rows):
        return [r for r in rows if epoch(r.get("at")) is not None and since is not None and epoch(r.get("at")) >= since]

    writes = since_submission(capture.get("writes") or [])
    # Match the original update oracle's capture boundary: a refused/unknown
    # mutating attempt is not a second committed effect, but it still violates
    # the one exact outbound request proof. Legitimate POST searches are reads.
    requests = [r for r in since_submission(capture.get("requests") or [])
                if r.get("kind") == "write" or (
                    r.get("kind") in ("unknown", "rate_limited", "auth")
                    and r.get("method") in ("POST", "PATCH", "PUT", "DELETE"))]
    write = writes[0] if len(writes) == 1 else {}
    request = requests[0] if len(requests) == 1 else {}
    mutation_at, request_at = epoch(write.get("at")), epoch(request.get("at"))
    ids = write.get("record_ids")
    fp = shown.get("fingerprint")
    checks = {
        "one_exact_create_seal": bool(len(preview) == len(seals) == 1 and fp and gate_node
            and shown.get("node_id") and shown.get("invoke_action") in ("capability.crm.deal.create", "hubspot.deals.create")
            and all(seal.get(key) == shown.get(key) for key in ("node_id", "invoke_action", "arguments", "fingerprint"))),
        "durable_approved_gate": bool(len(gate_rows) == 1 and gate.get("step_id") == gate_node
            and gate.get("step_type") == "approval" and gate.get("status") == "completed"
            and decision.get("approved") is True and decision.get("decision") == "approved"),
        "receipt_fingerprint_matches_seal": bool(len(receipts) == 1 and receipt.get("status") == "completed"
            and fp and fingerprints == [fp]),
        "one_correlated_provider_post": bool(len(writes) == len(requests) == 1
            and type(write.get("seq")) is int and write["seq"] > 0 and request.get("seq") == write["seq"]
            and isinstance(ids, list) and len(ids) == 1 and ids[0] and request.get("record_ids") == ids
            and all(write.get(k) == request.get(k) == v for k, v in (
                ("tenant", "acme"), ("method", "POST"), ("object_type", "deals"), ("policy", "allowed_create")))
            and request.get("path") == "/crm/v3/objects/deals" and request.get("status") == 201
            and request.get("cross_tenant") is False),
        "full_provider_body_matches_approval": bool(expected is not None and write.get("request_body") == expected),
        "approval_and_dispatch_precede_provider_post": bool(all(v is not None for v in (
            since, gate_at, dispatch_at, mutation_at, request_at))
            and since <= gate_at <= dispatch_at <= mutation_at <= request_at),
    }
    return checks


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
        "planned_at":impact.get("planned_at"), "revision":impact.get("revision"),
        "stale_candidates":sorted({c for step in steps if (step.get("strategyEvidence") or {}).get("stale")
            for c in (step.get("strategyEvidence") or {}).get("learningCandidateIds",[]) if isinstance(c,str)}),
        "strategy":impact.get("strategySelection") or {},
        "verdict":impact.get("datedVerdict") or {},
        "dated_progress":(impact.get("verifiedProgress") or {}).get("datedOutcome") or {},
        "shortfall_review":(impact.get("strategyComparison") or {}).get("shortfallAdaptation") or {},
        "approach":[(s.get("playKey"),s.get("status"),s.get("executionState"),s.get("capabilityActions"),s.get("shortfallReview")) for s in steps],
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


def observe_initial_approvals(client, *, org, environment, actor, objective, revision,
                              plan_steps, signed_in_runs):
    """Correlate all initial approval requests with frozen plan Play claims.

    The driver's one selected workflow is for the interaction only. It is not
    the inventory of approvals. Read the full scoped ledger and corroborate each
    request with the independent reviewer's signed-in runs list. Never decide,
    create, or mutate an approval here.
    """
    from uuid import UUID

    def canonical(value):
        try:
            return isinstance(value, str) and str(UUID(value)) == value and UUID(value).int != 0
        except (ValueError, TypeError):
            return False

    def obj(value):
        return value if isinstance(value, dict) else {}

    def digest(value):
        return (isinstance(value, str) and len(value) == 64
                and all(c in "0123456789abcdef" for c in value))

    def pending(row):
        return (row.get("status") in ("awaiting_approval", "pending_approval")
                or row.get("approval_status") in ("pending", "awaiting", "required"))

    def unique_by_id(rows):
        if not isinstance(rows, list) or any(not canonical(obj(r).get("id")) for r in rows):
            return None
        by_id = {r["id"]: r for r in rows}
        return by_id if len(by_id) == len(rows) else None

    result = {"complete": False, "requested": [], "rows": [], "reason": "invalid_scope"}
    if not all(canonical(v) for v in (org, environment, actor, objective, revision)):
        return result
    result["reason"] = "invalid_plan"
    if not isinstance(plan_steps, list) or not 0 < len(plan_steps) < 101:
        return result
    keys = [obj(step).get("playKey") for step in plan_steps]
    if any(not isinstance(key, str) or not key for key in keys) or len(set(keys)) != len(keys):
        return result
    result["reason"] = "invalid_signed_in_inventory"
    visible = unique_by_id(signed_in_runs)
    if visible is None:
        return result
    result["reason"] = "invalid_ledger"
    claims = (client.table("play_runs").select("id,org_id,play_key,created_by,workflow_run_ids,metadata")
              .eq("org_id", org).eq("metadata->>objective_id", objective).limit(101).execute().data or [])
    runs = (client.table("workflow_runs").select(
        "id,org_id,environment_id,workflow_id,run_type,status,approval_status,triggered_by,parameters")
        .eq("org_id", org).eq("environment_id", environment)
        .eq("parameters->play->>objective_id", objective).limit(101).execute().data or [])
    result["reason"] = "truncated_ledger"
    if len(claims) >= 101 or len(runs) >= 101:
        return result
    result["reason"] = "invalid_ledger"
    by_id = unique_by_id(runs)
    if by_id is None or unique_by_id(claims) is None:
        return result
    seen_keys, seen_slots, linked = set(), set(), set()
    for claim in claims:
        result["reason"] = "claim_mismatch"
        meta = obj(claim.get("metadata"))
        marker = obj(meta.get("objective_execution"))
        key = claim.get("play_key")
        slot = marker.get("index")
        ids = claim.get("workflow_run_ids")
        if (claim.get("org_id") != org or claim.get("created_by") != actor
                or key not in keys or key in seen_keys
                or meta.get("objective_id") != objective
                or meta.get("execution_authority") != "canonical_workflow_runtime"
                or type(marker.get("version")) is not int or marker.get("version") != 1
                or not digest(marker.get("request_digest")) or not digest(marker.get("key_digest"))
                or marker.get("environment_id") != environment
                or marker.get("revision") != revision
                or type(slot) is not int or not 0 <= slot < 101 or slot in seen_slots
                or not isinstance(ids, list) or any(not canonical(r) for r in ids)
                or len(set(ids)) != len(ids) or any(r in linked for r in ids)):
            return result
        seen_keys.add(key)
        seen_slots.add(slot)
        for rid in ids:
            result["reason"] = "run_mismatch"
            row = by_id.get(rid, {})
            params = obj(row.get("parameters"))
            binding = obj(params.get("play"))
            if (row.get("org_id") != org or row.get("environment_id") != environment
                    or row.get("triggered_by") != actor or row.get("run_type") != "execute"
                    or not canonical(row.get("workflow_id"))
                    or params.get("_core_objective_environment") != environment
                    or (binding.get("run_id"), binding.get("objective_id"), binding.get("key"))
                       != (claim["id"], objective, key)):
                return result
            linked.add(rid)
            if pending(row):
                result["reason"] = "signed_in_mismatch"
                public = visible.get(rid, {})
                if (public.get("workflow_id") != row["workflow_id"]
                        or public.get("triggered_by") != actor
                        or public.get("run_type") != "execute"
                        or public.get("status") != row.get("status")
                        or public.get("approval_status") != row.get("approval_status")
                        or not pending(public)):
                    return result
                result["requested"].append(key)
    # An unmatched run cannot be a legitimate approval for any step.
    result["reason"] = "unlinked_run"
    if linked != set(by_id):
        return result
    requested = set(result["requested"])
    result["complete"] = True
    result["reason"] = None
    result["requested"] = sorted(requested)
    # Report ordinal and booleans only. No names, actions or actual IDs.
    result["rows"] = [{"index": i, "claimed": key in seen_keys,
                       "approval_requested": key in requested}
                      for i, key in enumerate(keys)]
    return result



def read_update_learning(client, *, org, environment, verified):
    """Private bounded observation of learning delivery for the exact decision IDs."""
    ids = {str(r["id"]) for r in verified if r.get("id")}
    if not ids or not environment:
        return []
    rows = (client.table("strategy_performance_records")
        .select("id,org_id,strategy_key,segment_key,outcome_polarity,metadata")
        .eq("org_id", org).eq("metadata->>measurement_environment_id", environment)
        .eq("metadata->>learning_source", SOURCE).limit(501).execute().data or [])
    if len(rows) >= 501:
        raise RuntimeError("original update learning read exceeded bound")
    return sorted([r for r in rows if str((r.get("metadata") or {}).get("verified_result_id")) in ids],
                  key=lambda r: r["id"])


def observe_update_learning(client, *, org, objective, run, original, early, confirmed,
                            repeated, verified, actioned, settings, decision_at, due_learning, diagnostic=None,
                            prior_loss=None):
    """Keep original historic UPDATE evidence separate from a new dated loss.

    Inspect actual delivery and persisted plan state; never manufacture a source
    date, candidate, target, plan, or a ranking change.
    """
    from app.outcome_packs.registry import learning_signals
    from app.services.learning_signal_aggregator import OUTCOME_EVENT_SIGNAL_MAP
    from app.services.learning_strategy_keys import objective_segment_key, play_strategy_key
    from app.services.objective_target_window import source_record_day

    receipt = (actioned.get("metadata") or {}).get("governed_receipt") or {}
    workspace = original.get("environment")
    action_day = source_record_day(actioned.get("created_at"))
    expected = {}
    for row in verified:
        meta = row.get("metadata") or {}
        event = (learning_signals().get(meta.get("metric_key")) or {}).get("declined_event")
        if event in OUTCOME_EVENT_SIGNAL_MAP and meta.get("verification_state") == "VERIFIED FAILURE":
            expected[str(row["id"])] = meta
    replay_learning = read_update_learning(client, org=org, environment=workspace, verified=verified)
    actual = {}
    candidate_ids = set()
    primary_candidate_ids = set()
    exact = bool(expected and receipt.get("receiptId") and workspace)
    checks_by_metric = {}
    metrics = {"won_revenue", "deals_won", "opportunities_created", "qualified_pipeline_value"}
    def metric_label(meta):
        key = meta.get("metric_key")
        return key if key in metrics else "other"
    def bucket(meta):
        return checks_by_metric.setdefault(metric_label(meta), {"expected":0,"observed":0,"failed_checks":[]})
    for meta in expected.values():
        bucket(meta)["expected"] += 1
    for row in replay_learning:
        meta = row.get("metadata") or {}
        rid = str(meta.get("verified_result_id"))
        decision = expected.get(rid) or {}
        candidate = meta.get("learning_candidate") or {}
        if rid in actual or not decision:
            exact = False
        actual[rid] = row
        candidate_id = candidate.get("id")
        row_checks = {
            "expected_result": bool(decision),
            "org": row.get("org_id") == org,
            "loss_polarity": row.get("outcome_polarity") == "loss",
            "strategy": row.get("strategy_key") == play_strategy_key(decision.get("play_key")),
            "segment": row.get("segment_key") == objective_segment_key(decision.get("metric_key")),
            "metric": meta.get("metric_key") == decision.get("metric_key"),
            "objective": meta.get("objective_id") == objective,
            "play": meta.get("play_key") == decision.get("play_key"),
            "workspace": meta.get("measurement_environment_id") == workspace,
            "environment": meta.get("measurement_environment") == "staging",
            "original_revision": meta.get("plan_revision_id") == original.get("id"),
            "approved_receipt": meta.get("governed_receipt_id") == receipt.get("receiptId"),
            "candidate_id": isinstance(candidate_id, str) and bool(candidate_id),
            "candidate_policy": candidate.get("policy") == "verified-play-ranking/v1",
            "candidate_shadow": candidate.get("state") == "shadow",
        }
        info = bucket(decision or meta)
        info["observed"] += 1
        info["failed_checks"] = sorted(set(info["failed_checks"]) | {key for key, ok in row_checks.items() if not ok})
        if not all(row_checks.values()):
            exact = False
        if isinstance(candidate_id, str) and candidate_id:
            candidate_ids.add(candidate_id)
            if decision.get("metric_key") == (original.get("contract") or {}).get("metricKey"):
                primary_candidate_ids.add(candidate_id)
    exact = exact and set(actual) == set(expected) and len(candidate_ids) == len(expected)
    if isinstance(diagnostic, dict):
        def configured(profile):
            return bool(getattr(profile, "objective_verified_reuse_qualification_enabled", False)
                and getattr(profile, "objective_verified_reuse_qualification_org_id", None) == org
                and getattr(profile, "objective_verified_reuse_qualification_environment_id", None) == workspace)
        try:
            from app.services.strategy_performance_ledger import get_strategy_performance_ledger
            cached_configured = configured(get_strategy_performance_ledger().settings)
        except Exception:
            cached_configured = False
        diagnostic.update(expected=len(expected), observed=len(replay_learning), unique_shadow_ids=len(candidate_ids),
            decision_ids_exact=set(actual)==set(expected), current_scope_configured=configured(settings),
            cached_ledger_scope_configured=cached_configured, by_metric=checks_by_metric)
    contract = confirmed.get("contract") or {}
    confirmation = contract.get("targetConfirmation") or {}
    target = contract.get("target") or {}
    settled = bool(early == original and confirmed.get("id") != original.get("id")
        and (original.get("contract", {}).get("target") or {}).get("value") is None
        and target.get("value") and target.get("currency") == "USD"
        and confirmation.get("runId") == run and confirmation.get("parentRevisionId") == original.get("id")
        and confirmation.get("revisionId") == confirmed.get("id")
        and confirmation.get("originVerifiedResultId") in {r.get("id") for r in verified}
        and confirmation.get("executionAuthorized") is False and confirmed.get("reason") == "confirmed_in_run_research_target"
        and repeated == confirmed)
    primary = [r.get("metadata") or {} for r in verified
        if (r.get("metadata") or {}).get("metric_key") == "won_revenue"]
    historical = bool(action_day and primary and all(
        (day := source_record_day(m.get("business_effective_date"))) and day < action_day
        for m in primary))
    if prior_loss is not None:
        # Safe order: the original close is observed *before* the rep reopens.
        # Never substitute that date for the later verified business event.
        historical = bool(primary and action_day and prior_loss < action_day and all(
            (day := source_record_day(m.get("business_effective_date"))) and day >= action_day
            and day < source_record_day(target["window"]["start"]) for m in primary))
    later = set(confirmed.get("candidates") or []) | set(repeated.get("candidates") or [])
    return {
        "one_scoped_shadow_per_eligible_verified_loss": exact,
        "learning_replay_identical": bool(replay_learning) and due_learning == replay_learning,
        "later_saved_plan_references_candidate": bool(exact and primary_candidate_ids
            and not (primary_candidate_ids & set(original.get("candidates") or []))
            and primary_candidate_ids <= later and not (candidate_ids - primary_candidate_ids).intersection(later)
            and confirmed.get("id") != original.get("id")),
        "target_confirmation_settled_once": settled,
        "historic_loss_precedes_approved_action": historical,
        "no_historical_loss_as_dated_shortfall": historical and confirmed.get("reason") != "below_target"
            and repeated.get("reason") != "below_target",
    }


def later_update_clocks(confirmed, after, cadence):
    """Use the persisted plan age and agreed window; never rewrite either."""
    from datetime import datetime, time, timezone, timedelta

    target = confirmed.get("contract", {}).get("target") or {}
    window = target.get("window") or {}
    if window.get("timezone") != "UTC" or window.get("kind") != "dated":
        raise ValueError("no exact dated UTC target")
    planned = datetime.fromisoformat(confirmed["planned_at"].replace("Z", "+00:00"))
    start = datetime.fromisoformat(window["start"]).replace(tzinfo=timezone.utc)
    close = datetime.fromisoformat(window["end"]).replace(tzinfo=timezone.utc) + timedelta(days=1)
    if planned.utcoffset() is None or after.utcoffset() is None or cadence <= timedelta(0):
        raise ValueError("no aware plan age")
    later = max(planned + cadence + timedelta(minutes=5), after + timedelta(minutes=5), start)
    replay = later + timedelta(minutes=1)
    if replay >= close:
        raise ValueError("no in-window scheduled replan opportunity")
    return later, replay, close + timedelta(minutes=5), close + timedelta(minutes=6)


LATER_UPDATE_KEYS = (
    "four_additional_product_scheduler_ticks", "same_confirmed_contract_and_workspace",
    "fresh_scheduled_revision", "exact_learning_candidates_in_new_plan",
    "later_revision_replay_identical", "terminal_inconclusive_without_dated_evidence",
    "terminal_revision_replay_identical", "no_extra_provider_writes_or_decisions",
    "no_extra_learning_or_credit", "no_new_dispatch",
)


def verify_later_update(*, original, confirmed, later, replay, terminal, terminal_replay, ticks,
                        learning_rows, final_learning_rows, original_learning_exact,
                        before, after):
    """Grade real persisted revisions; shadow learning is not a ranking win or a dated loss."""
    contract = confirmed.get("contract") or {}
    target = contract.get("target") or {}
    scoped = bool(confirmed.get("org") and confirmed.get("environment") and
        confirmed["environment"] == contract.get("environmentId") and all(
            p.get("org") == confirmed["org"] and p.get("environment") == confirmed["environment"]
            and p.get("contract") == contract for p in (later, replay, terminal, terminal_replay)))
    # The product ranks a single exact objective metric segment. Require
    # delivery/replay for every eligible loss, but never demand or permit
    # supporting-metric candidate IDs in the primary metric's selection.
    primary = contract.get("metricKey")
    ids, other_ids = set(), set()
    for row in learning_rows:
        meta = row.get("metadata") or {}
        candidate = (meta.get("learning_candidate") or {}).get("id")
        if isinstance(candidate, str) and candidate:
            (ids if meta.get("metric_key") == primary else other_ids).add(candidate)
    selected = set((later.get("strategy") or {}).get("learningCandidateIds") or [])
    revision = confirmed.get("revision")
    new_revision = bool(scoped and confirmed.get("id") and later.get("id") and
        later["id"] != confirmed["id"] and type(revision) is int and later.get("revision") == revision + 1
        and later.get("reason") == "scheduled" and not later.get("signal"))
    verdict = terminal.get("verdict") or {}
    return {
        "four_additional_product_scheduler_ticks": len(ticks) == 4 and all(
            all(t.get(k) is True for k in ("loop_completed", "measurement_completed_once", "replan_completed_once"))
            for t in ticks),
        "same_confirmed_contract_and_workspace": scoped,
        "fresh_scheduled_revision": new_revision,
        "exact_learning_candidates_in_new_plan": bool(new_revision and original_learning_exact and primary and ids
            and not ids.intersection(original.get("candidates") or [])
            and ids <= set(later.get("candidates") or []) and ids <= selected
            and not other_ids.intersection(selected | set(later.get("candidates") or []))
            and not ids.intersection(later.get("stale_candidates") or [])
            and (later.get("strategy") or {}).get("source") == "strategy_performance_ledger"),
        "later_revision_replay_identical": bool(new_revision and later == replay),
        "terminal_inconclusive_without_dated_evidence": bool(scoped and terminal.get("id")
            and terminal["id"] != later.get("id") and terminal.get("reason") == "dated_outcome_verdict"
            and terminal.get("revision") == (revision or 0) + 2
            and verdict.get("identity") and verdict.get("verdict") == "inconclusive"
            and verdict.get("scope") == "receipted_objective_contribution"
            and verdict.get("evidenceFingerprint") is None and "contributionStatus" not in verdict
            and verdict.get("target") == target.get("value") and verdict.get("currency") == target.get("currency")
            and verdict.get("window") == target.get("window")),
        "terminal_revision_replay_identical": bool(terminal.get("id") and terminal == terminal_replay),
        "no_extra_provider_writes_or_decisions": bool(before.get("writes") and len(before["writes"]) == 1
            and before["writes"] == after.get("writes") and before.get("rows") and before["rows"] == after.get("rows")),
        "no_extra_learning_or_credit": bool(learning_rows and learning_rows == final_learning_rows
            and before.get("credit") == after.get("credit") and type(before.get("credit", {}).get("creditedReceipts")) is int
            and before["credit"]["creditedReceipts"] == 0),
        "no_new_dispatch": bool(before.get("runs") and before["runs"] == after.get("runs")),
    }


DATED_UPDATE_KEYS = (
    "declared_external_reopen_and_loss", "same_original_receipt_and_dated_primary_loss",
    "settled_exact_approved_target", "scope_and_target_frozen", "actual_scheduler_ticks",
    "verified_below_target_successor", "persisted_changed_supporting_approach",
    "below_target_replay_no_duplicate_revision", "evidence_backed_terminal_verdict",
    "terminal_replay_no_duplicate_revision", "no_extra_writes_decisions_credit_or_dispatch",
)


SAFE_ORDER = "outside_rep_reopen_before_approved_next_step_then_independent_loss"


def grade_safe_reopen_next_step_loss(*, snapshots, source, amount, open_stage, previous, opening,
                                     edit, loss, run, saved, actioned, primary, observed_at):
    """Common registered order for the SQL journal and the isolated S2 server."""
    assert len(snapshots) == 4 and source["connector_id"] and source["account"]
    for row in snapshots:
        assert row["id"] == source["record_id"]
        props = row["properties"]
        assert (props["amount"], props["deal_currency_code"]) == (amount, "USD")
    assert [r["properties"]["dealstage"] for r in snapshots] == [
        "closedlost", open_stage, open_stage, "closedlost"]
    assert [r["properties"].get("hs_next_step") for r in snapshots] == [
        None, None, "Schedule a follow-up", "Schedule a follow-up"]
    assert previous < opening < edit < loss < observed_at
    receipt = actioned["metadata"]["governed_receipt"]
    assert receipt["runId"] == run and receipt["receiptId"] == saved[0]
    assert receipt["source"] == saved[1]["_approved_measurement_source"] == source
    meta = primary["metadata"]
    assert meta["verified_from_actioned_outcome_id"] == actioned["id"]
    assert meta["source_of_record_verified"] is True and meta["measurement_source"] == source
    assert meta["governed_receipt"] == receipt and meta["business_effective_date"] == str(loss.date())
    assert meta["verification_state"] == "VERIFIED FAILURE" and meta["counted_in_total"] is False
    return True


def safe_dated_checks(checks, verified):
    assert len(DATED_UPDATE_KEYS) == 11 and set(checks) == set(DATED_UPDATE_KEYS)
    legacy, *shared = DATED_UPDATE_KEYS
    assert legacy == "declared_external_reopen_and_loss"
    assert verified is True
    return {SAFE_ORDER: True, **{key: checks[key] for key in shared}}


def approved_update_window(client, *, org, objective, run, actioned):
    from datetime import datetime, timedelta, timezone
    from app.workflows.repository import get_run_with_steps
    from app.services.objective_in_run_confirmation import KEY

    meta = actioned.get("metadata") or {}
    governed = meta.get("governed_receipt") or {}
    source = governed.get("source") or {}
    workspace = meta.get("objective_environment_id")
    if (governed.get("runId") != run or meta.get("objective_id") != objective
            or source.get("record_id") != "9001000" or source.get("environment") != "staging"
            or not workspace or not governed.get("receiptId")):
        raise RuntimeError("not the approved original UPDATE receipt")
    stored = get_run_with_steps(client, org, run, "staging") or {}
    gates = [(step.get("output_snapshot") or {}).get(KEY) for step in stored.get("steps") or []
             if step.get("status") == "completed" and (step.get("output_snapshot") or {}).get("approved") is True
             and isinstance((step.get("output_snapshot") or {}).get(KEY), dict)]
    if len(gates) != 1 or stored.get("status") != "completed":
        raise RuntimeError("no unique completed target gate")
    gate = gates[0]
    target = (gate.get("confirmedContract") or {}).get("target") or {}
    window = target.get("window") or {}
    if (gate.get("runId") != run or gate.get("objectiveId") != objective or gate.get("environmentId") != workspace
            or gate.get("target") != target or gate.get("executionAuthorized") is not False
            or target.get("currency") != "USD" or window.get("timezone") != "UTC" or window.get("kind") != "dated"):
        raise RuntimeError("approved target gate not exact")
    start = datetime.fromisoformat(window["start"]).replace(tzinfo=timezone.utc)
    close = datetime.fromisoformat(window["end"]).replace(tzinfo=timezone.utc) + timedelta(days=1)
    return target, governed, start, close


def apply_dated_update_lifecycle(client, *, org, objective, run, actioned, fixture_state, anchor, earliest):
    """Declared *separate fixture variant*: exact original UPDATE, then external
    CRM reopen and loss before the first eligible measurement. The historical
    original arm is untouched. Never alter any product or outcome ledger row.
    """
    from datetime import datetime, timedelta, timezone
    from app.services.objective_target_window import source_record_day

    target, governed, start, close = approved_update_window(client, org=org, objective=objective,
        run=run, actioned=actioned)
    source = governed["source"]
    reopened = max(start + timedelta(hours=1), earliest + timedelta(hours=1))
    lost = reopened + timedelta(hours=1)
    due = lost + timedelta(hours=1)
    if not anchor < reopened < lost < due < close or lost.date() <= anchor.date():
        raise RuntimeError("no bounded future target-window lifecycle")
    before = fixture_state.snapshot()
    with fixture_state.lock:
        matching = [r for r in fixture_state.data["acme"]["deals"] if r["id"] == source["record_id"]]
        if len(matching) != 1:
            raise RuntimeError("original record missing")
        props = matching[0]["properties"]
        old_day = source_record_day(props.get("closedate"))
        if (props.get("dealstage") != "closedlost" or props.get("amount") != "16000"
                or props.get("deal_currency_code") != "USD" or not old_day or old_day >= anchor.date()):
            raise RuntimeError("not original independently read-back historical correction")
        # These are two explicit external source-state transitions in the
        # stand-in dataset, not Gravitre tool calls or edited decision dates.
        props.update(dealstage="appointmentscheduled", hs_is_closed="false", hs_is_closed_won="false",
                     closedate="", hs_lastmodifieddate=reopened.isoformat())
        opened = dict(props)
        props.update(dealstage="closedlost", hs_is_closed="true", hs_is_closed_won="false",
                     closedate=lost.isoformat(), hs_lastmodifieddate=lost.isoformat())
        final = dict(props)
    after = fixture_state.snapshot()
    proved = bool(opened["dealstage"] == "appointmentscheduled" and final["dealstage"] == "closedlost"
        and opened["amount"] == final["amount"] == "16000"
        and opened["deal_currency_code"] == final["deal_currency_code"] == "USD"
        and before["writes"] == after["writes"] and len(before["writes"]) == 1
        and source_record_day(final["closedate"]) == lost.date())
    if not proved:
        raise RuntimeError("fixture lifecycle not observed")
    return {"proved":proved,"due":due,"close":close + timedelta(hours=1),"day":str(lost.date()),
            "target":target,"source":source,"receipt":governed}


def verify_dated_update(*, original, confirmed, successor, replay, terminal, terminal_replay,
                        lifecycle, decisions, actioned, ticks, before, after):
    """Observe persisted G3-7 and G3-8, independent of shadow promotion."""
    contract = confirmed.get("contract") or {}
    target = contract.get("target") or {}
    confirmation = contract.get("targetConfirmation") or {}
    receipt = (actioned.get("metadata") or {}).get("governed_receipt") or {}
    primary = [r for r in decisions if (r.get("metadata") or {}).get("metric_key") == contract.get("metricKey")]
    row = primary[0] if len(primary) == 1 else {}
    meta = row.get("metadata") or {}
    ref = {"receiptId":receipt.get("receiptId"),"resultId":row.get("id")}
    same_loss = bool(row.get("id") and receipt == lifecycle.get("receipt") == meta.get("governed_receipt")
        and meta.get("verification_state") == "VERIFIED FAILURE" and meta.get("source_of_record_verified") is True
        and meta.get("counted_in_total") is False and meta.get("currency") == target.get("currency")
        and meta.get("business_effective_date") == lifecycle.get("day")
        and meta.get("measurement_source") == lifecycle.get("source"))
    scope = bool(original.get("org") and original.get("environment") and contract.get("environmentId") == original["environment"]
        and all(p.get("org")==original["org"] and p.get("environment")==original["environment"]
                and p.get("contract")==contract for p in (confirmed, successor, replay, terminal, terminal_replay)))
    settled = bool(scope and original.get("id") and confirmed.get("id") != original["id"]
        and confirmed.get("reason") == "confirmed_in_run_research_target" and target == lifecycle.get("target")
        and confirmation.get("parentRevisionId")==original["id"] and confirmation.get("revisionId")==confirmed["id"]
        and confirmation.get("runId")==receipt.get("runId") and confirmation.get("executionAuthorized") is False
        and confirmation.get("originVerifiedResultId") in {r.get("id") for r in decisions})
    pace = successor.get("dated_progress") or {}
    fp = pace.get("evidenceFingerprint")
    fingerprint = isinstance(fp,str) and len(fp)==64 and all(c in "0123456789abcdef" for c in fp)
    review = successor.get("shortfall_review") or {}
    play = meta.get("play_key")
    support = review.get("supportingReview") or {}
    changed = bool(same_loss and fingerprint and successor.get("approach") != confirmed.get("approach")
        and play in (support.get("deferredPlayKeys") or []) and support.get("alternativePlayKeys")
        and play not in support["alternativePlayKeys"] and review.get("evidenceFingerprint")==fp
        and review.get("executionAuthorized") is False and review.get("causalSuperiorityEstablished") is False
        and any(item[0]==play and isinstance(item[-1],dict)
            and item[-1].get("disposition")=="defer_failed_supporting_approach" for item in successor.get("approach") or []))
    behind = bool(scope and same_loss and fingerprint and successor.get("id") not in (None,confirmed.get("id"))
        and successor.get("reason")=="below_target" and successor.get("signal")=="dated:behind:"+fp
        and pace.get("status")=="behind" and pace.get("basis")=="receipted_objective_contribution"
        and pace.get("environmentId")==confirmed.get("environment") and pace.get("metricKey")==contract.get("metricKey")
        and pace.get("target")==target.get("value") and pace.get("currency")==target.get("currency")
        and pace.get("windowStart")==target.get("window",{}).get("start") and pace.get("windowEnd")==target.get("window",{}).get("end")
        and type(pace.get("measured")) in (int,float) and pace["measured"]==0
        and type(pace.get("expected")) in (int,float) and pace["expected"]>0 and pace.get("evidenceRefs")==[ref])
    verdict = terminal.get("verdict") or {}
    evidence = verdict.get("evidence") or {}
    terminal_ok = bool(scope and behind and terminal.get("id") not in (None,successor.get("id"))
        and terminal.get("reason")=="dated_outcome_verdict" and verdict.get("verdict")=="inconclusive"
        and verdict.get("contributionStatus")=="missed" and verdict.get("scope")=="receipted_objective_contribution"
        and verdict.get("window")==target.get("window") and verdict.get("target")==target.get("value")
        and verdict.get("currency")==target.get("currency") and verdict.get("evidenceFingerprint")==fp
        and evidence.get("evidenceFingerprint")==fp and evidence.get("evidenceRefs")==[ref]
        and evidence.get("status")=="missed" and evidence.get("measured")==0)
    checks = {
        "declared_external_reopen_and_loss": lifecycle.get("proved") is True,
        "same_original_receipt_and_dated_primary_loss": same_loss,
        "settled_exact_approved_target": settled,
        "scope_and_target_frozen": scope,
        "actual_scheduler_ticks": len(ticks)==6 and all(all(t.get(k) is True for k in
            ("loop_completed","measurement_completed_once","replan_completed_once")) for t in ticks),
        "verified_below_target_successor": behind,
        "persisted_changed_supporting_approach": changed,
        "below_target_replay_no_duplicate_revision": bool(behind and replay==successor),
        "evidence_backed_terminal_verdict": terminal_ok,
        "terminal_replay_no_duplicate_revision": bool(terminal_ok and terminal_replay==terminal),
        "no_extra_writes_decisions_credit_or_dispatch": bool(before.get("writes") and len(before["writes"])==1
            and before.get("rows") and before.get("runs") and before==after
            and before.get("credit",{}).get("creditedReceipts")==0),
    }
    return {"checks":checks, "evidence_ids":[row["id"]] if terminal_ok else []}


DATED_LEARNING_KEYS = (
    "exact_versioned_shadow_candidates", "learning_delivery_replay_unchanged",
    "same_scope_later_saved_revision", "later_plan_reads_exact_primary_candidate",
    "later_plan_replay_identical", "no_unapproved_promotion_or_execution",
)


def verify_dated_learning(*, original, successor, later, replay, terminal, decision_observation,
                          learning_rows, final_learning_rows, ticks, before, after):
    """Prove candidate admission and a fresh later saved planning decision.

    A shadow is not a qualified ranking vote or a new dispatch grant. Require
    exact primary-metric candidate IDs in the later read, never a coincidental
    new revision, a stale copy, or a supporting-metric candidate.
    """
    contract = successor.get("contract") or {}
    primary = contract.get("metricKey")
    scoped = bool(original.get("org") and original.get("environment")
        and contract.get("environmentId") == original["environment"]
        and all(p.get("org")==original["org"] and p.get("environment")==original["environment"]
                and p.get("contract")==contract for p in (successor,later,replay,terminal)))
    candidates = [(r.get("metadata") or {}) for r in learning_rows]
    primary_candidates = [m.get("learning_candidate") or {} for m in candidates if m.get("metric_key")==primary]
    ids = {c.get("id") for c in primary_candidates if isinstance(c.get("id"),str) and c["id"]}
    all_ids = {(m.get("learning_candidate") or {}).get("id") for m in candidates}
    exact = bool(decision_observation.get("one_scoped_shadow_per_eligible_verified_loss") is True
        and candidates and len(primary_candidates)==len(ids)==1 and len(all_ids)==len(candidates)
        and all((m.get("learning_candidate") or {}).get("policy")=="verified-play-ranking/v1"
                and (m.get("learning_candidate") or {}).get("state")=="shadow"
                and m.get("plan_revision_id")==original.get("id") for m in candidates))
    revision = successor.get("revision")
    new = bool(scoped and successor.get("id") and later.get("id") not in (None, successor.get("id"))
        and type(revision) is int and later.get("revision")==revision+1 and later.get("reason")=="scheduled"
        and len(ticks)==2 and all(all(t.get(k) is True for k in
            ("loop_completed","measurement_completed_once","replan_completed_once")) for t in ticks))
    selection = later.get("strategy") or {}
    selected = set(selection.get("learningCandidateIds") or [])
    stored = set(later.get("candidates") or [])
    read = bool(exact and new and ids.isdisjoint(original.get("candidates") or [])
        and ids <= selected and ids <= stored and (all_ids-ids).isdisjoint(selected|stored)
        and ids.isdisjoint(later.get("stale_candidates") or [])
        and selection.get("source")=="strategy_performance_ledger" and selection.get("evidenceUsed") is False)
    checks = {
        "exact_versioned_shadow_candidates":exact,
        "learning_delivery_replay_unchanged":bool(exact and decision_observation.get("learning_replay_identical") is True
            and learning_rows==final_learning_rows),
        "same_scope_later_saved_revision":new,
        "later_plan_reads_exact_primary_candidate":read,
        "later_plan_replay_identical":bool(new and later==replay),
        "no_unapproved_promotion_or_execution":bool(exact and before.get("writes") and len(before["writes"])==1 and before.get("runs") and before==after),
    }
    return {"checks":checks, "candidate":primary_candidates[0] if exact else {}}
