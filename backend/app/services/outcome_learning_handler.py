"""Finished runs reach the learners through the domain-event outbox.

The ``workflow_runs`` trigger writes ``execution.outcome_finalized`` for every
terminal transition (migration 20261012024141). This handler, run by the relay,
takes one such event and, for that run only:

1. Work object and goal: when the run names a work object (``parameters.work_object_id``)
   in the same org and that object has no event for this run yet, the outcome is
   recorded on it through ``record_execution_work_object``. Goal completion is
   derived from linked work-object status (``goal_link_progress``), so it moves
   with it; the handler only reads it back. No link means nothing is created.
2. Prediction ledger: open (``pending``) predictions whose subject is this run or
   its workflow, made before the run finished and inside their horizon, are
   labelled through ``record_prediction_outcome`` when the prediction names a
   success or failure and the run completed or failed. Predictions about other
   subjects (a customer's churn) are not labelled from a run finishing: that is
   not evidence about them, and the labelling job resolves them from their own
   source of record. Needs ML_PREDICTION_OUTCOMES_ENABLED (migration 20261012060000).
3. Recommendation learning: verified Play results already attributed to the run
   are fed to ``RecommendationQualityEngine.learn_from_run_outcome``. Most are
   checked at their source hours or days after the run finished, when its event
   is long gone: the measurement tick hands those over (``learn_late_play_results``).

Idempotent per event: each write is keyed so a replay finds it and records
nothing. Missing rows or links are skips; database errors propagate so the relay
retries with backoff. Off unless OUTCOME_LEARNING_HANDLER_ENABLED is true.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.domain_events import (
    EVENT_EXECUTION_OUTCOME_FINALIZED,
    handlers_for,
    register_domain_event_handler,
)

logger = get_logger(__name__)

HANDLER_NAME = "outcome_learning.record_run_outcome"

PREDICTION_SUBJECT_RUN = "workflow_run"
PREDICTION_SUBJECT_WORKFLOW = "workflow"
_SUCCESS_LABELS = frozenset({"success", "succeeded", "completed", "complete", "pass", "passed"})
_FAILURE_LABELS = frozenset({"failure", "failed", "fail", "error"})
_OBSERVED_BY_STATUS = {"completed": "success", "failed": "failure"}
_LEDGER_LABEL_EVENTS = ("prediction_validated", "prediction_missed")
_MAX_PREDICTIONS_PER_SUBJECT = 50
_ID_NAMESPACE = uuid.UUID("b0b8f0a4-0f55-4a43-9a8e-5d3e2f6c7a91")


def handler_enabled(settings: Any) -> bool:
    return getattr(settings, "outcome_learning_handler_enabled", False) is True


def learning_delivery_status(client: Any, settings: Any, *, org_id: str) -> dict[str, Any]:
    """Expose effective runtime gates and this tenant's undelivered outcomes.

    Delivery is not model improvement: a handler may legitimately skip a run
    without verified business results. Do not label queued rows as learned.
    Payloads and raw error messages are intentionally excluded.
    """
    from app.services.domain_events import EVENT_EXECUTION_OUTCOME_FINALIZED

    if not org_id:
        raise ValueError("Organization context required")
    relay_enabled = getattr(settings, "domain_event_relay_enabled", False) is True
    enabled = handler_enabled(settings)
    registered = any(r.name == HANDLER_NAME for r in handlers_for(EVENT_EXECUTION_OUTCOME_FINALIZED))
    response = (
        client.table("domain_event_outbox")
        .select("event_id,aggregate_id,status,attempts,created_at", count="exact")
        .eq("org_id", org_id)
        .eq("event_type", EVENT_EXECUTION_OUTCOME_FINALIZED)
        .in_("status", ["pending", "processing", "retrying", "dead"])
        .order("created_at")
        .limit(20)
        .execute()
    )
    rows = response.data or []
    blockers = []
    if not relay_enabled:
        blockers.append("relay_disabled")
    if not enabled:
        blockers.append("outcome_handler_disabled")
    elif not registered:
        blockers.append("outcome_handler_not_registered")
    return {
        "status": "blocked" if blockers else "queued" if rows else "idle",
        "relay_enabled": relay_enabled,
        "handler_enabled": enabled,
        "handler_registered": registered,
        "blockers": blockers,
        "undelivered_count": response.count,
        "events": rows,
        "delivery_is_not_verified_learning": True,
    }


def assignment_outcome_trace(client: Any, *, org_id: str, job_id: str) -> dict[str, Any]:
    """Read-only chain for one assignment: job, its outcome run, that run's outbox events.

    A bound assignment uses its persisted run identity; legacy assignments use
    ``parameters.job_id``. Terminal status emits ``execution.outcome_finalized``
    keyed by the run id.
    ``learning_delivered`` means this handler took the event, not that a model
    improved. Every read is scoped to ``org_id``; payloads are not returned.
    """
    org_id = str(org_id or "").strip()
    job_id = str(job_id or "").strip()
    if not org_id or not job_id:
        raise ValueError("Organization and job are required")
    jobs = (
        client.table("agent_jobs")
        .select("id,status,finished_at,bound_run_id,created_by,environment")
        .eq("org_id", org_id)
        .eq("id", job_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    if not jobs:
        return {"found": False, "job": None, "runs": [], "events": []}
    job = jobs[0]
    query = client.table("workflow_runs").select("id,status,completed_at").eq("org_id", org_id)
    if job.get("bound_run_id"):
        # A persisted binding wins over legacy parameter attribution. If its
        # identity is incomplete or mismatched, do not fall back to other runs.
        if job.get("created_by") and job.get("environment"):
            runs = (
                query.eq("id", str(job["bound_run_id"]))
                .eq("triggered_by", str(job["created_by"]))
                .eq("environment", job["environment"])
                .limit(1).execute().data or []
            )
        else:
            runs = []
    else:
        runs = (
            query.contains("parameters", {"source": "assignment", "job_id": job_id})
            .order("created_at").limit(5).execute().data or []
        )
    run_ids = [str(r["id"]) for r in runs if r.get("id")]
    events: list[dict[str, Any]] = []
    if run_ids:
        rows = (
            client.table("domain_event_outbox")
            .select("event_id,aggregate_id,status,attempts,delivered_handlers,created_at")
            .eq("org_id", org_id)
            .eq("event_type", EVENT_EXECUTION_OUTCOME_FINALIZED)
            .in_("aggregate_id", run_ids)
            .order("created_at")
            .limit(20)
            .execute()
            .data
            or []
        )
        for row in rows:
            handlers = list(row.get("delivered_handlers") or [])
            events.append({
                "event_id": row.get("event_id"),
                "run_id": row.get("aggregate_id"),
                "status": row.get("status"),
                "attempts": row.get("attempts"),
                "delivered_handlers": handlers,
                "learning_delivered": row.get("status") == "delivered" and HANDLER_NAME in handlers,
            })
    return {
        "found": True,
        "job": {key: job.get(key) for key in ("id", "status", "finished_at")},
        "runs": runs, "events": events,
    }


def _parse(ts: Any) -> datetime | None:
    if not ts:
        return None
    try:
        out = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return None
    return out if out.tzinfo else out.replace(tzinfo=UTC)


def _load_run(client: Any, org_id: str, run_id: str) -> dict[str, Any] | None:
    rows = (
        client.table("workflow_runs")
        .select("id, org_id, workflow_id, status, completed_at, error_message, parameters")
        .eq("org_id", org_id)
        .eq("id", run_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    return rows[0] if rows and isinstance(rows[0], dict) else None


def _record_work_object(
    client: Any, *, org_id: str, run: dict[str, Any], status: str, params: dict[str, Any]
) -> dict[str, Any]:
    work_object_id = str(params.get("work_object_id") or "").strip()
    if not work_object_id:
        return {"skipped": "no_work_object_link"}
    rows = (
        client.table("work_objects")
        .select("id, goal_id, department")
        .eq("org_id", org_id)
        .eq("id", work_object_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    if not rows:
        # Wrong org or deleted: never write across orgs, never create one here.
        return {"skipped": "work_object_not_found"}
    work_object = rows[0]
    out: dict[str, Any] = {
        "work_object_id": work_object_id,
        "department": work_object.get("department"),
        "goal_id": work_object.get("goal_id"),
    }
    already = (
        client.table("work_object_events")
        .select("id")
        .eq("org_id", org_id)
        .eq("work_object_id", work_object_id)
        .eq("run_id", str(run["id"]))
        .limit(1)
        .execute()
        .data
        or []
    )
    if already:
        out["recorded"] = False
        out["already_recorded"] = True
    else:
        from app.services.work_object_service import record_execution_work_object

        verified = params.get("verified_output") if isinstance(params.get("verified_output"), dict) else None
        record_execution_work_object(
            client,
            org_id=org_id,
            run_id=str(run["id"]),
            terminal_status=status,
            metadata=params,
            verified_output=verified,
            workflow_id=str(run.get("workflow_id") or "") or None,
            error_summary=run.get("error_message"),
        )
        out["recorded"] = True
    if work_object.get("goal_id"):
        from app.services.goal_records import goal_link_progress

        out["goal_progress"] = goal_link_progress(client, org_id, str(work_object["goal_id"]))
    return out


def _predicted_class(label: Any) -> str | None:
    text = str(label or "").strip().lower()
    if text in _SUCCESS_LABELS:
        return "success"
    if text in _FAILURE_LABELS:
        return "failure"
    return None


async def _label_predictions(
    client: Any,
    settings: Any,
    *,
    org_id: str,
    run: dict[str, Any],
    status: str,
    completed_at: datetime | None,
    source_event_id: str,
) -> dict[str, Any]:
    from app.ml.prediction_outcomes import outcomes_enabled

    if not outcomes_enabled(settings):
        return {"skipped": "prediction_outcomes_disabled"}
    observed = _OBSERVED_BY_STATUS.get(status)
    counts = {"labelled": 0, "already_labelled": 0, "no_evidence": 0, "out_of_window": 0}
    subjects = [(PREDICTION_SUBJECT_RUN, str(run["id"]))]
    if run.get("workflow_id"):
        subjects.append((PREDICTION_SUBJECT_WORKFLOW, str(run["workflow_id"])))
    from app.services.outcome_learning_service import OutcomeLearningService

    service = OutcomeLearningService(settings)
    for subject_type, subject_id in subjects:
        pending = (
            client.table("model_predictions")
            .select("id, model_id, predicted_label, predicted_score, horizon_days, created_at")
            .eq("org_id", org_id)
            .eq("label_status", "pending")
            .eq("subject_type", subject_type)
            .eq("subject_id", subject_id)
            .order("created_at")
            .limit(_MAX_PREDICTIONS_PER_SUBJECT)
            .execute()
            .data
            or []
        )
        for pred in pending:
            predicted = _predicted_class(pred.get("predicted_label"))
            if observed is None or predicted is None:
                counts["no_evidence"] += 1
                continue
            made = _parse(pred.get("created_at"))
            horizon = int(pred.get("horizon_days") or 0)
            if completed_at is None or made is None or not (
                made <= completed_at <= made + timedelta(days=horizon)
            ):
                counts["out_of_window"] += 1
                continue
            pid = str(pred["id"])
            labelled = (
                client.table("intelligence_outcome_events")
                .select("id")
                .eq("org_id", org_id)
                .eq("prediction_id", pid)
                .in_("outcome_event", list(_LEDGER_LABEL_EVENTS))
                .limit(1)
                .execute()
                .data
                or []
            )
            if labelled:
                counts["already_labelled"] += 1
                continue
            happened = predicted == observed
            score = pred.get("predicted_score")
            await service.record_prediction_outcome(
                org_id,
                pid,
                str(pred.get("model_id") or ""),
                float(score) if score is not None else 1.0,
                1.0 if happened else 0.0,
                "prediction_validated" if happened else "prediction_missed",
                metadata={
                    "workflow_run_id": str(run["id"]),
                    "observed": observed,
                    "source_event_id": source_event_id,
                },
                outcome_id=str(uuid.uuid5(_ID_NAMESPACE, f"prediction:{pid}")),
                client=client,
                strict=True,
            )
            counts["labelled"] += 1
    return counts


def _why_not_learned(run: dict[str, Any], params: dict[str, Any]) -> str | None:
    """Why this run's results aren't learned from, or None. Its own event and the later tick both ask here."""
    from app.services.execution_outcome import TERMINAL_STATUSES, _completion_proven, _requires_outcome_proof

    if run.get("status") not in TERMINAL_STATUSES:
        return "not_finished"
    if run.get("status") == "completed" and _requires_outcome_proof(params) and not _completion_proven(params):
        return "unverified_completion"
    return None


async def _record_run_outcome(
    client: Any, settings: Settings, event: dict[str, Any]
) -> dict[str, Any]:
    org_id = str(event.get("org_id") or "")
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    from app.services.execution_outcome import TERMINAL_STATUSES

    run_id = str(event.get("aggregate_id") or "")
    status = str(payload.get("status") or "")
    if (not org_id or not run_id or status not in TERMINAL_STATUSES
            or event.get("event_type") != EVENT_EXECUTION_OUTCOME_FINALIZED
            or event.get("aggregate_type") != "workflow_run"
            or str(payload.get("run_id") or "") != run_id):
        return {"skipped": "malformed_event"}
    run = _load_run(client, org_id, run_id)
    if run is None:
        return {"skipped": "run_not_found"}
    if str(run.get("id")) != run_id or str(run.get("org_id")) != org_id:
        return {"skipped": "run_not_found"}
    if run.get("status") != status:
        return {"skipped": "superseded_event"}
    if payload.get("workflow_id") and str(payload["workflow_id"]) != str(run.get("workflow_id")):
        return {"skipped": "malformed_event"}
    params = run.get("parameters") if isinstance(run.get("parameters"), dict) else {}
    if refused := _why_not_learned(run, params):
        return {"skipped": refused}
    completed_at = _parse(run.get("completed_at"))
    result: dict[str, Any] = {"run_id": run_id, "status": status}

    result["work_object"] = _record_work_object(client, org_id=org_id, run=run, status=status, params=params)
    result["predictions"] = await _label_predictions(
        client,
        settings,
        org_id=org_id,
        run=run,
        status=status,
        completed_at=completed_at,
        source_event_id=str(event.get("event_id") or ""),
    )
    play = params.get("play") if isinstance(params.get("play"), dict) else {}
    from app.services.recommendation_quality_engine import RecommendationQualityEngine

    result["recommendation_learning"] = await RecommendationQualityEngine(settings).learn_from_run_outcome(
        client,
        org_id=org_id,
        run_id=run_id,
        play_key=str(play.get("key") or "").strip() or None,
        department=result["work_object"].get("department"),
    )
    logger.info(
        "outcome_learning_recorded event_id=%s org_id=%s run_id=%s status=%s work_object=%s predictions=%s recommendation_learning=%s",
        event.get("event_id"),
        org_id,
        run_id,
        status,
        result["work_object"].get("recorded", result["work_object"].get("skipped")),
        result["predictions"],
        result["recommendation_learning"],
    )
    return result


LATE_RESULT_DAYS = 7  # A result that couldn't be handed over is tried again at each tick that reaches the workspace, for a week.
_LATE_PAGE = 100


async def learn_late_play_results(client: Any, settings: Settings, *, org_id: str, now: datetime | None = None) -> dict[str, int]:
    """Results checked at their source after their run's own event was handled. Each is learned once, whoever comes first.

    Its database calls block, so it runs in a thread of its own, as the event's handler does.
    """
    totals = {"recorded": 0, "already_recorded": 0, "errors": 0}
    if not org_id or not handler_enabled(settings):
        return totals
    from app.plays.outcomes import PLAY_BUSINESS_RESULT_EVENT
    from app.services.recommendation_quality_engine import RecommendationQualityEngine, play_result_learning_id

    engine, since, after = RecommendationQualityEngine(settings), ((now or datetime.now(UTC)) - timedelta(days=LATE_RESULT_DAYS)).isoformat(), None
    seen: set[str] = set()
    while True:
        query = (
            client.table("intelligence_outcome_events").select("id, workflow_run_id").eq("org_id", org_id)
            .eq("outcome_event", PLAY_BUSINESS_RESULT_EVENT).eq("metadata->>source_of_record_verified", "true").gte("created_at", since)
        )
        if after:
            query = query.gt("id", after)
        rows = list(query.order("id", desc=False).limit(_LATE_PAGE).execute().data or [])
        learning = {play_result_learning_id(r["id"]): r for r in rows}
        known = (client.table("intelligence_outcome_events").select("id").eq("org_id", org_id).in_("id", list(learning)).execute().data or []) if rows else []
        for row in known:
            learning.pop(str(row["id"]), None)
        for run_id in dict.fromkeys(str(r.get("workflow_run_id") or "") for r in learning.values()):
            if not run_id or run_id in seen:
                continue
            seen.add(run_id)
            try:
                run = _load_run(client, org_id, run_id)
                params = run.get("parameters") if run and isinstance(run.get("parameters"), dict) else None
                if params is None or _why_not_learned(run, params):
                    continue
                play = params.get("play") if isinstance(params.get("play"), dict) else {}
                told = await engine.learn_from_run_outcome(
                    client, org_id=org_id, run_id=run_id, play_key=str(play.get("key") or "").strip() or None,
                    department=_work_object_department(client, org_id, params),
                )
                totals["recorded"] += told["recorded"]
                totals["already_recorded"] += told["already_recorded"]
            except Exception as exc:  # noqa: BLE001 - the others don't wait for this one
                totals["errors"] += 1
                logger.warning("late_play_result_not_learned org_id=%s run_id=%s error=%s", org_id, run_id, type(exc).__name__)
        if len(rows) < _LATE_PAGE:
            return totals
        after = str(rows[-1]["id"])


def _work_object_department(client: Any, org_id: str, params: dict[str, Any]) -> str | None:
    work_object_id = str(params.get("work_object_id") or "").strip()
    if not work_object_id:
        return None
    rows = client.table("work_objects").select("department").eq("org_id", org_id).eq("id", work_object_id).limit(1).execute().data or []
    return rows[0].get("department") if rows else None


def handle_execution_outcome_finalized(
    client: Any, event: dict[str, Any], settings: Settings | None = None
) -> dict[str, Any]:
    settings = settings or get_settings()
    if not handler_enabled(settings):
        return {"skipped": "disabled"}
    # The relay runs handlers in a worker thread with no running event loop.
    return asyncio.run(_record_run_outcome(client, settings, event))


def register_outcome_learning_handlers(settings: Settings | None = None) -> bool:
    """Register only when the flag is on, so events are not marked delivered while it is off."""
    settings = settings or get_settings()
    if not handler_enabled(settings):
        return False
    if any(r.name == HANDLER_NAME for r in handlers_for(EVENT_EXECUTION_OUTCOME_FINALIZED)):
        return True
    register_domain_event_handler(
        EVENT_EXECUTION_OUTCOME_FINALIZED,
        HANDLER_NAME,
        lambda client, event: handle_execution_outcome_finalized(client, event),
    )
    return True
