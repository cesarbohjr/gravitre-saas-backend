"""Background consumer for durable workflow run queue (STA-94)."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.workflows.execute import execute_workflow_steps
from app.workflows.repository import (
    get_worker_run_with_steps as get_run_with_steps,
    get_supabase_client,
)
from app.workers.workflow_queue import (
    acknowledge_workflow_run,
    dequeue_workflow_run,
    parse_workflow_run_job,
    requeue_workflow_run,
    renew_workflow_run_claim,
    workflow_queue_lease_seconds,
    workflow_run_claim,
)

logger = get_logger(__name__)


def process_workflow_run_job(settings: Settings, job_raw: str) -> bool:
    """Execute one queued workflow run. Returns True when a job was processed."""
    job = parse_workflow_run_job(job_raw)
    if job is None:
        logger.warning("workflow_worker_invalid_job payload=%s", job_raw[:200])
        return True

    client = get_supabase_client(settings)
    run = get_run_with_steps(client, job.org_id, job.run_id)
    if not run:
        logger.warning(
            "workflow_worker_run_missing org_id=%s run_id=%s",
            job.org_id,
            job.run_id,
        )
        return True

    # A queued redelivery must not bypass human approval, operator pauses,
    # or a P27 orphan graph checkpoint. In particular, a crashed worker can
    # leave the run 'running' even after the provider applied its write.
    # ONLY the fenced SQL orphan reconciler may settle that uncertain effect.
    state = str(run.get("status") or "").lower()
    if state in {
        "completed", "partial_success", "failed", "cancelled", "rejected", "paused",
        "pending_approval", "awaiting_approval", "flagged_for_review",
        "verification_inconclusive",
    }:
        return True

    definition = run.get("definition_snapshot") or {}
    parameters = run.get("parameters") or {}
    batch_continuation = parameters.get("_workflow_batch_continuation") if isinstance(parameters, dict) else None
    if isinstance(batch_continuation, dict) and batch_continuation.get("version") == 1:
        # Do not feed a claimed graph continuation back into the full-run
        # executor on a legacy delivery or a process restart.
        logger.info("workflow_worker_batch_continuation_owned run_id=%s", job.run_id)
        return True
    checkpoint = parameters.get("_graph_execution") if isinstance(parameters, dict) else None
    if (
        state == "running"
        and isinstance(checkpoint, dict)
        and checkpoint.get("pause_reason") == "executor_in_flight"
    ):
        logger.warning(
            "workflow_worker_uncertain_write_redelivery_blocked org_id=%s run_id=%s",
            job.org_id, job.run_id,
        )
        return True
    actor_id = str(run.get("triggered_by") or "system")
    environment_name = str(run.get("environment") or "default")

    try:
        final_status, step_rows, errors, rate_limited = execute_workflow_steps(
            settings=settings,
            org_id=job.org_id,
            user_id=actor_id,
            run_id=job.run_id,
            definition=definition,
            parameters=parameters,
            client=client,
            environment_name=environment_name,
            outcome_source="worker",
        )
        logger.info(
            "workflow_worker_completed org_id=%s run_id=%s status=%s steps=%s rate_limited=%s errors=%s",
            job.org_id,
            job.run_id,
            final_status,
            len(step_rows),
            rate_limited,
            len(errors),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "workflow_worker_failed org_id=%s run_id=%s error=%s",
            job.org_id,
            job.run_id,
            str(exc),
        )
        # Crash path: ensure terminal fanout so the run cannot stay 'running'.
        try:
            from app.services.execution_outcome import VerifiedOutputRef, finalize_execution_outcome

            finalize_execution_outcome(
                client,
                org_id=job.org_id,
                status="failed",
                source="worker",
                actor_id=actor_id,
                run_id=job.run_id,
                workflow_id=str(run.get("workflow_id") or "") or None,
                error_summary=str(exc)[:2000],
                verified_output=VerifiedOutputRef(
                    result_url=f"/runs/{job.run_id}",
                    entity_type="workflow_run",
                    entity_id=job.run_id,
                    summary=str(exc)[:2000],
                ),
                metadata={"path": "workflow_worker_crash"},
            )
        except Exception as finalize_exc:  # noqa: BLE001
            logger.warning(
                "workflow_worker_crash_finalize_failed org_id=%s run_id=%s error=%s",
                job.org_id,
                job.run_id,
                finalize_exc,
            )
        return False
    return True


async def _renew_claim_until_done(raw: str) -> None:
    while True:
        await asyncio.sleep(workflow_queue_lease_seconds() / 3)
        if not await renew_workflow_run_claim(raw):
            logger.error("workflow_worker_claim_lost")
            return


async def _worker_loop(poll_seconds: int, settings: Settings) -> None:
    # Existing durable queue owns normal executions; the separate SQL sweep
    # only claims abandoned graph runs with an in-flight step + checkpoint.
    next_orphan_check = 0.0
    while True:
        try:
            if (bool(getattr(settings, "workflow_orphan_recovery_enabled", False))
                    and time.monotonic() >= next_orphan_check):
                next_orphan_check = time.monotonic() + max(
                    30, int(getattr(settings, "workflow_orphan_recovery_interval_seconds", 60)))
                try:
                    from app.services.workflow_orphan_reconciler import recover_one_stale_graph_run
                    await asyncio.to_thread(recover_one_stale_graph_run, settings)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("workflow_orphan_sweep_failed reason=%s", type(exc).__name__)
            raw = await dequeue_workflow_run(timeout_seconds=poll_seconds)
            if raw:
                heartbeat = asyncio.create_task(_renew_claim_until_done(raw))
                try:
                    with workflow_run_claim(raw):
                        ok = await asyncio.to_thread(process_workflow_run_job, settings, raw)
                finally:
                    heartbeat.cancel()
                    try:
                        await heartbeat
                    except asyncio.CancelledError:
                        pass
                if ok:
                    await acknowledge_workflow_run(raw)
                else:
                    await requeue_workflow_run(raw)
                continue
        except Exception as exc:  # noqa: BLE001
            logger.warning("workflow_worker_tick error=%s", str(exc))
        await asyncio.sleep(max(1, poll_seconds))


def start_workflow_run_worker() -> asyncio.Task | None:
    try:
        settings = get_settings()
        if not bool(getattr(settings, "workflow_queue_enabled", True)):
            logger.info("workflow run worker disabled")
            return None
        if bool(getattr(settings, "workflow_worker_process_isolation_enabled", False)):
            logger.info("in-process workflow worker disabled: isolated child owns queue")
            return None
        poll = int(getattr(settings, "workflow_queue_poll_seconds", 5) or 5)
    except Exception as exc:  # noqa: BLE001
        logger.warning("workflow run worker not started: %s", str(exc))
        return None
    logger.info("workflow run worker started poll=%ss", poll)
    return asyncio.create_task(_worker_loop(poll, settings))


async def stop_workflow_run_worker(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.warning("workflow run worker stop error: %s", str(exc))
