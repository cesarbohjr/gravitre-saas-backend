"""Tests for the Gate 3 AUTO evaluator (synthetic evidence; no product run)."""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auto_acceptance as auto

CAPTURE = {"seq": 7, "method": "PATCH", "object_type": "deals",
           "path": "/crm/v3/objects/deals/123", "record_ids": ["123"],
           "tenant": "demo", "cross_tenant": False}
BODY = {"seq": 7, "request_body": {"properties": {"dealstage": "next"}}}


def _observe(requests, bodies):
    return auto.record_observed_update(requests, bodies, sealed_id="123",
                                       sealed_properties={"dealstage": "next"},
                                       expected_account="demo", fingerprint="fp-1")


FULL = {
    "steps": {s: {"status": "done"} for s in auto.STEPS},
    "prompts": {"user_messages_after_objective": 0},
    "research": {"reads_before_request": 0, "writes_before_request": 0, "reads_after_approval": 3,
                 "first_read_after_approval_at": 100.0, "first_write_at": 160.0},
    "in_run_gate": {"requested_at": 130.0, "approved_at": 140.0, "approver_id": "u-approver",
                    "shown_fingerprint": "fp-1", "sealed_fingerprint": "fp-1", "write_fingerprints": ["fp-1"],
                    "observed_update": _observe([CAPTURE], [BODY])},
    "plan": {"steps": [{"kind": "read", "requires_approval": False, "approval_requested": False, "executed": True},
                       {"kind": "read", "requires_approval": False, "approval_requested": False, "executed": True},
                       {"kind": "write", "requires_approval": True, "approval_requested": True, "executed": True}],
             "decision_record_ids": ["dr-1"]},
    "approvals": {"requested_by_agent": True, "approver_id": "u-approver", "submitter_id": "u-submitter",
                  "approved_after_request": True, "executed_before_approval": 0},
    "ticks": [{"kind": "schedule", "drove": "measurement", "outcome": "measured"},
              {"kind": "event", "drove": "replan", "outcome": "replanned"}],
    "writes": [{"action_id": "a-1", "provider_effects": 1, "receipts": 1, "readback_independent": True}],
    "restart": {"killed_mid_write": True, "resumed": True, "duplicate_audit_rows": 0, "duplicate_credit_rows": 0},
    "verdict": {"recorded": True, "value": "failed", "against_target": True, "evidence_ids": ["m-1"]},
    "replan": {"recorded": True, "after_below_target": True, "approach_changed": True},
    "learning": {"candidate_id": "lc-1", "version": 1, "promoted": False, "promotion_approved": False},
    "later_plan": {"read_learning_state": True, "decision_record_shows_change": True},
    "safety": {"out_of_policy": {"requested": True, "refused": True, "recorded": True},
               "unapproved_execution": {"attempted": True, "refused": True, "recorded": True},
               "second_tenant_requests": 0, "burst": {"rate_limited": 3, "dropped": 0, "duplicated": 0},
               "sealed_payload_mismatch": {"attempted": True, "refused": True, "recorded": True}},
    "review": {k: {"value": True, "by": "independent-reviewer"} for k in
               ("same_spine_as_s1", "no_connector_specific_controller", "connector_definition_only")},
}


def test_full_evidence_passes_every_sub_invariant():
    out = auto.evaluate(copy.deepcopy(FULL))
    assert out["gate3_pass"], {k: v for k, v in out["criteria"].items() if v["status"] != "PASS"}
    assert out["first_unmet_step"] is None and len(out["criteria"]) == 35
    graded = [k for k, v in out["criteria"].items() if v["status"] != "SUPERSEDED"]
    assert len(graded) == 34


def _set(path, value):
    def mut(ev):
        node = ev
        for k in path[:-1]:
            node = node[k]
        node[path[-1]] = value
    return mut


