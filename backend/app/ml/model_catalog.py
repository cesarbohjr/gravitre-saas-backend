"""Gravitre ML model catalog — all 14+ model types with honest status."""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any, Callable

from app.config import Settings, get_settings
from app.core.io_pool import run_io
from app.core.logging import get_logger
from app.ml.active_learning import ActiveLearningCoordinator
from app.ml.anomaly import AnomalyDetector
from app.ml.base import ModelStatus
from app.ml.causal_analysis import CausalImpactAnalyzer
from app.ml.churn_scoring import ChurnRiskScorer
from app.ml.cf_matrix_factorization import CfMatrixFactorizer
from app.ml.classifiers import IntentClassifier
from app.ml.clustering import QueryClusterer
from app.ml.domain_llm import DomainSpecificLLMRouter
from app.ml.federated_learning import FederatedLearningCoordinator
from app.ml.forecasting import WorkflowForecaster, WorkflowSuccessPredictor
from app.ml.generative_models import DiffusionModelConnector
from app.ml.graph_models import GraphNeuralNetworkScorer
from app.ml.learning_to_rank import RetrievalRanker
from app.ml.memory_promotion_scorer import MemoryPromotionScorer
from app.ml.meta_learning import MetaLearningAdaptor
from app.ml.multimodal_models import MultimodalRouter
from app.ml.neuro_symbolic import NeuroSymbolicReasoningEngine
from app.ml.planning_models import AgentPlanningModel
from app.ml.predictive_ops_models import CapacityForecaster, DealLossScorer, SlaBreachPredictor
from app.ml.retrieval_learning import RetrievalMemoryLearner
from app.ml.revenue_forecasting import RevenueForecaster
from app.ml.self_supervised import SelfSupervisedEmbeddingLearner
from app.ml.world_models import WorldModelScaffold
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)

