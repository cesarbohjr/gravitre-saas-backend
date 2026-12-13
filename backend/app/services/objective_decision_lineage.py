"""Which planner decision an Objective execution may name in its lineage.

The governed receipt's lineage feeds outcome attribution, so a decision id is
accepted only when it resolves to a persisted decision record of the same
organization and workspace that belongs to the exact plan revision being
executed. Anything else is refused before any claim or run is written.

No persisted decision record is bound to a plan revision yet:
``nexus_model_call_attestations`` holds the org, workspace and decision but no
plan revision, and service_role cannot read it; ``core_planner_step_handoffs``
rows are written per step after the run exists. Until such a record exists, no
decision id resolves, so every supplied id is refused and lineage is recorded
without a decision. Wiring the record in is the only change this needs.
"""
from __future__ import annotations

from typing import Any

UNRESOLVED_DETAIL = "Decision does not resolve to this objective's plan revision"


def plan_decision_resolves(
    client: Any, *, org_id: str, environment_id: str, revision_id: str, decision_id: str,
) -> bool:
    """True only for a persisted decision of this org, workspace and plan revision."""
    del client, org_id, environment_id, revision_id, decision_id
    return False
