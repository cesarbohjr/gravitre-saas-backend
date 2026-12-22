"""Export only allowlisted booleans and stage labels, not raw fixture data."""
import json
import sys
from pathlib import Path
import runpy
import subprocess

# The hosted reducer runs with -I, which intentionally excludes its script
# directory. Load the exact adjacent, separately installed trusted helper.
reduce_settlement_snapshots = runpy.run_path(str(Path(__file__).with_name("diagnostic.py")))["reduce_settlement_snapshots"]

oracle_module = runpy.run_path(str(Path(__file__).with_name("registered_oracle.py")))
extract_registered_oracle = oracle_module["extract"]

root,arm,product,tree,status,denied,*extra=sys.argv[1:]
root=Path(root)
def read(name):
    try:
        v=json.loads((root/name).read_text())
        return v if isinstance(v,dict) else {}
    except (OSError,ValueError):
        return {}
case_id = "N" if arm in {"update-approve", "update-recover", "update-recover-control", "update-dated", "update-dated-control"} else "P"
x=read(f"case-{case_id}-{arm}.json")
registered_oracle = extract_registered_oracle(x)
p=x.get("positive_arm") or {}
r=p.get("recovery") or {}
m=p.get("measurement") or {}
if not isinstance(m,dict):
    m={}
a=m.get("adaptation") or {}
def booleans(value,keys):
    return {k:value.get(k) is True for k in keys}
def reduce_learning_diagnostic(value):
    """Allowlisted counts/flags only; never export candidate, receipt or record data."""
    if not isinstance(value, dict):
        return {}
    def count(v):
        return v if type(v) is int and 0 <= v <= 500 else None
    flags = ("decision_ids_exact", "current_scope_configured", "cached_ledger_scope_configured")
    fields = {"expected", "observed", "unique_shadow_ids"}
    result = {k:count(value.get(k)) for k in fields}
    result.update({k:value.get(k) is True for k in flags})
    allowed_metrics = {"won_revenue", "deals_won", "opportunities_created", "qualified_pipeline_value", "other"}
    allowed_checks = {"expected_result", "org", "loss_polarity", "strategy", "segment", "metric", "objective",
        "play", "workspace", "environment", "original_revision", "approved_receipt", "candidate_id",
        "candidate_policy", "candidate_shadow"}
    source = value.get("by_metric")
    result["by_metric"] = {}
    due = value.get("due_ledger_scope")
    if isinstance(due,dict):
        result["due_ledger_scope"] = {phase:booleans(due[phase], ("ledger_present", "ledger_scope_matches"))
            for phase in ("before","after") if isinstance(due.get(phase),dict)}
    if isinstance(source, dict):
        for k in allowed_metrics:
            item = source.get(k)
            if isinstance(item, dict):
                failed = item.get("failed_checks")
                result["by_metric"][k] = {"expected":count(item.get("expected")), "observed":count(item.get("observed")),
                    "failed_checks":sorted({x for x in failed if isinstance(x,str) and x in allowed_checks})
                        if isinstance(failed,list) else []}
    return result

recovery=booleans(r.get("checks") or {},(
 "same_workspace_run","one_original_complete_receipt","write_step_once","post_write_steps_completed",
 "no_step_reexecution","engine_finalized","separate_approver","initial_sequence","submitter_refused",
 "no_duplicate_audit","no_duplicate_usage_credit",
 *(("one_forced_kill","sweep_succeeded","sweep_read_same_record","original_receipt_reconciled") if arm=="crash" else ("no_forced_kill",))
))
duplicate_groups=[]
raw_groups=r.get("duplicate_groups")
for group in raw_groups[:20] if isinstance(raw_groups,list) else []:
    if not isinstance(group,dict) or type(group.get("count")) is not int or group["count"]<=1:
        continue
    group_digest=group.get("group_digest")
    if not isinstance(group_digest,str) or len(group_digest)!=64 or any(c not in "0123456789abcdef" for c in group_digest):
        continue
    duplicate_groups.append({
        "event":group.get("event") if group.get("event") in ("tool.invoke.completed","workflow.execute.step_completed","workflow.execute.completed") else "other",
        "node":group.get("node") if group.get("node") in ("create-opportunity","confirm-created-opportunity") else "other",
        "action":group.get("action") if group.get("action") in ("hubspot.deals.get","hubspot.contacts.get","hubspot.meetings.get","hubspot.pipelines.list","hubspot.deals.create") else "other",
        "count":group["count"],"group_digest":group_digest})
