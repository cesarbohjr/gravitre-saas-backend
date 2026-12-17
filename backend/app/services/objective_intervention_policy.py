"""Read-only intervention review plus conservative admission for pre-slot claims."""
from __future__ import annotations

from typing import Any
from app.services.objective_research_confirmation import valid_id

MAX_PRIOR_RUNS = 100
SUPERSESSION = "objective_unstarted_supersession"
_VERIFIED_SUPERSESSION = "_verified_unstarted_supersession"


def _obj(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def history_for_objective(client: Any, *, org: str, objective: str) -> list[dict] | None:
    try:
        rows = (client.table("play_runs").select("id,org_id,play_key,status,workflow_run_ids,metadata")
                .eq("org_id", org).eq("metadata->>objective_id", objective).limit(MAX_PRIOR_RUNS+1).execute().data)
        if not isinstance(rows, list) or len(rows) > MAX_PRIOR_RUNS:
            return None
        # The retirement marker alone (especially a mutable Play aggregate)
        # cannot grant another dispatch. Read back the canonical terminal row
        # and the exact atomic audit delivery. Unavailable proof stays blocked.
        retired = [row for row in rows if isinstance(row, dict)
                   and row.get("status") == "cancelled"
                   and _obj(_obj(row.get("metadata")).get(SUPERSESSION))]
        run_ids = list({marker["runId"] for row in retired
                        if valid_id((marker := _obj(row["metadata"].get(SUPERSESSION))).get("runId"))})
        if not run_ids:
            return rows
        executions = (client.table("workflow_runs")
                      .select("id,org_id,environment_id,status,approval_status,parameters")
                      .eq("org_id", org).in_("id", run_ids).limit(MAX_PRIOR_RUNS+1).execute().data)
        audits = (client.table("audit_events").select("resource_id,metadata")
                  .eq("org_id", org).eq("resource_type", "workflow_run")
                  .eq("action", "objective.unstarted_alternative_superseded")
                  .in_("resource_id", run_ids).limit(MAX_PRIOR_RUNS+1).execute().data)
        if (not isinstance(executions, list) or not isinstance(audits, list)
                or len(executions)>MAX_PRIOR_RUNS or len(audits)>MAX_PRIOR_RUNS):
            return None
        for row in retired:
            marker = _obj(row["metadata"].get(SUPERSESSION))
            matched = [r for r in executions if r.get("id") == marker.get("runId")]
            notes = [a for a in audits if a.get("resource_id") == marker.get("runId")]
            if len(matched) != 1 or len(notes) != 1 or notes[0].get("metadata") != marker:
                continue
            run = matched[0]
            params = _obj(run.get("parameters"))
            bind = _obj(params.get("play"))
            if (run.get("org_id") == org and run.get("environment_id") == marker.get("environmentId")
                    and run.get("status") == "cancelled" and run.get("approval_status") == "pending_approval"
                    and params.get("terminal_outcome_version") == 2
                    and params.get(SUPERSESSION) == marker and bind.get("objective_id") == objective
                    and bind.get("run_id") == row.get("id") and bind.get("key") == row.get("play_key")):
                row[_VERIFIED_SUPERSESSION] = marker
        return rows
    except Exception:
        return None


def admitted_history(rows: Any, *, org: str, objective: str, workspace: str) -> list[dict] | None:
    if not isinstance(rows, list) or len(rows) > MAX_PRIOR_RUNS:
        return None
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            return None
        meta = _obj(row.get("metadata"))
        claim = _obj(meta.get("objective_execution"))
        if (row.get("org_id") != org or not valid_id(row.get("id")) or row["id"] in seen
                or meta.get("objective_id") != objective or claim.get("environment_id") != workspace
                or claim.get("version") != 1 or not valid_id(claim.get("revision"))
                or not isinstance(row.get("play_key"), str) or not row["play_key"]):
            return None
        seen.add(row["id"])
    return rows


def _unstarted_alternative(row: dict, confirmation: Any) -> bool:
    # A new confirmation's exact scope + the independently receipted retirement
    # is required. Ordinary cancelled/failed/complete claims still block reuse.
    marker = _obj(row.get(_VERIFIED_SUPERSESSION))
    meta = _obj(row.get("metadata"))
    claim = _obj(meta.get("objective_execution"))
    receipt = _obj(confirmation)
    return bool(row.get("status") == "cancelled"
        and marker == meta.get(SUPERSESSION)
        and type(marker.get("version")) is int and marker["version"] == 1
        and marker.get("providerEffect") is False and marker.get("executionAuthorized") is False
        and receipt.get("executionAuthorized") is False and valid_id(receipt.get("revisionId"))
        and valid_id(marker.get("runId")) and valid_id(marker.get("originRunId"))
        and marker["runId"] != marker["originRunId"]
        and valid_id(marker.get("originVerifiedResultId"))
        and row.get("workflow_run_ids") == [marker["runId"]]
        and marker.get("playRunId") == row.get("id")
        and marker.get("objectiveId") == receipt.get("objectiveId") == meta.get("objective_id")
        and marker.get("environmentId") == receipt.get("environmentId") == claim.get("environment_id")
        and marker.get("parentRevisionId") == receipt.get("parentRevisionId") == claim.get("revision")
        and marker["originRunId"] == receipt.get("runId")
        and marker["originVerifiedResultId"] == receipt.get("originVerifiedResultId"))


def prior_play_blocker(rows: Any, *, org: str, objective: str, workspace: str, play_key: str,
                       confirmation: Any = None) -> str | None:
    """Only a proved unstarted proposal can be considered under a fresh confirmation slot."""
    rows = admitted_history(rows, org=org, objective=objective, workspace=workspace)
    if rows is None:
        return "Objective intervention history unavailable; reconcile existing execution first"
    if any(row["play_key"] == play_key and not _unstarted_alternative(row, confirmation) for row in rows):
        return "This objective Play has a prior execution claim; reconcile that claim instead of creating another run"
    return None


def intervention_review(goal: dict, lifecycle: dict, rows: Any, *, org: str) -> dict:
    """Select only fresh candidate Plays, distinguish recovery from new work; no auto target or dispatch."""
    contract = _obj(_obj(goal.get("success_metrics")).get("contract"))
    plan = _obj(goal.get("plan"))
    rows = admitted_history(rows, org=org, objective=goal.get("id"), workspace=contract.get("environmentId"))
    common = {"executionAuthorized": False, "targetChangedAutomatically": False}
    if rows is None:
        return {**common, "state": "history_unavailable", "candidatePlayKeys": [], "recoveryRunIds": []}
    attempted = {row["play_key"] for row in rows if not _unstarted_alternative(row, contract.get("targetConfirmation"))}
    # A claim is not a provider outcome, even if its aggregate status is terminal.
    # Pending, partial and uncertain runs need review of the existing Core receipts.
    unresolved = sorted(row["id"] for row in rows if row.get("status") not in {"completed", "succeeded", "cancelled"})
    status = lifecycle.get("status")
    needs_review = status in {"verified_behind_pace", "window_closed_review_required"}
    candidates = [step["playKey"] for step in plan.get("proposed_steps") or []
                  if isinstance(step, dict) and step.get("playKey") not in attempted
                  and step.get("playKey") and step.get("status") == "ready" and step.get("movesPrimary") is True]
    return {**common, "state": "reconcile_existing" if unresolved else "review_intervention" if needs_review else "monitor",
            "candidatePlayKeys": list(dict.fromkeys(candidates)) if status == "verified_behind_pace" and not unresolved else [],
            "recoveryRunIds": unresolved, "previouslyClaimedPlayKeys": sorted(attempted),
            "targetAdaptation": "explicit_member_review_required" if needs_review else "retain_confirmed_target",
            "basis": "current_receipted_pace_and_existing_play_claims_not_predicted_lift"}
