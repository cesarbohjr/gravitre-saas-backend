"""Background consumer for durable workflow run queue (STA-94)."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.execution_outcome import is_terminal_run_status
from app.workers.workflow_queue import (
    acknowledge_workflow_run,
    dequeue_workflow_run,
    parse_workflow_run_job,
    renew_workflow_run_claim,
    requeue_workflow_run,
    workflow_queue_lease_seconds,
    workflow_run_claim,
)
from app.workflows.execute import execute_workflow_steps
from app.workflows.repository import get_run_with_steps, get_supabase_client

logger = get_logger(__name__)


def process_workflow_run_job(settings: Settings, job_raw: str, *, finalize_crash: bool = True) -> bool:
    """Execute one queued workflow run. Returns True when a job was processed.

    ``finalize_crash=False`` is only for stale-run recovery continuing a run inline after it settled the
    run's interrupted write: a crash then leaves the run as it is (no ``failed`` outcome) and returns
    False, so the sweep flags it for review instead (Nexus 7682749880, condition g)."""
    from app.workflows.recovery_continuation import (
        RECOVERY_CONTINUATION,
        recovery_job_key,
    )

    job = parse_workflow_run_job(job_raw)
    # A ``stale_recovery:<run_id>`` job continues a recovered run: the engine holds it rather than restart.
    marker = RECOVERY_CONTINUATION.set(bool(job and job.idempotency_key == recovery_job_key(job.run_id)))
    try:
        return _process_workflow_run_job(settings, job_raw, finalize_crash=finalize_crash)
    finally:
        RECOVERY_CONTINUATION.reset(marker)


def _process_workflow_run_job(settings: Settings, job_raw: str, *, finalize_crash: bool) -> bool:
    job = parse_workflow_run_job(job_raw)
    if job is None:
        logger.warning("workflow_worker_invalid_job payload=%s", job_raw[:200])
        return True

    client = get_supabase_client(settings)
    # The job carries no environment: find the run wherever it is stored, then execute it in that environment.
    run = get_run_with_steps(client, job.org_id, job.run_id, environment_name=None)
    if not run:
        logger.warning(
            "workflow_worker_run_missing org_id=%s run_id=%s",
            job.org_id,
            job.run_id,
        )
        return True

    # Redelivered terminal runs (every terminal outcome, and rejected) must never repeat provider effects.
    run_status = str(run.get("status") or "").strip().lower()
    if is_terminal_run_status(run_status) or run_status == "rejected":
        return True

    # Preserve development's terminal-state handling and continuation semantics.
    # A redelivered in-flight graph checkpoint must not replay an uncertain
    # provider write; only the separately fenced SQL recovery path may resume it.
    if run_status in {"paused", "pending_approval", "awaiting_approval", "flagged_for_review"}:
        return True
    definition = run.get("definition_snapshot") or {}
    parameters = run.get("parameters") or {}
    checkpoint = parameters.get("_graph_execution") if isinstance(parameters, dict) else None
    if (run_status == "running" and isinstance(checkpoint, dict)
            and checkpoint.get("pause_reason") == "executor_in_flight"):
        from app.workflows.recovery_continuation import RECOVERY_CONTINUATION, hold_continuation

        graph = definition.get("graph") if isinstance(definition, dict) else None
        if not RECOVERY_CONTINUATION.get():
            logger.warning("workflow_worker_uncertain_write_redelivery_blocked org_id=%s run_id=%s",
                           job.org_id, job.run_id)
            return True
        if checkpoint.get("recovery_owner") != "run_receipt" or not isinstance(graph, dict) or not graph.get("nodes"):
            hold_continuation(client, job.org_id, job.run_id)
            return False
        # The graph runtime re-reads the journal, binds it to the approved
        # definition and requires the durable settled step before any continuation.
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
        if not finalize_crash:
            return False
        # Crash path: ensure terminal fanout so the run cannot stay 'running'.
        try:
            from app.services.execution_outcome import (
                VerifiedOutputRef,
                finalize_execution_outcome,
            )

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
    wait = workflow_queue_lease_seconds() / 3
    while True:
        await asyncio.sleep(wait)
        try:
            kept = await renew_workflow_run_claim(raw)
        except Exception as exc:  # noqa: BLE001 - one slow answer mustn't end the claim: ask again well before it runs out
            logger.warning("workflow_worker_claim_not_renewed error=%s", type(exc).__name__)
            wait = workflow_queue_lease_seconds() / 15
            continue
        if not kept:
            logger.error("workflow_worker_claim_lost")
            return
        wait = workflow_queue_lease_seconds() / 3


async def _worker_loop(poll_seconds: int, settings: Settings) -> None:
    # Recovery is opt-in. The normal durable queue and its existing
    # continuation/acknowledgement behavior remain unchanged.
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
            asked = time.monotonic()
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
                    except Exception as exc:  # noqa: BLE001 - the run's own result still counts
                        logger.warning("workflow_worker_claim_renewal_ended error=%s", type(exc).__name__)
                if ok:
                    await acknowledge_workflow_run(raw)
                else:
                    await requeue_workflow_run(raw)
                continue
            if time.monotonic() - asked >= poll_seconds * 0.9:
                continue  # It listened all that time. Sleeping now would only leave the next run waiting.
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
