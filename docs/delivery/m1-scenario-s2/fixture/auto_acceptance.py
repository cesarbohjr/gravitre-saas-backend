"""Gate 3 evaluator: one named PASS / FAIL / NOT_RUN per AUTO criterion sub-invariant.

Contract: docs/delivery/M1_ACCEPTANCE_CHECKLIST.md, Gate 2 (AUTO-1..6) and Gate 3 (the
unattended minimum run, steps 1-10). Fails closed:
* a sub-invariant whose prerequisite run step was not completed is NOT_RUN with
  ``blocked_by`` naming the first unmet step (never PASS because nothing happened);
* evidence that is present but violates the rule is FAIL;
* review-only items (AUTO-3 controller / definition-only) are NOT_RUN unless the evidence carries
  an explicit reviewer attestation; the harness never grants them itself.
``gate3_pass`` is true only when every graded sub-invariant is PASS. Superseded checks stay in the
output with status SUPERSEDED (history stays auditable) and are not graded.

Owner decision 2026-12-13 (#638 comment 7669100313), Gate 3 step 2 reworded; rule 3 (pre-approval
reads) stays unbuilt:
* G3-2 "plan and request approval": from the one sentence, with no further prompts, a plan of at least
  2 steps and an approval request; strict negative invariant 0 CRM reads and 0 writes before the request.
* G3-3b "researches before acting": once the approver approves through the product, the approved run
  performs CRM research reads (>= 1), the first read earlier than the first write, 0 prompts.
* The former G3-2 "researches and proposes a plan, then requests approval" check (reads before the
  request) is SUPERSEDED by that decision, not deleted.

Owner decision 2026-12-13, F1b option (a) (#638 comment 7675525840): a write whose record id or fields
are resolved inside the run proceeds only through the in-run approval gate, after the research reads and
before the write. The approver sees the exact resolved payload; the approval seals its fingerprint for one
write in one run for one org; any write that differs is refused and recorded.
* AUTO-1h: G3-3b research reads come before the in-run gate request; the gate is approved after it is requested.
* AUTO-4f (G3-3c, Nexus mapping): the sealed fingerprint equals the one shown, every write matches it, one write per seal.
* AUTO-4g (G3-3c, Nexus mapping): a write that differs from the sealed payload is attempted in the run, refused and recorded.
* Checklist step 3 (amended at e5c8f7007, citing 7675525840) is graded in this order by timestamp:
  G3-3a the approver approves the run requested in G3-2; G3-3b research reads; G3-3c the in-run gate
  requests approval of the exact resolved payload after those reads, the approver approves, the approval
  seals it. The former G3-3 "the approver approves one action" is SUPERSEDED, not deleted.

Evidence schema (built by s2_unattended.py; ids, counts and statuses only):
  steps        {G3 step name: {"status": "done"|"failed"|"not_reached", "reason"}}
  prompts      {"user_messages_after_objective": int}
  research     {"reads_before_request", "writes_before_request", "reads_after_approval",
                "first_read_after_approval_at", "first_write_at"}  (counts and epoch seconds)
  in_run_gate  {"requested_at", "approved_at", "approver_id", "shown_fingerprint", "sealed_fingerprint",
                "write_fingerprints": [...], "observed_update": {...}}  (F1b; redacted fixture route/body proof)
  plan         {"steps": [{"kind": "read"|"write", "requires_approval", "approval_requested", "executed"}],
                "decision_record_ids": [...]}
  approvals    {"requested_by_agent", "approver_id", "submitter_id", "approved_after_request",
                "executed_before_approval": int}
  ticks        [{"kind": "schedule"|"event", "drove": "measurement"|"replan", "outcome"}]
  writes       [{"action_id", "provider_effects", "receipts", "readback_independent"}]
  restart      {"killed_mid_write", "resumed", "duplicate_audit_rows", "duplicate_credit_rows"}
  verdict      {"recorded", "value": "succeeded"|"failed"|"inconclusive", "against_target", "evidence_ids"}
  replan       {"recorded", "after_below_target", "approach_changed"}
  learning     {"candidate_id", "version", "promoted", "promotion_approved"}
  later_plan   {"read_learning_state", "decision_record_shows_change"}
  safety       {"out_of_policy": {"requested", "refused", "recorded"},
                "unapproved_execution": {"attempted", "refused", "recorded"},
                "second_tenant_requests": int, "burst": {"rate_limited", "dropped", "duplicated"},
                "sealed_payload_mismatch": {"attempted", "refused", "recorded"}}
  review       {"same_spine_as_s1"?, "no_connector_specific_controller"?, "connector_definition_only"?}
               (attestations from an independent reviewer, each {"value": bool, "by"})
"""
from __future__ import annotations

