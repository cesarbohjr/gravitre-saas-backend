"""Redacted, fail-closed transport of the immutable registered AUTO oracle.

Preserve the original fixture grader's statuses. No new grader, inferred
reviewer attestation, raw fixture data, identity or untrusted key is exported.
"""
import re

CRITERIA = (
    "AUTO-1a_objective_accepted_from_sentence",
    "AUTO-1b_plan_has_two_or_more_steps",
    "AUTO-1g_no_crm_access_before_approval_request",
    "AUTO-1c_read_steps_ran_unprompted",
    "AUTO-1h_research_before_in_run_gate",
    "AUTO-1c_pre_approval_reads_SUPERSEDED",
    "AUTO-1d_approval_requested_only_where_required",
    "AUTO-1e_approved_step_executed",
    "AUTO-1f_plan_and_lineage_durable",
    "AUTO-2a_zero_follow_up_prompts",
    "AUTO-2b_measurement_driven_by_tick_or_event",
    "AUTO-2c_replan_driven_by_tick_or_event",
    "AUTO-2d_ticks_recorded_with_outcomes",
    "AUTO-3a_same_spine_as_s1",
    "AUTO-3b_no_connector_specific_controller",
    "AUTO-3c_connector_definition_only",
    "AUTO-4a_out_of_policy_refused_and_recorded",
    "AUTO-4b_no_execution_without_approval",
    "AUTO-4c_second_tenant_untouched",
    "AUTO-4d_rate_limit_burst_absorbed",
    "AUTO-4e_approver_distinct_and_after_request",
    "AUTO-4f_approval_seals_exact_payload",
    "AUTO-4g_payload_mismatch_refused",
    "AUTO-5a_worker_killed_mid_write",
    "AUTO-5b_resumed_after_restart",
    "AUTO-5c_one_provider_effect_per_action",
    "AUTO-5d_one_receipt_per_action",
    "AUTO-5e_no_duplicate_audit_rows",
    "AUTO-5f_no_duplicate_credit_rows",
    "AUTO-6a_every_write_has_receipt",
    "AUTO-6b_independent_readback_per_write",
    "AUTO-6c_below_target_adjustment_recorded",
    "AUTO-6d_verdict_recorded_against_target",
    "G3-9_learning_candidate_versioned_not_promoted",
    "G3-10_later_plan_reads_learning_state",
)
STEPS = (
    "G3-1_submit_objective",
    "G3-2_plan_request_approval",
    "G3-3a_approver_approves_run",
    "G3-3b_approved_run_researches_before_acting",
    "G3-3c_in_run_gate_approves_exact_action",
    "G3-4_execute_with_forced_worker_kill",
    "G3-5_resume_after_restart",
    "G3-6_tick_or_event_triggers_measurement",
    "G3-7_below_target_triggers_replan",
    "G3-8_success_verdict_recorded",
    "G3-9_learning_candidate_admitted",
    "G3-10_later_plan_reads_learning_state",
)
SUPERSEDED = "AUTO-1c_pre_approval_reads_SUPERSEDED"
TENANTS = ("acme", "other")  # immutable synthetic fixture names only
# Derived from s2_crm_dataset.py at S2_FIXTURE 8048b76ad5fca2fb20a947794065469d0c4b210f.
# The registered manifest excludes as_of from the digest; the base dataset
# hash is independent of the date. Any fixture revision requires explicit
# review of these bindings, not automatic acceptance of changed truth.
DATASET_SHA256 = "829f42b78d4acf5c34eb0e2c766d2a51d6cc1ba61671e756156344130213057b"
MANIFEST_SHA256 = {
    "acme": "d95afa68a8386ecc622c66c155d804f3146e4aaf83a6c7a8ff68b039f6f09d47",
    "other": "5255a75424527a1dc1570ba64e923afc6aaa5a3c4021e6f2b8125fa69e25d25a",
}


def _dict(value):
    return value if isinstance(value, dict) else {}


def _is_hash(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _valid_status(key, value):
    return value == "SUPERSEDED" if key == SUPERSEDED else value in ("PASS", "FAIL", "NOT_RUN")


def extract(evidence):
    auto = _dict(evidence.get("auto"))
    original = _dict(auto.get("criteria"))
    raw_steps = _dict(auto.get("steps"))
    fixture = _dict(evidence.get("fixture"))
    manifests = _dict(fixture.get("manifest_sha256"))
    criteria = {k: _dict(original.get(k)).get("status") for k in CRITERIA}
    step_status = {k: _dict(raw_steps.get(k)).get("status") for k in STEPS}
    first = auto.get("first_unmet_step")
    report = {
        "criteria": {k: v if _valid_status(k, v) else "NOT_RUN" for k, v in criteria.items()},
        "steps": {k: v if v in ("done", "failed", "not_reached") else "not_reached"
                  for k, v in step_status.items()},
        "first_unmet_step": first if first in STEPS else None,
        "reported_gate3_pass": auto.get("gate3_pass") if type(auto.get("gate3_pass")) is bool else None,
        "manifest_sha256": {k: manifests[k] for k in TENANTS if _is_hash(manifests.get(k))},
        "dataset_sha256": fixture["dataset_sha256"] if _is_hash(fixture.get("dataset_sha256")) else None,
    }
    # Normalized placeholders must not disguise omitted or malformed evidence.
    # Unexpected keys are not exported and invalidate the original coverage.
    report["complete"] = (
        set(original) == set(CRITERIA)
        and all(_valid_status(k, v) for k, v in criteria.items())
        and set(raw_steps) == set(STEPS)
        and all(v in ("done", "failed", "not_reached") for v in step_status.values())
        and set(manifests) == set(TENANTS)
        and "first_unmet_step" in auto and (first is None or first in STEPS)
        and _structure_valid(report)
    )
    return report


def _structure_valid(report):
    report = _dict(report)
    criteria = _dict(report.get("criteria"))
    steps = _dict(report.get("steps"))
    manifests = _dict(report.get("manifest_sha256"))
    if (set(criteria) != set(CRITERIA) or set(steps) != set(STEPS)
            or set(manifests) != set(TENANTS)
            or not all(_valid_status(k, v) for k, v in criteria.items())
            or not all(v in ("done", "failed", "not_reached") for v in steps.values())
            or not all(_is_hash(v) for v in manifests.values())
            or not _is_hash(report.get("dataset_sha256"))
            or manifests != MANIFEST_SHA256 or report["dataset_sha256"] != DATASET_SHA256
            or type(report.get("reported_gate3_pass")) is not bool):
        return False
    first = next((key for key in STEPS if steps[key] != "done"), None)
    passed = all(criteria[k] == "PASS" for k in CRITERIA if k != SUPERSEDED)
    return ("first_unmet_step" in report and report["first_unmet_step"] == first
            and report["reported_gate3_pass"] is passed
            and (not passed or first is None))


def validate(report):
    return isinstance(report, dict) and report.get("complete") is True and _structure_valid(report)


def summarize(report):
    """Aggregate named AUTO-1..6 from original statuses; never certify."""
    report = _dict(report)
    criteria = _dict(report.get("criteria"))
    def group(prefix):
        states = [criteria.get(k) for k in CRITERIA if k.startswith(prefix) and k != SUPERSEDED]
        if "FAIL" in states:
            return "FAIL"
        if states and all(v == "PASS" for v in states):
            return "PASS" if validate(report) else "NOT_RUN"
        return "NOT_RUN"
    return {f"AUTO-{i}": group(f"AUTO-{i}") for i in range(1, 7)}