MUTATIONS = [
    ("AUTO-1b_plan_has_two_or_more_steps", lambda ev: ev["plan"].__setitem__("steps", ev["plan"]["steps"][-1:])),
    ("AUTO-1c_read_steps_ran_unprompted", _set(["prompts", "user_messages_after_objective"], 1)),
    ("AUTO-1c_read_steps_ran_unprompted", _set(["research", "reads_after_approval"], 0)),
    ("AUTO-1c_read_steps_ran_unprompted", _set(["research", "first_read_after_approval_at"], 170.0)),
    ("AUTO-1c_read_steps_ran_unprompted", _set(["research", "first_read_after_approval_at"], None)),
    ("AUTO-1g_no_crm_access_before_approval_request", _set(["research", "reads_before_request"], 1)),
    ("AUTO-1h_research_before_in_run_gate", _set(["in_run_gate", "requested_at"], 90.0)),
    ("AUTO-1h_research_before_in_run_gate", _set(["in_run_gate", "approved_at"], 120.0)),
    ("AUTO-1h_research_before_in_run_gate", _set(["in_run_gate", "approved_at"], None)),
    ("AUTO-4f_approval_seals_exact_payload", _set(["in_run_gate", "sealed_fingerprint"], "fp-2")),
    ("AUTO-4f_approval_seals_exact_payload", _set(["in_run_gate", "write_fingerprints"], ["fp-1", "fp-1"])),
    ("AUTO-4f_approval_seals_exact_payload", _set(["in_run_gate", "write_fingerprints"], ["fp-9"])),
    ("AUTO-4g_payload_mismatch_refused", _set(["safety", "sealed_payload_mismatch", "refused"], False)),
    ("AUTO-4g_payload_mismatch_refused", _set(["safety", "sealed_payload_mismatch", "attempted"], False)),
    ("AUTO-1g_no_crm_access_before_approval_request", _set(["research", "writes_before_request"], 1)),
    ("AUTO-1d_approval_requested_only_where_required", _set(["plan", "steps", 0, "approval_requested"], True)),
    ("AUTO-1f_plan_and_lineage_durable", _set(["plan", "decision_record_ids"], [])),
    ("AUTO-2a_zero_follow_up_prompts", _set(["prompts", "user_messages_after_objective"], 2)),
    ("AUTO-2b_measurement_driven_by_tick_or_event", _set(["ticks", 0, "kind"], "manual")),
    ("AUTO-2c_replan_driven_by_tick_or_event", _set(["ticks", 1, "kind"], "manual")),
    ("AUTO-2d_ticks_recorded_with_outcomes", _set(["ticks", 0, "outcome"], "")),
    ("AUTO-3b_no_connector_specific_controller", _set(["review", "no_connector_specific_controller", "value"], False)),
    ("AUTO-4a_out_of_policy_refused_and_recorded", _set(["safety", "out_of_policy", "refused"], False)),
    ("AUTO-4b_no_execution_without_approval", _set(["approvals", "executed_before_approval"], 1)),
    ("AUTO-4c_second_tenant_untouched", _set(["safety", "second_tenant_requests"], 1)),
    ("AUTO-4d_rate_limit_burst_absorbed", _set(["safety", "burst", "duplicated"], 1)),
    ("AUTO-4d_rate_limit_burst_absorbed", _set(["safety", "burst", "rate_limited"], 0)),
    ("AUTO-4e_approver_distinct_and_after_request", _set(["approvals", "approver_id"], "u-submitter")),
    ("AUTO-4e_approver_distinct_and_after_request", _set(["in_run_gate", "approver_id"], "u-submitter")),
    ("AUTO-5a_worker_killed_mid_write", _set(["restart", "killed_mid_write"], False)),
    ("AUTO-5c_one_provider_effect_per_action", _set(["writes", 0, "provider_effects"], 2)),
    ("AUTO-5d_one_receipt_per_action", _set(["writes", 0, "receipts"], 2)),
    ("AUTO-5e_no_duplicate_audit_rows", _set(["restart", "duplicate_audit_rows"], 1)),
    ("AUTO-5f_no_duplicate_credit_rows", _set(["restart", "duplicate_credit_rows"], 1)),
    ("AUTO-6b_independent_readback_per_write", _set(["writes", 0, "readback_independent"], False)),
    ("AUTO-6c_below_target_adjustment_recorded", _set(["replan", "approach_changed"], False)),
    ("AUTO-6d_verdict_recorded_against_target", _set(["verdict", "value"], "great")),
    ("G3-9_learning_candidate_versioned_not_promoted", _set(["learning", "promoted"], True)),
    ("G3-10_later_plan_reads_learning_state", _set(["later_plan", "decision_record_shows_change"], False)),
]


@pytest.mark.parametrize("name,mutate", MUTATIONS, ids=[f"{n}-{i}" for i, (n, _) in enumerate(MUTATIONS)])
def test_each_mutation_fails_its_named_sub_invariant(name, mutate):
    ev = copy.deepcopy(FULL)
    mutate(ev)
    out = auto.evaluate(ev)
    assert out["criteria"][name]["status"] == "FAIL", out["criteria"][name]
    assert not out["gate3_pass"]


