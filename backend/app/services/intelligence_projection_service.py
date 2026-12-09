"""G1 — IntelligenceProjectionService: canonical intelligence state composition."""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from app.config import Settings, get_settings
from app.core.io_pool import run_io
from app.core.logging import get_logger
from app.schemas.intelligence_projection import (
    IntelligenceGraph,
    IntelligenceMetrics,
    IntelligencePageContext,
    IntelligenceProvenance,
    IntelligenceQualityFlag,
    IntelligenceSnapshot,
    LearningInsight,
)
from app.services.business_signals_engine import get_business_signals_engine
from app.services.core_durable_outcome import read_core_durable_outcome
from app.services.core_partial_play_outcome import _exact_environment_id
from app.services.intelligence_agent_roster import load_canonical_agents
from app.services.intelligence_graph_builder import build_intelligence_graph, filter_graph_for_lens
from app.services.intelligence_outcome_path import OUTCOME_RESULT_EVENTS, build_outcome_paths
from app.services.intelligence_prediction_dedup import normalize_signals_to_predictions
from app.services.intelligence_semantics import model_business_label
from app.services.knowledge_graph_service import get_knowledge_graph_service
from app.services.memory_promotion_service import MemoryPromotionStatus, get_memory_promotion_service
from app.services.swarm_coordinator_service import SWARM_AGGREGATING, SWARM_RUNNING, list_swarm_runs
from app.services.training_signal_service import get_training_signal_service
from app.workflows.constants import RUN_STATUS_PENDING_APPROVAL, RUN_TYPE_EXECUTE
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)

_CACHE_TTL_SECONDS = 45
_ACTION_EVENTS = frozenset({"workflow_executed", "connector_action_executed"})
_MAX_OUTCOME_RUNS = 40
_MAX_OUTCOME_EVENTS = 500
_SCOPED_ACTIVITY_EVENTS = _ACTION_EVENTS | frozenset({
    "recommendation_created", "prediction_generated", "recommendation_approved", "approval_granted",
})


def _canonical_id(value: Any) -> str | None:
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError):
        return None


def _when(value: Any) -> datetime | None:
    try:
        result = datetime.fromisoformat(str(value))
        return result if result.utcoffset() is not None else None
    except ValueError:
        return None


