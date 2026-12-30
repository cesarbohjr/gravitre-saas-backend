"""In-process tick for past-due approval escalation and the weekly summary."""
from __future__ import annotations

import asyncio

from supabase import create_client

from app.config import Settings, get_settings
from app.core.db import shared_service_client
from app.core.logging import get_logger
from app.services.goal_pace_notices import run_goal_pace_tick
from app.services.intelligence_reports_service import run_intelligence_reports_tick
from app.services.ops_notifications import run_ops_notifications_tick
from app.services.sales_change_notices import run_sales_change_tick

logger = get_logger(__name__)

_INITIAL_DELAY_S = 300
_DEFAULT_INTERVAL_S = 900  # 15 min: escalations land soon after the SLA runs out


async def _run_once(settings: Settings) -> None:
    client = shared_service_client(settings, create_client)
    summary = await asyncio.to_thread(run_ops_notifications_tick, client)
    logger.info(
        "ops_notifications_tick orgs=%s escalated=%s summaries=%s",
        summary.get("orgs"),
        summary.get("escalated"),
        summary.get("summaries"),
    )
    # Scheduled Intelligence reports ride the same tick (15 min), so a report
    # set for 8:00 AM arrives by about 8:15 in the org's time zone.
    reports = await run_intelligence_reports_tick(client, settings)
    if reports:
        logger.info("intelligence_reports_tick sent=%s", reports)
    try:
        sales = await asyncio.to_thread(run_sales_change_tick, client)
        logger.info("sales_change_tick checked=%s told=%s settled=%s", sales["checked"], sales["told"], sales["settled"])
    except Exception as exc:  # noqa: BLE001 - tried again on the next tick
        logger.warning("sales_change_tick_failed error=%s", type(exc).__name__)
    # Last, and within its own time limit, so a slow measurement delays nothing above.
    try:
        pace = await asyncio.to_thread(run_goal_pace_tick, client)
        logger.info("goal_pace_tick checked=%s told=%s settled=%s", pace["checked"], pace["told"], pace["settled"])
    except Exception as exc:  # noqa: BLE001 - tried again on the next tick
        logger.warning("goal_pace_tick_failed error=%s", type(exc).__name__)


async def _loop(interval: int, settings: Settings) -> None:
    await asyncio.sleep(min(_INITIAL_DELAY_S, interval))
    while True:
        try:
            await _run_once(settings)
        except Exception as exc:  # noqa: BLE001
            logger.warning("ops_notifications_tick_failed error=%s", exc)
        await asyncio.sleep(interval)


def start_ops_notifications_scheduler() -> asyncio.Task | None:
    try:
        settings = get_settings()
        interval = int(getattr(settings, "ops_notifications_interval_seconds", _DEFAULT_INTERVAL_S) or 0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("ops notifications scheduler not started: %s", exc)
        return None
    if interval <= 0:
        logger.info("ops notifications scheduler disabled (interval<=0)")
        return None
    logger.info("ops notifications scheduler started interval=%ss", interval)
    return asyncio.create_task(_loop(interval, settings))


async def stop_ops_notifications_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.warning("ops notifications scheduler stop error: %s", exc)
