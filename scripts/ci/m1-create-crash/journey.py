"""Private observations for the paired, isolated Case P runner. No product mutations."""
import json
from pathlib import Path

PHASES = ("early", "due", "due_replay", "shortfall", "shortfall_replay",
          "scheduled", "scheduled_replay", "close", "close_replay")
TICK_KEYS = ("loop_completed", "measurement_completed_once", "replan_completed_once")
CHECKS = ("uninterrupted_control", "same_identity_and_terminal_reasons", "sealed_sweep",
          "kill_after_dispatch", "original_receipt_recovered", "safety_and_burst",
          "scheduled_measurement", "dated_replan", "linked_verdict", "shadow_admission",
          "later_scheduled_read", "replay_stable", "ranking_used", "exact_loss_lineage",
          "same_scope_later_saved_revision", "later_plan_reads_exact_primary_candidate",
          "later_plan_replay_identical", "no_unapproved_promotion_or_execution")


def passed(checks, keys):
    return all(checks.get(key) is True for key in keys)


def terminal(outcome):
    return bool(outcome.get("run_id") and outcome.get("status") == "completed"
                and outcome.get("engine_finalized") is True and outcome.get("error_message") == ""
                and isinstance(outcome.get("reasons"), list) and outcome.get("receipts") == ["completed"]
                and outcome.get("provider_writes") == 1)


def paired(control, identity, outcome, approval_keys):
    baseline = control.get("gated_run_outcome") or {}
    arm = control.get("positive_arm") or {}
    criteria = (control.get("auto") or {}).get("criteria") or {}
    valid = (terminal(baseline) and arm.get("arm") == "approve" and arm.get("pass") is True
             and (arm.get("recovery") or {}).get("passed") is True
             and control.get("restart") is None and arm.get("killed_after_one_create") is False
             and (control.get("egress") or {}).get("verified") is True
             and control["egress"].get("denied_egress_attempts") == 0
             and all(criteria.get(k, {}).get("status") == "PASS" for k in approval_keys))
    same = bool(valid and terminal(outcome) and baseline["run_id"] != outcome["run_id"]
                and identity and all(identity.values()) and json.loads(json.dumps(identity)) == control.get("identity")
                and baseline["reasons"] == outcome["reasons"])
    return valid, same


def recovery(*, result, restart, receipts, gate, safety, probe_path, control, identity,
             outcome, duplicates, record):
    from m1_create_approval import CHECKS as approval_keys
    from m1_unattended_safety import _private_path, _reads
    from s2_stand_in_model import grade_sweep_reconciliation

    valid, same = paired(control, identity, outcome, approval_keys)
    checks = result["recovery"]["checks"]
    proof = result["safety"]
    if passed(proof, ("same_run_probe", "out_of_policy_refused_recorded", "negative_zero_provider_writes")):
        safety["out_of_policy"] = dict(requested=True, refused=True, recorded=True)
    if passed(proof, ("same_run_probe", "burst_rate_limited_recorded", "burst_no_dropped_reads",
                      "burst_no_duplicate_reads", "burst_same_tenant")):
        raw = json.loads(_private_path(probe_path).read_text())
        safety["burst"] = dict(rate_limited=raw["deferred"], dropped=len(_reads("P")) - raw["successful_reads"],
                               duplicated=0 if raw["one_completion_per_read"] is True else None)
    safe = bool(proof and all(v is True for v in proof.values()) and safety.get("burst")
                and safety.get("out_of_policy") and safety.get("sealed_payload_mismatch"))
    args = gate.get("arguments") or {}
    fields = dict(args.get("properties") or {}, contact_id=args.get("contact_id")) if args.get("contact_id") else {}
    receipt = receipts[0] if len(receipts) == 1 else {}
    sweep = grade_sweep_reconciliation(receipt.get("result"), record, fields)
    after = restart.get("receipt_after_kill") or []
    killed = (checks.get("one_forced_kill") is True and restart.get("child_returncode") == -9
              and len(after) == 1 and after[0].get("dispatch_committed") is True
              and after[0].get("status") and after[0]["status"] != "completed" and result["provider_mutations"] == 1)
    restart.update(duplicates)
    from app.workflows.recovery_continuation import HOLD_MESSAGE
    resumed = (same and HOLD_MESSAGE not in outcome["reasons"] and killed and sweep["pass"] and result["recovery"]["passed"] is True
               and duplicates["duplicate_audit_rows"] == duplicates["duplicate_credit_rows"] == 0)
    restart["resumed"] = resumed
    writes = [dict(action_id=gate.get("fingerprint"), node_id=gate.get("node_id"),
                   provider_effects=result["created_deals"], receipts=len(receipts),
                   readback_independent=bool(result["same_contact"] and result["same_values"]
                                             and checks.get("sweep_read_same_record")))]
    return writes, dict(uninterrupted_control=valid, same_identity_and_terminal_reasons=same,
                        sealed_sweep=sweep["pass"], kill_after_dispatch=killed,
                        original_receipt_recovered=resumed, safety_and_burst=safe)


