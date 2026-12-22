"""Predictive ops models — org-scoped training from agent_action_outcomes."""
from __future__ import annotations

import pickle
import asyncio
from typing import TYPE_CHECKING, Any

import numpy as np
from sklearn.model_selection import TimeSeriesSplit
from sklearn.utils.validation import check_is_fitted
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, mean_absolute_error, roc_auc_score, log_loss, brier_score_loss

from app.config import Settings, get_settings
from app.ml.base import BaseMLModel, ModelMetrics, ModelStatus, ModelType

if TYPE_CHECKING:
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.ensemble import GradientBoostingClassifier

MIN_SLA_TICKET_SAMPLES = 60
MIN_DEAL_LOSS_LABELS = 25
MIN_CAPACITY_SERIES = 21

SLA_FEATURE_KEYS = (
    "open_tickets",
    "avg_resolution_hours",
    "backlog_ratio",
    "weekend_load",
    "escalation_rate",
)

DEAL_FEATURE_KEYS = (
    "deal_stage_index",
    "days_in_stage",
    "deal_amount",
    "engagement_score",
    "activity_count",
)


def _vectorize(rows: list[dict], keys: tuple[str, ...] | list[str]) -> np.ndarray:
    if not isinstance(rows, list) or not rows or any(not isinstance(row, dict) or any(key not in row for key in keys) for row in rows):
        raise ValueError("Complete real feature rows required; missing features are not zero")
    values = [[row[key] for key in keys] for row in rows]
    if any(isinstance(value, (bool, str)) or not isinstance(value, (int, float, np.number)) for row in values for value in row):
        raise ValueError("Numeric risk features required")
    matrix = np.asarray(values, dtype=float)
    if not np.isfinite(matrix).all():
        raise ValueError("Finite risk features required")
    return matrix


def _fit_binary_risk(rows: list[dict], y: Any, keys: list[str], minimum: int, training_split: int | None = None, calibration_splits: Any = None) -> tuple[Any, ModelMetrics]:
    matrix = _vectorize(rows, keys)
    if len(rows) < minimum:
        raise ValueError(f"Need at least {minimum} examples, got {len(rows)}")
    if y is None or len(y) != len(rows) or any(not isinstance(v, (int, float, bool, np.number, np.bool_)) or v not in (0, 1) for v in y):
        raise ValueError("Explicit aligned binary labels required; strings are not Boolean labels")
    labels = np.asarray(y, dtype=int)
    split = int(len(rows)*.8) if training_split is None else training_split
    if type(split) is not int or not 1 <= split < len(rows):
        raise ValueError("Valid temporal holdout boundary required")
    x_train, x_test, y_train, y_test = matrix[:split], matrix[split:], labels[:split], labels[split:]
    if len(set(y_train)) != 2 or len(set(y_test)) != 2:
        raise ValueError("Both classes required in training and temporal holdout")
    folds = list(TimeSeriesSplit(n_splits=3).split(x_train)) if calibration_splits is None else calibration_splits
    if not isinstance(folds, list) or len(folds) != 3:
        raise ValueError("Three temporal calibration folds required")
    for training, calibration in folds:
        for indices in (training, calibration):
            values = np.asarray(indices)
            if values.ndim != 1 or not len(values) or not np.issubdtype(values.dtype, np.integer) or values.min() < 0 or values.max() >= len(x_train):
                raise ValueError("Valid temporal calibration indices required")
        if max(training) >= min(calibration):
            raise ValueError("Calibration must follow training without overlapping samples")
    if any(len(set(y_train[a])) != 2 or len(set(y_train[b])) != 2 for a, b in folds):
        raise ValueError("Both classes required in each temporal calibration fold")
    # Catalog registration and rejected training requests do not need calibration.
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.ensemble import GradientBoostingClassifier

    model = CalibratedClassifierCV(estimator=GradientBoostingClassifier(random_state=42),
                                   method="sigmoid", cv=folds, ensemble=True, n_jobs=1)
    model.fit(x_train, y_train)
    probability = model.predict_proba(x_test)[:, 1]
    auc = float(roc_auc_score(y_test, probability))
    loss = float(log_loss(y_test, probability))
    baseline_loss = float(log_loss(y_test, np.full(len(y_test), y_train.mean())))
    if auc <= .5 or loss >= baseline_loss:
        raise ValueError("Risk model must beat prior baseline on untouched temporal holdout")
    return model, ModelMetrics(accuracy=float(accuracy_score(y_test, probability >= .5)), auc_roc=auc,
                               training_samples=len(x_train), validation_samples=len(x_test),
                               custom_metrics={"split": "temporal", "calibration": "sigmoid_time_series_ensemble",
                                               "holdout_log_loss": loss, "prior_log_loss": baseline_loss,
                                               "holdout_brier_score": float(brier_score_loss(y_test, probability))})