GRAVITRE_ML_CATALOG: dict[str, dict[str, Any]] = {
    "intent_classifier": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["query_routing", "department_detection"],
        "min_data": "50 labeled queries",
        "fallback": "rule_based_classify_query",
        "advisory_only": False,
    },
    "workflow_anomaly_detector": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["bottleneck_detection"],
        "min_data": "30 workflow runs",
        "fallback": "threshold_based_detection",
        "advisory_only": True,
    },
    "workflow_duration_forecaster": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["performance_planning"],
        "min_data": "30 workflow runs",
        "fallback": "historical_average",
        "advisory_only": True,
    },
    "workflow_success_predictor": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["risk_identification"],
        "min_data": "30 workflow runs",
        "fallback": "historical_success_rate",
        "advisory_only": True,
    },
    "retrieval_ranker": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["rag_quality_improvement"],
        "min_data": "100 evaluated responses",
        "fallback": "fixed_reliability_weight",
        "advisory_only": False,
    },
    "query_clusterer": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["knowledge_gap_detection"],
        "min_data": "40 distinct queries",
        "fallback": "no_clustering",
        "advisory_only": False,
    },
    "memory_promotion_scorer": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["memory_promotion_prioritization"],
        "min_data": "15 resolved promotion candidates",
        "fallback": "rule_based_promotion_thresholds",
        "advisory_only": True,
    },
    "retrieval_memory_learner": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["unified_retrieval_quality"],
        "note": "Unified interface over v3/v4/v5/v7",
        "advisory_only": False,
    },
    "revenue_forecaster": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["revenue_forecasting"],
        "activation": "14+ revenue data points from CRM/finance connectors",
        "fallback": "insufficient_data_response",
        "advisory_only": True,
    },
    "churn_risk_scorer": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["customer_risk_scoring"],
        "activation": "30+ labeled churn_customer_signal rows (FEATURE_KEYS + cancel/non_renew/closed_lost)",
        "fallback": "rule_based_risk_signals",
        "advisory_only": True,
    },
    "cf_matrix_factorizer": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["recommendation_soft_rank"],
        "activation": "50+ scored interactions / 30d with ≥2 actors and ≥3 items",
        "fallback": "item_affinity_soft_rank",
        "advisory_only": True,
    },
    "sla_breach_predictor": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["support_sla_breach_risk"],
        "activation": "60+ explicitly bound labeled ticket feature records for sla_breached (1=breached), with pre-outcome timestamps and temporal validation",
        "fallback": "support_backlog correlational detector",
        "advisory_only": True,
    },
    "deal_loss_scorer": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["deal_loss_probability"],
        "activation": "25+ explicitly bound labeled deal feature records for deal_lost (1=lost), with pre-outcome timestamps and temporal validation",
        "fallback": "stalled_deal correlational detector",
        "advisory_only": True,
    },
    "capacity_forecaster": {
        "status": ModelStatus.TRAINED,
        "use_cases": ["support_capacity_forecasting"],
        "activation": "21+ consecutive completed UTC days of organization-level ticket volume, ending yesterday; same-org nonconflicting observations; temporal evaluation against naive baseline",
        "fallback": "business_digital_twin support_capacity domain",
        "advisory_only": True,
    },
    "causal_impact_analyzer": {
        "status": ModelStatus.PLANNED,
        "use_cases": ["causal_business_impact"],
        "activation": "30+ measured before/after observation pairs for one metric; observational, not causal proof",
        "fallback": "correlation_with_disclosure",
        "advisory_only": True,
    },
    "graph_neural_network": {
        "status": ModelStatus.PLANNED,
        "use_cases": ["relationship_scoring"],
        "activation": "100+ provenance-bearing, human-labeled graph examples bound to an organization model; disjoint temporal holdout must beat prior baseline",
        "fallback": "postgres_confidence_traversal",
        "advisory_only": False,
    },
    "multimodal_router": {
        "status": ModelStatus.PLANNED,
        "use_cases": ["image_document_processing"],
        "activation": "model_router vision tier (partially active)",
        "advisory_only": False,
    },
    "active_learning": {
        "status": ModelStatus.PLANNED,
        "use_cases": ["label_prioritization"],
        "activation": "uncertainty sampling over InferenceService distributions",
        "advisory_only": False,
    },
    "meta_learning": {
        "status": ModelStatus.PLANNED,
        "activation": "20+ explicitly labeled organization-local task episodes, disjoint task holdout, and improvement over support-only adaptation; cross-organization transfer is unsupported",
        "advisory_only": False,
    },
    "neuro_symbolic": {
        "status": ModelStatus.PLANNED,
        "note": "LLM + structured rules injection is current equivalent",
        "advisory_only": False,
    },
    "agentic_planning": {
        "status": ModelStatus.PLANNED,
        "activation": "100+ measured deal_amount action outcomes with both outcome classes in temporal training and holdout windows",
        "advisory_only": True,
    },
    "world_model": {
        "status": ModelStatus.PLANNED,
        "activation": "500+ measured deal_amount transitions spanning 180+ days; must beat a temporal holdout baseline",
        "advisory_only": True,
    },
    "domain_specific_llm": {
        "status": ModelStatus.PLANNED,
        "activation": "1000+ examples per dept, FineTunedLLM pipeline",
        "advisory_only": False,
    },
    "federated_learning": {
        "status": ModelStatus.DISABLED,
        "activation": "Legal review, consent mechanism, Flower framework, 100+ participating orgs",
        "advisory_only": False,
    },
    "diffusion_model": {
        "status": ModelStatus.PLANNED,
        "activation": "Image generation provider via ToolRegistry connector",
        "advisory_only": False,
    },
    "self_supervised_embeddings": {
        "status": ModelStatus.PLANNED,
        "note": "100+ distinct org-local documents for latent semantic embeddings; independent retrieval-quality validation required before promotion",
        "advisory_only": False,
    },
}

