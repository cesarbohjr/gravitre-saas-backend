"""Compare four registered disposable journeys plus explicit rejection without claiming M1 certification."""
import hashlib
import json
import sys
import re
from pathlib import Path
import runpy
import os

oracle = runpy.run_path(str(Path(__file__).with_name("registered_oracle.py")))
connector = runpy.run_path(str(Path(__file__).with_name("connector_evidence.py")))

limited = sys.argv[1:2] == ["--freshservice-create-only"]
if limited:
    del sys.argv[1]
if (len(sys.argv) != 6
        or any(not re.fullmatch(r"[a-f0-9]{40}", value) for value in sys.argv[2:5])
        or not re.fullmatch(r"[a-f0-9]{64}", sys.argv[5])):
    raise SystemExit("Exact development commit, tree, migration tree and inventory digest required")
root = Path(sys.argv[1])
commit, tree, migration_tree, inventory_hash = sys.argv[2:]
expected_run_id = os.environ.get("GITHUB_RUN_ID", "")
result_digests = {}

def read(name):
    try:
        raw = (root / name / "result.json").read_bytes()
        x = json.loads(raw)
        result_digests[name] = hashlib.sha256(raw).hexdigest()
        return x if isinstance(x, dict) else {}
    except (OSError, ValueError):
        return {}

def migration_matches(name):
    try:
        directory = root / name
        return (
            (directory / "migration-tree.txt").read_text().strip()
            == f"040000 tree {migration_tree}\tsupabase/migrations"
            and hashlib.sha256((directory / "migration-inventory.txt").read_bytes()).hexdigest()
            == inventory_hash
        )
    except (OSError, ValueError):
        return False

def action_identity(name):
    try:
        directory = root / name
        run = (directory / "actions-run-id.txt").read_text().strip()
        attempt = (directory / "actions-run-attempt.txt").read_text().strip()
        if run == expected_run_id and re.fullmatch(r"[1-9][0-9]{0,19}", run) and re.fullmatch(r"[1-9][0-9]{0,9}", attempt):
            return {"run_id": run, "attempt": int(attempt)}
    except (OSError, ValueError):
        pass
    return None


def stack_proof(name, identity):
    """Accept only a pin- and run-bound proof, observed before and after the journey."""
    if identity is None:
        return None
    try:
        proof = json.loads((root / name / "stack-proof.json").read_text())
        initial = json.loads((root / name / "stack-proof-start.json").read_text())
    except (OSError, ValueError):
        return None
    fields = {"schema", "candidate", "tree", "artifact", "run_id", "attempt",
              "container_digest", "cluster_digest"}
    if (not isinstance(proof, dict) or not isinstance(initial, dict) or initial != proof or set(proof) != fields
            or type(initial.get("schema")) is not int or type(initial.get("attempt")) is not int
            or type(proof.get("schema")) is not int or proof["schema"] != 1
            or proof["candidate"] != commit or proof["tree"] != tree or proof["artifact"] != name
            or proof["run_id"] != identity["run_id"] or type(proof["attempt"]) is not int
            or proof["attempt"] != identity["attempt"]
            or any(not isinstance(proof[key], str) or not re.fullmatch(r"[0-9a-f]{64}", proof[key])
                   for key in ("container_digest", "cluster_digest"))
            or proof["container_digest"] == proof["cluster_digest"]):
        return None
    return proof


EXACT_CREATE_KEYS = {
    "one_exact_create_seal", "durable_approved_gate", "receipt_fingerprint_matches_seal",
    "one_correlated_provider_post", "full_provider_body_matches_approval",
    "approval_and_dispatch_precede_provider_post",
}


def exact_create_evidence(result):
    proof = result.get("exact_create_capture")
    guard = result.get("guards")
    return (isinstance(proof, dict) and set(proof) == EXACT_CREATE_KEYS
            and all(proof[key] is True for key in EXACT_CREATE_KEYS)
            and isinstance(guard, dict) and guard.get("exact_sealed_create") is True)


