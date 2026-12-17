"""Bridge unified-turn latency_breakdown into ai_pipeline_latency for Performance tab."""
from __future__ import annotations

import asyncio
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

# Ordered stages for Performance waterfall (TTFT path).
UNIFIED_TURN_PIPELINE_STAGES: tuple[tuple[str, str], ...] = (
    ("registry_tools_ms", "unified_registry_tools"),
    ("narrow_tools_ms", "unified_narrow_tools"),
    ("embed_query_ms", "unified_embed_query"),
    ("context_prompt_ms", "unified_context_prompt"),
    ("openai_create_schedule_ms", "unified_openai_schedule"),
    ("model_ttft_ms", "unified_model_ttft"),
    ("pre_first_token_overhead_ms", "unified_pre_token_overhead"),
    ("model_total_ms", "unified_model_total"),
)

CLASSICAL_PIPELINE_STAGES: tuple[str, ...] = (
    "retrieval",
    "rerank",
    "validation",
    "generation",
    "graph_lookup",
)


def _pipeline_stage_rows(breakdown: dict[str, Any]) -> tuple[tuple[str, int], ...]:
    """Select only the established stages and values representable by the sink.

    bool is an int subclass; NaN and infinity are floats. None of them is a
    measured duration. Comparisons also reject integers outside the SQL range.
    """
    from app.services.latency_tracking import normalize_pipeline_duration_ms

    rows: list[tuple[str, int]] = []
    for key, stage in (*UNIFIED_TURN_PIPELINE_STAGES, ("wall_to_first_token_ms", "unified_wall_ttft")):
        duration = normalize_pipeline_duration_ms(breakdown.get(key))
        if duration is not None:
            rows.append((stage, duration))
    return tuple(rows)


def bridge_unified_turn_breakdown_to_pipeline(
    settings: Any,
    *,
    org_id: str,
    breakdown: dict[str, Any],
    message_id: str | None = None,
    model_used: str | None = None,
    client: Any | None = None,
) -> None:
    """Fire-and-forget pipeline latency rows from unified-turn breakdown."""
    if not org_id or not breakdown:
        return

    # Snapshot the whitelisted stage values before scheduling. The mutable
    # producer breakdown may be updated/reused while the task is awaiting I/O.
    rows = _pipeline_stage_rows(breakdown)
    if not rows:
        return

    from app.services.latency_tracking import log_pipeline_latency

    async def _emit() -> None:
        for stage_name, duration_ms in rows:
            try:
                await log_pipeline_latency(
                    settings,
                    org_id=org_id,
                    stage_name=stage_name,
                    duration_ms=duration_ms,
                    message_id=message_id,
                    model_used=model_used,
                    client=client,
                )
            except Exception as exc:  # noqa: BLE001
                # A sink exception may include a request or database payload.
                # Stage and error class are sufficient for this diagnostic.
                logger.debug(
                    "unified_turn_pipeline_bridge_failed stage=%s error_type=%s",
                    stage_name,
                    type(exc).__name__,
                )

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_emit())
    except RuntimeError:
        asyncio.run(_emit())
