"""Temporal field aliases for Knowledge Fabric documents (Phase D item 3).

Proposal names: valid_from / valid_until / superseded_by
Existing columns: effective_at / superseded_at / (new) superseded_by
"""
from __future__ import annotations

import re
from datetime import UTC, date, datetime, time
from typing import Any

_START_FIELDS = ("effective_at", "valid_from")
_END_FIELDS = ("superseded_at", "valid_until")
_DATE_ONLY = re.compile(r"\d{4}-\d{2}-\d{2}\Z")


def resolve_temporal_fields(
    *,
    effective_at: str | None = None,
    superseded_at: str | None = None,
    valid_from: str | None = None,
    valid_until: str | None = None,
    superseded_by: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Normalize proposal aliases onto storage columns.

    Preference: explicit storage names, then aliases, then metadata aliases.
    """
    meta = metadata if isinstance(metadata, dict) else {}
    eff = effective_at or valid_from or meta.get("effective_at") or meta.get("valid_from")
    until = superseded_at or valid_until or meta.get("superseded_at") or meta.get("valid_until")
    by = superseded_by or meta.get("superseded_by")
    return {
        "effective_at": str(eff) if eff else None,
        "superseded_at": str(until) if until else None,
        "superseded_by": str(by) if by else None,
        # Proposal-facing aliases (same values; DB may also expose generated columns)
        "valid_from": str(eff) if eff else None,
        "valid_until": str(until) if until else None,
    }


def _boundary_pair(doc: dict[str, Any], fields: tuple[str, str]) -> tuple[Any, Any]:
    first, second = (doc.get(field) for field in fields)
    if first is None and second is None:
        meta = doc.get("metadata")
        if isinstance(meta, dict):
            first, second = (meta.get(field) for field in fields)
    return first, second


def _utc_instant(value: Any) -> datetime:
    if isinstance(value, str):
        if _DATE_ONLY.fullmatch(value):
            value = date.fromisoformat(value)
        else:
            value = datetime.fromisoformat(value)
    if isinstance(value, datetime) and value.utcoffset() is not None:
        return value.astimezone(UTC)
    if type(value) is date:
        # Keep date-only expiration exclusive from the start of that UTC day.
        return datetime.combine(value, time.min, tzinfo=UTC)
    raise ValueError("Temporal bounds require a date or timezone-aware timestamp")


def document_is_currently_valid(doc: dict[str, Any] | None, *, now_iso: str | None = None) -> bool:
    """Check the intersection of known bounds: inclusive start, exclusive end.

    Truly undated rows retain their legacy behavior; a supplied but unusable
    bound does not count as missing or make the document current.
    """
    if not isinstance(doc, dict):
        return True
    starts = [v for v in _boundary_pair(doc, _START_FIELDS) if v is not None]
    ends = [v for v in _boundary_pair(doc, _END_FIELDS) if v is not None]
    if not starts and not ends:
        return True
    try:
        now = datetime.now(UTC) if now_iso is None else _utc_instant(now_iso)
        return all(_utc_instant(start) <= now for start in starts) and all(
            now < _utc_instant(end) for end in ends
        )
    except (ValueError, TypeError, OverflowError):
        return False


def attach_temporal_aliases(doc: dict[str, Any] | None) -> dict[str, Any]:
    """Ensure both aliases exist without overwriting a supplied bound."""
    if not isinstance(doc, dict):
        return {}
    out = dict(doc)
    for fields in (_START_FIELDS, _END_FIELDS):
        first, second = _boundary_pair(doc, fields)
        if first is None:
            first = second
        if second is None:
            second = first
        for key, value in zip(fields, (first, second), strict=True):
            out[key] = value.isoformat() if isinstance(value, date) else value
    out["superseded_by"] = resolve_temporal_fields(
        superseded_by=doc.get("superseded_by"), metadata=doc.get("metadata"),
    )["superseded_by"]
    return out
