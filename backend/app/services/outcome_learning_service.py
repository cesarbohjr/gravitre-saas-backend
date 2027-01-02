"""Unified outcome tracking across all Gravitre intelligence systems."""
from __future__ import annotations

import asyncio
from app.core.async_bridge import spawn_background
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from app.config import Settings, get_settings
from app.core.io_pool import run_io, run_io_to_the_end
from app.core.logging import get_logger
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)

MIN_OUTCOMES = 5

OUTCOME_EVENTS = frozenset(
    [
        "recommendation_created",
        "recommendation_approved",
        "recommendation_rejected",
        "prediction_generated",
        "prediction_validated",
        "prediction_missed",
        "workflow_executed",
        "workflow_failed",
        "workflow_cancelled",
        "connector_action_executed",
        "connector_action_failed",
        "business_metric_improved",
        "business_metric_declined",
        "user_feedback_positive",
        "user_feedback_negative",
        "approval_required",
        "approval_granted",
        "approval_denied",
        # Item 4 — CRM-labeled outcomes (stored primarily in crm_recommendation_outcomes;
        # also allowed here so learning ingest can mirror when wired).
        "crm_contacted",
        "crm_replied",
        "crm_booked",
        "crm_won",
        "crm_lost",
    ]
)

# Tool/workflow success is execution evidence, not proof the business improved.
TOOL_SUCCESS_EVENTS = frozenset(
    {
        "connector_action_executed",
        "workflow_executed",
        "recommendation_created",
        "prediction_generated",
        "approval_required",
    }
)

BUSINESS_IMPACT_EVENTS = frozenset(
    {
        "business_metric_improved",
        "business_metric_declined",
        "prediction_validated",
        "prediction_missed",
        "crm_won",
        "crm_lost",
        "crm_booked",
        "crm_replied",
        "user_feedback_positive",
        "user_feedback_negative",
    }
)

POSITIVE_EVENTS = frozenset(
    {
        "recommendation_approved",
        "prediction_validated",
        "business_metric_improved",
        "user_feedback_positive",
        "approval_granted",
        "crm_won",
        "crm_booked",
        "crm_replied",
    }
)

NEGATIVE_EVENTS = frozenset(
    {
        "recommendation_rejected",
        "prediction_missed",
        "business_metric_declined",
        "user_feedback_negative",
        "approval_denied",
        "crm_lost",
    }
)
# For an agent or a workflow, whether its work finished is the question.
RUN_SUCCESS_EVENTS = frozenset({"workflow_executed", "connector_action_executed"})
RUN_FAILURE_EVENTS = frozenset({"workflow_failed", "connector_action_failed"})


def _proven(row: dict[str, Any]) -> bool:
    """A Play's result checked at its source, as ``learn_from_run_outcome`` records it, and not withdrawn since."""
    told = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return row.get("task_type") == "play_business_result" and bool(told.get("source_play_result_id")) and not told.get("withdrawn_at")


