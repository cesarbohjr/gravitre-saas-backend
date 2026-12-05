"""Read redacted, independently measured effects for an already authorized run."""
from datetime import datetime
import logging
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)


def _uuid(value: object) -> str:
    return str(UUID(str(value)))


def read_core_durable_outcome(
    client: Any, *, org_id: str, environment_name: str, run_id: str, run: dict[str, Any],
) -> dict[str, Any] | None:
    # The run must come from the existing authorized Core query, not the request body.
    if run.get("environment") != environment_name:
        return None
    try:
        org_id, run_id = _uuid(org_id), _uuid(run_id)
        if _uuid(run.get("org_id")) != org_id or _uuid(run.get("id")) != run_id:
            return None
        environment_id = _uuid(run.get("environment_id"))
    except (TypeError, ValueError):
        return None
    try:
        rows = client.rpc("read_core_durable_outcome", {
            "p_org_id": org_id, "p_environment_id": environment_id,
            "p_environment": environment_name, "p_run_id": run_id,
        }).execute().data
    except Exception:  # Independent evidence unavailable; retain projection only.
        logger.warning("core_durable_outcome_read_unavailable")
        return None
    if not isinstance(rows, list) or not 1 <= len(rows) <= 20:
        return None
    effects: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"outcomeId", "receiptId", "verifiedAt", "result"}:
            return None
        try:
            outcome_id, receipt_id = _uuid(row["outcomeId"]), _uuid(row["receiptId"])
            verified_at = datetime.fromisoformat(row["verifiedAt"])
        except (TypeError, ValueError):
            return None
        if row["result"] not in ("success", "failure") or verified_at.utcoffset() is None or outcome_id in seen:
            return None
        seen.add(outcome_id)
        effects.append({"outcomeId": outcome_id, "receiptId": receipt_id,
                        "verifiedAt": verified_at.isoformat(), "result": row["result"]})
    return {"orgId": org_id, "environmentId": environment_id, "runId": run_id, "effects": effects}