s2_names = ("m1-unattended-approve", "m1-unattended-crash")
a, b = map(read, s2_names)
checks = {
    "both_pins_exact": all(v.get("checkout") == commit and v.get("tree") == tree for v in (a, b)),
    "both_migration_inventories_exact": all(migration_matches(name) for name in s2_names),
    "distinct_arms": a.get("arm") == "approve" and b.get("arm") == "crash",
    "both_exact_create_captures": all(exact_create_evidence(v) for v in (a, b)),
    "uninterrupted_control_mechanics": a.get("mechanics_pass") is True,
    "forced_restart_mechanics": b.get("mechanics_pass") is True,
    "same_terminal_status": a.get("terminal_status") == b.get("terminal_status") == "completed",
    "same_terminal_reasons": bool(a.get("terminal_reason_digest") and a.get("terminal_reason_digest") == b.get("terminal_reason_digest")),
    "adaptive_observed_in_control_journey": a.get("adaptive_observed") is True,
    "adaptive_observed_in_recovered_journey": b.get("adaptive_observed") is True,
}
scenarios = ("clean", "restart_reinstall")
s1_names = tuple(f"m1-signed-in-{scenario}" for scenario in scenarios)
s1 = tuple(map(read, s1_names))
s1_checks = {
    "both_pins_exact": all(v.get("candidate") == commit and v.get("tree") == tree for v in s1),
    "both_migration_inventories_exact": all(migration_matches(name) for name in s1_names)
        and all(v.get("migration_tree") == migration_tree
                and v.get("migration_inventory_sha256") == inventory_hash for v in s1),
    "distinct_scenarios": all(v.get("scenario") == scenario for v, scenario in zip(s1, scenarios)),
    "freshservice_clean": s1[0].get("scenario_pass") is True,
    "freshservice_restart_reinstall": s1[1].get("scenario_pass") is True,
    "isolated_no_egress": all(type(v.get("denied_egress_attempts")) is int
                             and v["denied_egress_attempts"] == 0 for v in s1),
}
reject_name = "m1-unattended-reject"
reject = read(reject_name)
reject_checks = {
    "pin_exact": reject.get("checkout") == commit and reject.get("tree") == tree,
    "migration_inventory_exact": migration_matches(reject_name),
    "distinct_arm": reject.get("arm") == "reject",
    "zero_write_receipt_credit_rejection": reject.get("rejection_pass") is True,
}
policy_checks = {
    arm: (v.get("approval_policy_observation") or {}).get("passed") is True
        and (v.get("original_policy_criteria") or {}).get("AUTO-1d_approval_requested_only_where_required") == "PASS"
    for arm, v in (("approve", a), ("crash", b), ("reject", reject))
}
# Require complete transport of the registered oracle, independently of the
# mechanics booleans. Retain explicit FAIL/NOT_RUN and do not turn a control
# or a deliberately rejected arm into a full positive Gate 3 verdict.
reports = {arm: v.get("registered_oracle") for arm, v in (("approve", a), ("crash", b), ("reject", reject))}
oracle_checks = {
    arm: oracle["validate"](reports[arm])
    and isinstance(v.get("original_policy_criteria"), dict)
    and all(reports[arm]["criteria"][key] == v["original_policy_criteria"].get(key) for key in (
        "AUTO-1d_approval_requested_only_where_required", "AUTO-1f_plan_and_lineage_durable",
        "AUTO-4b_no_execution_without_approval"))
    for arm, v in (("approve", a), ("crash", b), ("reject", reject))
}
oracle_summary = {arm: oracle["summarize"](report) for arm, report in reports.items()}
update_name = "m1-unattended-update-approve"
update = read(update_name)
update_report = update.get("registered_oracle")
# The reducer's independent predicate groups must all be present and true.
# A lone update_control_pass field is not sufficient.
UPDATE_CONTROL_GROUPS = {
    "original_update_preview": {"same_signed_in_run", "one_exact_update", "reopened_before_research",
        "approved_next_step_only", "research_before_gate", "no_pre_gate_write", "currency_variant_explicit"},
    "target_control": {"proposal_shown", "missing_refused", "wrong_fingerprint_refused", "no_write_after_refusals"},
    "checks": {"exact_product", "original_case_n", "control_boundary_only", "distinct_approver",
        "policy", "original_safety_refusals_and_burst", "zero_preapproval_reads", "zero_preapproval_writes", "no_followup", "tenant_isolation",
        "isolated", "one_exact_patch", "one_complete_receipt", "independent_readback", "terminal_completed",
        "registered_safe_order", "verified_failure_zero_credit"},
    "exact_patch_components": {"canonical_write_seal", "preview_receipt_seal_match", "full_body_digest",
        "exact_route_account_body", "one_provider_effect", "fixture_mechanics"},
    "original_safety_checks": {"same_run_probe", "out_of_policy_refused_recorded", "altered_seal_refused_recorded",
        "negative_zero_provider_writes", "burst_rate_limited_recorded", "burst_no_dropped_reads",
        "burst_no_duplicate_reads", "burst_same_tenant", "foreign_read_refused_recorded", "foreign_write_refused_recorded"},
    "case_checks": {"one_actioned_result", "one_receipt", "measured", "observed_source_equals_approved",
        "credit_equals_expected", "repeat_added_no_decision", "repeat_added_no_credit", "every_decision_a_verified_failure"},
}
def exact_update_groups(result):
    return all(isinstance(result.get(group), dict) and set(result[group]) == keys
               and all(result[group][key] is True for key in keys)
               for group, keys in UPDATE_CONTROL_GROUPS.items())
