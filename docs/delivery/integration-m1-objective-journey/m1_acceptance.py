"""M1 acceptance verdict over a disposable-stack readback (Platform Integration, test-only).

This module decides whether one readback proves M1: one governed run, one confirmed
provider effect, one durable receipt, and one independently measured result bound to
that receipt and original action (and recommendation where applicable), read from
the same connector, environment, account and record the write changed, with a replay
that changes nothing.

It does not import the product. It re-derives every decision from the raw rows so
that it can check the product's own credit, not trust it.

Readback shape (keys mirror the real tables and the Nango/Freshservice stand-in):

    {
      "source": "fixture" | "registered",
      "profile": "recommendation" (default) | "frozen_sla",
      # Only frozen_sla: independently read prepared plan + persisted execute claim + Nexus observations:
      "sla_scope": {"objective_id", "statement", "metric_key", "revision_id",
                    "executed_revision_id", "environment_id", "executed_environment_id", "plan_unchanged",
                    "eligible_writes", "selected_write"},
      "nexus": {"reviewer_mode", "model_calls", "attestations"},
      "selftest_switches": [...],            # any JOURNEY_SELFTEST_* in force
      "candidate": {"sha": ..., "tree": ...},
      "run": {"id", "org_id", "objective_id", "requested_by", "status", "environment"},
      "approvals": [run_approvals rows: run_id, approver_id, status],
      "handoffs": [core_planner_step_handoffs rows: run_id, step_key, observed_recommendation_id],
      "provider_writes": [stand-in writes: ticket_id, connection_id, account, body],
      "receipts": [write_invoke_idempotency rows],
      "ledger": [intelligence_outcome_events rows: id, outcome_event, recommendation_id,
                 workflow_run_id, metadata (decisions: measurement_source {connector_id,
                 environment, account, record_id})],
      "replay": {"provider_writes", "receipts", "ledger"}, # reads after actual replay
      # frozen_sla adds org-wide "runs" plus each operation's captured snapshots:
      "recovery": {"scenario": ..., "replay": {"before", "after", ...},
                   "restart": {"before", "after", ...}, "install_retry": {"before", "interrupted", "after", ...},
                   "reinstall": {"before", "after", ...}},
    }

A fixture readback can qualify the assertions. Only a registered readback with no
diagnostic substitute (declared, or visible in the rows) for the reviewer, dispatch,
verification or measurement can return ``m1_accepted``.
"""
from __future__ import annotations

from typing import Any

FROZEN_SLA_STATEMENT = "Reduce SLA breaches by 20% this quarter"
FROZEN_SLA_WRITE = ("sla-rescue", "freshservice.tickets.update_status")

DECISION_STATES = {"VERIFIED SUCCESS", "VERIFIED FAILURE", "INCONCLUSIVE"}

# Each harness self-test switch stands in for one real part of the journey. Acceptance mode refuses all of
# them, and an unknown JOURNEY_SELFTEST_* name is refused as well.
SUBSTITUTES = {
    "JOURNEY_SELFTEST_ATTESTOR": "reviewer",          # test attestor + register_nexus_observed_handoff in place of Nexus
    "JOURNEY_SELFTEST_RATELIMIT": "dispatch",         # Freshservice connector bucket widened
    "JOURNEY_SELFTEST_WORKER_RUN_LOOKUP": "dispatch",  # worker loads the run in its own environment
    "JOURNEY_SELFTEST_ACTIONED": "verification",      # ACTIONED recorded for a verification_inconclusive run
    "JOURNEY_SELFTEST_MEASURE_PREFLIGHT": "measurement",  # measurement reader binds the read preflight
}
SELFTEST_RECOMMENDATION_PREFIX = "selftest-"


def diagnostic_substitutes(readback: dict[str, Any]) -> dict[str, Any]:
    """Substitutes declared by the harness and those visible in the rows themselves.

    Rows are checked so a readback cannot pass by leaving its switch list empty: a handoff
    attested by the self-test reviewer, or an ACTIONED row on a run that did not complete,
    is a substitute whatever the readback declares.
    """
    declared = {name: SUBSTITUTES.get(name, "unknown") for name in readback.get("selftest_switches") or []}
    run = readback.get("run") or {}
    run_id = str(run.get("id") or "")
    detected = []
    for h in readback.get("handoffs") or []:
        if str(h.get("run_id")) == run_id and str(h.get("observed_recommendation_id") or "").startswith(
                SELFTEST_RECOMMENDATION_PREFIX):
            detected.append({"part": "reviewer", "evidence": "handoff recommendation from the self-test attestor",
                             "observed_recommendation_id": h.get("observed_recommendation_id")})
    actioned = [r for r in readback.get("ledger") or [] if _state(r) == "ACTIONED"
                and str(r.get("workflow_run_id") or "") == run_id]
    if actioned and run.get("status") != "completed":
        detected.append({"part": "verification", "evidence": "ACTIONED recorded for a run that did not complete",
                         "run_status": run.get("status")})
    return {"declared": declared, "detected_from_rows": detected,
            "parts": sorted(set(declared.values()) | {d["part"] for d in detected})}


