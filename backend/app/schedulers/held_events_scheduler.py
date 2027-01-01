"""Starts the events that waited for a busy workflow. The database hands each one to a single caller, so more than one process may run it."""
from __future__ import annotations

import asyncio
from typing import Any

from supabase import create_client

from app.config import get_settings
from app.core.db import shared_service_client
from app.core.logging import get_logger
from app.services import unstarted_event_runs
from app.services.held_workflow_events import claim_next, forget_closed, holding, settle_unanswered, start_held

logger = get_logger(__name__)

_told: set[str] = set()
AT_ONCE = 4  # A read-only workflow runs to its end inside its start.


async def _apart(what: str, work: Any, *args: Any) -> Any:
    """One part that fails doesn't stop the others."""
    try:
        done = await asyncio.to_thread(work, *args)
    except Exception as exc:  # noqa: BLE001
        problem = f"{what}:{getattr(exc, 'code', None) or type(exc).__name__}"
        if problem not in _told:  # Every tick would say the same, such as before the table exists.
            _told.add(problem)
            logger.error("held_events_%s_failed error=%s", *problem.split(":", 1))
        return None
    _told.difference_update([problem for problem in _told if problem.startswith(f"{what}:")])
    return done


def _keep(running: set[asyncio.Task], work: Any) -> None:
    task = asyncio.create_task(work)
    running.add(task)
    task.add_done_callback(running.discard)


async def _start(settings: Any, client: Any, held: dict[str, Any]) -> None:
    try:
        await start_held(settings, client, held)
    except Exception as exc:  # noqa: BLE001
        # It stays as starting, and settle_unanswered moves it on.
        logger.error("held_event_unsettled org_id=%s workflow_id=%s error=%s", held.get("org_id"), held.get("workflow_id"), type(exc).__name__)


async def tick(settings: Any, client: Any, running: set[asyncio.Task]) -> None:
    await _apart("settle", settle_unanswered, client)
    free = AT_ONCE - len(running)
    for held in (await _apart("claim", claim_next, client, free) or []) if free > 0 else []:
        _keep(running, _start(settings, client, held))


async def _loop(settings: Any, seconds: int) -> None:
    client = shared_service_client(settings, create_client)
    running: set[asyncio.Task] = set()
    ticks = 0
    try:
        while True:
            await asyncio.sleep(seconds)
            await tick(settings, client, running)
            if ticks % max(3600 // seconds, 1) == 0:
                await _apart("cleanup", forget_closed, client)
            if ticks % max(60 // seconds, 1) == 0 and len(running) < AT_ONCE:
                for run in (await _apart("unstarted", unstarted_event_runs.find, settings, client) or [])[:AT_ONCE - len(running)]:
                    _keep(running, unstarted_event_runs.start_again(settings, client, run))
            ticks += 1
    finally:
        for task in running:
            task.cancel()


def start_held_events_scheduler() -> asyncio.Task | None:
    settings = get_settings()
    return asyncio.create_task(_loop(settings, settings.workflow_held_events_interval_seconds)) if holding(settings) else None


async def stop_held_events_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