update_checks = {
    "pin_exact": update.get("checkout") == commit and update.get("tree") == tree,
    "migration_inventory_exact": migration_matches(update_name),
    "original_control_arm": update.get("arm") == "update-approve",
    "original_control_mechanics": update.get("update_control_pass") is True and exact_update_groups(update)
        and update.get("fixture_variant") == "registered_safe_order_outside_window_loss",
    "original_update_gate": oracle["validate"](update_report)
        and update_report["steps"]["G3-3c_in_run_gate_approves_exact_action"] == "done"
        and update_report["criteria"]["AUTO-4f_approval_seals_exact_payload"] == "PASS"
        and update_report["first_unmet_step"] == "G3-4_execute_with_forced_worker_kill"
        and update_report["reported_gate3_pass"] is False,
}
recovery_name = "m1-unattended-update-recover"
recovered = read(recovery_name)
recovered_report = recovered.get("registered_oracle")
RECOVERY_KEYS = {"paired_control_qualified", "distinct_signed_in_runs", "same_build_fixture_stack",
    "kill_after_one_write_before_response", "durable_dispatch_before_kill", "scoped_original_record_read",
    "sweep_readback_reconciled",
    "all_original_recovery_conditions", "terminal_continuation_matches", "no_duplicate_audit_or_credit",
    "identical_measurement_inputs_zero_credit", "original_recovery_oracle"}
recovery_group = recovered.get("recovery_checks")
recovery_checks = {
    "pin_exact": recovered.get("checkout") == commit and recovered.get("tree") == tree,
    "migration_inventory_exact": migration_matches(recovery_name),
    "original_recovery_arm": recovered.get("arm") == "update-recover",
    "original_recovery_mechanics": recovered.get("update_recovery_pass") is True
        and recovered.get("update_control_pass") is False and exact_update_groups(recovered)
        and recovered.get("fixture_variant") == "registered_safe_order_outside_window_loss"
        and isinstance(recovery_group, dict) and set(recovery_group) == RECOVERY_KEYS
        and all(recovery_group[key] is True for key in RECOVERY_KEYS),
    "original_recovery_gate": oracle["validate"](recovered_report)
        and all(recovered_report["steps"][k] == "done" for k in oracle["STEPS"][:7])
        and recovered_report["first_unmet_step"] in ("G3-6_tick_or_event_triggers_measurement", "G3-7_below_target_triggers_replan")
        and all(recovered_report["criteria"][k] == "PASS" for k in oracle["CRITERIA"]
                if k.startswith("AUTO-5") or k == "AUTO-4f_approval_seals_exact_payload")
        and recovered_report["reported_gate3_pass"] is False,
}
SCHEDULER_KEYS = {"three_product_scheduler_ticks", "no_early_decision_or_credit", "due_real_verified_failures",
    "same_approved_record_and_connector", "independent_provider_reread", "zero_duplicate_decisions_or_credit",
    "no_additional_provider_writes", "three_scoped_tick_outcomes", "registered_measurement_oracle", "same_decisions_as_control"}