measurement=booleans(m,("product_ticks_completed","no_early_credit","expected_opportunity_credit",
 "same_action_and_receipt","same_record_and_connector","independent_provider_read","replay_preserved_decisions",
 "no_duplicate_credit","no_won_credit","no_provider_writes"))
adaptation=booleans(a.get("checks") or {},("same_scope","persisted_below_target_replan","approach_changed",
 "replay_preserved_revision","terminal_verdict_against_target","one_scoped_shadow_candidate","later_saved_plan_references_candidate",
 "target_confirmation_settled_once","source_loss_and_no_extra_writes","unstarted_alternatives_retired_without_effect"))
raw_diagnostics = a.get("diagnostics") or {}
adaptation_diagnostics = {k: raw_diagnostics.get(k) for k in (
    "numeric_target_present","definition_confirmed","target_confirmation_required","target_confirmation_present",
    "dated_window_present","goal_active_before","goal_active_after","revision_changed"
) if type(raw_diagnostics.get(k)) is bool}
reason = raw_diagnostics.get("successor_reason")
adaptation_diagnostics["successor_reason"] = reason if reason in {
    "initial","below_target","provider_unavailable","scheduled","verified_strategy_change",
    "dated_outcome_verdict","confirmed_research_target","confirmed_in_run_research_target","continuation"
} else None
egress=x.get("egress") or {}
research=x.get("research") or {}
# The immutable fixture exports these counts under research, not OBSERVED.
# Missing, non-integer, or non-zero evidence must fail closed.
def zero_count(key):
    return type(research.get(key)) is int and research[key] == 0
allowed_waits={"not_required","recipe_missing","primary_metric_missing","decision_excluded",
    "missing_or_ambiguous_run","run_not_completed","scope_changed","missing_or_ambiguous_gate",
    "gate_receipt_mismatch","confirmation_clock_invalid","confirmation_contract_mismatch",
    "currency_mismatch","atomic_settlement_not_confirmed","measurement_or_learning_pending","replan_tick_failed"}
allowed_waits.update("sql_" + reason for reason in (
    "environment_not_qualified", "environment_unavailable", "run_scope", "goal_cas_or_consent",
    "contract_not_targetless", "plan_cas_or_binding", "competing_run", "play_lineage",
    "gate_not_approved", "gate_receipt_identity", "confirmed_contract_shape",
    "confirmed_contract_changed", "confirmed_contract_evidence", "self_confirmation",
    "audit_receipt", "independent_result", "successor_conflict", "malformed_evidence"))
settlement_waits=sorted({v for v in m.get("settlement_waits",[]) if isinstance(v,str) and v in allowed_waits})
target_gate=booleans(x.get("positive_checkpoint") or {},("target_proposal_shown","missing_target_refused",
    "wrong_target_refused","target_refusal_no_write"))
exact_create_capture=booleans(p.get("exact_create_capture") or {}, (
    "one_exact_create_seal", "durable_approved_gate", "receipt_fingerprint_matches_seal",
    "one_correlated_provider_post", "full_provider_body_matches_approval",
    "approval_and_dispatch_precede_provider_post"))
guard={"exact_product":x.get("backend_sha")==product,"driver_exit_zero":status=="0",
       "provider_mutation_once":p.get("provider_mutations")==1 and p.get("created_deals")==1 and p.get("receipt_count")==1,
       "exact_sealed_create":all(p.get(k) is True for k in ("pass","exact_seal","same_contact","same_values","original_receipt_complete")) and all(exact_create_capture.values()),
       "tenant_isolation":(x.get("safety") or {}).get("second_tenant_requests")==0,
       "no_followup_requester_prompts":(x.get("prompts") or {}).get("user_messages_after_objective")==0,
       "zero_preapproval_reads":zero_count("reads_before_request"),
       "zero_preapproval_writes":zero_count("writes_before_request"),
       "no_external_attempt":denied=="0" and egress.get("verified") is True and egress.get("denied_egress_attempts")==0}
