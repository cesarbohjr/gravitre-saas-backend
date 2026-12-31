"""Who hears that a request waits for a decision, and that it no longer does.

One notice per request and person, under an ID made from both, so sending it again changes nothing. It is saved and sent by
``emit_notification`` like every other; this only decides who gets it.
"""
from __future__ import annotations

from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)
_ENDED = frozenset({"completed", "failed", "cancelled", "partial_success", "verification_inconclusive"})


def _roles_told(client: Any, org_id: str, run: dict[str, Any]) -> list[str]:
    """The roles on the run's list that the approve route accepts: an owner counts as an admin, and the role must hold
    ``approve_writes`` here. Without a list of its own, others with that right may decide too, but only owners and admins are told."""
    from app.auth.org_role_permissions import has_capability
    from app.core.asked_once import asked_once
    from app.services.run_approver_rules import role_satisfies, selected_roles

    listed = selected_roles(run)
    with asked_once():  # One look at the workspace's rules, for every role on the list.
        return [r for r in sorted(listed | {"owner"}) if role_satisfies(r, listed) and has_capability(client, org_id, r, "approve_writes")]


def tell_approvers(client: Any, *, org_id: str, run_id: str, name: str, requested_by: str | None, slack: bool = True,
                   gate: str | None = None, approver_roles: list[str] | None = None) -> int:
    """Those whose role may decide on this run. Who asked for it is told separately, in other words.

    ``gate`` names one stop partway through a run: a decision of its own, made on the run's page. Whoever asked for the
    run may be the one to make it, so with a gate ``requested_by`` is only given when they may not.
    ``approver_roles`` is the run's list, from whoever just saved it. This only says who hears; each approval is checked for itself.
    """
    from app.core.durable_insert import outcome_delivery_id
    from app.services.notification_emitter import emit_notification
    from app.services.ops_notifications import org_member_user_ids

    told = 0
    try:
        run = ({"approver_roles": approver_roles} if approver_roles is not None else
               (client.table("workflow_runs").select("approver_roles").eq("id", run_id).eq("org_id", org_id).limit(1).execute().data or [{}])[0])
        people = org_member_user_ids(client, org_id, _roles_told(client, org_id, run))
    except Exception as exc:  # noqa: BLE001 - the request itself waits in the queue; it is escalated when overdue
        logger.warning("approvers not told run_id=%s error=%s", run_id, type(exc).__name__)
        return 0
    for person in people:
        if person == str(requested_by or ""):
            continue
        try:
            told += bool(emit_notification(
                client, org_id=org_id, user_id=person, event_type="approval_needed",
                title=f"Approval needed: {name}", body=f"{name} is waiting for a decision. Nothing changes until then." if gate is None
                else f"{name} stopped partway for a decision. The rest waits until then.",
                entity_ref={"entity_type": "workflow_run", "entity_id": run_id,
                            "result_url": f"/approvals?id={run_id}" if gate is None else f"/runs/{run_id}"},
                channel_hints={"bell": True, "email": False, "slack": slack},
                delivery_id=outcome_delivery_id(org_id, run_id, "pending_approval",
                                                f"approver:{person}" if gate is None else f"gate:{gate}:{person}")))
        except Exception as exc:  # noqa: BLE001 - the others still hear of it
            logger.warning("approver not told run_id=%s error=%s", run_id, type(exc).__name__)
    return told


def tell_paused(client: Any, *, org_id: str, run_id: str, gate: str) -> int:
    """A run has stopped partway at an approval step. Never raises: the run waits, and the Approvals page lists it.

    ``gate`` names this stop, not only the step: a run sent back and stopped there again asks again.
    """
    from app.services.objective_review_eligibility import is_objective_run
    from app.workflows.execution_engine_runtime import paused_gate_releases_write

    def read(columns: str) -> dict[str, Any]:
        return client.table("workflow_runs").select(columns).eq("id", run_id).eq("org_id", org_id).limit(1).execute().data[0]

    try:
        run = read("id,org_id,workflow_id,triggered_by,trigger_type,status,parameters,definition_snapshot")
        # On a Goal's run, whoever asked can't release a change, so they aren't asked to.
        refused = run.get("triggered_by") if is_objective_run(run) and paused_gate_releases_write(run) else None
        flow = (client.table("workflow_defs").select("name").eq("id", run["workflow_id"]).eq("org_id", org_id)
                .limit(1).execute().data or []) if run.get("workflow_id") else []
        told = tell_approvers(client, org_id=org_id, run_id=run_id, requested_by=refused, gate=gate,
                              name=str((flow[0].get("name") if flow else None) or "A workflow"))
        if read("status").get("status") != "awaiting_approval":  # Decided while people were being told.
            no_longer_waiting(client, org_id=org_id, entity_id=run_id)
        return told
    except Exception as exc:  # noqa: BLE001
        logger.warning("approvers not told of a pause run_id=%s error=%s", run_id, type(exc).__name__)
        return 0


def no_longer_waiting(client: Any, *, org_id: str, entity_id: str | None, person: str | None = None) -> int:
    """After the decision is saved: nobody's bell keeps asking for it, on any device. Never raises.

    A run is also known by its record in the queue, which past-due notices have named. With ``person``, only theirs: they have voted.
    """
    if not entity_id:
        return 0
    from app.services.notification_live_bus import tell

    try:
        records = client.table("approvals").select("id").eq("org_id", org_id).eq("run_id", str(entity_id)).execute().data
        known = [str(entity_id), *(str(r["id"]) for r in (records if isinstance(records, list) else []))]
        asking = (client.table("notifications").update({"is_read": True}).eq("org_id", org_id).eq("type", "approval_needed")
                  .in_("entity_id", known).eq("is_read", False))
        rows = (asking.eq("user_id", person) if person else asking).execute().data
        rows = rows if isinstance(rows, list) else []
        for row in rows:
            tell(org_id, str(row["user_id"]), str(row["id"]), "read")
        return len(rows)
    except Exception as exc:  # noqa: BLE001 - the decision stands; the notice still opens the decided request
        logger.warning("approval notices not settled entity_id=%s error=%s", entity_id, type(exc).__name__)
        return 0


def settle_leftovers(client: Any, since: str, before: str) -> int:
    """Notices still asking about something decided or ended elsewhere: in the database, or by a server that then stopped."""
    from app.services.member_email_visibility import _all

    asking = _all(lambda: client.table("notifications").select("id,org_id,entity_id").eq("type", "approval_needed")
                  .eq("is_read", False).gte("created_at", since).lt("created_at", before).order("id"))
    where, settled = {str(n["entity_id"]): str(n["org_id"]) for n in asking if n.get("entity_id")}, 0
    names = list(where)
    for start in range(0, len(names), 100):
        some = names[start:start + 100]
        runs = client.table("workflow_runs").select("id,org_id,status,approval_status").in_("id", some).execute().data or []
        records = client.table("approvals").select("id,org_id,status").in_("id", some).execute().data or []
        # A run stopped partway was approved to start and is waiting again.
        over = [r for r in runs if r["status"] in _ENDED
                or (r.get("approval_status") in ("approved", "rejected") and r["status"] != "awaiting_approval")]
        over += [r for r in records if r["status"] != "pending"]
        for row in over:
            if where[str(row["id"])] == str(row["org_id"]):
                settled += no_longer_waiting(client, org_id=str(row["org_id"]), entity_id=str(row["id"]))
    return settled
