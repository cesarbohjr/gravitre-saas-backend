"""Reviewer eligibility for governed Objective runs (decision time and point of use).

An Objective run is opened by Core in ``pending_approval`` with a snapshot of
the roles allowed to approve it (``workflow_runs.approver_roles``). This module
enforces that snapshot, which the generic approve route records but never reads:

* **Scoped reviewer selection** (decision time): the reviewer must be a current
  member of the run's org, hold a role in the run's approver-role snapshot,
  hold the ``approve_writes`` capability, and must not be the person who
  requested the run (a distinct approval).
* **Point-of-use eligibility** (immediately before the run is claimed for
  dispatch): every recorded approval is re-evaluated against the same rules.
  An approval whose reviewer has since left, been demoted or lost the
  capability no longer counts, so the run stays pending.
* **Stale authorization**: a prepared Objective run carries the exact plan
  revision it was sealed for (``_core_objective_binding.scope``). If the
  Objective's current revision is different at the point of use, the approvals
  no longer apply and the run stays pending.

Only Objective runs are affected; other workflow approvals keep their existing
behaviour. ``claim_objective_run`` is the only function here that changes a
run: it moves it to running through ``public.claim_objective_run``, which
repeats these checks under row locks in the claim's own transaction. Nothing
here dispatches or measures anything.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

OBJECTIVE_RUN_MARKER = "_core_objective_environment"
DEFAULT_REVIEWER_ROLES = ("admin", "owner")

REASON_MESSAGES = {
    "requester": "The person who requested this Objective run cannot also approve it.",
    "not_member": "The reviewer is not a current member of this workspace.",
    "role_not_selected": "The reviewer's role is not one of the roles selected to approve this run.",
    "capability": "The reviewer's role does not allow approving writes.",
}


def is_objective_run(run: dict[str, Any] | None) -> bool:
    parameters = (run or {}).get("parameters")
    return isinstance(parameters, dict) and bool(parameters.get(OBJECTIVE_RUN_MARKER))


def selected_reviewer_roles(run: dict[str, Any]) -> frozenset[str]:
    roles = run.get("approver_roles")
    selected = {str(r).strip().lower() for r in roles if str(r).strip()} if isinstance(roles, list) else set()
    return frozenset(selected or DEFAULT_REVIEWER_ROLES)


def _current_role(client: Any, org_id: str, user_id: str) -> str | None:
    rows = (
        client.table("organization_members").select("role")
        .eq("org_id", org_id).eq("user_id", user_id).limit(1).execute().data
        or []
    )
    role = str((rows[0] or {}).get("role") or "").strip().lower() if rows else ""
    return role or None


def reviewer_ineligibility(client: Any, org_id: str, run: dict[str, Any], reviewer_id: str | None,
                           *, has_capability) -> str | None:
    """Return why ``reviewer_id`` may not approve ``run`` now, or None if eligible.

    ``has_capability`` is the workspace role-permission check, passed in so the
    route's own (patchable) reference is used.
    """
    reviewer = str(reviewer_id or "").strip()
    if not reviewer:
        return "not_member"
    if reviewer == str(run.get("triggered_by") or "").strip():
        return "requester"
    if str(run.get("org_id") or org_id) != str(org_id):
        return "not_member"
    role = _current_role(client, org_id, reviewer)
    if role is None:
        return "not_member"
    from app.services.run_approver_rules import role_may_approve

    # The shared approver rule: a configured list as written (an owner satisfies admin), or any
    # approve_writes role when no list was configured. Checked after the requester rule above.
    if not role_may_approve(run, role):
        return "role_not_selected"
    if not has_capability(client, org_id, role, "approve_writes"):
        return "capability"
    return None


def viewer_can_approve(client: Any, org_id: str, run: dict[str, Any], viewer_id: str | None) -> bool | None:
    """Whether ``viewer_id`` may approve this waiting run, by the rules the approval points apply.

    For wording only: it grants nothing, and each approval point still checks for itself.
    None when it could not be worked out, or this isn't a waiting Objective run, so nobody is told
    a decision is or isn't theirs.
    """
    if not viewer_id or not is_objective_run(run) or run.get("status") not in {"pending_approval", "awaiting_approval"}:
        return None
    from app.auth.org_role_permissions import has_capability

    try:
        reason = reviewer_ineligibility(client, org_id, run, viewer_id, has_capability=has_capability)
        required = run.get("required_approvals") or 0
        if (reason is None and required > 1 and run.get("status") == "pending_approval"
                and eligible_approval_count(client, org_id, run, has_capability=has_capability) < required):
            # Someone who already approved the start is waiting for another approver, like everyone else.
            # A gate inside the run is a separate decision, so their earlier approval says nothing about it.
            mine = (client.table("run_approvals").select("status").eq("run_id", str(run["id"]))
                    .eq("approver_id", viewer_id).eq("status", "approved").limit(1).execute().data)
            return not mine
        if reason != "requester" or run.get("status") != "awaiting_approval":
            return reason is None
        # At a gate inside the run, its requester may consent to what follows unless that releases a write.
        from app.workflows.execution_engine_runtime import paused_gate_releases_write
        from app.workflows.repository import get_run_with_steps

        if reviewer_ineligibility(client, org_id, {**run, "triggered_by": None}, viewer_id,
                                  has_capability=has_capability) is not None:
            return False
        full = get_run_with_steps(client, org_id, str(run["id"]), run.get("environment"))
        return None if not full else not paused_gate_releases_write(full)
    except Exception as exc:  # noqa: BLE001 - a wording hint never fails the progress read
        logger.warning("objective_viewer_approval_unknown error=%s", type(exc).__name__)
        return None


def viewer_can_approve_listed(client: Any, org_id: str, runs: list[dict[str, Any]], viewer_id: str | None,
                              standing: tuple[str | None, dict[str, Any]] | None = None) -> dict[str, bool]:
    """For each listed run waiting to start: would the approve endpoint take this viewer's approval now?

    The same rules as ``/runs/{id}/approve``, with the viewer's role and the workspace's settings read once.
    For wording and controls only: it grants nothing, and that endpoint still checks for itself. A run is
    left out when the answer isn't known, so nobody is told a decision is or isn't theirs.
    ``standing`` is the viewer's role and those settings, when this same request has just read them.
    """
    from app.auth.org_role_permissions import load_org_settings, role_holds_capability
    from app.services.run_approver_rules import role_may_approve

    viewer = str(viewer_id or "").strip()
    waiting = [run for run in runs if run.get("status") == "pending_approval"]
    if not viewer or not waiting:
        return {}
    try:
        role, settings = standing or (_current_role(client, org_id, viewer), None)
        if settings is None:
            settings = load_org_settings(client, org_id)
        capable = bool(role) and role_holds_capability(settings, role, "approve_writes")
    except Exception as exc:  # noqa: BLE001 - a wording hint never fails the queue
        logger.warning("queue_viewer_approval_unknown error=%s", type(exc).__name__)
        return {}
    answers: dict[str, bool] = {}
    for run in waiting:
        allowed = capable and role_may_approve(run, role)
        if allowed and is_objective_run(run):
            allowed = viewer != str(run.get("triggered_by") or "").strip()
            if allowed and (run.get("required_approvals") or 0) > 1:
                # Someone who already approved is waiting for another approver.
                known = viewer_can_approve(client, org_id, run, viewer)
                if known is None:
                    continue
                allowed = known
        answers[str(run["id"])] = allowed
    return answers


def eligible_approval_count(client: Any, org_id: str, run: dict[str, Any], *, has_capability) -> int:
    """Count recorded approvals whose reviewers are still eligible right now."""
    rows = (
        client.table("run_approvals").select("approver_id,status")
        .eq("run_id", str(run["id"])).execute().data
        or []
    )
    reviewers = {str(r.get("approver_id")) for r in rows if r.get("status") == "approved" and r.get("approver_id")}
    return sum(
        1 for reviewer in reviewers
        if reviewer_ineligibility(client, org_id, run, reviewer, has_capability=has_capability) is None
    )


def objective_revision_current(client: Any, org_id: str, run: dict[str, Any], *, seen: dict[str, dict[str, Any]] | None = None) -> bool:
    """False when a prepared Objective run was sealed for a revision that is no longer current.

    ``seen`` lets one list read load each Objective once. The approve endpoint never passes it.
    """
    definition = run.get("definition_snapshot")
    marker = definition.get("_core_objective_binding") if isinstance(definition, dict) else None
    if marker is None:
        return True
    scope = marker.get("scope") if isinstance(marker, dict) else None
    if not isinstance(scope, dict) or str(scope.get("org_id")) != str(org_id):
        return False
    from app.services.objective_capability_composer import load_objective

    goal_id = str(scope.get("objective_id") or "")
    if seen is not None and goal_id in seen:
        objective = seen[goal_id]
    else:
        objective = load_objective(client, org_id, goal_id) or {}
        if seen is not None:
            seen[goal_id] = objective
    plan = objective.get("plan") or {}
    return bool(plan.get("id")) and str(plan.get("id")) == str(scope.get("revision_id"))


def outdated_runs(client: Any, org_id: str, runs: list[dict[str, Any]]) -> set[str]:
    """Waiting Goal runs an approval can no longer start, because the Goal's plan changed after they were made.

    For wording and controls only, with the same check the approve endpoint makes for itself. A run whose
    plan can't be read is left out, so nobody is told a request is out of date when that isn't known.
    """
    waiting = [run for run in runs if run.get("status") == "pending_approval" and is_objective_run(run)]
    if not waiting:
        return set()
    try:
        missing = [str(run["id"]) for run in waiting if "definition_snapshot" not in run]
        snapshots = {}
        if missing:
            rows = (client.table("workflow_runs").select("id,definition_snapshot").eq("org_id", org_id)
                    .in_("id", missing).execute().data or [])
            snapshots = {str(row["id"]): row.get("definition_snapshot") for row in rows}
        answer, seen = set(), {}
        for run in waiting:
            rid = str(run["id"])
            if "definition_snapshot" not in run:
                if rid not in snapshots:
                    continue
                run = {**run, "definition_snapshot": snapshots[rid]}
            if not objective_revision_current(client, org_id, run, seen=seen):
                answer.add(rid)
        return answer
    except Exception as exc:  # noqa: BLE001 - a wording hint never fails the read
        logger.warning("outdated_runs_unknown error=%s", type(exc).__name__)
        return set()


HOLD_MESSAGES = {
    "approvals_not_eligible": "Not enough approvals are from reviewers who are still eligible; the run stays pending.",
    "objective_revision_changed": "The Objective changed after this run was opened; its approvals no longer apply.",
    "role_permissions_changed": "Workspace role permissions changed while approving; approve again to continue.",
    "objective_atomic_claim_unavailable": "The governed claim could not be checked, so the run stays pending.",
}


def _approve_capable_roles(client: Any, org_id: str) -> tuple[dict[str, Any], list[str]]:
    """The org's settings and every role that holds ``approve_writes`` under them.

    Every capable role, not only the run's snapshot roles: the function applies the approver
    list itself (owner satisfies ``admin``; a safe-default run admits any capable role), so
    narrowing here would drop approvals that the ruling allows (Nexus F1, #638 7682413993).
    """
    from app.auth.org_role_permissions import (
        assignable_role_keys,
        load_org_settings,
        role_holds_capability,
    )

    settings = load_org_settings(client, org_id)
    roles = {"owner", *assignable_role_keys(settings)}
    return settings, sorted(role for role in roles if role_holds_capability(settings, role, "approve_writes"))


def claim_objective_run(client: Any, org_id: str, run: dict[str, Any]) -> dict[str, Any]:
    """Claim an Objective run in one transaction with its eligibility and revision checks.

    The database function re-checks, under row locks, every rule this module
    applies in application code: approvals from current, selected, capable and
    distinct reviewers, and the sealed revision still current. The capable
    roles are derived from the same settings object that is sent, and the
    function refuses if those settings changed. Any failure leaves the run
    pending (fail closed).
    """
    from app.workflows import repository

    settings, capable = _approve_capable_roles(client, org_id)
    try:
        data = client.rpc("claim_objective_run", {
            "p_org_id": str(org_id), "p_run_id": str(run["id"]),
            "p_capable_roles": capable, "p_role_settings": settings,
        }).execute().data
    except Exception:  # noqa: BLE001 - a missing or failing function must not start the run
        return {"claimed": False, "reason": "objective_atomic_claim_unavailable"}
    if isinstance(data, list):
        data = data[0] if data else None
    if not isinstance(data, dict):
        return {"claimed": False, "reason": "objective_atomic_claim_unavailable"}
    if data.get("claimed") is True:
        repository.mirror_legacy_run_to_contract(client, str(run["id"]))
    return data


def claim_hold_detail(reason: str) -> dict[str, str]:
    code = reason if reason in HOLD_MESSAGES else "objective_atomic_claim_unavailable"
    return {"code": code, "message": HOLD_MESSAGES[code]}


def denied_detail(reason: str) -> dict[str, str]:
    return {"code": "objective_reviewer_ineligible", "reason": reason,
            "message": REASON_MESSAGES.get(reason, "The reviewer is not eligible to approve this Objective run.")}
