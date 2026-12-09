"""v6 one-hop entity relationship traversal and prompt context."""
from __future__ import annotations

from typing import Any

from app.config import Settings, get_settings
from app.core.io_pool import run_io
from app.core.logging import get_logger
from app.services.entity_relationship_builder import (
    BUSINESS_ENTITY_TYPES,
    ENTITY_DEPARTMENT,
    ENTITY_GLOSSARY,
    ENTITY_QUERY_CLUSTER,
    ENTITY_AGENT,
    ENTITY_WORKFLOW_RUN,
    _load_glossary_terms,
    _text_contains_term,
    rebuild_org_entity_relationships,
)
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)

_MAX_PROMPT_RELATED = 5


def without_unscoped_cluster_edges(query: Any) -> Any:
    """Filter cluster endpoints before a decision-facing graph query is capped."""
    return query.neq("source_entity_type", ENTITY_QUERY_CLUSTER).neq(
        "target_entity_type", ENTITY_QUERY_CLUSTER,
    )


def has_unscoped_cluster_endpoint(edge: dict[str, Any]) -> bool:
    return (
        edge.get("source_entity_type") == ENTITY_QUERY_CLUSTER
        or edge.get("target_entity_type") == ENTITY_QUERY_CLUSTER
    )


async def get_related_entities(
    org_id: str,
    entity_type: str,
    entity_id: str,
    *,
    max_results: int = 5,
    exclude_unscoped_query_clusters: bool = False,
    settings: Settings | None = None,
    client: Any | None = None,
) -> list[dict[str, Any]]:
    """One-hop neighbors only, ordered by confidence then evidence_count."""
    if exclude_unscoped_query_clusters and entity_type == ENTITY_QUERY_CLUSTER:
        return []
    active_settings = settings or get_settings()
    db = client or get_supabase_client(active_settings)
    limit = max(1, min(int(max_results), 25))

    outgoing_result = await run_io(lambda: (
        db.table("org_entity_relationships")
        .select("*")
        .eq("org_id", org_id)
        .eq("source_entity_type", entity_type)
        .eq("source_entity_id", entity_id)
        .is_("archived_at", "null")
        .execute()
    ))
    outgoing = outgoing_result.data or []
    incoming_result = await run_io(lambda: (
        db.table("org_entity_relationships")
        .select("*")
        .eq("org_id", org_id)
        .eq("target_entity_type", entity_type)
        .eq("target_entity_id", entity_id)
        .is_("archived_at", "null")
        .execute()
    ))
    incoming = incoming_result.data or []

    from app.services.confidence_honesty import (
        CONFIDENCE_SOURCE_EDGE_HEURISTIC,
        label_confidence,
    )

    related: list[dict[str, Any]] = []
    for row in outgoing:
        if exclude_unscoped_query_clusters and has_unscoped_cluster_endpoint(row):
            continue
        # Stored edge confidence is always a builder heuristic estimate (Module C).
        raw_out = row.get("confidence")
        labeled = label_confidence(
            float(raw_out) if raw_out is not None else None,
            source=CONFIDENCE_SOURCE_EDGE_HEURISTIC,
            is_estimate=True,
        )
        related.append(
            {
                "direction": "outgoing",
                "relationshipType": row.get("relationship_type"),
                "entityType": row.get("target_entity_type"),
                "entityId": row.get("target_entity_id"),
                **labeled,
                "evidenceCount": int(row.get("evidence_count") or 0),
            }
        )
    for row in incoming:
        if exclude_unscoped_query_clusters and has_unscoped_cluster_endpoint(row):
            continue
        raw_in = row.get("confidence")
        labeled = label_confidence(
            float(raw_in) if raw_in is not None else None,
            source=CONFIDENCE_SOURCE_EDGE_HEURISTIC,
            is_estimate=True,
        )
        related.append(
            {
                "direction": "incoming",
                "relationshipType": row.get("relationship_type"),
                "entityType": row.get("source_entity_type"),
                "entityId": row.get("source_entity_id"),
                **labeled,
                "evidenceCount": int(row.get("evidence_count") or 0),
            }
        )

    related.sort(
        key=lambda item: (
            float(item["confidence"]) if item.get("confidence") is not None else -1.0,
            int(item.get("evidenceCount") or 0),
        ),
        reverse=True,
    )
    return related[:limit]