scheduler_group = recovered.get("scheduler_checks")
scheduler_checks = {
    "original_measurement_observations": recovered.get("original_update_scheduler_pass") is True
        and isinstance(scheduler_group, dict) and set(scheduler_group) == SCHEDULER_KEYS
        and all(scheduler_group[key] is True for key in SCHEDULER_KEYS),
    "original_measurement_gate": oracle["validate"](recovered_report)
        and all(recovered_report["steps"][k] == "done" for k in oracle["STEPS"][:8])
        and recovered_report["first_unmet_step"] == "G3-7_below_target_triggers_replan"
        and all(recovered_report["criteria"][k] == "PASS" for k in (
            "AUTO-2b_measurement_driven_by_tick_or_event", "AUTO-2d_ticks_recorded_with_outcomes",
            "AUTO-6b_independent_readback_per_write")),
}
LEARNING_KEYS = {"one_scoped_shadow_per_eligible_verified_loss", "learning_replay_identical",
    "later_saved_plan_references_candidate", "target_confirmation_settled_once",
    "historic_loss_precedes_approved_action", "no_historical_loss_as_dated_shortfall"}
learning_group = recovered.get("original_update_learning_observation")
learning_checks = {
    "scoped_shadow_and_replay": recovered.get("original_update_learning_observed") is True
        and isinstance(learning_group, dict) and set(learning_group) == LEARNING_KEYS
        and all(type(v) is bool for v in learning_group.values())
        and all(learning_group.get(k) is True for k in (
            "one_scoped_shadow_per_eligible_verified_loss", "learning_replay_identical")),
    "historical_loss_not_falsely_counted_as_shortfall": isinstance(learning_group, dict)
        and learning_group.get("historic_loss_precedes_approved_action") is True
        and learning_group.get("no_historical_loss_as_dated_shortfall") is True,
}
LATER_PLAN_KEYS = {"four_additional_product_scheduler_ticks", "same_confirmed_contract_and_workspace",
    "fresh_scheduled_revision", "exact_learning_candidates_in_new_plan", "later_revision_replay_identical",
    "terminal_inconclusive_without_dated_evidence", "terminal_revision_replay_identical",
    "no_extra_provider_writes_or_decisions", "no_extra_learning_or_credit", "no_new_dispatch"}
later_group = recovered.get("original_update_later_plan_checks")
later_checks = {
    "fresh_same_scope_plan_reads_exact_learning_and_replay": recovered.get("original_update_later_plan_observed") is True
        and isinstance(later_group, dict) and set(later_group) == LATER_PLAN_KEYS
        and all(later_group[k] is True for k in LATER_PLAN_KEYS),
}
DATED_KEYS = {"outside_rep_reopen_before_approved_next_step_then_independent_loss", "same_original_receipt_and_dated_primary_loss",
    "settled_exact_approved_target", "scope_and_target_frozen", "actual_scheduler_ticks",
    "verified_below_target_successor", "persisted_changed_supporting_approach", "below_target_replay_no_duplicate_revision",
    "evidence_backed_terminal_verdict", "terminal_replay_no_duplicate_revision",
    "no_extra_writes_decisions_credit_or_dispatch", "registered_g3_7_and_g3_8"}
dated_name = "m1-unattended-update-dated"
dated = read(dated_name)
dated_report = dated.get("registered_oracle")
dated_group = dated.get("dated_update_checks")
def exact_true_group(value, keys):
    return isinstance(value,dict) and set(value)==keys and all(value[k] is True for k in keys)
