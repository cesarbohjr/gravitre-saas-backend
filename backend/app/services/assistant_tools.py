"""Assistant server-side tools (STA-148 / AI-016).

Each tool is org-scoped. Outputs are fenced by the assistant router before model
injection — never treat tool payloads as instructions.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import Settings
from app.connectors.constants import connector_environment_candidates
from app.core.logging import get_logger
from app.services.approval_expectation import current_environment
from app.services.model_router import TaskType, get_model_router
from app.services.org_context_service import get_org_context_service
from app.services.run_stop_reason import stop_reasons
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)

_CONNECTOR_STATUS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_ANALYTICS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_ASSISTANT_TOOL_CACHE_TTL_SECONDS = 45


def _cache_get(cache: dict[str, tuple[float, dict[str, Any]]], key: str) -> dict[str, Any] | None:
    row = cache.get(key)
    if not row:
        return None
    ts, payload = row
    if time.time() - ts > _ASSISTANT_TOOL_CACHE_TTL_SECONDS:
        cache.pop(key, None)
        return None
    return payload


def _cache_set(cache: dict[str, tuple[float, dict[str, Any]]], key: str, payload: dict[str, Any]) -> dict[str, Any]:
    cache[key] = (time.time(), payload)
    return payload

TOOL_DISPLAY_NAMES: dict[str, str] = {
    "knowledge_base": "searchKnowledgeBase",
    "agent_status": "getAgentStatus",
    "connector_status": "getConnectorStatus",
    "workflow_runs": "getWorkflowRuns",
    "schedules_list": "listSchedules",
    "analytics": "getAnalytics",
    "search_web": "searchWeb",
    "generate_document": "generateDocument",
    "run_agent_task": "runAgentTask",
    "create_workflow": "createWorkflow",
    "execute_workflow": "executeWorkflow",
    "create_agent": "createAgent",
    "dependency_impact": "estimateDependencyImpact",
    "code_transform": "codeTransform",
}

DEFAULT_ASSISTANT_TOOLS = ["knowledge_base", "agent_status", "connector_status"]

_SCHEMA_VERSION = 2


def knowledge_base_output_from_retrieval(
    rag_sources: list[dict[str, Any]],
    metrics: dict[str, Any] | None = None,
    memory_context: dict[str, Any] | None = None,
    *,
    agent_id: str | None = None,
) -> dict[str, Any]:
    """Shape unified retrieval hits like the knowledge_base tool (no second retrieve call)."""
    scope = "agent" if agent_id else "organization"
    results = []
    sources = []
    for item in rag_sources:
        # A passage names its document. Its own id isn't a source's, so it is never used as one.
        # Neither is a web result's or a pack's: what it said goes with it, whole, since nothing here can look it up again.
        of_document = bool(item.get("document_id"))
        kind = str(item.get("kind") or "")
        before, colon, _ = str(item.get("id") or "").partition(":")
        if not kind and colon and before in {"memory", "graph", "glossary"}:
            kind = before  # Merged with the documents, a row keeps its id but not its kind.
        outside = kind in {"internet", "intelligence_pack"}
        own_id = not of_document and not outside and kind not in {"memory", "graph", "glossary"}
        source_id = str(item.get("source_id") or item.get("sourceId") or (item.get("id") if own_id else None) or "").strip()
        url = str(item.get("url") or item.get("href") or "").strip() or None
        title = str(item.get("source") or item.get("title") or "Knowledge Source")
        said = item.get("said") or item.get("content") or item.get("snippet") or item.get("excerpt") or ""
        snippet = said[: 1200 if outside else 280]
        result_row: dict[str, Any] = {
            "title": title,
            "snippet": snippet,
            "relevance": round(float(item.get("score") or 0.0), 2),
        }
        source_row: dict[str, Any] = {
            "title": title,
            "excerpt": snippet,
        }
        if source_id:
            result_row["sourceId"] = source_id
            source_row["sourceId"] = source_id
        if kind:
            result_row["kind"] = source_row["kind"] = kind  # Says which rows are background, such as a memory.
        passage = "" if kind in {"memory", "graph", "glossary"} else str(item.get("chunk_id") or (item.get("id") if of_document else None) or "").strip()
        if passage:
            result_row["passageId"] = source_row["passageId"] = passage
        if url:
            result_row["url"] = url
            source_row["url"] = url
        file_path = str(item.get("file_path") or item.get("path") or "").strip() or None
        file_name = str(item.get("file_name") or item.get("fileName") or "").strip() or None
        page = item.get("page")
        section = str(item.get("section") or "").strip() or None
        if file_path:
            result_row["filePath"] = file_path
            source_row["filePath"] = file_path
        if file_name:
            result_row["fileName"] = file_name
            source_row["fileName"] = file_name
        if page is not None:
            result_row["page"] = page
            source_row["page"] = page
        if section:
            result_row["section"] = section
            source_row["section"] = section
        results.append(result_row)
        sources.append(source_row)
    memory_hits: list[dict[str, Any]] = []
    for key in ("memories", "patterns", "facts"):
        for row in (memory_context or {}).get(key) or []:
            if isinstance(row, dict):
                memory_hits.append(
                    {
                        "category": key.rstrip("s") if key.endswith("s") else key,
                        "content": str(row.get("content") or row.get("text") or "")[:280],
                        "score": round(float(row.get("score") or 0.0), 2),
                    }
                )
    payload: dict[str, Any] = {
        "results": results,
        "sources": sources,
        "totalResults": len(results),
        "method": str((metrics or {}).get("embedding_method") or "unified_retrieval"),
        "scope": scope,
    }
    if (metrics or {}).get("partial"):
        payload["partial"] = True  # Some documents this person may read were not searched by their words.
    if memory_hits:
        payload["memoryHits"] = memory_hits
        payload["memoryHitCount"] = len(memory_hits)
    if agent_id:
        payload["agentId"] = agent_id
    return payload


async def tool_knowledge_base(
    org_id: str,
    query: str,
    settings: Settings,
    *,
    agent_id: str | None = None,
    user_id: str | None = None,
    environment_name: str = "production",
) -> dict[str, Any]:
    try:
        from app.services.unified_retrieval_service import (
            RetrievalScopes,
            get_unified_retrieval_service,
        )

        client = get_supabase_client(settings)
        use_agent_memory = bool(agent_id)
        connected: list[str] = []
        try:
            from app.services.connector_snapshot_cache import list_connected_integrations_cached

            connected = list_connected_integrations_cached(
                client, org_id, environment_name=environment_name, force_live=False
            )
        except Exception:  # noqa: BLE001
            connected = []
        bundle = await get_unified_retrieval_service().retrieve(
            org_id=org_id,
            query=query,
            client=client,
            agent={"id": agent_id or ""},
            parameters={
                "rag_top_k": 5,
                "connected_integrations": connected,
            },
            scopes=RetrievalScopes(
                knowledge=True,
                org_context=False,
                agent_memory=use_agent_memory,
            ),
            user_id=user_id,
            environment_name=environment_name,
        )
        return knowledge_base_output_from_retrieval(
            bundle.rag_sources,
            bundle.metrics,
            bundle.memory_context,
            agent_id=agent_id,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("assistant knowledge_base tool failed org_id=%s error=%s", org_id, str(exc))
        return {"results": [], "totalResults": 0, "error": "knowledge base unavailable"}


def tool_agent_status(org_id: str, settings: Settings, *, agent_id: str | None = None) -> dict[str, Any]:
    """G1 — canonical agent roster (agents + operators), aligned with Intelligence map."""
    try:
        from app.services.intelligence_agent_roster import load_canonical_agents

        client = get_supabase_client(settings)
        canonical, _ = load_canonical_agents(client, org_id)
        if agent_id:
            canonical = [a for a in canonical if a.id == agent_id]
        agents = [
            {
                "id": a.id,
                "name": a.businessLabel,
                "status": a.configuredStatus,
                "department": a.department,
                "isConfiguredActive": a.isConfiguredActive,
                "isCurrentlyRunning": a.isCurrentlyRunning,
                "executionStatus": a.executionStatus,
                "source": a.source.system,
            }
            for a in canonical
        ]
        return {
            "agents": agents,
            "configuredActiveCount": sum(1 for a in canonical if a.isConfiguredActive),
            "currentlyRunningCount": sum(1 for a in canonical if a.isCurrentlyRunning),
            "canonical": True,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("assistant agent_status tool failed org_id=%s error=%s", org_id, str(exc))
        return {"agents": [], "error": "agent status unavailable"}


def tool_connector_status(
    org_id: str,
    settings: Settings,
    *,
    environment_name: str = "production",
) -> dict[str, Any]:
    cache_key = f"{org_id}:{environment_name}"
    cached = _cache_get(_CONNECTOR_STATUS_CACHE, cache_key)
    if cached is not None:
        return cached
    try:
        from app.connectors.connector_availability_service import list_connector_availability

        client = get_supabase_client(settings)
        connectors = list_connector_availability(
            client,
            org_id,
            settings,
            environment_name=environment_name,
            force_live=True,
        )
        return _cache_set(_CONNECTOR_STATUS_CACHE, cache_key, {"connectors": connectors})
    except Exception as exc:  # noqa: BLE001
        logger.warning("assistant connector_status tool failed org_id=%s error=%s", org_id, str(exc))
        return {"connectors": [], "error": "connector status unavailable"}


def tool_workflow_runs(
    org_id: str,
    settings: Settings,
    *,
    limit: int = 10,
    status_filter: str | None = None,
) -> dict[str, Any]:
    try:
        client = get_supabase_client(settings)
        q = (
            client.table("workflow_runs")
            .select("id,workflow_id,status,run_type,created_at,completed_at,error_message")
            .eq("org_id", org_id)
            .in_("environment", connector_environment_candidates(current_environment()))
            .order("created_at", desc=True)
            .limit(max(1, min(limit, 25)))
        )
        if status_filter == "failed":
            # A run that was only partly done also failed: leaving it out would hide it.
            q = q.in_("status", ["failed", "partial_success"])
        elif status_filter:
            q = q.eq("status", status_filter)
        rows = q.execute().data or []
        stops = stop_reasons(client, org_id, {str(row.get("id")): row.get("status") for row in rows})
        workflow_ids = list({str(row.get("workflow_id")) for row in rows if row.get("workflow_id")})
        workflow_names: dict[str, str] = {}
        if workflow_ids:
            wf = (
                client.table("workflow_defs")
                .select("id,name")
                .eq("org_id", org_id)
                .in_("id", workflow_ids)
                .execute()
            )
            workflow_names = {str(w["id"]): w.get("name") or "" for w in (wf.data or [])}
        runs = []
        for row in rows:
            wf_id = str(row.get("workflow_id") or "")
            runs.append(
                {
                    "id": str(row.get("id")),
                    "workflowId": wf_id or None,
                    "workflowName": workflow_names.get(wf_id) or None,
                    "status": str(row.get("status") or "unknown"),
                    "runType": str(row.get("run_type") or "execute"),
                    "createdAt": row.get("created_at"),
                    "completedAt": row.get("completed_at"),
                    "errorMessage": row.get("error_message"),
                    "stopReason": stops.get(str(row.get("id"))),
                }
            )
        return {"runs": runs, "total": len(runs)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("assistant workflow_runs tool failed org_id=%s error=%s", org_id, str(exc))
        return {"runs": [], "total": 0, "error": "workflow runs unavailable"}


def _infer_run_status_filter(query: str) -> str | None:
    lowered = query.lower()
    for status in ("failed", "completed", "running", "pending", "cancelled"):
        if status in lowered:
            return status
    return None


def tool_schedules_list(
    org_id: str,
    settings: Settings,
    *,
    environment_name: str = "production",
    query: str = "",
    workflow_id: str | None = None,
) -> dict[str, Any]:
    """List projected schedule occurrences for the calendar window (default: this month).

    Use for questions like "what's scheduled this month" — do not invent occurrences.
    """
    from calendar import monthrange
    from datetime import datetime, timedelta, timezone

    from app.billing.service import get_supabase_client
    from app.services.schedules_aggregation_service import (
        default_projection_window,
        list_scheduled_items,
        parse_iso_datetime,
    )

    try:
        client = get_supabase_client(settings)
        now = datetime.now(timezone.utc)
        lowered = (query or "").lower()
        if "next week" in lowered:
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            end = start + timedelta(days=8)
        elif "today" in lowered:
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            end = start + timedelta(days=1)
        else:
            # Default: current calendar month (± padding from aggregator helper).
            start, end = default_projection_window(now)
            if "this month" in lowered or "scheduled" in lowered:
                month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                last_day = monthrange(now.year, now.month)[1]
                start = month_start
                end = month_start.replace(day=last_day) + timedelta(days=1)

        items = list_scheduled_items(
            client,
            org_id,
            environment_name,
            workflow_id=workflow_id,
            window_start=start,
            window_end=end,
        )
        upcoming: list[dict[str, Any]] = []
        for item in items:
            title = str(item.get("title") or "Schedule")
            kind = str(item.get("kind") or "workflow")
            status = str(item.get("status") or "")
            occurrences = list(item.get("occurrences") or [])
            if occurrences:
                for occ in occurrences[:40]:
                    upcoming.append(
                        {
                            "at": occ,
                            "title": title,
                            "kind": kind,
                            "status": status,
                            "workflowId": item.get("workflowId"),
                            "scheduleType": item.get("scheduleType"),
                            "timezone": item.get("timezone"),
                        }
                    )
            elif item.get("nextRunAt"):
                upcoming.append(
                    {
                        "at": item.get("nextRunAt"),
                        "title": title,
                        "kind": kind,
                        "status": status,
                        "workflowId": item.get("workflowId"),
                        "scheduleType": item.get("scheduleType"),
                        "timezone": item.get("timezone"),
                    }
                )
            elif item.get("startedAt"):
                started = parse_iso_datetime(str(item.get("startedAt")))
                if started and start <= started < end:
                    upcoming.append(
                        {
                            "at": item.get("startedAt"),
                            "title": title,
                            "kind": kind,
                            "status": status,
                            "workflowId": item.get("workflowId"),
                        }
                    )

        upcoming.sort(key=lambda row: str(row.get("at") or ""))
        return {
            "windowStart": start.isoformat(),
            "windowEnd": end.isoformat(),
            "itemCount": len(items),
            "occurrenceCount": len(upcoming),
            "occurrences": upcoming[:80],
            "guidance": (
                "Answer from these occurrences only. If empty, say nothing is scheduled "
                "in the window — do not invent calendar entries."
            ),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("assistant schedules_list tool failed org_id=%s error=%s", org_id, str(exc))
        return {"occurrences": [], "occurrenceCount": 0, "error": "schedules unavailable"}


def tool_analytics(
    org_id: str,
    settings: Settings,
    *,
    user_id: str | None = None,
) -> dict[str, Any]:
    here = current_environment()
    cache_key = f"{org_id}:{here}:{user_id or 'org'}"
    cached = _cache_get(_ANALYTICS_CACHE, cache_key)
    if cached is not None:
        return cached
    try:
        client = get_supabase_client(settings)
        service = get_org_context_service()
        snapshot = service.get_snapshot(client, org_id, environment_name=here, depth="full", user_id=user_id)
        since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        run_rows = (
            client.table("workflow_runs")
            .select("status")
            .eq("org_id", org_id)
            .gte("created_at", since)
            .execute()
            .data
            or []
        )
        from app.services.workflow_fleet import FINISHED_RUN_STATUSES

        status_counts: dict[str, int] = {}
        for row in run_rows:
            key = str(row.get("status") or "unknown")
            status_counts[key] = status_counts.get(key, 0) + 1
        total_runs = len(run_rows)
        completed = status_counts.get("completed", 0)
        finished = sum(status_counts.get(key, 0) for key in FINISHED_RUN_STATUSES)
        success_rate = round((completed / finished) * 100, 1) if finished else None
        payload = {
            "orgName": snapshot.get("orgName"),
            "counts": snapshot.get("counts") or {},
            "connectedIntegrations": snapshot.get("connectedIntegrations") or [],
            "openAlerts": len(snapshot.get("alerts") or []),
            "last7Days": {
                "totalRuns": total_runs,
                "statusBreakdown": status_counts,
                "successRatePercent": success_rate,
            },
        }
        try:
            from app.services.chat_hosted_file_service import (
                get_chat_hosted_file_service,
                status_breakdown_chart_html,
            )

            chart_html = status_breakdown_chart_html(
                "Workflow runs (7d)",
                status_counts,
            )
            code = (
                "statusBreakdown = "
                + repr(status_counts)
                + f"\ntotalRuns = {total_runs}\nsuccessRatePercent = {success_rate!r}\n"
            )
            payload["previewHtml"] = chart_html
            payload["code"] = code
            payload["previewFormat"] = "html"
            hosted = get_chat_hosted_file_service().persist_html_chart(
                client,
                settings,
                org_id=org_id,
                title="workflow-runs-7d",
                preview_html=chart_html,
                code=code,
            )
            payload["hostedFiles"] = hosted.get("hostedFiles") or []
            payload["fileId"] = hosted.get("file_id")
        except Exception as chart_exc:  # noqa: BLE001
            logger.warning("analytics_preview_host_failed org_id=%s error=%s", org_id, str(chart_exc)[:200])
        return _cache_set(_ANALYTICS_CACHE, cache_key, payload)
    except Exception as exc:  # noqa: BLE001
        logger.warning("assistant analytics tool failed org_id=%s error=%s", org_id, str(exc))
        return {"error": "analytics unavailable"}


async def tool_search_web(query: str, settings: Settings, *, org_id: str | None = None, client: Any | None = None) -> dict[str, Any]:
    from app.services.adaptive_research_cascade import _internet_research_allowed
    from app.services.web_research import WebResearchNotConfiguredError, search_web

    if not _internet_research_allowed(settings):
        return {
            "results": [],
            "totalResults": 0,
            "error": "Internet research is not enabled for this environment",
        }
    try:
        return await search_web(query, settings=settings, max_results=5, org_id=org_id, client=client)
    except WebResearchNotConfiguredError:
        return {"results": [], "totalResults": 0, "error": "web search not configured"}


async def tool_generate_document(org_id: str, query: str, settings: Settings) -> dict[str, Any]:
    topic = query.strip() or "Untitled document"
    try:
        router = get_model_router()
        result = await router.complete(
            task_type=TaskType.CONTENT_GENERATION,
            prompt=(
                f"Create a concise markdown document about: {topic}\n\n"
                "Use headings, bullet lists, and short paragraphs. Output only the document body."
            ),
            system_prompt=(
                "You write clear operational documents for an enterprise automation platform. "
                "Do not include preamble or meta commentary."
            ),
            org_id=org_id,
        )
        content = (result.content or "").strip()
        title_match = re.search(r"^#\s+(.+)$", content, re.MULTILINE)
        title = title_match.group(1).strip() if title_match else topic[:80]
        payload: dict[str, Any] = {
            "title": title,
            "format": "markdown",
            "content": content,
            "wordCount": len(content.split()),
            "code": content,
            "previewFormat": "markdown",
        }
        if content:
            try:
                from app.services.chat_hosted_file_service import get_chat_hosted_file_service

                client = get_supabase_client(settings)
                hosted = get_chat_hosted_file_service().persist_document(
                    client,
                    settings,
                    org_id=org_id,
                    title=title,
                    markdown=content,
                )
                payload.update(
                    {
                        "hostedFiles": hosted.get("hostedFiles") or [],
                        "previewHtml": hosted.get("previewHtml"),
                        "fileId": hosted.get("file_id"),
                    }
                )
            except Exception as host_exc:  # noqa: BLE001
                logger.warning(
                    "generate_document_host_failed org_id=%s error=%s",
                    org_id,
                    str(host_exc)[:200],
                )
                from app.services.chat_hosted_file_service import markdown_to_simple_html

                payload["previewHtml"] = markdown_to_simple_html(title, content)
        return payload
    except Exception as exc:  # noqa: BLE001
        logger.warning("assistant generate_document tool failed org_id=%s error=%s", org_id, str(exc))
        return {"title": topic[:80], "format": "markdown", "content": "", "error": "document generation failed"}


def _resolve_agent_for_task(
    client: Any,
    org_id: str,
    query: str,
    *,
    agent_id: str | None,
) -> dict[str, Any] | None:
    from app.services.handoff_service import get_agent

    if agent_id:
        return get_agent(client, org_id, agent_id)
    rows = (
        client.table("agents")
        .select("id,org_id,name,purpose,role,model,systems,status,config,trained_model_id")
        .eq("org_id", org_id)
        .eq("status", "active")
        .limit(50)
        .execute()
        .data
        or []
    )
    if not rows:
        return None
    lowered = query.lower()
    for row in rows:
        name = str(row.get("name") or "").lower()
        if name and name in lowered:
            return dict(row)
    if len(rows) == 1:
        return dict(rows[0])
    return None


async def tool_run_agent_task(
    org_id: str,
    query: str,
    settings: Settings,
    *,
    agent_id: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    from app.services.handoff_service import run_agent_task

    client = get_supabase_client(settings)
    agent = _resolve_agent_for_task(client, org_id, query, agent_id=agent_id)
    if not agent:
        names = [
            str(row.get("name") or "Agent")
            for row in (
                client.table("agents")
                .select("name")
                .eq("org_id", org_id)
                .limit(10)
                .execute()
                .data
                or []
            )
        ]
        return {
            "error": "Specify an agent or mention an active agent by name",
            "availableAgents": names,
        }
    try:
        output = await run_agent_task(
            settings,
            org_id=org_id,
            agent=agent,
            task=query,
            actor_id=user_id,
        )
        return {
            "agentId": str(agent.get("id")),
            "agentName": str(agent.get("name") or "Agent"),
            "status": output.get("status"),
            "output": output.get("output"),
            "reactTraceSteps": len(output.get("react_trace") or []),
            "outcomeVerified": bool(output.get("outcome_verified")),
            "outcome": output.get("outcome") if isinstance(output.get("outcome"), dict) else {},
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "assistant run_agent_task tool failed org_id=%s agent_id=%s error=%s",
            org_id,
            agent.get("id"),
            str(exc),
        )
        return {
            "agentId": str(agent.get("id")),
            "agentName": str(agent.get("name") or "Agent"),
            "error": "agent task failed",
        }


def _draft_workflow_name(query: str) -> str:
    cleaned = re.sub(r"\s+", " ", query.strip())
    if not cleaned:
        return "Assistant Draft Workflow"
    first_line = cleaned.split("\n", 1)[0].strip()
    if len(first_line) > 80:
        return first_line[:77] + "..."
    return first_line


def tool_create_agent(
    org_id: str,
    query: str,
    settings: Settings,
    *,
    user_id: str | None = None,
    name: str | None = None,
    purpose: str | None = None,
) -> dict[str, Any]:
    from app.auth.dependencies import may_change_shared_agents
    from app.operators.repository import create_operator
    from app.services.entity_link_service import build_entity_url
    from app.workflows.audit import write_audit_event

    agent_name = (name or _draft_workflow_name(query)).strip()[:120]
    agent_purpose = (purpose or query or "").strip()[:500] or None
    try:
        client = get_supabase_client(settings)
        if not user_id or not may_change_shared_agents(client, org_id, user_id):
            return {"error": "Only an owner or admin can create a shared agent. Ask one of them to add it."}
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user_id or "system",
            action="tool.invoke.requested",
            resource_type="agent",
            resource_id=org_id,
            metadata={"action": "assistant.create_agent", "name": agent_name},
        )
        operator = create_operator(
            client,
            org_id,
            {
                "name": agent_name,
                "description": agent_purpose,
                "role": "assistant",
                "status": "inactive",
                "capabilities": [],
            },
            user_id,
        )
        agent_id = str(operator["id"])
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user_id or "system",
            action="tool.invoke.completed",
            resource_type="agent",
            resource_id=agent_id,
            metadata={"action": "assistant.create_agent", "name": agent_name},
        )
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user_id or "system",
            action="agent.created",
            resource_type="agent",
            resource_id=agent_id,
            metadata={"source": "assistant_tools", "name": agent_name},
        )
        return {
            "id": agent_id,
            "name": agent_name,
            "url": build_entity_url("agent", agent_id),
            "message": f"Agent “{agent_name}” created — open the agent page to configure it",
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("assistant create_agent tool failed org_id=%s error=%s", org_id, str(exc))
        return {"error": "agent create failed"}


def tool_create_workflow(
    org_id: str,
    query: str,
    settings: Settings,
    *,
    user_id: str | None = None,
) -> dict[str, Any]:
    from app.workflows.audit import write_audit_event

    name = _draft_workflow_name(query)
    client = None
    try:
        client = get_supabase_client(settings)
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user_id or "system",
            action="tool.invoke.requested",
            resource_type="workflow",
            resource_id=org_id,
            metadata={"action": "assistant.create_workflow", "name": name},
        )
        definition = {"schema_version": _SCHEMA_VERSION, "steps": []}
        row = {
            "org_id": org_id,
            "name": name,
            "goal": query.strip()[:500] or name,
            "description": "Draft created by Gravitre Assistant",
            "definition": definition,
            "schema_version": _SCHEMA_VERSION,
            "status": "draft",
            "stage": "build",
            "version": "v1.0.0",
            "created_by": user_id,
        }
        result = client.table("workflow_defs").insert(row).execute()
        if not result.data:
            write_audit_event(
                client,
                org_id=org_id,
                actor_id=user_id or "system",
                action="tool.invoke.failed",
                resource_type="workflow",
                resource_id=org_id,
                metadata={"action": "assistant.create_workflow", "error": "insert_empty"},
            )
            return {"error": "workflow create failed"}
        workflow_id = str(result.data[0]["id"])
        from app.workflows.schema_sync import mirror_legacy_workflow_row_to_contract

        mirror_legacy_workflow_row_to_contract(client, dict(result.data[0]))
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user_id or "system",
            action="tool.invoke.completed",
            resource_type="workflow",
            resource_id=workflow_id,
            metadata={"action": "assistant.create_workflow", "name": name},
        )
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user_id or "system",
            action="workflow.created",
            resource_type="workflow",
            resource_id=workflow_id,
            metadata={"source": "assistant_tools", "name": name},
        )
        return {
            "id": workflow_id,
            "name": name,
            "status": "draft",
            "message": "Draft workflow created — open the workflow builder to add steps",
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("assistant create_workflow tool failed org_id=%s error=%s", org_id, str(exc))
        err_text = str(exc)
        is_dup = (
            "23505" in err_text
            or "idx_workflow_defs_org_name_version" in err_text
            or "duplicate key" in err_text.lower()
        )
        if client is not None:
            write_audit_event(
                client,
                org_id=org_id,
                actor_id=user_id or "system",
                action="tool.invoke.failed",
                resource_type="workflow",
                resource_id=org_id,
                metadata={
                    "action": "assistant.create_workflow",
                    "error": "duplicate_name" if is_dup else "exception",
                    "name": name,
                    "message": (
                        "A workflow with this name already exists"
                        if is_dup
                        else err_text[:300]
                    ),
                },
            )
        if is_dup:
            return {"error": f"workflow already exists: {name}"}
        return {"error": "workflow create failed"}


def tool_execute_workflow(
    org_id: str,
    query: str,
    settings: Settings,
    *,
    user_id: str | None = None,
    environment_name: str = "production",
    conversation_id: str | None = None,
    plan_id: str | None = None,
) -> dict[str, Any]:
    """Execute an existing workflow by name or id from assistant chat."""
    try:
        from fastapi import HTTPException

        from app.connectors.constants import normalize_environment_name
        from app.routers.workflows import _execute_workflow_with_context
        from app.workflows.repository import get_supabase_client, list_workflows

        client = get_supabase_client(settings)
        env = normalize_environment_name(environment_name)
        needle = query.strip().lower()
        workflows = list_workflows(client, org_id)
        match = None
        for row in workflows:
            wf_id = str(row.get("id") or "")
            name = str(row.get("name") or "").lower()
            if wf_id == needle or (name and name in needle) or (needle and needle in name):
                match = row
                break
        if not match:
            return {
                "error": "workflow_not_found",
                "message": "No matching workflow found. Open Workflows to pick one by exact name.",
            }
        workflow_id = str(match.get("id") or "")
        actor_id = user_id or "system"
        run_params: dict[str, Any] = {"source": "assistant_chat"}
        if conversation_id:
            run_params["conversation_id"] = conversation_id
        if plan_id:
            run_params["plan_id"] = plan_id
            run_params["parent_plan_id"] = plan_id
        try:
            result = _execute_workflow_with_context(
                client=client,
                settings=settings,
                org_id=org_id,
                environment_name=env,
                workflow_id=workflow_id,
                parameters=run_params,
                actor_id=actor_id,
                trigger_type="api",
                force_inline=True,
            )
        except HTTPException as exc:
            detail = exc.detail
            if isinstance(detail, dict):
                # Structured refusals (e.g. ``not_a_member``) carry their text in ``message``.
                detail = detail.get("message") or detail.get("detail") or str(detail)
            return {"error": "workflow_execute_failed", "message": str(detail or exc.status_code)}
        status = str(result.get("status") or "queued")
        errors = [str(e) for e in (result.get("errors") or []) if e]
        if status.lower() in {"failed", "cancelled"} or errors:
            return {
                "error": "workflow_execute_failed",
                "message": "; ".join(errors) or f"Workflow ended with status {status}.",
                "runId": str(result.get("run_id") or result.get("id") or ""),
                "status": status,
            }
        if status.lower() in {"pending_approval", "awaiting_approval"}:
            return {
                "workflowId": workflow_id,
                "workflowName": str(match.get("name") or "Workflow"),
                "runId": str(result.get("run_id") or result.get("id") or ""),
                "status": status,
                "pending_approval": True,
                "error": "workflow_pending_approval",
                "message": (
                    f"**{match.get('name') or 'This workflow'}** is waiting for approval. "
                    "It has not completed. Approve or cancel that run, then try again."
                ),
            }
        return {
            "workflowId": workflow_id,
            "workflowName": str(match.get("name") or "Workflow"),
            "runId": str(result.get("run_id") or result.get("id") or ""),
            "status": status,
            "message": (
                f"Workflow “{match.get('name') or 'Workflow'}” finished."
                if status.lower() in {"completed", "success"}
                else "Workflow run started — open Runs to track progress."
            ),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("assistant execute_workflow tool failed org_id=%s error=%s", org_id, str(exc))
        return {"error": "workflow execute failed", "message": str(exc)}


async def tool_dependency_impact(
    org_id: str,
    settings: Settings,
    *,
    question: str = "",
    entity_type: str | None = None,
    entity_id: str | None = None,
) -> dict[str, Any]:
    """v9: grounded dependency impact report (graph traversal, not simulation)."""
    from app.services.dependency_impact_service import SCOPE_NOTE, get_dependency_impact_service

    service = get_dependency_impact_service(settings)
    if entity_type and entity_id:
        return await service.estimate_removal_impact(org_id, entity_type, entity_id)
    if not question.strip():
        return {"error": "question or entity_type/entity_id is required", "scopeNote": SCOPE_NOTE}
    return await service.answer_dependency_question(org_id, question)


def tool_code_transform(
    *,
    code: str,
    inputs: dict[str, Any] | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    """Tier 3 governed CodeAct transform over JSON inputs."""
    from app.services.governed_codeact_service import GovernedCodeActError, get_governed_codeact_service

    try:
        return get_governed_codeact_service().execute_transform(
            code=code,
            inputs=inputs,
            description=description,
        )
    except GovernedCodeActError as exc:
        return {"success": False, "error": str(exc)}


async def run_assistant_tools(
    requested: list[str],
    org_id: str,
    query: str,
    settings: Settings,
    *,
    agent_id: str | None = None,
    user_id: str | None = None,
    environment_name: str = "production",
) -> list[dict[str, Any]]:
    """Execute requested tools server-side. Returns [{name, displayName, input, output}]."""
    results: list[dict[str, Any]] = []
    status_filter = _infer_run_status_filter(query)

    for name in requested:
        if name not in TOOL_DISPLAY_NAMES:
            continue
        tool_input: dict[str, Any] = {}
        if name == "knowledge_base":
            output = await tool_knowledge_base(org_id, query, settings, agent_id=agent_id, user_id=user_id, environment_name=environment_name)
            tool_input = {"query": query, "limit": 5}
            if agent_id:
                tool_input["agentId"] = agent_id
        elif name == "agent_status":
            output = tool_agent_status(org_id, settings, agent_id=agent_id)
            tool_input = {"agentId": agent_id} if agent_id else {}
        elif name == "connector_status":
            output = tool_connector_status(org_id, settings, environment_name=environment_name)
            tool_input = {}
        elif name == "workflow_runs":
            output = tool_workflow_runs(org_id, settings, status_filter=status_filter)
            tool_input = {"limit": 10}
            if status_filter:
                tool_input["status"] = status_filter
        elif name == "schedules_list":
            output = tool_schedules_list(
                org_id,
                settings,
                environment_name=environment_name,
                query=query,
            )
            tool_input = {"query": query[:200]}
        elif name == "analytics":
            output = tool_analytics(org_id, settings, user_id=user_id)
            tool_input = {"windowDays": 7}
        elif name == "search_web":
            from app.billing.service import get_supabase_client

            client = get_supabase_client(settings)
            output = await tool_search_web(query, settings, org_id=org_id, client=client)
            tool_input = {"query": query}
        elif name == "generate_document":
            output = await tool_generate_document(org_id, query, settings)
            tool_input = {"topic": query[:200]}
        elif name == "run_agent_task":
            output = await tool_run_agent_task(
                org_id,
                query,
                settings,
                agent_id=agent_id,
                user_id=user_id,
            )
            tool_input = {"task": query[:200]}
            if agent_id:
                tool_input["agentId"] = agent_id
        elif name == "create_workflow":
            output = tool_create_workflow(org_id, query, settings, user_id=user_id)
            tool_input = {"name": _draft_workflow_name(query)}
        elif name == "execute_workflow":
            output = tool_execute_workflow(
                org_id,
                query,
                settings,
                user_id=user_id,
                environment_name=environment_name,
            )
            tool_input = {"query": query[:200]}
        elif name == "create_agent":
            output = tool_create_agent(org_id, query, settings, user_id=user_id)
            tool_input = {"name": _draft_workflow_name(query)}
        else:
            continue

        results.append(
            {
                "name": name,
                "displayName": TOOL_DISPLAY_NAMES[name],
                "input": tool_input,
                "output": output,
            }
        )
    return results
