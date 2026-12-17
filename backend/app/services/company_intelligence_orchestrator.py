"""Per-org company intelligence learning loop orchestrator."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import asyncio
from typing import Any

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.ml.anomaly import AnomalyDetector
from app.ml.base import ModelMetrics, ModelType
from app.ml.intelligence_training import (
    CATALOG_MODEL_NAMES,
    register_trained_artifact_detailed,
    train_v2_intent_classifier,
    train_v3_query_clusterer,
    train_v4_memory_promotion_scorer,
    train_v5_retrieval_ranker,
)
from app.ml.feature_extraction import (
    collect_workflow_run_features,
    features_to_anomaly_input,
    features_to_forecaster_train,
    features_to_success_train,
)
from app.ml.forecasting import WorkflowForecaster, WorkflowSuccessPredictor
from app.services.company_intelligence_collectors import (
    aggregate_query_categories,
    collect_org_memory_digest,
    collect_query_corpus,
    fetch_active_workflow_definitions,
    memory_digest_provenance,
    snapshot_memory_digest_is_live,
)
from app.services.company_intelligence_synthesis import synthesize_company_intelligence
from app.services.memory_source_liveness import liveness_enabled
from app.ml.learning_to_rank import (
    RetrievalRanker,
    count_training_examples,
)
from app.services.entity_relationship_builder import rebuild_org_entity_relationships
from app.services.knowledge_intelligence_service import (
    distinct_normalized_count,
    identify_knowledge_gaps,
    run_glossary_extraction,
    run_query_clustering,
)
from app.services.user_intelligence import UserIntelligenceService
from app.services.response_evaluation_service import consolidate_recent
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)

# Scheduled retraining writes to the SAME registry entries the live loaders and
# per-org catalog status read (catalog-* names, single source of truth in
# app.ml.intelligence_training.CATALOG_MODEL_NAMES). A retrained version only
# replaces the deployed one when it passes the champion/challenger gate in
# register_trained_artifact_detailed.
COMPANY_MODEL_NAMES = {
    "intent": CATALOG_MODEL_NAMES["intent_classifier"],
    "anomaly": CATALOG_MODEL_NAMES["workflow_anomaly_detector"],
    "forecaster": CATALOG_MODEL_NAMES["workflow_duration_forecaster"],
    "success": CATALOG_MODEL_NAMES["workflow_success_predictor"],
    "retrieval_ranker": CATALOG_MODEL_NAMES["retrieval_ranker"],
    "query_clusterer": CATALOG_MODEL_NAMES["query_clusterer"],
    "memory_promotion": CATALOG_MODEL_NAMES["memory_promotion_scorer"],
}


class CompanyIntelligenceOrchestrator:
    """Connects existing ML primitives into a closed per-org learning loop."""

    SNAPSHOT_TASK_TYPE = "company_intelligence"
    MIN_QUERY_ROWS = 50
    MIN_WORKFLOW_ROWS = 30
    MIN_CLUSTERING_ROWS = 40
    STALE_HOURS = 36

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def _client(self) -> Any:
        return get_supabase_client(self.settings)

    async def run_for_org(self, org_id: str) -> dict[str, Any]:
        run_id = await self._start_run_log(org_id)
        client = self._client()
        try:
            queries = await collect_query_corpus(self.settings, org_id, since_days=90, client=client)
            workflow_features = collect_workflow_run_features(
                self.settings, org_id, since_days=30, client=client
            )
            memories = await collect_org_memory_digest(self.settings, org_id, client=client)
            from app.ml.training_consent import training_is_approved

            async def permitted(name: str) -> bool:
                return await training_is_approved(org_id, name, self.settings)

            intent_model_id = None
            if len(queries) >= self.MIN_QUERY_ROWS and await permitted("intent_classifier"):
                try:
                    intent_result = await train_v2_intent_classifier(
                        org_id,
                        settings=self.settings,
                        client=client,
                        registry_name=COMPANY_MODEL_NAMES["intent"],
                    )
                    intent_model_id = intent_result.get("model_id")
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "company_intelligence_intent_skipped org_id=%s error=%s",
                        org_id,
                        exc,
                    )

            anomaly_model_id = None
            recent_anomalies: list[dict[str, Any]] = []
            if len(workflow_features) >= self.MIN_WORKFLOW_ROWS and await permitted("workflow_anomaly_detector"):
                try:
                    anomaly_model_id, recent_anomalies = await self._train_anomaly_detector(
                        org_id, workflow_features
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "company_intelligence_anomaly_skipped org_id=%s error=%s",
                        org_id,
                        exc,
                    )

            forecaster_model_id = None
            forecast_summary: list[dict[str, Any]] | None = None
            if len(workflow_features) >= self.MIN_WORKFLOW_ROWS and await permitted("workflow_duration_forecaster"):
                try:
                    forecaster_model_id, forecast_summary = await self._train_forecaster(
                        org_id, workflow_features
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "company_intelligence_forecaster_skipped org_id=%s error=%s",
                        org_id,
                        exc,
                    )

            success_model_id = None
            success_predictions: list[dict[str, Any]] | None = None
            if len(workflow_features) >= self.MIN_WORKFLOW_ROWS and await permitted("workflow_success_predictor"):
                try:
                    success_model_id, success_predictions = await self._train_success_predictor(
                        org_id, workflow_features, client
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "company_intelligence_success_predictor_skipped org_id=%s error=%s",
                        org_id,
                        exc,
                    )

            cluster_model_id = None
            cluster_results: list[dict[str, Any]] | None = None
            if distinct_normalized_count(queries) >= self.MIN_CLUSTERING_ROWS and await permitted("query_clusterer"):
                cluster_results = await run_query_clustering(
                    self.settings, org_id, queries, client=client
                )
                try:
                    cluster_result = await train_v3_query_clusterer(
                        org_id,
                        settings=self.settings,
                        client=client,
                        persist_clusters=False,
                        registry_name=COMPANY_MODEL_NAMES["query_clusterer"],
                    )
                    cluster_model_id = cluster_result.get("model_id")
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "company_intelligence_clusterer_skipped org_id=%s error=%s",
                        org_id,
                        exc,
                    )

            memory_promotion_model_id = None
            try:
                if await permitted("memory_promotion_scorer"):
                    memory_result = await train_v4_memory_promotion_scorer(
                        org_id,
                        settings=self.settings,
                        client=client,
                        registry_name=COMPANY_MODEL_NAMES["memory_promotion"],
                    )
                    memory_promotion_model_id = memory_result.get("model_id")
            except Exception as exc:  # noqa: BLE001
                logger.debug(
                    "company_intelligence_memory_promotion_skipped org_id=%s error=%s",
                    org_id,
                    exc,
                )

            glossary_results = await run_glossary_extraction(
                self.settings, org_id, queries, client=client
            )

            knowledge_gaps = await identify_knowledge_gaps(
                self.settings,
                org_id,
                cluster_results,
                client=client,
            )

            relationship_summary = await rebuild_org_entity_relationships(
                org_id, settings=self.settings, client=client
            )

            evaluations_consolidated = await consolidate_recent(
                self.settings, org_id, since_days=1, client=client
            )

            ranker_model_id = None
            training_count = await count_training_examples(org_id, client)
            if training_count >= RetrievalRanker.MIN_TRAINING_EXAMPLES and await permitted("retrieval_ranker"):
                try:
                    ranker_result = await train_v5_retrieval_ranker(
                        org_id,
                        settings=self.settings,
                        client=client,
                        registry_name=COMPANY_MODEL_NAMES["retrieval_ranker"],
                    )
                    ranker_model_id = ranker_result.get("model_id")
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "company_intelligence_ranker_skipped org_id=%s error=%s",
                        org_id,
                        exc,
                    )

            # Both Temporal and the in-process scheduler enter this method.
            # Training stays off interactive text/voice request latency.
            from app.ml.automatic_training import reconcile_automatic_models
            try:
                automatic_models = await reconcile_automatic_models(org_id, self.settings)
            except Exception as exc:
                logger.warning("automatic_model_reconciliation_failed org_id=%s error=%s", org_id, exc)
                automatic_models = {"status": "not_verified", "reason": "reconciliation_failed"}

            category_distribution = aggregate_query_categories(queries)
            org_deltas = await UserIntelligenceService()._get_changes_since(client, org_id)
            context_markdown = synthesize_company_intelligence(
                category_distribution=category_distribution,
                recent_anomalies=recent_anomalies,
                forecast_summary=forecast_summary,
                success_predictions=success_predictions,
                memory_digest=memories,
                org_deltas=org_deltas,
                knowledge_gaps=knowledge_gaps,
                glossary_terms=glossary_results,
            )

            await self._upsert_snapshot(
                org_id,
                context_markdown,
                intent_model_id=intent_model_id,
                anomaly_model_id=anomaly_model_id,
                forecaster_model_id=forecaster_model_id,
                success_model_id=success_model_id,
                source_counts={
                    "query_rows": len(queries),
                    "workflow_rows": len(workflow_features),
                    "memory_rows": len(memories),
                },
                signals={
                    "memory_digest_provenance": memory_digest_provenance(memories),
                    "category_distribution": category_distribution,
                    "anomaly_count": sum(1 for a in recent_anomalies if a.get("is_anomaly")),
                    "cluster_count": len(cluster_results or []),
                    "glossary_count": len(glossary_results or []),
                    "knowledge_gap_count": len(knowledge_gaps or []),
                    "entity_relationship_count": relationship_summary.get("total", 0),
                    "evaluation_count": len(evaluations_consolidated),
                    "retrieval_ranker_trained": ranker_model_id is not None,
                    "cluster_model_trained": cluster_model_id is not None,
                    "memory_promotion_model_trained": memory_promotion_model_id is not None,
                },
            )

            stats = {
                "automatic_models": automatic_models,
                "query_rows": len(queries),
                "workflow_rows": len(workflow_features),
                "memory_rows": len(memories),
                "intent_model_id": intent_model_id,
                "anomaly_model_id": anomaly_model_id,
                "forecaster_model_id": forecaster_model_id,
                "success_model_id": success_model_id,
                "ranker_model_id": ranker_model_id,
                "cluster_model_id": cluster_model_id,
                "memory_promotion_model_id": memory_promotion_model_id,
                "evaluations_consolidated": len(evaluations_consolidated),
                "snapshot_chars": len(context_markdown),
                "cluster_count": len(cluster_results or []),
                "glossary_count": len(glossary_results or []),
                "knowledge_gap_count": len(knowledge_gaps or []),
                "entity_relationship_count": relationship_summary.get("total", 0),
            }
            await self._complete_run_log(run_id, status="completed", stats=stats)
            logger.info("company_intelligence_completed org_id=%s stats=%s", org_id, stats)
            return {"org_id": org_id, **stats}
        except Exception as exc:
            await self._complete_run_log(run_id, status="failed", error=str(exc))
            logger.error("company_intelligence_failed org_id=%s error=%s", org_id, exc)
            raise

    async def get_context_for_prompt(self, org_id: str) -> str:
        try:
            row = await self._load_latest_snapshot(org_id)
            if not row or self._is_stale(row):
                return ""
            if liveness_enabled(self.settings) and not await asyncio.to_thread(
                snapshot_memory_digest_is_live, self._client(), org_id, row, self.settings,
            ):
                logger.info("company_intelligence_snapshot_suppressed reason=memory_source_invalid org_id=%s", org_id)
                return ""
            markdown = str(row.get("context_markdown") or "").strip()
            if not markdown:
                return ""
            updated = row.get("updated_at")
            if updated:
                markdown = f"{markdown}\n\n(Company intelligence last updated: {updated})"
            return markdown[:4200]
        except (PermissionError, HTTPException):
            # Authorization failures are not an optional intelligence outage.
            # Do not silently convert cross-tenant scope denial into empty
            # context and permit downstream reasoning to continue.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("company_intelligence_prompt_load_skipped error_type=%s", type(exc).__name__)
            return ""

    async def get_learning_progress(self, org_id: str) -> dict[str, Any]:
        """Real usage counts vs training thresholds for new-org UX."""
        client = self._client()
        queries = await collect_query_corpus(self.settings, org_id, client=client)
        workflow_features = collect_workflow_run_features(
            self.settings,
            org_id,
            since_days=30,
            client=client,
        )
        snapshot = await self._load_latest_snapshot(org_id)
        has_snapshot = bool(
            snapshot
            and not self._is_stale(snapshot)
            and str(snapshot.get("context_markdown") or "").strip()
        )
        return {
            "queryRows": len(queries),
            "queryRowsNeeded": self.MIN_QUERY_ROWS,
            "workflowRows": len(workflow_features),
            "workflowRowsNeeded": self.MIN_WORKFLOW_ROWS,
            "clusteringRowsNeeded": self.MIN_CLUSTERING_ROWS,
            "hasAnySnapshot": has_snapshot,
        }

    async def _train_anomaly_detector(
        self,
        org_id: str,
        workflow_features: list[dict[str, Any]],
    ) -> tuple[str | None, list[dict[str, Any]]]:
        detector = AnomalyDetector(contamination=self.settings.ml_anomaly_contamination)
        metrics = await detector.train(features_to_anomaly_input(workflow_features))
        model_id = await self._register_or_update_model(
            org_id,
            name=COMPANY_MODEL_NAMES["anomaly"],
            model_type=ModelType.ANOMALY_DETECTOR,
            base_model="anomaly_detector",
            artifact=detector.save(),
            metrics=metrics,
        )
        recent = features_to_anomaly_input(workflow_features[-7:])
        anomalies = await detector.detect_workflow_anomalies(recent) if recent else []
        return model_id, anomalies

    async def _train_forecaster(
        self,
        org_id: str,
        workflow_features: list[dict[str, Any]],
    ) -> tuple[str | None, list[dict[str, Any]] | None]:
        x_rows, y_values = features_to_forecaster_train(workflow_features)
        if len(x_rows) < self.MIN_WORKFLOW_ROWS:
            return None, None
        forecaster = WorkflowForecaster(
            target="duration_ms",
            algorithm="gradient_boosting",
            forecast_horizon=self.settings.ml_forecast_horizon,
        )
        metrics = await forecaster.train(x_rows, y_values)
        model_id = await self._register_or_update_model(
            org_id,
            name=COMPANY_MODEL_NAMES["forecaster"],
            model_type=ModelType.FORECASTER,
            base_model="forecaster",
            artifact=forecaster.save(),
            metrics=metrics,
        )
        summary = await self._summarize_forecast(forecaster, x_rows[-1:] if x_rows else [])
        return model_id, summary

    async def _train_success_predictor(
        self,
        org_id: str,
        workflow_features: list[dict[str, Any]],
        client: Any,
    ) -> tuple[str | None, list[dict[str, Any]] | None]:
        x_rows, y_values = features_to_success_train(workflow_features)
        if len(x_rows) < self.MIN_WORKFLOW_ROWS:
            return None, None
        predictor = WorkflowSuccessPredictor()
        metrics = await predictor.train(x_rows, y_values)
        model_id = await self._register_or_update_model(
            org_id,
            name=COMPANY_MODEL_NAMES["success"],
            model_type=ModelType.CLASSIFIER,
            base_model="success_predictor",
            artifact=predictor.save(),
            metrics=metrics,
        )
        predictions = await self._predict_active_workflow_risk(predictor, org_id, client)
        return model_id, predictions

    async def _summarize_forecast(
        self,
        forecaster: WorkflowForecaster,
        recent_features: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        if not recent_features:
            return []
        sample = recent_features[-3:] if len(recent_features) >= 3 else recent_features
        predictions, intervals = await forecaster.predict(sample, return_probabilities=True)
        intervals = intervals or []
        now = datetime.now(timezone.utc)
        summary: list[dict[str, Any]] = []
        for idx, (pred, interval) in enumerate(zip(predictions, intervals)):
            ts = (now + timedelta(days=idx + 1)).isoformat()
            summary.append(
                {
                    "timestamp": ts,
                    "predicted_duration_ms": pred,
                    "confidence_interval": interval,
                }
            )
        return summary

    async def _predict_active_workflow_risk(
        self,
        predictor: WorkflowSuccessPredictor,
        org_id: str,
        client: Any,
    ) -> list[dict[str, Any]]:
        from app.ml.feature_extraction import extract_features_for_run

        active = await fetch_active_workflow_definitions(self.settings, org_id, client=client)
        if not active:
            return []
        predictions: list[dict[str, Any]] = []
        for item in active[:10]:
            wf_id = str(item.get("workflow_id") or "")
            snapshot = item.get("definition_snapshot")
            if not isinstance(snapshot, dict):
                continue
            feat = extract_features_for_run(
                {"workflow_id": wf_id, "status": "running", "created_at": datetime.now(timezone.utc).isoformat()},
                [],
                snapshot,
            )
            x_row = feat.to_ml_dict(include_targets=False)
            result = (await predictor.predict_success([x_row]))[0]
            result["workflow_id"] = wf_id
            predictions.append(result)
        return sorted(predictions, key=lambda row: float(row.get("success_probability") or 1.0))

    async def _register_or_update_model(
        self,
        org_id: str,
        *,
        name: str,
        model_type: ModelType,
        base_model: str,
        artifact: bytes,
        metrics: ModelMetrics,
    ) -> str | None:
        registration = await register_trained_artifact_detailed(
            org_id,
            name=name,
            model_type=model_type,
            base_model=base_model,
            artifact=artifact,
            metrics=metrics,
            description=f"Company intelligence {name}",
        )
        if registration.get("model_id") is None:
            logger.warning(
                "company_intelligence_model_artifact_skipped org_id=%s name=%s reason=%s",
                org_id,
                name,
                registration.get("reason"),
            )
        elif not registration.get("deployed"):
            logger.info(
                "company_intelligence_challenger_kept_undeployed org_id=%s name=%s reason=%s evaluation=%s",
                org_id,
                name,
                registration.get("reason"),
                registration.get("evaluation"),
            )
        return registration.get("model_id")

    async def _start_run_log(self, org_id: str) -> str:
        client = self._client()
        result = (
            client.table("org_intelligence_runs")
            .insert({"org_id": org_id, "status": "running"})
            .execute()
        )
        if not result.data:
            raise RuntimeError("Failed to create org_intelligence_runs row")
        return str(result.data[0]["id"])

    async def _complete_run_log(
        self,
        run_id: str,
        *,
        status: str,
        stats: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        client = self._client()
        payload: dict[str, Any] = {
            "status": status,
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
        if stats is not None:
            payload["stats_json"] = stats
        if error:
            payload["error"] = error[:2000]
        client.table("org_intelligence_runs").update(payload).eq("id", run_id).execute()

    async def _upsert_snapshot(
        self,
        org_id: str,
        context_markdown: str,
        *,
        intent_model_id: str | None,
        anomaly_model_id: str | None,
        forecaster_model_id: str | None,
        success_model_id: str | None,
        source_counts: dict[str, Any],
        signals: dict[str, Any],
    ) -> None:
        client = self._client()
        now = datetime.now(timezone.utc).isoformat()
        client.table("org_intelligence_snapshots").upsert(
            {
                "org_id": org_id,
                "context_markdown": context_markdown,
                "signals_json": signals,
                "intent_model_id": intent_model_id,
                "anomaly_model_id": anomaly_model_id,
                "forecaster_model_id": forecaster_model_id,
                "success_model_id": success_model_id,
                "source_counts": source_counts,
                "updated_at": now,
            }
        ).execute()

    async def _load_latest_snapshot(self, org_id: str) -> dict[str, Any] | None:
        # Supabase's .execute() is synchronous. Run the entire connector
        # creation + tenant-scoped read in one worker thread so that slow
        # database I/O cannot block the Chat/Voice asyncio event loop.
        # No cache, shared tenant state, or new retrieval authority is added.
        def _read() -> dict[str, Any] | None:
            client = self._client()
            result = (
                client.table("org_intelligence_snapshots")
                .select("*")
                .eq("org_id", org_id)
                .limit(1)
                .execute()
            )
            return result.data[0] if result.data else None

        return await asyncio.to_thread(_read)

    def _is_stale(self, row: dict[str, Any]) -> bool:
        updated = row.get("updated_at")
        if not updated:
            return True
        try:
            updated_at = datetime.fromisoformat(str(updated).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return True
        return datetime.now(timezone.utc) - updated_at > timedelta(hours=self.STALE_HOURS)


_orchestrator: CompanyIntelligenceOrchestrator | None = None


def get_company_intelligence_orchestrator() -> CompanyIntelligenceOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = CompanyIntelligenceOrchestrator()
    return _orchestrator


def run_company_intelligence_for_org_sync(org_id: str, settings: Settings | None = None) -> dict[str, Any]:
    """Sync wrapper for scheduler thread execution."""
    import asyncio

    orchestrator = CompanyIntelligenceOrchestrator(settings=settings)
    return asyncio.run(orchestrator.run_for_org(org_id))