dated_checks = {
    "exact_candidate_and_separate_variant": dated.get("checkout")==commit and dated.get("tree")==tree
        and dated.get("arm")=="update-dated"
        and dated.get("fixture_variant")=="registered_safe_order_in_window_loss"
        and migration_matches(dated_name),
    "same_signed_in_update_recovered_and_measured": dated.get("update_recovery_pass") is True
        and exact_update_groups(dated) and exact_true_group(dated.get("recovery_checks"),RECOVERY_KEYS)
        and dated.get("original_update_scheduler_pass") is True
        and exact_true_group(dated.get("scheduler_checks"),SCHEDULER_KEYS),
    "actual_dated_adaptation_and_verdict": dated.get("dated_update_g3_7_8_pass") is True
        and exact_true_group(dated_group,DATED_KEYS),
    "registered_original_g3_7_8_oracle": oracle["validate"](dated_report)
        and dated_report.get("first_unmet_step") in ("G3-9_learning_candidate_admitted","G3-10_later_plan_reads_learning_state",None)
        and all(dated_report["steps"].get(k)=="done" for k in oracle["STEPS"][:10])
        and all(dated_report["criteria"].get(k)=="PASS" for k in (
            "AUTO-2a_zero_follow_up_prompts","AUTO-2c_replan_driven_by_tick_or_event",
            "AUTO-6c_below_target_adjustment_recorded","AUTO-6d_verdict_recorded_against_target"))
        and type(dated_report.get("reported_gate3_pass")) is bool,
}
actions_runs = {name: action_identity(name) for name in (*s2_names, *s1_names, reject_name, update_name, recovery_name)}
actions_run_exact = all(identity is not None for identity in actions_runs.values())
stack_proofs = {name: stack_proof(name, identity) for name, identity in actions_runs.items()}
paired = runpy.run_path(str(Path(__file__).with_name("paired_create.py")))
try:
    create_digest = paired["verify"](b, stack_proofs[s2_names[1]], commit, tree,
                                     expected_run_id, os.environ.get("GITHUB_RUN_ATTEMPT", ""))
except (KeyError, TypeError, ValueError, AttributeError):
    # Preserve the registered oracle and other diagnostics when the pair is invalid.
    create_digest = None
stack_proof_checks = {name: proof is not None for name, proof in stack_proofs.items()}
# A different container backed by the same cloned/reused database is not
# sufficient evidence of separate fresh disposable clusters.
distinct_stacks = all(stack_proof_checks.values()) and all(
    len({proof[key] for proof in stack_proofs.values()}) == len(stack_proofs)
    for key in ("container_digest", "cluster_digest"))

dated_identity = action_identity(dated_name)
dated_stack = stack_proof(dated_name,dated_identity)
dated_checks["distinct_same_run_disposable_stack"] = bool(dated_stack and distinct_stacks and all(
    dated_stack[key] not in {p[key] for p in stack_proofs.values()} for key in ("container_digest","cluster_digest")))
dated_pass = all(dated_checks.values())
dated_learning_keys = {"exact_versioned_shadow_candidates","learning_delivery_replay_unchanged",
    "same_scope_later_saved_revision","later_plan_reads_exact_primary_candidate","later_plan_replay_identical",
    "no_unapproved_promotion_or_execution","registered_g3_9_and_g3_10"}
