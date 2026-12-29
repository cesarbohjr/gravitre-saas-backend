"""Model selection across ML catalog and model_router LLM tiers."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.config import Settings, get_settings
from app.ml.base import ModelStatus
from app.ml.model_catalog import GRAVITRE_ML_CATALOG, get_org_model_status
from app.ml.registry import get_model_registry
from app.services.learning_strategy_keys import (
    build_model_strategy_key,
    enforce_query_cluster_consent,
    parse_base_segment_key,
    parse_segment_key,
)
from app.services.model_router import ModelRouter
from app.services.strategy_performance_ledger import get_strategy_performance_ledger, PROVIDER_STRATEGY_KEYS
from app.services.domain_routing_policy import apply_model_selection_policy

from app.services.nexus_planner_decision import PlannerDecision, issue_planner_decision
from app.services.nexus_scoped_llm_reader import LLMReadScope, read_scoped_llm_choice
from app.services.org_learning_profile_service import get_org_learning_profile_service
from app.workflows.repository import get_supabase_client

logger = logging.getLogger(__name__)

ML_TASK_MAP: dict[str, str] = {
    "data_analysis": "workflow_anomaly_detector",
    "analytics": "workflow_anomaly_detector",
    "workflow_execution": "workflow_success_predictor",
    "question_answering": "intent_classifier",
}

BASE_MODEL_ALIASES: dict[str, tuple[str, ...]] = {
    "workflow_anomaly_detector": ("anomaly_detector", "workflow_anomaly_detector"),
    "workflow_success_predictor": ("success_predictor", "workflow_success_predictor"),
    "intent_classifier": ("intent_classifier",),
}


class ModelSelector:
    """
    Selects internal ML models when trained for the org, otherwise LLM tiers via model_router.
    Never presents PLANNED model output as real ML.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._router = ModelRouter(self.settings)

    async def select_scoped_llm_with_decision(
        self, org_id: str, classification: dict[str, Any], scope: LLMReadScope,
    ) -> tuple[dict[str, Any], PlannerDecision | None]:
        """Return the actual selection and its internal lineage, when eligible."""
        classification = await enforce_query_cluster_consent(classification, org_id, self.settings)
        task = str(classification.get("intent") or "question_answering")
        segment = parse_segment_key(classification)
        selection = self._llm_selection(task, classification)
        if task != "objective_review" or classification.get("risk_level") != "low":
            return apply_model_selection_policy(selection, classification), None
        selection["segment_key"] = segment
        baseline = apply_model_selection_policy(selection, classification)
        # Compare with the policy-authorized choice, not the raw tier. In the
        # scoped lane, resolve a policy tier change to its concrete model as
        # well, so a policy-only escalation cannot masquerade as learning.
        if baseline["llm_tier"] != selection["llm_tier"]:
            baseline_model = self._router.resolve_scoped_llm_tier(baseline["llm_tier"])
            if not baseline_model:
                return baseline, None
            baseline = {**baseline, "llm_model": baseline_model}
        try:
            client = get_supabase_client(self.settings)
        except Exception:
            logger.warning("nexus_model_scope evidence_state=client_unavailable")
            return baseline, None
        default = f"llm:{baseline['llm_tier']}"
        choice = await read_scoped_llm_choice(client, scope, org_id=org_id,
                                              segment_key=segment, default_key=default)
        candidate, _ = self._apply_scoped_choice(baseline, selection, classification, choice)
        if candidate is baseline:
            return baseline, None
        return candidate, issue_planner_decision(org_id, scope, segment, choice, candidate["llm_model"])

    def _apply_scoped_choice(
        self, baseline: dict[str, Any], selection: dict[str, Any], classification: dict[str, Any], choice: str,
    ) -> tuple[dict[str, Any], str]:
        if choice == f"llm:{baseline['llm_tier']}":
            return baseline, "unchanged_tier"
        tier = choice.split(":", 1)[1]
        candidate = apply_model_selection_policy({**selection, "llm_tier": tier}, classification)
        if candidate["llm_tier"] != tier:
            return baseline, "policy_veto"  # A veto must not mint a learned decision.
        concrete = self._router.resolve_scoped_llm_tier(tier)
        if not concrete:
            return baseline, "model_unavailable"
        if concrete == baseline.get("llm_model"):
            # Changing only the tier label cannot justify attribution or learning.
            return baseline, "no_concrete_model_change"
        candidate["llm_model"] = concrete
        candidate["reason"] = "Exact-scope preference changed the concrete model for objective review"
        return candidate, "changed_model"


    async def select(self, org_id: str, classification: dict[str, Any]) -> dict[str, Any]:
        task_type = str(classification.get("intent") or "question_answering")
        # Even a cached/pre-enriched classification cannot bypass consent revocation.
        classification = await enforce_query_cluster_consent(classification, org_id, self.settings)
        segment_key = parse_segment_key(classification)
        fallback_segment_key = parse_base_segment_key(classification)
        ml_candidate = ML_TASK_MAP.get(task_type)
        if ml_candidate and ml_candidate in GRAVITRE_ML_CATALOG:
            catalog_meta = GRAVITRE_ML_CATALOG[ml_candidate]
            if catalog_meta["status"] == ModelStatus.PLANNED:
                selection = await self._llm_selection_with_ledger(
                    org_id,
                    task_type,
                    classification,
                    segment_key,
                    fallback_segment_key=fallback_segment_key,
                    reason=f"{ml_candidate} is PLANNED",
                )
                return apply_model_selection_policy(selection, classification)
            if catalog_meta["status"] == ModelStatus.DISABLED:
                selection = await self._llm_selection_with_ledger(
                    org_id,
                    task_type,
                    classification,
                    segment_key,
                    fallback_segment_key=fallback_segment_key,
                    reason=f"{ml_candidate} is DISABLED",
                )
                return apply_model_selection_policy(selection, classification)
            try:
                deployed = await self._list_deployed_ml_models(org_id)
                if deployed:
                    preferred = await self._ledger_preferred_ml(
                        org_id,
                        ml_candidate,
                        deployed,
                        segment_key,
                        fallback_segment_key,
                    )
                    ml_candidate = preferred
                if await self._org_has_deployed_model(org_id, ml_candidate):
                    org_status = await get_org_model_status(org_id, ml_candidate, settings=self.settings)
                    from app.ml.automatic_training import CONSENT_MANAGED_MODELS
                    from app.ml.training_consent import training_is_approved
                    permission = ml_candidate not in CONSENT_MANAGED_MODELS or await training_is_approved(org_id, ml_candidate, self.settings)
                    if org_status.get("artifact_loaded") is not True or not permission:
                        return await self._llm_selection_with_ledger(
                            org_id, task_type, classification, segment_key,
                            fallback_segment_key=fallback_segment_key,
                            reason=f"{ml_candidate} artifact not loaded",
                        )
                    selection = {
                        "primary_model": "ml_internal",
                        "ml_model_name": ml_candidate,
                        "llm_tier": "fast",
                        "fallback": "llm_standard",
                        "reason": f"Trained {ml_candidate} available for org",
                        "catalog_status": org_status.get("catalog_status"),
                        "segment_key": segment_key,
                    }
                    return apply_model_selection_policy(selection, classification)
            except Exception:  # noqa: BLE001
                pass
        selection = await self._llm_selection_with_ledger(
            org_id,
            task_type,
            classification,
            segment_key,
            fallback_segment_key=fallback_segment_key,
        )
        return apply_model_selection_policy(selection, classification)

    async def _list_deployed_ml_models(self, org_id: str) -> list[str]:
        # One read of the org's deployed/ready models for the whole catalog; it
        # was two identical registry queries per catalog entry, one after another.
        try:
            models = await self._deployed_and_ready_models(org_id)
        except Exception:  # noqa: BLE001
            return []
        return [
            name
            for name, meta in GRAVITRE_ML_CATALOG.items()
            if meta.get("status") == ModelStatus.TRAINED and _matches_catalog_name(models, name)
        ]

    @staticmethod
    async def _deployed_and_ready_models(org_id: str) -> list[Any]:
        registry = get_model_registry()
        deployed, ready = await asyncio.gather(
            registry.list_models(org_id, status=ModelStatus.DEPLOYED),
            registry.list_models(org_id, status=ModelStatus.READY),
        )
        return [*deployed, *ready]

    async def _ledger_preferred_ml(
        self,
        org_id: str,
        default_model: str,
        deployed: list[str],
        segment_key: str,
        fallback_segment_key: str,
    ) -> str:
        profile = get_org_learning_profile_service(self.settings)
        stamp = await profile.current_private_outcome_opt_in(org_id)
        if not stamp:
            return default_model
        keys = [build_model_strategy_key(name) for name in deployed]
        default_key = build_model_strategy_key(default_model)
        pref = await get_strategy_performance_ledger(self.settings).choose_preferred_strategy(
            org_id,
            default_key,
            keys,
            segment_key=segment_key,
            fallback_segment_key=fallback_segment_key,
        )
        if stamp != await profile.current_private_outcome_opt_in(org_id):
            return default_model
        selected = str(pref.get("selected_key") or default_key)
        if selected.startswith("model:"):
            model_name = selected.split(":", 1)[1]
            if model_name in deployed:
                return model_name
        return default_model

    async def _llm_selection_with_ledger(
        self,
        org_id: str,
        task_type: str,
        classification: dict[str, Any],
        segment_key: str,
        *,
        fallback_segment_key: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        base = self._llm_selection(task_type, classification, reason=reason)
        tiers = ("fast", "standard", "reasoning")
        default_key = f"llm:{base.get('llm_tier') or 'standard'}"
        candidate_keys = [f"llm:{tier}" for tier in tiers]
        provider_keys = list(PROVIDER_STRATEGY_KEYS)
        default_provider = str(getattr(self.settings, "preferred_ai_provider", "openai") or "openai")
        baseline = {**base, "preferred_provider": default_provider, "segment_key": segment_key}
        profile = get_org_learning_profile_service(self.settings)
        stamp = await profile.current_private_outcome_opt_in(org_id)
        if not stamp:
            return baseline
        ledger = get_strategy_performance_ledger(self.settings)
        # The tier and provider preferences are independent ledger reads.
        pref, provider_pref = await asyncio.gather(
            ledger.choose_preferred_strategy(
                org_id,
                default_key,
                candidate_keys,
                segment_key=segment_key,
                fallback_segment_key=fallback_segment_key,
            ),
            ledger.choose_preferred_strategy(
                org_id,
                f"provider:{default_provider}",
                provider_keys,
                segment_key=segment_key,
                fallback_segment_key=fallback_segment_key,
            ),
        )
        selected = str(pref.get("selected_key") or default_key)
        if selected.startswith("llm:"):
            tier = selected.split(":", 1)[1]
            if tier in tiers:
                base["llm_tier"] = tier
                if pref.get("reason") == "ledger_win_rate":
                    base["reason"] = f"Ledger preferred LLM tier {tier} for {task_type}"
        provider_selected = str(provider_pref.get("selected_key") or f"provider:{default_provider}")
        if provider_selected.startswith("provider:"):
            base["preferred_provider"] = provider_selected.split(":", 1)[1]
            if provider_pref.get("reason") == "ledger_win_rate":
                base["provider_reason"] = f"Ledger preferred provider {base['preferred_provider']}"
        base["segment_key"] = segment_key
        from app.services.meta_learning_service import get_meta_learning_service

        meta = get_meta_learning_service(self.settings)
        if meta.is_enabled():
            guidance = await meta.get_selection_guidance(
                org_id,
                segment_key,
                "model",
                candidate_keys,
                default_key=selected,
                classification=classification,
            )
            base = meta.apply_model_soft_prior(base, guidance, ledger_reason=str(pref.get("reason") or ""))
        if stamp != await profile.current_private_outcome_opt_in(org_id):
            return baseline
        return base

    async def _org_has_deployed_model(self, org_id: str, catalog_name: str) -> bool:
        try:
            models = await self._deployed_and_ready_models(org_id)
        except Exception:  # noqa: BLE001
            return False
        return _matches_catalog_name(models, catalog_name)

    def _llm_selection(
        self,
        task_type: str,
        classification: dict[str, Any],
        *,
        reason: str | None = None,
    ) -> dict[str, Any]:
        sensitivity = str(classification.get("risk_level") or "low")
        llm_model = self._router.route_for_sensitivity(
            sensitivity,
            "high" if task_type in {"workflow_execution", "data_analysis"} else "medium",
        )
        tier = "fast" if classification.get("latency_target") == "tier_1" else "standard"
        if task_type in {"workflow_execution", "data_analysis"}:
            tier = "reasoning"
        return {
            "primary_model": "llm",
            "ml_model_name": None,
            "llm_tier": tier,
            "llm_model": llm_model,
            "fallback": "llm_fast",
            "reason": reason or f"No trained ML model for {task_type} — using LLM {tier} tier",
        }


def _matches_catalog_name(models: list[Any], catalog_name: str) -> bool:
    """True when a deployed or ready model is (or is based on) this catalog entry."""
    aliases = BASE_MODEL_ALIASES.get(catalog_name, (catalog_name,))
    for model in models:
        base = str(getattr(model, "base_model", "") or "")
        if base in aliases or getattr(model, "name", None) in aliases:
            return True
    return False


_model_selector: ModelSelector | None = None


def get_model_selector(settings: Settings | None = None) -> ModelSelector:
    global _model_selector
    if _model_selector is None or (settings is not None and settings is not _model_selector.settings):
        _model_selector = ModelSelector(settings)
    return _model_selector