_MODEL_CLASS_MAP: dict[str, Callable[[], Any]] = {
    "intent_classifier": IntentClassifier,
    "workflow_anomaly_detector": AnomalyDetector,
    "workflow_duration_forecaster": WorkflowForecaster,
    "workflow_success_predictor": WorkflowSuccessPredictor,
    "retrieval_ranker": RetrievalRanker,
    "query_clusterer": QueryClusterer,
    "memory_promotion_scorer": MemoryPromotionScorer,
    "retrieval_memory_learner": RetrievalMemoryLearner,
    "revenue_forecaster": RevenueForecaster,
    "churn_risk_scorer": ChurnRiskScorer,
    "cf_matrix_factorizer": CfMatrixFactorizer,
    "sla_breach_predictor": SlaBreachPredictor,
    "deal_loss_scorer": DealLossScorer,
    "capacity_forecaster": CapacityForecaster,
    "causal_impact_analyzer": CausalImpactAnalyzer,
    "graph_neural_network": GraphNeuralNetworkScorer,
    "multimodal_router": MultimodalRouter,
    "active_learning": ActiveLearningCoordinator,
    "meta_learning": MetaLearningAdaptor,
    "neuro_symbolic": NeuroSymbolicReasoningEngine,
    "agentic_planning": AgentPlanningModel,
    "world_model": WorldModelScaffold,
    "domain_specific_llm": DomainSpecificLLMRouter,
    "federated_learning": FederatedLearningCoordinator,
    "diffusion_model": DiffusionModelConnector,
    "self_supervised_embeddings": SelfSupervisedEmbeddingLearner,
}


# Implementation availability is separate from the legacy catalog designation.
# Advanced entries remain admin-only even after an implementation is available.
IMPLEMENTED_ADVANCED_MODELS = frozenset({
    "federated_learning", "active_learning", "neuro_symbolic", "causal_impact_analyzer", "multimodal_router", "diffusion_model", "domain_specific_llm",
    "agentic_planning", "world_model", "self_supervised_embeddings", "graph_neural_network", "meta_learning",
})
ARTIFACT_ADVANCED_MODELS = frozenset({"agentic_planning", "world_model", "self_supervised_embeddings", "graph_neural_network", "meta_learning", "domain_specific_llm"})


def get_catalog() -> dict[str, dict[str, Any]]:
    catalog: dict[str, dict[str, Any]] = {}
    for name, meta in GRAVITRE_ML_CATALOG.items():
        entry = dict(meta)
        status = entry.get("status")
        if isinstance(status, ModelStatus):
            entry["status"] = status.value
        catalog[name] = entry
    return catalog


def get_model_instance(model_name: str) -> Any:
    factory = _MODEL_CLASS_MAP.get(model_name)
    if not factory:
        raise ValueError(f"Unknown catalog model: {model_name}")
    return factory()


