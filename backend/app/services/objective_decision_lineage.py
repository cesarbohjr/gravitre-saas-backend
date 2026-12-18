"""The planner decision an Objective Play run carries in its lineage.

The plan revision is the planner's binding decision, so a run's decision
identity is derived on the server from the claim, never taken from a client:

    decision_id = uuid5(NAMESPACE, "{org_id}:{objective_id}:{revision}:{step_key}")

where ``step_key`` is the plan step's Play key. The governed receipt's lineage
feeds outcome attribution, so a client may name a decision only when it equals
that derived value; anything else is refused before any claim or run is written.
"""
from __future__ import annotations

from uuid import NAMESPACE_URL, uuid5

NAMESPACE = uuid5(NAMESPACE_URL, "gravitre:objective-plan-decision:v1")
UNRESOLVED_DETAIL = "Decision does not resolve to this objective's plan revision"


def plan_decision_id(*, org_id: str, objective_id: str, revision_id: str, step_key: str) -> str:
    """The decision identity of one plan step in one plan revision."""
    return str(uuid5(NAMESPACE, f"{org_id}:{objective_id}:{revision_id}:{step_key}"))


def plan_decision_resolves(
    *, org_id: str, objective_id: str, revision_id: str, step_key: str, decision_id: str,
) -> bool:
    """True only for this org, objective, plan revision and step's own decision id."""
    return decision_id == plan_decision_id(org_id=org_id, objective_id=objective_id,
                                           revision_id=revision_id, step_key=step_key)