def _once_per_run(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One result for each run, however many records and measures it was checked by: one lost deal is measured three ways.

    A record went well if none of its checks says otherwise, and the run if more of its records did than didn't.
    When, or in what order, they were written has no say.
    """
    runs: dict[str, dict[str, dict[str, Any]]] = {}
    for row in rows:
        if row.get("outcome_event") not in POSITIVE_EVENTS | NEGATIVE_EVENTS:
            continue
        told = row["metadata"]
        records = runs.setdefault(str(told.get("workflow_run_id") or told["source_play_result_id"]), {})
        record = str(told.get("source_record") or told["source_play_result_id"])
        if record not in records or row["outcome_event"] in NEGATIVE_EVENTS:
            records[record] = row
    results = []
    for records in runs.values():
        bad = [row for row in records.values() if row["outcome_event"] in NEGATIVE_EVENTS]
        good = [row for row in records.values() if row["outcome_event"] in POSITIVE_EVENTS]
        results.append((good if len(good) > len(bad) else bad)[0])
    return results


def success_rate(rows: list[dict[str, Any]], *, of_runs: bool = False) -> tuple[float, int]:
    """The share that went well, and how many rows say how it went.

    Something made, shown or waiting hasn't gone well or badly yet, so it isn't counted: counting it
    as a failure lowered whatever was suggested most often.
    """
    good = POSITIVE_EVENTS | RUN_SUCCESS_EVENTS if of_runs else POSITIVE_EVENTS
    bad = NEGATIVE_EVENTS | RUN_FAILURE_EVENTS if of_runs else NEGATIVE_EVENTS
    told = [row.get("outcome_event") for row in rows if row.get("outcome_event") in good | bad]
    return (round(sum(1 for event in told if event in good) / len(told), 4) if told else 0.0), len(told)


MEMORY_LAYERS = (
    "conversation_memory",
    "task_state",
    "organization_facts",
    "entity_facts",
    "decisions",
    "observations",
    "business_outcomes",
)


def classify_outcome_layer(outcome_event: str) -> str:
    event = str(outcome_event or "").strip()
    if event in BUSINESS_IMPACT_EVENTS or event in {"crm_contacted"}:
        return "business_outcomes"
    if event in TOOL_SUCCESS_EVENTS or event in {"connector_action_failed", "workflow_failed", "workflow_cancelled"}:
        return "observations"
    if event in {"approval_granted", "approval_denied", "recommendation_approved", "recommendation_rejected"}:
        return "decisions"
    return "observations"


def tool_success_is_business_impact(outcome_event: str) -> bool:
    return False if outcome_event in TOOL_SUCCESS_EVENTS else outcome_event in BUSINESS_IMPACT_EVENTS


class OutcomeLearningService:
    """
    Unified outcome tracking across all Gravitre intelligence systems. Extends v8's
    outcome_attribution_service and v7's response_evaluation_service — does not replace either.
    """

    TABLE = "intelligence_outcome_events"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _client(self) -> Any:
        return get_supabase_client(self.settings)

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _validate_event(self, outcome_event: str) -> None:
        if outcome_event not in OUTCOME_EVENTS:
            raise ValueError(f"Invalid outcome_event: {outcome_event}")

    def _fire_and_forget(self, coro: Any) -> None:
        spawn_background(coro)

    async def _insert_event(
        self, payload: dict[str, Any], *, client: Any | None = None, strict: bool = False
    ) -> None:
        """Insert one ledger row, then mirror it.

        Best-effort by default. With ``strict`` a failed insert raises, so a
        caller that retries (the domain-event relay) can tell a lost write from
        a recorded one; mirroring after a successful insert never raises.
        """
        try:
            db = client or self._client()
            if strict:
                from app.core.durable_insert import insert_once

                acknowledged, created = await run_io_to_the_end(insert_once, db, self.TABLE, payload, identity=(
                    "org_id", "entity_type", "entity_id", "outcome_event",
                    "prediction_id", "recommendation_id",
                ))
                if not acknowledged:
                    raise RuntimeError("Strict learning ledger insert not acknowledged")
                if not created:
                    return  # replay must not emit another learner/mirror signal
            else:
                await run_io_to_the_end(db.table(self.TABLE).insert(payload).execute)
        except Exception as exc:
            if strict:
                raise
            logger.debug("outcome_learning_insert_skipped error=%s", exc)
            return
        try:
            self._mirror_clickhouse(payload)
            from app.services.learning_signal_aggregator import get_learning_signal_aggregator

            await get_learning_signal_aggregator(self.settings).ingest_outcome_event(payload)
        except Exception as exc:  # noqa: BLE001
            logger.debug("outcome_learning_mirror_skipped error=%s", exc)

    async def _write_event(self, payload: dict[str, Any], *, client: Any | None, strict: bool) -> None:
        # Default calls keep the original one-argument _insert_event call.
        if client is None and not strict:
            await self._insert_event(payload)
        else:
            await self._insert_event(payload, client=client, strict=strict)

    def _mirror_clickhouse(self, row: dict[str, Any]) -> None:
        try:
            from app.services.clickhouse_service import get_clickhouse_service

            ch_row = {
                "org_id": str(row.get("org_id") or ""),
                "outcome_event": str(row.get("outcome_event") or ""),
                "entity_type": str(row.get("entity_type") or ""),
                "entity_id": str(row.get("entity_id") or ""),
                "model_name": str(row.get("model_name") or ""),
                "confidence_score": float(row.get("confidence_score") or 0),
                "created_at": datetime.now(timezone.utc).replace(tzinfo=None),
            }
            spawn_background(
                get_clickhouse_service().insert_events("gravitre.intelligence_outcome_events", [ch_row])
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("outcome_learning_clickhouse_skipped error=%s", exc)

    async def record_recommendation_outcome(
        self,
        org_id: str,
        recommendation_id: str,
        outcome_event: str,
        *,
        department: str | None = None,
        task_type: str | None = None,
        model_name: str | None = None,
        confidence_score: float | None = None,
        before_value: float | None = None,
        after_value: float | None = None,
        measured_at: str | None = None,
        strategy_key: str | None = None,
        domain_context: dict[str, Any] | None = None,
        retrieval_effectiveness: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
        outcome_id: str | None = None,
        client: Any | None = None,
        strict: bool = False,
    ) -> None:
        self._validate_event(outcome_event)
        metadata = dict(metadata or {})
        if strategy_key:
            metadata["strategy_key"] = strategy_key
        if domain_context:
            metadata["domain"] = {
                "industry": domain_context.get("industry_key") or domain_context.get("industry"),
                "department": domain_context.get("department_key") or domain_context.get("department"),
                "subdomain": domain_context.get("subdomain_key") or domain_context.get("subdomain"),
                "confidence": domain_context.get("confidence"),
                "profile_id": domain_context.get("profile_id"),
            }
        if retrieval_effectiveness:
            metadata["retrieval_effectiveness"] = retrieval_effectiveness
        payload = {
            "id": outcome_id or str(uuid4()),
            "org_id": org_id,
            "outcome_event": outcome_event,
            "entity_type": "recommendation",
            "entity_id": recommendation_id,
            "recommendation_id": recommendation_id,
            "department": department,
            "task_type": task_type,
            "model_name": model_name,
            "confidence_score": confidence_score,
            "before_value": before_value,
            "after_value": after_value,
            "measured_at": measured_at,
            "measurement_status": "recorded" if measured_at else "pending",
            "metadata": metadata,
            "created_at": self._now_iso(),
        }
        await self._write_event(payload, client=client, strict=strict)

    def record_recommendation_outcome_async(self, **kwargs: Any) -> None:
        self._fire_and_forget(self.record_recommendation_outcome(**kwargs))

    async def record_crm_outcome(
        self,
        *,
        org_id: str,
        outcome_event: str,
        external_record_id: str,
        recommendation_id: str | None = None,
        connector_type: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Async CRM label write into intelligence_outcome_events (Phase 5.1)."""
        self._validate_event(outcome_event)
        meta = dict(metadata or {})
        if connector_type:
            meta.setdefault("connector_type", connector_type)
        entity_id = recommendation_id or external_record_id
        payload = {
            "id": str(uuid4()),
            "org_id": org_id,
            "outcome_event": outcome_event,
            "entity_type": "crm_deal" if not recommendation_id else "recommendation",
            "entity_id": entity_id,
            "recommendation_id": recommendation_id or external_record_id,
            "department": "sales",
            "task_type": "crm_outcome",
            "model_name": None,
            "confidence_score": None,
            "before_value": None,
            "after_value": None,
            "measured_at": self._now_iso(),
            "measurement_status": "recorded",
            "metadata": meta,
            "created_at": self._now_iso(),
        }
        await self._insert_event(payload)

    def record_crm_outcome_async(self, **kwargs: Any) -> None:
        self._fire_and_forget(self.record_crm_outcome(**kwargs))

    async def record_prediction_outcome(
        self,
        org_id: str,
        prediction_id: str,
        model_name: str,
        predicted_value: float,
        actual_value: float | None,
        outcome_event: str,
        measurement_available: bool = True,
        *,
        metadata: dict[str, Any] | None = None,
        outcome_id: str | None = None,
        client: Any | None = None,
        strict: bool = False,
    ) -> dict[str, Any]:
        self._validate_event(outcome_event)
        if not measurement_available:
            return {"measurement_status": "insufficient_data", "prediction_id": prediction_id}
        if actual_value is None:
            try:
                from app.temporal.starters import start_outcome_measurement_workflow

                await start_outcome_measurement_workflow(prediction_id)
            except Exception as exc:  # noqa: BLE001
                logger.debug("outcome_measurement_schedule_skipped id=%s error=%s", prediction_id, exc)
            return {
                "measurement_status": "pending_measurement",
                "prediction_id": prediction_id,
                "model_name": model_name,
            }
        accuracy = 1.0 - min(1.0, abs(float(predicted_value) - float(actual_value)) / max(abs(float(actual_value)), 1.0))
        payload = {
            "id": outcome_id or str(uuid4()),
            "org_id": org_id,
            "outcome_event": outcome_event,
            "entity_type": "prediction",
            "entity_id": prediction_id,
            "prediction_id": prediction_id,
            "model_name": model_name,
            "before_value": predicted_value,
            "after_value": actual_value,
            "measured_at": self._now_iso(),
            "measurement_status": "recorded",
            "metadata": {**dict(metadata or {}), "accuracy": round(accuracy, 4)},
            "created_at": self._now_iso(),
        }
        await self._write_event(payload, client=client, strict=strict)
        return {"measurement_status": "recorded", "accuracy": round(accuracy, 4)}

    async def record_workflow_outcome(
        self,
        org_id: str,
        workflow_id: str,
        workflow_run_id: str,
        outcome_event: str,
        error: str | None = None,
    ) -> None:
        self._validate_event(outcome_event)
        payload = {
            "id": str(uuid4()),
            "org_id": org_id,
            "outcome_event": outcome_event,
            "entity_type": "workflow",
            "entity_id": workflow_id,
            "workflow_id": workflow_id,
            "workflow_run_id": workflow_run_id,
            "metadata": {"error": error} if error else {},
            "created_at": self._now_iso(),
        }
        await self._insert_event(payload)

    async def record_agent_outcome(
        self,
        org_id: str,
        agent_id: str,
        task_description: str,
        outcome_event: str,
        execution_mode: str | None = None,
    ) -> None:
        self._validate_event(outcome_event)
        payload = {
            "id": str(uuid4()),
            "org_id": org_id,
            "outcome_event": outcome_event,
            "entity_type": "agent",
            "entity_id": agent_id,
            "agent_id": agent_id,
            "metadata": {"task_description": task_description, "execution_mode": execution_mode},
            "created_at": self._now_iso(),
        }
        await self._insert_event(payload)

    async def record_connector_action_outcome(
        self,
        org_id: str,
        connector_id: str,
        action_name: str,
        outcome_event: str,
        latency_ms: int | None = None,
    ) -> None:
        self._validate_event(outcome_event)
        payload = {
            "id": str(uuid4()),
            "org_id": org_id,
            "outcome_event": outcome_event,
            "entity_type": "connector",
            "entity_id": connector_id,
            "connector_id": connector_id,
            "metadata": {
                "action_name": action_name,
                "latency_ms": latency_ms,
                "impact_claimed": False,
                "memory_layer": classify_outcome_layer(outcome_event),
            },
            "created_at": self._now_iso(),
        }
        await self._insert_event(payload)

    async def _fetch_events(
        self,
        org_id: str,
        *,
        entity_type: str | None = None,
        entity_id: str | None = None,
        since_days: int = 30,
        strict: bool = False,
    ) -> list[dict[str, Any]]:
        try:
            since = datetime.now(timezone.utc) - timedelta(days=since_days)
            q = (
                self._client()
                .table(self.TABLE)
                .select("*")
                .eq("org_id", org_id)
                .gte("created_at", since.isoformat())
                .order("created_at", desc=True)
                .limit(500)
            )
            if entity_type:
                q = q.eq("entity_type", entity_type)
            if entity_id:
                q = q.eq("entity_id", entity_id)
            return (await run_io(q.execute)).data or []
        except Exception as exc:  # noqa: BLE001
            logger.debug("outcome_learning_fetch_skipped org_id=%s error=%s", org_id, exc)
            if strict:
                raise
            return []

    async def calculate_outcome_score(
        self,
        org_id: str,
        entity_type: str,
        entity_id: str,
        since_days: int = 30,
        *,
        proven_only: bool = False,
    ) -> dict[str, Any]:
        rows = await self._fetch_events(org_id, entity_type=entity_type, entity_id=entity_id, since_days=since_days)
        if proven_only:
            rows = _once_per_run([row for row in rows if _proven(row)])
        score, told = success_rate(rows, of_runs=entity_type in ("agent", "workflow"))
        if told < MIN_OUTCOMES:
            return {
                "status": "insufficient_data",
                "min_required": MIN_OUTCOMES,
                "events_found": told,
                "entity_type": entity_type,
                "entity_id": entity_id,
            }
        return {
            "status": "ok",
            "score": score,
            "events_count": told,
            "entity_type": entity_type,
            "entity_id": entity_id,
        }

    async def get_model_outcome_score(self, org_id: str, model_name: str) -> dict[str, Any]:
        rows = await self._fetch_events(org_id)
        model_rows = [r for r in rows if str(r.get("model_name") or "") == model_name]
        score, told = success_rate(model_rows)
        if told < MIN_OUTCOMES:
            return {"status": "insufficient_data", "min_required": MIN_OUTCOMES, "model_name": model_name}
        return {
            "status": "ok",
            "model_name": model_name,
            "score": score,
            "events_count": told,
        }

    async def get_agent_success_rate(self, org_id: str, agent_id: str) -> dict[str, Any]:
        return await self.calculate_outcome_score(org_id, "agent", agent_id)

    async def fetch_recent_events(self, org_id: str, *, since_hours: int = 24, strict: bool = False) -> list[dict[str, Any]]:
        """Public, org-wide (no entity filter) window of real outcome events.

        Added for Phase 2 Intelligence Core (2026-09-11): the Core visualization needs a
        recent-activity window per department, not per-entity, so this wraps `_fetch_events`
        with a precise hour-level cutoff instead of `_fetch_events`'s day-granular `since_days`.
        Returns only real rows already present in `intelligence_outcome_events` — never
        synthesizes data when the table is empty or unreachable. With `strict`, unreachable raises.
        """
        since_days = max(1, (since_hours + 23) // 24)
        rows = await self._fetch_events(org_id, since_days=since_days, **({"strict": True} if strict else {}))
        cutoff = datetime.now(timezone.utc) - timedelta(hours=since_hours)
        recent: list[dict[str, Any]] = []
        for row in rows:
            created_raw = row.get("created_at")
            if not created_raw:
                continue
            try:
                created = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
            except ValueError:
                continue
            if created >= cutoff:
                recent.append(row)
        return recent

    async def get_workflow_success_rate(self, org_id: str, workflow_id: str) -> dict[str, Any]:
        return await self.calculate_outcome_score(org_id, "workflow", workflow_id)

    async def get_department_outcome_summary(self, org_id: str, department: str) -> dict[str, Any]:
        rows = await self._fetch_events(org_id)
        dept_rows = [r for r in rows if str(r.get("department") or "").lower() == department.lower()]
        score, told = success_rate(dept_rows)
        if told < MIN_OUTCOMES:
            return {"status": "insufficient_data", "department": department, "min_required": MIN_OUTCOMES}
        return {
            "status": "ok",
            "department": department,
            "score": score,
            "events_count": told,
        }

    async def get_training_signal_candidates(self, org_id: str) -> list[dict[str, Any]]:
        rows = await self._fetch_events(org_id)
        candidates: list[dict[str, Any]] = []
        for row in rows:
            if not row.get("measured_at"):
                continue
            before = row.get("before_value")
            after = row.get("after_value")
            if before is None and after is None and row.get("outcome_event") not in POSITIVE_EVENTS:
                continue
            candidates.append(
                {
                    "outcome_event": row.get("outcome_event"),
                    "model_name": row.get("model_name"),
                    "task_type": row.get("task_type"),
                    "department": row.get("department"),
                    "before_value": before,
                    "after_value": after,
                    "measured_at": row.get("measured_at"),
                }
            )
        return candidates

    async def load_admin_outcomes_summary(self, org_id: str, *, period_days: int = 7) -> dict[str, Any]:
        rows = await self._fetch_events(org_id, since_days=period_days)
        by_event: dict[str, int] = {}
        by_department: dict[str, int] = {}
        insufficient = 0
        for row in rows:
            event = str(row.get("outcome_event") or "unknown")
            by_event[event] = by_event.get(event, 0) + 1
            dept = str(row.get("department") or "unknown")
            by_department[dept] = by_department.get(dept, 0) + 1
            if row.get("measurement_status") == "insufficient_data":
                insufficient += 1
        total = len(rows) or 1
        return {
            "summary": {"total_events": len(rows), "period_days": period_days},
            "by_event_type": by_event,
            "by_department": by_department,
            "recent_events": rows[:20],
            "insufficient_data_rate": round(insufficient / total, 4),
            "period_days": period_days,
        }

    async def get_domain_optimization_metrics(self, org_id: str, *, period_days: int = 30) -> dict[str, Any]:
        summary = await self.load_admin_outcomes_summary(org_id, period_days=period_days)
        return {
            "total_events": summary.get("summary", {}).get("total_events", 0),
            "insufficient_data_rate": summary.get("insufficient_data_rate"),
            "by_event_type": summary.get("by_event_type") or {},
            "by_department": summary.get("by_department") or {},
            "period_days": period_days,
        }


_outcome_learning_service: OutcomeLearningService | None = None


def get_outcome_learning_service(settings: Settings | None = None) -> OutcomeLearningService:
    global _outcome_learning_service
    if _outcome_learning_service is None or settings is not None:
        _outcome_learning_service = OutcomeLearningService(settings)
    return _outcome_learning_service