def _count_org_data_points(org_id: str, model_name: str, settings: Settings) -> dict[str, Any]:
    meta = GRAVITRE_ML_CATALOG[model_name]
    activation = meta.get("activation") or meta.get("min_data") or ""
    counts: dict[str, int] = {}

    try:
        client = get_supabase_client(settings)
    except Exception as exc:  # noqa: BLE001
        logger.debug("_count_org_data_points client init failed model=%s error=%s", model_name, exc)
        return {"activation_requirement": activation, "data_counts": counts}

    try:
        if model_name in {"workflow_anomaly_detector", "workflow_duration_forecaster", "workflow_success_predictor"}:
            rows = client.table("workflow_runs").select("id", count="exact").eq("org_id", org_id).execute()
            counts["workflow_runs"] = int(rows.count or 0)
        elif model_name == "intent_classifier":
            rows = client.table("user_query_patterns").select("id", count="exact").eq("org_id", org_id).execute()
            counts["logged_queries"] = int(rows.count or 0)
        elif model_name == "query_clusterer":
            rows = client.table("user_query_patterns").select("id", count="exact").eq("org_id", org_id).execute()
            counts["logged_queries"] = int(rows.count or 0)
        elif model_name == "retrieval_ranker":
            rows = (
                client.table("rag_chunk_outcomes")
                .select("id", count="exact")
                .eq("org_id", org_id)
                .not_.is_("outcome_helpful", "null")
                .execute()
            )
            counts["scored_chunks"] = int(rows.count or 0)
        elif model_name == "memory_promotion_scorer":
            rows = (
                client.table("memory_promotion_candidates")
                .select("id", count="exact")
                .eq("org_id", org_id)
                .in_("status", ["approved", "auto_promoted", "written", "rejected", "rolled_back", "expired"])
                .execute()
            )
            counts["resolved_candidates"] = int(rows.count or 0)
        elif model_name == "revenue_forecaster":
            rows = (
                client.table("agent_action_outcomes")
                .select("id", count="exact")
                .eq("org_id", org_id)
                .execute()
            )
            counts["outcome_rows"] = int(rows.count or 0)
        elif model_name == "churn_risk_scorer":
            from app.ml.churn_feature_ingest import count_labeled_churn_examples

            labeled = count_labeled_churn_examples(client, org_id)
            counts["labeled_churn_examples"] = labeled
            counts["outcome_rows"] = labeled  # backward-compatible key; strict = labeled only
        elif model_name == "cf_matrix_factorizer":
            from app.ml.cf_interaction_ingest import matrix_factorization_gate_status

            gate = matrix_factorization_gate_status(client, org_id)
            counts["scored_interactions_30d"] = int(gate.get("current") or 0)
            counts["cf_actors"] = int(gate.get("actors") or 0)
            counts["cf_items"] = int(gate.get("items") or 0)
        elif model_name in {"sla_breach_predictor", "deal_loss_scorer", "graph_neural_network", "meta_learning", "self_supervised_embeddings"}:
            from app.ml.bound_training_data import collect_bound_records
            records = collect_bound_records(org_id, model_name, settings, include_inputs=False)
            counts["provenance_bearing_bound_candidates"] = len(records)
            activation = {"min_bound_records": {"sla_breach_predictor": 60, "deal_loss_scorer": 25, "meta_learning": 20}.get(model_name, 100)}
        elif model_name == "capacity_forecaster":
            from app.ml.capacity_series import load_daily_capacity_series
            from app.ml.training_consent import load_training_consents, consent_is_approved
            activation = {"consecutive_daily_observations": 21}
            if consent_is_approved(load_training_consents(org_id, settings), model_name):
                counts["capacity_observations"] = len(load_daily_capacity_series(client, org_id))


    except Exception as exc:  # noqa: BLE001
        logger.debug(
            "_count_org_data_points query failed model=%s org_id=%s error=%s",
            model_name,
            org_id,
            exc,
        )

    return {"activation_requirement": activation, "data_counts": counts}