def _load_risk_artifact(data: bytes, expected: tuple[str, ...]) -> tuple[Any, list[str]]:
    artifact = pickle.loads(data)
    if not isinstance(artifact, dict) or artifact.get("feature_names") != list(expected):
        raise ValueError("Risk artifact feature schema mismatch")
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.ensemble import GradientBoostingClassifier

    model = artifact.get("model")
    if not isinstance(model, (GradientBoostingClassifier, LogisticRegression, CalibratedClassifierCV)):
        raise ValueError("Fitted risk classifier required")
    check_is_fitted(model)
    if model.n_features_in_ != len(expected) or list(model.classes_) != [0, 1]:
        raise ValueError("Risk classifier feature/class schema mismatch")
    return model, list(expected)


class SlaBreachPredictor(BaseMLModel):
    model_type = ModelType.CLASSIFIER
    catalog_status = ModelStatus.TRAINED
    advisory_only = True
    MIN_TRAINING_EXAMPLES = MIN_SLA_TICKET_SAMPLES

    def __init__(self) -> None:
        self._model: GradientBoostingClassifier | LogisticRegression | CalibratedClassifierCV | None = None
        self._feature_names = list(SLA_FEATURE_KEYS)

    async def train(self, X: Any, y: Any = None, *, features: list[dict] | None = None, **kwargs: Any) -> ModelMetrics:
        rows = features if features is not None else X
        model, metrics = await asyncio.to_thread(_fit_binary_risk, rows, y, self._feature_names, self.MIN_TRAINING_EXAMPLES,
                                                   kwargs.get("training_split"), kwargs.get("calibration_splits"))
        self._model = model
        return metrics

    async def predict(self, X: Any, return_probabilities: bool = False, **kwargs: Any) -> tuple[list[Any], Any]:
        if not isinstance(X, list) or not 1 <= len(X) <= 100:
            raise ValueError("1-100 real entity feature rows required")
        _vectorize(X, self._feature_names)
        results = [await self.predict_structured(ticket_features=row, **{key: value for key, value in kwargs.items()
                          if key not in {"features", "ticket_features", "deal_features"}}) for row in X]
        return results, None

    async def predict_structured(self, **kwargs: Any) -> dict[str, Any]:
        org_id = str(kwargs.get("org_id") or "")
        settings = kwargs.get("settings") or get_settings()
        features = kwargs.get("ticket_features") or kwargs.get("features") or {}
        if self._model is None:
            count = await self._count_ticket_signals(org_id, settings) if org_id else 0
            return {
                "status": "not_trained",
                "model": "sla_breach_predictor",
                "risk_score": 0.0,
                "data_gate": {
                    "current": count,
                    "required": MIN_SLA_TICKET_SAMPLES,
                    "met": count >= MIN_SLA_TICKET_SAMPLES,
                },
                "reason": f"Train after {MIN_SLA_TICKET_SAMPLES}+ SLA history rows exist.",
                "advisory_only": True,
            }
        vector = _vectorize([features], self._feature_names)
        proba = float(self._model.predict_proba(vector)[0][1])
        level = "high" if proba >= 0.65 else "medium" if proba >= 0.4 else "low"
        return {
            "status": "ok",
            "model": "sla_breach_predictor",
            "risk_level": level,
            "risk_score": round(proba, 4),
            "confidence": round(max(proba, 1.0 - proba), 4),
            "drivers": [k.replace("_", " ") for k in self._feature_names if float(features.get(k) or 0) > 0],
            "advisory_only": True,
        }

    async def _count_ticket_signals(self, org_id: str, settings: Settings) -> int:
        from app.ml.bound_training_data import collect_bound_records
        try:
            rows = await asyncio.to_thread(collect_bound_records, org_id, "sla_breach_predictor", settings, include_inputs=False)
            return len(rows)
        except Exception:
            return 0

    def save(self) -> bytes:
        if self._model is None:
            raise ValueError("Untrained risk model cannot be serialized as a valid artifact")
        return pickle.dumps({"model": self._model, "feature_names": self._feature_names})

    def load(self, data: bytes) -> None:
        self._model, self._feature_names = _load_risk_artifact(data, SLA_FEATURE_KEYS)


