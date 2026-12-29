"""P27-08 dedicated queue/orphan worker OS process, no HTTP server.

The parent FastAPI process supervises this command; it does not supervise
itself or spawn any additional Railway service. A process crash cannot
terminate the API and the parent starts a replacement. If the API itself is
gone, this process ends at once: the next API starts its own worker, and the
interrupted run is recovered as after any crash.
"""
from __future__ import annotations

import asyncio
import os
import signal
import threading
import time

from app.config import get_settings
from app.core.logging import get_logger, setup_logging
from app.workers.isolated_workflow_supervisor import PARENT
from app.workers.workflow_worker import _worker_loop

logger = get_logger(__name__)


def _end_with(parent: int) -> None:
    while os.getppid() == parent:
        time.sleep(0.5)
    logger.error("isolated_workflow_worker_parent_gone")
    os._exit(1)


async def _work(poll: int, settings) -> None:
    """Asked to stop, it takes no more runs and finishes the one it has, for as long as the parent waits."""
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, asyncio.current_task().cancel)
    await _worker_loop(poll, settings)


def main() -> None:
    setup_logging(None)
    settings = get_settings()
    if not bool(getattr(settings, "workflow_worker_process_isolation_enabled", False)):
        raise SystemExit("P27 isolated worker entrypoint requires opt-in flag")
    if not bool(getattr(settings, "workflow_queue_enabled", True)):
        raise SystemExit("P27 isolated worker requires enabled workflow queue")
    logger.info("isolated_workflow_worker_child_ready")
    poll = max(1, int(getattr(settings, "workflow_queue_poll_seconds", 5) or 5))
    # It remembers who may do what, as the API does, so it has to hear when that changes.
    from app.auth.access_news import start_access_news
    from app.core.memory_cleanup import set_startup_objects_aside
    from app.observability.apm import init_sentry

    threading.Thread(target=_end_with, args=(int(os.environ.get(PARENT) or os.getppid()),), name="parent-watch", daemon=True).start()
    init_sentry(settings.app_env)
    start_access_news(settings.redis_url)
    set_startup_objects_aside()
    try:
        asyncio.run(_work(poll, settings))
    except asyncio.CancelledError:
        logger.info("isolated_workflow_worker_stopped")


if __name__ == "__main__":
    main()
