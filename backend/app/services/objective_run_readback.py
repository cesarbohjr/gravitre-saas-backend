"""Read-only Goal / assistant links from the same workspace, claim and receipt."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import logging
from typing import Any

from app.core.asked_once import asked_again, asked_together
from app.plays.outcomes import PLAY_BUSINESS_RESULT_EVENT
from app.services.execution_outcome import is_terminal_run_status
from app.services.objective_execution_scope import objective_environment_id
from app.services.run_stop_reason import stop_reasons
from app.services.objective_performance_intelligence import (
    _indexed, _lineage, _map, _time, _uuid, qualified_objective_decisions,
)

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def run_stages(client: Any, org: str, runs: list[dict]) -> dict[str, str]:
    """What each run stored as "running" is doing when it isn't carrying out a step: "queued", "waiting_on_app", or "verifying" its change.

    Waiting on the app: the change made by the step under way was sent, and the app hasn't answered.
    Verifying: the connected app has accepted the change made by the step under way, which hasn't finished because
    it is reading the change back. Nothing is stored and nothing is decided from this. A run left out is only
    running, as far as can be told; so is every run when this can't be read.
    """
    running = [str(run["id"]) for run in runs if run.get("status") == "running"][:100]  # Any more are only called running.
    if not running:
        return {}
    try:
        rows = (client.table("workflow_steps").select("run_id,status,started_at")
                .eq("org_id", org).in_("run_id", running).limit(1000).execute().data or [])
        if len(rows) >= 1000:  # Some may be missing.
            return {}
        steps: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            steps[str(row["run_id"])].append(row)
        stages, under_way = {}, {}
        for rid in running:
            now = [step for step in steps[rid] if step.get("status") == "running"]
            if all(step.get("status") == "pending" and not step.get("started_at") for step in steps[rid]):
                stages[rid] = "queued"
            elif len(now) == 1 and _time(now[0].get("started_at")):
                under_way[rid] = _time(now[0]["started_at"])
        if under_way:
            accepted = (client.table("write_invoke_idempotency").select("authority_run_id,status,dispatch_committed_at,updated_at").eq("org_id", org)
                        .in_("status", ["completed", "in_progress"]).in_("authority_run_id", list(under_way))
                        .gte("updated_at", min(under_way.values()).isoformat()).limit(1000).execute().data or [])
            for row in accepted:
                rid = str(row["authority_run_id"])
                if _time(row["updated_at"]) < under_way[rid]:
                    continue
                if row["status"] == "in_progress":
                    if row.get("dispatch_committed_at"):
                        stages[rid] = "waiting_on_app"  # Even if the step's earlier change was answered.
                else:
                    stages.setdefault(rid, "verifying")
        return stages
    except Exception as exc:
        logger.warning("Run stages unavailable (%s)", type(exc).__name__)
        return {}


def _links(client: Any, org: str, environment: str, goal: dict, run_id: str | None,
           viewer_id: str | None = None) -> dict | None:
    from app.services.objective_capability_composer import load_objective
    from app.services.objective_review_eligibility import outdated_runs, viewer_can_approve

    objective = goal.get("id")
    workspace = objective_environment_id(client, org, environment, goal)
    revision = _map(goal.get("plan")).get("id")
    if not workspace or not revision or goal.get("org_id") != org or not objective or _uuid(objective) != objective:
        return None

    # What a waiting run was sealed for, without the rest of its large snapshot.
    sealed = ",sealed:definition_snapshot->_core_objective_binding" if asked_together(client) else ""
    query = (client.table("workflow_runs")
             .select("id,org_id,parameters,triggered_by,environment,environment_id,status,approval_status,required_approvals,approver_roles" + sealed)
             .eq("org_id", org).eq("environment", environment).eq("environment_id", workspace)
             .eq("parameters->>_core_objective_environment", workspace)
             .eq("parameters->play->>objective_id", objective))
    if run_id:
        query = query.eq("id", run_id)
    runs = query.order("created_at", desc=True).limit(51).execute().data or []
    window = runs[:50]
    # Parameters alone are not lineage. Check the reverse Play link, historical
    # plan, deterministic claim, installation identity and workspace.
    plays = _indexed(client, "play_runs", org, {
        str(_map(_map(r.get("parameters")).get("play")).get("run_id")) for r in window
    })
    wanted = {str(_map(_map(p.get("metadata")).get("objective_execution")).get("revision")) for p in plays.values()}
    known = {p["id"]: p for p in goal.get("planRows") or [] if p.get("org_id") == org and p.get("id") in wanted}
    plans = {**known, **_indexed(client, "goal_plans", org, wanted - set(known))}
    linked = {}
    for run in window:
        rid = run.get("id")
        if run.get("org_id") != org or (run_id and rid != run_id) or rid in linked:
            return None
        play = plays.get(_map(_map(run.get("parameters")).get("play")).get("run_id"), {})
        plan = plans.get(_map(_map(play.get("metadata")).get("objective_execution")).get("revision"), {})
        lineage = _lineage(run, play, plan, workspace, environment, require_approval=False)
        if not lineage or lineage[0] != objective:
            continue
        linked[rid] = dict(runId=rid, playRunId=play["id"], playKey=play.get("play_key"), planRevisionId=plan.get("id"), status=run.get("status"),
                           approvalStatus=run.get("approval_status"), approvals=[], approvalsTruncated=False,
                           verifiedOutcomes=None)
        if viewer_id:
            linked[rid]["viewerCanApprove"] = viewer_can_approve(client, org, run, viewer_id)

    listed = [run for run in window if run.get("id") in linked]
    if sealed:
        listed = [{**run, "definition_snapshot": {"_core_objective_binding": run["sealed"]}} if "sealed" in run else run for run in listed]
    for rid in outdated_runs(client, org, listed):
        linked[rid]["planChanged"] = True

    partial = len(linked) != len(window) or len(runs) > 50
    if linked:
        for rid, stop in stop_reasons(client, org, {rid: r["status"] for rid, r in linked.items()}).items():
            linked[rid]["stopReason"] = stop
        for rid, stage in run_stages(client, org, [run for run in window if run.get("id") in linked]).items():
            linked[rid]["stage"] = stage
        approvals = (client.table("approvals").select("id,run_id,org_id,status").eq("org_id", org)
                     .eq("type", "workflow").in_("run_id", list(linked))
                     .order("requested_at", desc=True).limit(501).execute().data or [])
        for row in approvals[:500]:
            if (row.get("org_id") == org and row.get("run_id") in linked and _uuid(row.get("id"))
                    and row.get("status") in {"pending", "approved", "rejected"}
                    # Cancelled while it waited: its request is still stored as pending, and nobody can decide it any more.
                    and not (row["status"] == "pending" and is_terminal_run_status(linked[row["run_id"]]["status"]))):
                linked[row["run_id"]]["approvals"].append({"approvalId": row["id"], "status": row["status"]})
        if len(approvals) > 500:
            for record in linked.values():
                record["approvalsTruncated"] = True

        rows = (client.table("intelligence_outcome_events").select("*").eq("org_id", org)
                .eq("outcome_event", PLAY_BUSINESS_RESULT_EVENT).eq("metadata->>objective_id", objective)
                .in_("workflow_run_id", list(linked)).limit(501).execute().data or [])
        start = _time(goal.get("created_at"))
        if len(rows) > 500 or start is None:
            partial = True
        elif any(_map(row.get("metadata")).get("verification_state") in {"VERIFIED SUCCESS", "VERIFIED FAILURE"}
                 for row in rows):
            # Reuse the existing independent source, approval, generation and
            # commitment checks. Never publish the ACTIONED receipt by itself.
            decisions, exclusions = qualified_objective_decisions(
                client, org, environment, workspace, {objective}, rows, start, _now())
            partial = partial or bool(exclusions)
            effects = defaultdict(list)
            for item in decisions:
                effects[item["workflowRunId"]].append(dict(
                    receiptId=item["receiptId"], outcomeId=item["resultId"], verifiedAt=item["measuredAt"],
                    result="success" if item["won"] else "failure"))
            for rid, results in effects.items():
                linked[rid]["verifiedOutcomes"] = results

    with asked_again():  # Read anew: this notices a plan or environment that changed since the page began.
        current = load_objective(client, org, objective)
        if (not current or current.get("org_id") != org or _map(current.get("plan")).get("id") != revision
                or objective_environment_id(client, org, environment, current) != workspace):
            return None
    return {"status": "available", "truncated": len(runs) > 50, "runs": list(linked.values()),
            "partial": partial, "environmentId": workspace}


def linked_progress(client: Any, org: str, environment: str, goal: dict, viewer_id: str | None = None) -> dict:
    try:
        result = _links(client, org, environment, goal, None, viewer_id)
    except Exception as exc:
        logger.warning("Goal links unavailable (%s)", type(exc).__name__)
        result = None
    if not result:
        return {"linkedRecords": {"status": "unavailable", "truncated": False, "runs": []},
                "attributionStatus": "unavailable"}
    return {"linkedRecords": {k: result[k] for k in ("status", "truncated", "runs")},
            "attributionStatus": "partial" if result["partial"] else "available"}


def readout_binding(client: Any, org: str, environment: str, run_id: str, params: dict) -> dict:
    from app.services.objective_progress_read import authorize_objective_read

    objective = _uuid(_map(params.get("play")).get("objective_id"))
    if not objective or not params.get("_core_objective_environment"):
        return {}
    try:
        goal = authorize_objective_read(client, org, environment, objective)
        result = _links(client, org, environment, goal, run_id)
        if not result or len(result["runs"]) != 1 or result["environmentId"] != params["_core_objective_environment"]:
            return {}
        binding = {"objectiveId": objective, "environmentId": result["environmentId"]}
        receipts = {e["receiptId"] for e in result["runs"][0]["verifiedOutcomes"] or []}
        if not result["partial"] and len(receipts) == 1:
            binding["receiptId"] = receipts.pop()
        return binding
    except Exception as exc:
        logger.warning("Outcome links unavailable (%s)", type(exc).__name__)
        return {}


def _sdk_field_proof(step: dict, receipt: dict, args: dict, source: dict) -> bool:
    """Match only the SDK verifier's persisted, value-free comparisons to this sealed dispatch."""
    from app.connectors.sdk.registry import get_public_partner_verification
    from app.services.outcome_verification import evidence_is_verified

    snapshot = _map(step.get("output_snapshot"))
    proof = _map(snapshot.get("verification"))
    action = receipt["invoke_action"]
    declaration = get_public_partner_verification(action)
    if (not declaration or not evidence_is_verified(proof) or proof.get("method") != "sdk_field_assert"
            or proof.get("follow_up_attempted") is not True or proof.get("detail") != "follow_up_fields_confirmed"
            or snapshot.get("outcome_verified") is not True or proof.get("action") != action
            or proof.get("read_action") != f"{action.split('.', 1)[0]}.{declaration.read_action}"):
        return False
    record = source["record_id"]
    if (not record or str(args.get(declaration.record_id_param)) != record
            or proof.get("resource_id") != record or proof.get("entity_id") != record):
        return False
    committed, verified = _time(receipt.get("dispatch_committed_at")), _time(proof.get("verified_at"))
    if not committed or not verified or not committed <= verified <= _now():
        return False
    fields = sorted(set(declaration.fields).intersection(args))
    comparisons = proof.get("compared")
    if (not fields or proof.get("field") != ",".join(fields) or not isinstance(comparisons, list)
            or len(comparisons) != len(fields)):
        return False
    return sorted(
        c["field"] for c in comparisons
        if isinstance(c, dict) and c.get("observed_present") is True and c.get("match") is True
        and isinstance(c.get("field"), str)
    ) == fields


