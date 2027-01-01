"""Agent knowledge source assignments — CRUD, sync freshness, config merge."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.rag.access import ASSIGNED_SOURCE, document_source_id
from app.services.agent_memory_service import ensure_agent_in_org
from app.services.confidence_honesty import CONFIDENCE_SOURCE_HEURISTIC, label_confidence
from app.services.knowledge_source_types import build_sync_rules, normalize_source_type, validate_source_type, validate_sync_frequency
from app.core.safe_dict import safe_normalize_stored_dict

logger = get_logger(__name__)

FRESHNESS_STALE_HOURS = 72


class AgentKnowledgeAssignmentService:
    """Runtime knowledge ownership per agent — DB assignments + legacy config."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def list_assignments(self, client: Any, org_id: str, agent_id: str) -> list[dict[str, Any]]:
        ensure_agent_in_org(client, org_id, agent_id)
        rows = self._load_db_assignments(client, org_id, agent_id)
        if rows:
            return [self._serialize_row(row) for row in rows]
        agent = ensure_agent_in_org(client, org_id, agent_id)
        return self.resolve_assignments(agent)

    def assignments_as_started(self, client: Any, org_id: str, agent: dict[str, Any]) -> list[dict[str, Any]]:
        """For a step of a run that keeps its agents' settings (``agent_as_started``)."""
        from app.services.agent_as_started import AGENT_KEY, knowledge_at_start

        then = agent[AGENT_KEY]
        if not then.get("knowledge"):
            return self.resolve_assignments(agent)
        return [self._serialize_row(row) for row in knowledge_at_start(then, self._load_db_assignments(client, org_id, str(agent["id"])))]

    def resolve_assignments(self, agent: dict[str, Any]) -> list[dict[str, Any]]:
        config = agent.get("config") if isinstance(agent.get("config"), dict) else {}
        assignments: list[dict[str, Any]] = []
        for folder in config.get("reference_folders") or []:
            if isinstance(folder, dict):
                assignments.append(
                    self._serialize_row(
                        {
                            "agent_id": agent.get("id"),
                            "source_type": "folder",
                            "source_id": str(folder.get("id") or folder.get("path") or ""),
                            "label": folder.get("name") or folder.get("path") or "Folder",
                            "include_rules": folder.get("include_rules") or [],
                            "exclude_rules": folder.get("exclude_rules") or [],
                            "freshness_status": "unknown",
                            "enabled": True,
                        }
                    )
                )
                assignments[-1]["fromConfig"] = True
            elif isinstance(folder, str):
                assignments.append(
                    self._serialize_row(
                        {
                            "agent_id": agent.get("id"),
                            "source_type": "folder",
                            "source_id": folder,
                            "label": folder,
                            "freshness_status": "unknown",
                            "enabled": True,
                        }
                    )
                )
                assignments[-1]["fromConfig"] = True
        for pack in config.get("knowledge_packs") or []:
            if isinstance(pack, dict):
                assignments.append(
                    self._serialize_row(
                        {
                            "agent_id": agent.get("id"),
                            "source_type": "knowledge_pack",
                            "source_id": str(pack.get("id") or ""),
                            "label": pack.get("name") or pack.get("id") or "Knowledge pack",
                            "freshness_status": "unknown",
                            "enabled": True,
                        }
                    )
                )
                assignments[-1]["fromConfig"] = True
            elif isinstance(pack, str) and pack.strip():
                # Agent creator / PATCH may store bare pack ids (e.g. "pack.sales.core").
                assignments.append(
                    self._serialize_row(
                        {
                            "agent_id": agent.get("id"),
                            "source_type": "knowledge_pack",
                            "source_id": pack.strip(),
                            "label": pack.strip(),
                            "freshness_status": "unknown",
                            "enabled": True,
                        }
                    )
                )
                assignments[-1]["fromConfig"] = True
        for dataset in config.get("training_datasets") or config.get("datasets") or []:
            if isinstance(dataset, str) and dataset.strip():
                assignments.append(
                    self._serialize_row(
                        {
                            "agent_id": agent.get("id"),
                            "source_type": "dataset",
                            "source_id": dataset.strip(),
                            "label": dataset.strip(),
                            "freshness_status": "unknown",
                            "enabled": True,
                        }
                    )
                )
                assignments[-1]["fromConfig"] = True
            elif isinstance(dataset, dict):
                assignments.append(
                    self._serialize_row(
                        {
                            "agent_id": agent.get("id"),
                            "source_type": "dataset",
                            "source_id": str(dataset.get("id") or ""),
                            "label": dataset.get("name") or "Training dataset",
                            "freshness_status": "unknown",
                            "enabled": True,
                        }
                    )
                )
                assignments[-1]["fromConfig"] = True
        return assignments

    def create_assignment(
        self,
        client: Any,
        org_id: str,
        agent_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        ensure_agent_in_org(client, org_id, agent_id)
        rules = build_sync_rules(payload)
        source_type = validate_source_type(payload["source_type"])
        sync_frequency = validate_sync_frequency(rules.get("sync_frequency"))
        if source_type == ASSIGNED_SOURCE:
            payload = {**payload, "source_id": document_source_id(client, org_id, payload["source_id"])}
        row = {
            "org_id": org_id,
            "agent_id": agent_id,
            "source_type": source_type,
            "source_id": payload["source_id"],
            "label": payload["label"],
            "include_rules": rules["include_rules"],
            "exclude_rules": rules["exclude_rules"],
            "sync_schedule": payload.get("sync_schedule") or sync_frequency,
            "sync_frequency": sync_frequency,
            "sync_enabled": payload.get("sync_enabled", payload.get("syncEnabled", True)),
            "connector_id": payload.get("connector_id"),
            "workspace_id": payload.get("workspace_id"),
            "external_source_url": payload.get("external_source_url"),
            "owning_department": payload.get("owning_department"),
            "read_scope": payload.get("read_scope") or ["read"],
            "write_scope": payload.get("write_scope") or [],
            "learn_scope": payload.get("learn_scope") or ["read", "summarize"],
            "tags_required": rules["tags_required"],
            "tags_excluded": rules["tags_excluded"],
            "freshness_policy": rules["freshness_policy"],
            "permission_policy": rules["permission_policy"],
            "provenance_required": payload.get("provenance_required", True),
            "owner_user_id": payload.get("owner_user_id"),
            "created_by": payload.get("created_by"),
            "confidence_score": payload.get("confidence_score", 0.75),
            "confidence_weight": payload.get("confidence_weight", payload.get("confidenceWeight", 1.0)),
            "department": payload.get("department") or payload.get("owning_department"),
            "subdomain": payload.get("subdomain"),
            "freshness_status": payload.get("freshness_status") or "unknown",
            "enabled": payload.get("enabled", True),
            "metadata": payload.get("metadata") or {},
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            inserted = client.table("agent_knowledge_assignments").insert(row).execute()
        except Exception as exc:  # noqa: BLE001
            if "duplicate" in str(exc).lower() or "unique" in str(exc).lower():
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Assignment already exists") from exc
            if self._is_missing_table(exc):
                return self._create_config_assignment(client, org_id, agent_id, payload)
            raise
        if not inserted.data:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Insert failed")
        return self._serialize_row(inserted.data[0])

    def update_assignment(
        self,
        client: Any,
        org_id: str,
        agent_id: str,
        assignment_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        ensure_agent_in_org(client, org_id, agent_id)
        updates = {key: payload[key] for key in payload if key in {
            "label", "include_rules", "exclude_rules", "sync_schedule", "sync_frequency", "sync_enabled",
            "owner_user_id", "confidence_score", "confidence_weight", "department", "subdomain",
            "freshness_status", "enabled", "metadata", "last_synced_at",
            "connector_id", "external_source_url", "owning_department", "read_scope", "write_scope", "learn_scope",
            "tags_required", "tags_excluded", "freshness_policy", "permission_policy", "provenance_required",
            "last_verified_at",
        }}
        updates["updated_at"] = datetime.now(timezone.utc).isoformat()
        try:
            result = (
                client.table("agent_knowledge_assignments")
                .update(updates)
                .eq("org_id", org_id)
                .eq("agent_id", agent_id)
                .eq("id", assignment_id)
                .execute()
            )
        except Exception as exc:  # noqa: BLE001
            if self._is_missing_table(exc):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found") from exc
            raise
        if not result.data:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
        return self._serialize_row(result.data[0])

    def delete_assignment(self, client: Any, org_id: str, agent_id: str, assignment_id: str) -> None:
        ensure_agent_in_org(client, org_id, agent_id)
        try:
            result = (
                client.table("agent_knowledge_assignments")
                .delete()
                .eq("org_id", org_id)
                .eq("agent_id", agent_id)
                .eq("id", assignment_id)
                .execute()
            )
        except Exception as exc:  # noqa: BLE001
            if self._is_missing_table(exc):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found") from exc
            raise
        if not result.data:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")

    def sync_freshness(self, client: Any, org_id: str, agent_id: str) -> list[dict[str, Any]]:
        assignments = self.list_assignments(client, org_id, agent_id)
        updated: list[dict[str, Any]] = []
        for row in assignments:
            if row.get("from_config"):
                updated.append(row)
                continue
            freshness = self._compute_freshness(client, org_id, row)
            if row.get("id"):
                try:
                    result = (
                        client.table("agent_knowledge_assignments")
                        .update({"freshness_status": freshness, "updated_at": datetime.now(timezone.utc).isoformat()})
                        .eq("id", row["id"])
                        .execute()
                    )
                    if result.data:
                        updated.append(self._serialize_row(result.data[0]))
                        continue
                except Exception as exc:  # noqa: BLE001
                    logger.debug("knowledge_freshness_update_skipped id=%s error=%s", row.get("id"), exc)
            row["freshness_status"] = freshness
            updated.append(row)
        return updated

    @staticmethod
    def assigned_pack_ids(assignments: list[dict[str, Any]] | None) -> list[str]:
        """Enabled knowledge-fabric pack ids (``pack.*``) from serialized or raw rows."""
        ids: list[str] = []
        for row in assignments or []:
            if not isinstance(row, dict) or not row.get("enabled", True):
                continue
            source_type = str(row.get("sourceType") or row.get("source_type") or "").lower()
            source_id = str(row.get("sourceId") or row.get("source_id") or "").strip()
            if source_type == "knowledge_pack" and source_id.startswith("pack.") and source_id not in ids:
                ids.append(source_id)
        return ids

    def build_prompt_section(self, assignments: list[dict[str, Any]]) -> str:
        enabled = [row for row in assignments if row.get("enabled", True)]
        if not enabled:
            return ""
        lines = ["Assigned knowledge sources:"]
        for row in enabled[:10]:
            freshness = row.get("freshnessStatus") or row.get("freshness_status") or "unknown"
            label = row.get("label") or "Source"
            source_type = row.get("sourceType") or row.get("source_type") or "source"
            lines.append(f"- [{source_type}] {label} (freshness: {freshness})")
        return "\n".join(lines)

    def build_retrieval_filters(self, assignments: list[dict[str, Any]], *, strict_assignment_mode: bool = False) -> dict[str, Any]:
        enabled = [row for row in assignments if row.get("enabled", True)]
        return {
            "assignment_source_ids": [str(row.get("sourceId") or row.get("source_id") or "") for row in enabled],
            "assignment_source_types": [str(row.get("sourceType") or row.get("source_type") or "") for row in enabled],
            "assignment_ids": [str(row.get("id")) for row in enabled if row.get("id")],
            "require_assigned_only": bool(strict_assignment_mode and enabled),
            "strict_assignment_mode": bool(strict_assignment_mode),
        }

    def classify_source_match(
        self,
        source: dict[str, Any],
        assignments: list[dict[str, Any]],
        *,
        plan: Any | None = None,
    ) -> str | None:
        enabled = [row for row in assignments if row.get("enabled", True)]
        if not enabled:
            return "unassigned"
        meta = source.get("metadata") if isinstance(source.get("metadata"), dict) else {}
        assignment_ids = {str(row.get("id") or "").lower() for row in enabled if row.get("id")}
        allowed_source_ids = {str(row.get("sourceId") or row.get("source_id") or "").lower() for row in enabled}
        assignment_id = str(meta.get("assignment_id") or meta.get("assignmentId") or source.get("assignment_id") or "").lower()
        if assignment_id and assignment_id in assignment_ids:
            return "assignment_id"
        source_id = str(meta.get("source_id") or source.get("document_id") or source.get("id") or "").lower()
        if source_id and source_id in allowed_source_ids:
            return "source_id"
        meta_dept = str(meta.get("department") or "").lower()
        meta_sub = str(meta.get("subdomain") or "").lower()
        domain_dept = getattr(plan, "domain_department", None) if plan else None
        domain_sub = getattr(plan, "domain_subdomain", None) if plan else None
        if domain_dept and meta_dept == str(domain_dept).lower():
            return "department_subdomain"
        if domain_sub and meta_sub == str(domain_sub).lower():
            return "department_subdomain"
        for row in enabled:
            row_dept = str(row.get("department") or row.get("owningDepartment") or "").lower()
            row_sub = str(row.get("subdomain") or "").lower()
            if domain_dept and row_dept == str(domain_dept).lower():
                return "department_subdomain"
            if domain_sub and row_sub == str(domain_sub).lower():
                return "department_subdomain"
        allow_label = not plan or getattr(plan, "allow_label_fallback", True)
        if allow_label:
            title = str(source.get("title") or source.get("source") or "").lower()
            for row in enabled:
                label = str(row.get("label") or "").lower()
                if label and label in title:
                    return "label_fallback"
        return None

    def apply_retrieval_scoring(
        self,
        rag_sources: list[dict[str, Any]],
        assignments: list[dict[str, Any]],
        *,
        plan: Any | None = None,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        from app.services.domain_retrieval_policy import apply_source_score
        from app.services.retrieval_provenance import build_from_rag_row

        if not rag_sources:
            return [], []
        enabled = [row for row in assignments if row.get("enabled", True)]
        scored: list[dict[str, Any]] = []
        missing_labels: list[str] = []
        strict = bool(plan and getattr(plan, "strict_assignment_mode", False))
        for source in rag_sources:
            match_tier = self.classify_source_match(source, assignments, plan=plan)
            if match_tier is None:
                if strict:
                    continue
                match_tier = "unassigned"
            updated = dict(source)
            base_score = float(updated.get("score") or 0.0)
            if plan and getattr(plan, "active", False):
                updated["score"] = apply_source_score(base_score, updated, plan, match_tier=match_tier)
            updated["match_tier"] = match_tier
            updated["provenance"] = build_from_rag_row(updated, plan=plan, match_tier=match_tier)
            scored.append(updated)
        scored.sort(key=lambda row: float(row.get("score") or 0.0), reverse=True)
        scored = [row for row in scored if float(row.get("score") or 0.0) > 0.0]
        matched = [row for row in scored if row.get("match_tier") != "unassigned"]
        if enabled and not matched:
            missing_labels = [str(row.get("label") or row.get("sourceType") or "source") for row in enabled[:5]]
        return scored, missing_labels

    def filter_rag_sources(
        self,
        rag_sources: list[dict[str, Any]],
        assignments: list[dict[str, Any]],
        *,
        plan: Any | None = None,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """Score/tag RAG rows with assignment + domain alignment tiers."""
        return self.apply_retrieval_scoring(rag_sources, assignments, plan=plan)

    def assigned_knowledge_gap_message(self, assignments: list[dict[str, Any]], query: str) -> str | None:
        enabled = [row for row in assignments if row.get("enabled", True)]
        if enabled:
            return None
        q = (query or "").lower()
        if any(token in q for token in ("brand", "folder", "drive", "hubspot", "slack", "approved", "guideline")):
            return (
                "I do not have an approved knowledge source assigned yet. "
                "Connect or assign a Google Drive folder, SharePoint site, or knowledge pack first."
            )
        return None

    async def test_retrieval(
        self,
        client: Any,
        org_id: str,
        agent_id: str,
        query: str,
        *,
        environment_name: str = "default",
        user_id: str | None = None,
    ) -> dict[str, Any]:
        from app.services.unified_retrieval_service import get_unified_retrieval_service
        from app.operators.agent_intelligence import resolve_agent_record

        agent = resolve_agent_record(client, org_id, agent_id, environment_name=environment_name)
        if not agent:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
        assignments = self.list_assignments(client, org_id, agent_id)
        bundle = await get_unified_retrieval_service().retrieve(
            org_id=org_id,
            query=query,
            client=client,
            agent=agent,
            parameters={"rag_top_k": 6, "knowledge_assignments": assignments},
            environment_name=environment_name,
            user_id=user_id,
        )
        filtered, missing = self.filter_rag_sources(bundle.rag_sources, assignments)
        return {
            "query": query,
            "matchCount": len(filtered),
            "sources": filtered[:10],
            "missingAssignments": missing,
            "usedAssignedOnly": bool(assignments),
        }

    def _load_db_assignments(self, client: Any, org_id: str, agent_id: str) -> list[dict[str, Any]]:
        try:
            result = (
                client.table("agent_knowledge_assignments")
                .select("*")
                .eq("org_id", org_id)
                .eq("agent_id", agent_id)
                .order("created_at", desc=True)
                .execute()
            )
            return list(result.data or [])
        except Exception as exc:  # noqa: BLE001
            if self._is_missing_table(exc):
                return []
            raise

    def _compute_freshness(self, client: Any, org_id: str, assignment: dict[str, Any]) -> str:
        last_synced = assignment.get("last_synced_at") or assignment.get("lastSyncedAt")
        if not last_synced:
            try:
                jobs = (
                    client.table("knowledge_sync_jobs")
                    .select("completed_at,status")
                    .eq("org_id", org_id)
                    .eq("source_type", assignment.get("source_type"))
                    .not_.is_("completed_at", "null")
                    .order("completed_at", desc=True)
                    .limit(1)
                    .execute()
                )
                if jobs.data:
                    last_synced = jobs.data[0].get("completed_at")
            except Exception:  # noqa: BLE001
                return "unknown"
        if not last_synced:
            return "unknown"
        try:
            synced_at = datetime.fromisoformat(str(last_synced).replace("Z", "+00:00"))
            age_hours = (datetime.now(timezone.utc) - synced_at).total_seconds() / 3600
            if age_hours <= FRESHNESS_STALE_HOURS:
                return "fresh"
            if age_hours <= FRESHNESS_STALE_HOURS * 3:
                return "stale"
            return "expired"
        except Exception:  # noqa: BLE001
            return "unknown"

    def _create_config_assignment(
        self,
        client: Any,
        org_id: str,
        agent_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        agent = ensure_agent_in_org(client, org_id, agent_id)
        config = safe_normalize_stored_dict(agent, key="config")
        folders = list(config.get("reference_folders") or [])
        if payload["source_type"] == "folder":
            folders.append(
                {
                    "id": payload["source_id"],
                    "name": payload["label"],
                    "include_rules": payload.get("include_rules") or [],
                    "exclude_rules": payload.get("exclude_rules") or [],
                }
            )
            config["reference_folders"] = folders
        else:
            packs = list(config.get("knowledge_packs") or [])
            packs.append({"id": payload["source_id"], "name": payload["label"]})
            config["knowledge_packs"] = packs
        client.table("agents").update({"config": config}).eq("id", agent_id).eq("org_id", org_id).execute()
        return {
            "sourceType": payload["source_type"],
            "sourceId": payload["source_id"],
            "label": payload["label"],
            "freshnessStatus": "unknown",
            "enabled": True,
            "fromConfig": True,
        }

    @staticmethod
    def _serialize_row(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row.get("id"),
            "agentId": row.get("agent_id"),
            "sourceType": row.get("source_type"),
            "sourceId": row.get("source_id"),
            "label": row.get("label"),
            "includeRules": row.get("include_rules") or [],
            "excludeRules": row.get("exclude_rules") or [],
            "syncSchedule": row.get("sync_schedule"),
            "syncFrequency": row.get("sync_frequency") or row.get("sync_schedule") or "daily",
            "syncEnabled": bool(row.get("sync_enabled", True)),
            "connectorId": row.get("connector_id"),
            "workspaceId": row.get("workspace_id"),
            "externalSourceUrl": row.get("external_source_url"),
            "owningDepartment": row.get("owning_department"),
            "readScope": row.get("read_scope") or ["read"],
            "writeScope": row.get("write_scope") or [],
            "learnScope": row.get("learn_scope") or ["read", "summarize"],
            "tagsRequired": row.get("tags_required") or [],
            "tagsExcluded": row.get("tags_excluded") or [],
            "freshnessPolicy": row.get("freshness_policy") or {},
            "permissionPolicy": row.get("permission_policy") or {},
            "provenanceRequired": bool(row.get("provenance_required", True)),
            "ownerUserId": row.get("owner_user_id"),
            "createdBy": row.get("created_by"),
            **label_confidence(
                float(row["confidence_score"]) if row.get("confidence_score") is not None else None,
                source=CONFIDENCE_SOURCE_HEURISTIC,
                is_estimate=True,
                key="confidenceScore",
            ),
            "confidenceWeight": float(row.get("confidence_weight") or 1.0),
            "department": row.get("department"),
            "subdomain": row.get("subdomain"),
            "lastSyncedAt": row.get("last_synced_at"),
            "lastVerifiedAt": row.get("last_verified_at"),
            "freshnessStatus": row.get("freshness_status") or "unknown",
            "enabled": bool(row.get("enabled", True)),
            "metadata": row.get("metadata") or {},
            "fromConfig": bool(row.get("from_config")),
        }

    @staticmethod
    def _is_missing_table(exc: Exception) -> bool:
        message = str(exc).lower()
        return "agent_knowledge_assignments" in message and (
            "does not exist" in message or "relation" in message or "42p01" in message
        )


_service: AgentKnowledgeAssignmentService | None = None


def get_agent_knowledge_assignment_service(settings: Settings | None = None) -> AgentKnowledgeAssignmentService:
    global _service
    if _service is None or settings is not None:
        _service = AgentKnowledgeAssignmentService(settings)
    return _service