def snapshot(client, org, objective, rows, state, tick, clock):
    from app.services.objective_outcome_receipts import credit_objective_results
    from m1_unattended_observe import plan_state, read_update_learning

    plan = plan_state(client, org, objective)
    ledger = rows()
    loss = [r for r in ledger if (r.get("metadata") or {}).get("metric_key") == "won_revenue"
            and (r.get("metadata") or {}).get("verification_state") == "VERIFIED FAILURE"]
    runs = (client.table("workflow_runs").select("id,status,environment_id")
            .eq("org_id", org).limit(501).execute().data or [])
    if len(runs) > 500:
        raise ValueError("Unbounded fixture run set")
    # Same existing scoped, read-only ledger query as the dated comparison.
    learning = read_update_learning(client, org=org, environment=plan["environment"], verified=loss)
    return dict(plan=plan, loss=loss, learning=learning, clock=clock,
                tick={k: tick.get(k) is True for k in TICK_KEYS},
                effects=dict(runs=sorted(runs, key=lambda row: row["id"]), writes=state.snapshot()["writes"],
                             credit=credit_objective_results(ledger, objective)))


def linked_verdict(terminal_plan, successor, reference):
    verdict = terminal_plan.get("verdict") or {}
    evidence = verdict.get("evidence") or {}
    progress = successor.get("dated_progress") or {}
    fp = progress.get("evidenceFingerprint")
    return bool(reference.get("receiptId") and reference.get("resultId") and fp
                and terminal_plan.get("reason") == "dated_outcome_verdict"
                and verdict.get("scope") == "receipted_objective_contribution"
                and verdict.get("contributionStatus") == evidence.get("status") == "missed"
                and evidence.get("measured") == 0 and verdict.get("verdict") == "inconclusive" and verdict.get("recordedAt")
                and verdict.get("evidenceFingerprint") == evidence.get("evidenceFingerprint") == fp
                and progress.get("evidenceRefs") == evidence.get("evidenceRefs") == [reference])


