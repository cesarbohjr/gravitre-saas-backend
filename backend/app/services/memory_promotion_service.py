"""v4 Agent Memory Layer — controlled promotion into agent_memories with full audit trail."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from app.config import Settings, get_settings
from app.core.io_pool import run_io
from app.core.logging import get_logger
from app.core.safe_dict import safe_normalize_stored_dict
from app.rag.embedding import get_embedding
from app.services.query_normalization import normalize_query
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)

V4_PROVENANCE_PREFIX = "v4:"
AUTO_GLOSSARY_PROVENANCE = f"{V4_PROVENANCE_PREFIX}auto:glossary"
MANUAL_GLOSSARY_PROVENANCE = f"{V4_PROVENANCE_PREFIX}manual:glossary"
MANUAL_WORKFLOW_PROVENANCE = f"{V4_PROVENANCE_PREFIX}manual:workflow_pattern"
MANUAL_RESPONSE_PROVENANCE = f"{V4_PROVENANCE_PREFIX}manual:successful_response"
MANUAL_OUTCOME_PROVENANCE = f"{V4_PROVENANCE_PREFIX}manual:outcome_pattern"
MANUAL_DECISION_PROVENANCE = f"{V4_PROVENANCE_PREFIX}manual:decision_pattern"

PENDING_MIN_FREQUENCY = 5
# After this long, whoever was turning a candidate into a memory has stopped and someone else may.
CLAIM_MINUTES = 15


class MemoryPromotionStatus(str, Enum):
    CANDIDATE = "candidate"
    AUTO_PROMOTED = "auto_promoted"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    WRITTEN = "written"
    EXPIRED = "expired"
    ROLLED_BACK = "rolled_back"


CLAIMED = {MemoryPromotionStatus.AUTO_PROMOTED.value, MemoryPromotionStatus.APPROVED.value}


class MemoryPromotionService:
    """Single write path for v4-originated agent_memories content."""

    AUTO_PROMOTE_MIN_OCCURRENCES = 20
    AUTO_PROMOTE_MIN_DEPARTMENTS = 2
    AUTO_PROMOTED_TTL_DAYS = 90
    USAGE_DECAY_DAYS = 30

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def _client(self) -> Any:
        return get_supabase_client(self.settings)

    @staticmethod
    def content_fingerprint(
        org_id: str,
        source_table: str,
        source_id: str | None,
        content: str,
    ) -> str:
        raw = f"{org_id}|{source_table}|{source_id or ''}|{normalize_query(content)}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def is_v4_provenance(provenance: str | None) -> bool:
        return bool(provenance and str(provenance).startswith(V4_PROVENANCE_PREFIX))

    def _now(self) -> datetime:
        return datetime.now(timezone.utc)

    def _count_departments_for_term(self, client: Any, org_id: str, term: str) -> int:
        term_key = normalize_query(term)
        if not term_key:
            return 0
        rows = (
            client.table("user_query_patterns")
            .select("department, query_text, normalized_query_text")
            .eq("org_id", org_id)
            .limit(2000)
            .execute()
            .data
            or []
        )
        departments: set[str] = set()
        for row in rows:
            haystack = normalize_query(
                f"{row.get('normalized_query_text') or ''} {row.get('query_text') or ''}"
            )
            dept = str(row.get("department") or "").strip()
            if dept and term_key in haystack:
                departments.add(dept)
        return len(departments)

    def _agents_for_departments(
        self, client: Any, org_id: str, departments: set[str]
    ) -> list[str]:
        if not departments:
            return []
        agent_ids: list[str] = []
        for dept in sorted(departments):
            rows = (
                client.table("agents")
                .select("id")
                .eq("org_id", org_id)
                .eq("department", dept)
                .limit(5)
                .execute()
                .data
                or []
            )
            agent_ids.extend(str(row["id"]) for row in rows if row.get("id"))
        return list(dict.fromkeys(agent_ids))[:10]

    def _departments_for_term(self, client: Any, org_id: str, term: str) -> set[str]:
        term_key = normalize_query(term)
        rows = (
            client.table("user_query_patterns")
            .select("department, query_text, normalized_query_text")
            .eq("org_id", org_id)
            .limit(2000)
            .execute()
            .data
            or []
        )
        departments: set[str] = set()
        for row in rows:
            haystack = normalize_query(
                f"{row.get('normalized_query_text') or ''} {row.get('query_text') or ''}"
            )
            dept = str(row.get("department") or "").strip()
            if dept and term_key in haystack:
                departments.add(dept)
        return departments

    def _is_rejected_fingerprint(self, client: Any, org_id: str, fingerprint: str) -> bool:
        rows = (
            client.table("memory_promotion_candidates")
            .select("id")
            .eq("org_id", org_id)
            .eq("content_fingerprint", fingerprint)
            .eq("status", MemoryPromotionStatus.REJECTED.value)
            .limit(1)
            .execute()
            .data
            or []
        )
        return bool(rows)

    def _save_if_unchanged(self, client: Any, row: dict[str, Any], change: dict[str, Any]) -> dict[str, Any] | None:
        """Saves only if nobody has changed the candidate since ``row`` was read; None if somebody has.

        The periodic check and people decide on the same candidates at the same time: whoever is second must not undo it.
        """
        asked = client.table("memory_promotion_candidates").update({**change, "updated_at": self._now().isoformat()}).eq("id", row["id"])
        for column in ("status", "updated_at"):
            if row.get(column) is not None:
                asked = asked.eq(column, row[column])
        saved = asked.execute().data
        return saved[0] if saved else None

    def _switch_off(self, client: Any, org_id: str, memory_ids: list[Any]) -> None:
        client.table("agent_memories").update({"is_active": False}).eq("org_id", org_id).in_("id", [str(m) for m in memory_ids]).execute()

    def _take(self, client: Any, row: dict[str, Any], change: dict[str, Any]) -> dict[str, Any] | None:
        """``_save_if_unchanged``, after switching off what an earlier try to save this candidate left behind."""
        left = (row.get("memory_ids") or []) if row.get("status") in CLAIMED else []
        if left:
            held = self._save_if_unchanged(client, row, {})  # From here on, that earlier try can't finish any more.
            if held is None:
                return None
            self._switch_off(client, str(row["org_id"]), left)
            row, change = held, {"memory_ids": [], **change}
        return self._save_if_unchanged(client, row, change)

    def _being_saved(self, row: dict[str, Any]) -> bool:
        """Someone else is turning this candidate into a memory right now."""
        if row.get("status") not in CLAIMED:
            return False
        try:
            since = datetime.fromisoformat(str(row.get("updated_at")).replace("Z", "+00:00"))
        except ValueError:
            return False
        return self._now() - since < timedelta(minutes=CLAIM_MINUTES)

    def _upsert_candidate(
        self,
        client: Any,
        *,
        org_id: str,
        source_table: str,
        source_id: str | None,
        candidate_type: str,
        content: str,
        memory_category: str,
        status: str,
        frequency: int,
        department_count: int,
        metadata: dict[str, Any],
        fingerprint_text: str | None = None,
    ) -> dict[str, Any]:
        """``fingerprint_text`` identifies the candidate when its readable text doesn't (two workflows can share a name).

        Gives nothing when it was turned down before, or somebody else is deciding on it.
        """
        fingerprint = self.content_fingerprint(org_id, source_table, source_id, fingerprint_text or content)
        if self._is_rejected_fingerprint(client, org_id, fingerprint):
            return {}
        now = self._now().isoformat()
        payload = {
            "org_id": org_id,
            "source_table": source_table,
            "source_id": source_id,
            "candidate_type": candidate_type,
            "content": content,
            "memory_category": memory_category,
            "status": status,
            "frequency": frequency,
            "department_count": department_count,
            "metadata": metadata,
            "content_fingerprint": fingerprint,
            "updated_at": now,
        }
        existing = (
            client.table("memory_promotion_candidates")
            .select("*")
            .eq("org_id", org_id)
            .eq("content_fingerprint", fingerprint)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not existing and source_table == "org_glossary_terms" and source_id:
            # A term's text holds how often it was used, so it changes; the table keeps one candidate per term.
            existing = (
                client.table("memory_promotion_candidates")
                .select("*")
                .eq("org_id", org_id)
                .eq("source_table", source_table)
                .eq("source_id", source_id)
                .limit(1)
                .execute()
                .data
                or []
            )
            if existing and existing[0].get("status") == MemoryPromotionStatus.REJECTED.value:
                return {}
        if existing:
            row = existing[0]
            if row.get("status") in {
                MemoryPromotionStatus.WRITTEN.value,
                MemoryPromotionStatus.REJECTED.value,
                MemoryPromotionStatus.ROLLED_BACK.value,
            }:
                return row
            if self._being_saved(row):
                return {}
            edited = safe_normalize_stored_dict(row, key="metadata")
            if edited.get("edited_by"):  # A person's wording stays.
                payload["content"], payload["metadata"] = row["content"], {**edited, **metadata}
            return self._take(client, row, payload) or {}
        payload["created_at"] = now
        try:
            inserted = client.table("memory_promotion_candidates").insert(payload).execute()
        except Exception as exc:
            if getattr(exc, "code", None) != "23505":
                raise
            if source_table == "memory_correction":
                raise ValueError("This memory already has a correction") from exc
            return {}  # Another check has just added it.
        return inserted.data[0] if inserted.data else payload

    def _build_glossary_reasoning(
        self,
        *,
        term: str,
        frequency: int,
        department_count: int,
        auto: bool,
    ) -> tuple[str, dict[str, Any]]:
        snapshot = {
            "term": term,
            "frequency": frequency,
            "department_count": department_count,
            "min_occurrences": self.AUTO_PROMOTE_MIN_OCCURRENCES,
            "min_departments": self.AUTO_PROMOTE_MIN_DEPARTMENTS,
            "auto_promoted": auto,
        }
        if auto:
            reasoning = (
                f"Term '{term}' seen {frequency} times across {department_count} distinct "
                f"department(s), exceeding the {self.AUTO_PROMOTE_MIN_OCCURRENCES}-occurrence / "
                f"{self.AUTO_PROMOTE_MIN_DEPARTMENTS}-department auto-promotion threshold."
            )
        else:
            reasoning = (
                f"Term '{term}' flagged for review with frequency {frequency} and "
                f"{department_count} department(s); below auto-promotion threshold "
                f"({self.AUTO_PROMOTE_MIN_OCCURRENCES} occurrences, "
                f"{self.AUTO_PROMOTE_MIN_DEPARTMENTS} departments required)."
            )
        return reasoning, snapshot

    def _write_memories(
        self,
        client: Any,
        *,
        org_id: str,
        agent_ids: list[str],
        memory_ids: list[str],
        content: str,
        category: str,
        provenance: str,
        confidence: float,
        expires_at: datetime | None,
        editable: bool,
    ) -> None:
        text = content.strip()
        embedding = get_embedding(text, self.settings, org_id=org_id)
        for memory_id, agent_id in zip(memory_ids, agent_ids, strict=True):
            payload: dict[str, Any] = {
                "id": memory_id,
                "org_id": org_id,
                "agent_id": agent_id,
                "content": text,
                "category": category,
                "provenance": provenance,
                "confidence": max(0, min(100, float(confidence))),
                "editable": editable,
                "embedding": embedding,
                "is_active": False,  # Switched on as the last step, so a try that stops halfway leaves nothing in use.
                "expires_at": expires_at.isoformat() if expires_at else None,
            }
            client.table("agent_memories").insert(payload).execute()

    def _record_audit(
        self,
        client: Any,
        *,
        org_id: str,
        memory_id: str | None,
        candidate_id: str | None,
        source_table: str,
        source_id: str | None,
        promotion_path: str,
        decision_reasoning: str,
        threshold_snapshot: dict[str, Any],
        status_at_decision: str,
        decided_by: str | None = None,
        action: str = "promote",
    ) -> dict[str, Any]:
        payload = {
            "org_id": org_id,
            "memory_id": memory_id,
            "candidate_id": candidate_id,
            "source_table": source_table,
            "source_id": source_id,
            "promotion_path": promotion_path,
            "decision_reasoning": decision_reasoning,
            "threshold_snapshot": threshold_snapshot,
            "decided_by": decided_by,
            "status_at_decision": status_at_decision,
            "action": action,
            "decided_at": self._now().isoformat(),
        }
        inserted = client.table("agent_memory_promotion_audit").insert(payload).execute()
        return inserted.data[0] if inserted.data else payload

    def _promote_candidate(
        self,
        client: Any,
        candidate: dict[str, Any],
        *,
        org_id: str,
        promotion_path: str,
        decision_reasoning: str,
        threshold_snapshot: dict[str, Any],
        provenance: str,
        expires_at: datetime | None,
        decided_by: str | None = None,
        status_at_decision: str,
        if_it_fails: str,
    ) -> dict[str, Any]:
        """``candidate`` is claimed by the caller. If saving fails, nothing of it stays in use and it is ``if_it_fails`` again."""
        if promotion_path == "auto" and str(candidate.get("candidate_type") or "") != "glossary":
            raise ValueError("Only glossary candidates may be auto-promoted")
        corrected = candidate.get("metadata", {}).get("corrects_memory_ids") or []
        memory_ids: list[str] = []
        try:
            departments = set(candidate.get("metadata", {}).get("departments") or [])
            if not departments and candidate.get("metadata", {}).get("term"):
                departments = self._departments_for_term(
                    client, org_id, str(candidate["metadata"]["term"])
                )
            if corrected:  # A correction goes to the agents that still use what it corrects, not to those it was taken from.
                rows = client.table("agent_memories").select("agent_id").eq("org_id", org_id).in_("id", corrected).eq("is_active", True).execute().data or []
                if not rows:
                    raise ValueError("No agent uses the memory this corrects any more")
                agent_ids = list(dict.fromkeys(str(row["agent_id"]) for row in rows if row.get("agent_id")))
            else:
                agent_ids = self._agents_for_departments(client, org_id, departments)
            if not agent_ids:
                raise ValueError("No agents found in associated departments for memory promotion")
            memory_ids = [str(uuid4()) for _ in agent_ids]
            # Written down before the memories are, so whoever takes over after a stop finds them.
            claimed = self._save_if_unchanged(client, candidate, {"memory_ids": memory_ids})
            if claimed is None:
                raise ValueError("This memory was just changed or decided. Refresh to see it")
            candidate = claimed
            self._write_memories(
                client,
                org_id=org_id,
                agent_ids=agent_ids,
                memory_ids=memory_ids,
                content=str(candidate["content"]),
                category=str(candidate.get("memory_category") or "fact"),
                provenance=provenance,
                confidence=85.0 if promotion_path == "auto" else 95.0,
                expires_at=expires_at,
                editable=promotion_path != "auto",
            )
            for memory_id in memory_ids:
                self._record_audit(
                    client,
                    org_id=org_id,
                    memory_id=memory_id,
                    candidate_id=str(candidate["id"]),
                    source_table=str(candidate.get("source_table") or ""),
                    source_id=str(candidate.get("source_id")) if candidate.get("source_id") else None,
                    promotion_path=promotion_path,
                    decision_reasoning=decision_reasoning,
                    threshold_snapshot=threshold_snapshot,
                    status_at_decision=status_at_decision,
                    decided_by=decided_by,
                )
            client.table("agent_memories").update({"is_active": True}).eq("org_id", org_id).in_("id", memory_ids).execute()
            if self._save_if_unchanged(client, candidate, {"status": MemoryPromotionStatus.WRITTEN.value}) is None:
                raise ValueError("This memory was just changed or decided. Refresh to see it")
        except Exception:
            # If this fails too, the claim stays, and whoever takes it later switches off what is left.
            if self._take(client, candidate, {"status": if_it_fails}):
                raise
            if not self._was_written(client, candidate, memory_ids):  # Somebody took over and doesn't know of these.
                if memory_ids:
                    self._switch_off(client, org_id, memory_ids)
                raise

        if candidate.get("source_table") == "org_glossary_terms" and candidate.get("source_id"):
            client.table("org_glossary_terms").update(
                {"status": "confirmed", "last_extracted_at": self._now().isoformat()}
            ).eq("id", candidate["source_id"]).execute()

        return {"candidate_id": candidate.get("id"), "memory_ids": memory_ids}

    def _was_written(self, client: Any, candidate: dict[str, Any], memory_ids: list[str]) -> bool:
        """The save went through although its answer never came."""
        rows = client.table("memory_promotion_candidates").select("status,memory_ids").eq("id", candidate["id"]).limit(1).execute().data or []
        return bool(memory_ids and rows and rows[0].get("status") == MemoryPromotionStatus.WRITTEN.value and rows[0].get("memory_ids") == memory_ids)

    async def evaluate_glossary_candidates(self, org_id: str) -> dict[str, Any]:
        return await run_io(self._evaluate_glossary, org_id)

    def _evaluate_glossary(self, org_id: str) -> dict[str, Any]:
        client = self._client()
        terms = (
            client.table("org_glossary_terms")
            .select("*")
            .eq("org_id", org_id)
            .eq("status", "candidate")
            .execute()
            .data
            or []
        )
        auto_promoted = 0
        pending = 0
        skipped = 0
        for term_row in terms:
            term = str(term_row.get("term") or "")
            frequency = int(term_row.get("frequency") or 0)
            dept_count = self._count_departments_for_term(client, org_id, term)
            departments = sorted(self._departments_for_term(client, org_id, term))
            content = (
                f"Company term '{term}' ({term_row.get('term_type') or 'term'}): "
                f"internal vocabulary used in {frequency} logged interactions."
            )
            metadata = {
                "term": term,
                "term_type": term_row.get("term_type"),
                "departments": departments,
            }
            meets_auto = (
                frequency >= self.AUTO_PROMOTE_MIN_OCCURRENCES
                and dept_count >= self.AUTO_PROMOTE_MIN_DEPARTMENTS
            )
            if meets_auto:
                reasoning, snapshot = self._build_glossary_reasoning(
                    term=term,
                    frequency=frequency,
                    department_count=dept_count,
                    auto=True,
                )
                candidate = self._upsert_candidate(
                    client,
                    org_id=org_id,
                    source_table="org_glossary_terms",
                    source_id=str(term_row["id"]),
                    candidate_type="glossary",
                    content=content,
                    memory_category="fact",
                    status=MemoryPromotionStatus.AUTO_PROMOTED.value,
                    frequency=frequency,
                    department_count=dept_count,
                    metadata=metadata,
                )
                if candidate.get("status") != MemoryPromotionStatus.AUTO_PROMOTED.value:
                    skipped += 1  # Turned down, already a memory, or someone else has it.
                    continue
                try:
                    expires_at = self._now() + timedelta(days=self.AUTO_PROMOTED_TTL_DAYS)
                    self._promote_candidate(
                        client,
                        candidate,
                        org_id=org_id,
                        promotion_path="auto",
                        decision_reasoning=reasoning,
                        threshold_snapshot=snapshot,
                        provenance=AUTO_GLOSSARY_PROVENANCE,
                        expires_at=expires_at,
                        status_at_decision=MemoryPromotionStatus.AUTO_PROMOTED.value,
                        if_it_fails=MemoryPromotionStatus.PENDING_APPROVAL.value,
                    )
                    auto_promoted += 1
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "glossary_auto_promote_failed org_id=%s term=%s error=%s",
                        org_id,
                        term,
                        exc,
                    )
                    pending += 1
            elif frequency >= PENDING_MIN_FREQUENCY:
                self._upsert_candidate(
                    client,
                    org_id=org_id,
                    source_table="org_glossary_terms",
                    source_id=str(term_row["id"]),
                    candidate_type="glossary",
                    content=content,
                    memory_category="fact",
                    status=MemoryPromotionStatus.PENDING_APPROVAL.value,
                    frequency=frequency,
                    department_count=dept_count,
                    metadata=metadata,
                )
                pending += 1
            else:
                skipped += 1
        return {
            "org_id": org_id,
            "glossary_evaluated": len(terms),
            "auto_promoted": auto_promoted,
            "pending_approval": pending,
            "skipped": skipped,
        }

    async def detect_workflow_pattern_candidates(self, org_id: str) -> list[dict[str, Any]]:
        """Minimal rule: same workflow failed 3+ times in the last 30 days."""
        return await run_io(self._detect_workflow_patterns, org_id)

    def _detect_workflow_patterns(self, org_id: str) -> list[dict[str, Any]]:
        client = self._client()
        since = (self._now() - timedelta(days=30)).isoformat()
        runs = (
            client.table("workflow_runs")
            .select("workflow_id, status, error_message")
            .eq("org_id", org_id)
            .gte("created_at", since)
            .execute()
            .data
            or []
        )
        failures: dict[str, list[str]] = {}
        for row in runs:
            if str(row.get("status") or "").lower() != "failed":
                continue
            wf_id = str(row.get("workflow_id") or "")
            if not wf_id:
                continue
            failures.setdefault(wf_id, []).append(str(row.get("error_message") or "unknown error"))

        names: dict[str, str] = {}
        repeated = [wf_id for wf_id, errors in failures.items() if len(errors) >= 3]
        for table in ("workflow_defs", "workflows") if repeated else ():
            try:
                rows = client.table(table).select("id, name").eq("org_id", org_id).in_("id", repeated).execute().data or []
            except Exception as exc:  # noqa: BLE001
                logger.warning("memory candidate workflow name lookup failed error=%s", type(exc).__name__)
                continue
            names.update({str(row["id"]): f"\u201c{row['name']}\u201d" for row in rows if row.get("name")})

        created: list[dict[str, Any]] = []
        for wf_id, errors in failures.items():
            if len(errors) < 3:
                continue
            pattern = (
                f"has failed {len(errors)} times in the last 30 days. "
                f"Most recent error: {errors[-1][:200]}"
            )
            content = f"{names.get(wf_id) or 'A workflow'} {pattern}"
            candidate = self._upsert_candidate(
                client,
                org_id=org_id,
                source_table="workflow_pattern",
                source_id=None,
                candidate_type="workflow_pattern",
                content=content,
                memory_category="pattern",
                status=MemoryPromotionStatus.PENDING_APPROVAL.value,
                frequency=len(errors),
                department_count=0,
                metadata={"workflow_id": wf_id, "failure_count": len(errors)},
                # The identity these always had, so an earlier rejection still counts.
                fingerprint_text=f"Workflow {wf_id} {pattern}",
            )
            if candidate:
                created.append(candidate)
        return created

    async def detect_successful_response_candidates(self, org_id: str) -> list[dict[str, Any]]:
        """Helpful feedback + quality score, grouped by normalized query (3+ times)."""
        return await run_io(self._detect_successful_responses, org_id)

    def _detect_successful_responses(self, org_id: str) -> list[dict[str, Any]]:
        client = self._client()
        rows = (
            client.table("user_query_patterns")
            .select("normalized_query_text, query_text, feedback_helpful, rag_quality_score")
            .eq("org_id", org_id)
            .eq("feedback_helpful", True)
            .execute()
            .data
            or []
        )
        grouped: dict[str, int] = {}
        for row in rows:
            score = float(row.get("rag_quality_score") or 0.0)
            if score < 0.7:
                continue
            key = normalize_query(
                str(row.get("normalized_query_text") or row.get("query_text") or "")
            )
            if key:
                grouped[key] = grouped.get(key, 0) + 1

        created: list[dict[str, Any]] = []
        for query_text, count in grouped.items():
            if count < 3:
                continue
            content = (
                f"Users marked answers to '{query_text}' as helpful {count} times "
                f"(rag_quality_score >= 0.7). Consider retaining this as durable knowledge."
            )
            fingerprint = self.content_fingerprint(org_id, "successful_response", None, content)
            candidate = self._upsert_candidate(
                client,
                org_id=org_id,
                source_table="successful_response",
                source_id=None,
                candidate_type="successful_response",
                content=content,
                memory_category="fact",
                status=MemoryPromotionStatus.PENDING_APPROVAL.value,
                frequency=count,
                department_count=0,
                metadata={"normalized_query": query_text, "helpful_count": count},
            )
            if candidate:
                created.append(candidate)
        return created

    async def detect_outcome_pattern_candidates(self, org_id: str) -> list[dict[str, Any]]:
        """v8: correlational outcome patterns — always pending_approval."""
        from app.services.outcome_attribution_service import (
            MIN_SAMPLE_SIZE,
            get_outcome_attribution_service,
        )

        outcome_service = get_outcome_attribution_service(self.settings)
        client = self._client()
        agents = await run_io(lambda: (
            client.table("agents")
            .select("id, name")
            .eq("org_id", org_id)
            .limit(200)
            .execute()
            .data
            or []
        ))
        created: list[dict[str, Any]] = []
        for agent in agents:
            agent_id = str(agent.get("id") or "")
            if not agent_id:
                continue
            summary = await outcome_service.get_agent_outcome_summary(org_id, agent_id)
            if not summary.get("sufficientData"):
                continue
            win_rate = float(summary.get("winRate") or 0.0)
            sample_size = int(summary.get("sampleSize") or 0)
            if win_rate < 0.55:
                continue
            content = (
                f"Agent {agent.get('name') or agent_id}'s deal actions correlate with positive "
                f"deal_amount changes in {win_rate:.0%} of {sample_size} observed cases "
                f"(correlational only)."
            )
            candidate = await run_io(
                self._upsert_candidate,
                client,
                org_id=org_id,
                source_table="outcome_pattern",
                source_id=None,
                candidate_type="outcome_pattern",
                content=content,
                memory_category="pattern",
                status=MemoryPromotionStatus.PENDING_APPROVAL.value,
                frequency=sample_size,
                department_count=0,
                metadata={
                    "agent_id": agent_id,
                    "win_rate": win_rate,
                    "sample_size": sample_size,
                    "avg_metric_delta": summary.get("avgMetricDelta"),
                },
            )
            if candidate:
                created.append(candidate)
        return created

    async def detect_decision_pattern_candidates(self, org_id: str) -> list[dict[str, Any]]:
        """v11: approval/rejection patterns over structured fields — always pending_approval."""
        MIN_DECISIONS_FOR_PATTERN = 15
        decisions = await self._load_recent_decisions(org_id)
        if len(decisions) < MIN_DECISIONS_FOR_PATTERN:
            return []

        patterns = self._detect_threshold_patterns(decisions)
        created: list[dict[str, Any]] = []
        client = self._client()
        for pattern in patterns:
            if int(pattern.get("sample_size") or 0) < MIN_DECISIONS_FOR_PATTERN:
                continue
            content = str(pattern.get("pattern_description") or "")
            if not content:
                continue
            candidate = await run_io(
                self._upsert_candidate,
                client,
                org_id=org_id,
                source_table="decision_pattern",
                source_id=None,
                candidate_type="decision_pattern",
                content=content,
                memory_category="rule",
                status=MemoryPromotionStatus.PENDING_APPROVAL.value,
                frequency=int(pattern.get("sample_size") or 0),
                department_count=0,
                metadata={
                    "evidence": pattern.get("evidence") or {},
                    "sample_size": pattern.get("sample_size"),
                },
            )
            if candidate:
                created.append(candidate)
        return created

    async def _load_recent_decisions(self, org_id: str) -> list[dict[str, Any]]:
        since = (self._now() - timedelta(days=30)).isoformat()
        client = self._client()
        return await run_io(lambda: (
            client.table("approvals")
            .select(
                "id, type, priority, status, context, reviewed_at, "
                "numeric_value, numeric_value_currency, numeric_value_label"
            )
            .eq("org_id", org_id)
            .in_("status", ["approved", "rejected"])
            .gte("reviewed_at", since)
            .limit(500)
            .execute()
            .data
            or []
        ))

    def _detect_threshold_patterns(self, decisions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Threshold detection on structured approval fields, including numeric_value when present."""
        patterns: list[dict[str, Any]] = []
        for field in ("type", "priority"):
            grouped: dict[str, list[str]] = {}
            for row in decisions:
                key = str(row.get(field) or "").strip().lower()
                if not key:
                    continue
                grouped.setdefault(key, []).append(str(row.get("status") or "").lower())
            for key, statuses in grouped.items():
                if len(statuses) < 15:
                    continue
                approved = sum(1 for s in statuses if s == "approved")
                rejected = len(statuses) - approved
                dominant = "approved" if approved >= rejected else "rejected"
                dominant_count = approved if dominant == "approved" else rejected
                rate = dominant_count / len(statuses)
                if rate < 0.8:
                    continue
                patterns.append(
                    {
                        "pattern_description": (
                            f"Approvals with {field}={key!r} were {dominant} "
                            f"{dominant_count}/{len(statuses)} times in the last 30 days"
                        ),
                        "evidence": {
                            "field": field,
                            "value": key,
                            "dominant_outcome": dominant,
                            "dominant_count": dominant_count,
                            "total": len(statuses),
                        },
                        "sample_size": len(statuses),
                    }
                )
        patterns.extend(self._detect_numeric_threshold_patterns(decisions))
        return patterns

    def _detect_numeric_threshold_patterns(
        self,
        decisions: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        by_label: dict[str, list[dict[str, Any]]] = {}
        for row in decisions:
            raw_value = row.get("numeric_value")
            if raw_value is None:
                continue
            label = str(row.get("numeric_value_label") or "numeric_value")
            by_label.setdefault(label, []).append(row)
        patterns: list[dict[str, Any]] = []
        for label, rows in by_label.items():
            if len(rows) < 15:
                continue
            approved_values = [
                float(row["numeric_value"])
                for row in rows
                if str(row.get("status") or "").lower() == "approved"
            ]
            rejected_values = [
                float(row["numeric_value"])
                for row in rows
                if str(row.get("status") or "").lower() == "rejected"
            ]
            if len(approved_values) < 12 or not rejected_values:
                continue
            threshold = max(approved_values)
            if not all(value > threshold for value in rejected_values):
                continue
            patterns.append(
                {
                    "pattern_description": (
                        f"Approvals with {label} at or below {threshold:g} were approved "
                        f"{len(approved_values)}/{len(rows)} times in the last 30 days"
                    ),
                    "evidence": {
                        "field": "numeric_value",
                        "label": label,
                        "threshold": threshold,
                        "dominant_outcome": "approved",
                        "dominant_count": len(approved_values),
                        "total": len(rows),
                    },
                    "sample_size": len(rows),
                }
            )
        return patterns

    async def run_evaluation(self, org_id: str) -> dict[str, Any]:
        glossary = await self.evaluate_glossary_candidates(org_id)
        workflow = await self.detect_workflow_pattern_candidates(org_id)
        responses = await self.detect_successful_response_candidates(org_id)
        outcomes = await self.detect_outcome_pattern_candidates(org_id)
        decisions = await self.detect_decision_pattern_candidates(org_id)
        return {
            "glossary": glossary,
            "workflow_patterns_detected": len(workflow),
            "successful_responses_detected": len(responses),
            "outcome_patterns_detected": len(outcomes),
            "decision_patterns_detected": len(decisions),
        }

    async def approve_candidate(
        self,
        candidate_id: str,
        org_id: str,
        approved_by_user_id: str,
    ) -> dict[str, Any]:
        client = self._client()
        rows = (
            client.table("memory_promotion_candidates")
            .select("*")
            .eq("id", candidate_id)
            .eq("org_id", org_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not rows:
            raise ValueError("Promotion candidate not found")
        candidate = rows[0]
        if candidate.get("status") == MemoryPromotionStatus.REJECTED.value:
            raise ValueError("Cannot approve a rejected candidate")
        if candidate.get("status") == MemoryPromotionStatus.WRITTEN.value:
            await self._replace_corrected(client, candidate, org_id, approved_by_user_id)  # In case that failed the first time.
            return {"candidate_id": candidate_id, "memory_ids": candidate.get("memory_ids") or []}
        if self._being_saved(candidate):
            raise ValueError("This memory is being saved right now. Refresh to see it")

        candidate_type = str(candidate.get("candidate_type") or "")
        if candidate_type not in {
            "glossary",
            "workflow_pattern",
            "successful_response",
            "outcome_pattern",
            "decision_pattern",
        }:
            raise ValueError("Unsupported candidate type")

        provenance_map = {
            "glossary": MANUAL_GLOSSARY_PROVENANCE,
            "workflow_pattern": MANUAL_WORKFLOW_PROVENANCE,
            "successful_response": MANUAL_RESPONSE_PROVENANCE,
            "outcome_pattern": MANUAL_OUTCOME_PROVENANCE,
            "decision_pattern": MANUAL_DECISION_PROVENANCE,
        }
        reasoning = (
            f"Manually approved {candidate_type} candidate after human review "
            f"(frequency={candidate.get('frequency')}, departments={candidate.get('department_count')})."
        )
        snapshot = {
            "candidate_type": candidate_type,
            "frequency": candidate.get("frequency"),
            "department_count": candidate.get("department_count"),
            "approved_by": approved_by_user_id,
        }
        claimed = self._take(client, candidate, {"status": MemoryPromotionStatus.APPROVED.value})
        if claimed is None:
            raise ValueError("This memory was just changed or decided. Refresh to see it")
        result = self._promote_candidate(
            client,
            claimed,
            org_id=org_id,
            promotion_path="manual_approval",
            decision_reasoning=reasoning,
            threshold_snapshot=snapshot,
            provenance=provenance_map[candidate_type],
            expires_at=None,
            decided_by=approved_by_user_id,
            status_at_decision=MemoryPromotionStatus.APPROVED.value,
            if_it_fails=MemoryPromotionStatus.PENDING_APPROVAL.value,
        )
        await self._replace_corrected(client, candidate, org_id, approved_by_user_id)
        return result

    async def _replace_corrected(self, client: Any, candidate: dict[str, Any], org_id: str, user_id: str) -> None:
        """An approved correction replaces the memory it corrects."""
        corrected = safe_normalize_stored_dict(candidate, key="metadata").get("corrects_memory_ids") or []
        if not corrected:
            return
        in_use = client.table("agent_memories").select("id").eq("org_id", org_id).in_("id", [str(m) for m in corrected]).eq("is_active", True)
        for memory in in_use.execute().data or []:
            try:
                await self.rollback_memory(str(memory["id"]), org_id, user_id, "Replaced by a reviewed correction")
            except ValueError:
                continue

    async def edit_candidate(
        self,
        candidate_id: str,
        org_id: str,
        edited_by_user_id: str,
        content: str,
    ) -> dict[str, Any]:
        """Reword a candidate before anyone approves it.

        Only candidates still waiting for a decision can change. The fingerprint
        stays the one the original observation produced, so the same pattern
        seen again keeps landing on this candidate instead of a new one. The
        first wording is kept in ``metadata.original_content``.
        """
        text = " ".join(str(content or "").split())
        if not text:
            raise ValueError("A memory needs some text")
        if len(text) > 2000:
            raise ValueError("Keep a memory under 2,000 characters")
        client = self._client()
        rows = (
            client.table("memory_promotion_candidates")
            .select("*")
            .eq("id", candidate_id)
            .eq("org_id", org_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not rows:
            raise ValueError("Promotion candidate not found")
        candidate = rows[0]
        if candidate.get("status") not in {
            MemoryPromotionStatus.CANDIDATE.value,
            MemoryPromotionStatus.PENDING_APPROVAL.value,
        }:
            raise ValueError("Only a memory waiting for review can be edited")
        before = str(candidate.get("content") or "")
        if text == before:
            return candidate
        metadata = safe_normalize_stored_dict(candidate, key="metadata")
        metadata.setdefault("original_content", before)
        metadata["edited_by"] = edited_by_user_id
        metadata["edited_at"] = self._now().isoformat()
        update = {"content": text, "metadata": metadata}
        if self._save_if_unchanged(client, candidate, update) is None:
            raise ValueError("This memory was just changed or decided. Refresh to see it")
        from app.workflows.audit import write_audit_event

        write_audit_event(
            client,
            org_id,
            edited_by_user_id,
            "memory.candidate_edited",
            "memory_promotion_candidate",
            candidate_id,
            {"before": before[:500], "after": text[:500]},
        )
        return {**candidate, **update}

    async def request_correction(
        self,
        candidate_id: str,
        org_id: str,
        requested_by_user_id: str,
        content: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Suggest a fix for a memory Gravitre already uses.

        The memory in use is not changed. The corrected wording becomes a new
        candidate waiting for an admin, linked back through
        ``metadata.corrects_candidate_id``; approving it writes the new memory
        and retires the old one (see ``approve_candidate``).
        """
        text = " ".join(str(content or "").split())
        if not text:
            raise ValueError("A correction needs some text")
        if len(text) > 2000:
            raise ValueError("Keep a correction under 2,000 characters")
        client = self._client()
        rows = (
            client.table("memory_promotion_candidates")
            .select("*")
            .eq("id", candidate_id)
            .eq("org_id", org_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not rows:
            raise ValueError("Memory not found")
        original = rows[0]
        if original.get("status") in {
            MemoryPromotionStatus.CANDIDATE.value,
            MemoryPromotionStatus.PENDING_APPROVAL.value,
        }:
            raise ValueError("This memory is still waiting for review, so edit it instead")
        if self._being_saved(original):
            raise ValueError("This memory is being saved right now. Refresh to see it")
        if original.get("status") != MemoryPromotionStatus.WRITTEN.value:
            raise ValueError("Only a memory Gravitre is using can be corrected")
        before = str(original.get("content") or "")
        if text == before:
            raise ValueError("The correction is the same as the current memory")
        note = " ".join(str(reason or "").split())[:500]
        correction = self._upsert_candidate(
            client,
            org_id=org_id,
            source_table="memory_correction",
            source_id=candidate_id,
            candidate_type=str(original.get("candidate_type") or ""),
            content=text,
            memory_category=str(original.get("memory_category") or ""),
            status=MemoryPromotionStatus.PENDING_APPROVAL.value,
            frequency=int(original.get("frequency") or 1),
            department_count=int(original.get("department_count") or 1),
            metadata={
                "corrects_candidate_id": candidate_id,
                # With what the original itself replaced, in case that is still in use.
                "corrects_memory_ids": [str(x) for x in [
                    *(original.get("memory_ids") or []),
                    *(safe_normalize_stored_dict(original, key="metadata").get("corrects_memory_ids") or []),
                ]],
                "original_content": before,
                "reason": note or None,
                "requested_by": requested_by_user_id,
                "requested_at": self._now().isoformat(),
            },
        )
        if not correction:
            raise ValueError("This correction was turned down before, so it was not sent again")
        from app.workflows.audit import write_audit_event

        write_audit_event(
            client,
            org_id,
            requested_by_user_id,
            "memory.correction_requested",
            "memory_promotion_candidate",
            candidate_id,
            {"before": before[:500], "after": text[:500], "reason": note[:500], "correction_id": correction.get("id")},
        )
        return correction

    async def reject_candidate(
        self,
        candidate_id: str,
        org_id: str,
        rejected_by_user_id: str,
        reason: str | None = None,
    ) -> None:
        client = self._client()
        rows = (
            client.table("memory_promotion_candidates")
            .select("*")
            .eq("id", candidate_id)
            .eq("org_id", org_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not rows:
            raise ValueError("Promotion candidate not found")
        candidate = rows[0]
        if candidate.get("status") == MemoryPromotionStatus.WRITTEN.value:
            raise ValueError("This is already a memory in use, so take it back instead of turning it down")
        if self._being_saved(candidate):
            raise ValueError("This memory is being saved right now. Refresh to see it")
        if self._take(
            client, candidate, {"status": MemoryPromotionStatus.REJECTED.value, "rejection_reason": (reason or "").strip() or None}
        ) is None:
            raise ValueError("This memory was just changed or decided. Refresh to see it")
        self._record_audit(
            client,
            org_id=org_id,
            memory_id=None,
            candidate_id=candidate_id,
            source_table=str(candidate.get("source_table") or ""),
            source_id=str(candidate.get("source_id")) if candidate.get("source_id") else None,
            promotion_path="manual_approval",
            decision_reasoning=(reason or "Rejected by admin").strip(),
            threshold_snapshot={"candidate_type": candidate.get("candidate_type")},
            status_at_decision=MemoryPromotionStatus.REJECTED.value,
            decided_by=rejected_by_user_id,
            action="reject",
        )

    async def rollback_memory(
        self,
        memory_id: str,
        org_id: str,
        rolled_back_by_user_id: str,
        reason: str,
    ) -> None:
        if not (reason or "").strip():
            raise ValueError("Rollback reason is required")
        client = self._client()
        mem_rows = (
            client.table("agent_memories")
            .select("*")
            .eq("id", memory_id)
            .eq("org_id", org_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not mem_rows:
            raise ValueError("Memory not found")
        memory = mem_rows[0]
        client.table("agent_memories").update(
            {"is_active": False, "updated_at": self._now().isoformat()}
        ).eq("id", memory_id).execute()

        candidate_rows = (
            client.table("memory_promotion_candidates")
            .select("*")
            .eq("org_id", org_id)
            .contains("memory_ids", json.dumps([memory_id]))
            .limit(1)
            .execute()
            .data
            or []
        )
        candidate = candidate_rows[0] if candidate_rows else None
        if not candidate:
            written = (
                client.table("memory_promotion_candidates")
                .select("*")
                .eq("org_id", org_id)
                .eq("status", MemoryPromotionStatus.WRITTEN.value)
                .execute()
                .data
                or []
            )
            for row in written:
                ids = row.get("memory_ids") or []
                if memory_id in [str(x) for x in ids]:
                    candidate = row
                    break
        if candidate:
            client.table("memory_promotion_candidates").update(
                {
                    "status": MemoryPromotionStatus.ROLLED_BACK.value,
                    "updated_at": self._now().isoformat(),
                }
            ).eq("id", candidate["id"]).execute()
            if candidate.get("source_table") == "org_glossary_terms" and candidate.get("source_id"):
                client.table("org_glossary_terms").update({"status": "candidate"}).eq(
                    "id", candidate["source_id"]
                ).neq("status", "rejected").execute()  # Its document is gone.

        self._record_audit(
            client,
            org_id=org_id,
            memory_id=memory_id,
            candidate_id=str(candidate["id"]) if candidate else None,
            source_table=str(memory.get("provenance") or "agent_memories"),
            source_id=None,
            promotion_path="manual_approval",
            decision_reasoning=reason.strip(),
            threshold_snapshot={"rolled_back_memory_id": memory_id},
            status_at_decision=MemoryPromotionStatus.ROLLED_BACK.value,
            decided_by=rolled_back_by_user_id,
            action="rollback",
        )

    async def run_expiration_check(self, org_id: str) -> dict[str, Any]:
        """In a thread: done on the event loop, one round over 50 workspaces kept every other request waiting."""
        return await run_io(self._expire_due_memories, org_id)

    def _expire_due_memories(self, org_id: str) -> dict[str, Any]:
        client = self._client()
        now = self._now()
        expired_count = 0
        reset_count = 0

        auto_memories = (
            client.table("agent_memories")
            .select("*")
            .eq("org_id", org_id)
            .eq("is_active", True)
            .like("provenance", f"{V4_PROVENANCE_PREFIX}auto:%")
            .execute()
            .data
            or []
        )
        for memory in auto_memories:
            memory_id = str(memory["id"])
            expires_at_raw = memory.get("expires_at")
            created_at_raw = memory.get("created_at")
            usage_count = int(memory.get("usage_count") or 0)
            last_retrieved = memory.get("last_retrieved_at") or created_at_raw
            should_expire = False

            if expires_at_raw:
                expires_at = datetime.fromisoformat(str(expires_at_raw).replace("Z", "+00:00"))
                if expires_at <= now:
                    term = None
                    prov = str(memory.get("provenance") or "")
                    if "glossary" in prov:
                        content = str(memory.get("content") or "")
                        if "Company term '" in content:
                            term = content.split("Company term '", 1)[1].split("'", 1)[0]
                    if term:
                        term_rows = (
                            client.table("org_glossary_terms")
                            .select("frequency")
                            .eq("org_id", org_id)
                            .eq("term", term)
                            .limit(1)
                            .execute()
                            .data
                            or []
                        )
                        freq = int(term_rows[0]["frequency"]) if term_rows else 0
                        dept_count = self._count_departments_for_term(client, org_id, term)
                        if (
                            freq >= self.AUTO_PROMOTE_MIN_OCCURRENCES
                            and dept_count >= self.AUTO_PROMOTE_MIN_DEPARTMENTS
                        ):
                            new_expires = now + timedelta(days=self.AUTO_PROMOTED_TTL_DAYS)
                            client.table("agent_memories").update(
                                {"expires_at": new_expires.isoformat()}
                            ).eq("id", memory_id).execute()
                            reset_count += 1
                            continue
                    should_expire = True

            if not should_expire and usage_count == 0 and last_retrieved:
                last_dt = datetime.fromisoformat(str(last_retrieved).replace("Z", "+00:00"))
                if last_dt + timedelta(days=self.USAGE_DECAY_DAYS) <= now:
                    should_expire = True

            if should_expire:
                switched_off = client.table("agent_memories").update({"is_active": False}).eq(
                    "id", memory_id
                ).eq("is_active", True).execute().data
                if not switched_off:  # Another check, or a person, was first.
                    continue
                self._record_audit(
                    client,
                    org_id=org_id,
                    memory_id=memory_id,
                    candidate_id=None,
                    source_table="agent_memories",
                    source_id=None,
                    promotion_path="auto",
                    decision_reasoning=(
                        f"Auto-promoted memory expired after TTL/decay policy "
                        f"(usage_count={usage_count}, ttl_days={self.AUTO_PROMOTED_TTL_DAYS}, "
                        f"usage_decay_days={self.USAGE_DECAY_DAYS})."
                    ),
                    threshold_snapshot={
                        "usage_count": usage_count,
                        "auto_promoted_ttl_days": self.AUTO_PROMOTED_TTL_DAYS,
                        "usage_decay_days": self.USAGE_DECAY_DAYS,
                    },
                    status_at_decision=MemoryPromotionStatus.EXPIRED.value,
                    action="expire",
                )
                expired_count += 1

        return {"org_id": org_id, "expired": expired_count, "ttl_reset": reset_count}

    async def list_candidates_with_ml_advice(self, org_id: str, **filters: Any) -> dict[str, Any]:
        """Attach advisory model scores to review rows; never approve or reorder.

        The existing list remains the source of tenant-authorized candidates.
        Counts-only consumers keep using list_candidates without inference.
        """
        from app.ml.model_catalog import infer_catalog_capability

        result = await run_io(self.list_candidates, org_id, **filters)
        items = result.get("items") or []
        if not items:
            return result
        try:
            inference = await infer_catalog_capability(
                org_id, "memory_promotion_scorer", {"inputs": items[:100]}, settings=self.settings, source="memory_review",
            )
            probabilities = inference.get("probabilities")
            if (inference.get("status") == "ok" and isinstance(probabilities, list)
                    and len(probabilities) == len(items[:100])):
                result["items"] = [
                    {**item, "mlAdvice": {"approval_probability": probabilities[index].get("approve"),
                                         "registry_ref": inference.get("registry_ref"), "advisory_only": True}}
                    if index < len(probabilities) else item for index, item in enumerate(items)
                ]
            result["ml_inference_status"] = inference.get("status", "not_verified")
        except Exception:  # Optional scores must not hide the human review queue.
            result["ml_inference_status"] = "not_verified"
        return result

    def list_candidates(
        self,
        org_id: str,
        *,
        status: str | None = None,
        source: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        client = self._client()
        q = client.table("memory_promotion_candidates").select("*", count="exact").eq("org_id", org_id)
        if status:
            q = q.eq("status", status)
        if source:
            q = q.eq("source_table", source)
        result = q.order("updated_at", desc=True).range(offset, offset + limit - 1).execute()
        items = result.data or []
        connectors_by_source = self._source_connectors_for_candidates(client, org_id, items)
        enriched = []
        for item in items:
            source_connector = connectors_by_source.get(str(item.get("source_id") or ""))
            enriched.append(
                {
                    **item,
                    **({"sourceConnector": source_connector} if source_connector else {}),
                    "thresholdComparison": {
                        "frequency": item.get("frequency"),
                        "departmentCount": item.get("department_count"),
                        "autoPromoteMinOccurrences": self.AUTO_PROMOTE_MIN_OCCURRENCES,
                        "autoPromoteMinDepartments": self.AUTO_PROMOTE_MIN_DEPARTMENTS,
                        "meetsAutoThreshold": (
                            int(item.get("frequency") or 0) >= self.AUTO_PROMOTE_MIN_OCCURRENCES
                            and int(item.get("department_count") or 0)
                            >= self.AUTO_PROMOTE_MIN_DEPARTMENTS
                            and item.get("candidate_type") == "glossary"
                        ),
                        "canAutoPromote": item.get("candidate_type") == "glossary",
                    },
                }
            )
        return {"items": enriched, "total": result.count or len(items), "limit": limit, "offset": offset}

    def _source_connectors_for_candidates(
        self,
        client: Any,
        org_id: str,
        items: list[dict[str, Any]],
    ) -> dict[str, dict[str, Any]]:
        """Connector each agent-memory candidate was learned from, keyed by source_id.

        Read-only. Only when memory source lineage is on: the
        ``agent_memories.source_connector_id`` column arrives with migration
        20261012070000, so flag-off reads stay exactly as before. Any read error
        means no connector is shown (never a guessed one).
        """
        from app.services.memory_contamination_guard import lineage_required

        if not lineage_required(self.settings):
            return {}
        memory_ids = sorted(
            {
                str(item.get("source_id"))
                for item in items
                if item.get("source_table") == "agent_memories" and item.get("source_id")
            }
        )
        if not memory_ids:
            return {}
        try:
            memories = (
                client.table("agent_memories")
                .select("id, source_connector_id")
                .eq("org_id", org_id)
                .in_("id", memory_ids)
                .execute()
                .data
                or []
            )
            by_memory = {
                str(row.get("id")): str(row.get("source_connector_id"))
                for row in memories
                if row.get("source_connector_id")
            }
            if not by_memory:
                return {}
            connectors = (
                client.table("connectors")
                .select("id, type, name, status, deleted_at")
                .eq("org_id", org_id)
                .in_("id", sorted(set(by_memory.values())))
                .execute()
                .data
                or []
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("memory_candidate_source_connector_skipped org_id=%s error=%s", org_id, exc)
            return {}
        from app.services.connector_semantic_registry import connector_display_name
        from app.services.memory_source_liveness import DEAD_CONNECTOR_STATUSES

        named: dict[str, dict[str, Any]] = {}
        for row in connectors:
            vendor = str(row.get("type") or "").strip().lower()
            display = connector_display_name(vendor) if vendor else ""
            name = str(row.get("name") or "").strip() or display
            if not name:
                continue
            status = str(row.get("status") or "").strip().lower()
            named[str(row.get("id"))] = {
                "name": name,
                "type": display or None,
                "connected": not row.get("deleted_at") and status not in DEAD_CONNECTOR_STATUSES,
            }
        return {
            memory_id: named[connector_id]
            for memory_id, connector_id in by_memory.items()
            if connector_id in named
        }

    def list_audit(
        self,
        org_id: str,
        *,
        memory_id: str | None = None,
        since: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        client = self._client()
        q = client.table("agent_memory_promotion_audit").select("*", count="exact").eq("org_id", org_id)
        if memory_id:
            q = q.eq("memory_id", memory_id)
        if since:
            q = q.gte("decided_at", since.isoformat())
        result = q.order("decided_at", desc=True).range(offset, offset + limit - 1).execute()
        rows = result.data or []
        return {
            "items": [
                {
                    **row,
                    "decisionReasoning": row.get("decision_reasoning"),
                    "thresholdSnapshot": row.get("threshold_snapshot") or {},
                    "promotionPath": row.get("promotion_path"),
                    "rollbackPath": f"/api/admin/memory-promotion/memories/{row.get('memory_id')}/rollback"
                    if row.get("memory_id")
                    else None,
                }
                for row in rows
            ],
            "total": result.count or len(rows),
            "limit": limit,
            "offset": offset,
        }

    def list_recent_auto_promotions(
        self,
        org_id: str,
        *,
        since_hours: int = 24,
        limit: int = 50,
    ) -> dict[str, Any]:
        since = self._now() - timedelta(hours=since_hours)
        audit = self.list_audit(org_id, since=since, limit=limit, offset=0)
        auto_items = [
            item
            for item in audit["items"]
            if item.get("promotion_path") == "auto" and item.get("action") == "promote"
        ]
        return {
            "items": auto_items,
            "since": since.isoformat(),
            "rollbackEndpoint": "/api/admin/memory-promotion/memories/{memory_id}/rollback",
        }

    def verify_audit_coverage(self, org_id: str) -> dict[str, Any]:
        """Invariant check: every v4 memory has at least one audit row."""
        client = self._client()
        memories = (
            client.table("agent_memories")
            .select("id, provenance")
            .eq("org_id", org_id)
            .like("provenance", f"{V4_PROVENANCE_PREFIX}%")
            .execute()
            .data
            or []
        )
        missing: list[str] = []
        for memory in memories:
            memory_id = str(memory["id"])
            audits = (
                client.table("agent_memory_promotion_audit")
                .select("id")
                .eq("org_id", org_id)
                .eq("memory_id", memory_id)
                .limit(1)
                .execute()
                .data
                or []
            )
            if not audits:
                missing.append(memory_id)
        return {
            "v4_memory_count": len(memories),
            "missing_audit_count": len(missing),
            "missing_memory_ids": missing,
            "complete": len(missing) == 0,
        }


_memory_promotion_service: MemoryPromotionService | None = None


def get_memory_promotion_service(settings: Settings | None = None) -> MemoryPromotionService:
    global _memory_promotion_service
    if settings is not None:
        return MemoryPromotionService(settings=settings)
    if _memory_promotion_service is None:
        _memory_promotion_service = MemoryPromotionService()
    return _memory_promotion_service