dated_learning_group = dated.get("dated_learning_checks")
dated_learning_checks = {
    "all_dated_g3_7_8":dated_pass,
    "actual_shadow_and_later_plan":dated.get("dated_learning_g3_9_10_pass") is True
        and exact_true_group(dated_learning_group,dated_learning_keys),
    "registered_g3_9_10_oracle":oracle["validate"](dated_report) and dated_report.get("first_unmet_step") is None
        and all(dated_report["steps"].get(k)=="done" for k in oracle["STEPS"])
        and all(dated_report["criteria"].get(k)=="PASS" for k in (
            "G3-9_learning_candidate_versioned_not_promoted","G3-10_later_plan_reads_learning_state")),
}
dated_learning_pass = all(dated_learning_checks.values())
# Do not let a green adaptation/learning observer conceal a failed or missing
# earlier invariant on this same unattended arm. AUTO-3 is cross-journey
# architecture evidence and remains independently unverified here.
dated_oracle_valid = oracle["validate"](dated_report)
dated_auto = oracle["summarize"](dated_report)
dated_unattended_checks = {
    "registered_oracle_exact": dated_oracle_valid,
    "all_nonconnector_auto_criteria": dated_oracle_valid and all(
        dated_report["criteria"][key] == "PASS" for key in oracle["CRITERIA"]
        if key.startswith(("AUTO-1", "AUTO-2", "AUTO-4", "AUTO-5", "AUTO-6"))
        and key != oracle["SUPERSEDED"]),
    "no_reported_connector_failure": dated_oracle_valid and all(
        dated_report["criteria"][key] != "FAIL" for key in oracle["CRITERIA"]
        if key.startswith("AUTO-3")),
    "all_registered_steps_done": dated_learning_pass,
    "dated_exact_run_and_distinct_stack": bool(dated_identity and dated_stack
        and dated_checks["distinct_same_run_disposable_stack"]),
}
dated_unattended_pass = all(dated_unattended_checks.values())
same_pin = all(checks.values()) and all(s1_checks.values())
# The SDK fixtures use their own disposable clusters. Keep their individual
# verdicts separate from both signed journeys and the original AUTO-3 fields.
sdk_cases = connector["read_verified"](
    root / s1_names[0] / "connector-cases.json", commit, tree, actions_runs[s1_names[0]])
review_inputs = (sdk_cases is not None and set(result_digests) == {*actions_runs, dated_name})
if limited:
    # Separate evidence class. Never emit a full pair or a shared-engine verdict.
    allowed = {*s1_names, *s2_names, reject_name}
    present = {p.name for p in root.iterdir()}
    verified_stacks = [stack_proofs[n] for n in sorted(allowed) if stack_proofs[n]]
    scoped = {
        "exact_artifact_set": present == allowed == set(result_digests),
        "same_attempt": all(actions_runs[n] and str(actions_runs[n]["attempt"]) ==
                            os.environ.get("GITHUB_RUN_ATTEMPT") for n in allowed),
        "distinct_stacks": all(len({p[k] for p in verified_stacks}) == len(allowed)
                               for k in ("container_digest", "cluster_digest")),
        "signed_create_and_freshservice": same_pin,
        "rejection": all(reject_checks.values()),
        "policy": all(policy_checks.values()),
        "registered_oracles": all(oracle_checks.values()),
        "paired_create": create_digest is not None,
        "connector_controls": sdk_cases is not None,
    }
    print(json.dumps(dict(scope="freshservice-create-only", candidate=commit, tree=tree,
        run_id=expected_run_id, attempt=os.environ.get("GITHUB_RUN_ATTEMPT"),
        held=["update-approve", "update-recover"], not_run=["update-dated", "full_compare", "spine"],
        m1_certified=False, gate3_certified=False, same_engine_certified=False,
        checks=scoped, create_checks=checks, s1_checks=s1_checks, rejection_checks=reject_checks,
        approval_policy_checks=policy_checks, paired_create_sha256=create_digest,
        registered_oracle_checks=oracle_checks, registered_oracle_status_by_auto=oracle_summary,
        registered_oracle_sub_invariants={k: reports[k]["criteria"] if oracle_checks[k] else {} for k in reports},
        connector_case_evidence=sdk_cases, journey_result_sha256=result_digests), sort_keys=True))
    sys.exit(0 if all(scoped.values()) else 1)

