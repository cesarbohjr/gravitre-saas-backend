"""Read-only Goal / assistant links from the same workspace, claim and receipt."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import logging
from typing import Any

from app.plays.outcomes import PLAY_BUSINESS_RESULT_EVENT
from app.services.objective_execution_scope import objective_environment_id
from app.services.objective_performance_intelligence import (
    _indexed, _lineage, _map, _time, _uuid, qualified_objective_decisions,
)

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _links(client: Any, org: str, environment: str, goal: dict, run_id: str | None) -> dict | None:
    from app.services.objective_capability_composer import load_objective

    objective = goal.get("id")
    workspace = objective_environment_id(client, org, environment, goal)
    revision = _map(goal.get("plan")).get("id")
    if not workspace or not revision or goal.get("org_id") != org or not objective or _uuid(objective) != objective:
        return None

    query = (client.table("workflow_runs")
             .select("id,org_id,parameters,triggered_by,environment,environment_id,status,approval_status,required_approvals")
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
    plans = _indexed(client, "goal_plans", org, {
        str(_map(_map(p.get("metadata")).get("objective_execution")).get("revision")) for p in plays.values()
    })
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
        linked[rid] = dict(runId=rid, playRunId=play["id"], status=run.get("status"),
                           approvalStatus=run.get("approval_status"), approvals=[], approvalsTruncated=False,
                           verifiedOutcomes=None)

    partial = len(linked) != len(window) or len(runs) > 50
    if linked:
        approvals = (client.table("approvals").select("id,run_id,org_id,status").eq("org_id", org)
                     .eq("type", "workflow").in_("run_id", list(linked))
                     .order("requested_at", desc=True).limit(501).execute().data or [])
        for row in approvals[:500]:
            if (row.get("org_id") == org and row.get("run_id") in linked and _uuid(row.get("id"))
                    and row.get("status") in {"pending", "approved", "rejected"}):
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

    current = load_objective(client, org, objective)
    if (not current or current.get("org_id") != org or _map(current.get("plan")).get("id") != revision
            or objective_environment_id(client, org, environment, current) != workspace):
        return None
    return {"status": "available", "truncated": len(runs) > 50, "runs": list(linked.values()),
            "partial": partial, "environmentId": workspace}


def linked_progress(client: Any, org: str, environment: str, goal: dict) -> dict:
    try:
        result = _links(client, org, environment, goal, None)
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


def awaiting_sealed_readback(client: Any, org: str, run: dict, steps: list[dict]) -> bool:
    """A sealed dispatch committed, but the attempt has not settled its inline check.

    Read the persisted spend only. Never call gate_seal_is_current from a GET:
    that admission function can itself spend the seal.
    """
    from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG, measurement_source
    from app.services.gate_write_seal import SEAL_SPENT_KEY, matching_gate_seal, seal_for_node
    from app.services.objective_outcome_receipts import committed_receipt_row
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY

    if run.get("status") != "running" or run.get("approval_status") != "approved" or run.get("org_id") != org:
        return False
    params = _map(run.get("parameters"))
    current = [s for s in steps if s.get("status") == "running"]
    if len(current) != 1 or not current[0].get("id") or current[0].get("output_snapshot"):
        return False
    step = current[0]
    node = step.get("step_id")
    try:
        seal = seal_for_node(params, node)
        if not seal or not node or not seal.get("gate_node_id"):
            return False
        gates = [s for s in steps if s.get("step_id") == seal["gate_node_id"]]
        if not gates or gates[-1].get("status") != "completed":
            return False
        gate = gates[-1]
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
        return matching_gate_seal(params.get(APPROVAL_SCOPE_KEY), action, args, node) == seal
    except Exception as exc:
        logger.warning("Sealed readback state unavailable (%s)", type(exc).__name__)
        return False