def awaiting_sealed_readback(client: Any, org: str, run: dict, steps: list[dict]) -> bool:
    return _check_sealed_step(client, org, run, steps, settled=False)


def has_sealed_write(params: dict, steps: list[dict]) -> bool:
    from app.services.gate_write_seal import GATE_SEALS_KEY, SEAL_SPENT_KEY
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY

    return bool(_map(params.get(APPROVAL_SCOPE_KEY)).get(GATE_SEALS_KEY)) or any(
        SEAL_SPENT_KEY in _map(step.get("output_snapshot")) for step in steps
    )


def completed_sealed_readback(client: Any, org: str, run: dict, steps: list[dict]) -> bool:
    return _check_sealed_step(client, org, run, steps, settled=True)


def _check_sealed_step(client: Any, org: str, run: dict, steps: list[dict], *, settled: bool) -> bool:
    """Bind the inline check to the exact attempt that spent the approval.

    Read the persisted spend only. Never call gate_seal_is_current from a GET:
    that admission function can itself spend the seal.
    """
    from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG, measurement_source
    from app.services.gate_write_seal import SEAL_SPENT_KEY, matching_gate_seal, seal_for_node
    from app.services.objective_outcome_receipts import committed_receipt_row
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY

    expected = "completed" if settled else "running"
    if run.get("status") != expected or run.get("approval_status") != "approved" or run.get("org_id") != org:
        return False
    params = _map(run.get("parameters"))
    try:
        if settled:
            current = [s for s in steps if seal_for_node(params, s.get("step_id"))]
        else:
            current = [s for s in steps if s.get("status") == expected]
        if len(current) != 1:
            return False
        step = current[0]
        if (not step.get("id") or step.get("status") != expected
                or step.get("run_id") != run["id"] or step.get("org_id") != org
                or (not settled and step.get("output_snapshot"))):
            return False
        node = step.get("step_id")
        seal = seal_for_node(params, node)
        if not seal or not node or not seal.get("gate_node_id"):
            return False
        gates = [s for s in steps if s.get("step_id") == seal["gate_node_id"]]
        if not gates or gates[-1].get("status") != "completed":
            return False
        gate = gates[-1]
        if gate.get("run_id") != run["id"] or gate.get("org_id") != org:
            return False
        decision = _map(gate.get("output_snapshot"))
        shown = _map(decision.get("approval_context")).get("proposed_writes") or []
        if (step["step_index"] <= gate["step_index"] or decision.get("approved") is not True
                or decision.get("decision") != "approved" or decision.get(SEAL_SPENT_KEY) != step["id"]
                or {k: v for k, v in seal.items() if k != "gate_node_id"} not in shown):
            return False
        actions = (client.table("write_invoke_idempotency").select("invoke_action").eq("org_id", org)
                   .eq("authority_run_id", run["id"]).eq("status", "completed").limit(2).execute().data or [])
        if len(actions) != 1:
            return False
        action = actions[0]["invoke_action"]
        receipt = committed_receipt_row(client, org, run["id"], action)
        original = _map(receipt).get("original_args")
        if not isinstance(original, dict):
            return False
        args = original.copy()
        source = measurement_source(args.pop(RECEIPT_SOURCE_ARG, None))
        if (not source or source["environment"] != run["environment"]
                or source["connector_id"] != receipt.get("connector_id")
                or args.get("connector_id") != source["connector_id"]):
            return False
        if matching_gate_seal(params.get(APPROVAL_SCOPE_KEY), action, args, node) != seal:
            return False
        return not settled or _sdk_field_proof(step, receipt, args, source)
    except Exception as exc:
        logger.warning("Sealed readback state unavailable (%s)", type(exc).__name__)
        return False