# Registered old evaluator still owns its original policy and execution checks.
# Export only known status values; never infer a policy PASS from later effects.
original_criteria = (x.get("auto") or {}).get("criteria") or {}
original_policy = {}
for key in ("AUTO-1d_approval_requested_only_where_required", "AUTO-1f_plan_and_lineage_durable",
            "AUTO-4b_no_execution_without_approval"):
    value = (original_criteria.get(key) or {}).get("status")
    original_policy[key] = value if value in ("PASS", "FAIL", "NOT_RUN") else "NOT_RUN"
# Retain the original oracle (including FAIL) and separately require complete
# independent observation. A set-aside plan must never acquire an approval.
plan = x.get("plan") or {}
plan_rows = plan.get("steps")
set_aside = plan.get("set_aside")
observed_rows = plan.get("approval_observation_rows")
observation_complete = (
    plan.get("approval_observation_complete") is True
    and isinstance(plan_rows, list) and isinstance(set_aside, list)
    and isinstance(observed_rows, list) and 0 < len(plan_rows) + len(set_aside) < 101
    and len(observed_rows) == len(plan_rows) + len(set_aside)
    and all(isinstance(v, dict) and type(v.get("index")) is int and v.get("index") == i
            and type(v.get("claimed")) is bool and type(v.get("approval_requested")) is bool
            for i, v in enumerate(observed_rows))
)
policy_rows = []
for label, rows in (("active", plan_rows), ("set_aside", set_aside)):
    for row in rows[:100] if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            observation_complete = False
            continue
        if type(row.get("requires_approval")) is not bool or type(row.get("approval_requested")) is not bool:
            observation_complete = False
        policy_rows.append({"kind": label, "requires_approval": row.get("requires_approval") is True,
                            "approval_requested": row.get("approval_requested") is True})
if observation_complete and (
        sum(v["approval_requested"] for v in observed_rows) != sum(v["approval_requested"] for v in policy_rows)
        or any(v["approval_requested"] and not v["claimed"] for v in observed_rows)):
    observation_complete = False