class DealLossScorer(BaseMLModel):
    model_type = ModelType.CLASSIFIER
    catalog_status = ModelStatus.TRAINED
    advisory_only = True
    MIN_TRAINING_EXAMPLES = MIN_DEAL_LOSS_LABELS

    def __init__(self) -> None:
        self._model: GradientBoostingClassifier | LogisticRegression | CalibratedClassifierCV | None = None
        self._feature_names = list(DEAL_FEATURE_KEYS)

    async def train(self, X: Any, y: Any = None, *, features: list[dict] | None = None, **kwargs: Any) -> ModelMetrics:
        rows = features if features is not None else X
        model, metrics = await asyncio.to_thread(_fit_binary_risk, rows, y, self._feature_names, self.MIN_TRAINING_EXAMPLES,
                                                   kwargs.get("training_split"), kwargs.get("calibration_splits"))
        self._model = model
        return metrics

    async def predict(self, X: Any, return_probabilities: bool = False, **kwargs: Any) -> tuple[list[Any], Any]:
        if not isinstance(X, list) or not 1 <= len(X) <= 100:
            raise ValueError("1-100 real entity feature rows required")
        _vectorize(X, self._feature_names)
        results = [await self.predict_structured(deal_features=row, **{key: value for key, value in kwargs.items()
                          if key not in {"features", "ticket_features", "deal_features"}}) for row in X]
        return results, None

    async def predict_structured(self, **kwargs: Any) -> dict[str, Any]:
        org_id = str(kwargs.get("org_id") or "")
        settings = kwargs.get("settings") or get_settings()
        features = kwargs.get("deal_features") or kwargs.get("features") or {}
        if self._model is None:
            count = await self._count_labeled_deals(org_id, settings) if org_id else 0
            return {
                "status": "not_trained",
                "model": "deal_loss_scorer",
                "risk_score": 0.0,
                "data_gate": {
                    "current": count,
                    "required": MIN_DEAL_LOSS_LABELS,
                    "met": count >= MIN_DEAL_LOSS_LABELS,
                },
                "reason": f"Train after {MIN_DEAL_LOSS_LABELS}+ measured deal outcomes exist.",
                "advisory_only": True,
            }
        vector = _vectorize([features], self._feature_names)
        proba = float(self._model.predict_proba(vector)[0][1])
        level = "high" if proba >= 0.6 else "medium" if proba >= 0.35 else "low"
        return {
            "status": "ok",
            "model": "deal_loss_scorer",
            "loss_probability": round(proba, 4),
            "risk_score": round(proba, 4),
            "risk_level": level,
            "confidence": round(max(proba, 1.0 - proba), 4),
            "advisory_only": True,
        }

    async def _count_labeled_deals(self, org_id: str, settings: Settings) -> int:
        from app.ml.bound_training_data import collect_bound_records
        try:
            rows = await asyncio.to_thread(collect_bound_records, org_id, "deal_loss_scorer", settings, include_inputs=False)
            return len(rows)
        except Exception:
            return 0

    def save(self) -> bytes:
        if self._model is None:
            raise ValueError("Untrained risk model cannot be serialized as a valid artifact")
        return pickle.dumps({"model": self._model, "feature_names": self._feature_names})

    def load(self, data: bytes) -> None:
        self._model, self._feature_names = _load_risk_artifact(data, DEAL_FEATURE_KEYS)


