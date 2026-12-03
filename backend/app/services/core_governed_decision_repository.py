"""Server-only persistence adapter for governed decision lineage.

The adapter does not perform attribution, write dispatch, or learning. Do not
call it from ingress or with caller-supplied decision/scope fields.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class DecisionScope:
    org_id: str
    environment: str
    consumer: str
    policy_version: str
    segment_key: str
    selected_key: str

    def rpc_args(self) -> dict[str, str]:
        return {
            "p_org_id": self.org_id, "p_environment": self.environment,
            "p_consumer": self.consumer, "p_policy_version": self.policy_version,
            "p_segment_key": self.segment_key, "p_selected_key": self.selected_key,
        }


def stage_decision(
    client: Any,
    scope: DecisionScope,
    *,
    run_id: str,
    step_row_id: str,
    decision_id: str,
    write_key: str,
    action_key: str,
) -> str:
    """Register the exact sealed decision and step before write reservation."""
    result = client.rpc("stage_core_governed_decision", {
        **scope.rpc_args(), "p_run_id": run_id, "p_step_row_id": step_row_id,
        "p_decision_id": decision_id, "p_write_key": write_key, "p_action_key": action_key,
    }).execute().data
    return result if isinstance(result, str) and result in {"staged", "duplicate", "conflict"} else "rejected"


def read_settled_decision(
    client: Any, scope: DecisionScope, *, receipt_id: str, environment_id: str | None = None,
) -> dict[str, str] | None:
    """Read lineage only for an exact, explicit scope; no aliases or fallback."""
    args = {**scope.rpc_args(), "p_receipt_id": receipt_id}
    rpc = "read_core_governed_decision"
    if environment_id is not None:
        if not isinstance(environment_id, str) or not environment_id or environment_id.strip() != environment_id:
            return None
        rpc = "read_core_governed_decision_exact"
        args["p_environment_id"] = environment_id
    result = client.rpc(rpc, args).execute().data
    fields = {"decision_id", "run_id", "step_key", "workflow_id", "workflow_version_id", "selected_key"}
    if (isinstance(result, dict) and result.keys() == fields
            and result["selected_key"] == scope.selected_key
            and all(isinstance(v, str) and v for v in result.values())):
        return result
    return None