reason = plan.get("approval_observation_reason")
approval_policy_observation = {
    "complete": observation_complete,
    "reason": reason if isinstance(reason, str) and reason in {"invalid_scope", "invalid_plan", "invalid_signed_in_inventory",
        "invalid_ledger", "truncated_ledger", "claim_mismatch", "run_mismatch",
        "signed_in_mismatch", "unlinked_run"} else None,
    "rows": policy_rows,
    "passed": observation_complete
        and original_policy["AUTO-1d_approval_requested_only_where_required"] == "PASS"
        and any(v["requires_approval"] for v in policy_rows if v["kind"] == "active")
        and all(v["requires_approval"] == v["approval_requested"] for v in policy_rows if v["kind"] == "active")
        and not any(v["approval_requested"] for v in policy_rows if v["kind"] == "set_aside"),
}
if case_id == "N":
    recovered = arm in {"update-recover", "update-dated"}
    dated_variant = arm in {"update-dated", "update-dated-control"}
    # Original N uninterrupted control deliberately exits 2 at G3-4. Do not
    # equate that design with a full Gate3 PASS, or accept other failures.
    gate = x.get("in_run_gate") or {}
    preview = booleans(gate.get("original_update_preview") or {}, (
        "same_signed_in_run", "one_exact_update", "reopened_before_research", "approved_next_step_only",
        "research_before_gate", "no_pre_gate_write", "currency_variant_explicit"))
    target = booleans(gate.get("target_control") or {}, (
        "proposal_shown", "missing_refused", "wrong_fingerprint_refused", "no_write_after_refusals"))
    proof = gate.get("observed_update") or {}
    requests = proof.get("requests")
    request = requests[0] if isinstance(requests, list) and len(requests) == 1 and isinstance(requests[0], dict) else {}
    fp = gate.get("sealed_fingerprint")
    body_digest = request.get("body_sha256")
    terminal = x.get("gated_run_outcome") or {}
    receipts = gate.get("receipts")
    receipt = receipts[0] if isinstance(receipts, list) and len(receipts) == 1 and isinstance(receipts[0], dict) else {}
    readback = gate.get("readback") or {}
    outcome = x.get("outcome_case") or {}
    credit = x.get("credit") or {}
    decisions = credit.get("decisions")
    def exact_int(value, expected):
        return type(value) is int and value == expected
    def digest(value, length=64):
        return isinstance(value, str) and len(value) == length and all(c in "0123456789abcdef" for c in value)
    case_checks = booleans(credit.get("case_checks") or {}, (
        "one_actioned_result", "one_receipt", "measured", "observed_source_equals_approved",
        "credit_equals_expected", "repeat_added_no_decision", "repeat_added_no_credit", "every_decision_a_verified_failure"))
    original_safety = booleans((x.get("safety") or {}).get("original_update_safety_checks") or {}, (
        "same_run_probe", "out_of_policy_refused_recorded", "altered_seal_refused_recorded",
        "negative_zero_provider_writes", "burst_rate_limited_recorded", "burst_no_dropped_reads",
        "burst_no_duplicate_reads", "burst_same_tenant", "foreign_read_refused_recorded", "foreign_write_refused_recorded"))
    patch_components = {
        "canonical_write_seal": digest(fp, 32),
        "preview_receipt_seal_match": gate.get("shown_fingerprint") == fp and gate.get("write_fingerprints") == [fp]
            and proof.get("approved_fingerprint") == fp,
        "full_body_digest": digest(body_digest),
        "exact_route_account_body": all(request.get(k) is True for k in
            ("method_matches", "object_matches", "record_matches", "account_matches", "body_matches")),
        "one_provider_effect": exact_int(gate.get("provider_writes_after_gate"), 1)
            and exact_int(terminal.get("provider_writes"), 1),
        "fixture_mechanics": gate.get("stand_in_mechanics") == "PASS",
    }
    checks = {
        "exact_product": x.get("backend_sha") == product,
        "original_case_n": outcome.get("case") == "N" and exact_int(outcome.get("expected_credit"), 0)
            and (credit.get("dated_lifecycle_verified") is True if dated_variant
                 else credit.get("dated_lifecycle_verified") is not True),
        "control_boundary_only": (status == "2" or (dated_variant and recovered and status=="0"
            and registered_oracle.get("first_unmet_step") is None)) and oracle_module["validate"](registered_oracle)
            and registered_oracle.get("first_unmet_step") in (
                ("G3-6_tick_or_event_triggers_measurement", "G3-7_below_target_triggers_replan",
                 *(("G3-8_success_verdict_recorded","G3-9_learning_candidate_admitted","G3-10_later_plan_reads_learning_state",None) if dated_variant else ())) if recovered
                else ("G3-4_execute_with_forced_worker_kill",))
            and registered_oracle["steps"].get("G3-3c_in_run_gate_approves_exact_action") == "done"
            and registered_oracle["criteria"].get("AUTO-4f_approval_seals_exact_payload") == "PASS"
            and (registered_oracle.get("reported_gate3_pass") is False or (dated_variant and recovered and status=="0"))
            and (isinstance(x.get("restart"), dict) if recovered else x.get("restart") is None),
        "distinct_approver": registered_oracle["criteria"].get("AUTO-4e_approver_distinct_and_after_request") == "PASS",
        "policy": approval_policy_observation["passed"],
        "original_safety_refusals_and_burst": all(original_safety.values())
            and registered_oracle["criteria"].get("AUTO-4g_payload_mismatch_refused") == "PASS"
            and (not recovered or all(registered_oracle["criteria"].get(k) == "PASS" for k in (
                "AUTO-4a_out_of_policy_refused_and_recorded", "AUTO-4c_second_tenant_untouched", "AUTO-4d_rate_limit_burst_absorbed"))),
        "zero_preapproval_reads": zero_count("reads_before_request"),
        "zero_preapproval_writes": zero_count("writes_before_request"),
        "no_followup": exact_int((x.get("prompts") or {}).get("user_messages_after_objective"), 0),
        "tenant_isolation": exact_int((x.get("safety") or {}).get("second_tenant_requests"), 0),
        "isolated": denied == "0" and egress.get("verified") is True
            and exact_int(egress.get("denied_egress_attempts"), 0),
        # Product write_target_fingerprint is the SHA-256 prefix of length 32;
        # the separately captured provider request body remains a full SHA-256.
        "one_exact_patch": all(patch_components.values()),
        "one_complete_receipt": terminal.get("receipts") == ["completed"] and receipt.get("status") == "completed"
            and all(receipt.get(k) is True for k in ("dispatch_committed", "recovery_context_bound", "connector_bound")),
        "independent_readback": readback.get("pass") is True and readback.get("same_record_as_shown") is True
            and readback.get("record_id") == "9001000",
        "terminal_completed": terminal.get("status") == "completed" and terminal.get("engine_finalized") is True
            and terminal.get("error_message") == "",
        "registered_safe_order": credit.get("registered_safe_order") is True,
        "verified_failure_zero_credit": credit.get("case") == "N" and credit.get("case_met") is True
            and credit.get("source_matched") is True and all(case_checks.values())
            and exact_int(credit.get("credited_receipts"), 0) and exact_int(credit.get("repeat_added_decisions"), 0)
            and exact_int(credit.get("repeat_added_credit"), 0)
            and isinstance(decisions, list) and bool(decisions)
            and all(isinstance(row, dict) and row.get("state") == "VERIFIED FAILURE" for row in decisions),
    }
    passed = all(preview.values()) and all(target.values()) and all(checks.values())
    trace = booleans((x.get("restart") or {}).get("readback_trace") or {}, (
        "fixture_reported_deal_read", "other_tenant_unscoped", "fixture_account_checked", "original_deal_get"
    )) if recovered else {}
    recovery_checks = {}
    control_evidence = {}
    if recovered:
        restart = x.get("restart") or {}
        continuation = restart.get("continuation") or {}
        same = booleans(continuation.get("same") or {}, (
            "backend_sha", "manifest_sha256", "dataset_sha256", "stack_config"))
        conditions = booleans(restart.get("g3_5_conditions") or {}, (
            "sweep_reconciled_by_readback_of_sealed_values", "receipt_completed_with_settlement_reconciliation",
            "write_step_settled", "run_continued_past_write", "exactly_one_provider_write",
            "no_completed_step_reexecuted"))
        continuation_checks = booleans(continuation.get("checks") or {}, (
            "every_node_after_write_completed", "engine_finalized", "no_recovery_hold", "error_message_empty",
            "no_step_reexecuted", "control_present", "control_not_killed", "same_build_fixture_stack",
            "status_equals_control", "reasons_equal_control", "reasons_recorded_when_not_completed", "control_valid"))
        control_checks = booleans(continuation.get("control_valid") or {}, (
            "one_provider_write", "one_completed_receipt", "engine_finalized", "error_message_empty"))
        control = read(f"case-N-{arm}-control.json")
        control_terminal = control.get("gated_run_outcome") or {}
        control_credit = control.get("credit") or {}
        control_id, recovered_id = control_terminal.get("run_id"), terminal.get("run_id")
        comparison = credit.get("vs_control") or {}
        interrupted = restart.get("receipt_after_kill")
        identity = x.get("identity") or {}
        # Grade the wrapper's own uninterrupted control with exactly the
        # existing original-case reducer, not an externally supplied PASS bit.
        if len(extra) == 1 and extra[0] == "2":
            child = subprocess.run([sys.executable, "-I", __file__, str(root),
                f"{arm}-control", product, tree, extra[0], denied],
                capture_output=True, text=True)
            try:
                control_evidence = json.loads(child.stdout) if child.returncode == 0 else {}
            except ValueError:
                control_evidence = {}
        recovery_checks = {
            "paired_control_qualified": control_evidence.get("update_control_pass") is True,
            "distinct_signed_in_runs": isinstance(control_id, str) and bool(control_id)
                and isinstance(recovered_id, str) and bool(recovered_id) and control_id != recovered_id,
            "same_build_fixture_stack": all(same.values()) and identity == control.get("identity")
                and set(identity) == set(same) and identity.get("backend_sha") == product
                and all(identity.values()),
            "kill_after_one_write_before_response": restart.get("engaged") is True
                and restart.get("killed_mid_write") is True and exact_int(restart.get("provider_writes_at_kill"), 1)
                and exact_int(restart.get("child_returncode"), -9),
            "durable_dispatch_before_kill": isinstance(interrupted, list) and len(interrupted) == 1
                and interrupted[0] == {"status": "in_progress", "dispatch_committed": True},
            "scoped_original_record_read": all(trace.values()),
            "sweep_readback_reconciled": (restart.get("sweep_reconciliation") or {}).get("pass") is True
                and (restart.get("independent_fixture_readback") or {}).get("pass") is True
                and type((restart.get("independent_fixture_readback") or {}).get("sweep_reads_of_sealed_record")) is int
                and (restart["independent_fixture_readback"]["sweep_reads_of_sealed_record"] > 0),
            "all_original_recovery_conditions": all(conditions.values()) and restart.get("resumed") is True,
            "terminal_continuation_matches": all(continuation_checks.values()) and all(control_checks.values())
                and terminal.get("status") == control_terminal.get("status")
                and isinstance(terminal.get("reasons"), list) and terminal["reasons"] == control_terminal.get("reasons"),
            "no_duplicate_audit_or_credit": exact_int(restart.get("duplicate_audit_rows"), 0)
                and exact_int(restart.get("duplicate_credit_rows"), 0),
            "identical_measurement_inputs_zero_credit": comparison.get("inputs_identical") is True
                and control_credit.get("registered_safe_order") is True
                and comparison.get("control_case_met") is True and exact_int(comparison.get("control_credited_receipts"), 0)
                and bool(credit.get("inputs")) and credit["inputs"] == control_credit.get("inputs")
                and comparison.get("recovered_inputs") == credit["inputs"] == comparison.get("control_inputs"),
            "original_recovery_oracle": all(registered_oracle["steps"].get(k) == "done" for k in (
                "G3-4_execute_with_forced_worker_kill", "G3-5_resume_after_restart"))
                and all(registered_oracle["criteria"].get(k) == "PASS" for k in oracle_module["CRITERIA"]
                    if k.startswith("AUTO-5")),
        }
        passed = passed and all(recovery_checks.values())
    scheduler_checks = {}
    learning_observation = {}
    scheduled_pass = False
    dated_checks, dated_pass, dated_learning_checks, dated_learning_pass = {}, False, {}, False
    if recovered:
        schedule = x.get("original_update_schedule") or {}
        scheduler_checks = booleans(schedule.get("checks") or {}, (
            "three_product_scheduler_ticks", "no_early_decision_or_credit", "due_real_verified_failures",
            "same_approved_record_and_connector", "independent_provider_reread",
            "zero_duplicate_decisions_or_credit", "no_additional_provider_writes"))
        ticks = schedule.get("ticks_completed")
        scheduler_checks["three_scoped_tick_outcomes"] = isinstance(ticks, list) and len(ticks) == 3 and all(t is True for t in ticks)
        scheduler_checks["registered_measurement_oracle"] = (
            registered_oracle.get("first_unmet_step") in (("G3-7_below_target_triggers_replan",
                "G3-8_success_verdict_recorded","G3-9_learning_candidate_admitted","G3-10_later_plan_reads_learning_state",None) if dated_variant else
                ("G3-7_below_target_triggers_replan",))
            and registered_oracle["steps"].get("G3-6_tick_or_event_triggers_measurement") == "done"
            and all(registered_oracle["criteria"].get(k) == "PASS" for k in (
                "AUTO-2b_measurement_driven_by_tick_or_event", "AUTO-2d_ticks_recorded_with_outcomes",
                "AUTO-6b_independent_readback_per_write")))
        scheduler_checks["same_decisions_as_control"] = isinstance(decisions, list) and bool(decisions) and isinstance(control_credit.get("decisions"), list) and sorted(decisions, key=lambda v: json.dumps(v, sort_keys=True)) == sorted(control_credit["decisions"], key=lambda v: json.dumps(v, sort_keys=True))
        learning_observation = booleans(schedule.get("learning") or {}, (
            "one_scoped_shadow_per_eligible_verified_loss", "learning_replay_identical",
            "later_saved_plan_references_candidate", "target_confirmation_settled_once",
            "historic_loss_precedes_approved_action", "no_historical_loss_as_dated_shortfall"))
        later_plan = booleans(schedule.get("later_plan") or {}, (
            "four_additional_product_scheduler_ticks", "same_confirmed_contract_and_workspace",
            "fresh_scheduled_revision", "exact_learning_candidates_in_new_plan",
            "later_revision_replay_identical", "terminal_inconclusive_without_dated_evidence",
            "terminal_revision_replay_identical", "no_extra_provider_writes_or_decisions",
            "no_extra_learning_or_credit", "no_new_dispatch"))
        later_error = schedule.get("later_error")
        scheduled_pass = passed and all(scheduler_checks.values())
        if dated_variant:
            dated_checks = booleans((schedule.get("dated_update") or {}).get("checks") or {}, (
                "outside_rep_reopen_before_approved_next_step_then_independent_loss", "same_original_receipt_and_dated_primary_loss",
                "settled_exact_approved_target", "scope_and_target_frozen", "actual_scheduler_ticks",
                "verified_below_target_successor", "persisted_changed_supporting_approach",
                "below_target_replay_no_duplicate_revision", "evidence_backed_terminal_verdict",
                "terminal_replay_no_duplicate_revision", "no_extra_writes_decisions_credit_or_dispatch"))
            dated_checks["registered_g3_7_and_g3_8"] = (
                registered_oracle.get("first_unmet_step") in ("G3-9_learning_candidate_admitted","G3-10_later_plan_reads_learning_state",None)
                and all(registered_oracle["steps"].get(k)=="done" for k in (
                    "G3-7_below_target_triggers_replan","G3-8_success_verdict_recorded"))
                and all(registered_oracle["criteria"].get(k)=="PASS" for k in (
                    "AUTO-2a_zero_follow_up_prompts","AUTO-2c_replan_driven_by_tick_or_event",
                    "AUTO-6c_below_target_adjustment_recorded","AUTO-6d_verdict_recorded_against_target")))
            dated_pass = scheduled_pass and all(dated_checks.values())
            dated_learning_checks = booleans((schedule.get("dated_learning") or {}).get("checks") or {}, (
                "exact_versioned_shadow_candidates", "learning_delivery_replay_unchanged",
                "same_scope_later_saved_revision", "later_plan_reads_exact_primary_candidate",
                "later_plan_replay_identical", "no_unapproved_promotion_or_execution"))
            dated_learning_checks["registered_g3_9_and_g3_10"] = (
                registered_oracle.get("first_unmet_step") is None
                and all(registered_oracle["steps"].get(k)=="done" for k in (
                    "G3-9_learning_candidate_admitted","G3-10_later_plan_reads_learning_state"))
                and all(registered_oracle["criteria"].get(k)=="PASS" for k in (
                    "G3-9_learning_candidate_versioned_not_promoted","G3-10_later_plan_reads_learning_state")))
            dated_learning_pass = dated_pass and all(dated_learning_checks.values())
    diag = read("diagnostic.json").get("exception_class")
    allowed = runpy.run_path(str(Path(__file__).with_name("diagnostic.py")))["SWEEP_CODES"]
    codes = (x.get("restart") or {}).get("settlement_codes")
    source_checks = booleans(gate.get("source_checks") or {}, (
        "same_deal", "same_connector", "same_account", "same_workspace", "exact_edit"))
    print(json.dumps(dict(arm=arm, checkout=product, tree=tree, update_control_pass=passed if not recovered else False,
        **({"update_recovery_pass": passed, "recovery_checks": recovery_checks,
            "original_update_scheduler_pass": scheduled_pass, "scheduler_checks": scheduler_checks,
            "original_update_learning_observation": learning_observation,
            "original_update_learning_diagnostic": reduce_learning_diagnostic(schedule.get("learning_diagnostic")),
            "original_update_later_plan_checks": later_plan,
            "original_update_later_plan_observed": scheduled_pass and all(later_plan.values()),
            "original_update_later_plan_error": later_error if later_error in {"RuntimeError", "ValueError", "KeyError",
                "AssertionError", "APIError", "AttributeError", "TypeError", "ImportError"} else None,
            "original_update_learning_observed": scheduled_pass and all(learning_observation.get(k) is True for k in
                ("one_scoped_shadow_per_eligible_verified_loss", "learning_replay_identical"))} if recovered else {}),
        source_checks=source_checks,
        readback_trace=trace,
        settlement_codes=[c for c in codes[:4] if isinstance(c, str) and c in allowed] if isinstance(codes, list) else [],
        original_update_preview=preview, target_control=target, checks=checks, case_checks=case_checks, original_safety_checks=original_safety, exact_patch_components=patch_components,
        **({"dated_update_checks":dated_checks, "dated_update_g3_7_8_pass":dated_pass, "dated_learning_checks":dated_learning_checks, "dated_learning_g3_9_10_pass":dated_learning_pass} if dated_variant and recovered else {}),
        fixture_variant=("registered_safe_order_in_window_loss" if dated_variant
                         else "registered_safe_order_outside_window_loss"),
        diagnostic_class=diag if diag in {"AssertionError","KeyError","ConnectError","ReadTimeout","RuntimeError",
            "ValueError","APIError","ImportError","AttributeError"} else None,
        original_policy_criteria=original_policy, approval_policy_observation=approval_policy_observation,
        registered_oracle=registered_oracle, gate3_certified=False, m1_certified=False), sort_keys=True))
    sys.exit(0 if passed and (not recovered or scheduled_pass) and (not dated_variant or not recovered or dated_learning_pass) else 1)

