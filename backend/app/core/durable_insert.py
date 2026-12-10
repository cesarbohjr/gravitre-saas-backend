"""Idempotent database effects with explicit identity readback after key conflict."""
from __future__ import annotations
from typing import Any
from uuid import UUID, NAMESPACE_URL, uuid5


def _identity(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return str(UUID(value))
        except ValueError:
            pass
    return value


def outcome_delivery_id(org_id: str, run_id: str, status: str, channel: str) -> str:
    return str(uuid5(NAMESPACE_URL,
        f"gravitre:outcome:v1:{_identity(org_id)}:{_identity(run_id)}:{status}:{channel}"))
