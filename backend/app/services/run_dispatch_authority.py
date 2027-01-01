"""What the run dispatch commit needs to re-check current authority (Nexus N4 gaps 2 and 3).

``commit_run_write_dispatch`` re-checks, under the run row lock, that the run is still
dispatchable, that its trigger is still a member, that enough recorded approvals come from
current members whose role holds ``approve_writes``, and that the run's stored approval count
still meets the org's current policy. Two of those inputs live in application code, so they are
resolved here, immediately before the commit, from the same paths a run is opened with:

- the roles that hold ``approve_writes``, from the workspace's saved role settings (the settings
  object is sent too, and the database refuses if it changed meanwhile);
- the current required approvals: the org's approval policy for this workflow
  (``resolve_policy``), the write floor of one, and the high-risk two-approval rule
  (``required_approvals_for_definition``).

Anything that cannot be resolved raises before the commit, so nothing is sent and the claim is
not fenced as uncertain.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class DispatchAuthorityUnresolved(RuntimeError):
    """The current policy or role settings could not be read; the write must not dispatch."""


@dataclass(frozen=True)
class DispatchAuthority:
    required_approvals: int
    capable_roles: list[str]
    role_settings: dict[str, Any]


def capable_roles(role_settings: dict[str, Any]) -> list[str]:
    """Every role of this workspace that holds approve_writes under these settings."""
    from app.auth.org_role_permissions import (
        assignable_role_keys,
        role_holds_capability,
    )

    roles = set(assignable_role_keys(role_settings)) | {"owner"}
    return sorted(role for role in roles if role_holds_capability(role_settings, role, "approve_writes"))


def current_required_approvals(client: Any, org_id: str, run: dict[str, Any]) -> int:
    """The approvals the org's policy requires for this run today (at least one: it writes)."""
    from app.services.org_approval_rules import required_approvals_for_definition
    from app.workflows.policy import resolve_policy

    required, _roles = resolve_policy(client, org_id, str(run.get("workflow_id") or ""), "execute")
    definition = run.get("definition_snapshot") if isinstance(run.get("definition_snapshot"), dict) else {}
    return int(required_approvals_for_definition(client, org_id, definition, max(int(required), 1), strict=True))


def under_rules_now(client: Any, org_id: str, run: dict[str, Any]) -> dict[str, Any]:
    """A run waiting for a decision, under the stricter of the rules it was opened with and the workspace's rules now.

    Raises when today's rules can't be read: nobody decides under rules that aren't known.
    """
    from app.services.org_approval_rules import required_approvals_for_definition
    from app.services.run_approver_rules import with_list_now
    from app.workflows.policy import resolution_source, resolve_policy

    policy = resolve_policy(client, org_id, str(run.get("workflow_id") or ""), "execute")
    definition = run.get("definition_snapshot") if isinstance(run.get("definition_snapshot"), dict) else {}
    now = int(required_approvals_for_definition(client, org_id, definition, max(int(policy[0]), 1), strict=True))
    return {**with_list_now(run, policy[1], resolution_source(policy)), "required_approvals": max(int(run.get("required_approvals") or 1), now)}


def _still_allowed(client: Any, org_id: str, run: dict[str, Any], roles: list[str]) -> list[str]:
    """Of ``roles``, those whose approval of this run still counts. A run from before its list's source was kept is left as it was."""
    from app.services.run_approver_rules import SOURCE_KEY, role_may_approve

    if not isinstance(run.get("parameters"), dict) or SOURCE_KEY not in run["parameters"]:
        return roles
    run = under_rules_now(client, org_id, run)
    return [role for role in roles if role_may_approve(run, role)]


def current_dispatch_authority(client: Any, org_id: str, run_id: str) -> DispatchAuthority:
    from app.auth.org_role_permissions import load_org_settings

    try:
        rows = (client.table("workflow_runs").select("workflow_id,definition_snapshot,required_approvals,approver_roles,parameters")
                .eq("id", run_id).eq("org_id", org_id).limit(1).execute().data or [])
        if not rows:
            raise DispatchAuthorityUnresolved("run_missing")
        settings = load_org_settings(client, org_id)
        return DispatchAuthority(
            required_approvals=current_required_approvals(client, org_id, rows[0]),
            capable_roles=_still_allowed(client, org_id, rows[0], capable_roles(settings)),
            role_settings=settings,
        )
    except DispatchAuthorityUnresolved:
        raise
    except Exception as exc:
        raise DispatchAuthorityUnresolved(type(exc).__name__) from exc
