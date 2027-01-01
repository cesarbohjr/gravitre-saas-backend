"""Org-scoped training for v2–v5 intelligence models and catalog persistence."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

from uuid import uuid4

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.ml.anomaly import AnomalyDetector
from app.ml.base import ModelMetrics, ModelType
from app.ml.classifiers import IntentClassifier
from app.ml.clustering import QueryClusterer
from app.ml.feature_extraction import (
    collect_workflow_run_features,
    features_to_anomaly_input,
    features_to_forecaster_train,
    features_to_success_train,
)
from app.ml.forecasting import WorkflowForecaster, WorkflowSuccessPredictor
from app.ml.learning_to_rank import (
    RETRIEVAL_RANKER_MODEL_NAME,
    RetrievalRanker,
    collect_training_examples,
    count_training_examples,
)
from app.ml.memory_promotion_scorer import MemoryPromotionScorer
from app.ml.registry import get_model_registry
from app.rag.embedding import get_embedding
from app.services.company_intelligence_collectors import collect_query_corpus
from app.services.knowledge_intelligence_service import (
    distinct_normalized_count,
    run_glossary_extraction,
    run_query_clustering,
)
from app.services.query_normalization import normalize_query
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)

INTELLIGENCE_TASK_TYPE = "company_intelligence"

CATALOG_MODEL_NAMES = {
    "intent_classifier": "catalog-query-intent",
    "query_clusterer": "catalog-query-clusterer",
    "memory_promotion_scorer": "catalog-memory-promotion",
    "retrieval_ranker": RETRIEVAL_RANKER_MODEL_NAME,
    "retrieval_memory_learner": "catalog-retrieval-memory",
    "workflow_anomaly_detector": "catalog-workflow-anomaly",
    "workflow_duration_forecaster": "catalog-workflow-duration",
    "workflow_success_predictor": "catalog-workflow-success",
    "revenue_forecaster": "catalog-revenue-forecast",
    "churn_risk_scorer": "catalog-churn-risk",
    "cf_matrix_factorizer": "catalog-cf-matrix-factorizer",
    "sla_breach_predictor": "catalog-sla-breach",
    "deal_loss_scorer": "catalog-deal-loss",
    "capacity_forecaster": "catalog-capacity-forecast",
    "domain_specific_llm": "catalog-domain-specific-llm",
    "meta_learning": "catalog-meta-learning",
    "graph_neural_network": "catalog-graph-neural-network",
    "self_supervised_embeddings": "catalog-self-supervised-embeddings",
    "world_model": "catalog-world-model",
    "agentic_planning": "catalog-agentic-planning",
}

MIN_QUERY_ROWS = 50

# Columns that migrations actually create on agent_action_outcomes
# (supabase/migrations/20260708161000_outcome_dependency_optimization_v8_v10.sql).
# Trainers may only select from this set; there is no outcome_payload,
# outcome_success, metric_value, recorded_at or after_value column.
AGENT_ACTION_OUTCOMES_COLUMNS = frozenset(
    {
        "id",
        "org_id",
        "agent_id",
        "workflow_run_id",
        "action_type",
        "target_entity_type",
        "target_entity_id",
        "action_taken_at",
        "metric_name",
        "metric_value_before",
        "metric_value_after",
        "attribution_window_days",
        "measured_at",
        "confidence_note",
        "created_at",
    }
)

# Revenue metric names written into agent_action_outcomes (same set the digital
# twin treats as revenue).
REVENUE_METRIC_NAMES = ("deal_amount", "subscription_mrr")

REASON_MISSING_TRAINING_COLUMNS = "missing_training_columns"
MIN_CLUSTERING_ROWS = 40
MIN_WORKFLOW_ROWS = 30


# Champion/challenger gate: held-out metrics in priority order with direction
# (True = higher is better). The first metric reported by BOTH the challenger
# and the deployed champion decides; metrics are what each trainer already
# stores in ``model_versions.metrics``.
PRIMARY_METRIC_PRIORITY: tuple[tuple[str, bool], ...] = (
    ("auc_roc", True),
    ("f1_score", True),
    ("accuracy", True),
    ("mae", False),
    ("mse", False),
)

MIN_LABELS_UNLIKE_THE_RULE = 20

REASON_ARTIFACT_STORAGE_UNAVAILABLE = "artifact_storage_unavailable"


def _metrics_dict(metrics: ModelMetrics | dict[str, Any] | None) -> dict[str, Any]:
    if metrics is None:
        return {}
    if isinstance(metrics, ModelMetrics):
        return metrics.model_dump()
    return dict(metrics)


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _held_out_primary(metrics: dict[str, Any]) -> tuple[str, bool, float] | None:
    for name, higher_is_better in PRIMARY_METRIC_PRIORITY:
        value = _finite(metrics.get(name))
        if value is not None:
            return name, higher_is_better, value
    return None


def champion_challenger_decision(
    challenger: ModelMetrics | dict[str, Any] | None,
    champion: ModelMetrics | dict[str, Any] | None,
    *,
    has_champion: bool,
) -> tuple[bool, str, dict[str, Any]]:
    """Decide whether a newly trained version may be deployed.

    Returns ``(deploy, reason, evaluation)``. Nothing is promoted without a
    held-out evaluation:

    * no held-out metric (unsupervised detectors, clusterers, trainers that did
      not evaluate) -> registered, never deployed automatically;
    * first deployment -> deployed only with a held-out metric, and a
      classifier's AUC must beat chance (> 0.5);
    * with a champion -> deployed only when the challenger's held-out primary
      metric is at least as good as the champion's on the same metric. When the
      champion has no comparable metric the challenger is not deployed, so a
      replacement is never made without a comparison.

    A version that is not deployed leaves the current champion, or the
    caller's existing non-ML fallback when there is none, in place.
    """
    challenger_metrics = _metrics_dict(challenger)
    from app.core.safe_dict import safe_normalize_stored_dict
    from app.ml.federated_adoption import ALGORITHM, promotion_decision
    if safe_normalize_stored_dict(challenger_metrics.get("custom_metrics")).get("algorithm") == ALGORITHM:
        if not has_champion:
            return False, "federated_source_champion_required", {}
        return promotion_decision(challenger_metrics)
    # A challenger that was measured against a baseline on a time split (churn
    # entity features) must beat it by the margin on enough labels first.
    from app.ml.churn_time_split_eval import baseline_gate_refusal

    custom = challenger_metrics.get("custom_metrics")
    refusal = baseline_gate_refusal(custom if isinstance(custom, dict) else None)
    if refusal is not None:
        return False, refusal, {
            "baseline_gate": {k: v for k, v in (custom or {}).items() if str(k).startswith("bg_")}
        }
    if isinstance(custom, dict) and custom.get("better_than_popular") is False:
        # Without a model the cards are ranked by what is popular. Kept as a version, so that the next try waits as after any other.
        return False, "not_deployed_not_better_than_what_is_popular", {"popularity": _finite(custom.get("popularity_auc")), "challenger": _finite(challenger_metrics.get("auc_roc"))}
    primary = _held_out_primary(challenger_metrics)
    if primary is None:
        return False, "not_deployed_no_held_out_metric", {}
    basis = safe_normalize_stored_dict(custom).get("feature_basis")
    current = safe_normalize_stored_dict(_metrics_dict(champion).get("custom_metrics")) if has_champion else {}
    # A federated one was scored on separate messages, with features kept from before the rating.
    if has_champion and current.get("algorithm") != ALGORITHM and basis != current.get("feature_basis"):
        if not basis:
            return False, "not_deployed_scored_on_features_that_hold_the_answer", {}
        # The current one was. An honest score would lose to it for ever, so this one has to be better than chance instead.
        auc, fit = _finite(challenger_metrics.get("auc_roc")), _finite(challenger_metrics.get("r2_score"))
        if auc is None and fit is None:
            return False, "not_deployed_not_shown_better_than_chance", {}
        has_champion = False
    if not has_champion:
        name, higher_is_better, value = primary
        evaluation = {"primary_metric": name, "higher_is_better": higher_is_better, "challenger": value}
        if name == "auc_roc" and value <= 0.5:
            return False, "not_deployed_first_version_not_better_than_chance", evaluation
        fit = _finite(challenger_metrics.get("r2_score"))
        if basis and fit is not None and fit <= 0:
            return False, "not_deployed_first_version_not_better_than_the_average", evaluation
        return True, "first_deployment_with_held_out_metric", evaluation
    champion_metrics = _metrics_dict(champion)
    from app.core.safe_dict import safe_normalize_stored_dict
    new_domain = safe_normalize_stored_dict(challenger_metrics.get("custom_metrics"))
    old_domain = safe_normalize_stored_dict(champion_metrics.get("custom_metrics"))
    if any(payload.get("algorithm") == "domain_classification_sft" for payload in (new_domain, old_domain)):
        keys = ("algorithm", "department", "target_definition", "domain_labels")
        if any(not new_domain.get(key) or new_domain.get(key) != old_domain.get(key) for key in keys):
            return False, "not_deployed_incomparable_domain_semantics", {}
        evaluated_id = new_domain.get("compared_champion_model")
        score = _finite(new_domain.get("compared_champion_accuracy"))
        if (not evaluated_id or evaluated_id != old_domain.get("fine_tuned_model")
                or score is None or not 0 <= score <= 1):
            return False, "not_deployed_domain_champion_not_evaluated_on_current_holdout", {}
        champion_metrics = {**champion_metrics, "accuracy": score}
    from app.core.safe_dict import safe_normalize_stored_dict
    challenger_custom = safe_normalize_stored_dict(challenger_metrics.get("custom_metrics"))
    champion_custom = safe_normalize_stored_dict(champion_metrics.get("custom_metrics"))
    if any(payload.get("algorithm") == "mean_graph_convolution"
           for payload in (challenger_custom, champion_custom)):
        keys = ("algorithm", "graph_target_definition", "graph_feature_schema")
        if any(not challenger_custom.get(key) or challenger_custom.get(key) != champion_custom.get(key)
               for key in keys):
            return False, "not_deployed_incomparable_graph_semantics", {}
    for name, higher_is_better in PRIMARY_METRIC_PRIORITY:
        new_value = _finite(challenger_metrics.get(name))
        old_value = _finite(champion_metrics.get(name))
        if new_value is None or old_value is None:
            continue
        evaluation = {
            "primary_metric": name,
            "higher_is_better": higher_is_better,
            "challenger": new_value,
            "champion": old_value,
        }
        wins = new_value >= old_value if higher_is_better else new_value <= old_value
        if wins:
            return True, "challenger_matches_or_beats_champion", evaluation
        return False, "challenger_worse_than_champion", evaluation
    return False, "not_deployed_no_comparable_champion_metric", {}


async def register_trained_artifact_detailed(
    org_id: str,
    *,
    name: str,
    model_type: ModelType,
    base_model: str,
    artifact: bytes,
    metrics: ModelMetrics,
    description: str | None = None,
) -> dict[str, Any]:
    """Register a new version and deploy it only if it passes the champion gate.

    Returns ``{"model_id", "version", "deployed", "reason", "evaluation"}``.
    ``model_id`` is None when the artifact could not be stored.
    """
    from app.ml.automatic_training import CONSENT_MANAGED_MODELS
    from app.ml.training_consent import training_is_approved
    catalog_name = next((key for key, value in CATALOG_MODEL_NAMES.items() if value == name), base_model)
    if catalog_name in CONSENT_MANAGED_MODELS and not await training_is_approved(org_id, catalog_name, get_settings()):
        return {"model_id": None, "version": None, "deployed": False,
                "reason": "training_consent_required", "evaluation": {}}
    registry = get_model_registry()
    existing_models = await registry.list_models(org_id=org_id, model_type=model_type)
    existing = next((model for model in existing_models if model.name == name), None)
    champion_version: int | None = None
    if existing:
        model_id = existing.id
        champion_version = existing.deployed_version or None
    else:
        model = await registry.create_model(
            org_id=org_id,
            name=name,
            model_type=model_type,
            description=description or f"Catalog training artifact for {name}",
            base_model=base_model,
            task_type=INTELLIGENCE_TASK_TYPE,
        )
        model_id = model.id
    try:
        version = await registry.add_version(model_id=model_id, artifact_data=artifact, metrics=metrics)
    except ValueError as exc:
        if "BLOB_READ_WRITE_TOKEN" in str(exc):
            logger.warning(
                "catalog_training_artifact_skipped org_id=%s name=%s reason=%s error=%s",
                org_id,
                name,
                REASON_ARTIFACT_STORAGE_UNAVAILABLE,
                exc,
            )
            return {
                "model_id": None,
                "version": None,
                "deployed": False,
                "reason": REASON_ARTIFACT_STORAGE_UNAVAILABLE,
                "evaluation": {},
            }
        raise

    champion_metrics: dict[str, Any] | None = None
    if champion_version is not None:
        champion_metrics = await registry.get_version_metrics(model_id, int(champion_version))
    deploy, reason, evaluation = champion_challenger_decision(
        metrics,
        champion_metrics,
        has_champion=champion_version is not None,
    )
    new_version = getattr(version, "version", None)
    if deploy:
        deployed = await registry.deploy_version(model_id, new_version)
        if not deployed:
            deploy, reason = False, "not_deployed_concurrent_champion_change"
    else:
        logger.info(
            "catalog_training_challenger_not_deployed org_id=%s name=%s champion_version=%s "
            "challenger_version=%s evaluation=%s",
            org_id,
            name,
            champion_version,
            new_version,
            evaluation,
        )
    return {
        "model_id": model_id,
        "version": new_version,
        "deployed": deploy,
        "reason": reason,
        "evaluation": evaluation,
    }


async def register_trained_artifact(
    org_id: str,
    *,
    name: str,
    model_type: ModelType,
    base_model: str,
    artifact: bytes,
    metrics: ModelMetrics,
    description: str | None = None,
) -> str | None:
    """Backward-compatible wrapper returning only the model id (None if not stored)."""
    registration = await register_trained_artifact_detailed(
        org_id,
        name=name,
        model_type=model_type,
        base_model=base_model,
        artifact=artifact,
        metrics=metrics,
        description=description,
    )
    return registration["model_id"]


def registration_summary(registration: dict[str, Any]) -> dict[str, Any]:
    """Fields every trainer returns about storage + champion/challenger outcome."""
    model_id = registration.get("model_id")
    summary: dict[str, Any] = {
        "trained": model_id is not None,
        "model_id": model_id,
        "deployed": bool(registration.get("deployed")),
        "deployment_reason": registration.get("reason"),
    }
    if registration.get("evaluation"):
        summary["evaluation"] = registration["evaluation"]
    if model_id is None:
        summary["reason"] = registration.get("reason") or REASON_ARTIFACT_STORAGE_UNAVAILABLE
    return summary


async def train_v2_intent_classifier(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
    registry_name: str | None = None,
) -> dict[str, Any]:
    active = settings or get_settings()
    db = client or get_supabase_client(active)
    queries = await collect_query_corpus(active, org_id, since_days=90, client=db)
    texts = [str(row.get("query_text") or "") for row in queries if row.get("query_text")]
    labels = [str(row.get("query_category") or "general") for row in queries if row.get("query_text")]
    if len(texts) < MIN_QUERY_ROWS:
        return {
            "trained": False,
            "reason": "insufficient_data",
            "query_rows": len(texts),
            "required": MIN_QUERY_ROWS,
        }
    # Chat files each question under what the word rule said. Learned from that alone, a model can only copy the rule, and its
    # accuracy is how well it copies. Someone has to have said otherwise at least sometimes.
    from app.services.user_intelligence import classify_query

    # A question is kept up to 2,000 characters but filed by its full text, so a longer one can seem to differ.
    differing = sum(len(text) < 2000 and label != classify_query(text) for text, label in zip(texts, labels, strict=True))
    if differing < MIN_LABELS_UNLIKE_THE_RULE:
        return {"trained": False, "reason": "labels_only_repeat_the_rule", "query_rows": len(texts), "differing": differing}
    classifier = IntentClassifier()
    metrics = await classifier.train_from_text(texts, labels)
    registration = await register_trained_artifact_detailed(
        org_id,
        name=registry_name or CATALOG_MODEL_NAMES["intent_classifier"],
        model_type=ModelType.CLASSIFIER,
        base_model="intent_classifier",
        artifact=classifier.save(),
        metrics=metrics,
    )
    return {
        **registration_summary(registration),
        "query_rows": len(texts),
        "metrics": {
            "training_samples": metrics.training_samples,
            "validation_samples": metrics.validation_samples,
            "accuracy": metrics.accuracy,
            "f1_score": metrics.f1_score,
            "custom_metrics": metrics.custom_metrics,
        },
    }


async def train_v3_query_clusterer(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
    persist_clusters: bool = True,
    registry_name: str | None = None,
) -> dict[str, Any]:
    active = settings or get_settings()
    db = client or get_supabase_client(active)
    queries = await collect_query_corpus(active, org_id, since_days=90, client=db)
    distinct_count = distinct_normalized_count(queries)
    if distinct_count < MIN_CLUSTERING_ROWS:
        return {
            "trained": False,
            "reason": "insufficient_data",
            "distinct_queries": distinct_count,
            "required": MIN_CLUSTERING_ROWS,
        }

    unique: dict[str, dict[str, Any]] = {}
    for row in queries:
        text = str(row.get("normalized_query_text") or normalize_query(str(row.get("query_text") or "")))
        if text:
            unique.setdefault(text, row)
    texts = list(unique.keys())
    if len(texts) > 1:
        from app.rag.embedding import embed_texts_batch_openai

        embeddings = embed_texts_batch_openai(texts, active, org_id=org_id)
    elif texts:
        embeddings = [get_embedding(texts[0], active, org_id=org_id)]
    else:
        embeddings = []

    clusterer = QueryClusterer(min_cluster_size=3, min_samples=2)
    metrics = await clusterer.train(embeddings=embeddings, normalized_queries=texts)
    registration = await register_trained_artifact_detailed(
        org_id,
        name=registry_name or CATALOG_MODEL_NAMES["query_clusterer"],
        model_type=ModelType.EMBEDDING,
        base_model="query_clusterer",
        artifact=clusterer.save(),
        metrics=metrics,
    )

    cluster_rows: list[dict[str, Any]] = []
    glossary_rows: list[dict[str, Any]] = []
    if persist_clusters:
        cluster_rows = await run_query_clustering(active, org_id, queries, client=db)
        glossary_rows = await run_glossary_extraction(active, org_id, queries, client=db)

    return {
        **registration_summary(registration),
        "distinct_queries": distinct_count,
        "cluster_count": len(clusterer.cluster_members()),
        "persisted_clusters": len(cluster_rows),
        "glossary_terms": len(glossary_rows),
        "metrics": metrics.custom_metrics,
    }


async def train_v4_memory_promotion_scorer(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
    registry_name: str | None = None,
) -> dict[str, Any]:
    active = settings or get_settings()
    db = client or get_supabase_client(active)
    result = (
        db.table("memory_promotion_candidates")
        .select("id, candidate_type, memory_category, status, frequency, department_count, content")
        .eq("org_id", org_id)
        .execute()
    )
    candidates = list(result.data or [])
    written = [str(row.get("id")) for row in candidates if row.get("status") == "written"]
    approved_by_someone = {
        str(row.get("candidate_id"))
        for start in range(0, len(written), 20)  # A record per agent, and the database gives at most 1,000 rows.
        for row in db.table("agent_memory_promotion_audit")
        .select("candidate_id")
        .eq("org_id", org_id)
        .eq("promotion_path", "manual_approval")
        .eq("action", "promote")
        .in_("candidate_id", written[start : start + 20])
        .execute()
        .data
        or []
    }
    scorer = MemoryPromotionScorer()
    resolved = [
        row
        for row in candidates
        if MemoryPromotionScorer.label_from_status(row.get("status")) is not None
        # One the fixed limits promoted by themselves would only teach those limits.
        and (row.get("status") != "written" or str(row.get("id")) in approved_by_someone)
    ]
    if len(resolved) < scorer.MIN_TRAINING_EXAMPLES:
        return {
            "trained": False,
            "reason": "insufficient_data",
            "resolved_candidates": len(resolved),
            "required": scorer.MIN_TRAINING_EXAMPLES,
        }
    metrics = await scorer.train(candidates=resolved)
    registration = await register_trained_artifact_detailed(
        org_id,
        name=registry_name or CATALOG_MODEL_NAMES["memory_promotion_scorer"],
        model_type=ModelType.CLASSIFIER,
        base_model="memory_promotion_scorer",
        artifact=scorer.save(),
        metrics=metrics,
    )
    return {
        **registration_summary(registration),
        "resolved_candidates": len(resolved),
        "metrics": metrics.custom_metrics,
    }


async def train_v5_retrieval_ranker(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
    registry_name: str | None = None,
) -> dict[str, Any]:
    active = settings or get_settings()
    db = client or get_supabase_client(active)
    from app.ml.federated_adoption import pending_adoption
    if await pending_adoption(org_id,active,db):
        return {"trained":False,"reason":"federated_independent_holdout_pending"}
    example_count = await count_training_examples(org_id, db)
    if example_count < RetrievalRanker.MIN_TRAINING_EXAMPLES:
        return {
            "trained": False,
            "reason": "insufficient_data",
            "training_examples": example_count,
            "required": RetrievalRanker.MIN_TRAINING_EXAMPLES,
        }
    examples = await collect_training_examples(org_id, db)
    if len(examples) < RetrievalRanker.MIN_TRAINING_EXAMPLES:
        return {"trained": False, "reason": "insufficient_data", "training_examples": len(examples), "required": RetrievalRanker.MIN_TRAINING_EXAMPLES}
    ranker = RetrievalRanker()
    try:
        metrics = await ranker.train(examples)
    except ValueError:
        return {"trained": False, "reason": "ratings_say_too_little", "training_examples": len(examples)}
    registration = await register_trained_artifact_detailed(
        org_id,
        name=registry_name or CATALOG_MODEL_NAMES["retrieval_ranker"],
        model_type=ModelType.CLASSIFIER,
        base_model="retrieval_ranker",
        artifact=ranker.save(),
        metrics=metrics,
    )
    return {
        **registration_summary(registration),
        "training_examples": len(examples),
        "learned_reliability_weight": ranker.get_learned_weight(),
        "metrics": metrics.custom_metrics,
    }


async def train_retrieval_memory_learner(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Unified v3 + v4 + v5/v7 training pass."""
    from app.ml.training_consent import training_is_approved
    active = settings or get_settings()
    for component in ("retrieval_memory_learner", "retrieval_ranker", "query_clusterer", "memory_promotion_scorer"):
        if not await training_is_approved(org_id, component, active):
            return {"trained": False, "reason": "component_training_permission_inactive", "component": component}
    db = client or get_supabase_client(active)
    v3 = await train_v3_query_clusterer(org_id, settings=active, client=db, persist_clusters=True)
    v4 = await train_v4_memory_promotion_scorer(org_id, settings=active, client=db)
    v5 = await train_v5_retrieval_ranker(org_id, settings=active, client=db)
    any_trained = any(result.get("trained") for result in (v3, v4, v5))
    return {
        "trained": any_trained,
        "components": {
            "query_clusterer_v3": v3,
            "memory_promotion_v4": v4,
            "retrieval_ranker_v5": v5,
        },
    }