def _recent_scoped_outcome_events(
    client: Any, org_id: str, environment: str, now: datetime, hours: int,
) -> tuple[str | None, list[dict[str, Any]]]:
    """Read only recent pinned-run activity and Core-attested measurements."""
    if _canonical_id(org_id) != org_id:
        return None, []
    try:
        environment_id = _exact_environment_id(client, org_id=org_id, name=environment)
        if not environment_id:
            return None, []
        cutoff = now - timedelta(hours=hours)
        selected = ("id,org_id,workflow_run_id,outcome_event,department,agent_id,"
                    "entity_type,entity_id,confidence_score,created_at,core_measurement_attested")
        # A measurement can be recorded long after its run's last update. Get
        # recent ledger references first; do not sample the 40 latest runs.
        events = (client.table("intelligence_outcome_events").select(selected).eq("org_id", org_id)
                  .in_("outcome_event", sorted(_SCOPED_ACTIVITY_EVENTS | {"play_business_result"}))
                  .gte("created_at", cutoff.isoformat()).lte("created_at", now.isoformat())
                  .order("created_at", desc=True).order("id")
                  .limit(_MAX_OUTCOME_EVENTS + 1).execute().data or [])
        # One sentinel row distinguishes a complete window from a truncated sample.
        if len(events) > _MAX_OUTCOME_EVENTS:
            return None, []
        candidates = set()
        for event in events:
            if not isinstance(event, dict) or event.get("org_id") != org_id:
                continue
            run_id = event.get("workflow_run_id")
            timestamp = _when(event.get("created_at"))
            if run_id and _canonical_id(run_id) == run_id and timestamp and cutoff <= timestamp <= now:
                candidates.add(run_id)
        rows = (client.table("workflow_runs").select("id,org_id,environment,environment_id,run_type")
                .eq("org_id", org_id).eq("environment", environment).eq("environment_id", environment_id)
                .eq("run_type", "execute").in_("id", sorted(candidates)).order("id")
                .limit(_MAX_OUTCOME_RUNS + 1).execute().data or []) if candidates else []
        if len(rows) > _MAX_OUTCOME_RUNS:
            return None, []
        runs = {
            row["id"]: row for row in rows if isinstance(row, dict)
            and isinstance(row.get("id"), str) and row["id"] in candidates
            and row.get("org_id") == org_id and row.get("environment") == environment
            and row.get("environment_id") == environment_id and row.get("run_type") == "execute"
        }
        projected, readbacks, seen = [], {}, set()
        for event in events:
            if not isinstance(event, dict):
                continue
            event_id, run_id = event.get("id"), event.get("workflow_run_id")
            if (_canonical_id(event_id) != event_id or not event_id or not isinstance(run_id, str)
                    or run_id not in runs or event_id in seen or event.get("org_id") != org_id):
                continue
            timestamp = _when(event.get("created_at"))
            if timestamp is None or not cutoff <= timestamp <= now:
                continue
            event_name = event.get("outcome_event")
            if event_name == "play_business_result" and event.get("core_measurement_attested") is True:
                if run_id not in readbacks:
                    canonical = read_core_durable_outcome(
                        client, org_id=org_id, environment_name=environment, run_id=run_id, run=runs[run_id],
                    )
                    readbacks[run_id] = {
                        effect["outcomeId"]: effect for effect in (canonical or {}).get("effects", [])
                    }
                proof = readbacks[run_id].get(event_id)
                measured = _when(proof["verifiedAt"]) if proof else None
                if measured is None or not cutoff <= measured <= now:
                    continue
                event_name = ("business_metric_improved" if proof["result"] == "success"
                              else "business_metric_declined")
            elif not isinstance(event_name, str) or event_name not in _SCOPED_ACTIVITY_EVENTS:
                # An activity or self-asserted positive ledger event cannot serve as measured evidence.
                continue
            seen.add(event_id)
            projected.append({**event, "outcome_event": event_name})
        # Re-resolve the name: a pinned lookup cannot detect a second active match.
        if _exact_environment_id(client, org_id=org_id, name=environment) != environment_id:
            return None, []
        return environment_id, projected
    except Exception:
        logger.warning("scoped_intelligence_outcomes_unavailable")
        return None, []


def _scoped_workflow_counts(
    client: Any, org_id: str, environment: str, environment_id: str,
) -> tuple[bool, int | None, int | None]:
    """Never substitute an organization-wide workload for a selected environment."""
    def count(status: str, *, pending: bool = False) -> int | None:
        query = (client.table("workflow_runs").select("id", count="exact", head=True)
                 .eq("org_id", org_id).eq("environment", environment).eq("environment_id", environment_id)
                 .eq("run_type", RUN_TYPE_EXECUTE).eq("status", status))
        if pending:
            query = query.eq("approval_status", RUN_STATUS_PENDING_APPROVAL)
        value = query.execute().count
        return value if type(value) is int and value >= 0 else None

    waiting = running = None
    try:
        waiting = count(RUN_STATUS_PENDING_APPROVAL, pending=True)
        running = count("running")
    except Exception:
        logger.warning("scoped_intelligence_workflows_unavailable")
    try:
        if _exact_environment_id(client, org_id=org_id, name=environment) == environment_id:
            return True, waiting, running
    except Exception:
        logger.warning("scoped_intelligence_registry_unavailable")
    return False, None, None


def learning_rows_from_promotion_payload(promo: dict[str, Any] | None) -> list[dict[str, Any]]:
    """list_candidates returns `items`; older mocks used `candidates`."""
    if not isinstance(promo, dict):
        return []
    rows = promo.get("items")
    if not isinstance(rows, list):
        rows = promo.get("candidates")
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