class CapacityForecaster(BaseMLModel):
    model_type = ModelType.REGRESSOR
    catalog_status = ModelStatus.TRAINED
    advisory_only = True
    MIN_TRAINING_EXAMPLES = MIN_CAPACITY_SERIES
    ARTIFACT_VERSION = 2

    def __init__(self) -> None:
        self._series: list[float] = []
        self._last_day = None
        self._validation_mae = None
        self._fitted = False

    @staticmethod
    def _forecast(values: list[float], horizon: int) -> list[float]:
        recent = values[-7:]
        trend = (recent[-1] - recent[0]) / max(len(recent) - 1, 1)
        return [max(0.0, recent[-1] + trend * day) for day in range(1, horizon + 1)]

    async def train(self, X, y=None, *, time_series=None, **kwargs: Any) -> ModelMetrics:
        from datetime import date, datetime, timedelta, timezone
        from app.ml.capacity_series import valid_volume

        rows = time_series if time_series is not None else X
        if not isinstance(rows, list) or len(rows) < self.MIN_TRAINING_EXAMPLES or len(rows)>90:
            raise ValueError("Need at least 21 and at most 90 consecutive daily observations")
        if any(not isinstance(r,dict) or not isinstance(r.get("date"),str) or not valid_volume(r.get("value")) for r in rows):
            raise ValueError("Explicit nonnegative daily ticket counts required")
        days = [date.fromisoformat(r["date"]) for r in rows]
        if any(b-a != timedelta(days=1) for a,b in zip(days,days[1:])) or days[-1]!=datetime.now(timezone.utc).date()-timedelta(days=1):
            raise ValueError("Fresh, contiguous completed UTC dates required")
        values = [float(r["value"]) for r in rows]
        holdout = max(3, len(values)//5)
        split = len(values)-holdout
        # Walk-forward one-day evaluation uses only values available before the target day.
        predictions = [self._forecast(values[:i],1)[0] for i in range(split,len(values))]
        mae = float(mean_absolute_error(values[split:], predictions))
        naive_mae = float(mean_absolute_error(values[split:],values[split-1:-1]))
        self._series, self._last_day, self._validation_mae, self._fitted = values, days[-1], mae, True
        return ModelMetrics(mae=mae, training_samples=split, validation_samples=holdout,
                            custom_metrics={"one_day_naive_mae":naive_mae,"evaluation":"rolling_origin_one_day"})

    async def predict(self, X, return_probabilities=False, **kwargs: Any):
        return [await self.predict_structured(**kwargs)], None

    async def predict_structured(self, **kwargs: Any) -> dict[str, Any]:
        from datetime import datetime, timedelta, timezone
        horizon = kwargs.get("horizon_days",7)
        if type(horizon) is not int or not 1<=horizon<=30:
            raise ValueError("Forecast horizon must be 1–30 days")
        if not self._fitted or self._last_day != datetime.now(timezone.utc).date()-timedelta(days=1):
            return {"status":"not_trained" if not self._fitted else "not_available", "model":"capacity_forecaster",
                    "reason":"fresh_dated_artifact_required", "advisory_only":True}
        baseline = sum(self._series[-7:])/7
        forecast = self._forecast(self._series,horizon)
        return {"status":"ok","model":"capacity_forecaster","forecast_values":[round(v,2) for v in forecast],
                "forecast_dates":[(self._last_day+timedelta(days=i)).isoformat() for i in range(1,horizon+1)],
                "baseline_daily_volume":round(baseline,2),"sample_days":len(self._series),
                "one_day_validation_mae":round(self._validation_mae,4),
                "demand_growth_ratio":round(max(forecast)/baseline-1,4) if baseline>0 else None,
                "estimate_method":"recent_elapsed_day_trend", "advisory_only":True,
                "scope_note":"Ticket volume estimate, not a capacity breach probability or confidence interval."}

    def save(self) -> bytes:
        return pickle.dumps({"version":self.ARTIFACT_VERSION,"series":self._series,"last_day":self._last_day.isoformat(),
                             "validation_mae":self._validation_mae})

    def load(self, data: bytes) -> None:
        from datetime import date, datetime, timedelta, timezone
        from app.ml.capacity_series import valid_volume
        from math import isfinite
        loaded=pickle.loads(data)
        if not isinstance(loaded,dict) or loaded.get("version")!=self.ARTIFACT_VERSION:
            raise ValueError("Legacy undated capacity artifact requires retraining")
        series=loaded.get("series")
        error=loaded.get("validation_mae")
        last=date.fromisoformat(loaded["last_day"])
        if (not isinstance(series,list) or not self.MIN_TRAINING_EXAMPLES<=len(series)<=90
            or any(not valid_volume(v) for v in series) or type(error) not in (float,int) or not isfinite(error) or error<0
            or last!=datetime.now(timezone.utc).date()-timedelta(days=1)):
            raise ValueError("Invalid or stale capacity artifact")
        self._series,self._last_day,self._validation_mae,self._fitted=series,last,float(error),True