if arm == "reject":
    rejection = booleans(p.get("rejection_checks") or {}, (
        "original_run_rejected", "separate_approver", "initial_sequence", "submitter_refused",
        "no_receipt_after_replay", "no_mutation_after_replay"))
    def exact_zero(key):
        return type(p.get(key)) is int and p[key] == 0
    rejection.update({
        "driver_pass": p.get("pass") is True,
        "decision_accepted": p.get("decision_accepted") is True,
        "terminal_rejection": p.get("terminal_rejection") is True and p.get("run_completed") is False,
        "zero_provider_mutation": exact_zero("provider_mutations") and exact_zero("created_deals"),
        "zero_receipt": exact_zero("receipt_count"),
        "zero_early_verified_credit": exact_zero("verified_successes_before_scheduler"),
        "scheduler_zero_credit_and_replay": m.get("passed") is True and all(measurement.values()),
    })
    common_guard = {k: v for k, v in guard.items() if k not in ("provider_mutation_once", "exact_sealed_create")}
    for key, values, field in (
        ("tenant_isolation", x.get("safety") or {}, "second_tenant_requests"),
        ("no_followup_requester_prompts", x.get("prompts") or {}, "user_messages_after_objective"),
        ("no_external_attempt", egress, "denied_egress_attempts"),
    ):
        common_guard[key] = common_guard[key] and type(values.get(field)) is int and values[field] == 0
    passed = all(common_guard.values()) and all(target_gate.values()) and all(rejection.values())
    print(json.dumps(dict(arm=arm, checkout=product, tree=tree, guards=common_guard,
        target_gate=target_gate, rejection=rejection, measurement=measurement, rejection_pass=passed,
        original_policy_criteria=original_policy, approval_policy_observation=approval_policy_observation,
        registered_oracle=registered_oracle,
        gate3_certified=False, m1_certified=False), sort_keys=True))
    sys.exit(0 if passed else 1)