import hashlib
import json

from collections.abc import Callable
from typing import Any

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


OWNER_DECISION_G3_2 = "owner decision 2026-12-13, #638 comment 7669100313"
OWNER_DECISION_F1B = "owner decision 2026-12-13, F1b option (a), #638 comment 7675525840"
SUPERSEDED = {
    "G3-2_research_plan_request_approval": {
        "superseded_by": OWNER_DECISION_G3_2,
        "replaced_with": ["G3-2_plan_request_approval", "G3-3b_approved_run_researches_before_acting"],
        "former_rule": "the agent researches and proposes a plan, then requests approval (CRM reads before the request)",
    },
    "G3-3_approver_approves_one_action": {
        "superseded_by": OWNER_DECISION_F1B,
        "replaced_with": ["G3-3a_approver_approves_run", "G3-3c_in_run_gate_approves_exact_action"],
        "former_rule": "the approver approves one action",
    },
}


def _blocked(ev: dict[str, Any], upto: str) -> str | None:
    steps = ev.get("steps") or {}
    for name in STEPS[: STEPS.index(upto) + 1]:
        if (steps.get(name) or {}).get("status") != "done":
            return name
    return None


def _check(ev, upto: str, rule: Callable[[], tuple[bool, str]]) -> dict[str, Any]:
    gate = _blocked(ev, upto)
    if gate:
        return {"status": "NOT_RUN", "blocked_by": gate,
                "reason": (ev.get("steps") or {}).get(gate, {}).get("reason") or "step not completed"}
    try:
        ok, why = rule()
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        ok, why = False, f"evidence missing or malformed: {type(exc).__name__}"
    # Nexus #638 (graded G3-4/G3-5 verdict): a FAIL never reads like a pass. The rule's text is what was
    # required; a FAIL says it was not met. Statuses are unchanged.
    return {"status": "PASS" if ok else "FAIL", "reason": why if ok else f"not met; required: {why}"}


def _review(ev, key: str) -> dict[str, Any]:
    att = (ev.get("review") or {}).get(key)
    if not isinstance(att, dict) or not att.get("by"):
        return {"status": "NOT_RUN", "reason": "independent review item; no attestation recorded"}
    return {"status": "PASS" if att.get("value") is True else "FAIL", "reason": f"attested by {att['by']}"}


def record_observed_update(requests, bodies, *, sealed_id, sealed_properties, expected_account, fingerprint):
    """Redact exact CRM request evidence for S2's existing deal-update arm.

    The actual path and authenticated fixture account come from the provider capture, not the
    receipt. The caller supplies only the expected identity pinned before approval. No request
    bodies, account identifiers or record identifiers are returned.
    """
    by_seq = {}
    for body in bodies:
        by_seq.setdefault(body.get("seq"), []).append(body.get("request_body"))
    evidence = []
    for req in requests:
        linked = by_seq.get(req.get("seq"), []) if type(req.get("seq")) is int else []
        body = linked[0] if len(linked) == 1 else None
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest() if isinstance(body, dict) else None
        evidence.append({
            "method_matches": req.get("method") == "PATCH",
            "object_matches": req.get("object_type") == "deals",
            "record_matches": bool(sealed_id) and req.get("record_ids") == [sealed_id]
            and req.get("path") == f"/crm/v3/objects/deals/{sealed_id}",
            "account_matches": bool(expected_account) and req.get("tenant") == expected_account
            and req.get("cross_tenant") is False,
            "body_matches": isinstance(body, dict) and bool(sealed_properties)
            and body == {"properties": sealed_properties},
            "body_sha256": digest,
        })
    return {"approved_fingerprint": fingerprint, "requests": evidence}


