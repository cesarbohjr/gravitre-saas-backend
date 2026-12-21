"""Admin intelligence dashboard API (v2 observability + v3 knowledge intelligence)."""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from app.auth.dependencies import get_environment_context, get_org_context, require_admin, require_org_member
from app.config import Settings, get_settings
from app.services.knowledge_intelligence_service import load_admin_intelligence_snapshot
from app.services.response_evaluation_service import load_admin_response_evaluations
from app.services.entity_relationship_service import (
    list_relationships_for_entity,
    load_entity_relationships_snapshot,
    set_entity_relationship_archived,
)
from app.services.outcome_attribution_service import get_outcome_attribution_service
from app.services.company_intelligence_orchestrator import get_company_intelligence_orchestrator
from app.services.intelligence_engine_settings import (
    load_intelligence_engine_settings,
    save_intelligence_engine_settings,
    PERFORMANCE_MODES,
)
from app.services.performance_dashboard_service import load_performance_dashboard
from app.services.business_impact_service import load_business_impact_snapshot
from app.services.outcome_learning_service import get_outcome_learning_service
from app.services.intelligence_evaluation_service import get_intelligence_evaluation_service
from app.services.simulation_service import get_simulation_service
from app.services.training_signal_service import get_training_signal_service
from app.services.ai_trust_layer import get_ai_trust_layer
from app.services.learning_signal_aggregator import get_learning_signal_aggregator
from app.services.strategy_performance_ledger import get_strategy_performance_ledger

router = APIRouter(prefix="/api/admin/intelligence", tags=["intelligence-admin"])


@router.get("/learning-progress")
async def get_learning_progress(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
) -> dict[str, Any]:
    """Usage counts vs company-intelligence thresholds (honest new-org progress)."""
    return await get_company_intelligence_orchestrator().get_learning_progress(org_id)


