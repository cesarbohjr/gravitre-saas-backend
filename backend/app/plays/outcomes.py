"""Typed Play business results on the existing intelligence outcome substrate.

Execution success and business success remain separate. This module never
upgrades provider acceptance or a completed workflow into VERIFIED SUCCESS.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import uuid4


PLAY_BUSINESS_RESULT_EVENT = "play_business_result"


class BusinessResultStatus(StrEnum):
    DETECTED = "DETECTED"
    RECOMMENDED = "RECOMMENDED"
    ACTIONED = "ACTIONED"
    PENDING_VERIFICATION = "PENDING VERIFICATION"
    VERIFIED_SUCCESS = "VERIFIED SUCCESS"
    VERIFIED_FAILURE = "VERIFIED FAILURE"
    INCONCLUSIVE = "INCONCLUSIVE"


class AttributionType(StrEnum):
    DIRECT = "direct"
    CORRELATIONAL = "correlational"
    ASSISTED = "assisted"
    NONE = "none"


@dataclass(frozen=True)
class SourceRecordRef:
    system: str
    record_type: str
    record_id: str


@dataclass(frozen=True)
class PlayBusinessResult:
    org_id: str
    play_key: str
    play_version: str
    outcome_type: str
    status: BusinessResultStatus
    metric_key: str | None = None
    workflow_id: str | None = None
    workflow_run_id: str | None = None
    play_instance_id: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    agent_id: str | None = None
    connector_id: str | None = None
    baseline_value: float | None = None
    result_value: float | None = None
    unit: str | None = None
    currency: str | None = None
    confidence: float | None = None
    attribution_type: AttributionType = AttributionType.NONE
    attribution_weight: float | None = None
    source_records: tuple[SourceRecordRef, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    action_tools: tuple[str, ...] = ()
    verification_method: str | None = None
    occurred_at: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    # The attested recommendation behind the write, when the run's lineage proves one.
    recommendation_id: str | None = None

    @property
    def delta_value(self) -> float | None:
        if self.baseline_value is None or self.result_value is None:
            return None
        return self.result_value - self.baseline_value

    @property
    def verified(self) -> bool:
        return self.status in {
            BusinessResultStatus.VERIFIED_SUCCESS,
            BusinessResultStatus.VERIFIED_FAILURE,
        }

    def validate(self) -> None:
        if not self.org_id or not self.play_key or not self.outcome_type:
            raise ValueError("org_id, play_key, and outcome_type are required")
        if self.confidence is not None and not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        if self.attribution_weight is not None and not 0.0 <= self.attribution_weight <= 1.0:
            raise ValueError("attribution_weight must be between 0 and 1")
        if self.verified and not self.verification_method:
            raise ValueError("verified business results require verification_method")
        if self.status == BusinessResultStatus.VERIFIED_SUCCESS:
            if self.outcome_type == "action_execution":
                raise ValueError("action execution cannot be promoted to VERIFIED SUCCESS")
            if not self.source_records:
                raise ValueError("VERIFIED SUCCESS requires at least one source-of-record reference")
            if not self.metric_key:
                raise ValueError("VERIFIED SUCCESS requires a measured metric_key")
            if self.baseline_value is None or self.result_value is None:
                raise ValueError("VERIFIED SUCCESS requires baseline_value and result_value")
        if self.currency and (self.unit or "").lower() not in {"currency", "money", "revenue"}:
            raise ValueError("currency is only valid for a monetary unit")

    def to_storage_row(self) -> dict[str, Any]:
        self.validate()
        now = datetime.now(timezone.utc).isoformat()
        metadata = {
            **dict(self.metadata or {}),
            "contract": "play_business_result/v1",
            "play_key": self.play_key,
            "play_version": self.play_version,
            "play_instance_id": self.play_instance_id,
            "outcome_type": self.outcome_type,
            "metric_key": self.metric_key,
            "delta_value": self.delta_value,
            "unit": self.unit,
            "currency": self.currency,
            "attribution_type": self.attribution_type.value,
            "attribution_weight": self.attribution_weight,
            "source_records": [asdict(ref) for ref in self.source_records],
            "evidence_ids": list(self.evidence_ids),
            "action_tools": list(self.action_tools),
            "verification_state": self.status.value,
            "verification_method": self.verification_method,
            "verified": self.verified,
            "occurred_at": self.occurred_at,
            "recorded_at": now,
        }
        row = {
            "id": str(uuid4()),
            "org_id": self.org_id,
            "outcome_event": PLAY_BUSINESS_RESULT_EVENT,
            "entity_type": self.entity_type or "play",
            "entity_id": self.entity_id or self.play_instance_id or self.play_key,
            "workflow_id": self.workflow_id,
            "workflow_run_id": self.workflow_run_id,
            "agent_id": self.agent_id,
            "connector_id": self.connector_id,
            "confidence_score": self.confidence,
            "before_value": self.baseline_value,
            "after_value": self.result_value,
            "measured_at": self.occurred_at if self.verified else None,
            "measurement_status": (
                "recorded" if self.verified else self.status.value.lower().replace(" ", "_")
            ),
            "metadata": metadata,
            "created_at": now,
        }
        if self.recommendation_id:
            row["recommendation_id"] = self.recommendation_id
        return row


def record_play_business_result(
    client: Any, result: PlayBusinessResult, *, delivery_id: str | None = None,
) -> dict[str, Any]:
    """Persist a validated result; terminal bridge deliveries have stable identities."""
    row = result.to_storage_row()
    if delivery_id:
        from app.core.durable_insert import insert_once

        row["id"] = delivery_id
        acknowledged, _ = insert_once(
            client, "intelligence_outcome_events", row,
            identity=("org_id", "outcome_event", "workflow_run_id", "workflow_id", "entity_type", "entity_id"),
        )
        if not acknowledged:
            raise RuntimeError("Play outcome delivery was not acknowledged")
        return row
    response = client.table("intelligence_outcome_events").insert(row).execute()
    data = response.data or []
    return dict(data[0]) if data else row


def list_play_business_results(
    client: Any,
    org_id: str,
    *,
    play_key: str | None = None,
    limit: int = 50,
    since: str | None = None,
    max_limit: int = 200,
    paginate: bool = False,
) -> list[dict[str, Any]]:
    """Read Play results only; all queries are explicitly org-scoped.

    Scoped Objective measurements request a complete bounded read; if the
    bound is exceeded, fail rather than use a truncated total to replan.
    """
    def base_query():
        q = (
            client.table("intelligence_outcome_events")
            .select(
                "id, org_id, outcome_event, entity_type, entity_id, workflow_id, "
                "workflow_run_id, agent_id, connector_id, confidence_score, "
                "before_value, after_value, measured_at, measurement_status, metadata, created_at"
            )
            .eq("org_id", org_id)
            .eq("outcome_event", PLAY_BUSINESS_RESULT_EVENT)
        )
        if since:
            q = q.gte("created_at", since)
        return q

    cap = max(1, min(int(limit), int(max_limit)))
    if not paginate:
        rows = list(base_query().order("created_at", desc=True).limit(cap).execute().data or [])
    else:
        rows = []
        cursor = None
        page_size = min(250, cap + 1)
        while True:
            q = base_query().order("id")
            if cursor:
                q = q.gt("id", cursor)
            page = list(q.limit(page_size).execute().data or [])
            rows.extend(page)
            if len(rows) > cap:
                raise RuntimeError("Objective measurement exceeds the complete evidence bound")
            if len(page) < page_size:
                break
            next_cursor = str(page[-1].get("id") or "")
            if not next_cursor or (cursor and next_cursor <= cursor):
                raise RuntimeError("Objective measurement pagination did not advance")
            cursor = next_cursor
    if play_key:
        wanted = play_key.strip().lower()
        rows = [
            row
            for row in rows
            if str((row.get("metadata") or {}).get("play_key") or "").strip().lower() == wanted
        ]
    return rows