def _meta(row: dict[str, Any]) -> dict[str, Any]:
    meta = row.get("metadata")
    return meta if isinstance(meta, dict) else {}


def _state(row: dict[str, Any]) -> str:
    return str(_meta(row).get("verification_state") or "")


def _counted_success(row: dict[str, Any]) -> bool:
    meta = _meta(row)
    return (_state(row) == "VERIFIED SUCCESS" and meta.get("counted_in_total") is True
            and isinstance(meta.get("delta_value"), (int, float)) and not isinstance(meta.get("delta_value"), bool))


def credited_results(ledger: list[dict[str, Any]], actioned: dict[str, Any] | None,
                     receipt_id: str | None, run_id: str) -> list[dict[str, Any]]:
    """Counted successes bound to the one action, its own receipt and its own run."""
    if not actioned or not receipt_id:
        return []
    own = _meta(actioned).get("governed_receipt")
    out = []
    for row in ledger:
        meta = _meta(row)
        if not _counted_success(row) or str(meta.get("verified_from_actioned_outcome_id") or "") != str(actioned["id"]):
            continue
        receipt = meta.get("governed_receipt")
        if (isinstance(receipt, dict) and receipt == own and str(receipt.get("receiptId")) == receipt_id
                and str(receipt.get("runId")) == run_id and str(row.get("workflow_run_id") or "") == run_id):
            out.append(row)
    return out


def _credit_identity(rows: list[dict[str, Any]]) -> list[tuple[str, str, str, float]]:
    return sorted((str(r["id"]), str(_meta(r).get("decision_key")), str(_meta(r).get("metric_key")),
                   float(_meta(r)["delta_value"])) for r in rows)


RECOVERY_KEYS = ("provider_writes", "receipts", "runs", "ledger")
RECOVERY_SCENARIOS = {
    "clean": ("replay",),
    "restart": ("replay", "restart"),
    "reinstall": ("replay", "install_retry", "reinstall"),
    "restart_reinstall": ("replay", "restart", "install_retry", "reinstall"),
}


def _original_dispatch_fence(before: dict[str, Any], after: dict[str, Any]) -> bool:
    committed = before.get("dispatch_committed_at")
    generations = [row.get(key) for row in (before, after)
                   for key in ("claim_generation", "dispatch_claim_generation")]
    return (isinstance(committed, str) and bool(committed) and committed == after.get("dispatch_committed_at")
            and all(type(generation) is int and generation > 0 for generation in generations)
            and len(set(generations)) == 1)


