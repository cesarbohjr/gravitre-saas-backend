"""Central registry of agent-facing tools mapped to invoke_tool actions (STA-159 / AI-025).

Bridges LLM tool calls (OpenAI function format) to the unified connector layer in
``tool_service.invoke_tool``. ReAct and AgentIntelligence use this module.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.config import get_settings
from app.connectors.repository import list_connectors
from app.core.logging import get_logger
from app.services.tool_service import (
    invoke_tool,
    list_registered_actions,
    registered_actions_fingerprint,
)
from app.services.tool_types import ToolContext, ToolError, ToolNotFoundError
from app.services.native_runtime.specs import DEFINITIONS as NATIVE_TOOL_DEFINITIONS

logger = get_logger(__name__)


_UNCERTAIN_CODES = frozenset({"outcome_uncertain", "connector_timeout", "native_outcome_uncertain"})
_NATIVE_ACTIONS = frozenset("assistant." + op for op in NATIVE_TOOL_DEFINITIONS)


def _connector_read_cache_scope(
    ctx: ToolContext, params: dict[str, Any]
) -> dict[str, str] | None:
    """Limit cache hits to the authenticated caller and context-bound account."""
    actor = str(ctx.actor_id or "").strip()
    account = str(ctx.connector_id or "").strip()
    requested_account = str(params.get("connector_id") or "").strip()
    if not actor or not account or (requested_account and requested_account != account):
        return None
    return {
        "environment": str(ctx.environment_name),
        "actor": actor,
        "agent": str(ctx.agent_id or ""),
        "connector": account,
    }


async def _connector_read_epoch(org_id: str) -> str | None:
    from app.services.memory_source_liveness import connector_read_revocation_epoch
    from app.services.read_action_result_cache import invalidate_org_read_results

    epoch = await asyncio.to_thread(connector_read_revocation_epoch, org_id)
    if epoch is None:
        # Don't reuse a pre-outage cache entry after reconnecting to storage.
        invalidate_org_read_results(org_id)
    return epoch


def _withhold_changed_connector_read(tool: str, action: str) -> dict[str, Any]:
    return {
        "success": False, "tool": tool, "action": action,
        "error": "Connected source access could not be verified for this read.",
    }


def _uncertain_write_payload(*, tool: str, action: str, detail: str) -> dict[str, Any]:
    """Uniform result for a write whose provider-side effect is unknown."""
    integration = action.split(".", 1)[0] if "." in action else "the connected system"
    return {
        "success": False,
        "tool": tool,
        "action": action,
        "error": (
            f"{integration} did not confirm this change before the connection ended ({detail}). "
            "It may already have been applied, so I will check the source record before retrying."
        ),
        "error_code": "outcome_uncertain",
        "outcome_uncertain": True,
        "requires_reconciliation": True,
    }


async def _settle_write_payload(
    ctx: ToolContext,
    *,
    tool: str,
    action: str,
    params: dict[str, Any],
    payload: dict[str, Any],
    verify: bool,
) -> dict[str, Any]:
    """Outcome Ownership post-processing shared by every registry invoke path.

    * an ambiguous write failure is reported as outcome_uncertain, never as a
      plain retryable failure;
    * a successful write (when ``verify``) carries source-of-record evidence so
      agents, ReAct plans and voice can tell executed from verified.
    """
    from app.services.outcome_verification import is_write_action, verify_write_now

    if not is_write_action(action):
        return payload
    if not payload.get("success"):
        if str(payload.get("error_code") or "") in _UNCERTAIN_CODES:
            return _uncertain_write_payload(
                tool=tool, action=action, detail=str(payload.get("error") or "timeout")[:160]
            )
        return payload
    if action in _NATIVE_ACTIONS:
        # Queue acceptance and approval recording are not verified execution.
        return {**payload, "outcome_verified": False, "verification": {"verified": False, "status": "pending", "reason": "Read the durable native job or delivery status for completion."}}
    if not verify:
        return payload
    data = payload.get("result") if isinstance(payload.get("result"), dict) else {}
    from app.services.connector_execution_authority import bind_verification_account
    from app.services.outcome_verification import VerificationEvidence

    verify_ctx = bind_verification_account(ctx, action, payload.get("connector_id"))
    if verify_ctx is None:
        evidence = VerificationEvidence(False, "none", action=action, detail="write_connector_unconfirmed")
        return {**payload, "verification": evidence.as_dict(), "outcome_verified": False}
    evidence = await asyncio.to_thread(
        verify_write_now,
        invoke_action=action,
        result_data=data,
        request_params=params,
        ctx=verify_ctx,
        client=getattr(ctx, "client", None),
        org_id=getattr(ctx, "org_id", None),
        settings=getattr(ctx, "settings", None),
        environment_name=ctx.environment_name,
        # Interactive turns get one source read, not the F6 settle backoff; an
        # eventually-consistent write reads as unconfirmed rather than stalling.
        settle=False,
    )
    return {**payload, "verification": evidence.as_dict(), "outcome_verified": evidence.verified}

ParamMapper = Callable[[dict[str, Any]], dict[str, Any]]

from app.connectors.constants import is_connector_usable


def _hubspot_search_from_query(args: dict[str, Any]) -> dict[str, Any]:
    """Map a simple text query to HubSpot filter_groups, or list recent contacts."""
    limit = int(args.get("limit") or 10)
    if args.get("list_all") or args.get("listAll"):
        return {"list_all": True, "limit": limit}
    query = str(args.get("query") or "").strip()
    if not query:
        return {"list_all": True, "limit": limit}
    return {
        "filter_groups": [
            {
                "filters": [
                    {
                        "propertyName": "email",
                        "operator": "CONTAINS_TOKEN",
                        "value": query,
                    }
                ]
            },
            {
                "filters": [
                    {
                        "propertyName": "firstname",
                        "operator": "CONTAINS_TOKEN",
                        "value": query,
                    }
                ]
            },
            {
                "filters": [
                    {
                        "propertyName": "lastname",
                        "operator": "CONTAINS_TOKEN",
                        "value": query,
                    }
                ]
            },
        ],
        "limit": limit,
    }


def _hubspot_contact_create(args: dict[str, Any]) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    if args.get("properties") and isinstance(args["properties"], dict):
        properties.update(args["properties"])
    for src, dest in (
        ("email", "email"),
        ("firstname", "firstname"),
        ("lastname", "lastname"),
        ("company", "company"),
        ("phone", "phone"),
    ):
        if args.get(src):
            properties[dest] = args[src]
    if not properties:
        raise ValueError("At least one contact property is required")
    return {"properties": properties}


def _hubspot_deal_update(args: dict[str, Any]) -> dict[str, Any]:
    deal_id = args.get("deal_id")
    if not deal_id:
        raise ValueError("deal_id is required")
    properties: dict[str, Any] = {}
    if args.get("properties") and isinstance(args["properties"], dict):
        properties.update(args["properties"])
    if args.get("stage"):
        properties["dealstage"] = args["stage"]
    if args.get("amount") is not None:
        properties["amount"] = str(args["amount"])
    if args.get("close_date"):
        properties["closedate"] = args["close_date"]
    if not properties:
        raise ValueError("At least one deal property is required")
    return {"deal_id": deal_id, "properties": properties}


def _hubspot_note_activity(args: dict[str, Any]) -> dict[str, Any]:
    body = args.get("body") or args.get("note") or args.get("message")
    if not body:
        raise ValueError("body is required")
    mapped: dict[str, Any] = {"body": body}
    if args.get("contact_id"):
        mapped["contact_id"] = args["contact_id"]
    if args.get("deal_id"):
        mapped["deal_id"] = args["deal_id"]
    return mapped


def _salesforce_soql_query(args: dict[str, Any]) -> dict[str, Any]:
    soql = args.get("soql")
    if not soql:
        raise ValueError("soql is required")
    return {"soql": soql}


def _salesforce_update_record(args: dict[str, Any]) -> dict[str, Any]:
    object_type = str(args.get("object_type") or "Lead").lower()
    record_id = args.get("record_id")
    fields = args.get("fields")
    if not record_id:
        raise ValueError("record_id is required")
    if not isinstance(fields, dict) or not fields:
        raise ValueError("fields object is required")
    if object_type in {"lead", "leads"}:
        return {"lead_id": record_id, "fields": fields, "_object_type": object_type}
    if object_type in {"opportunity", "opportunities", "opp"}:
        return {"opportunity_id": record_id, "fields": fields, "_object_type": object_type}
    if object_type in {"account", "accounts"}:
        return {"account_id": record_id, "fields": fields, "_object_type": object_type}
    raise ValueError(f"Unsupported object_type for update: {object_type}")


def _slack_message(args: dict[str, Any]) -> dict[str, Any]:
    channel = args.get("channel")
    # Deterministic: prefer explicit `message`; only fall back to `text` when
    # message is missing/blank. If both differ, `message` always wins.
    message_raw = args.get("message")
    text_raw = args.get("text")
    if isinstance(message_raw, str) and message_raw.strip():
        message = message_raw
    elif isinstance(text_raw, str) and text_raw.strip():
        message = text_raw
    else:
        message = message_raw or text_raw
    if not channel or not message:
        raise ValueError("channel and message are required")
    mapped: dict[str, Any] = {"channel": channel, "message": message}
    if args.get("blocks"):
        mapped["blocks"] = args["blocks"]
    return mapped


def _parse_github_repo(args: dict[str, Any]) -> tuple[str, str]:
    """Parse owner/repo from repo string or explicit owner + repo fields."""
    owner = args.get("owner")
    repo = args.get("repo")
    if owner and repo and "/" not in str(repo):
        return str(owner), str(repo)
    combined = str(repo or "")
    if "/" in combined:
        parts = combined.split("/", 1)
        return parts[0], parts[1]
    if owner:
        return str(owner), str(repo or "")
    raise ValueError("repo must be owner/repo or provide owner and repo")


def _dict_from_github_repo(args: dict[str, Any]) -> dict[str, str]:
    owner, repo = _parse_github_repo(args)
    return {"owner": owner, "repo": repo}


def _github_issue_create(args: dict[str, Any]) -> dict[str, Any]:
    title = args.get("title")
    if not title:
        raise ValueError("title is required")
    owner, repo = _parse_github_repo(args)
    mapped: dict[str, Any] = {"owner": owner, "repo": repo, "title": title}
    if args.get("body"):
        mapped["body"] = args["body"]
    if args.get("labels"):
        mapped["labels"] = args["labels"]
    if args.get("assignees"):
        mapped["assignees"] = args["assignees"]
    return mapped


def _jira_ticket_create(args: dict[str, Any]) -> dict[str, Any]:
    project = args.get("project") or args.get("project_key")
    summary = args.get("summary")
    if not project or not summary:
        raise ValueError("project and summary are required")
    mapped: dict[str, Any] = {
        "project_key": project,
        "summary": summary,
    }
    if args.get("description"):
        mapped["description"] = args["description"]
    if args.get("issue_type"):
        mapped["issue_type"] = args["issue_type"]
    if args.get("priority"):
        mapped["priority"] = args["priority"]
    if args.get("assignee"):
        mapped["assignee"] = args["assignee"]
    return mapped


def _zendesk_ticket_update(args: dict[str, Any]) -> dict[str, Any]:
    ticket_id = args.get("ticket_id")
    if not ticket_id:
        raise ValueError("ticket_id is required")
    mapped: dict[str, Any] = {"ticket_id": ticket_id}
    if args.get("status"):
        mapped["status"] = args["status"]
    if args.get("priority"):
        mapped["priority"] = args["priority"]
    if args.get("comment"):
        mapped["comment"] = args["comment"]
    if args.get("assignee_id"):
        mapped["assignee_id"] = args["assignee_id"]
    return mapped


@dataclass(frozen=True)
class AgentToolSpec:
    """LLM-visible tool mapped to a canonical invoke_tool action."""

    name: str
    description: str
    parameters: dict[str, Any]
    invoke_action: str
    integration: str
    map_params: ParamMapper | None = None
    always_available: bool = False

    def to_openai_tool(self) -> dict[str, Any]:
        # Top-level invoke_action / integration are for retrieval + governance.
        # Callers that talk to OpenAI must pass only type/function (see
        # unified_turn_reasoning_service tool sanitize).
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
            "invoke_action": self.invoke_action,
            "integration": self.integration,
            "always_available": self.always_available,
        }


def _build_agent_tool_specs() -> dict[str, AgentToolSpec]:
    """Register agent tools that map to implemented invoke_tool actions."""
    specs: list[AgentToolSpec] = [
        AgentToolSpec(
            name="hubspot_search_contacts",
            description=(
                "Search HubSpot CRM contacts by name, email, company, or keyword. "
                "Use when the agent needs to find or look up customer or prospect records."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search term"},
                    "limit": {"type": "integer", "default": 10},
                },
                "required": ["query"],
            },
            invoke_action="hubspot.contacts.search",
            integration="hubspot",
            map_params=_hubspot_search_from_query,
        ),
        AgentToolSpec(
            name="hubspot_update_deal",
            description="Update a HubSpot deal's stage, amount, close date, or other properties.",
            parameters={
                "type": "object",
                "properties": {
                    "deal_id": {"type": "string"},
                    "stage": {"type": "string"},
                    "amount": {"type": "number"},
                    "close_date": {"type": "string"},
                    "properties": {"type": "object"},
                },
                "required": ["deal_id"],
            },
            invoke_action="hubspot.deals.update",
            integration="hubspot",
            map_params=_hubspot_deal_update,
        ),
        AgentToolSpec(
            name="hubspot_create_contact",
            description="Create a new contact in HubSpot CRM.",
            parameters={
                "type": "object",
                "properties": {
                    "email": {"type": "string"},
                    "firstname": {"type": "string"},
                    "lastname": {"type": "string"},
                    "company": {"type": "string"},
                    "phone": {"type": "string"},
                    "properties": {"type": "object"},
                },
                "required": ["email"],
            },
            invoke_action="hubspot.contacts.create",
            integration="hubspot",
            map_params=_hubspot_contact_create,
        ),
        AgentToolSpec(
            name="hubspot_log_activity",
            description="Log a call, email, meeting, or note on a HubSpot contact or deal.",
            parameters={
                "type": "object",
                "properties": {
                    "body": {"type": "string"},
                    "contact_id": {"type": "string"},
                    "deal_id": {"type": "string"},
                    "type": {
                        "type": "string",
                        "enum": ["call", "email", "meeting", "note"],
                    },
                },
                "required": ["body"],
            },
            invoke_action="hubspot.notes.create",
            integration="hubspot",
            map_params=_hubspot_note_activity,
        ),
        AgentToolSpec(
            name="salesforce_query",
            description=(
                "Query Salesforce using SOQL. Use for leads, opportunities, accounts, "
                "contacts, cases, or custom objects."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "soql": {"type": "string", "description": "SOQL query string"},
                },
                "required": ["soql"],
            },
            invoke_action="salesforce.query",
            integration="salesforce",
            map_params=_salesforce_soql_query,
        ),
        AgentToolSpec(
            name="salesforce_update_record",
            description="Update a Salesforce record by ID (Lead, Opportunity, or Account).",
            parameters={
                "type": "object",
                "properties": {
                    "object_type": {"type": "string"},
                    "record_id": {"type": "string"},
                    "fields": {"type": "object"},
                },
                "required": ["object_type", "record_id", "fields"],
            },
            invoke_action="salesforce.leads.update",
            integration="salesforce",
            map_params=_salesforce_update_record,
        ),
        AgentToolSpec(
            name="slack_send_message",
            description=(
                "Send a message to a Slack channel or user. Use for notifications, "
                "alerts, status updates, or handoffs that require human awareness."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "channel": {"type": "string"},
                    "message": {"type": "string"},
                    "blocks": {"type": "array"},
                },
                "required": ["channel", "message"],
            },
            invoke_action="slack.post_message",
            integration="slack",
            map_params=_slack_message,
        ),
        AgentToolSpec(
            name="github_create_issue",
            description="Create a GitHub issue in a repository.",
            parameters={
                "type": "object",
                "properties": {
                    "repo": {"type": "string", "description": "owner/repo"},
                    "title": {"type": "string"},
                    "body": {"type": "string"},
                    "labels": {"type": "array", "items": {"type": "string"}},
                    "assignees": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["repo", "title"],
            },
            invoke_action="github.issues.create",
            integration="github",
            map_params=_github_issue_create,
        ),
        AgentToolSpec(
            name="github_search_issues",
            description="Search GitHub issues in a repository (not pull requests).",
            parameters={
                "type": "object",
                "properties": {
                    "repo": {"type": "string", "description": "owner/repo"},
                    "state": {"type": "string", "enum": ["open", "closed", "all"]},
                    "limit": {"type": "integer"},
                },
                "required": ["repo"],
            },
            invoke_action="github.issues.list",
            integration="github",
            map_params=lambda args: {
                **_dict_from_github_repo(args),
                **{k: v for k, v in args.items() if k in ("state", "limit")},
            },
        ),
        AgentToolSpec(
            name="jira_create_ticket",
            description="Create a Jira issue or ticket.",
            parameters={
                "type": "object",
                "properties": {
                    "project": {"type": "string"},
                    "summary": {"type": "string"},
                    "description": {"type": "string"},
                    "issue_type": {"type": "string"},
                    "priority": {"type": "string"},
                    "assignee": {"type": "string"},
                },
                "required": ["project", "summary"],
            },
            invoke_action="jira.issues.create",
            integration="jira",
            map_params=_jira_ticket_create,
        ),
        AgentToolSpec(
            name="jira_search_issues",
            description="Search Jira issues using JQL or project/status filters.",
            parameters={
                "type": "object",
                "properties": {
                    "jql": {"type": "string"},
                    "project_key": {"type": "string"},
                    "status": {"type": "string"},
                    "assignee": {"type": "string"},
                    "limit": {"type": "integer"},
                },
            },
            invoke_action="jira.issues.search",
            integration="jira",
        ),
        AgentToolSpec(
            name="pagerduty_list_incidents",
            description="List recent PagerDuty incidents for triage and on-call response.",
            parameters={
                "type": "object",
                "properties": {
                    "statuses": {"type": "array", "items": {"type": "string"}},
                    "limit": {"type": "integer"},
                },
            },
            invoke_action="pagerduty.incidents.list",
            integration="pagerduty",
        ),
        AgentToolSpec(
            name="quickbooks_list_invoices",
            description="List invoices from QuickBooks (read-only).",
            parameters={
                "type": "object",
                "properties": {"limit": {"type": "integer"}},
            },
            invoke_action="quickbooks.invoices.list",
            integration="quickbooks",
        ),
        AgentToolSpec(
            name="stripe_list_invoices",
            description="List Stripe invoices for a customer or account (read-only).",
            parameters={
                "type": "object",
                "properties": {
                    "limit": {"type": "integer"},
                    "customer_id": {"type": "string"},
                },
            },
            invoke_action="stripe.invoices.list",
            integration="stripe",
        ),
        AgentToolSpec(
            name="zendesk_get_ticket",
            description="Get a Zendesk support ticket by ID.",
            parameters={
                "type": "object",
                "properties": {"ticket_id": {"type": "string"}},
                "required": ["ticket_id"],
            },
            invoke_action="zendesk.tickets.get",
            integration="zendesk",
        ),
        AgentToolSpec(
            name="zendesk_update_ticket",
            description="Update a Zendesk ticket status, priority, assignee, or add a comment.",
            parameters={
                "type": "object",
                "properties": {
                    "ticket_id": {"type": "string"},
                    "status": {"type": "string"},
                    "priority": {"type": "string"},
                    "comment": {"type": "string"},
                    "assignee_id": {"type": "string"},
                },
                "required": ["ticket_id"],
            },
            invoke_action="zendesk.tickets.update",
            integration="zendesk",
            map_params=_zendesk_ticket_update,
        ),
        AgentToolSpec(
            name="fred_get_series",
            description=(
                "Fetch a FRED macro time-series observation (Gravitre-managed). "
                "Use for US GDP, unemployment, inflation, and other FRED series_id values."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "series_id": {
                        "type": "string",
                        "description": "FRED series ID, e.g. GDP, UNRATE, CPIAUCSL",
                    },
                },
                "required": ["series_id"],
            },
            invoke_action="fred.series.get",
            integration="fred",
        ),
        AgentToolSpec(
            name="nvd_get_cve",
            description=(
                "Look up a CVE in the NIST NVD catalog (Gravitre-managed). "
                "Use when the agent needs vulnerability details for a CVE id."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "cve_id": {
                        "type": "string",
                        "description": "CVE identifier, e.g. CVE-2024-21762",
                    },
                },
                "required": ["cve_id"],
            },
            invoke_action="nvd.cve.get",
            integration="nvd",
        ),
        AgentToolSpec(
            name="cisa_kev_get_feed",
            description=(
                "Fetch a sample of the CISA Known Exploited Vulnerabilities catalog "
                "(Gravitre-managed public feed)."
            ),
            parameters={
                "type": "object",
                "properties": {},
                "required": [],
            },
            invoke_action="cisa_kev.feed.get",
            integration="cisa_kev",
        ),
        AgentToolSpec(
            name="sec_edgar_search_filings",
            description=(
                "Search SEC EDGAR for recent company filings (10-K/10-Q/8-K). "
                "Gravitre-managed; requires SEC_USER_AGENT on the platform."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Company name or ticker, e.g. Microsoft",
                    },
                },
                "required": ["query"],
            },
            invoke_action="sec_edgar.filings.search",
            integration="sec_edgar",
        ),
        AgentToolSpec(
            name="web_search",
            description=(
                "Search the web for current information not in the knowledge base. "
                "Use when internal data is insufficient or the question needs real-time external facts."
            ),
            parameters={
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
            invoke_action="web.search",
            integration="web",
            always_available=True,
        ),
        AgentToolSpec(
            name="browser_agent_read",
            description=(
                "Read and extract text from a public web page when no native connector API exists. "
                "Use for API gaps — provide the authenticated session URL the user shares."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "HTTPS URL to read."},
                    "selector": {
                        "type": "string",
                        "description": "Optional CSS selector hint (read-only mode returns full page text).",
                    },
                },
                "required": ["url"],
            },
            invoke_action="browser_agent.read",
            integration="browser",
            always_available=True,
        ),
        AgentToolSpec(
            name="browser_agent_interact",
            description=(
                "Perform approved UI automation (click/fill) when connector APIs cannot complete the task. "
                "Requires human approval — returns pending_approval without approval_id."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "approval_id": {"type": "string", "description": "Approved action id from Approvals queue."},
                    "actions": {
                        "type": "array",
                        "description": "Steps: {type: click|fill|wait, selector, value?, ms?}",
                        "items": {"type": "object"},
                    },
                },
                "required": ["url", "actions"],
            },
            invoke_action="browser_agent.interact",
            integration="browser",
            always_available=True,
        ),
        AgentToolSpec(
            name="assistant_agent_status",
            description="List agents and their current status for this organization.",
            parameters={"type": "object", "properties": {"agentId": {"type": "string"}}},
            invoke_action="assistant.agent_status",
            integration="platform",
            always_available=False,
        ),
        AgentToolSpec(
            name="assistant_connector_status",
            description="List connectors and health for this organization.",
            parameters={"type": "object", "properties": {}},
            invoke_action="assistant.connector_status",
            integration="platform",
            always_available=False,
        ),
        AgentToolSpec(
            name="assistant_workflow_runs",
            description="List recent workflow runs, optionally filtered by status.",
            parameters={
                "type": "object",
                "properties": {"limit": {"type": "integer"}, "status": {"type": "string"}},
            },
            invoke_action="assistant.workflow_runs",
            integration="platform",
            always_available=False,
        ),
        AgentToolSpec(
            name="assistant_schedules_list",
            description=(
                "List workflow schedules and projected calendar occurrences for a time window "
                "(default: this month). Use for 'what is scheduled this month/week' questions. "
                "Do not invent schedule entries."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "workflowId": {"type": "string"},
                },
            },
            invoke_action="assistant.schedules_list",
            integration="platform",
            always_available=False,
        ),
        AgentToolSpec(
            name="assistant_analytics",
            description="Load organization analytics snapshot and recent workflow throughput.",
            parameters={"type": "object", "properties": {}},
            invoke_action="assistant.analytics",
            integration="platform",
            always_available=False,
        ),
        AgentToolSpec(
            name="assistant_objective_progress",
            description=(
                "Read verified progress on one of this workspace's Objectives (Goals). Without objectiveId, "
                "lists the Objectives you may read. Read-only and valid for this turn only. Keep its states "
                "apart: attributedToObjective is verified and credited; actionsAwaitingVerification is not a "
                "result yet; verifiedWithoutReceipt is not credited; current is measured independently. "
                "Never report unknown as zero."
            ),
            parameters={
                "type": "object",
                "properties": {"objectiveId": {"type": "string"}},
                "additionalProperties": False,
            },
            invoke_action="assistant.objective_progress",
            integration="platform",
            always_available=False,
        ),
        AgentToolSpec(
            name="assistant_classify_domain",
            description="Classify a case using the organization's deployed, independently evaluated department model. The department and declared target must match the saved artifact; no base-model substitution is reported as trained inference.",
            parameters={"type":"object", "properties":{"department":{"type":"string"},"target":{"type":"string"},"prompt":{"type":"string","maxLength":8000}},
                        "required":["department","target","prompt"],"additionalProperties":False},
            invoke_action="assistant.classify_domain", integration="platform", always_available=False,
        ),
        AgentToolSpec(
            name="assistant_analyze_media",
            description="Analyze an existing organization media object using images, an audio transcript or sampled video frames. Technical administrators only; requires current media-processing permission. Does not fetch URLs or accept uploads.",
            parameters={"type": "object", "properties": {"prompt": {"type": "string"}, "storagePath": {"type": "string"}, "mimeType": {"type": "string", "enum": ["image/png", "image/jpeg", "image/webp", "audio/wav", "audio/mpeg", "audio/mp4", "video/mp4"]}}, "required": ["prompt", "storagePath", "mimeType"], "additionalProperties": False},
            invoke_action="assistant.analyze_media", integration="platform", always_available=False,
        ),
        AgentToolSpec(
            name="platform_generate_image",
            description="Generate one private draft image on an explicit image request. Requires current organization provider-processing consent and a reviewed generation budget. Never publishes or sends the image.",
            parameters={"type": "object", "properties": {"prompt": {"type": "string", "maxLength": 8000}}, "required": ["prompt"], "additionalProperties": False},
            invoke_action="assistant.generate_image",
            integration="platform", always_available=False,
        ),
        AgentToolSpec(
            name="assistant_generate_document",
            description="Generate a markdown document on a topic.",
            parameters={"type": "object", "properties": {"topic": {"type": "string"}}, "required": ["topic"]},
            invoke_action="assistant.generate_document",
            integration="platform",
            always_available=False,
        ),
        AgentToolSpec(
            name="assistant_run_agent_task",
            description="Run a task using a configured agent.",
            parameters={
                "type": "object",
                "properties": {"task": {"type": "string"}, "agentId": {"type": "string"}},
                "required": ["task"],
            },
            invoke_action="assistant.run_agent_task",
            integration="platform",
            always_available=False,
        ),
        AgentToolSpec(
            name="assistant_create_workflow",
            description="Create a draft workflow from a natural-language goal.",
            parameters={"type": "object", "properties": {"name": {"type": "string"}, "goal": {"type": "string"}}},
            invoke_action="assistant.create_workflow",
            integration="platform",
            always_available=False,
        ),
        AgentToolSpec(
            name="assistant_execute_workflow",
            description="Execute an existing workflow by name or id.",
            parameters={
                "type": "object",
                "properties": {"query": {"type": "string"}, "workflowId": {"type": "string"}},
                "required": ["query"],
            },
            invoke_action="assistant.execute_workflow",
            integration="platform",
            always_available=False,
        ),
        AgentToolSpec(
            name="assistant_start_goal",
            description=(
                "Start one saved Goal (Objective) in this workspace. Asks the person to confirm first. "
                "Starting does not approve anything: changes to connected apps still wait for approval."
            ),
            parameters={
                "type": "object",
                "properties": {"query": {"type": "string"}, "objectiveId": {"type": "string"}},
                "required": ["query"],
            },
            invoke_action="assistant.start_goal",
            integration="platform",
            always_available=False,
        ),
        AgentToolSpec(
            name="assistant_dependency_impact",
            description=(
                "Report what depends on a connector, agent, or workflow and what would break if removed. "
                "Use for questions like 'what happens if we disconnect HubSpot?'"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "entity_type": {"type": "string", "enum": ["connector", "agent", "workflow"]},
                    "entity_id": {"type": "string"},
                },
            },
            invoke_action="assistant.dependency_impact",
            integration="platform",
            always_available=False,
        ),
        AgentToolSpec(
            name="assistant_code_transform",
            description=(
                "Run a short governed Python transform over JSON inputs. "
                "Code must assign a `result` variable; imports and file I/O are blocked."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "code": {"type": "string"},
                    "inputs": {"type": "object"},
                    "description": {"type": "string"},
                },
                "required": ["code"],
            },
            invoke_action="assistant.code_transform",
            integration="platform",
            always_available=False,
        ),
    ]
    specs.extend(AgentToolSpec(name="platform_"+operation,description=definition[0],parameters=definition[1],invoke_action="assistant."+operation,integration="platform",always_available=False) for operation,definition in NATIVE_TOOL_DEFINITIONS.items())
    return {spec.name: spec for spec in specs}


_SALESFORCE_UPDATE_ACTIONS: dict[str, str] = {
    "lead": "salesforce.leads.update",
    "leads": "salesforce.leads.update",
    "opportunity": "salesforce.opportunities.update",
    "opportunities": "salesforce.opportunities.update",
    "opp": "salesforce.opportunities.update",
    "account": "salesforce.accounts.update",
    "accounts": "salesforce.accounts.update",
}


class ToolRegistry:
    """
    Central registry of LLM tool definitions backed by invoke_tool.

    Agents receive tools that are both permitted for the agent and connected
    for the organization.
    """

    def __init__(self) -> None:
        from app.services.chat_tool_bridge import build_dynamic_chat_tool_specs

        dynamic = build_dynamic_chat_tool_specs()
        static = _build_agent_tool_specs()
        self._static_specs = static
        self._specs = {**dynamic, **static}
        self._registered = set(list_registered_actions())
        self._mcp_meta: dict[str, dict[str, Any]] = {}

    def preferred_static_tool_name(self, invoke_action: str, integration: str) -> str | None:
        """Return curated static tool name for an invoke_tool action when one exists."""
        for name, spec in self._static_specs.items():
            if spec.invoke_action == invoke_action and spec.integration == integration:
                return name
        return None

    def list_tool_names(self) -> list[str]:
        """All agent tool names defined in this registry."""
        return sorted(self._specs.keys())

    def get_spec(self, tool_name: str) -> AgentToolSpec | None:
        return self._specs.get(tool_name)

    def resolve_invoke_action(self, spec: AgentToolSpec, mapped_params: dict[str, Any]) -> str:
        """Resolve invoke_tool action; salesforce_update_record varies by object type."""
        if spec.name == "salesforce_update_record":
            object_type = str(mapped_params.get("_object_type") or "lead").lower()
            action = _SALESFORCE_UPDATE_ACTIONS.get(object_type)
            if not action:
                raise ValueError(f"Unsupported Salesforce object_type: {object_type}")
            return action
        return spec.invoke_action

    @staticmethod
    def list_connected_integrations(
        client: Any,
        org_id: str,
        environment_name: str | None = None,
        *,
        force_live: bool = True,
        action_key: str | None = None,
    ) -> list[str]:
        """Connector types with an active, executable connection for the org; in this turn's environment unless one is named."""
        from app.services.approval_expectation import current_environment
        from app.services.connector_snapshot_cache import list_connected_integrations_cached

        return list_connected_integrations_cached(
            client,
            org_id,
            environment_name=environment_name or current_environment(),
            force_live=force_live,
            action_key=action_key,
        )

    async def enrich_connected_integrations(
        self,
        client: Any,
        org_id: str,
        connected_integrations: list[str],
    ) -> list[str]:
        """Append synthetic integrations for MCP and browser gap recovery."""
        enriched = list(connected_integrations)
        seen = {str(c).strip().lower() for c in enriched}
        from app.services.mcp_client_service import get_mcp_client_service

        mcp_tools = await get_mcp_client_service().get_enabled_tools_for_org(org_id)
        if mcp_tools and "mcp" not in seen:
            enriched.append("mcp")
            seen.add("mcp")
        settings = get_settings()
        if getattr(settings, "browser_agent_enabled", True) and "browser" not in seen:
            enriched.append("browser")
        return enriched

    # Internal marker: an explicit delegated allowlist never expands to
    # integration prefixes, always-available tools, or newly installed MCPs.
    EXACT_SCOPE = "__exact_agent_tool_scope__"

    def _permitted(self, spec: AgentToolSpec, permitted_tools: list[str]) -> bool:
        if self.EXACT_SCOPE in permitted_tools:
            return spec.name in permitted_tools
        if spec.always_available:
            return True
        if not permitted_tools:
            return True
        normalized = {str(t).strip().lower() for t in permitted_tools}
        if "all" in normalized or "*" in normalized:
            return True
        if spec.name in normalized:
            return True
        if spec.integration in normalized:
            return True
        prefix = spec.name.split("_", 1)[0]
        if prefix in normalized:
            return True
        return False

    def _connected(self, spec: AgentToolSpec, connected_integrations: list[str]) -> bool:
        if spec.always_available:
            return True
        if spec.invoke_action in _NATIVE_ACTIONS:
            return bool(getattr(get_settings(), "native_worker_url", ""))
        # Phase 3: gravitre-managed sources use platform keys — available without tenant OAuth
        if spec.integration in {"fred", "nvd"}:
            return True
        if spec.integration == "platform" and spec.name in {"platform_generate_image", "assistant_analyze_media", "assistant_classify_domain"}:
            # These are Gravitre provider operations, not OAuth connectors.
            # Permission/budget/identity checks still execute before any egress.
            return True
        connected = {str(c).strip().lower() for c in connected_integrations}
        return spec.integration in connected

    def _action_implemented(self, spec: AgentToolSpec, invoke_action: str) -> bool:
        if spec.always_available:
            return True
        if spec.name.startswith("assistant_"):
            return True
        return invoke_action in self._registered

    def get_tools_for_agent(
        self,
        permitted_tools: list[str],
        connected_integrations: list[str],
    ) -> list[dict[str, Any]]:
        """
        Return OpenAI-format tool definitions for tools that are permitted,
        connected, and backed by invoke_tool (except always_available stubs).
        """
        tools: list[dict[str, Any]] = []
        for spec in self._specs.values():
            if spec.invoke_action and spec.invoke_action.startswith("assistant.") and spec.invoke_action.removeprefix("assistant.") in NATIVE_TOOL_DEFINITIONS:
                if not getattr(get_settings(), "native_worker_url", ""):
                    continue
            if not self._permitted(spec, permitted_tools):
                continue
            if not self._connected(spec, connected_integrations):
                continue
            invoke_action = spec.invoke_action
            if spec.name == "salesforce_update_record":
                # Visibility must not pin solely to leads.update — execute-time
                # remaps by object type (contacts/accounts/opportunities/leads).
                # Wrong single-action gate was the F6-style "wrong endpoint" class.
                sf_candidates = (
                    "salesforce.leads.update",
                    "salesforce.contacts.update",
                    "salesforce.accounts.update",
                    "salesforce.opportunities.update",
                    str(spec.invoke_action or ""),
                )
                if not any(
                    self._action_implemented(spec, candidate)
                    for candidate in sf_candidates
                    if candidate
                ):
                    continue
            elif not self._action_implemented(spec, invoke_action):
                continue
            tools.append(spec.to_openai_tool())
        return tools

    async def get_available_tools(
        self,
        org_id: str,
        permitted_tools: list[str],
        connected_integrations: list[str],
    ) -> list[dict[str, Any]]:
        """Native connector tools plus org MCP tools (native names win on collision)."""
        native_tools = self.get_tools_for_agent(permitted_tools, connected_integrations)
        if self.EXACT_SCOPE in permitted_tools:
            return native_tools
        from app.services.mcp_client_service import get_mcp_client_service

        mcp_tools = await get_mcp_client_service().get_enabled_tools_for_org(org_id)
        self._mcp_meta = {}
        native_names = {str(tool.get("function", {}).get("name") or tool.get("name") or "") for tool in native_tools}
        filtered_mcp: list[dict[str, Any]] = []
        for tool in mcp_tools:
            name = str(tool.get("name") or "")
            if not name or name in native_names:
                continue
            self._mcp_meta[name] = {
                "capability_tier": tool.get("capability_tier"),
                "requires_approval": tool.get("requires_approval"),
                "read_only_hint": tool.get("read_only_hint"),
                "destructive_hint": tool.get("destructive_hint"),
                "label": tool.get("description") or name,
                "description": tool.get("description"),
                "mcp_tool_id": tool.get("mcp_tool_id"),
            }
            filtered_mcp.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": str(tool.get("description") or "MCP tool"),
                        "parameters": tool.get("input_schema")
                        if isinstance(tool.get("input_schema"), dict) and tool.get("input_schema")
                        else {"type": "object", "properties": tool.get("parameters") or {}},
                    },
                    "mcp_tool_id": tool.get("mcp_tool_id"),
                    "capability_tier": tool.get("capability_tier"),
                }
            )
        return native_tools + filtered_mcp

    def get_mcp_tool_meta(self, tool_name: str) -> dict[str, Any] | None:
        """Cached MCP annotation metadata populated by get_available_tools."""
        meta = self._mcp_meta.get(str(tool_name or "").strip())
        return dict(meta) if isinstance(meta, dict) else None

    def get_handler(self, tool_name: str) -> Callable[..., Any] | None:
        """Return async handler for a tool name, or None if unknown."""
        if tool_name in self._specs or tool_name.startswith("mcp_"):
            return self.execute_tool
        return None

    async def _execute_mcp_tool(
        self,
        ctx: ToolContext,
        tool_name: str,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        from app.services.mcp_client_service import get_mcp_client_service

        service = get_mcp_client_service(ctx.settings)
        tools = await service.get_enabled_tools_for_org(ctx.org_id)
        tool_id = None
        for row in tools:
            if str(row.get("name") or "") == tool_name:
                tool_id = str(row.get("mcp_tool_id") or "")
                break
        if not tool_id:
            return {"success": False, "tool": tool_name, "error": "MCP tool not registered for org"}
        # Same agent permission gate and tool.invoke.* audit trail as invoke_tool.
        from app.services import tool_service
        from app.services.tool_types import ToolPermissionDeniedError

        action = f"mcp.{tool_name}"
        try:
            await asyncio.to_thread(tool_service.assert_agent_tool_permission, ctx, action, None, "mcp")
        except ToolPermissionDeniedError as exc:
            await asyncio.to_thread(
                tool_service._write_tool_audit,
                ctx,
                action,
                None,
                "tool.invoke.failed",
                {"error_code": exc.code, "error": str(exc)[:200], "mcp_tool_id": tool_id},
            )
            return {"success": False, "tool": tool_name, "error_code": exc.code, "error": str(exc)}
        await asyncio.to_thread(
            tool_service._write_tool_audit,
            ctx,
            action,
            None,
            "tool.invoke.requested",
            {"mcp_tool_id": tool_id},
        )
        approval_id = str(args.pop("approval_id", "") or args.pop("approvalId", "") or "") or None
        payload = await service.execute_tool(
            tool_id,
            ctx.org_id,
            args,
            agent_id=ctx.agent_id,
            workflow_run_id=ctx.run_id,
            approval_id=approval_id,
            actor_id=ctx.actor_id,
        )
        status = str(payload.get("status") or "")
        audit_extra: dict[str, Any] = {"mcp_tool_id": tool_id, "mcp_status": status}
        if payload.get("latency_ms") is not None:
            audit_extra["latency_ms"] = payload.get("latency_ms")
        if status != "completed":
            audit_extra["error_code"] = (
                "write_approval_required" if status == "pending_approval" else status or "failed"
            )
            if tool_name in {"assistant_analyze_media", "assistant_classify_domain"} and payload.get("status") != "ok":
                return {"success": False, "tool": tool_name, "result": payload,
                        "error": payload.get("reason") or "Provider execution not confirmed"}
            if payload.get("error"):
                audit_extra["error"] = str(payload.get("error"))[:200]
        await asyncio.to_thread(
            tool_service._write_tool_audit,
            ctx,
            action,
            None,
            "tool.invoke.completed" if status == "completed" else "tool.invoke.failed",
            audit_extra,
        )
        if payload.get("status") == "pending_approval":
            return {
                "success": False,
                "tool": tool_name,
                "pending_approval": True,
                "approval_id": payload.get("approval_id"),
                "message": payload.get("message"),
                "error_code": "write_approval_required",
            }
        if payload.get("status") == "completed":
            return {
                "success": True,
                "tool": tool_name,
                "result": payload.get("result"),
                "latency_ms": payload.get("latency_ms"),
            }
        if payload.get("status") == "verification_inconclusive":
            return {
                "success": False,
                "tool": tool_name,
                "result": payload.get("result"),
                "latency_ms": payload.get("latency_ms"),
                "verification": payload.get("verification"),
                "verification_inconclusive": True,
                "provider_accepted": bool((payload.get("verification") or {}).get("providerAccepted")),
                "outcome_uncertain": not bool((payload.get("verification") or {}).get("providerAccepted")),
                "error_code": "verification_inconclusive",
                "error": (
                    "Gravitre could not independently verify the MCP write outcome. "
                    "Check the source system before requesting another write."
                ),
            }
        return {
            "success": False,
            "tool": tool_name,
            "error": payload.get("error") or "MCP tool execution failed",
        }

    async def execute_tool(
        self,
        *,
        ctx: ToolContext,
        tool_name: str,
        args: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute an agent tool call via invoke_tool.

        Always returns the canonical envelope {success, data, error_code, error_detail}.
        """
        from app.services.response_envelope import coerce_user_envelope

        payload = await self._execute_tool_raw(ctx=ctx, tool_name=tool_name, args=args)
        return coerce_user_envelope(payload, action=tool_name)

    async def _execute_tool_raw(
        self,
        *,
        ctx: ToolContext,
        tool_name: str,
        args: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Execute an agent tool call via invoke_tool.

        Returns a normalized dict suitable for injection into the LLM as a tool result.
        """
        if getattr(ctx, "swarm_delegated_tools", None) is not None:
            from app.services.swarm_coordinator_service import swarm_tool_dispatch_allowed
            try:
                permitted = (tool_name != self.EXACT_SCOPE and tool_name in ctx.swarm_delegated_tools
                             and bool(ctx.task_id) and swarm_tool_dispatch_allowed(
                                 ctx.client, ctx.org_id, str(ctx.task_id), ctx.environment_name))
            except Exception:  # unavailable authority fails closed
                permitted = False
            if not permitted:
                return {"success": False, "tool": tool_name, "error_code": "swarm_authority_blocked",
                        "error": "Delegated tool scope or swarm execution authority is no longer valid."}
        spec = self._specs.get(tool_name)
        if not spec and tool_name.startswith("mcp_"):
            return await self._execute_mcp_tool(ctx, tool_name, args or {})

        from app.capability_ontology.tool_bridge import is_capability_tool_name, resolve_capability_tool_execution
        from app.connectors.action_catalog.tool_aliases import resolve_registry_action

        if is_capability_tool_name(tool_name):
            raw_args = dict(args or {})
            connected: list[str] = []
            if ctx.client and ctx.org_id:
                connected = self.list_connected_integrations(ctx.client, ctx.org_id, environment_name=ctx.environment_name)
            resolution = resolve_capability_tool_execution(
                tool_name,
                connected_integrations=connected,
                args=raw_args,
            )
            if resolution.ambiguous:
                return {
                    "success": False,
                    "tool": tool_name,
                    "error_code": "CAPABILITY_AMBIGUOUS",
                    "error": (
                        f"Multiple connectors implement {resolution.capability_id}. "
                        "Specify preferred_vendor or name the system in your request."
                    ),
                    "candidates": list(resolution.candidates),
                }
            if not resolution.ok or not resolution.resolved_action:
                return {
                    "success": False,
                    "tool": tool_name,
                    "error_code": "CAPABILITY_UNRESOLVED",
                    "error": f"Could not resolve capability {resolution.capability_id} ({resolution.reason}).",
                }
            invoke_action = resolve_registry_action(
                resolution.resolved_action,
                set(self._registered),
            )
            invoke_params = {
                k: v
                for k, v in raw_args.items()
                if k not in {"preferred_vendor", "vendor", "integration", "connector"}
            }
            try:
                timeout_s = int(ctx.connector_timeout_seconds or 30)
                result = await asyncio.wait_for(
                    asyncio.to_thread(invoke_tool, ctx, invoke_action, invoke_params),
                    timeout=timeout_s,
                )
            except asyncio.TimeoutError:
                return await _settle_write_payload(
                    ctx,
                    tool=tool_name,
                    action=invoke_action,
                    params=invoke_params,
                    payload={
                        "success": False,
                        "tool": tool_name,
                        "action": invoke_action,
                        "error": f"no response within {timeout_s}s",
                        "error_code": "connector_timeout",
                    },
                    verify=False,
                )
            except ToolError as exc:
                return await _settle_write_payload(
                    ctx,
                    tool=tool_name,
                    action=invoke_action,
                    params=invoke_params,
                    payload={
                        "success": False,
                        "tool": tool_name,
                        "action": invoke_action,
                        "error": str(exc),
                        "error_code": exc.code,
                    },
                    verify=False,
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    "capability_tool_execute_failed tool=%s action=%s",
                    tool_name,
                    invoke_action,
                )
                return {"success": False, "tool": tool_name, "error": str(exc)}
            if result.success:
                return await _settle_write_payload(
                    ctx,
                    tool=tool_name,
                    action=invoke_action,
                    params=invoke_params,
                    payload={
                        "success": True,
                        "tool": tool_name,
                        "action": invoke_action,
                        "capability_id": resolution.capability_id,
                        "resolved_vendor": resolution.resolved_vendor,
                        "connector_id": result.connector_id,
                        "result": result.data,
                    },
                    verify=True,
                )
            return await _settle_write_payload(
                ctx,
                tool=tool_name,
                action=invoke_action,
                params=invoke_params,
                payload={
                    "success": False,
                    "tool": tool_name,
                    "action": invoke_action,
                    "error": result.error_message or "Tool execution failed",
                    "error_code": result.error_code,
                },
                verify=False,
            )

        if not spec:
            return {"success": False, "error": f"Unknown tool: {tool_name}", "tool": tool_name}

        if spec.always_available and tool_name == "browser_agent_read":
            from app.services.browser_agent_service import BrowserAgentError, browser_agent_read, host_of

            url = str((args or {}).get("url") or "").strip()
            if not url:
                return {"success": False, "tool": tool_name, "error": "Missing required 'url' argument"}
            if not getattr(ctx.settings, "browser_agent_enabled", True):
                return {
                    "success": False,
                    "tool": tool_name,
                    "error": "Browser agent is disabled (BROWSER_AGENT_ENABLED=false).",
                }
            try:
                payload = await browser_agent_read(
                    url,
                    settings=ctx.settings,
                    selector=str((args or {}).get("selector") or "") or None,
                )
            except BrowserAgentError as exc:
                return {"success": False, "tool": tool_name, "error": str(exc), "error_code": exc.code}
            except Exception as exc:  # noqa: BLE001
                logger.exception("browser_agent_read_failed host=%s", host_of(url))
                return {"success": False, "tool": tool_name, "error": str(exc)}
            return {"success": True, "tool": tool_name, "result": payload}

        if spec.always_available and tool_name == "browser_agent_interact":
            from app.services.browser_agent_service import BrowserAgentError, browser_agent_interact, host_of

            url = str((args or {}).get("url") or "").strip()
            actions = (args or {}).get("actions")
            if not url:
                return {"success": False, "tool": tool_name, "error": "Missing required 'url' argument"}
            if not isinstance(actions, list) or not actions:
                return {"success": False, "tool": tool_name, "error": "Missing required 'actions' array"}
            approval_id = str((args or {}).get("approval_id") or (args or {}).get("approvalId") or "") or None
            proof = getattr(ctx, "preflight_result", None)
            hmac_verified = bool(
                proof is not None
                and getattr(proof, "ok", False)
                and str(getattr(proof, "proof_digest", "") or "")
            )
            if hmac_verified and not approval_id:
                approval_id = str(proof.proof_digest)
            try:
                payload = await browser_agent_interact(
                    url,
                    actions=actions,
                    settings=ctx.settings,
                    approval_id=approval_id,
                    hmac_verified=hmac_verified,
                )
            except BrowserAgentError as exc:
                return {"success": False, "tool": tool_name, "error": str(exc), "error_code": exc.code}
            except Exception as exc:  # noqa: BLE001
                logger.exception("browser_agent_interact_failed host=%s", host_of(url))
                return {"success": False, "tool": tool_name, "error": str(exc)}
            if payload.get("pending_approval"):
                return {
                    "success": False,
                    "tool": tool_name,
                    "pending_approval": True,
                    "message": payload.get("message"),
                }
            return {"success": True, "tool": tool_name, "result": payload}

        if spec.always_available and tool_name == "web_search":
            from app.services.adaptive_research_cascade import _internet_research_allowed
            from app.services.web_research import WebResearchNotConfiguredError, search_web

            if not _internet_research_allowed(ctx.settings):
                return {
                    "success": False,
                    "tool": tool_name,
                    "error": "Internet research is not enabled for this environment (INTERNET_RESEARCH_ENABLED).",
                }

            query = str((args or {}).get("query") or "").strip()
            if not query:
                return {
                    "success": False,
                    "tool": tool_name,
                    "error": "Missing required 'query' argument",
                }
            try:
                from app.services.read_action_result_cache import (
                    get_cached_read_result,
                    set_cached_read_result,
                )

                cache_key_action = f"web_search:{query[:120]}"
                cached = get_cached_read_result(ctx.org_id, cache_key_action, {"query": query})
                if cached is not None:
                    return cached
                payload = await search_web(
                    query,
                    settings=ctx.settings,
                    max_results=5,
                    org_id=ctx.org_id,
                    client=ctx.client,
                )
            except WebResearchNotConfiguredError:
                return {
                    "success": False,
                    "tool": tool_name,
                    "error": (
                        "Web search is not configured. Enable Google grounding (GEMINI_API_KEY) "
                        "or TAVILY_API_KEY fallback."
                    ),
                    "query": query,
                }
            except Exception as exc:  # noqa: BLE001
                logger.exception("web_search_failed tool=%s query_chars=%s", tool_name, len(query))
                return {
                    "success": False,
                    "tool": tool_name,
                    "error": f"Web search temporarily unavailable: {exc}",
                    "query": query,
                }
            if payload.get("error"):
                return {
                    "success": False,
                    "tool": tool_name,
                    "error": str(payload["error"]),
                    "query": query,
                }
            success_payload = {
                "success": True,
                "tool": tool_name,
                "query": query,
                "results": payload.get("results") or [],
                "sources": payload.get("sources") or [],
                "totalResults": payload.get("totalResults", 0),
            }
            set_cached_read_result(
                ctx.org_id,
                cache_key_action,
                {"query": query},
                success_payload,
                ttl_seconds=120,
            )
            return success_payload

        if tool_name.startswith("assistant_"):
            return await self._execute_assistant_platform_tool(ctx, tool_name, args or {})

        raw_args = dict(args or {})
        try:
            mapped = spec.map_params(raw_args) if spec.map_params else raw_args
        except (TypeError, ValueError) as exc:
            return {"success": False, "tool": tool_name, "error": str(exc)}

        try:
            invoke_action = self.resolve_invoke_action(spec, mapped)
        except ValueError as exc:
            return {"success": False, "tool": tool_name, "error": str(exc)}

        invoke_params = {k: v for k, v in mapped.items() if not k.startswith("_")}

        if invoke_action not in self._registered:
            return {
                "success": False,
                "tool": tool_name,
                "error": f"Backend action not implemented: {invoke_action}",
            }

        from app.services.read_action_result_cache import (
            get_cached_read_result,
            is_read_invoke_action,
            set_cached_read_result,
        )

        read_cache_scope = _connector_read_cache_scope(ctx, invoke_params)
        is_connector_read = invoke_action not in _NATIVE_ACTIONS and is_read_invoke_action(invoke_action)
        if is_connector_read and read_cache_scope is not None:
            epoch = await _connector_read_epoch(ctx.org_id)
            if epoch is None:
                return _withhold_changed_connector_read(tool_name, invoke_action)
            read_cache_scope["retrieval_epoch"] = epoch
            cached = get_cached_read_result(ctx.org_id, invoke_action, invoke_params, scope=read_cache_scope)
            if cached is not None:
                if await _connector_read_epoch(ctx.org_id) != read_cache_scope["retrieval_epoch"]:
                    return _withhold_changed_connector_read(tool_name, invoke_action)
                return {**cached, "tool": tool_name}

        try:
            timeout_s = max(150, int(ctx.connector_timeout_seconds or 30)) if invoke_action == "assistant.generate_image" else int(ctx.connector_timeout_seconds or 30)
            result = await asyncio.wait_for(
                asyncio.to_thread(invoke_tool, ctx, invoke_action, invoke_params),
                timeout=timeout_s,
            )
        except asyncio.TimeoutError:
            from app.services.cache_service import get_cache_service

            cache = get_cache_service(ctx.settings)
            await cache.record_event("connector_timeout")
            return await _settle_write_payload(
                ctx,
                tool=tool_name,
                action=invoke_action,
                params=invoke_params,
                payload={
                    "success": False,
                    "tool": tool_name,
                    "action": invoke_action,
                    "error": (
                        f"{spec.integration} did not respond within {timeout_s}s. "
                        "Partial results may omit this connected system."
                    ),
                    "error_code": "connector_timeout",
                    "partial": True,
                },
                verify=False,
            )
        except ToolNotFoundError as exc:
            return {"success": False, "tool": tool_name, "error": str(exc)}
        except ToolError as exc:
            return await _settle_write_payload(
                ctx,
                tool=tool_name,
                action=invoke_action,
                params=invoke_params,
                payload={
                    "success": False,
                    "tool": tool_name,
                    "action": invoke_action,
                    "error": str(exc),
                    "error_code": exc.code,
                },
                verify=False,
            )
        except Exception as exc:
            logger.exception(
                "tool_registry_execute_failed tool=%s action=%s",
                tool_name,
                invoke_action,
            )
            return {"success": False, "tool": tool_name, "error": str(exc)}

        if result.success:
            payload = {
                "success": True,
                "tool": tool_name,
                "action": invoke_action,
                "result": result.data,
                "connector_id": result.connector_id,
            }
            if is_connector_read:
                if read_cache_scope is not None:
                    if await _connector_read_epoch(ctx.org_id) != read_cache_scope["retrieval_epoch"]:
                        return _withhold_changed_connector_read(tool_name, invoke_action)
                if read_cache_scope is not None and result.connector_id == read_cache_scope["connector"]:
                    set_cached_read_result(
                        ctx.org_id, invoke_action, invoke_params, payload, scope=read_cache_scope
                    )
                return payload
            return await _settle_write_payload(
                ctx, tool=tool_name, action=invoke_action, params=invoke_params, payload=payload, verify=True
            )
        return await _settle_write_payload(
            ctx,
            tool=tool_name,
            action=invoke_action,
            params=invoke_params,
            payload={
                "success": False,
                "tool": tool_name,
                "action": invoke_action,
                "error": result.error_message or "Tool invocation failed",
                "error_code": result.error_code,
            },
            verify=False,
        )

    async def execute_invoke_action(
        self,
        *,
        ctx: ToolContext,
        invoke_action: str,
        args: dict[str, Any] | None = None,
        tool_name: str | None = None,
        verify_writes: bool = False,
    ) -> dict[str, Any]:
        """Execute an exact catalog action — never re-resolve from tool_name.

        ``verify_writes`` runs the declared source-of-record check inline and
        attaches evidence; callers that schedule verification themselves (the
        single-action chat path) leave it off.
        """
        from app.services.approval_action_binding import APPROVAL_ACTION_MISMATCH
        from app.services.read_action_result_cache import (
            get_cached_read_result,
            is_read_invoke_action,
            set_cached_read_result,
        )
        from app.services.tool_service import ToolError, ToolNotFoundError, invoke_tool

        action = str(invoke_action or "").strip()
        telemetry_tool = str(tool_name or action.replace(".", "_") or "").strip()
        if not action:
            return {
                "success": False,
                "tool": telemetry_tool,
                "error": "Missing invoke_action for approved execution.",
                "error_code": APPROVAL_ACTION_MISMATCH,
            }

        invoke_params = {
            k: v for k, v in dict(args or {}).items() if not str(k).startswith("_")
        }
        if action not in self._registered:
            return {
                "success": False,
                "tool": telemetry_tool,
                "action": action,
                "error": f"Backend action not implemented: {action}",
            }

        if getattr(ctx, "write_idempotency_required", False):
            from app.services.outcome_verification import is_write_action

            if not is_write_action(action):
                return {"success": False, "tool": telemetry_tool, "action": action,
                        "error": "Queue-approved action must be classified as a write.",
                        "error_code": "WRITE_LEDGER_CLASSIFICATION_REQUIRED"}

        read_cache_scope = _connector_read_cache_scope(ctx, invoke_params)
        is_connector_read = action not in _NATIVE_ACTIONS and is_read_invoke_action(action)
        if is_connector_read and read_cache_scope is not None:
            epoch = await _connector_read_epoch(ctx.org_id)
            if epoch is None:
                return _withhold_changed_connector_read(telemetry_tool, action)
            read_cache_scope["retrieval_epoch"] = epoch
            cached = get_cached_read_result(ctx.org_id, action, invoke_params, scope=read_cache_scope)
            if cached is not None:
                if await _connector_read_epoch(ctx.org_id) != read_cache_scope["retrieval_epoch"]:
                    return _withhold_changed_connector_read(telemetry_tool, action)
                return {**cached, "tool": telemetry_tool}

        try:
            timeout_s = int(ctx.connector_timeout_seconds or 30)
            result = await asyncio.wait_for(
                asyncio.to_thread(invoke_tool, ctx, action, invoke_params),
                timeout=timeout_s,
            )
        except asyncio.TimeoutError:
            from app.services.cache_service import get_cache_service

            cache = get_cache_service(ctx.settings)
            await cache.record_event("connector_timeout")
            integration = action.split(".", 1)[0] if "." in action else "connector"
            return await _settle_write_payload(
                ctx,
                tool=telemetry_tool,
                action=action,
                params=invoke_params,
                payload={
                    "success": False,
                    "tool": telemetry_tool,
                    "action": action,
                    "error": (
                        f"{integration} did not respond within {timeout_s}s. "
                        "Partial results may omit this connected system."
                    ),
                    "error_code": "connector_timeout",
                    "partial": True,
                },
                verify=False,
            )
        except ToolNotFoundError as exc:
            return {"success": False, "tool": telemetry_tool, "action": action, "error": str(exc)}
        except ToolError as exc:
            return await _settle_write_payload(
                ctx,
                tool=telemetry_tool,
                action=action,
                params=invoke_params,
                payload={
                    "success": False,
                    "tool": telemetry_tool,
                    "action": action,
                    "error": str(exc),
                    "error_code": exc.code,
                },
                verify=False,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "tool_registry_execute_invoke_failed tool=%s action=%s",
                telemetry_tool,
                action,
            )
            return {"success": False, "tool": telemetry_tool, "action": action, "error": str(exc)}

        if result.success:
            payload = {
                "success": True,
                "tool": telemetry_tool,
                "action": action,
                "result": result.data,
                "connector_id": result.connector_id,
            }
            if is_connector_read:
                if read_cache_scope is not None:
                    if await _connector_read_epoch(ctx.org_id) != read_cache_scope["retrieval_epoch"]:
                        return _withhold_changed_connector_read(telemetry_tool, action)
                if read_cache_scope is not None and result.connector_id == read_cache_scope["connector"]:
                    set_cached_read_result(
                        ctx.org_id, action, invoke_params, payload,
                        scope=read_cache_scope,
                    )
                return payload
            return await _settle_write_payload(
                ctx, tool=telemetry_tool, action=action, params=invoke_params, payload=payload, verify=verify_writes
            )
        return await _settle_write_payload(
            ctx,
            tool=telemetry_tool,
            action=action,
            params=invoke_params,
            payload={
                "success": False,
                "tool": telemetry_tool,
                "action": action,
                "error": result.error_message or "Tool invocation failed",
                "error_code": result.error_code,
            },
            verify=False,
        )

    async def _execute_assistant_platform_tool(
        self,
        ctx: ToolContext,
        tool_name: str,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        from app.services import assistant_tools as assistant_tools_module

        org_id = ctx.org_id
        settings = ctx.settings
        agent_id = str(args.get("agentId") or args.get("agent_id") or ctx.agent_id or "") or None
        user_id = ctx.actor_id if ctx.actor_id not in {None, "", "system"} else None
        # Module 0 — platform write arms bypass invoke_tool; gate them here.
        if tool_name in {
            "assistant_create_workflow",
            "assistant_execute_workflow",
            "assistant_run_agent_task",
            "assistant_start_goal",
        }:
            from app.services.conversation_write_guard import assert_org_write_allowed

            assert_org_write_allowed(
                org_id,
                actor_id=user_id,
                resource=f"platform tool {tool_name}",
            )
        try:
            if tool_name == "assistant_agent_status":
                payload = assistant_tools_module.tool_agent_status(
                    org_id, settings, agent_id=agent_id
                )
            elif tool_name == "assistant_connector_status":
                payload = assistant_tools_module.tool_connector_status(
                    org_id, settings, environment_name=ctx.environment_name
                )
            elif tool_name == "assistant_workflow_runs":
                payload = assistant_tools_module.tool_workflow_runs(
                    org_id,
                    settings,
                    limit=int(args.get("limit") or 10),
                    status_filter=str(args.get("status")).strip() if args.get("status") else None,
                )
            elif tool_name == "assistant_schedules_list":
                payload = assistant_tools_module.tool_schedules_list(
                    org_id,
                    settings,
                    environment_name=ctx.environment_name,
                    query=str(args.get("query") or args.get("goal") or "").strip(),
                    workflow_id=str(args.get("workflowId") or args.get("workflow_id") or "").strip()
                    or None,
                )
            elif tool_name == "assistant_analytics":
                payload = assistant_tools_module.tool_analytics(
                    org_id, settings, user_id=user_id
                )
            elif tool_name == "assistant_objective_progress":
                from app.services.cost_attribution import attribution_fields
                from app.services.objective_progress_read import assistant_objective_progress

                payload = await asyncio.to_thread(
                    assistant_objective_progress,
                    ctx.client,
                    org_id=org_id,
                    environment_name=ctx.environment_name,
                    actor_id=user_id,
                    conversation_id=getattr(ctx, "conversation_id", None),
                    turn_id=getattr(ctx, "turn_id", None) or attribution_fields().get("turn_id"),
                    objective_id=str(args.get("objectiveId") or args.get("objective_id") or "").strip() or None,
                )
            elif tool_name == "assistant_classify_domain":
                from app.ml.model_catalog import load_org_trained_catalog_model
                from app.ml.inference_evidence import record_execution
                instance = await load_org_trained_catalog_model(org_id, "domain_specific_llm", settings=settings)
                if not getattr(instance, "registry_ref", None):
                    raise ValueError("No validated deployed domain artifact for this organization")
                started = time.perf_counter()
                payload = await instance.predict_structured(org_id=org_id, settings=settings,
                    department=args.get("department"), target_definition=args.get("target"), inputs=[args.get("prompt")])
                if payload.get("status") == "ok":
                    payload["execution_evidence"] = await record_execution(org_id, "domain_specific_llm", instance.registry_ref,
                        int((time.perf_counter()-started)*1000), "domain_classification")
            elif tool_name == "assistant_analyze_media":
                import base64
                from app.ml.multimodal_models import MultimodalRouter
                from app.ml.provider_execution import require_permission
                from app.services.byo_storage import read_org_file
                if not user_id:
                    raise ValueError("Authenticated actor required")
                membership = await asyncio.to_thread(lambda: ctx.client.table("organization_members")
                    .select("role").eq("org_id", org_id).eq("user_id", user_id).limit(1).execute())
                if not membership.data or membership.data[0].get("role") not in {"owner", "admin"}:
                    raise ValueError("Technical administrator required for raw media access")
                await require_permission(org_id, "multimodal_router", settings)
                data = await asyncio.to_thread(read_org_file, ctx.client, settings, org_id=org_id,
                    logical_bucket=settings.rag_uploads_bucket, path=args.get("storagePath", ""), max_bytes=20*1024*1024)
                payload = await MultimodalRouter().predict_structured(org_id=org_id, settings=settings,
                    prompt=args.get("prompt"), media={"base64": base64.b64encode(data).decode("ascii"), "mime_type": args.get("mimeType")})
            elif tool_name == "assistant_generate_document":
                topic = str(args.get("topic") or args.get("query") or "").strip()
                payload = await assistant_tools_module.tool_generate_document(org_id, topic, settings)
            elif tool_name == "assistant_run_agent_task":
                task = str(args.get("task") or args.get("query") or "").strip()
                payload = await assistant_tools_module.tool_run_agent_task(
                    org_id,
                    task,
                    settings,
                    agent_id=agent_id,
                    user_id=user_id,
                )
            elif tool_name == "assistant_create_workflow":
                goal = str(args.get("goal") or args.get("query") or args.get("name") or "").strip()
                payload = assistant_tools_module.tool_create_workflow(
                    org_id,
                    goal,
                    settings,
                    user_id=user_id,
                )
            elif tool_name == "assistant_execute_workflow":
                goal = str(args.get("query") or args.get("goal") or args.get("name") or "").strip()
                payload = assistant_tools_module.tool_execute_workflow(
                    org_id,
                    goal,
                    settings,
                    user_id=user_id,
                    environment_name=ctx.environment_name,
                    conversation_id=getattr(ctx, "conversation_id", None),
                    plan_id=getattr(ctx, "plan_id", None),
                )
            elif tool_name == "assistant_start_goal":
                # Reached only when policy lets this agent start work without asking.
                from app.services.assistant_goal_start import resolve_goal_to_start, start_goal
                from app.services.speculative_execution import block_if_speculative

                block_if_speculative("objective.start")
                payload = resolve_goal_to_start(
                    ctx.client, org_id=org_id, environment_name=ctx.environment_name, actor_id=user_id,
                    objective_id=str(args.get("objectiveId") or "").strip() or None,
                    query=str(args.get("query") or ""),
                )
                if not payload.get("error"):
                    payload = await start_goal(
                        ctx.client, settings, org_id=org_id, environment_name=ctx.environment_name,
                        actor_id=str(user_id), objective_id=payload["objectiveId"], revision_id=payload["revisionId"],
                    )
            elif tool_name == "assistant_dependency_impact":
                payload = await assistant_tools_module.tool_dependency_impact(
                    org_id,
                    settings,
                    question=str(args.get("question") or args.get("query") or "").strip(),
                    entity_type=str(args.get("entity_type") or args.get("entityType") or "").strip() or None,
                    entity_id=str(args.get("entity_id") or args.get("entityId") or "").strip() or None,
                )
            elif tool_name == "assistant_code_transform":
                payload = assistant_tools_module.tool_code_transform(
                    code=str(args.get("code") or "").strip(),
                    inputs=args.get("inputs") if isinstance(args.get("inputs"), dict) else {},
                    description=str(args.get("description") or "").strip() or None,
                )
            else:
                return {"success": False, "tool": tool_name, "error": f"Unknown assistant tool: {tool_name}"}
            if payload.get("error"):
                refused = {"error_code": payload["refusal"]} if payload.get("refusal") else {}
                return {"success": False, "tool": tool_name, "result": payload, "error": payload.get("error"), **refused}
            return {"success": True, "tool": tool_name, "result": payload}
        except Exception as exc:  # noqa: BLE001
            logger.warning("assistant_platform_tool_failed tool=%s error=%s", tool_name, exc)
            return {"success": False, "tool": tool_name, "error": str(exc)}


_tool_registry_singleton: ToolRegistry | None = None
_tool_registry_fingerprint: tuple[object, frozenset[str], frozenset[str], int] | None = None


def get_tool_registry() -> ToolRegistry:
    """Process-wide ToolRegistry, rebuilt when the invoke_tool action set changes.

    The registry snapshots dynamic catalog specs and registered actions at construction,
    so a singleton built while ``_TOOL_REGISTRY`` was swapped out (or before a partner
    connector registered) would otherwise stay stale for the life of the process.
    """
    global _tool_registry_singleton, _tool_registry_fingerprint

    fingerprint = registered_actions_fingerprint()
    current = _tool_registry_fingerprint
    if (
        _tool_registry_singleton is None
        or current is None
        or current[0] is not fingerprint[0]
        or current[1:] != fingerprint[1:]
    ):
        _tool_registry_singleton = ToolRegistry()
        _tool_registry_fingerprint = fingerprint
    return _tool_registry_singleton


def tool_registry() -> ToolRegistry:
    """Alias for get_tool_registry()."""
    return get_tool_registry()