class _CacheEntry:
    def __init__(self, snapshot: IntelligenceSnapshot, graph: IntelligenceGraph, expires_at: float,
                 evidence_stamp: str) -> None:
        self.snapshot = snapshot
        self.graph = graph
        self.expires_at = expires_at
        self.evidence_stamp = evidence_stamp


class IntelligenceProjectionService:
    """Compose canonical intelligence from authoritative sources — no duplicate DB."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._cache: dict[str, _CacheEntry] = {}

    def invalidate(self, org_id: str) -> None:
        prefix = f"{org_id}:"
        for key in list(self._cache):
            if key.startswith(prefix):
                del self._cache[key]

    async def build_snapshot(
        self,
        org_id: str,
        *,
        environment_name: str = "production",
        window_hours: int = 24,
        use_cache: bool = True,
    ) -> IntelligenceSnapshot:
        window_hours = min(max(window_hours, 1), 168)
        client = get_supabase_client(self.settings)
        now = datetime.now(timezone.utc)
        environment_id, recent_events = await run_io(
            lambda: _recent_scoped_outcome_events(client, org_id, environment_name, now, window_hours)
        )
        scoped_waiting = scoped_running = None
        if environment_id:
            confirmed, scoped_waiting, scoped_running = await run_io(
                lambda: _scoped_workflow_counts(client, org_id, environment_name, environment_id)
            )
            if not confirmed:
                environment_id, recent_events = None, []
        cache_key = f"{org_id}:{environment_name}:{window_hours}"
        evidence_stamp = hashlib.sha256(json.dumps(
            [environment_id, recent_events, scoped_waiting, scoped_running], sort_keys=True, default=str, separators=(",", ":"),
        ).encode()).hexdigest()
        if use_cache and environment_id:
            entry = self._cache.get(cache_key)
            if entry and entry.expires_at > time.time() and entry.evidence_stamp == evidence_stamp:
                return entry.snapshot
        now_iso = now.isoformat()
        quality_flags: list[IntelligenceQualityFlag] = []

        agents, _running_ids = load_canonical_agents(
            client, org_id, environment_name=environment_name
        )

        # Departments + core visual state (reuse outcome events aggregation).
        _CORE_INFLOW = frozenset({"recommendation_created", "prediction_generated"})
        by_department: dict[str, dict[str, Any]] = {}
        for row in recent_events:
            dept_id = str(row.get("department") or "").strip().lower()
            if not dept_id:
                continue
            bucket = by_department.setdefault(
                dept_id,
                {"total": 0, "inflow": 0, "resolved": 0, "confidence_sum": 0.0, "confidence_count": 0},
            )
            bucket["total"] += 1
            event_name = row.get("outcome_event")
            if event_name in _CORE_INFLOW:
                bucket["inflow"] += 1
            if event_name in OUTCOME_RESULT_EVENTS:
                bucket["resolved"] += 1
            confidence = row.get("confidence_score")
            if confidence is not None:
                try:
                    bucket["confidence_sum"] += float(confidence)
                    bucket["confidence_count"] += 1
                except (TypeError, ValueError):
                    pass

        departments: list[dict[str, Any]] = []
        for dept_id, bucket in sorted(by_department.items()):
            confidence_avg = (
                round(bucket["confidence_sum"] / bucket["confidence_count"], 3)
                if bucket["confidence_count"]
                else None
            )
            if bucket["inflow"] > 0:
                visual_state = "flow-inward"
            elif bucket["resolved"] > 0:
                visual_state = "resolved"
            elif confidence_avg is not None and confidence_avg < 0.5:
                visual_state = "low-confidence"
            else:
                visual_state = "idle"
            departments.append(
                {
                    "id": dept_id,
                    "eventsInWindow": bucket["total"],
                    "recentInflow": bucket["inflow"],
                    "recentResolved": bucket["resolved"],
                    "confidence": confidence_avg,
                    "state": visual_state,
                }
            )

        pending_workflow_approvals = 0
        running_workflows = 0
        actions_completed = 0
        try:
            pending_resp = (
                client.table("workflow_runs")
                .select("id", count="exact")
                .eq("org_id", org_id)
                .eq("run_type", RUN_TYPE_EXECUTE)
                .eq("status", RUN_STATUS_PENDING_APPROVAL)
                .eq("approval_status", RUN_STATUS_PENDING_APPROVAL)
                .execute()
            )
            pending_workflow_approvals = int(pending_resp.count or 0)
        except Exception as exc:  # noqa: BLE001
            logger.debug("projection_workflow_approvals_skipped org_id=%s error=%s", org_id, exc)

        try:
            running_resp = (
                client.table("workflow_runs")
                .select("id", count="exact")
                .eq("org_id", org_id)
                .eq("environment", environment_name)
                .eq("status", "running")
                .execute()
            )
            running_workflows = int(running_resp.count or 0)
        except Exception as exc:  # noqa: BLE001
            logger.debug("projection_running_workflows_skipped org_id=%s error=%s", org_id, exc)

        # Execution evidence the outcome ledger records (OUTCOME_EVENTS): a workflow
        # run or a connector write that finished. Business results are counted
        # separately as measured outcomes.
        actions_completed = sum(
            1 for row in recent_events if str(row.get("outcome_event") or "") in _ACTION_EVENTS
        )

        pending_memory_approvals = 0
        try:
            memory_result = get_memory_promotion_service(self.settings).list_candidates(
                org_id, status=MemoryPromotionStatus.PENDING_APPROVAL.value, limit=1
            )
            pending_memory_approvals = int(memory_result.get("total") or 0)
        except Exception as exc:  # noqa: BLE001
            logger.debug("projection_memory_candidates_skipped org_id=%s error=%s", org_id, exc)

        currently_running_agents = sum(1 for a in agents if a.isCurrentlyRunning)
        configured_active_agents = sum(1 for a in agents if a.isConfiguredActive)
        swarm_runs_active = 0
        try:
            swarm_runs = list_swarm_runs(client, org_id, limit=50)
            swarm_runs_active = sum(
                1 for run in swarm_runs if run.get("status") in {SWARM_RUNNING, SWARM_AGGREGATING}
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("projection_swarm_runs_skipped org_id=%s error=%s", org_id, exc)

        pending_approvals_total = pending_workflow_approvals + pending_memory_approvals
        if currently_running_agents > 0 or swarm_runs_active > 0:
            core_state = "trace"
        elif pending_approvals_total > 0:
            core_state = "pending-approval"
        elif any(d.get("state") == "flow-inward" for d in departments):
            core_state = "flow-inward"
        elif recent_events:
            core_state = "resolved" if any(d.get("state") == "resolved" for d in departments) else "idle"
        else:
            core_state = "idle"

        if configured_active_agents > 0 and swarm_runs_active == 0 and currently_running_agents == 0:
            # Not a contradiction — configured active ≠ currently running; no flag needed.
            pass

        # Knowledge graph summary + I1 field sample (same org scope)
        entity_count = 0
        relationship_count = 0
        knowledge_entity_types: list[str] = []
        field_sample: list[dict[str, Any]] = []
        try:
            kg_service = get_knowledge_graph_service()
            kg = await kg_service.get_admin_summary(org_id, settings=self.settings)
            entity_count = int(kg.get("entity_count") or 0)
            relationship_count = int(kg.get("relationship_count") or 0)
            knowledge_entity_types = [
                str(et).strip()
                for et in (kg.get("entity_types") or [])
                if str(et).strip()
            ][:12]
            if entity_count > 0:
                try:
                    field_sample = await kg_service.get_field_sample(
                        org_id, limit=80, settings=self.settings
                    )
                except Exception as field_exc:  # noqa: BLE001
                    logger.warning(
                        "projection_kg_field_sample_failed org_id=%s error=%s",
                        org_id,
                        field_exc,
                    )
                    field_sample = []
        except Exception as exc:  # noqa: BLE001
            logger.debug("projection_knowledge_graph_skipped org_id=%s error=%s", org_id, exc)
            quality_flags.append("MISSING_RELATIONSHIP")

        # Business signals → deduped predictions
        signals_payload: dict[str, Any] = {}
        try:
            signals_payload = await get_business_signals_engine(self.settings).collect_signals(
                org_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("projection_business_signals_skipped org_id=%s error=%s", org_id, exc)

        raw_signals = list(signals_payload.get("signals") or [])
        predictions = normalize_signals_to_predictions(raw_signals, fetched_at=now_iso)
        unscoped = [p for p in predictions if "UNSCOPED_PREDICTION" in p.qualityFlags]
        if unscoped:
            quality_flags.append("UNSCOPED_PREDICTION")

        # Models (business labels)
        models: list[dict[str, Any]] = []
        models_improved = 0
        try:
            readiness = await get_training_signal_service(self.settings).get_training_readiness(org_id)
            by_model = readiness.get("by_model") or {}
            for slug, row in by_model.items():
                if not isinstance(row, dict):
                    continue
                status = str(row.get("status") or "unknown")
                models.append(
                    {
                        "id": slug,
                        "businessLabel": model_business_label(slug),
                        "status": status,
                        "technicalLabel": slug,
                    }
                )
                if status in {"ready", "recently_trained"}:
                    models_improved += 0  # readiness ≠ improvement; count only explicit outcomes below
        except Exception as exc:  # noqa: BLE001
            logger.debug("projection_training_readiness_skipped org_id=%s error=%s", org_id, exc)

        # Business learnings — memory promotion / optimization only when present
        learnings: list[LearningInsight] = []
        try:
            promo = get_memory_promotion_service(self.settings).list_candidates(
                org_id, status=MemoryPromotionStatus.AUTO_PROMOTED.value, limit=5
            )
            for row in learning_rows_from_promotion_payload(promo):
                content = str(row.get("content") or "").strip()
                if not content:
                    continue
                learnings.append(
                    LearningInsight(
                        id=str(row.get("id") or content[:32]),
                        businessStatement=content[:500],
                        learnedFrom=[str(row.get("source_table") or "memory_promotion")],
                        evidence=[str(row.get("memory_category") or "")] if row.get("memory_category") else [],
                        confidence=str(row.get("status") or ""),
                        learnedAt=row.get("updated_at"),
                        source=IntelligenceProvenance(
                            system="memory_promotion",
                            recordId=str(row.get("id") or ""),
                            fetchedAt=now_iso,
                        ),
                    )
                )
        except Exception as exc:  # noqa: BLE001
            logger.debug("projection_learnings_skipped org_id=%s error=%s", org_id, exc)

        if not learnings:
            quality_flags.append("NO_BUSINESS_LEARNING_YET")
        measured_outcomes = sum(row["outcome_event"] in OUTCOME_RESULT_EVENTS for row in recent_events)
        if not measured_outcomes:
            quality_flags.append("NO_OUTCOME_ATTRIBUTION")

        recommendations = sum(
            1 for row in recent_events if str(row.get("outcome_event") or "") == "recommendation_created"
        )

        metrics = IntelligenceMetrics(
            knowledge={
                "knownEntities": entity_count,
                "knownRelationships": relationship_count,
                "knowledgeSources": len({s.get("source") for s in raw_signals if s.get("source")}),
            },
            learning={
                "recentLearnings": len(learnings),
                "relationshipsLearned": relationship_count,
                "modelsImproved": models_improved,
                "modelsTracked": len(models),
            },
            predictions={
                "activePredictions": len(predictions),
                "highPriorityPredictions": sum(
                    1 for p in predictions if (p.confidence or 0) >= 0.65
                ),
                "predictionsNeedingEvidence": sum(
                    1 for p in predictions if "UNSCOPED_PREDICTION" in p.qualityFlags or not p.evidence
                ),
            },
            execution={
                "configuredActiveAgents": configured_active_agents,
                "currentlyRunningAgents": currently_running_agents,
                "runningWorkflows": running_workflows,
                "concurrentSwarmRuns": swarm_runs_active,
                "actionsCompleted": actions_completed,
                "recommendationsCreated": recommendations,
                "awaitingApproval": pending_approvals_total,
                "scopedWorkflowApprovals": scoped_waiting,
                "scopedRunningWorkflows": scoped_running,
            },
            outcomes={
                "measuredOutcomes": measured_outcomes,
                "outcomeEventsInWindow": len(recent_events),
                "departmentsWithActivity": len(departments),
            },
        )

        snapshot = IntelligenceSnapshot(
            generatedAt=now_iso,
            tenantId=org_id,
            timeWindowHours=window_hours,
            coreState=core_state,
            agents=agents,
            predictions=predictions,
            learnings=learnings,
            metrics=metrics,
            qualityFlags=list(dict.fromkeys(quality_flags)),
            departments=departments,
            models=models,
            signals=raw_signals,
            workflows=[],
            outcomes=[
                {
                    "id": r.get("id"),
                    "event": r.get("outcome_event"),
                    "department": r.get("department"),
                    "agentId": r.get("agent_id"),
                    "entityType": r.get("entity_type"),
                    "entityId": r.get("entity_id"),
                    "confidence": r.get("confidence_score"),
                    "createdAt": r.get("created_at"),
                }
                for r in recent_events[:40]
            ],
            knowledgeEntityTypes=knowledge_entity_types,
        )

        graph = build_intelligence_graph(snapshot, field_sample=field_sample)
        if environment_id:
            self._cache[cache_key] = _CacheEntry(snapshot, graph, time.time() + _CACHE_TTL_SECONDS, evidence_stamp)
        else:
            self._cache.pop(cache_key, None)
        return snapshot

    async def build_page_context(
        self,
        org_id: str,
        *,
        environment_name: str = "production",
        window_hours: int = 24,
        active_lens: str = "knows",
        use_cache: bool = True,
    ) -> IntelligencePageContext:
        snapshot = await self.build_snapshot(
            org_id, environment_name=environment_name, window_hours=window_hours, use_cache=use_cache
        )
        cache_key = f"{org_id}:{environment_name}:{min(max(window_hours, 1), 168)}"
        entry = self._cache.get(cache_key)
        graph = entry.graph if entry and entry.snapshot is snapshot else build_intelligence_graph(snapshot)
        lens = active_lens if active_lens in {"knows", "learns", "predicts", "acts", "improves"} else "knows"
        graph = filter_graph_for_lens(graph, lens)  # G3 — lens is a projection of one graph

        exec_metrics = snapshot.metrics.execution
        configured = int(exec_metrics.get("configuredActiveAgents") or 0)
        suggested = [
            "What agents are currently active?",
            "What predictions need attention?",
            "What has Gravitre learned recently?",
        ]
        if lens == "improves":
            suggested = [
                "Is Gravitre making the business better?",
                "Which outcomes can we attribute?",
                "What has Gravitre learned recently?",
            ]
        if configured == 0:
            suggested[0] = "What should I connect first?" if lens != "improves" else suggested[0]

        outcome_paths = build_outcome_paths(snapshot)

        return IntelligencePageContext(
            snapshot=snapshot,
            graph=graph,
            activeLens=lens,  # type: ignore[arg-type]
            metrics=snapshot.metrics,
            qualityFlags=snapshot.qualityFlags,
            suggestedQuestions=suggested,
            outcomePaths=outcome_paths,
        )


_service: IntelligenceProjectionService | None = None


def get_intelligence_projection_service(settings: Settings | None = None) -> IntelligenceProjectionService:
    global _service
    if _service is None or settings is not None:
        _service = IntelligenceProjectionService(settings)
    return _service
