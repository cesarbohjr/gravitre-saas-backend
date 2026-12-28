"""Connector dispatch helpers (DB-backed throttling)."""
from __future__ import annotations


def connector_capacity(connector_type: str) -> tuple[float, float]:
    """Return (capacity, refill_per_sec) for connector type."""
    if connector_type == "slack":
        return 3.0, 1.0
    if connector_type == "email":
        return 2.0, 0.2
    if connector_type == "webhook":
        return 5.0, 2.0
    if connector_type == "mcp":
        return 10.0, 2.0
    if connector_type == "freshservice":
        # A run's few reads, its write and the read that proves it go out together; the steady rate stays one a second.
        # At most 65 in any minute.
        # Its lowest plan is reported to allow 100 a minute for the whole account; not confirmed in Freshservice's own docs.
        return 5.0, 1.0
    return 1.0, 1.0