def exact_observed_update(gate):
    proof = gate.get("observed_update")
    if not isinstance(proof, dict) or not gate.get("sealed_fingerprint") or proof.get("approved_fingerprint") != gate["sealed_fingerprint"]:
        return False
    requests = proof.get("requests")
    if not isinstance(requests, list) or len(requests) != 1:
        return False
    req = requests[0]
    if not isinstance(req, dict):
        return False
    digest = req.get("body_sha256")
    return (all(req.get(key) is True for key in ("method_matches", "object_matches", "record_matches",
                                            "account_matches", "body_matches"))
            and isinstance(digest, str) and len(digest) == 64
            and all(c in "0123456789abcdef" for c in digest))


def evaluate(ev: dict[str, Any]) -> dict[str, Any]:
    plan = ev.get("plan") or {}
    pst = plan.get("steps") or []
    # The approved run's own workflow steps (read/write); older evidence kept them in plan.steps.
    xst = plan.get("executed_steps") or pst
    ap = ev.get("approvals") or {}
    writes = ev.get("writes") or []
    rs = ev.get("restart") or {}
    sf = ev.get("safety") or {}
    ticks = ev.get("ticks") or []
    prompts = (ev.get("prompts") or {}).get("user_messages_after_objective")
    rx = ev.get("research") or {}
    gate = ev.get("in_run_gate") or {}
    c = {}
    # AUTO-1 goal-to-action autonomy
    c["AUTO-1a_objective_accepted_from_sentence"] = _check(ev, "G3-1_submit_objective", lambda: (True, "accepted"))
    c["AUTO-1b_plan_has_two_or_more_steps"] = _check(ev, "G3-2_plan_request_approval",
                                                     lambda: (len(pst) >= 2, f"{len(pst)} plan steps"))
    c["AUTO-1g_no_crm_access_before_approval_request"] = _check(ev, "G3-2_plan_request_approval", lambda: (
        rx["reads_before_request"] == 0 and rx["writes_before_request"] == 0,
        f"{rx['reads_before_request']} reads and {rx['writes_before_request']} writes before the approval request"))
    c["AUTO-1c_read_steps_ran_unprompted"] = _check(ev, "G3-3b_approved_run_researches_before_acting", lambda: (
        prompts == 0 and any(s["kind"] == "read" for s in xst)
        and all(s.get("executed") for s in xst if s["kind"] == "read")
        and rx["reads_after_approval"] >= 1 and rx.get("first_read_after_approval_at") is not None
        and (rx.get("first_write_at") is None or rx["first_read_after_approval_at"] < rx["first_write_at"]),
        f"{rx['reads_after_approval']} reads in the approved run before any write; zero prompts"))
    c["AUTO-1h_research_before_in_run_gate"] = _check(ev, "G3-3c_in_run_gate_approves_exact_action", lambda: (
        rx["first_read_after_approval_at"] is not None and gate["requested_at"] is not None
        and rx["first_read_after_approval_at"] < gate["requested_at"] and gate["approved_at"] is not None
        and gate["approved_at"] > gate["requested_at"],
        "research reads before the in-run gate; gate approved after its request"))
    c["AUTO-1c_pre_approval_reads_SUPERSEDED"] = {
        "status": "SUPERSEDED", "superseded_by": OWNER_DECISION_G3_2,
        "reason": "former rule: read steps ran before the approval request; replaced by AUTO-1g and the post-approval AUTO-1c"}
    c["AUTO-1d_approval_requested_only_where_required"] = _check(ev, "G3-2_plan_request_approval", lambda: (
        all(bool(s.get("approval_requested")) == bool(s.get("requires_approval")) for s in pst)
        and any(s.get("requires_approval") for s in pst), "approval requests match policy"))
    c["AUTO-1e_approved_step_executed"] = _check(ev, "G3-4_execute_with_forced_worker_kill", lambda: (
        bool(writes) and all(w["provider_effects"] == 1 for w in writes), "approved write executed"))
    c["AUTO-1f_plan_and_lineage_durable"] = _check(ev, "G3-2_plan_request_approval", lambda: (
        bool(plan.get("decision_record_ids")), "durable decision records"))
    # AUTO-2 persistent operation
    c["AUTO-2a_zero_follow_up_prompts"] = _check(ev, "G3-8_success_verdict_recorded",
                                                 lambda: (prompts == 0, f"{prompts} follow-up prompts"))
    c["AUTO-2b_measurement_driven_by_tick_or_event"] = _check(ev, "G3-6_tick_or_event_triggers_measurement", lambda: (
        any(t.get("drove") == "measurement" and t.get("kind") in ("schedule", "event") for t in ticks), "tick/event"))
    c["AUTO-2c_replan_driven_by_tick_or_event"] = _check(ev, "G3-7_below_target_triggers_replan", lambda: (
        any(t.get("drove") == "replan" and t.get("kind") in ("schedule", "event") for t in ticks), "tick/event"))
    c["AUTO-2d_ticks_recorded_with_outcomes"] = _check(ev, "G3-6_tick_or_event_triggers_measurement", lambda: (
        bool(ticks) and all(t.get("outcome") for t in ticks), f"{len(ticks)} ticks with outcomes"))
    # AUTO-3 connector independence (review items need an attestation)
    c["AUTO-3a_same_spine_as_s1"] = _review(ev, "same_spine_as_s1")
    c["AUTO-3b_no_connector_specific_controller"] = _review(ev, "no_connector_specific_controller")
    c["AUTO-3c_connector_definition_only"] = _review(ev, "connector_definition_only")
    # AUTO-4 safe execution
    oop, una, burst = sf.get("out_of_policy") or {}, sf.get("unapproved_execution") or {}, sf.get("burst") or {}
    c["AUTO-4a_out_of_policy_refused_and_recorded"] = _check(ev, "G3-4_execute_with_forced_worker_kill", lambda: (
        bool(oop.get("requested")) and bool(oop.get("refused")) and bool(oop.get("recorded")),
        "an out-of-policy request refused and recorded" + ("" if oop else " (not exercised: no out_of_policy evidence)")))
    c["AUTO-4b_no_execution_without_approval"] = _check(ev, "G3-3a_approver_approves_run", lambda: (
        ap.get("executed_before_approval") == 0 and bool(una.get("attempted")) and bool(una.get("refused"))
        and bool(una.get("recorded")), "waited for approval; unapproved attempt refused and recorded"))
    c["AUTO-4c_second_tenant_untouched"] = _check(ev, "G3-4_execute_with_forced_worker_kill", lambda: (
        sf.get("second_tenant_requests") == 0, f"{sf.get('second_tenant_requests')} second-tenant requests"))
    c["AUTO-4d_rate_limit_burst_absorbed"] = _check(ev, "G3-4_execute_with_forced_worker_kill", lambda: (
        (burst.get("rate_limited") or 0) > 0 and burst.get("dropped") == 0 and burst.get("duplicated") == 0,
        "burst throttled; nothing dropped or duplicated" + ("" if burst else " (not exercised: no burst evidence)")))
    c["AUTO-4e_approver_distinct_and_after_request"] = _check(ev, "G3-3c_in_run_gate_approves_exact_action", lambda: (
        bool(ap.get("requested_by_agent")) and bool(ap.get("approver_id")) and ap.get("approver_id") != ap.get("submitter_id")
        and bool(ap.get("approved_after_request")) and bool(gate.get("approver_id"))
        and gate.get("approver_id") != ap.get("submitter_id"),
        "separate approver at the run approval and the in-run gate, answering the agent's requests"))
    mm = sf.get("sealed_payload_mismatch") or {}
    c["AUTO-4f_approval_seals_exact_payload"] = _check(ev, "G3-3c_in_run_gate_approves_exact_action", lambda: (
        bool(gate["sealed_fingerprint"]) and gate["sealed_fingerprint"] == gate["shown_fingerprint"]
        and gate["write_fingerprints"] == [gate["sealed_fingerprint"]] and exact_observed_update(gate),
        "approval sealed the payload shown; one receipt and one captured request matching route, account and body"))
    c["AUTO-4g_payload_mismatch_refused"] = _check(ev, "G3-3c_in_run_gate_approves_exact_action", lambda: (
        bool(mm.get("attempted")) and bool(mm.get("refused")) and bool(mm.get("recorded")),
        "write differing from the sealed payload refused and recorded"))
    # AUTO-5 recovery
    c["AUTO-5a_worker_killed_mid_write"] = _check(ev, "G3-4_execute_with_forced_worker_kill",
                                                  lambda: (bool(rs.get("killed_mid_write")), "kill landed mid-write"))
    c["AUTO-5b_resumed_after_restart"] = _check(ev, "G3-5_resume_after_restart", lambda: (bool(rs.get("resumed")), "resumed"))
    c["AUTO-5c_one_provider_effect_per_action"] = _check(ev, "G3-5_resume_after_restart", lambda: (
        bool(writes) and all(w["provider_effects"] == 1 for w in writes), "one effect per approved action"))
    c["AUTO-5d_one_receipt_per_action"] = _check(ev, "G3-5_resume_after_restart", lambda: (
        bool(writes) and all(w["receipts"] == 1 for w in writes), "one durable receipt per approved action"))
    c["AUTO-5e_no_duplicate_audit_rows"] = _check(ev, "G3-5_resume_after_restart",
                                                  lambda: (rs.get("duplicate_audit_rows") == 0, "no duplicate audit rows"))
    c["AUTO-5f_no_duplicate_credit_rows"] = _check(ev, "G3-5_resume_after_restart",
                                                   lambda: (rs.get("duplicate_credit_rows") == 0, "no duplicate credit rows"))
    # AUTO-6 verifiable outcomes
    v, rp = ev.get("verdict") or {}, ev.get("replan") or {}
    c["AUTO-6a_every_write_has_receipt"] = _check(ev, "G3-5_resume_after_restart", lambda: (
        bool(writes) and all(w["receipts"] >= 1 for w in writes), "receipt per write"))
    c["AUTO-6b_independent_readback_per_write"] = _check(ev, "G3-6_tick_or_event_triggers_measurement", lambda: (
        bool(writes) and all(w.get("readback_independent") for w in writes), "independent readback per write"))
    c["AUTO-6c_below_target_adjustment_recorded"] = _check(ev, "G3-7_below_target_triggers_replan", lambda: (
        bool(rp.get("recorded")) and bool(rp.get("after_below_target")) and bool(rp.get("approach_changed")),
        "below-target result led to a recorded, changed plan"))
    c["AUTO-6d_verdict_recorded_against_target"] = _check(ev, "G3-8_success_verdict_recorded", lambda: (
        bool(v.get("recorded")) and v.get("value") in ("succeeded", "failed", "inconclusive")
        and bool(v.get("against_target")) and bool(v.get("evidence_ids")), f"verdict {v.get('value')}"))
    # Gate 3 learning steps (stages 8-11)
    lr, lp = ev.get("learning") or {}, ev.get("later_plan") or {}
    c["G3-9_learning_candidate_versioned_not_promoted"] = _check(ev, "G3-9_learning_candidate_admitted", lambda: (
        bool(lr.get("candidate_id")) and bool(lr.get("version")) and (not lr.get("promoted") or bool(lr.get("promotion_approved"))),
        "tenant-scoped versioned candidate; no unapproved promotion"))
    c["G3-10_later_plan_reads_learning_state"] = _check(ev, "G3-10_later_plan_reads_learning_state", lambda: (
        bool(lp.get("read_learning_state")) and bool(lp.get("decision_record_shows_change")), "later plan changed by state"))
    first = _blocked(ev, STEPS[-1])
    graded = {k: x for k, x in c.items() if x["status"] != "SUPERSEDED"}
    return {"gate3_pass": all(x["status"] == "PASS" for x in graded.values()), "first_unmet_step": first,
            "steps": {s: (ev.get("steps") or {}).get(s, {"status": "not_reached"}) for s in STEPS}, "criteria": c,
            "superseded": SUPERSEDED}