def _recovery_checks(readback: dict[str, Any], run_id: str) -> dict[str, bool]:
    recovery = readback.get("recovery") or {}
    scenario = recovery.get("scenario")
    expected = RECOVERY_SCENARIOS.get(scenario)
    result = {"A8_recovery_scenario": bool(expected)}
    baseline = {key: readback.get(key) for key in RECOVERY_KEYS}
    for name in expected or ():
        entry = recovery.get(name) or {}
        before, after = entry.get("before"), entry.get("after")
        ok = all(isinstance(snap, dict) and all(isinstance(snap.get(k), list) for k in RECOVERY_KEYS)
                 for snap in (before, after))
        if ok and name == "replay":
            ok = (before == baseline == after and readback.get("replay") == after
                  and all(entry.get(k) is True for k in
                          ("approval_replayed", "execute_reused_claim", "measurement_replayed")))
        elif ok and name == "reinstall":
            ok = (before == baseline == after and all(entry.get(k) is True for k in
                  ("reused_workflow", "policy_unchanged", "measurement_replayed")))
        elif ok and name == "install_retry":
            ok = (before == entry.get("interrupted") == after and not any(before[k] for k in RECOVERY_KEYS)
                  and all(entry.get(k) is True for k in ("fault_reached", "reused_workflow", "policy_unchanged")))
        elif ok and name == "restart":
            earlier, later = before["receipts"], after["receipts"]
            killed = entry.get("killed_pid")
            workers = entry.get("worker_pids")
            identity = ("id", "authority_run_id", "idempotency_key", "invoke_action", "connector_id")
            ok = (
                type(killed) is int and killed > 0 and entry.get("kill_returncode") == -9
                and isinstance(workers, list) and bool(workers)
                and all(type(pid) is int and pid > 0 and pid != killed for pid in workers)
                and entry.get("worker_processed") is True
                and len(earlier) == len(later) == 1 and len(baseline["receipts"] or []) == 1
                and len(before["provider_writes"]) == 1
                and before["provider_writes"] == after["provider_writes"] == baseline["provider_writes"]
                and len(before["runs"]) == len(after["runs"]) == 1
                and before["runs"][0].get("id") == after["runs"][0].get("id") == run_id
                and before["runs"][0].get("status") != "completed"
                and after["runs"][0].get("status") == "completed"
                and earlier[0].get("status") == "in_progress"
                and later[0].get("status") == "completed"
                # The stand-in already applied the write when the worker was killed.
                # Require the original pre-dispatch timestamp and generation throughout.
                and _original_dispatch_fence(earlier[0], later[0])
                and later == baseline["receipts"]
                and all(earlier[0].get(k) and earlier[0][k] == later[0].get(k) for k in identity)
                and not before["ledger"]
                and len(after["ledger"]) == 1 and _state(after["ledger"][0]) == "ACTIONED"
                and after["ledger"][0] in (baseline["ledger"] or [])
            )
        result[f"A8_{name}_evidence"] = bool(ok)
    return result


