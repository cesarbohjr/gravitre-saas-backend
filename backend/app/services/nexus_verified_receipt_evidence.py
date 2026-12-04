"""Inactive, service-only admission for the future verified outcome publisher."""
from __future__ import annotations

from typing import Any

from app.services.core_governed_decision_repository import DecisionScope


def admit_verified_receipt_evidence(
    client: Any, scope: DecisionScope, *, environment_id: str, receipt_id: str, measured_id: str,
) -> str:
    """Stage an exact canonical evidence reference; never write planner state."""
    args = {**scope.rpc_args(), "p_environment_id": environment_id,
            "p_receipt_id": receipt_id, "p_measured_id": measured_id}
    result = client.rpc("admit_nexus_verified_receipt_evidence", args).execute().data
    return result if isinstance(result, str) and result in {"admitted", "duplicate", "conflict"} else "rejected"
