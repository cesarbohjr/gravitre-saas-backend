"""Read-only attempt disposition for workflow step readback.

A worker killed mid-step leaves its claimed row ``running``. A restart runs the
same step on a new row (the claimed row is not ``pending``) and, for a governed
write, settles the original durable receipt. The interrupted row is kept as the
record of that attempt and is never rewritten: on redelivery, staging matches it
only while it is ``running``.

Readers would otherwise show it as an active step of a finished run. This
derives an additive disposition for display, without changing any stored row or
the public ``status``. A row is ``interrupted`` only when all of these hold:

* the run is terminal (a running run's step may genuinely be running);
* the row is ``running`` and has a ``started_at``;
* another row for the same step (``step_id``) started later and reached a
  terminal step status: a later attempt has replaced it.

That later row is reported as ``supersededBy``. Anything else gets no
disposition.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

INTERRUPTED = "interrupted"
_TERMINAL_STEP_STATUSES = frozenset({"completed", "failed", "skipped"})


def _started(row: dict[str, Any]) -> datetime | None:
    value = row.get("started_at") or row.get("startedAt")
    if not value:
        return None
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)  # comparable either way


def interrupted_attempts(run_status: str | None, steps: list[dict[str, Any]]) -> dict[str, str]:
    """Map each interrupted attempt's row id to the id of the later attempt that replaced it."""
    from app.services.execution_outcome import is_terminal_run_status

    if not is_terminal_run_status(str(run_status or "")):
        return {}
    rows = [row for row in steps or [] if isinstance(row, dict) and row.get("id") and row.get("step_id")]
    out: dict[str, str] = {}
    for row in rows:
        started = _started(row)
        if str(row.get("status") or "") != "running" or started is None:
            continue
        later = [
            (other_started, str(other["id"]))
            for other in rows
            if other is not row
            and str(other.get("step_id")) == str(row.get("step_id"))
            and str(other.get("status") or "") in _TERMINAL_STEP_STATUSES
            and (other_started := _started(other)) is not None
            and other_started > started
        ]
        if later:
            out[str(row["id"])] = max(later)[1]
    return out


def attempt_fields(row_id: Any, interrupted: dict[str, str]) -> dict[str, Any]:
    """Additive readback fields: ``attemptDisposition`` and ``supersededBy`` (both null by default)."""
    superseded_by = interrupted.get(str(row_id))
    return {"attemptDisposition": INTERRUPTED if superseded_by else None, "supersededBy": superseded_by}
