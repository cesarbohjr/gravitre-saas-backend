"""G3-3c for the isolated Case P crash runner. No raw observations leave scratch."""
from datetime import datetime
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import runpy
import sys

STEP = "G3-3c_in_run_gate_approves_exact_action"
CHECKS = (
    "AUTO-1h_research_before_in_run_gate", "AUTO-4e_approver_distinct_and_after_request",
    "AUTO-4f_approval_seals_exact_payload", "AUTO-4g_payload_mismatch_refused",
)
POST = {
    "one_exact_create_seal", "durable_approved_gate", "receipt_fingerprint_matches_seal",
    "one_correlated_provider_post", "full_provider_body_matches_approval",
    "approval_and_dispatch_precede_provider_post",
}


def exact_observed_create(gate):
    # Explicitly require every independently observed component. Never fall back
    # to the UPDATE matcher or accept a caller-supplied success flag.
    proof = gate.get("observed_create")
    return ("observed_update" not in gate and isinstance(proof, dict)
            and set(proof) == POST and all(value is True for value in proof.values())
            and gate.get("receipt_matches_created_record") is True)


def create_evaluator(raw):
    """Derive the POST variant from the pinned evaluator. Keep its PATCH file intact."""
    if sha256(raw).hexdigest() != "6e46e6a7a817599ceeb3f4c15b731b52c8d8db6fc610d68e2173e745b2baf16e":
        raise ValueError("Unreviewed S2 evaluator")
    source = raw.decode()
    needle = "and exact_observed_update(gate),"
    if source.count(needle) != 1:
        raise ValueError("Expected the original AUTO-4f transport predicate")
    # The shown, sealed and receipt fingerprint conditions remain identical.
    return source.replace(needle, "and exact_observed_create(gate),") + (
        "\nfrom m1_create_approval import exact_observed_create\n")


def epoch(raw):
    value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("Missing timezone")
    return value.timestamp()


def observe(client, *, org, run, workspace, goal, revision, submitter, reviewer, selection,
            requested, shown, seals, record, fingerprints, capture):
    """Read the original decision, never infer its actor/time from a recovered receipt."""
    if not (all((org, run, workspace, goal, revision, submitter, reviewer, record))
            and reviewer != submitter and len(shown) == len(seals) == 1
            and selection.get("gateId") and selection.get("evidenceFingerprint")
            and selection["gateId"] == seals[0].get("gate_node_id")):
        return {}
    approvals = (client.table("run_approvals").select("approver_id")
                 .eq("org_id", org).eq("run_id", run).eq("status", "approved")
                 .limit(2).execute().data or [])
    steps = (client.table("workflow_steps").select("output_snapshot,completed_at")
             .eq("org_id", org).eq("run_id", run).eq("step_id", selection["gateId"])
             .eq("step_type", "approval").eq("status", "completed").limit(2).execute().data or [])
    receipts = (client.table("write_invoke_idempotency").select("verified_record_id,dispatch_committed_at")
                .eq("org_id", org).eq("authority_run_id", run).limit(2).execute().data or [])
    if len(approvals) != 1 or approvals[0].get("approver_id") != reviewer or len(steps) != 1 or len(receipts) != 1:
        return {}
    decision = steps[0].get("output_snapshot") or {}
    target = decision.get("objective_target_confirmation") or {}
    expected = dict(runId=run, objectiveId=goal, parentRevisionId=revision, environmentId=workspace,
                    actorId=reviewer, gateId=selection["gateId"], evidenceFingerprint=selection["evidenceFingerprint"])
    if (decision.get("approved") is not True or decision.get("decision") != "approved"
            or any(target.get(k) != v for k, v in expected.items())):
        return {}
    try:
        approved = epoch(steps[0]["completed_at"])
        if not (type(requested) in (int, float) and math.isfinite(requested)
                and 0 < requested < epoch(target["confirmedAt"]) <= approved
                <= epoch(receipts[0]["dispatch_committed_at"])):
            return {}
    except (TypeError, KeyError, AttributeError, ValueError, OverflowError, OSError):
        return {}
    return dict(approved_at=approved, approver_id=target["actorId"],
                shown_fingerprint=shown[0].get("fingerprint"), sealed_fingerprint=seals[0].get("fingerprint"),
                write_fingerprints=fingerprints, observed_create=capture,
                receipt_matches_created_record=receipts[0].get("verified_record_id") == str(record))


def prepare(driver, evaluator):
    # Insert only at the CREATE-specific exit, after the existing six POST checks
    # and the same-run safety probe, before the scheduler or final grading.
    anchor = '    if local_pass and os.environ.get("S2_P_SCHEDULER") == "1":'
    if driver.count(anchor) != 1 or driver.count("\nimport auto_acceptance\n") != 1:
        raise ValueError("Unreviewed CREATE driver")
    driver = driver.replace("\nimport auto_acceptance\n", "\nimport auto_acceptance_create as auto_acceptance\n")
    extra = '''    if CASE != "P" or P_ARM not in ("crash", "approve") or N_CONTROL:
        raise RuntimeError("Only the isolated P crash pair may use the CREATE evaluator")
    from m1_create_approval import STEP, observe, exact_observed_create
    if run_id == gate_run["id"] and gate_run["status"] == IN_RUN_GATE and showable:
        GATE.update(observe(
            _svc(), org=requester_org, run=run_id, workspace=qualification_environment_id,
            goal=oid, revision=OBSERVED.get("revision_id"), submitter=requester_id, reviewer=approver_id,
            selection=selection, requested=GATE.get("requested_at"), shown=shown, seals=seals, record=rid,
            fingerprints=_write_fingerprints(run_id, shown_fp[0] if len(shown_fp) == 1 else None),
            capture=P_RESULT["exact_create_capture"]))
    probe = P_RESULT["safety"]
    if all(probe.get(k) is True for k in (
            "same_run_probe", "altered_seal_refused_recorded", "negative_zero_provider_writes")):
        SAFETY_EXTRA["sealed_payload_mismatch"] = dict(attempted=True, refused=True, recorded=True)
    _mark(STEP, bool(GATE.get("approver_id") and exact_observed_create(GATE)
                     and GATE.get("sealed_fingerprint") == GATE.get("shown_fingerprint")
                     and GATE.get("write_fingerprints") == [GATE.get("sealed_fingerprint")]),
          "Case P signed in-run approval and single captured CREATE")
'''
    return driver.replace(anchor, extra + anchor), create_evaluator(evaluator)


def require_grade(result, oracle, sha, tree):
    report = result.get("registered_oracle") or {}
    if not (result.get("arm") == "crash" and result.get("checkout") == sha and result.get("tree") == tree
            and result.get("mechanics_pass") is True and result.get("adaptive_observed") is True
            and oracle["validate"](report) and report["steps"][STEP] == "done"
            and all(report["criteria"][key] == "PASS" for key in CHECKS)):
        raise ValueError("CREATE approval evidence incomplete or failed")


if __name__ == "__main__":
    oracle = runpy.run_path(str(Path(__file__).resolve().parents[1] / "m1-unattended" / "registered_oracle.py"))
    require_grade(json.loads(Path(sys.argv[1]).read_text()), oracle, os.environ["GITHUB_SHA"], os.environ["M1_TREE"])
    print("Case P G3-3c exact CREATE approval PASS", *CHECKS)