def find_matching_glossary_terms(
    text: str,
    glossary_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Match task/query text against v3 glossary vocabulary (no new NER)."""
    matches: list[dict[str, Any]] = []
    for row in glossary_rows:
        term = str(row.get("term") or "")
        if term and _text_contains_term(text, term):
            matches.append(row)
    matches.sort(key=lambda row: int(row.get("frequency") or 0), reverse=True)
    return matches


async def _resolve_entity_label(
    db: Any,
    org_id: str,
    entity_type: str,
    entity_id: str,
    glossary_by_id: dict[str, dict[str, Any]],
) -> str:
    if entity_type == ENTITY_GLOSSARY:
        row = glossary_by_id.get(entity_id)
        return str(row.get("term") or entity_id) if row else entity_id
    if entity_type == ENTITY_DEPARTMENT:
        # Department edges often use slug ids (e.g. "sales"), not UUID PK rows.
        try:
            rows = (
                db.table("departments")
                .select("name")
                .eq("org_id", org_id)
                .eq("id", entity_id)
                .limit(1)
                .execute()
                .data
                or []
            )
            if rows:
                return str(rows[0].get("name") or entity_id)
        except Exception:  # noqa: BLE001 — non-UUID slug lookups must not 500 the API
            logger.debug(
                "department_label_lookup_skipped org_id=%s entity_id=%s",
                org_id,
                entity_id,
            )
        return entity_id
    if entity_type == ENTITY_AGENT:
        rows = (
            db.table("agents")
            .select("name")
            .eq("org_id", org_id)
            .eq("id", entity_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if rows:
            return str(rows[0].get("name") or entity_id)
        return entity_id
    if entity_type == ENTITY_QUERY_CLUSTER:
        rows = (
            db.table("org_query_clusters")
            .select("cluster_label")
            .eq("org_id", org_id)
            .eq("id", entity_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if rows:
            return str(rows[0].get("cluster_label") or entity_id)
        return entity_id
    if entity_type in BUSINESS_ENTITY_TYPES or entity_type == ENTITY_WORKFLOW_RUN:
        try:
            kn_rows = (
                db.table("org_knowledge_nodes")
                .select("name")
                .eq("org_id", org_id)
                .eq("id", entity_id)
                .limit(1)
                .execute()
                .data
                or []
            )
            if kn_rows:
                return str(kn_rows[0].get("name") or entity_id)
        except Exception:  # noqa: BLE001
            logger.debug(
                "knowledge_node_label_lookup_skipped org_id=%s entity_id=%s",
                org_id,
                entity_id,
            )
        eid = str(entity_id or "")
        if eid.startswith("smoke-") or "smoke-" in eid:
            suffix = eid.split("-")[-1] if "-" in eid else eid[-4:]
            type_label = entity_type.replace("_", " ").strip().title() or "Entity"
            return f"Smoke test {type_label} ({suffix})"
        type_label = entity_type.replace("_", " ").strip().title() or "Entity"
        if len(eid) > 24:
            return f"{type_label} ({eid[:8]}…)"
        return f"{type_label} {eid}".strip()
    return entity_id


async def build_entity_context_section(
    org_id: str,
    task_text: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
) -> str:
    """
    Optional prompt section when task references a known glossary term.
    Returns empty string when no match — silent no-op for unrelated queries.
    """
    active_settings = settings or get_settings()
    db = client or get_supabase_client(active_settings)
    if not (task_text or "").strip():
        return ""

    glossary = _load_glossary_terms(db, org_id)
    matches = find_matching_glossary_terms(task_text, glossary)
    if not matches:
        return ""

    glossary_by_id = {str(row["id"]): row for row in glossary if row.get("id")}
    lines: list[str] = []
    seen_terms: set[str] = set()
    for term_row in matches[:2]:
        term_id = str(term_row["id"])
        if term_id in seen_terms:
            continue
        seen_terms.add(term_id)
        term = str(term_row.get("term") or "")
        related = await get_related_entities(
            org_id,
            ENTITY_GLOSSARY,
            term_id,
            max_results=_MAX_PROMPT_RELATED,
            # Cluster-derived edges cannot attest current consent or exact
            # environment. Keep them out before top-k and label resolution.
            exclude_unscoped_query_clusters=True,
            settings=active_settings,
            client=db,
        )
        if not related:
            dept = term_row.get("associated_department")
            if dept:
                lines.append(f"- '{term}' is associated with the {dept} department (from glossary).")
            continue

        rel_bits: list[str] = []
        for rel in related[:_MAX_PROMPT_RELATED]:
            label = await _resolve_entity_label(
                db,
                org_id,
                str(rel["entityType"]),
                str(rel["entityId"]),
                glossary_by_id,
            )
            conf = rel.get("confidence")
            conf_txt = f"{float(conf):.2f}" if conf is not None else "n/a"
            rel_bits.append(
                f"{rel['relationshipType']} → {rel['entityType']} '{label}' "
                f"(evidence={rel['evidenceCount']}, confidence={conf_txt})"
            )
        lines.append(f"- '{term}': " + "; ".join(rel_bits))

    if not lines:
        return ""
    return "## Related Entities (one hop)\n" + "\n".join(lines)


async def list_relationships_for_entity(
    org_id: str,
    entity_type: str,
    entity_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Admin helper: one-hop related entities with labels."""
    active_settings = settings or get_settings()
    db = client or get_supabase_client(active_settings)
    glossary = _load_glossary_terms(db, org_id)
    glossary_by_id = {str(row["id"]): row for row in glossary if row.get("id")}
    related = await get_related_entities(
        org_id,
        entity_type,
        entity_id,
        max_results=25,
        settings=active_settings,
        client=db,
    )
    enriched: list[dict[str, Any]] = []
    for rel in related:
        label = await _resolve_entity_label(
            db,
            org_id,
            str(rel["entityType"]),
            str(rel["entityId"]),
            glossary_by_id,
        )
        enriched.append({**rel, "entityLabel": label})
    return {
        "entityType": entity_type,
        "entityId": entity_id,
        "relationships": enriched,
    }


async def load_entity_relationships_snapshot(
    org_id: str,
    *,
    settings: Settings | None = None,
    client: Any | None = None,
    limit: int = 100,
    include_archived: bool = False,
) -> dict[str, Any]:
    db = client or get_supabase_client(settings or get_settings())
    query = (
        db.table("org_entity_relationships")
        .select("*")
        .eq("org_id", org_id)
        .order("last_observed_at", desc=True)
        .limit(limit)
    )
    if not include_archived:
        query = query.is_("archived_at", "null")
    rows = query.execute().data or []
    glossary = _load_glossary_terms(db, org_id)
    glossary_by_id = {str(row["id"]): row for row in glossary if row.get("id")}
    departments = {
        str(row.get("associated_department") or ""): row
        for row in glossary
        if row.get("associated_department")
    }
    from app.services.confidence_honesty import (
        CONFIDENCE_SOURCE_EDGE_HEURISTIC,
        label_confidence,
    )

    label_cache: dict[tuple[str, str], str] = {}

    async def cached_label(entity_type: str, entity_id: str) -> str:
        key = (str(entity_type or ""), str(entity_id or ""))
        if key not in label_cache:
            label_cache[key] = await _resolve_entity_label(
                db,
                org_id,
                key[0],
                key[1],
                glossary_by_id,
            )
        return label_cache[key]

    labeled_rows: list[dict[str, Any]] = []
    for row in rows:
        raw = row.get("confidence")
        labeled = label_confidence(
            float(raw) if raw is not None else None,
            source=CONFIDENCE_SOURCE_EDGE_HEURISTIC,
            is_estimate=True,
        )
        source_type = str(row.get("source_entity_type") or "")
        source_id = str(row.get("source_entity_id") or "")
        target_type = str(row.get("target_entity_type") or "")
        target_id = str(row.get("target_entity_id") or "")
        source_label = await cached_label(source_type, source_id)
        target_label = await cached_label(target_type, target_id)
        labeled_rows.append(
            {
                **row,
                **labeled,
                "source_label": source_label,
                "target_label": target_label,
            }
        )
    return {
        "total": len(labeled_rows),
        "relationships": labeled_rows,
        "glossaryTerms": glossary,
        "departments": sorted(departments.keys()),
        "glossaryById": {
            gid: str(row.get("term") or "")
            for gid, row in glossary_by_id.items()
        },
        "includeArchived": include_archived,
    }


async def set_entity_relationship_archived(
    org_id: str,
    relationship_id: str,
    *,
    archived: bool,
    settings: Settings | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Soft-archive or restore a relationship edge for the Learning UI."""
    from datetime import datetime, timezone

    db = client or get_supabase_client(settings or get_settings())
    rid = str(relationship_id or "").strip()
    if not rid:
        return {"ok": False, "error": "missing_id"}
    stamp = datetime.now(timezone.utc).isoformat() if archived else None
    updated = (
        db.table("org_entity_relationships")
        .update({"archived_at": stamp})
        .eq("org_id", org_id)
        .eq("id", rid)
        .execute()
        .data
        or []
    )
    if not updated:
        return {"ok": False, "error": "not_found"}
    return {
        "ok": True,
        "id": rid,
        "archived": archived,
        "archivedAt": updated[0].get("archived_at"),
    }
