"""Read-only intervention review plus conservative admission for pre-slot claims."""
from __future__ import annotations

from typing import Any
from app.services.objective_research_confirmation import valid_id

MAX_PRIOR_RUNS = 100


def _obj(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def history_for_objective(client: Any, *, org: str, objective: str) -> list[dict] | None:
    try:
        rows = (client.table("play_runs").select("id,org_id,play_key,status,workflow_run_ids,metadata")
                .eq("org_id", org).eq("metadata->>objective_id", objective).limit(MAX_PRIOR_RUNS+1).execute().data)
        if not isinstance(rows, list) or len(rows) > MAX_PRIOR_RUNS:
            return None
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


def prior_play_blocker(rows: Any, *, org: str, objective: str, workspace: str, play_key: str) -> str | None:
    """Old unslotted research claims still occupy the intervention. Never infer safe retry."""
    rows = admitted_history(rows, org=org, objective=objective, workspace=workspace)
    if rows is None:
        return "Objective intervention history unavailable; reconcile existing execution first"
    if any(row["play_key"] == play_key for row in rows):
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
    attempted = {row["play_key"] for row in rows}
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
