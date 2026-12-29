"""Shared strategy key builders for intelligence routing and learning."""
from __future__ import annotations

import asyncio
from typing import Any

from app.core.off_loop import turn
from app.services.domain_intelligence_service import DOMAIN_CONFIDENCE_THRESHOLD


PLAY_STRATEGY_PREFIX = "play:"
OBJECTIVE_SEGMENT_PREFIX = "objective:"
VERIFIED_PLAY_RESULT_SOURCE = "source_of_record_verified_play_result"


def play_strategy_key(play_key: Any) -> str | None:
    """The strategy key a Play is credited and ranked under (NEXUS-DG-001 stages 8 and 11)."""
    key = str(play_key or "").strip().lower()
    return f"{PLAY_STRATEGY_PREFIX}{key}" if key else None


def objective_segment_key(metric_key: Any) -> str:
    """Segment for objective strategies: outcomes on one metric never rank another metric's Plays."""
    metric = str(metric_key or "").strip().lower()
    return f"{OBJECTIVE_SEGMENT_PREFIX}{metric}" if metric else "default"


def domain_segment_active(classification: dict[str, Any] | None) -> bool:
    domain = (classification or {}).get("domain") or {}
    if domain.get("routing_active") is False:
        return False
    if domain.get("routing_active") is True:
        return True
    return float(domain.get("confidence") or 0) >= DOMAIN_CONFIDENCE_THRESHOLD


def _domain_parts(classification: dict[str, Any] | None, department: str | None = None) -> tuple[str, str, str, str]:
    cls = classification or {}
    domain = cls.get("domain") or {}
    industry = str(domain.get("industry_key") or domain.get("industry") or "default").lower()
    dept = str(
        department
        or domain.get("department_key")
        or domain.get("department")
        or cls.get("department")
        or cls.get("entity_type")
        or "default"
    ).lower()
    subdomain = str(domain.get("subdomain_key") or domain.get("subdomain") or "general").lower()
    task = str(cls.get("intent") or cls.get("task_type") or "general").lower()
    return industry, dept, subdomain, task


# Only delivered evidence can receive route-level learning attribution.
# Ineligible, unavailable and malformed result statuses are not evidence.
_CONTRIBUTING_STATUSES = frozenset({"ok", "available", "correlational_fallback"})


def enrichment_contributed(value: Any) -> bool:
    """Reject failure/fallback stubs while retaining legacy delivered payloads."""
    if not value:
        return False
    if isinstance(value, dict):
        if value.get("used_fallback") is True:
            return False
        if "status" in value:
            status = value.get("status")
            return isinstance(status, str) and status in _CONTRIBUTING_STATUSES
    return True


def build_route_strategy_key(
    model_selection: dict[str, Any] | None,
    classification: dict[str, Any] | None,
    enrichments: dict[str, Any] | None = None,
) -> str:
    selection = model_selection or {}
    cls = classification or {}
    enrich = enrichments or {}
    if selection.get("primary_model") == "ml_internal":
        model_part = f"ml:{selection.get('ml_model_name') or 'internal'}"
    else:
        model_part = f"llm:{selection.get('llm_tier') or selection.get('fallback') or 'standard'}"
    intent = str(cls.get("intent") or "unknown")
    graph = "graph" if enrichment_contributed(enrich.get("graph")) else "no_graph"
    prediction = "pred" if enrichment_contributed(enrich.get("prediction")) else "no_pred"
    causal = "causal" if enrichment_contributed(enrich.get("causal")) else "no_causal"
    web = "web" if enrichment_contributed(enrich.get("web")) else "no_web"
    domain_suffix = ""
    if domain_segment_active(cls):
        industry, dept, subdomain, _task = _domain_parts(cls)
        domain_suffix = f":{industry}:{dept}:{subdomain}"
    return f"route:{intent}:{model_part}:{graph}:{prediction}:{causal}:{web}{domain_suffix}"


def build_model_strategy_key(model_name: str) -> str:
    return f"model:{model_name}"


def parse_base_segment_key(classification: dict[str, Any] | None, department: str | None = None) -> str:
    cls = classification or {}
    if domain_segment_active(cls):
        industry, dept, subdomain, task = _domain_parts(cls, department)
        return f"{industry}:{dept}:{subdomain}:{task}"
    dept = department or cls.get("department") or cls.get("entity_type") or "default"
    task = cls.get("intent") or cls.get("task_type") or "general"
    return f"{dept}:{task}"


def build_cluster_segment_key(
    query_cluster_id: str,
    classification: dict[str, Any] | None = None,
    department: str | None = None,
) -> str:
    base = parse_base_segment_key(classification, department)
    return f"cluster:{query_cluster_id}:{base}"


def is_cluster_segment(segment_key: str) -> bool:
    return str(segment_key or "").startswith("cluster:")


def parse_cluster_id_from_segment(segment_key: str) -> str | None:
    if not is_cluster_segment(segment_key):
        return None
    parts = str(segment_key).split(":", 2)
    return parts[1] if len(parts) >= 2 and parts[1] else None


def parse_base_segment_key_from_segment(segment_key: str) -> str:
    if is_cluster_segment(segment_key):
        parts = str(segment_key).split(":", 2)
        if len(parts) >= 3 and parts[2]:
            return parts[2]
    return str(segment_key or "default")


def parse_segment_key(classification: dict[str, Any] | None, department: str | None = None) -> str:
    cls = classification or {}
    cluster_id = cls.get("query_cluster_id")
    if cluster_id:
        return build_cluster_segment_key(str(cluster_id), cls, department)
    return parse_base_segment_key(cls, department)


def learning_turn(org_id: str, segment_key: str) -> asyncio.Lock:
    """One at a time per segment: its row is read, counted up and written back whole. As before, per API process."""
    return turn(f"segment-learning:{org_id}:{segment_key}")


async def enforce_query_cluster_consent(
    classification: dict[str, Any], org_id: str, settings: Any,
) -> dict[str, Any]:
    """Discard stale cluster attribution before any decision may consume it."""
    if not classification.get("query_cluster_id"):
        return classification
    from app.ml.training_consent import training_is_approved

    if await training_is_approved(org_id, "query_clusterer", settings):
        return classification
    return {k: v for k, v in classification.items() if k not in (
        "query_cluster_id", "query_cluster_label", "cluster_match_method", "cluster_match_distance",
    )}