def evaluate(readback: dict[str, Any]) -> dict[str, Any]:
    run = readback.get("run") or {}
    run_id = str(run.get("id") or "")
    objective_id = str(run.get("objective_id") or "")
    checks: dict[str, dict[str, Any]] = {}

    def check(key: str, ok: bool, **detail: Any) -> bool:
        checks[key] = {"pass": bool(ok), **detail}
        return bool(ok)

    profile = readback.get("profile", "recommendation")
    sla = profile == "frozen_sla"
    scope = readback.get("sla_scope") or {}
    nexus = readback.get("nexus") or {}
    scope_ok = False
    if profile not in ("recommendation", "frozen_sla"):
        check("A0_acceptance_profile", False)
    if sla:
        write = list(FROZEN_SLA_WRITE)
        scope_ok = check(
            "A0_frozen_sla_scope",
            bool(objective_id and scope.get("objective_id") == objective_id
                 and scope.get("statement") == FROZEN_SLA_STATEMENT and scope.get("metric_key") == "sla_compliance"
                 and scope.get("revision_id") and scope["revision_id"] == scope.get("executed_revision_id")
                 and scope.get("environment_id") and scope["environment_id"] == scope.get("executed_environment_id")
                 and scope.get("plan_unchanged") is True
                 and scope.get("eligible_writes") == [write] and scope.get("selected_write") == write),
        )

    # A1 one run, approved by a distinct reviewer
    approvals = [a for a in readback.get("approvals") or [] if str(a.get("run_id")) == run_id]
    approved = [a for a in approvals if a.get("status") == "approved"]
    distinct = [a for a in approved if a.get("approver_id") and a.get("approver_id") != run.get("requested_by")]
    check("A1_one_run_separately_approved", bool(run_id) and run.get("status") == "completed"
          and bool(distinct) and (not sla or bool(run.get("requested_by"))),
          run_status=run.get("status"), approvals=len(approved), distinct_reviewers=len(distinct))

    # A2 exactly one confirmed provider effect
    writes = list(readback.get("provider_writes") or [])
    check("A2_one_confirmed_effect", len(writes) == 1, provider_writes=len(writes))

    # A3 exactly one durable receipt for the run, settled and committed in the same claim generation
    receipts = [r for r in readback.get("receipts") or [] if str(r.get("authority_run_id")) == run_id]
    receipt = receipts[0] if len(receipts) == 1 else None
    durable = bool(receipt and receipt.get("status") == "completed" and receipt.get("dispatch_committed_at")
                   and receipt.get("dispatch_claim_generation") == receipt.get("claim_generation"))
    check("A3_one_durable_receipt", durable, receipts=len(receipts),
          status=receipt.get("status") if receipt else None,
          settlement=((receipt or {}).get("result") or {}).get("settlement"))
    receipt_id = str(receipt["id"]) if durable else None
    action = str(receipt.get("invoke_action")) if receipt else None

    # A4 one ACTIONED row bound to the receipt, the original action and the original recommendation
    ledger = list(readback.get("ledger") or [])
    actioned_rows = [r for r in ledger if _state(r) == "ACTIONED" and str(r.get("workflow_run_id") or "") == run_id
                     and str(_meta(r).get("objective_id") or "") == objective_id]
    actioned = actioned_rows[0] if len(actioned_rows) == 1 else None
    gr = _meta(actioned).get("governed_receipt") if actioned else None
    recommendations = {str(h.get("observed_recommendation_id")) for h in readback.get("handoffs") or []
                       if str(h.get("run_id")) == run_id and h.get("observed_recommendation_id")}
    # Recommendation binding: "direct" when the ACTIONED row names it (column or metadata) and it matches the
    # run's handoff; "run_handoff" when the ledger leaves it empty and the run has exactly one handoff
    # recommendation, so run -> recommendation is unambiguous. Any other shape is unbound.
    named = (actioned.get("recommendation_id") or _meta(actioned).get("recommendation_id")) if actioned else None
    if named:
        rec = str(named) if recommendations == {str(named)} else None
        binding = "direct" if rec else "mismatch"
    elif len(recommendations) == 1:
        rec, binding = next(iter(recommendations)), "run_handoff"
    else:
        rec, binding = None, "unbound"
    action_receipt_bound = bool(
        actioned and receipt_id and isinstance(gr, dict) and str(gr.get("receiptId")) == receipt_id
        and str(gr.get("runId")) == run_id and gr.get("action") == action
        and _meta(actioned).get("objective_credit_basis") == "durable_receipt"
    )
    nexus_review = None
    if sla:
        check("A4_actioned_bound_to_receipt_action",
              action_receipt_bound and action == FROZEN_SLA_WRITE[1])
        run_handoffs = [h for h in readback.get("handoffs") or [] if str(h.get("run_id")) == run_id]
        replay = readback.get("replay") or {}
        # Require measured zeros, not absent fields, false booleans or an unset switch.
        no_nexus = check(
            "A4_frozen_sla_no_nexus",
            isinstance(readback.get("handoffs"), list) and not run_handoffs
            and nexus.get("reviewer_mode") == "not_configured"
            and all(type(nexus.get(k)) is int and nexus[k] == 0 for k in ("model_calls", "attestations"))
            and not any(r.get("recommendation_id") or _meta(r).get("recommendation_id")
                        for r in [*ledger, *(replay.get("ledger") or [])]
                        if str(r.get("workflow_run_id") or "") == run_id),
        )
        # No claim that a configured reviewer was observed declining.
        binding = "not_applicable" if scope_ok and no_nexus else "unproved"
        nexus_review = {"status": "N/A" if binding == "not_applicable" else "HOLD",
                        "reason": "no_qualifying_shortlist" if binding == "not_applicable" else "unproved",
                        "reviewer_mode": nexus.get("reviewer_mode")}
        rec = None
    else:
        check("A4_actioned_bound_to_receipt_action_recommendation", action_receipt_bound and rec is not None,
              recommendation_binding=binding,
              actioned_rows=len(actioned_rows),
              receipt_bound=bool(isinstance(gr, dict) and str(gr.get("receiptId")) == receipt_id),
              action_bound=bool(isinstance(gr, dict) and action and gr.get("action") == action),
              recommendation=rec, run_recommendations=sorted(recommendations))

    # A5 an independent measurement decided the result: a provider re-read after the receipt, not the write echo
    decisions = [r for r in ledger if actioned and _state(r) in DECISION_STATES
                 and str(_meta(r).get("verified_from_actioned_outcome_id") or "") == str(actioned["id"])]
    credited = credited_results(ledger, actioned, receipt_id, run_id)
    committed_at = str((gr or {}).get("committedAt") or "")

    def independent(row: dict[str, Any]) -> bool:
        meta = _meta(row)
        return (meta.get("source_of_record_verified") is True
                and meta.get("provider_acceptance_is_business_verification") is False
                and bool(meta.get("verification_method")) and bool(meta.get("evidence_ids"))
                and bool(committed_at) and str(meta.get("recorded_at") or "") > committed_at
                and all(v in (None, "") or str(v) == rec
                        for v in (row.get("recommendation_id"), meta.get("recommendation_id"))))
    check("A5_independent_measurement_bound", bool(credited) and all(independent(r) for r in credited),
          decisions=len(decisions), credited=len(credited),
          independent=sum(1 for r in credited if independent(r)))

    # A6 one credit per (receipt, metric): a duplicate counted success is never credit
    keys = [(str(_meta(r)["governed_receipt"]["receiptId"]), str(_meta(r).get("metric_key"))) for r in credited]
    claims = [str(_meta(r).get("claim_key")) for r in credited]
    check("A6_no_duplicate_credit", bool(credited) and len(keys) == len(set(keys)) and len(claims) == len(set(claims)),
          credited=len(credited), distinct_metrics=len(set(keys)))

    # A7 no credit outside the bound action (no verified-without-receipt, no other run, no other receipt)
    stray = [r for r in ledger if _counted_success(r) and r not in credited
             and str(_meta(r).get("objective_id") or "") == objective_id]
    check("A7_no_unbound_credit", not stray, stray=[str(r.get("id")) for r in stray])

    # A9 the measurement read the same source the authorized write changed. Each credited result must name
    # (redacted ids only) the connector, environment, provider account and record it re-read, and each must
    # equal the original write's. A missing value on either side is a failure: an unavailable or mismatched
    # source never earns credit. The write side comes from the receipt (connector_id), the run (environment),
    # the stand-in write (account, ticket) and the ACTIONED source candidates (record).
    write = writes[0] if len(writes) == 1 else {}
    candidate_ids = {str(c.get("record_id")) for c in _meta(actioned).get("source_record_candidates") or []
                     if isinstance(c, dict)} if actioned else set()
    expected_source = {
        "connector_id": (receipt or {}).get("connector_id"),
        "environment": run.get("environment"),
        "account": write.get("account"),
        "record_id": str(write.get("ticket_id")) if write.get("ticket_id") is not None
        and str(write.get("ticket_id")) in candidate_ids else None,
    }

    def source_gaps(row: dict[str, Any]) -> list[str]:
        seen = _meta(row).get("measurement_source")
        seen = seen if isinstance(seen, dict) else {}
        return [k for k, want in expected_source.items()
                if want in (None, "") or seen.get(k) in (None, "") or str(seen.get(k)) != str(want)]
    gaps = {str(r.get("id")): source_gaps(r) for r in credited}
    check("A9_measurement_source_matches_write", bool(credited) and not any(gaps.values()),
          write_side_missing=sorted(k for k, v in expected_source.items() if v in (None, "")),
          mismatched_or_missing=gaps)

    # A8 replay: same effect, same receipt, same measurement identity, no added credit
    replay = readback.get("replay")
    if replay is None:
        check("A8_replay_identical", False, reason="no replay readback")
    else:
        r_receipts = [r for r in replay.get("receipts") or [] if str(r.get("authority_run_id")) == run_id]
        r_ledger = list(replay.get("ledger") or [])
        r_actioned = [r for r in r_ledger if _state(r) == "ACTIONED" and str(r.get("workflow_run_id") or "") == run_id]
        r_credited = credited_results(r_ledger, actioned, receipt_id, run_id)
        check("A8_replay_identical",
              len(replay.get("provider_writes") or []) == len(writes)
              and [(str(r["id"]), r.get("status")) for r in r_receipts] == [(str(r["id"]), r.get("status")) for r in receipts]
              and [str(r["id"]) for r in r_actioned] == [str(r["id"]) for r in actioned_rows]
              and _credit_identity(r_credited) == _credit_identity(credited),
              provider_writes=len(replay.get("provider_writes") or []), receipts=len(r_receipts),
              actioned=len(r_actioned), credited=len(r_credited))

    if sla:
        for key, ok in _recovery_checks(readback, run_id).items():
            check(key, ok)

    assertions_pass = all(c["pass"] for c in checks.values())
    source = readback.get("source")
    substitutes = diagnostic_substitutes(readback)
    candidate = readback.get("candidate") or {}
    registered = (source == "registered" and not substitutes["parts"]
                  and bool(candidate.get("sha")) and bool(candidate.get("tree"))
                  and (not sla or (readback.get("recovery") or {}).get("scenario") == "restart_reinstall"))
    return {
        "assertions": checks,
        "assertions_pass": assertions_pass,
        "evidence_class": "registered" if registered else "fixture",
        "diagnostic_substitutes": substitutes,
        "m1_accepted": assertions_pass and registered,
        "label": ("M1 ACCEPTED" if assertions_pass and registered else
                  "FIXTURE: assertions qualified, not M1 acceptance" if assertions_pass else
                  "NOT ACCEPTED"),
        "failed": sorted(k for k, c in checks.items() if not c["pass"]),
        "recommendation_binding": binding,
        **({"nexus_review": nexus_review} if sla else {}),
    }
