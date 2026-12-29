"""Per-stage latency instrumentation for the intelligence pipeline."""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from functools import wraps
from typing import Any, ParamSpec, TypeVar
from uuid import uuid4

from app.core.logging import get_logger
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)

P = ParamSpec("P")
T = TypeVar("T")

# ai_pipeline_latency.duration_ms is a PostgreSQL integer (nonnegative).
_MAX_DURATION_MS = (1 << 31) - 1


def normalize_pipeline_duration_ms(value: Any) -> int | None:
    """Only measured, finite nonnegative durations representable by the sink."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not 0 <= value <= _MAX_DURATION_MS:
        return None
    return int(value)


async def log_pipeline_latency(
    settings: Any,
    *,
    org_id: str,
    stage_name: str,
    duration_ms: int,
    message_id: str | None = None,
    cache_hit: bool = False,
    tier: str | None = None,
    model_used: str | None = None,
    estimated_cost_usd: float | None = None,
    client: Any | None = None,
) -> None:
    normalized_duration = normalize_pipeline_duration_ms(duration_ms)
    if normalized_duration is None:
        return
    duration_ms = normalized_duration
    from app.services.speculative_execution import current_scope

    scope = current_scope()
    if scope is not None:
        # A discarded speculative run must not leave latency rows behind.
        scope.defer(
            "latency.pipeline",
            lambda: log_pipeline_latency(
                settings,
                org_id=org_id,
                stage_name=stage_name,
                duration_ms=duration_ms,
                message_id=message_id,
                cache_hit=cache_hit,
                tier=tier,
                model_used=model_used,
                estimated_cost_usd=estimated_cost_usd,
                client=client,
            ),
        )
        return
    row = {
        "id": str(uuid4()),
        "org_id": org_id,
        "message_id": message_id,
        "stage_name": stage_name,
        "duration_ms": int(duration_ms),
        "cache_hit": bool(cache_hit),
    }
    if tier:
        row["tier"] = tier
    if model_used:
        row["model_used"] = model_used
    if estimated_cost_usd is not None:
        row["estimated_cost_usd"] = estimated_cost_usd

    def write() -> None:
        db = client or get_supabase_client(settings)
        db.table("ai_pipeline_latency").insert(row).execute()

    try:
        # On the event loop each of these diagnostics, eight or more to a chat, held every other request until the database answered.
        await asyncio.to_thread(write)
    except Exception as exc:  # noqa: BLE001
        logger.debug(
            "ai_pipeline_latency insert skipped org_id=%s stage=%s error_type=%s",
            org_id,
            stage_name,
            type(exc).__name__,
        )
        return

    # ClickHouse dual-write (fire-and-forget; Postgres write above is authoritative)
    try:
        from app.services.clickhouse_service import get_clickhouse_service

        ch_row = {
            "org_id": org_id,
            "message_id": message_id,
            "stage_name": stage_name,
            "tier": tier or "",
            "duration_ms": int(duration_ms),
            "cache_hit": bool(cache_hit),
            "model_used": model_used or "",
            "cost_usd": float(estimated_cost_usd or 0),
            "created_at": datetime.now(timezone.utc).replace(tzinfo=None),
        }
        asyncio.create_task(
            get_clickhouse_service().insert_events("gravitre.pipeline_events", [ch_row])
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("clickhouse_pipeline_event_skipped org_id=%s error_type=%s", org_id, type(exc).__name__)


def latency_stage(stage_name: str) -> Callable[[Callable[P, Awaitable[T]]], Callable[P, Awaitable[T]]]:
    """Decorator for async functions; expects org_id and optional message_id kwargs."""

    def decorator(func: Callable[P, Awaitable[T]]) -> Callable[P, Awaitable[T]]:
        @wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            started = time.monotonic()
            cache_hit = bool(kwargs.get("cache_hit"))
            try:
                return await func(*args, **kwargs)
            finally:
                org_id = kwargs.get("org_id")
                settings = kwargs.get("settings")
                message_id = kwargs.get("message_id")
                if org_id and settings:
                    duration_ms = int((time.monotonic() - started) * 1000)
                    asyncio.create_task(
                        log_pipeline_latency(
                            settings,
                            org_id=str(org_id),
                            stage_name=stage_name,
                            duration_ms=duration_ms,
                            message_id=str(message_id) if message_id else None,
                            cache_hit=cache_hit,
                            client=kwargs.get("client"),
                        )
                    )

        return wrapper

    return decorator