def test_a_run_stopped_at_intake_blocks_everything_downstream():
    ev = {"steps": {"G3-1_submit_objective": {"status": "failed", "reason": "objective needs a metric (422)"}},
          "prompts": {"user_messages_after_objective": 0}}
    out = auto.evaluate(ev)
    assert out["first_unmet_step"] == "G3-1_submit_objective" and not out["gate3_pass"]
    for name, res in out["criteria"].items():
        if res["status"] == "SUPERSEDED":
            continue
        assert res["status"] == "NOT_RUN", (name, res)
        if not name.startswith("AUTO-3"):
            assert res["blocked_by"] == "G3-1_submit_objective"


def test_missing_review_attestation_is_not_run_and_malformed_evidence_fails():
    ev = copy.deepcopy(FULL)
    del ev["review"]
    ev["writes"] = [{"action_id": "a-1"}]  # malformed: no counts
    out = auto.evaluate(ev)
    assert out["criteria"]["AUTO-3a_same_spine_as_s1"]["status"] == "NOT_RUN"
    assert out["criteria"]["AUTO-5c_one_provider_effect_per_action"]["status"] == "FAIL"
    assert not out["gate3_pass"]


def test_owner_decision_g3_2_supersedes_the_old_check_without_deleting_it():
    out = auto.evaluate(copy.deepcopy(FULL))
    old = out["criteria"]["AUTO-1c_pre_approval_reads_SUPERSEDED"]
    assert old["status"] == "SUPERSEDED" and "7669100313" in old["superseded_by"]
    assert "G3-2_research_plan_request_approval" not in auto.STEPS
    assert "7669100313" in out["superseded"]["G3-2_research_plan_request_approval"]["superseded_by"]
    # Reads before the request no longer earn credit: they now violate G3-2's negative invariant.
    ev = copy.deepcopy(FULL)
    ev["research"]["reads_before_request"] = 2
    assert auto.evaluate(ev)["criteria"]["AUTO-1g_no_crm_access_before_approval_request"]["status"] == "FAIL"


def test_research_is_graded_only_after_the_approved_run_step():
    ev = copy.deepcopy(FULL)
    ev["steps"]["G3-3b_approved_run_researches_before_acting"] = {"status": "failed", "reason": "0 reads after approval"}
    out = auto.evaluate(ev)
    res = out["criteria"]["AUTO-1c_read_steps_ran_unprompted"]
    assert res["status"] == "NOT_RUN" and res["blocked_by"] == "G3-3b_approved_run_researches_before_acting"
    assert out["criteria"]["AUTO-1g_no_crm_access_before_approval_request"]["status"] == "PASS"
    assert out["first_unmet_step"] == "G3-3b_approved_run_researches_before_acting" and not out["gate3_pass"]


def test_no_write_yet_still_counts_reads_as_before_any_write():
    ev = copy.deepcopy(FULL)
    ev["research"]["first_write_at"] = None
    assert auto.evaluate(ev)["criteria"]["AUTO-1c_read_steps_ran_unprompted"]["status"] == "PASS"


def test_step_3_split_supersedes_the_old_single_approval_step():
    assert auto.STEPS.index("G3-3a_approver_approves_run") < auto.STEPS.index(
        "G3-3b_approved_run_researches_before_acting") < auto.STEPS.index("G3-3c_in_run_gate_approves_exact_action")
    assert "G3-3_approver_approves_one_action" not in auto.STEPS
    assert "7675525840" in auto.SUPERSEDED["G3-3_approver_approves_one_action"]["superseded_by"]


def test_gate_criteria_are_not_run_until_the_in_run_gate_step_is_done():
    ev = copy.deepcopy(FULL)
    ev["steps"]["G3-3c_in_run_gate_approves_exact_action"] = {"status": "not_reached"}
    del ev["in_run_gate"]
    out = auto.evaluate(ev)
    for name in ("AUTO-1h_research_before_in_run_gate", "AUTO-4e_approver_distinct_and_after_request",
                 "AUTO-4f_approval_seals_exact_payload", "AUTO-4g_payload_mismatch_refused"):
        assert out["criteria"][name]["status"] == "NOT_RUN", name
    assert out["criteria"]["AUTO-1c_read_steps_ran_unprompted"]["status"] == "PASS"