async def get_org_model_status(org_id: str, model_name: str, *, settings: Settings | None = None) -> dict[str, Any]:
    """Org status for catalog models.

    Module C / STA-331: ``catalog_status`` is capability metadata only.
    ``runtime_status`` / ``live_inference_path`` / ``artifact_loaded`` reflect
    whether a real deployed artifact exists for this org — never invent TRAINED
    from the static catalog alone.
    """
    active = settings or get_settings()
    if model_name not in GRAVITRE_ML_CATALOG:
        raise ValueError(f"Unknown catalog model: {model_name}")
    meta = GRAVITRE_ML_CATALOG[model_name]
    status = meta["status"]
    fallback = meta.get("fallback") or "heuristic"
    payload: dict[str, Any] = {
        "model_name": model_name,
        "catalog_status": status.value,
        "advisory_only": bool(meta.get("advisory_only", False)),
        "use_cases": meta.get("use_cases", []),
        "activation": meta.get("activation") or meta.get("min_data") or meta.get("note"),
        "fallback": fallback,
        "artifact_loaded": False,
        "live_inference_path": "heuristic" if status == ModelStatus.TRAINED else status.value,
        "runtime_status": "heuristic" if status == ModelStatus.TRAINED else status.value,
    }
    if model_name == "capacity_forecaster":
        from app.ml.training_consent import training_is_approved
        if not await training_is_approved(org_id, model_name, active):
            payload.update({"runtime_status":"dormant","live_inference_path":"training_permission_inactive",
                            "reason":"training_permission_inactive"})
            return payload
    if status == ModelStatus.TRAINED or model_name in ARTIFACT_ADVANCED_MODELS:
        payload.update(await run_io(_count_org_data_points, org_id, model_name, active))
        data_counts = payload.get("data_counts") if isinstance(payload.get("data_counts"), dict) else {}
        # Prefer registry deployed artifact over catalog label.
        try:
            from app.ml.intelligence_training import CATALOG_MODEL_NAMES
            from app.ml.registry import get_model_registry

            registry_name = CATALOG_MODEL_NAMES.get("retrieval_ranker" if model_name == "retrieval_memory_learner" else model_name, model_name)
            registry = get_model_registry()
            models = await registry.list_models(org_id=org_id)
            match = next(
                (m for m in models if m.name == registry_name and m.deployed_version),
                None,
            )
            if match:
                # A registry pointer is deployment metadata, not evidence that
                # the artifact is readable or compatible with this runtime.
                payload["deployed_version"] = match.deployed_version
                payload["deployed_model_id"] = str(match.id)
                artifact = await registry.load_model_artifact(match.id, match.deployed_version)
                instance = get_model_instance(model_name)
                instance.load(artifact)
                payload["artifact_loaded"] = True
                payload["live_inference_path"] = "loaded_model_artifact"
                payload["runtime_status"] = "trained"
                payload["deployed_version"] = match.deployed_version
            else:
                # Data gate vs pure heuristic fallback when no artifact is deployed.
                activation = payload.get("activation_requirement") or {}
                required = 0
                if isinstance(activation, dict):
                    for value in activation.values():
                        try:
                            required = max(required, int(value))
                        except (TypeError, ValueError):
                            continue
                current = 0
                if isinstance(data_counts, dict):
                    for value in data_counts.values():
                        try:
                            current = max(current, int(value))
                        except (TypeError, ValueError):
                            continue
                if required and current < required:
                    payload["live_inference_path"] = "data_gate"
                    payload["runtime_status"] = "data_gate"
                else:
                    payload["live_inference_path"] = str(fallback)
                    payload["runtime_status"] = "heuristic"
        except Exception as exc:  # noqa: BLE001
            logger.debug(
                "org_model_runtime_status_failed model=%s org_id=%s error=%s",
                model_name,
                org_id,
                exc,
            )
            payload["live_inference_path"] = str(fallback)
            payload["runtime_status"] = "heuristic"
            if payload.get("deployed_version"):
                payload["artifact_load_failed"] = True
    elif status == ModelStatus.PLANNED and model_name in {
        "sla_breach_predictor",
        "deal_loss_scorer",
        "capacity_forecaster",
    }:
        payload.update(_count_org_data_points(org_id, model_name, active))
    return payload


def model_inventory_definition(model_name: str) -> dict[str, Any]:
    """Product exposure and supported controls, independent of catalog TRAINED."""
    from app.ml.intelligence_training import TRAINING_DISPATCH
    from app.ml.automatic_training import CONSENT_MANAGED_MODELS

    meta = GRAVITRE_ML_CATALOG.get(model_name)
    if meta is None:
        raise ValueError(f"Unknown catalog model: {model_name}")
    operational = meta["status"] == ModelStatus.TRAINED
    supported = operational and model_name in TRAINING_DISPATCH
    return {
        "id": model_name,
        "label": str((meta.get("use_cases") or [model_name])[0]).replace("_", " ").capitalize(),
        "capabilities": meta.get("use_cases") or [],
        "visibility": "operational" if operational else "admin_technical",
        "manual_training_supported": supported,
        "implementation_status": "implemented" if operational or model_name in IMPLEMENTED_ADVANCED_MODELS else "scaffolded",
        "activation_mode": "automatic_after_consent" if model_name in CONSENT_MANAGED_MODELS else
            "governed_provider_tool" if model_name in {"multimodal_router", "diffusion_model"} else
            "on_demand" if model_name in {"active_learning", "neuro_symbolic", "causal_impact_analyzer"} else "unavailable",
        "automatic_training_supported": model_name in CONSENT_MANAGED_MODELS,
        "customer_activation_control": False,
        "composition_of": ["retrieval_ranker", "query_clusterer", "memory_promotion_scorer"] if model_name == "retrieval_memory_learner" else [],
        "training_unavailable_reason": (
            None if supported else "automatic_training_only" if model_name in CONSENT_MANAGED_MODELS else
            "on_demand_only" if model_name in IMPLEMENTED_ADVANCED_MODELS else "not_implemented"
        ),
        "data_requirement": meta.get("min_data") or meta.get("activation") or meta.get("note"),
    }


