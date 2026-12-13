"""The one-option case: a prepared Objective write no reviewer can be offered a choice for.

A prepared Objective's governed write normally dispatches only with observed
step lineage, which Nexus attestation alone creates (``core_planner_step_handoffs``).
The reviewer needs a shortlist of 2-5 options, so where the catalog holds a
single governed write for the step's vendor there is nothing to choose between:
the review is not applicable (founder decision, Option A), and the write still
needs its separate human approval.

The exception covers the frozen SLA Objective only (founder confirmation): write
counts are necessary, never sufficient. It is not a fallback for an absent
reviewer. Every condition below is checked by the server from the run's own
sealed plan, the frozen catalog Play and the action catalog, never from configuration:

* when the run is prepared, the sealed scope names the catalog ``sla-rescue`` Play
  and an exact revision; the plan's tool steps are exactly that frozen Play's
  (step ids and actions); it holds exactly one governed write; and the catalog holds
  no other governed write for that vendor. Only then is the disposition sealed into
  ``_core_objective_binding.review``, which the approval digest covers;
* at dispatch, the run is an approved, running Objective run, the write is that
  step and action, and the sealed disposition still equals a fresh computation.

Any other Objective or Play (one-option or not), an edited plan, several
governed writes, a vendor with several, or a run prepared without the sealed
disposition still needs observed lineage.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

REVIEW_NOT_APPLICABLE = "not_applicable"
REASON = "no_qualifying_shortlist"
BASIS = "frozen_sla_play_sole_governed_write"
FROZEN_PLAY_KEY = "sla-rescue"
FROZEN_PLAY_ASSET = "msp3-play-sla-rescue"
MIN_SHORTLIST = 2


def _vendor(action: str) -> str:
    return str(action or "").strip().split(".", 1)[0]


@lru_cache(maxsize=64)
def _catalog_governed_writes(vendor: str) -> frozenset[str]:
    from app.connectors.action_catalog.registry import all_catalog_action_specs
    from app.services.catalog_write_authority import (
        invoke_action_requires_write_approval,
    )

    keys = {str(getattr(spec, "id", "") or "") for spec in all_catalog_action_specs()}
    return frozenset(k for k in keys if k and _vendor(k) == vendor and invoke_action_requires_write_approval(k))


def catalog_governed_writes(action: str) -> frozenset[str]:
    """Governed writes the catalog offers for ``action``'s vendor (the reviewer's possible options)."""
    vendor = _vendor(action)
    return _catalog_governed_writes(vendor) if vendor else frozenset()


@lru_cache(maxsize=1)
def frozen_play_tool_steps() -> frozenset[tuple[str, str]]:
    """(step id, action) of every tool step of the frozen catalog SLA Play."""
    from app.marketplace.seed_catalog import catalog_assets_by_slug

    asset = catalog_assets_by_slug().get(FROZEN_PLAY_ASSET)
    steps = (getattr(asset, "config", None) or {}).get("workflow_steps") if asset is not None else None
    return frozenset(tool_steps({"steps": steps or []}))


def tool_steps(definition: Any) -> list[tuple[str, str]]:
    """(step id, action) of every tool step in a plan."""
    steps = definition.get("steps") if isinstance(definition, dict) else None
    found: list[tuple[str, str]] = []
    for step in steps if isinstance(steps, list) else []:
        if isinstance(step, dict) and step.get("type") == "invoke_tool":
            config = step.get("config") if isinstance(step.get("config"), dict) else {}
            found.append((str(step.get("id") or ""), str(config.get("action") or "")))
    return found


def governed_write_steps(definition: Any) -> list[tuple[str, str]]:
    """(step id, action) of every governed write step in a sealed plan."""
    from app.services.catalog_write_authority import (
        invoke_action_requires_write_approval,
    )

    steps = definition.get("steps") if isinstance(definition, dict) else None
    found: list[tuple[str, str]] = []
    for step in steps if isinstance(steps, list) else []:
        if not isinstance(step, dict) or step.get("type") != "invoke_tool":
            continue
        config = step.get("config") if isinstance(step.get("config"), dict) else {}
        action = str(config.get("action") or "")
        if action and invoke_action_requires_write_approval(action):
            found.append((str(step.get("id") or ""), action))
    return found


def plan_review_disposition(definition: Any, action: str) -> dict[str, Any] | None:
    """The disposition to seal into a prepared plan's binding, or None when the plan is reviewable.

    Computed by the server when the run is prepared, from the plan and the catalog alone; the
    approval digest covers it, so the separate human approval explicitly covers "no review".
    """
    marker = definition.get("_core_objective_binding") if isinstance(definition, dict) else None
    scope = marker.get("scope") if isinstance(marker, dict) else None
    revision = str(scope.get("revision_id") or "") if isinstance(scope, dict) else ""
    if not revision or scope.get("play_key") != FROZEN_PLAY_KEY:
        return None
    frozen = frozen_play_tool_steps()
    if not frozen or frozenset(tool_steps(definition)) != frozen or len(tool_steps(definition)) != len(frozen):
        return None
    writes = governed_write_steps(definition)
    if len(writes) != 1 or writes[0][1] != action or not writes[0][0]:
        return None
    options = catalog_governed_writes(action)
    if options != frozenset({action}):  # fewer than MIN_SHORTLIST options, and only this one
        return None
    return {
        "nexusReview": REVIEW_NOT_APPLICABLE,
        "revisionId": revision,
        "playKey": FROZEN_PLAY_KEY,
        "reason": REASON,
        "basis": BASIS,
        "stepKey": writes[0][0],
        "action": action,
        "catalogOptions": sorted(options),
    }


def sole_option_disposition(run: dict[str, Any] | None, step_key: str | None, action: str) -> dict[str, Any] | None:
    """The sealed not-applicable disposition for this write, or None when lineage is still required.

    The run must carry the disposition sealed at preparation (``_core_objective_binding.review``)
    and it must still equal a fresh computation: a catalog that has since gained a second write,
    an edited plan, another step or action, or a run that is not approved and running fails closed.
    """
    from app.services.objective_review_eligibility import is_objective_run

    if not isinstance(run, dict) or not is_objective_run(run):
        return None
    if run.get("status") != "running" or run.get("approval_status") != "approved":
        return None
    definition = run.get("definition_snapshot")
    marker = definition.get("_core_objective_binding") if isinstance(definition, dict) else None
    if not isinstance(marker, dict) or marker.get("action") != action or not step_key:
        return None
    sealed = marker.get("review")
    current = plan_review_disposition(definition, action)
    if not isinstance(sealed, dict) or current is None or sealed != current or current["stepKey"] != str(step_key):
        return None
    return dict(current)
