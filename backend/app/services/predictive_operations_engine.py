"""Unified predictive operations organized by domain packs."""
from __future__ import annotations

import asyncio
from typing import Any

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.ml.base import ModelStatus
from app.ml.model_catalog import GRAVITRE_ML_CATALOG, get_model_instance, get_org_model_status
from app.services.optimization_suggestion_service import get_optimization_suggestion_service

logger = get_logger(__name__)

SCOPE_NOTE = (
    "PredictiveOperationsEngine routes to GRAVITRE_ML_CATALOG via catalog status checks. "
    "Never builds parallel model infrastructure. All outputs are advisory_only."
)


class ModelNotTrainedError(Exception):
    """Raised when org has not trained a catalog model."""


class ModelPlannedError(Exception):
    """Raised when catalog model is planned/disabled."""


class PredictiveOperationsEngine:
    """
    Unified access to predictive capabilities organized by domain.
    Routes to GRAVITRE_ML_CATALOG — never builds parallel model infrastructure.
    """

    DOMAIN_PREDICTION_PACKS = {
        "sales": [
            "churn_risk_scorer",
            "revenue_forecaster",
            "workflow_success_predictor",
            "deal_loss_scorer",
        ],
        "support": [
            "churn_risk_scorer",
            "workflow_anomaly_detector",
            "sla_breach_predictor",
            "capacity_forecaster",
        ],
        "operations": [
            "workflow_duration_forecaster",
            "workflow_anomaly_detector",
            "workflow_success_predictor",
            "capacity_forecaster",
        ],
        "finance": ["revenue_forecaster"],
        "marketing": [
            "churn_risk_scorer",
            "revenue_forecaster",
        ],
        "customer_success": [
            "churn_risk_scorer",
            "sla_breach_predictor",
        ],
    }

    RISK_THRESHOLD = 0.65

    # Models that score ONE entity from its feature row (customer / ticket /
    # deal). The domain-pack path has no entity features to give them, and
    # calling predict_structured() without features scores an all-zero vector,
    # which is not a prediction about anything. Those models are skipped here
    # with reason ``no_features``; per-entity scoring lives in their own
    # surfaces (e.g. churn_advisory_service).
    PER_ENTITY_FEATURE_MODELS = frozenset(
        {"churn_risk_scorer", "sla_breach_predictor", "deal_loss_scorer"}
    )

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def _predict_model(self, org_id: str, model_name: str) -> dict[str, Any]:
        if model_name not in GRAVITRE_ML_CATALOG:
            return {"status": "planned", "model": model_name, "advisory_only": True}
        meta = GRAVITRE_ML_CATALOG[model_name]
        status = meta["status"]
        if status == ModelStatus.DISABLED:
            raise ModelPlannedError(model_name)
        if status == ModelStatus.PLANNED:
            instance = get_model_instance(model_name)
            structured = await instance.predict_structured(org_id=org_id, settings=self.settings)
            return {
                "status": "planned",
                "model": model_name,
                "reason": structured.get("reason"),
                "data_gate": structured.get("data_gate"),
                "fallback": structured.get("fallback"),
                "advisory_only": True,
                "scope_note": SCOPE_NOTE,
            }

        if model_name in {"workflow_anomaly_detector", "workflow_duration_forecaster", "workflow_success_predictor"}:
            return await self._predict_workflow_runs(org_id, model_name)

        payload = await get_org_model_status(org_id, model_name, settings=self.settings)
        if payload.get("runtime_status") == "dormant":
            return {"status":"dormant","model":model_name,"reason":"training_permission_inactive","advisory_only":True}
        if payload.get("catalog_status") != ModelStatus.TRAINED.value:
            raise ModelNotTrainedError(model_name)

        from app.ml.model_catalog import load_org_trained_catalog_model

        instance = await load_org_trained_catalog_model(org_id, model_name, settings=self.settings)
        if model_name in self.PER_ENTITY_FEATURE_MODELS:
            if getattr(instance, "_model", None) is None:
                raise ModelNotTrainedError(model_name)
            return {
                "status": "not_available",
                "model": model_name,
                "reason": "no_features",
                "detail": (
                    "This model scores individual records from their features; "
                    "no record features are available on the domain summary path, "
                    "so no prediction is made."
                ),
                "advisory_only": True,
                "scope_note": SCOPE_NOTE,
            }
        try:
            try:
                structured = await instance.predict_structured(org_id=org_id, settings=self.settings)
            except TypeError:
                structured = await instance.predict_structured()
        except AttributeError:
            # Some catalog model classes (e.g. AnomalyDetector,
            # WorkflowSuccessPredictor, WorkflowForecaster) don't implement the
            # structured-prediction interface yet. Never let one model class
            # crash the whole domain request (asyncio.gather) with a 500 —
            # degrade to an honest "not available" card instead.
            logger.warning(
                "predictive_ops_structured_interface_missing model=%s org_id=%s",
                model_name,
                org_id,
            )
            return {
                "status": "not_available",
                "model": model_name,
                "reason": "This model type does not support structured domain predictions yet.",
                "advisory_only": True,
                "scope_note": SCOPE_NOTE,
            }

        result_status = str(structured.get("status") or "ok")
        if result_status in {"not_available", "not_trained", "insufficient_data"}:
            raise ModelNotTrainedError(model_name)

        risk_score = structured.get("risk_score")
        if isinstance(risk_score, bool) or not isinstance(risk_score, (int, float)) or not 0 <= risk_score <= 1:
            risk_score = None
        return {
            "status": "ok",
            "model": model_name,
            "catalog_status": payload.get("catalog_status"),
            "activation": payload.get("activation"),
            "prediction": structured,
            "risk_score": float(risk_score) if risk_score is not None else None,
            "advisory_only": True,
            "scope_note": SCOPE_NOTE,
        }

    async def _predict_workflow_runs(self, org_id: str, model_name: str) -> dict[str, Any]:
        from app.core.io_pool import run_io
        from app.ml.feature_extraction import collect_workflow_run_features, features_to_anomaly_input, features_to_forecaster_train
        from app.ml.model_catalog import infer_catalog_capability
        from app.ml.training_consent import training_is_approved

        # Do not even read the feature corpus when model permission is inactive.
        if not await training_is_approved(org_id, model_name, self.settings):
            return {"status": "dormant", "model": model_name, "reason": "training_permission_inactive", "advisory_only": True}
        rows = await run_io(collect_workflow_run_features, self.settings, org_id)
        rows = [row for row in rows if row.get("run_id") and row.get("graph_features_from_snapshot")
                and not row.get("is_approximated") and isinstance(row.get("duration_ms"), (int, float))
                and row["duration_ms"] > 0][:10]
        if not rows:
            return {"status": "not_available", "model": model_name, "reason": "measured_workflow_features_required", "advisory_only": True}
        inputs = features_to_anomaly_input(rows) if model_name == "workflow_anomaly_detector" else features_to_forecaster_train(rows)[0]
        result = await infer_catalog_capability(org_id, model_name, {"inputs": inputs}, settings=self.settings, source="predictive_operations")
        return {**result, "run_ids": [row["run_id"] for row in rows],
                "scope_note": "Scores observed workflow runs; this is not a forecast of unobserved future runs."}

    async def run_domain_predictions(
        self,
        org_id: str,
        domain: str,
    ) -> dict[str, Any]:
        pack = self.DOMAIN_PREDICTION_PACKS.get(domain, [])

        async def _one(model_name: str) -> tuple[str, dict[str, Any]]:
            try:
                return model_name, await self._predict_model(org_id, model_name)
            except ModelNotTrainedError:
                return model_name, {
                    "status": "insufficient_data",
                    "model": model_name,
                    "advisory_only": True,
                }
            except ModelPlannedError:
                return model_name, {
                    "status": "planned",
                    "model": model_name,
                    "advisory_only": True,
                }

            except Exception:  # One unavailable runtime must not erase valid siblings.
                logger.warning("predictive_ops_model_unavailable model=%s org_id=%s", model_name, org_id)
                return model_name, {"status": "unavailable", "model": model_name,
                                    "reason": "inference_unavailable", "advisory_only": True}

        pairs = await asyncio.gather(*[_one(name) for name in pack]) if pack else []
        results = {name: payload for name, payload in pairs}
        return {
            "domain": domain,
            "predictions": results,
            "advisory_only": True,
            "scope_note": SCOPE_NOTE,
        }

    async def operational_resource_plan(self, org_id: str, environment: str) -> dict[str, Any]:
        """Deterministic operational telemetry, separate from consent-bound ML inference."""
        from app.core.io_pool import run_io
        from app.workflows.repository import get_supabase_client
        from app.services.operational_resource_forecast import operational_resource_plan

        try:
            return await run_io(lambda: operational_resource_plan(get_supabase_client(self.settings), org_id, environment))
        except Exception:
            logger.warning("operational_resource_plan_unavailable org_id=%s", org_id)
            return {"status": "unavailable", "advisory_only": True, "environment": environment}

    async def generate_early_warning_alerts(
        self,
        org_id: str,
        *,
        domains: list[str] | None = None,
        persist_suggestions: bool = True,
        precomputed: dict[str, dict[str, Any]] | None = None,
    ) -> list[dict]:
        """Build early-warning alerts.

        Mount/chat paths should pass ``domains=[current]`` and
        ``persist_suggestions=False`` — the historical default looped every
        domain pack sequentially and re-ran suggestion detection on every
        `/business-signals` hit (multi-second mount tax).
        """
        alerts: list[dict] = []
        selected = domains or list(self.DOMAIN_PREDICTION_PACKS.keys())

        async def _domain(domain: str) -> list[dict]:
            if precomputed and domain in precomputed:
                predictions = precomputed[domain]
            else:
                predictions = await self.run_domain_predictions(org_id, domain)
            out: list[dict] = []
            for model_name, payload in (predictions.get("predictions") or {}).items():
                if payload.get("status") != "ok":
                    continue
                risk = payload.get("risk_score")
                if isinstance(risk,bool) or not isinstance(risk,(int,float)) or not 0<=risk<=1:
                    continue
                if risk >= self.RISK_THRESHOLD:
                    out.append(
                        {
                            "domain": domain,
                            "model": model_name,
                            "riskScore": float(risk),
                            "route": "optimization_suggestions",
                            "advisory_only": True,
                            "scope_note": SCOPE_NOTE,
                        }
                    )
            return out

        nested = await asyncio.gather(*[_domain(d) for d in selected]) if selected else []
        for batch in nested:
            alerts.extend(batch)

        if alerts and persist_suggestions:
            opt = get_optimization_suggestion_service(self.settings)
            await opt.detect_suggestions_for_org(org_id)
            await opt.list_suggestions(org_id, status="pending_review", limit=5)
        return alerts


_engine: PredictiveOperationsEngine | None = None


def get_predictive_operations_engine(settings: Settings | None = None) -> PredictiveOperationsEngine:
    global _engine
    if _engine is None or settings is not None:
        _engine = PredictiveOperationsEngine(settings)
    return _engine