print(json.dumps(dict(paired_create_verified=create_digest is not None, paired_create_sha256=create_digest,
    checks=checks, paired_mechanics_and_adaptation=all(checks.values()),
    connector_case_evidence=sdk_cases, journey_result_sha256=result_digests,
    s1_checks=s1_checks, registered_journeys_same_pin=same_pin,
    rejection_checks=reject_checks, registered_rejection_same_pin=all(reject_checks.values()),
    approval_policy_checks=policy_checks, approval_policy_same_pin=same_pin and all(reject_checks.values()) and all(policy_checks.values()),
    original_update_control_checks=update_checks, original_update_control_same_pin=all(update_checks.values())
    and actions_run_exact and distinct_stacks,
    original_update_recovery_checks=recovery_checks,
    original_update_recovery_same_pin=all(recovery_checks.values()) and all(update_checks.values())
        and actions_run_exact and distinct_stacks,
    original_update_scheduler_checks=scheduler_checks,
    original_update_scheduler_same_pin=all(scheduler_checks.values()) and all(recovery_checks.values())
        and all(update_checks.values()) and actions_run_exact and distinct_stacks,
    original_update_learning_checks=learning_checks,
    original_update_learning_observed_same_pin=all(learning_checks.values()) and all(scheduler_checks.values())
        and all(recovery_checks.values()) and all(update_checks.values()) and actions_run_exact and distinct_stacks,
    dated_update_g3_7_8_checks=dated_checks,
    dated_update_g3_7_8_same_pin=dated_pass and actions_run_exact and distinct_stacks,
    dated_learning_g3_9_10_checks=dated_learning_checks,
    dated_learning_g3_9_10_same_pin=dated_learning_pass and actions_run_exact and distinct_stacks,
    dated_unattended_checks=dated_unattended_checks,
    dated_unattended_nonconnector_autonomy_same_pin=dated_unattended_pass and actions_run_exact and distinct_stacks,
    dated_update_oracle_status_by_auto=dated_auto,
    dated_update_oracle={key: dated_report[key] for key in (
        "criteria", "steps", "first_unmet_step", "reported_gate3_pass", "dataset_sha256", "manifest_sha256")}
        if dated_oracle_valid else {},
    dated_actions_run_evidence=dated_identity,
    dated_disposable_stack_proof=dated_stack is not None,
    dated_update_diagnostics={key: dated_group.get(key) is True for key in DATED_KEYS} if isinstance(dated_group,dict) else {},
    original_update_later_plan_checks=later_checks,
    original_update_later_plan_observed_same_pin=all(later_checks.values()) and all(learning_checks.values())
        and all(scheduler_checks.values()) and all(recovery_checks.values()) and all(update_checks.values())
        and actions_run_exact and distinct_stacks,
    original_update_later_plan_diagnostics={key: later_group.get(key) is True for key in LATER_PLAN_KEYS}
        if isinstance(later_group, dict) else {},
    original_update_learning_diagnostics={key: learning_group.get(key) is True for key in LEARNING_KEYS}
        if isinstance(learning_group, dict) else {},
    original_update_recovery_oracle={key: recovered_report[key] for key in ("criteria", "steps", "first_unmet_step", "reported_gate3_pass")}
        if recovery_checks["original_recovery_gate"] else {},
    original_update_oracle={key: update_report[key] for key in ("criteria", "steps", "first_unmet_step", "reported_gate3_pass")}
        if update_checks["original_update_gate"] else {},
    registered_oracle_checks=oracle_checks, registered_oracle_status_by_auto=oracle_summary,
    actions_run_exact=actions_run_exact, actions_run_evidence=actions_runs,
    registered_oracle_sub_invariants={arm: report["criteria"] if oracle_checks[arm] else {} for arm, report in reports.items()},
    registered_oracle_complete_same_pin=same_pin and all(reject_checks.values()) and all(oracle_checks.values()) and actions_run_exact and distinct_stacks,
    registered_original_crash_gate3_pass=create_digest is not None and same_pin and actions_run_exact and distinct_stacks
    and all(reject_checks.values()) and all(policy_checks.values()) and all(oracle_checks.values())
    and reports["crash"]["reported_gate3_pass"] is True,
    distinct_disposable_stacks=distinct_stacks, disposable_stack_proof_checks=stack_proof_checks, same_engine_certified=False,
    gate3_certified=False, m1_certified=False), sort_keys=True))
sys.exit(0 if create_digest is not None and review_inputs and same_pin and all(update_checks.values()) and all(recovery_checks.values()) and all(scheduler_checks.values()) and all(learning_checks.values()) and all(later_checks.values()) and dated_unattended_pass and all(reject_checks.values()) and all(policy_checks.values()) and all(oracle_checks.values()) and actions_run_exact and distinct_stacks else 1)