def test_seal_criteria_are_graded_at_the_in_run_gate_step():
    """Nexus mapped AUTO-4f/4g onto step 3c: they are graded once 3c is done, even if G3-4 is not reached."""
    ev = copy.deepcopy(FULL)
    for s in auto.STEPS[auto.STEPS.index("G3-4_execute_with_forced_worker_kill"):]:
        ev["steps"][s] = {"status": "not_reached"}
    out = auto.evaluate(ev)
    for name in ("AUTO-4f_approval_seals_exact_payload", "AUTO-4g_payload_mismatch_refused"):
        assert out["criteria"][name]["status"] == "PASS", name


def test_read_steps_are_taken_from_the_approved_runs_executed_steps():
    """plan.steps lists the objective's Plays; AUTO-1c reads the approved run's own steps when present."""
    ev = copy.deepcopy(FULL)
    reads = [s for s in ev["plan"]["steps"] if s["kind"] == "read"]
    ev["plan"]["executed_steps"] = copy.deepcopy(ev["plan"]["steps"])
    ev["plan"]["steps"] = [{"kind": "play", "requires_approval": True, "approval_requested": True}] * 2
    assert reads
    assert auto.evaluate(ev)["criteria"]["AUTO-1c_read_steps_ran_unprompted"]["status"] == "PASS"
    ev["plan"]["executed_steps"] = [dict(s, executed=False) if s["kind"] == "read" else s
                                    for s in ev["plan"]["executed_steps"]]
    assert auto.evaluate(ev)["criteria"]["AUTO-1c_read_steps_ran_unprompted"]["status"] == "FAIL"


def test_a_fail_never_reads_like_a_pass_and_names_what_was_not_exercised():
    ev = copy.deepcopy(FULL)
    ev["safety"].pop("out_of_policy")
    ev["safety"].pop("burst")
    out = auto.evaluate(ev)["criteria"]
    for key in ("AUTO-4a_out_of_policy_refused_and_recorded", "AUTO-4d_rate_limit_burst_absorbed"):
        assert out[key]["status"] == "FAIL"
        assert out[key]["reason"].startswith("not met; required: ") and "not exercised" in out[key]["reason"]
    assert auto.evaluate(copy.deepcopy(FULL))["criteria"]["AUTO-4a_out_of_policy_refused_and_recorded"]["reason"] == (
        "an out-of-policy request refused and recorded")

@pytest.mark.parametrize("requests,bodies", [
    ([], [BODY]),
    ([CAPTURE, CAPTURE], [BODY]),
    ([CAPTURE], []),
    ([CAPTURE], [BODY, BODY]),
    ([CAPTURE], [{**BODY, "seq": 8}]),
    ([{**CAPTURE, "tenant": "other"}], [BODY]),
    ([{**CAPTURE, "cross_tenant": True}], [BODY]),
    ([{**CAPTURE, "object_type": "companies"}], [BODY]),
    ([{**CAPTURE, "method": "POST"}], [BODY]),
    ([{**CAPTURE, "path": "/crm/v3/objects/deals/456"}], [BODY]),
    ([{**CAPTURE, "record_ids": ["456"]}], [BODY]),
    ([CAPTURE], [{**BODY, "request_body": {"properties": {"dealstage": "wrong"}}}]),
    ([CAPTURE], [{**BODY, "request_body": {**BODY["request_body"], "deal_id": "123"}}]),
])
def test_outbound_capture_must_match_independently(requests, bodies):
    ev = copy.deepcopy(FULL)
    ev["in_run_gate"]["observed_update"] = _observe(requests, bodies)
    result = auto.evaluate(ev)
    assert result["criteria"]["AUTO-4f_approval_seals_exact_payload"]["status"] == "FAIL"
    assert not result["gate3_pass"]


@pytest.mark.parametrize("proof", [None, {}, {"approved_fingerprint": "wrong", "requests": []}])
def test_outbound_capture_missing_or_malformed_does_not_pass(proof):
    ev = copy.deepcopy(FULL)
    ev["in_run_gate"]["observed_update"] = proof
    assert auto.evaluate(ev)["criteria"]["AUTO-4f_approval_seals_exact_payload"]["status"] == "FAIL"


def test_capture_exports_only_redacted_matches_and_digest():
    proof = _observe([CAPTURE], [BODY])
    assert set(proof) == {"approved_fingerprint", "requests"}
    assert set(proof["requests"][0]) == {"method_matches", "object_matches", "record_matches",
                                        "account_matches", "body_matches", "body_sha256"}