async def train_workflow_anomaly_detector(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    active = settings or get_settings()
    db = client or get_supabase_client(active)
    workflow_features = collect_workflow_run_features(active, org_id, since_days=30, client=db)
    if len(workflow_features) < MIN_WORKFLOW_ROWS:
        return {
            "trained": False,
            "reason": "insufficient_data",
            "workflow_rows": len(workflow_features),
            "required": MIN_WORKFLOW_ROWS,
        }
    detector = AnomalyDetector(contamination=active.ml_anomaly_contamination)
    metrics = await detector.train(features_to_anomaly_input(workflow_features))
    registration = await register_trained_artifact_detailed(
        org_id,
        name=CATALOG_MODEL_NAMES["workflow_anomaly_detector"],
        model_type=ModelType.ANOMALY_DETECTOR,
        base_model="anomaly_detector",
        artifact=detector.save(),
        metrics=metrics,
    )
    return {**registration_summary(registration), "workflow_rows": len(workflow_features)}


async def train_workflow_duration_forecaster(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    active = settings or get_settings()
    db = client or get_supabase_client(active)
    workflow_features = collect_workflow_run_features(active, org_id, since_days=30, client=db)
    x_rows, y_values = features_to_forecaster_train(workflow_features)
    if len(x_rows) < MIN_WORKFLOW_ROWS:
        return {
            "trained": False,
            "reason": "insufficient_data",
            "workflow_rows": len(x_rows),
            "required": MIN_WORKFLOW_ROWS,
        }
    forecaster = WorkflowForecaster(
        target="duration_ms",
        algorithm="gradient_boosting",
        forecast_horizon=active.ml_forecast_horizon,
    )
    metrics = await forecaster.train(x_rows, y_values)
    registration = await register_trained_artifact_detailed(
        org_id,
        name=CATALOG_MODEL_NAMES["workflow_duration_forecaster"],
        model_type=ModelType.FORECASTER,
        base_model="forecaster",
        artifact=forecaster.save(),
        metrics=metrics,
    )
    return {**registration_summary(registration), "workflow_rows": len(x_rows)}


async def train_workflow_success_predictor(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    active = settings or get_settings()
    db = client or get_supabase_client(active)
    workflow_features = collect_workflow_run_features(active, org_id, since_days=30, client=db)
    x_rows, y_values = features_to_success_train(workflow_features)
    if len(x_rows) < MIN_WORKFLOW_ROWS:
        return {
            "trained": False,
            "reason": "insufficient_data",
            "workflow_rows": len(x_rows),
            "required": MIN_WORKFLOW_ROWS,
        }
    predictor = WorkflowSuccessPredictor()
    metrics = await predictor.train(x_rows, y_values)
    registration = await register_trained_artifact_detailed(
        org_id,
        name=CATALOG_MODEL_NAMES["workflow_success_predictor"],
        model_type=ModelType.CLASSIFIER,
        base_model="success_predictor",
        artifact=predictor.save(),
        metrics=metrics,
    )
    return {**registration_summary(registration), "workflow_rows": len(x_rows)}


async def train_revenue_forecaster(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    from app.ml.revenue_forecasting import RevenueForecaster

    active = settings or get_settings()
    db = client or get_supabase_client(active)
    since = (datetime.now(timezone.utc) - timedelta(days=120)).isoformat()
    # Measured revenue outcomes only: metric_value_after is the observed value
    # once the attribution window elapsed, measured_at is when it was observed.
    rows = (
        db.table("agent_action_outcomes")
        .select("metric_value_after, measured_at")
        .eq("org_id", org_id)
        .in_("metric_name", list(REVENUE_METRIC_NAMES))
        .gte("measured_at", since)
        .order("measured_at")
        .execute()
        .data
        or []
    )
    series = [
        {"value": float(row["metric_value_after"])}
        for row in rows
        if row.get("metric_value_after") is not None
    ]
    forecaster = RevenueForecaster()
    if len(series) < forecaster.MIN_HISTORY_POINTS:
        return {
            "trained": False,
            "reason": "insufficient_data",
            "data_points": len(series),
            "required": forecaster.MIN_HISTORY_POINTS,
        }
    metrics = await forecaster.train([], time_series=series)
    registration = await register_trained_artifact_detailed(
        org_id,
        name=CATALOG_MODEL_NAMES["revenue_forecaster"],
        model_type=ModelType.REGRESSOR,
        base_model="revenue_forecaster",
        artifact=forecaster.save(),
        metrics=metrics,
    )
    return {**registration_summary(registration), "data_points": len(series)}


async def train_churn_risk_scorer(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    from app.ml.churn_feature_ingest import list_churn_training_rows
    from app.ml.churn_scoring import ChurnRiskScorer

    active = settings or get_settings()
    db = client or get_supabase_client(active)
    # Prefer explicit churn_customer_signal rows (FEATURE_KEYS + label contract).
    labeled = list_churn_training_rows(db, org_id)
    features = [row["features"] for row in labeled]
    labels = [1 if row["churned"] else 0 for row in labeled]
    scorer = ChurnRiskScorer()
    if len(features) < scorer.MIN_TRAINING_EXAMPLES:
        return {
            "trained": False,
            "reason": "insufficient_data",
            "training_examples": len(features),
            "required": scorer.MIN_TRAINING_EXAMPLES,
            "metric_name": "churn_customer_signal",
            "note": "Need labeled churn_customer_signal rows via churn_feature_ingest.",
        }
    entity_report: dict[str, Any] | None = None
    if getattr(active, "churn_entity_features_enabled", False) is True:
        challenger = await _train_churn_entity_challenger(db, org_id, labeled, labels)
        entity_report = challenger["report"]
        registration = challenger.get("registration")
        if registration is not None:
            entity_report["registration"] = registration_summary(registration)
            if registration.get("deployed"):
                return {
                    **registration_summary(registration),
                    "training_examples": len(features),
                    "feature_set": "crm_plus_entity",
                    "entity_features": entity_report,
                }
        # Not promoted (or no time split to compare on): the baseline path below
        # runs exactly as it does with the flag off.
    # Phase 6: hold out the most recent outcomes instead of a random fifth.
    observed_at = (
        [row.get("measured_at") for row in labeled]
        if getattr(active, "ml_time_split_enabled", False) is True
        else None
    )
    metrics = await scorer.train(features, labels, observed_at=observed_at)
    registration = await register_trained_artifact_detailed(
        org_id,
        name=CATALOG_MODEL_NAMES["churn_risk_scorer"],
        model_type=ModelType.CLASSIFIER,
        base_model="churn_risk_scorer",
        artifact=scorer.save(),
        metrics=metrics,
    )
    out = {**registration_summary(registration), "training_examples": len(features)}
    if entity_report is not None:
        out["entity_features"] = entity_report
    return out


async def _train_churn_entity_challenger(
    db: Any, org_id: str, labeled: list[dict[str, Any]], labels: list[int]
) -> dict[str, Any]:
    """CHURN_ENTITY_FEATURES_ENABLED: fit the entity-feature challenger on a time split.

    Registers it through the normal champion gate, which refuses it unless it
    beats the 5-feature baseline (same split) by the margin on enough labels.
    Rows whose label time is unknown cannot be placed in time and are dropped.
    """
    from app.ml.churn_entity_features import (
        ENTITY_FEATURE_KEYS,
        join_features,
        load_entity_features,
        training_as_of,
    )
    from app.ml.churn_time_split_eval import evaluate_entity_challenger

    usable = [
        (row, label, training_as_of(row.get("measured_at")))
        for row, label in zip(labeled, labels, strict=True)
    ]
    usable = [u for u in usable if u[2] is not None]
    entity_rows, coverage = load_entity_features(
        db, org_id, [(str(row.get("customer_id")), as_of) for row, _l, as_of in usable]  # type: ignore[misc]
    )
    rows = [join_features(row["features"], ent) for (row, _l, _a), ent in zip(usable, entity_rows, strict=True)]
    report, challenger, metrics = evaluate_entity_challenger(
        rows,
        [label for _r, label, _a in usable],
        [row.get("measured_at") for row, _l, _a in usable],
        entity_keys=ENTITY_FEATURE_KEYS,
    )
    report["coverage"] = coverage
    if challenger is None or metrics is None:
        return {"report": report, "registration": None}
    registration = await register_trained_artifact_detailed(
        org_id,
        name=CATALOG_MODEL_NAMES["churn_risk_scorer"],
        model_type=ModelType.CLASSIFIER,
        base_model="churn_risk_scorer",
        artifact=challenger.save(),
        metrics=metrics,
    )
    return {"report": report, "registration": registration}


async def train_cf_matrix_factorizer(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Train TruncatedSVD user×item factors for CF soft-rank (advisory only)."""
    from app.ml.cf_interaction_ingest import (
        load_scored_interactions,
        matrix_factorization_gate_status,
    )
    from app.ml.cf_matrix_factorization import CfMatrixFactorizer

    active = settings or get_settings()
    db = client or get_supabase_client(active)
    gate = matrix_factorization_gate_status(db, org_id)
    if not gate.get("ready"):
        return {
            "trained": False,
            "reason": "insufficient_data",
            "gate": gate,
            "note": "Need ≥50 scored interactions, ≥2 actors, ≥3 items in 30d.",
        }
    interactions = load_scored_interactions(db, org_id)
    factorizer = CfMatrixFactorizer()
    metrics = await factorizer.train(interactions=interactions)
    shown = {**(metrics.custom_metrics or {}), "auc_roc": metrics.auc_roc}
    reported = {key: shown.get(key) for key in ("n_users", "n_items", "n_components", "auc_roc", "popularity_auc", "training_rmse")}
    registration = await register_trained_artifact_detailed(
        org_id,
        name=CATALOG_MODEL_NAMES["cf_matrix_factorizer"],
        model_type=ModelType.EMBEDDING,
        base_model="cf_matrix_factorizer",
        artifact=factorizer.save(),
        metrics=metrics,
        description="CF TruncatedSVD matrix factorization for heuristic soft-rank",
    )
    return {
        **registration_summary(registration),
        "training_examples": len(interactions),
        "gate": gate,
        "method": "truncated_svd",
        "metrics": reported,
    }


async def train_sla_breach_predictor(org_id: str, *, settings: Settings | None = None, client: Any | None = None) -> dict[str, Any]:
    from app.ml.bound_risk_training import train_bound_risk_model
    return await train_bound_risk_model(org_id, "sla_breach_predictor", settings=settings)


async def train_deal_loss_scorer(org_id: str, *, settings: Settings | None = None, client: Any | None = None) -> dict[str, Any]:
    from app.ml.bound_risk_training import train_bound_risk_model
    return await train_bound_risk_model(org_id, "deal_loss_scorer", settings=settings)


async def train_capacity_forecaster(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    from app.ml.predictive_ops_models import CapacityForecaster
    from app.ml.capacity_series import load_daily_capacity_series
    from app.ml.training_consent import training_is_approved
    from app.core.io_pool import run_io

    active = settings or get_settings()
    if not await training_is_approved(org_id, "capacity_forecaster", active):
        return {"trained": False, "reason": "training_permission_inactive"}
    db = client or get_supabase_client(active)
    series = await run_io(load_daily_capacity_series, db, org_id)
    forecaster = CapacityForecaster()
    if len(series) < forecaster.MIN_TRAINING_EXAMPLES:
        return {
            "trained": False,
            "reason": "insufficient_data",
            "training_examples": len(series),
            "required": forecaster.MIN_TRAINING_EXAMPLES,
        }
    metrics = await forecaster.train([], time_series=series)
    if metrics.mae > metrics.custom_metrics["one_day_naive_mae"]:
        return {"trained": False, "reason": "not_better_than_naive", "training_examples":len(series),
                "validation_mae":metrics.mae, "naive_mae":metrics.custom_metrics["one_day_naive_mae"]}
    if not await training_is_approved(org_id, "capacity_forecaster", active):
        return {"trained": False, "reason": "training_permission_inactive"}
    registration = await register_trained_artifact_detailed(
        org_id,
        name=CATALOG_MODEL_NAMES["capacity_forecaster"],
        model_type=ModelType.REGRESSOR,
        base_model="capacity_forecaster",
        artifact=forecaster.save(),
        metrics=metrics,
    )
    return {**registration_summary(registration), "training_examples": len(series)}


async def sync_retrieval_ranker_examples(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Mirror rag_chunk_outcomes into retrieval_ranker_examples for admin metrics parity."""
    active = settings or get_settings()
    db = client or get_supabase_client(active)
    rag_count = await count_training_examples(org_id, db)
    synced = 0
    try:
        rows = (
            db.table("rag_chunk_outcomes")
            .select("chunk_id, message_id, outcome_helpful, recorded_at")
            .eq("org_id", org_id)
            .not_.is_("outcome_helpful", "null")
            .order("recorded_at", desc=True)
            .limit(500)
            .execute()
            .data
            or []
        )
        for row in rows:
            label = 1 if row.get("outcome_helpful") else 0
            payload = {
                "id": str(uuid4()),
                "org_id": org_id,
                "chunk_id": row.get("chunk_id"),
                "message_id": row.get("message_id"),
                "query_text": str(row.get("message_id") or row.get("chunk_id") or ""),
                "relevance_label": label,
                "created_at": row.get("recorded_at") or datetime.now(timezone.utc).isoformat(),
            }
            try:
                db.table("retrieval_ranker_examples").upsert(payload, on_conflict="org_id,chunk_id,message_id").execute()
                synced += 1
            except Exception:  # noqa: BLE001
                try:
                    db.table("retrieval_ranker_examples").insert(payload).execute()
                    synced += 1
                except Exception:  # noqa: BLE001
                    continue
    except Exception:  # noqa: BLE001
        return {"example_count": rag_count, "synced_rows": 0, "source": "rag_chunk_outcomes_only"}
    return {
        "example_count": max(rag_count, synced),
        "synced_rows": synced,
        "rag_chunk_outcomes": rag_count,
        "source": "rag_chunk_outcomes",
    }


async def train_causal_impact_analyzer(
    org_id: str,
    *,
    settings: Settings | None = None,
) -> dict[str, Any]:
    from app.ml.causal_analysis import CausalImpactAnalyzer

    active = settings or get_settings()
    analyzer = CausalImpactAnalyzer()
    structured = await analyzer.predict_structured(org_id=org_id, metric_name="deal_amount", settings=active)
    if structured.get("status") != "ok":
        return {"trained": False, **structured}
    # An observational estimate is not a trained predictor or held-out accuracy.
    # Never register a rendered dictionary as a loadable model artifact.
    return {"trained": False, "reason": "on_demand_observational_estimator", **structured}


from app.ml.advanced_training import train_world_model, train_agentic_planning, train_graph_neural_network, train_self_supervised_embeddings, train_meta_learning


from app.ml.domain_llm import enqueue_domain_training

TRAINING_DISPATCH: dict[str, Any] = {
    "domain_specific_llm": enqueue_domain_training,
    "meta_learning": train_meta_learning,
    "graph_neural_network": train_graph_neural_network,
    "self_supervised_embeddings": train_self_supervised_embeddings,
    "world_model": train_world_model,
    "agentic_planning": train_agentic_planning,
    "intent_classifier": train_v2_intent_classifier,
    "query_clusterer": train_v3_query_clusterer,
    "memory_promotion_scorer": train_v4_memory_promotion_scorer,
    "retrieval_ranker": train_v5_retrieval_ranker,
    "retrieval_memory_learner": train_retrieval_memory_learner,
    "workflow_anomaly_detector": train_workflow_anomaly_detector,
    "workflow_duration_forecaster": train_workflow_duration_forecaster,
    "workflow_success_predictor": train_workflow_success_predictor,
    "revenue_forecaster": train_revenue_forecaster,
    "churn_risk_scorer": train_churn_risk_scorer,
    "cf_matrix_factorizer": train_cf_matrix_factorizer,
    "sla_breach_predictor": train_sla_breach_predictor,
    "deal_loss_scorer": train_deal_loss_scorer,
    "capacity_forecaster": train_capacity_forecaster,
    "causal_impact_analyzer": train_causal_impact_analyzer,
}


async def train_catalog_model(
    org_id: str,
    model_name: str,
    *,
    settings: Settings | None = None,
) -> dict[str, Any]:
    trainer = TRAINING_DISPATCH.get(model_name)
    if trainer is None:
        raise ValueError(f"No training pipeline registered for {model_name}")
    active = settings or get_settings()
    from app.ml.automatic_training import CONSENT_MANAGED_MODELS
    from app.ml.training_consent import training_is_approved
    if model_name in CONSENT_MANAGED_MODELS and not await training_is_approved(org_id, model_name, active):
        return {"model_name": model_name, "org_id": org_id, "trained": False, "reason": "training_consent_required"}
    result = await trainer(org_id, settings=active)
    return {"model_name": model_name, "org_id": org_id, **result}