def require_supported_manual_training(model_name: str) -> None:
    definition = model_inventory_definition(model_name)
    if not definition["manual_training_supported"]:
        raise ValueError(f"Manual training unavailable: {definition['training_unavailable_reason']}")


async def build_ml_catalog_dashboard(
    org_id: str, *, settings: Settings | None = None, include_advanced: bool = False,
) -> dict[str, Any]:
    """Return catalog + per-org training status for Intelligence Center and admin surfaces."""
    active = settings or get_settings()
    catalog = get_catalog()
    definitions = {name: model_inventory_definition(name) for name in catalog}
    if not include_advanced:
        catalog = {name: meta for name, meta in catalog.items()
                   if definitions[name]["visibility"] == "operational"}
    org_status: dict[str, Any] = {}
    for name, meta in catalog.items():
        try:
            org_status[name] = await get_org_model_status(org_id, name, settings=active)
        except Exception as exc:  # noqa: BLE001
            logger.debug("org_model_status_skipped name=%s org_id=%s error=%s", name, org_id, exc)
    try:
        from app.services.strategy_performance_ledger import get_strategy_performance_ledger

        outcome_scores = await get_strategy_performance_ledger(active).load_model_outcome_scores(org_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("load_model_outcome_scores failed org_id=%s error=%s", org_id, exc)
        outcome_scores = {}
    from app.ml.inference_evidence import recent_execution_evidence
    try:
        recent_executions = await recent_execution_evidence(org_id, active)
    except Exception:
        recent_executions = {}
    inventory = {}
    for name in catalog:
        runtime = org_status.get(name) or {}
        loaded = runtime.get("artifact_loaded") is True
        inventory[name] = {
            **definitions[name],
            "artifact_readiness": "loaded" if loaded else "not_loaded" if runtime else "not_verified",
            "inference_health": "not_verified",
            "recent_execution_evidence": recent_executions.get(name) if (
                loaded and recent_executions.get(name, {}).get("model_id") == runtime.get("deployed_model_id")
                and recent_executions.get(name, {}).get("version") == runtime.get("deployed_version")
            ) else None,
            "runtime_status": runtime.get("runtime_status") or "not_verified",
            "activation_state": "artifact_loaded" if loaded else "dormant",
            "activation_note": "Automatic evaluation does not bypass consent, data validation, infrastructure, or promotion gates.",
            "fallback": runtime.get("fallback") or catalog[name].get("fallback"),
            "data_eligibility": {
                "status": "requires_training_validation" if (definitions[name]["manual_training_supported"]
                    or definitions[name]["automatic_training_supported"]) else "unavailable",
                "observed_counts": runtime.get("data_counts") or {},
                "note": "Observed row counts are not proof of eligible labels or training readiness.",
            },
            "verified_outcomes_count": None,
            "outcome_evidence_status": "not_verified",
        }
    from app.services.adaptive_learning_service import get_adaptive_learning_service

    try:
        enabled = await get_adaptive_learning_service(active).is_enabled_for_org(org_id)
    except Exception:  # noqa: BLE001
        enabled = None
    return {
        "catalog": catalog, "orgTrainingStatus": org_status,
        "outcomeScores": {name: value for name, value in outcome_scores.items() if name in catalog},
        "inventory": inventory,
        "learningCapabilities": [row for row in inventory.values() if row["visibility"] == "operational"],
        "learningActivity": {"enabled": enabled, "activity_status": "not_verified",
                             "note": "This is the adaptive-learning setting, not proof of active learning or improved outcomes."},
    }


async def load_org_trained_catalog_model(
    org_id: str,
    model_name: str,
    *,
    settings: Settings | None = None,
) -> Any:
    """Return catalog instance with org artifact loaded when deployed."""
    from app.ml.intelligence_training import CATALOG_MODEL_NAMES
    from app.ml.registry import get_model_registry

    active = settings or get_settings()
    instance = get_model_instance(model_name)
    from app.ml.automatic_training import CONSENT_MANAGED_MODELS
    from app.ml.training_consent import training_is_approved
    if model_name in CONSENT_MANAGED_MODELS and not await training_is_approved(org_id, model_name, active):
        return instance
    if model_name == "retrieval_memory_learner" and not await training_is_approved(org_id, "retrieval_ranker", active):
        return instance
    registry_name = CATALOG_MODEL_NAMES.get("retrieval_ranker" if model_name == "retrieval_memory_learner" else model_name, model_name)
    try:
        registry = get_model_registry()
        models = await registry.list_models(org_id=org_id)
        match = next((m for m in models if m.name == registry_name and m.deployed_version), None)
        if match:
            artifact = await registry.load_model_artifact(match.id, match.deployed_version)
            instance.load(artifact)
            if model_name in {"retrieval_ranker", "retrieval_memory_learner"}:
                from app.ml.federated_adoption import artifact_permission
                if not await artifact_permission(org_id, instance, active):
                    return get_model_instance(model_name)
            # Which registry version produced this instance, for outcome labeling.
            instance.registry_ref = {"model_id": str(match.id), "version": int(match.deployed_version)}
    except Exception:  # noqa: BLE001
        pass
    return instance


async def train_ml_model_for_org(org_id: str, model_name: str, *, settings: Settings | None = None) -> dict[str, Any]:
    active = settings or get_settings()
    if model_name not in GRAVITRE_ML_CATALOG:
        raise ValueError(f"Unknown catalog model: {model_name}")
    meta = GRAVITRE_ML_CATALOG[model_name]
    if meta["status"] != ModelStatus.TRAINED:
        raise ValueError(f"{model_name} is {meta['status'].value}; training not available")
    require_supported_manual_training(model_name)

    start = time.perf_counter()

    if model_name in {"graph_neural_network", "multimodal_router"}:
        instance = get_model_instance(model_name)
        structured = await instance.predict_structured()
        return {"trained": False, "result": structured}

    from app.ml.intelligence_training import TRAINING_DISPATCH, train_catalog_model

    if model_name not in TRAINING_DISPATCH:
        raise ValueError(f"No training pipeline for {model_name}")

    result = await train_catalog_model(org_id, model_name, settings=active)
    used_fallback = not result.get("trained", False)
    latency_ms = int((time.perf_counter() - start) * 1000)
    await _log_ml_prediction(active, org_id, model_name, meta["status"].value, latency_ms, used_fallback)
    return {**result, "latency_ms": latency_ms}


async def _log_ml_prediction(
    settings: Settings,
    org_id: str,
    model_name: str,
    model_status: str,
    latency_ms: int,
    used_fallback: bool,
) -> None:
    try:
        from app.services.clickhouse_service import get_clickhouse_service

        ch = get_clickhouse_service()
        if not ch.is_available():
            return
        await ch.insert_events(
            "gravitre.ml_predictions",
            [
                {
                    "org_id": org_id,
                    "model_name": model_name,
                    "model_status": model_status,
                    "confidence": 0.0,
                    "latency_ms": latency_ms,
                    "used_fallback": used_fallback,
                    "created_at": datetime.now(timezone.utc),
                }
            ],
        )
    except Exception:  # noqa: BLE001
        return


async def infer_catalog_capability(
    org_id: str, model_name: str, inputs: dict[str, Any], *, settings: Settings | None = None, source: str = "internal",
) -> dict[str, Any]:
    """Shared internal inference boundary; never interprets catalog TRAINED as readiness.

    Callers supply org-authorized inputs, not another org id from a payload.
    A capability output is advisory and cannot grant tool authorization.
    """
    if not org_id or not org_id.strip():
        raise ValueError("org_id required")
    if model_name not in GRAVITRE_ML_CATALOG:
        raise ValueError(f"Unknown catalog model: {model_name}")
    if not isinstance(inputs, dict):
        raise ValueError("Structured model inputs required")
    if model_name not in IMPLEMENTED_ADVANCED_MODELS:
        rows = inputs.get("inputs")
        if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
            return {"status": "dormant", "model": model_name, "reason": "one_to_100_real_input_rows_required",
                    "used_fallback": True, "advisory_only": True}
    if model_name in {"multimodal_router", "diffusion_model", "domain_specific_llm"}:
        # Provider side effects never run speculatively through the bounded
        # intelligence-enrichment hook. The tool path owns durable identity.
        return {"status": "dormant", "model": model_name, "reason": "governed_media_tool_required",
                "used_fallback": True, "advisory_only": True}
    # Scope and runtime dependencies must come from the caller's authenticated
    # context, never from model inputs or stored user payloads.
    args = {key: value for key, value in inputs.items() if key not in {"org_id", "settings"}}
    from app.ml.automatic_training import CONSENT_MANAGED_MODELS
    from app.ml.training_consent import training_is_approved
    if model_name in CONSENT_MANAGED_MODELS and not await training_is_approved(org_id, model_name, settings or get_settings()):
        return {"status": "dormant", "model": model_name, "reason": "training_permission_inactive",
                "used_fallback": True, "advisory_only": True}

    if model_name in {"active_learning", "neuro_symbolic", "causal_impact_analyzer"}:
        instance = get_model_instance(model_name)
    else:
        instance = await load_org_trained_catalog_model(org_id, model_name, settings=settings)
        if not getattr(instance, "registry_ref", None):
            return {"status": "dormant", "model": model_name, "reason": "validated_deployed_artifact_required",
                    "used_fallback": True, "advisory_only": True}
    import asyncio
    from app.ml.inference_validation import normalize_inference_result, validate_inference_result
    start = time.perf_counter()
    try:
        if model_name == "intent_classifier":
            predictions, probabilities = await asyncio.wait_for(instance.predict_text(args.get("inputs"), return_probabilities=True), timeout=1.5)
            result = {"status": "ok", "predictions": predictions, "probabilities": probabilities}
        elif model_name in IMPLEMENTED_ADVANCED_MODELS:
            result = await asyncio.wait_for(instance.predict_structured(org_id=org_id, settings=settings or get_settings(), **args), timeout=1.5)
        else:
            predictions, probabilities = await asyncio.wait_for(instance.predict(args.get("inputs"), org_id=org_id, return_probabilities=True), timeout=1.5)
            result = {"status": "ok", "predictions": predictions, "probabilities": probabilities}
        result = normalize_inference_result(result)
        validate_inference_result(result)
    except Exception as exc:  # Provider/runtime failures must not break other capabilities.
        logger.warning("catalog_inference_refused org_id=%s model=%s error_type=%s", org_id, model_name, type(exc).__name__)
        return {"status": "dormant", "model": model_name, "reason": "inference_inputs_or_runtime_unavailable",
                "used_fallback": True, "advisory_only": True}
    from app.ml.inference_evidence import record_execution
    latency = int((time.perf_counter()-start)*1000)
    execution_evidence = None
    if result.get("status") == "ok":
        execution_evidence = await record_execution(org_id, model_name, getattr(instance, "registry_ref", None), latency, source)
    return {**result, "execution_evidence": execution_evidence, "model": model_name, "latency_ms": latency,
            "used_fallback": result.get("status") != "ok", "advisory_only": True,
            "registry_ref": getattr(instance, "registry_ref", None)}
