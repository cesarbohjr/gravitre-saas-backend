"""Looks every few minutes for problems only the platform operator can settle. See app/services/operator_alerts.py."""
from __future__ import annotations

import asyncio

from supabase import create_client

from app.config import Settings, get_settings
from app.core.db import shared_service_client
from app.core.logging import get_logger
from app.services.operator_alerts import operator_addresses, tell_the_operator

logger = get_logger(__name__)


async def _loop(settings: Settings, interval: int) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(tell_the_operator, shared_service_client(settings, create_client), settings)
        except Exception as exc:  # noqa: BLE001
            logger.error("operator_alerts_failed error=%s", type(exc).__name__)


def start_operator_alert_scheduler() -> asyncio.Task | None:
    settings = get_settings()
    interval = int(settings.operator_alert_interval_seconds or 0)
    if interval <= 0:
        logger.warning("operator_alerts_off")
        return None
    if not operator_addresses(settings):
        logger.warning("operator_alerts_have_no_address")
    return asyncio.create_task(_loop(settings, interval))


async def stop_operator_alert_scheduler(task: asyncio.Task | None) -> None:
    if task:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