@router.get("/snapshot")
async def get_intelligence_snapshot(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Org-scoped intelligence snapshot for the admin dashboard."""
    return await load_admin_intelligence_snapshot(settings, org_id)


@router.get("/relationships")
async def get_entity_relationships(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    entity_type: str | None = Query(default=None, alias="entityType"),
    entity_id: str | None = Query(default=None, alias="entityId"),
    limit: int = Query(default=100, ge=1, le=500),
    include_archived: bool = Query(default=False, alias="includeArchived"),
) -> dict[str, Any]:
    if entity_type and entity_id:
        return await list_relationships_for_entity(
            org_id, entity_type, entity_id, settings=settings
        )
    return await load_entity_relationships_snapshot(
        org_id,
        settings=settings,
        limit=limit,
        include_archived=include_archived,
    )


class RelationshipArchiveBody(BaseModel):
    archived: bool = Field(..., description="True to hide from Learning; False to restore")


class RelationshipCreateBody(BaseModel):
    source_entity_type: str = Field(..., alias="sourceEntityType")
    source_entity_id: str = Field(..., alias="sourceEntityId")
    relationship_type: str = Field(..., alias="relationshipType")
    target_entity_type: str = Field(..., alias="targetEntityType")
    target_entity_id: str = Field(..., alias="targetEntityId")
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)

    model_config = {"populate_by_name": True}


class KnowledgeNodeCreateBody(BaseModel):
    node_type: str = Field(..., alias="nodeType")
    name: str
    attributes: dict[str, Any] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class KnowledgeNodeUpdateBody(BaseModel):
    node_type: str | None = Field(default=None, alias="nodeType")
    name: str | None = None
    attributes: dict[str, Any] | None = None

    model_config = {"populate_by_name": True}


def _supabase(settings: Settings) -> Any:
    from app.workflows.repository import get_supabase_client

    return get_supabase_client(settings)


@router.patch("/relationships/{relationship_id}")
async def patch_entity_relationship(
    relationship_id: str,
    body: RelationshipArchiveBody,
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Archive or restore a relationship edge (soft hide for operators)."""
    return await set_entity_relationship_archived(
        org_id,
        relationship_id,
        archived=bool(body.archived),
        settings=settings,
    )


@router.post("/relationships")
def create_entity_relationship(
    body: RelationshipCreateBody,
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Create an org_entity_relationships edge."""
    from app.services.org_knowledge_nodes_service import create_entity_relationship as create_edge

    client = _supabase(settings)
    try:
        row = create_edge(
            client,
            org_id,
            source_entity_type=body.source_entity_type,
            source_entity_id=body.source_entity_id,
            relationship_type=body.relationship_type,
            target_entity_type=body.target_entity_type,
            target_entity_id=body.target_entity_id,
            confidence=body.confidence,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if not row:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="relationship create failed",
        )
    return {"relationship": row, "orgId": org_id}


@router.get("/knowledge-nodes/match")
def match_knowledge_nodes(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    name: str = Query(..., min_length=1, max_length=500),
    node_type: str | None = Query(default=None, alias="nodeType"),
    min_score: int = Query(default=60, ge=0, le=100),
    limit: int = Query(default=5, ge=1, le=10),
) -> dict[str, Any]:
    """Fuzzy name matches for create-time duplicate review (no auto-merge)."""
    from app.services.knowledge_node_matching import find_knowledge_node_matches_for_org
    from app.workflows.repository import get_supabase_client

    client = get_supabase_client(settings)
    matches = find_knowledge_node_matches_for_org(
        client,
        org_id,
        name,
        node_type=node_type,
        min_score=min_score,
        limit=limit,
    )
    return {"matches": matches, "orgId": org_id, "query": name.strip()}


@router.get("/knowledge-nodes")
def list_knowledge_nodes(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    node_type: str | None = Query(default=None, alias="nodeType"),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    """List typed org knowledge nodes (company/employee/customer/vendor/product…)."""
    from app.services.org_knowledge_nodes_service import (
        PRIMARY_NODE_TYPES,
        VALID_NODE_TYPES,
        list_knowledge_nodes as list_nodes,
    )

    client = _supabase(settings)
    rows = list_nodes(client, org_id, node_type=node_type, limit=limit)
    return {
        "nodes": rows,
        "orgId": org_id,
        "validNodeTypes": sorted(VALID_NODE_TYPES),
        "primaryNodeTypes": sorted(PRIMARY_NODE_TYPES),
        "limit": limit,
    }


@router.post("/knowledge-nodes")
def create_knowledge_node(
    body: KnowledgeNodeCreateBody,
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.org_knowledge_nodes_service import create_knowledge_node as create_node

    client = _supabase(settings)
    try:
        row = create_node(
            client,
            org_id,
            node_type=body.node_type,
            name=body.name,
            attributes=body.attributes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if not row:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="knowledge node create failed",
        )
    return {"node": row, "orgId": org_id}


@router.patch("/knowledge-nodes/{node_id}")
def update_knowledge_node(
    node_id: str,
    body: KnowledgeNodeUpdateBody,
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.org_knowledge_nodes_service import update_knowledge_node as update_node

    client = _supabase(settings)
    try:
        row = update_node(
            client,
            org_id,
            node_id,
            node_type=body.node_type,
            name=body.name,
            attributes=body.attributes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="node not found")
    return {"node": row, "orgId": org_id}


@router.delete("/knowledge-nodes/{node_id}")
def delete_knowledge_node(
    node_id: str,
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.org_knowledge_nodes_service import delete_knowledge_node as delete_node

    client = _supabase(settings)
    ok = delete_node(client, org_id, node_id)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="knowledge node delete failed",
        )
    return {"ok": True, "id": node_id, "orgId": org_id}


@router.get("/evaluations")
async def get_response_evaluations(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    since_days: int | None = Query(default=None, ge=1, le=365, alias="sinceDays"),
) -> dict[str, Any]:
    """Org-scoped v7 response evaluations and retrieval ranker status."""
    return await load_admin_response_evaluations(
        settings,
        org_id,
        limit=limit,
        offset=offset,
        since_days=since_days,
    )


@router.get("/outcomes")
async def get_outcome_summaries(
    org_id: Annotated[str, Depends(get_org_context)],
    _member: Annotated[tuple, Depends(require_org_member)],
    settings: Settings = Depends(get_settings),
    period_days: int = Query(default=7, ge=1, le=90, alias="periodDays"),
) -> dict[str, Any]:
    """v8 correlational outcomes plus unified intelligence outcome events.

    Intelligence redesign Phase 1 (2026-09-11): read-only org-level outcome
    analytics for the Overview page — any org member, not admin-only. This is
    the same aggregate data already surfaced (with no admin check at the
    frontend) on /intelligence and /intelligence/reports; this endpoint was
    the actual, previously-unnoticed 403 gate for non-admin viewers of both.
    """
    service = get_outcome_attribution_service(settings)
    v8 = await service.load_admin_outcomes_snapshot(org_id, settings=settings)
    unified = await get_outcome_learning_service(settings).load_admin_outcomes_summary(
        org_id, period_days=period_days
    )
    return {"v8_outcome_attribution": v8, **unified}


@router.get("/outcomes/delivery")
async def get_outcome_delivery(
    org_id: Annotated[str, Depends(get_org_context)],
    _member: Annotated[tuple, Depends(require_org_member)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Read-only, tenant-scoped proof of the effective learning delivery path."""
    import asyncio

    from app.services.outcome_learning_handler import learning_delivery_status
    from app.workflows.repository import get_supabase_client

    if not org_id:
        raise HTTPException(status_code=403, detail="Organization context required")
    return await asyncio.to_thread(
        learning_delivery_status, get_supabase_client(settings), settings, org_id=org_id
    )


@router.get("/outcomes/trace")
async def get_assignment_outcome_trace(
    org_id: Annotated[str, Depends(get_org_context)],
    _member: Annotated[tuple, Depends(require_org_member)],
    settings: Settings = Depends(get_settings),
    job_id: str = Query(..., alias="jobId", min_length=1, max_length=64),
) -> dict[str, Any]:
    """Read-only: one assignment's outcome run and whether learning received it."""
    import asyncio

    from app.services.outcome_learning_handler import assignment_outcome_trace
    from app.workflows.repository import get_supabase_client

    if not org_id:
        raise HTTPException(status_code=403, detail="Organization context required")
    trace = await asyncio.to_thread(
        assignment_outcome_trace, get_supabase_client(settings), org_id=org_id, job_id=job_id
    )
    if not trace["found"]:
        raise HTTPException(status_code=404, detail="Assignment not found")
    return trace


@router.get("/evaluations/intelligence")
async def get_intelligence_evaluations(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    period_days: int = Query(default=7, ge=1, le=90, alias="periodDays"),
) -> dict[str, Any]:
    return await get_intelligence_evaluation_service(settings).load_admin_evaluations_summary(
        org_id, period_days=period_days
    )


@router.get("/routing")
async def get_routing_summary(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.workflows.repository import get_supabase_client

    client = get_supabase_client(settings)
    events = await get_outcome_learning_service(settings)._fetch_events(org_id)
    model_distribution: dict[str, int] = {}
    confidence_bands: dict[str, int] = {"high": 0, "medium": 0, "low": 0, "insufficient": 0}
    confidences: list[float] = []
    escalations = 0
    trust = get_ai_trust_layer()
    for row in events:
        model = str(row.get("model_name") or "unknown")
        model_distribution[model] = model_distribution.get(model, 0) + 1
        score = row.get("confidence_score")
        if score is not None:
            confidences.append(float(score))
            band = trust.confidence_band(float(score))
            confidence_bands[band] = confidence_bands.get(band, 0) + 1
        if row.get("outcome_event") == "approval_required":
            escalations += 1
    guardrail_count = 0
    try:
        guard = (
            client.table("guardrail_events")
            .select("id", count="exact")
            .eq("org_id", org_id)
            .execute()
        )
        guardrail_count = int(guard.count or 0)
    except Exception:  # noqa: BLE001
        pass
    return {
        "routing_decisions_24h": len(events),
        "escalations_to_human": escalations + guardrail_count,
        "model_distribution": model_distribution,
        "confidence_band_distribution": confidence_bands,
        "avg_confidence": round(sum(confidences) / len(confidences), 4) if confidences else None,
        "strategy_performance": await get_strategy_performance_ledger(settings).load_admin_summary(org_id),
        "learning_signals": await get_learning_signal_aggregator(settings).load_summary(org_id),
    }


@router.get("/learning/signals/summary")
async def get_learning_signals_summary(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    since_days: int = Query(default=30, ge=1, le=365, alias="sinceDays"),
) -> dict[str, Any]:
    from app.services.learning_signal_aggregator import get_learning_signal_aggregator

    return await get_learning_signal_aggregator(settings).load_summary(org_id, since_days=since_days)


@router.get("/strategy-performance")
async def get_strategy_performance(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ledger = get_strategy_performance_ledger(settings)
    return {
        "summary": await ledger.load_admin_summary(org_id),
        "model_outcome_scores": await ledger.load_model_outcome_scores(org_id),
    }


@router.get("/adaptive-learning")
async def get_adaptive_learning_summary(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.adaptive_learning_service import get_adaptive_learning_service

    return await get_adaptive_learning_service(settings).get_admin_summary(org_id)


@router.get("/meta-learning")
async def get_meta_learning_summary(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.meta_learning_service import get_meta_learning_service

    return await get_meta_learning_service(settings).get_meta_learning_summary(org_id)


@router.get("/knowledge-freshness")
async def get_knowledge_freshness_summary(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.knowledge_freshness_service import get_knowledge_freshness_service

    return await get_knowledge_freshness_service(settings).load_admin_summary(org_id)


@router.get("/domain-optimization")
async def get_domain_optimization_summary(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    refresh: bool = Query(default=False, description="Re-evaluate advisory recommendations"),
) -> dict[str, Any]:
    from app.services.domain_optimization_engine import get_domain_optimization_engine

    return await get_domain_optimization_engine(settings).get_admin_summary(org_id, refresh=refresh)


@router.get("/predictive-ops/domain/{domain}")
async def get_predictive_ops_domain(
    domain: str,
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.predictive_operations_engine import get_predictive_operations_engine

    return await get_predictive_operations_engine(settings).run_domain_predictions(org_id, domain)


@router.post("/predictive-ops/support/tickets/{ticket_id}/warning")
async def ticket_sla_warning(
    ticket_id: str,
    request: Request,
    admin: Annotated[tuple, Depends(require_admin)],
    environment: Annotated[str, Depends(get_environment_context)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Advisory only. The caller cannot submit features, history, clocks or deadlines."""
    store = getattr(request.app.state, "ticket_warning_store", None)
    if store is None:
        raise HTTPException(status_code=404, detail="Ticket warning source unavailable")
    from app.services.ticket_sla_warning import evaluate_ticket

    _, org = admin
    return await evaluate_ticket(store, settings, org, environment, ticket_id)


@router.get("/predictive-ops/resource-plan")
async def get_operational_resource_plan(
    admin: Annotated[tuple, Depends(require_admin)],
    environment: Annotated[str, Depends(get_environment_context)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.predictive_operations_engine import get_predictive_operations_engine

    _user, org_id = admin
    return await get_predictive_operations_engine(settings).operational_resource_plan(org_id, environment)


@router.get("/learning/bandit-status")
async def get_bandit_status(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Tabular bandit v3 status — cluster-segment UCB with v2 fallback, not neural RL."""
    from app.services.long_horizon_policy_service import get_long_horizon_status
    from app.services.rl_policy_gate import get_rl_policy_status

    ledger = get_strategy_performance_ledger(settings)
    long_horizon = await get_long_horizon_status(org_id=org_id)
    return {
        **get_rl_policy_status(),
        "summary": await ledger.load_admin_summary(org_id),
        "long_horizon": long_horizon,
    }


@router.get("/learning/memory-conflicts")
def get_memory_conflicts(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.agent_memory_service import list_org_memory_conflicts
    from app.workflows.repository import get_supabase_client

    client = get_supabase_client(settings)
    return list_org_memory_conflicts(client, org_id)


@router.get("/learning/live-dashboard")
async def get_learning_live_dashboard(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Combined live learning metrics for command center surfaces."""
    from app.services.agent_memory_service import list_org_memory_conflicts
    from app.services.long_horizon_policy_service import get_long_horizon_status
    from app.services.rl_policy_gate import get_rl_policy_status
    from app.services.training_signal_service import get_training_signal_service
    from app.workflows.repository import get_supabase_client

    client = get_supabase_client(settings)

    training = get_training_signal_service(settings)
    readiness = await training.get_training_readiness(org_id)
    ledger = get_strategy_performance_ledger(settings)
    bandit_summary = await ledger.load_admin_summary(org_id)
    memory_conflicts = list_org_memory_conflicts(client, org_id)
    long_horizon = await get_long_horizon_status(org_id=org_id)
    ready_models = [
        name
        for name, info in readiness.get("by_model", {}).items()
        if info.get("status") == "ready"
    ]
    dashboard = {
        "training_readiness": readiness,
        "ready_model_count": len(ready_models),
        "ready_models": ready_models,
        "bandit": {
            **get_rl_policy_status(),
            "summary": bandit_summary,
        },
        "memory_conflicts": memory_conflicts,
        "long_horizon": long_horizon,
        "scope_note": "Live dashboard: tabular bandit v3 (cluster-segment UCB + v2 fallback) + memory conflict surfacing are complete. Neural RL, world models, and federated learning remain gated.",
    }
    if getattr(settings, "domain_adaptive_learning_enabled", False):
        from app.services.adaptive_learning_service import get_adaptive_learning_service
        from app.services.meta_learning_service import get_meta_learning_service
        from app.services.knowledge_freshness_service import get_knowledge_freshness_service
        from app.services.domain_optimization_engine import get_domain_optimization_engine

        dashboard["adaptive_learning"] = await get_adaptive_learning_service(settings).get_admin_summary(org_id)
        dashboard["meta_learning"] = await get_meta_learning_service(settings).get_meta_learning_summary(org_id)
        dashboard["knowledge_freshness"] = await get_knowledge_freshness_service(settings).load_admin_summary(
            org_id,
            client=client,
        )
        dashboard["domain_optimization"] = await get_domain_optimization_engine(settings).get_admin_summary(org_id)
    return dashboard


@router.get("/simulations")
async def get_simulations_summary(
    org_id: Annotated[str, Depends(get_org_context)],
    _member: Annotated[tuple, Depends(require_org_member)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Intelligence redesign Phase 1 (2026-09-11): Overview-page read data, org member not admin-only."""
    return await get_simulation_service(settings).load_admin_simulations_summary(org_id)


@router.get("/trust-summary")
async def get_trust_summary(
    org_id: Annotated[str, Depends(get_org_context)],
    _member: Annotated[tuple, Depends(require_org_member)],
    settings: Settings = Depends(get_settings),
    period_days: int = Query(default=7, ge=1, le=90, alias="periodDays"),
) -> dict[str, Any]:
    """Intelligence redesign Phase 1 (2026-09-11): Overview-page read data, org member not admin-only."""
    events = await get_outcome_learning_service(settings)._fetch_events(org_id)
    confidences = [float(r["confidence_score"]) for r in events if r.get("confidence_score") is not None]
    trust = get_ai_trust_layer()
    low = sum(1 for c in confidences if trust.confidence_band(c) in {"low", "insufficient"})
    advisory = sum(1 for r in events if r.get("outcome_event") == "recommendation_created")
    from app.services.confidence_honesty import (
        CONFIDENCE_SOURCE_INSUFFICIENT,
        CONFIDENCE_SOURCE_OUTCOME,
        label_confidence,
    )

    if confidences:
        conf_meta = label_confidence(
            round(sum(confidences) / len(confidences), 4),
            source=CONFIDENCE_SOURCE_OUTCOME,
            is_estimate=False,
        )
    else:
        conf_meta = label_confidence(None, source=CONFIDENCE_SOURCE_INSUFFICIENT)
    payload = {
        "avg_confidence": conf_meta["confidence"],
        **{k: v for k, v in conf_meta.items() if k != "confidence"},
        "low_confidence_rate": round(low / len(confidences), 4) if confidences else None,
        "missing_context_rate": None,
        "advisory_only_rate": round(advisory / max(len(events), 1), 4),
        "sources_cited_rate": None,
        "period_days": period_days,
        # avg is computed from stored outcome scores — not a catalog TRAINED badge.
        "avg_confidence_note": (
            "Computed from outcome confidence_score samples"
            if confidences
            else "No outcome confidence samples in window"
        ),
    }
    if getattr(settings, "domain_adaptive_learning_enabled", False):
        from app.services.knowledge_freshness_service import get_knowledge_freshness_service
        from app.services.domain_optimization_engine import get_domain_optimization_engine

        freshness = await get_knowledge_freshness_service(settings).load_admin_summary(org_id)
        optimization = await get_domain_optimization_engine(settings).get_admin_summary(org_id)
        _, warnings, freshness_envelope = trust.build_knowledge_freshness_envelope(
            {"freshness_trust_warnings": freshness.get("recommended_actions", [])}
        )
        payload["trust_metadata"] = trust.build_optimization_trust_metadata(
            freshness_envelope={
                **freshness_envelope,
                "stale_source_count": len(freshness.get("stale_sources") or []),
                "inaccessible_source_count": len(freshness.get("inaccessible_sources") or []),
            },
            optimization_summary=optimization,
        )
        payload["stale_source_warnings"] = warnings
    return payload


@router.get("/training-readiness")
async def get_training_readiness(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return await get_training_signal_service(settings).get_training_readiness(org_id)


class IntelligenceEngineSettingsUpdate(BaseModel):
    validation_enabled: bool | None = None
    reranking_enabled: bool | None = None
    confidence_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    max_chunks: int | None = Field(default=None, ge=1, le=50)
    connector_timeout_seconds: int | None = Field(default=None, ge=5, le=300)
    performance_mode: str | None = None
    standing_investigators_enabled: bool | None = None


class AcceptProcessSequenceRequest(BaseModel):
    department: str | None = None
    process_name: str | None = Field(default=None, alias="processName")

    model_config = {"populate_by_name": True}


class PerformanceModeUpdate(BaseModel):
    mode: str = Field(..., pattern="^(speed_priority|balanced|accuracy_priority)$")


@router.get("/engine-settings")
async def get_engine_settings(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    current = await load_intelligence_engine_settings(org_id, settings)
    return {
        "validationEnabled": current.validation_enabled,
        "rerankingEnabled": current.reranking_enabled,
        "confidenceThreshold": current.confidence_threshold,
        "maxChunks": current.max_chunks,
        "connectorTimeoutSeconds": current.connector_timeout_seconds,
        "performanceMode": current.performance_mode,
        "standingInvestigatorsEnabled": current.standing_investigators_enabled,
    }


@router.patch("/engine-settings")
async def update_engine_settings(
    body: IntelligenceEngineSettingsUpdate,
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    payload = body.model_dump(exclude_none=True)
    saved = await save_intelligence_engine_settings(org_id, settings, payload)
    return {
        "validationEnabled": saved.validation_enabled,
        "rerankingEnabled": saved.reranking_enabled,
        "confidenceThreshold": saved.confidence_threshold,
        "maxChunks": saved.max_chunks,
        "connectorTimeoutSeconds": saved.connector_timeout_seconds,
        "performanceMode": saved.performance_mode,
        "standingInvestigatorsEnabled": saved.standing_investigators_enabled,
    }


@router.get("/performance-mode")
async def get_performance_mode(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    current = await load_intelligence_engine_settings(org_id, settings)
    return {"mode": current.performance_mode}


@router.patch("/performance-mode")
async def update_performance_mode(
    body: PerformanceModeUpdate,
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    if body.mode not in PERFORMANCE_MODES:
        return {"mode": "balanced"}
    saved = await save_intelligence_engine_settings(org_id, settings, {"performance_mode": body.mode})
    return {"mode": saved.performance_mode}


@router.get("/business-impact")
async def get_business_impact_snapshot(
    org_id: Annotated[str, Depends(get_org_context)],
    _member: Annotated[tuple, Depends(require_org_member)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Revenue Risk Radar + Business Impact Score over existing v8/v10 signals.

    Intelligence redesign Phase 1 (2026-09-11): org-scoped business-outcome
    analytics for the new Performance destination -- org member, not admin-only.
    """
    return await load_business_impact_snapshot(org_id, settings=settings)


@router.get("/connector-writes")
async def get_connector_writes_ops(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    period_days: int = Query(default=7, ge=1, le=90, alias="periodDays"),
) -> dict[str, Any]:
    """Connector invoke ops: requested/completed/failed rates + spike banners."""
    from app.services.connector_ops_metrics_service import load_connector_ops_metrics

    return await load_connector_ops_metrics(org_id, period_days=period_days, settings=settings)


@router.get("/performance")
async def get_performance_dashboard(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    period: str = Query(default="24h", pattern="^(1h|24h|7d)$"),
) -> dict[str, Any]:
    return await load_performance_dashboard(settings, org_id, period=period)


@router.get("/golden-signals")
async def get_golden_signals(
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    period: str = Query(default="24h", pattern="^(1h|24h|7d)$"),
) -> dict[str, Any]:
    """Platform ops golden signals: deploy smoke, fallthrough rate, hardening smoke."""
    from app.services.golden_signals_service import load_golden_signals_dashboard

    return await load_golden_signals_dashboard(settings, period=period)


@router.get("/knowledge-graph")
async def get_knowledge_graph_admin(
    org_id: Annotated[str, Depends(get_org_context)],
    # Intelligence redesign Phase 3 (2026-09-11): aggregate counts only
    # (entity_count/relationship_count/type lists), no raw entity/relationship
    # content — same category of org-scoped read analytics as the outcomes/
    # trust-summary/business-impact fix in Phase 1. `.../traverse` below stays
    # admin-gated since it returns specific entity-by-id graph data.
    _member: Annotated[tuple, Depends(require_org_member)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.knowledge_graph_service import get_knowledge_graph_service

    return await get_knowledge_graph_service().get_admin_summary(org_id, settings=settings)


@router.get("/knowledge-graph/traverse")
async def traverse_knowledge_graph_admin(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    entity_type: str = Query(..., alias="entityType"),
    entity_id: str = Query(..., alias="entityId"),
    max_hops: int = Query(default=2, ge=1, le=3, alias="maxHops"),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.knowledge_graph_service import get_knowledge_graph_service

    return await get_knowledge_graph_service().traverse_multi_hop(
        org_id,
        entity_type.strip(),
        entity_id.strip(),
        max_hops=max_hops,
        settings=settings,
    )


@router.get("/process-mining")
async def get_process_mining_admin(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.process_mining_service import get_process_mining_service

    return await get_process_mining_service(settings).get_process_intelligence_summary(org_id)


@router.post("/process-mining/suggest-sequences")
async def suggest_process_sequences_admin(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """SUGGEST-ONLY: write process_sequence rows to optimization_suggestions (pending_review)."""
    from app.services.process_mining_service import get_process_mining_service

    return await get_process_mining_service(settings).suggest_process_sequences(org_id)


@router.post("/process-mining/suggestions/{suggestion_id}/accept")
async def accept_process_sequence_suggestion_admin(
    suggestion_id: str,
    org_id: Annotated[str, Depends(get_org_context)],
    admin: Annotated[tuple, Depends(require_admin)],
    body: AcceptProcessSequenceRequest | None = None,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Admin accept → copy into organization_process_inventory. Never auto-adopt."""
    from app.services.process_mining_service import get_process_mining_service

    user, _org = admin
    user_id = str(user.get("user_id") or user.get("id") or "") or None
    payload = body or AcceptProcessSequenceRequest()
    try:
        return await get_process_mining_service(settings).accept_process_sequence_suggestion(
            org_id,
            suggestion_id,
            reviewed_by=user_id,
            department=payload.department,
            process_name=payload.process_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/world-model-status")
async def get_world_model_status_admin(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
) -> dict[str, Any]:
    from app.ml.world_models import WorldModelScaffold

    return await WorldModelScaffold().check_activation_status(org_id)


@router.get("/research-monitors")
async def get_research_monitors_admin(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.research_service import get_research_service
    from app.workflows.repository import get_supabase_client

    client = get_supabase_client(settings)
    try:
        rows = (
            client.table("research_monitors")
            .select("*")
            .eq("org_id", org_id)
            .eq("enabled", True)
            .execute()
            .data
            or []
        )
    except Exception:
        rows = []
    topics = [str(r.get("topic") or "") for r in rows]
    trending = []
    research = get_research_service(settings)
    for topic in topics[:5]:
        trending.extend(await research.detect_trends(org_id, topic))
    return {
        "active_monitors": len(rows),
        "topics": topics,
        "last_findings_summary": [
            {"topic": r.get("topic"), "lastCheckedAt": r.get("last_checked_at")} for r in rows[:10]
        ],
        "trending_topics": trending[:10],
        "advisory_only": True,
    }


@router.get("/consensus-history")
def get_consensus_history_admin(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from datetime import datetime, timedelta, timezone
    from app.workflows.repository import get_supabase_client

    client = get_supabase_client(settings)
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    try:
        rows = (
            client.table("intelligence_consensus_deliberations")
            .select("*")
            .eq("org_id", org_id)
            .gte("created_at", since)
            .order("created_at", desc=True)
            .limit(50)
            .execute()
            .data
            or []
        )
    except Exception:
        rows = []
    recent = [
        {
            "recommendation_summary": r.get("recommendation_summary"),
            "confidence": r.get("confidence"),
            "vote_breakdown": r.get("vote_breakdown") or {},
            "minority_opinions": r.get("minority_opinions") or [],
            "timestamp": r.get("created_at"),
        }
        for r in rows
    ]
    confidences = [float(r.get("confidence") or 0) for r in rows if r.get("confidence") is not None]
    return {
        "recent_deliberations": recent,
        "consensus_trigger_rate_7d": round(len(rows) / 7.0, 4),
        "avg_confidence": round(sum(confidences) / len(confidences), 4) if confidences else 0.0,
        "advisory_only": True,
    }


@router.post("/ml-upgrades/run")
async def run_ml_upgrades(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.ml_upgrade_service import get_ml_upgrade_service

    return await get_ml_upgrade_service(settings).run_all_upgrades(org_id)


@router.get("/process-conformance")
async def get_process_conformance_admin(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.process_mining_service import get_process_mining_service

    report = await get_process_mining_service(settings).check_process_conformance(org_id)
    return {"status": "ok", "report": report, "advisory_only": True}