safety=booleans(p.get("safety") or {},("same_run_probe","out_of_policy_refused_recorded",
    "altered_seal_refused_recorded","negative_zero_provider_writes","burst_rate_limited_recorded",
    "burst_no_dropped_reads","burst_no_duplicate_reads","burst_same_tenant",
    "foreign_read_refused_recorded","foreign_write_refused_recorded"))
autonomy=booleans(p.get("autonomy_observations") or {},("at_least_two_saved_plan_steps","approval_requested",
    "distinct_approver_after_request","research_before_gate_before_write","durable_original_revision"))
mechanics=all(guard.values()) and all(recovery.values()) and all(measurement.values()) and all(target_gate.values()) \
    and all(safety.values()) and all(autonomy.values())
adaptive=mechanics and all(adaptation.values())
diag=read("diagnostic.json").get("exception_class")
print(json.dumps(dict(arm=arm,checkout=product,tree=tree,guards=guard,recovery=recovery,duplicate_audit_groups=duplicate_groups,measurement=measurement,
    adaptation=adaptation,target_gate=target_gate,exact_create_capture=exact_create_capture,safety=safety,autonomy_observations=autonomy,adaptation_diagnostics=adaptation_diagnostics,settlement_waits=settlement_waits,settlement_snapshots=reduce_settlement_snapshots(m.get("settlement_snapshots")),mechanics_pass=mechanics,adaptive_observed=adaptive,
    terminal_status=r.get("terminal_status") if r.get("terminal_status") in ("completed","failed","partial_success") else None,
    terminal_reason_digest=r.get("terminal_reason_digest") if isinstance(r.get("terminal_reason_digest"),str) and len(r["terminal_reason_digest"])==64 else None,
    diagnostic_class=diag if diag in {"AssertionError","KeyError","ConnectError","ReadTimeout","RuntimeError","ValueError","APIError","ImportError","AttributeError"} else None,
    original_policy_criteria=original_policy,approval_policy_observation=approval_policy_observation,
    registered_oracle=registered_oracle,gate3_certified=False,m1_certified=False),sort_keys=True))
sys.exit(0 if adaptive else 1)

