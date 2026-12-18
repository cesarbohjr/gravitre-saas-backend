"""Who may approve a run: one check for every approval point (owner ruling, #638 7681355679).

The approval points are the initial approval (``/runs/{id}/approve`` and the ``/approvals/{id}/approve``
alias), mid-run gates (``/runs/{id}/resume``) and batch decisions (``approval-batch/decide``).
Each one has already confirmed that the caller is a current member whose role holds ``approve_writes``.
This module adds the run's approver list:

* **A configured list** (the run's ``approver_roles`` snapshot came from an approval-policy row) is
  enforced exactly as written. For this role check, an owner counts as an admin: an owner may approve
  when the list names ``admin``, and may not when it does not (for example ``["member"]``).
* **No list configured** (the snapshot carries only the safe default because no policy row applied):
  any current member whose role holds ``approve_writes`` may approve.
* A separate-reviewer rule is never bypassed by ownership. Today only governed Objective runs carry one
  (``objective_review_eligibility``); it is checked there before this role rule. At mid-run gates
  (``/resume`` and each approved batch item) the requester may consent to read-only work continuing
  but never approves a gate that releases a write (owner, #638 7682337319).

Where the snapshot came from is recorded when the run is opened, as ``parameters._approver_roles_source``
(``policy`` or ``safe_default``), by ``create_execute_run`` only, on every new run (Nexus F3). A value in caller parameters is dropped.
A run without the record, or whose snapshot is not exactly the safe default, is treated as configured,
so its list is enforced: an unknown source never widens who may approve.
"""
from __future__ import annotations

from typing import Any

from app.workflows.constants import SAFE_DEFAULT_APPROVER_ROLES

SOURCE_KEY = "_approver_roles_source"
SOURCE_POLICY = "policy"
SOURCE_SAFE_DEFAULT = "safe_default"
SOURCES = frozenset({SOURCE_POLICY, SOURCE_SAFE_DEFAULT})

DENIED_CODE = "approver_role_not_selected"
DENIED_MESSAGE = "Your role is not one of the roles allowed to approve this run."


def _normalized(roles: Any) -> frozenset[str]:
    if not isinstance(roles, list):
        return frozenset()
    return frozenset(str(r).strip().lower() for r in roles if str(r).strip())


def selected_roles(run: dict[str, Any]) -> frozenset[str]:
    """The run's approver list; an empty snapshot means the safe default."""
    return _normalized(run.get("approver_roles")) or frozenset(r.lower() for r in SAFE_DEFAULT_APPROVER_ROLES)


def list_configured(run: dict[str, Any]) -> bool:
    """False only for a run recorded as safe-default whose snapshot is exactly the safe default."""
    parameters = run.get("parameters")
    source = parameters.get(SOURCE_KEY) if isinstance(parameters, dict) else None
    if source != SOURCE_SAFE_DEFAULT:
        return True
    return selected_roles(run) != frozenset(r.lower() for r in SAFE_DEFAULT_APPROVER_ROLES)


def role_satisfies(role: str | None, selected: frozenset[str]) -> bool:
    """``role`` is in ``selected``; an owner also satisfies ``admin``."""
    r = str(role or "").strip().lower()
    if not r:
        return False
    return r in selected or (r == "owner" and "admin" in selected)


def role_may_approve(run: dict[str, Any], role: str | None) -> bool:
    """The role rule alone. The caller has already checked membership and ``approve_writes``."""
    if not str(role or "").strip():
        return False
    if not list_configured(run):
        return True
    return role_satisfies(role, selected_roles(run))


def denied_detail() -> dict[str, str]:
    return {"code": DENIED_CODE, "reason": "role_not_selected", "message": DENIED_MESSAGE}