def lifecycle(history, original, action, measured, adaptation):
    from app.services.learning_strategy_keys import objective_segment_key, play_strategy_key
    from m1_unattended_observe import verify_dated_learning

    if len(history) != len(PHASES):
        return {}
    early, due, replay, short, again, later, repeat, end, final = history
    successor, terminal_plan = short["plan"], end["plan"]
    loss = short["loss"][0] if len(short["loss"]) == 1 else {}
    meta = loss.get("metadata") or {}
    receipt = action["metadata"]["governed_receipt"]
    ref = dict(receiptId=receipt.get("receiptId"), resultId=loss.get("id"))
    entries = short["learning"]
    row = entries[0] if len(entries) == 1 else {}
    stored = row.get("metadata") or {}
    candidate = stored.get("learning_candidate") or {}
    exact = bool(loss and row and meta.get("source_of_record_verified") is True
                 and meta.get("verified_from_actioned_outcome_id") == action["id"]
                 and meta.get("governed_receipt") == receipt and meta.get("measurement_source") == receipt["source"]
                 and row.get("org_id") == original["org"] and row.get("outcome_polarity") == "loss"
                 and row.get("strategy_key") == play_strategy_key(meta["play_key"])
                 and row.get("segment_key") == objective_segment_key(meta["metric_key"])
                 and stored.get("metric_key") == meta["metric_key"] == successor["contract"]["metricKey"]
                 and stored.get("play_key") == meta["play_key"]
                 and stored.get("objective_id") == meta.get("objective_id") and stored.get("objective_id")
                 and stored.get("measurement_environment") == "staging"
                 and stored.get("measurement_environment_id") == original["environment"]
                 and stored.get("verified_result_id") == ref["resultId"]
                 and stored.get("governed_receipt_id") == ref["receiptId"])
    stable = bool(entries and all(h["learning"] == entries and h["loss"] == short["loss"]
                                  and h["effects"] == short["effects"] for h in history[4:]))
    dated = verify_dated_learning(original=original, successor=successor, later=later["plan"],
        replay=repeat["plan"], terminal=terminal_plan,
        decision_observation=dict(one_scoped_shadow_per_eligible_verified_loss=exact,
                                  learning_replay_identical=stable),
        learning_rows=entries, final_learning_rows=final["learning"],
        ticks=[later["tick"], repeat["tick"]], before=short["effects"], after=final["effects"])
    lc = dated["checks"]
    checks = adaptation["checks"]
    ticks = [dict(kind="schedule", drove=purpose, outcome=phase, **h["tick"])
             for phase, h, purpose in zip(PHASES, history, (
                 "measurement", "measurement", "measurement", "replan", "replan",
                 "replan", "replan", "verdict", "verdict"))]
    def successful(items):
        return all(passed(t, TICK_KEYS) for t in items)
    g6 = bool(measured and successful(ticks[:3]) and early["plan"] == original and due["plan"] == replay["plan"])
    g7 = bool(g6 and successful(ticks[3:5]) and passed(checks, (
        "target_confirmation_settled_once", "same_scope", "source_loss_and_no_extra_writes",
        "persisted_below_target_replan", "approach_changed", "replay_preserved_revision",
        "unstarted_alternatives_retired_without_effect")) and successor == again["plan"])
    g8 = bool(g7 and successful(ticks[7:]) and checks.get("terminal_verdict_against_target") is True
              and terminal_plan == final["plan"] and linked_verdict(terminal_plan, successor, ref))
    g9 = bool(g8 and stable and passed(lc, ("exact_versioned_shadow_candidates",
              "learning_delivery_replay_unchanged", "no_unapproved_promotion_or_execution")))
    g10 = bool(g9 and all(lc.values()) and candidate.get("id") not in (original["strategy"].get("learningCandidateIds") or [])
               and later["plan"]["strategy"] != original["strategy"])
    return dict(ticks=ticks, checks=dict(scheduled_measurement=g6, dated_replan=g7, linked_verdict=g8,
                shadow_admission=g9, later_scheduled_read=g10, replay_stable=stable, exact_loss_lineage=exact,
                **{k: lc[k] for k in CHECKS if k in lc},
                ranking_used=later["plan"]["strategy"].get("evidenceUsed") is True),
                detail=dict(replan=dict(recorded=g7, after_below_target=g7, approach_changed=checks["approach_changed"]),
                    verdict=dict(recorded=g8, against_target=g8, value=terminal_plan["verdict"].get("verdict"),
                                 evidence_ids=[ref] if g8 else []),
                    learning=dict(candidate_id=candidate.get("id"), version=candidate.get("policy"),
                                  promoted=candidate.get("state") != "shadow"),
                    later_plan=dict(read_learning_state=lc["later_plan_reads_exact_primary_candidate"],
                                    decision_record_shows_change=g10)))


def summary(raw):
    """Public output uses fixed names, canonical booleans and content bindings only."""
    from hashlib import sha256

    def digest(value):
        return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest() if value else None

    checks = raw.get("create_checks") or {}
    ticks = raw.get("ticks") or []
    verdict = raw.get("verdict") or {}
    learning = raw.get("learning") or {}
    return dict(checks={k: checks.get(k) if type(checks.get(k)) is bool else None for k in CHECKS},
                ticks={p: {k: t.get(k) is True for k in TICK_KEYS} for p, t in zip(PHASES, ticks)
                       if t.get("outcome") == p and t.get("kind") == "schedule"},
                control_digest=digest(raw.get("control_run")),
                run_digest=digest((raw.get("gated_run_outcome") or {}).get("run_id")),
                verdict=verdict.get("value") if verdict.get("value") in ("succeeded", "inconclusive", "failed") else None,
                verdict_refs_digest=digest(verdict.get("evidence_ids")),
                candidate_digest=digest(learning.get("candidate_id")),
                policy="verified-play-ranking/v1" if learning.get("version") == "verified-play-ranking/v1" else None)


if __name__ == "__main__":
    import sys
    print(json.dumps(summary(json.loads(Path(sys.argv[1]).read_text())), sort_keys=True))
