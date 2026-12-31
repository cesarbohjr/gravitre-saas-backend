"""Governed connector execution from universal chat — NL → catalog → risk → invoke_tool."""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field, replace
from typing import Any

from app.config import Settings, get_settings
from app.connectors.action_catalog.registry import get_vendor_spec
from app.core.logging import get_logger
from app.services.approval_expectation import bound_environment, in_its_environment
from app.services.artifact_registry_service import serialize_execution_result
from app.services.conversation_state_service import get_conversation_state_service
from app.services.conversational_execution_service import (
    CONFIRM_PATTERN,
    DECLINE_PATTERN,
    ExecutionResult,
)
from app.services.spoken_write_approval import stamp_pending_write_binding
from app.services.entity_link_service import build_connector_management_url
from app.services.notification_emitter import emit_notification
from app.services.risk_approval_evaluator import get_risk_approval_evaluator
from app.services.chat_action_mapper import get_chat_action_mapper
from app.services.chat_connector_models import ConnectorActionPlan, LIST_CREATE_INTENT
from app.services.connector_semantic_registry import (
    message_mentions_any_connector,
    resolve_connector_from_text,
    text_mentions_connector,
)
from app.services.tool_registry import get_tool_registry
from app.services.tool_service import list_registered_actions
from app.services.tool_types import ToolContext
from app.connectors.connector_availability_service import (
    error_code_for_unavailable_integration,
    find_integration_availability,
    format_connector_blocking_message,
    get_connector_availability_service,
)
from app.services.connector_session_state import (
    build_session_summary,
    connector_session_patch,
    load_connector_session,
    record_entity_from_execution,
    record_step_output,
    sync_legacy_resolved_entities,
)
from app.core.safe_dict import safe_normalize_stored_dict

logger = get_logger(__name__)

# Writes whose turn was cancelled mid-call: kept referenced until they finish
# recording their outcome.
_DETACHED_WRITES: set[asyncio.Future[Any]] = set()


def _finish_detached_write(task: asyncio.Future[Any]) -> None:
    _DETACHED_WRITES.discard(task)
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        logger.warning("detached_write_failed error=%s", exc)

# Prior-attempt states that must be settled against the source of record before
# a write may run again.
_RECONCILE_STATUSES = frozenset({"outcome_uncertain", "awaiting_reconciliation"})


def _integration_display(integration: str | None) -> str:
    name = str(integration or "").strip()
    if not name:
        return "the connected system"
    return {"hubspot": "HubSpot", "gmail": "Gmail", "salesforce": "Salesforce", "slack": "Slack"}.get(
        name.lower(), name.replace("_", " ").title()
    )


def _assumption_notes_from_plan(plan: ConnectorActionPlan) -> list[str] | None:
    """Wave 6–7 claim 4 — surface inferred plan fields as panel assumption notes."""
    notes: list[str] = []
    sources = plan.inference_sources if isinstance(plan.inference_sources, dict) else {}
    for field_name in plan.inferred_fields or ():
        key = str(field_name).strip()
        if not key:
            continue
        value = plan.args.get(key)
        if value is None:
            # Common aliases (e.g. List name → name)
            for arg_key, arg_val in (plan.args or {}).items():
                if str(arg_key).lower() == key.lower():
                    value = arg_val
                    break
        source = str(sources.get(key) or "").strip()
        if value is not None and str(value).strip():
            note = f"Assumed {key}={value}"
        else:
            note = f"Assumed value for {key}"
        if source:
            note = f"{note} (from {source})"
        notes.append(note)
    return notes or None


def enrich_plan_inference_metadata(
    plan: ConnectorActionPlan,
    *,
    message: str = "",
) -> ConnectorActionPlan:
    """STA-305 — shared inference labeling for governed chat AND ReAct write plans.

    Marks omit-name Apollo list creates with the default hint so execute_plan can
    emit assumption_notes. Does not invent unrelated fields; session/org binding
    still runs via infer_missing_parameters separately.
    """
    from dataclasses import replace

    if str(plan.invoke_action or "") != "apollo.lists.create":
        return plan
    args = dict(plan.args or {})
    name = str(args.get("name") or "").strip()
    message_text = (message or "").strip()
    if name and message_text and name.lower() == message_text.lower():
        name = ""
        args.pop("name", None)
    elif name and re.search(
        r"\bcreate\s+(?:a\s+)?(?:contact\s+)?(?:list|group|segment)\b",
        name,
        re.I,
    ):
        name = ""
        args.pop("name", None)
    planned = ChatConnectorExecutionService._planned_details_from_message(
        message or "",
        "apollo",
    )
    explicit = str(planned.get("List name") or planned.get("Name") or "").strip()
    # Planner sometimes treats trailing "in Apollo" as the list name.
    if explicit and re.match(
        r"^(?:in|on|via|with|using)\s+(?:apollo(?:\.io)?|hubspot|clay|salesforce|crm)\s*$",
        explicit,
        re.I,
    ):
        explicit = ""
    if explicit and name and name.lower() == explicit.lower():
        # User supplied the name in the message — not an assumption.
        return plan
    if name and re.match(
        r"^(?:in|on|via|with|using)\s+(?:apollo(?:\.io)?|hubspot|clay|salesforce|crm)\s*$",
        name,
        re.I,
    ):
        name = ""
        args.pop("name", None)
    if not name:
        inferred_name = explicit or "MSP Prospects"
        args["name"] = inferred_name[:200]
        if "modality" not in args:
            args["modality"] = "contacts"
        inferred = tuple(dict.fromkeys([*(plan.inferred_fields or ()), "name"]))
        sources = dict(plan.inference_sources or {})
        sources["name"] = "message_or_default_hint"
        return replace(
            plan,
            args=args,
            inferred_fields=inferred,
            inference_sources=sources,
        )
    if not explicit and name == "MSP Prospects" and "name" not in (plan.inferred_fields or ()):
        # ReAct/tool supplied the same default without labeling it.
        inferred = tuple(dict.fromkeys([*(plan.inferred_fields or ()), "name"]))
        sources = dict(plan.inference_sources or {})
        sources.setdefault("name", "message_or_default_hint")
        return replace(plan, inferred_fields=inferred, inference_sources=sources)
    return plan


def _proof_args_for_run(plan: ConnectorActionPlan) -> dict[str, Any]:
    """Subset of invoke args safe/useful as durable execution proof on the run."""
    args = dict(plan.args or {})
    keys = (
        "to",
        "email",
        "subject",
        "body",
        "text",
        "channel",
        "name",
        "title",
        "message_id",
        "thread_id",
        "threadId",
    )
    proof: dict[str, Any] = {}
    for key in keys:
        value = args.get(key)
        if value is None:
            continue
        text = str(value)
        # Cap body/text so run parameters stay inspectable without huge blobs.
        if key in {"body", "text"} and len(text) > 500:
            text = text[:500] + "…"
        proof[key] = text
    return proof


def _result_link_label(integration: str | None, *, result_url: str | None = None) -> str:
    url = str(result_url or "").strip()
    if url.startswith("/runs/"):
        return "View run"
    if url.startswith("/ai"):
        return "View in Gravitre"
    normalized = str(integration or "").strip()
    if not normalized:
        return "View result"
    return f"View in {normalized[:1].upper()}{normalized[1:]}"

CONNECTOR_MENTION = re.compile(
    r"\b(hubspot|salesforce|slack|zendesk|github|jira|stripe|pagerduty|quickbooks|crm|"
    r"monday|gmail|drive|calendar|figma|canva|intercom|clickup|pipedrive|confluence|teams|"
    r"google|microsoft|notion|asana|apollo|odoo|netsuite|workday)\b",
    re.I,
)
ACTION_VERB = re.compile(
    r"\b(search|find|list|get|lookup|query|show|fetch|create|update|post|send|write|"
    r"close|log|notify|message|assign|enroll|add|draft|compose|tell|explain|describe|"
    r"summarize|pull|report|analyze|analyse|check|review)\b",
    re.I,
)
QUOTED = re.compile(r'["\']([^"\']{1,500})["\']')
EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.\w+\b")
TICKET_ID = re.compile(r"\b(?:ticket\s*#?\s*|#)(\d{3,})\b", re.I)
DEAL_ID = re.compile(r"\b(?:deal\s*#?\s*)(\d+)\b", re.I)
GITHUB_REPO = re.compile(r"\b([\w.-]+/[\w.-]+)\b")
SEARCH_FOR = re.compile(
    r"(?:search|find|lookup|list|query|show)\s+(?:for\s+)?(.+?)(?:\s+in\s+\w+|\s*$)",
    re.I,
)
HUBSPOT_LIST_CONTACTS = re.compile(
    r"\b(?:any|all|some|recent)\b.*\bcontacts?\b|\b(?:see|show|list|get|do you see|do you have)\b.*\bcontacts?\b",
    re.I,
)

READ_ACTION_HINTS = frozenset(
    {
        "search",
        "list",
        "get",
        "query",
        "history",
        "pulls.list",
        "issues.search",
        "invoices.list",
        "incidents.list",
        "tickets.get",
        "leads.search",
        "contacts.search",
    },
)


class _OwnerUnavailable(Exception):
    """The conversation could not be read, so its owner is unknown for now."""


def _conversation_owner(client: Any, org_id: str, conversation_id: str | None) -> str | None:
    """The member who owns ``conversation_id`` in ``org_id``, or None when it has none.

    Raises ``_OwnerUnavailable`` when the read itself fails, so the caller can
    refuse without telling the owner they are not authorized.
    """
    if not conversation_id or not org_id:
        return None
    try:
        rows = (
            client.table("conversations").select("user_id")
            .eq("id", conversation_id).eq("org_id", org_id).limit(1).execute()
        ).data
    except Exception as exc:
        logger.warning("conversation_owner_unavailable conversation_id=%s error=%s", conversation_id, exc)
        raise _OwnerUnavailable from exc
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        return None
    return str(rows[0].get("user_id") or "").strip() or None


def _bind_approved_write_connector(
    ctx: ToolContext, *, client: Any, org_id: str, environment_name: str,
    integration: str, args: dict[str, Any], action: str | None = None,
) -> ToolContext:
    """Bind before consuming a conversation approval, using Core's resolver."""
    from app.services.connector_execution_authority import bind_repository_account, bind_write_account
    from app.services.tool_service import _resolve_tool_executor

    if action:
        return bind_write_account(ctx, action, args, _resolve_tool_executor(action, ctx))
    # Compatibility for the existing direct helper contract.
    if integration in {"hubspot", "gmail", "asana"}:
        return bind_repository_account(replace(ctx, client=client, org_id=org_id, environment_name=environment_name), integration, args)
    return ctx


_AVAILABILITY_FACT_KEYS = ("auth_status", "blocking_reason", "display_status", "health_status")


def availability_facts(availability: dict[str, Any] | None) -> dict[str, Any]:
    """What the availability check returned, under fixed names (no copy, no ids)."""
    row = availability if isinstance(availability, dict) else None
    facts: dict[str, Any] = {
        "availability_found": row is not None,
        "execution_available": bool(row and row.get("execution_available")),
    }
    for key in _AVAILABILITY_FACT_KEYS:
        value = row.get(key) if row else None
        facts[key] = str(value) if value not in (None, "") else None
    facts["availability_error_code"] = error_code_for_unavailable_integration(row)
    return facts


def submit_execution_refused_audit(
    client: Any,
    *,
    org_id: str,
    user_id: str | None,
    conversation_id: str | None,
    plan: ConnectorActionPlan,
    task_state: dict[str, Any] | None,
    availability: dict[str, Any] | None,
    run_id: str | None,
    error_code: str | None,
) -> None:
    """Audit a connector write blocked by the availability check before it ran.

    Phase 2 refusal proof (Nexus ruling a, amended): the facts of the check,
    the action, and the pending task as read. Conversation-scoped; no message
    text, recipient or arguments. Never written for a provider failure.
    """
    if not conversation_id or not org_id:
        return
    state = task_state if isinstance(task_state, dict) else {}
    pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else {}
    from app.workflows import audit

    audit.submit_audit_off_loop(
        audit.write_audit_event,
        client,
        org_id=org_id,
        actor_id=user_id,
        action="connector_action.execution.refused",
        resource_type="conversation",
        resource_id=conversation_id,
        metadata={
            "integration": plan.integration,
            "invoke_action": plan.invoke_action,
            "pending_task_type": pending.get("type") or None,
            "pending_task_status": pending.get("status") or None,
            "run_id": run_id or None,
            "error_code": error_code or None,
            **(availability or {}),
        },
    )


class ChatConnectorExecutionService:
    """Maps chat requests to cataloged connector tools with governed execution."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._state = get_conversation_state_service(self.settings)
        self._registry = get_tool_registry()
        self._availability = get_connector_availability_service(self.settings)

    def _live_connected_integrations(
        self,
        client: Any,
        org_id: str,
        *,
        environment_name: str = "production",
        action_key: str | None = None,
    ) -> list[str]:
        return self._registry.list_connected_integrations(
            client,
            org_id,
            environment_name,
            force_live=True,
            action_key=action_key,
        )

    @staticmethod
    def _detect_integration(message: str) -> str | None:
        resolved = resolve_connector_from_text(message, exclude_generic=False)
        if resolved:
            return resolved
        match = CONNECTOR_MENTION.search(message)
        if not match:
            return None
        token = match.group(1).lower()
        if token == "crm":
            return "hubspot"
        return token

    @staticmethod
    def _infer_intent_summary(message: str) -> str:
        text = message.strip()
        if LIST_CREATE_INTENT.search(text):
            list_match = re.search(
                r"\b(?:list|group|segment)\s+(?:named|called)?\s*[\"']?([^\"'.]+)",
                text,
                re.I,
            )
            label = list_match.group(1).strip() if list_match else "contact list"
            return f"Create contact list ({label[:80]})"
        task_match = re.search(
            r"\bcreate\s+(?:a\s+)?task\s+(?:in\s+asana\s+)?(?:for\s+)?(.+?)(?:[?.!]|$)",
            text,
            re.I,
        )
        if task_match and "asana" in text.lower():
            return "Create Asana task"
        return text[:120]

    @staticmethod
    def _list_chat_actions(integration: str) -> list[str]:
        from app.services.connector_execution_matrix import build_connector_execution_matrix

        actions: list[str] = []
        for entry in build_connector_execution_matrix():
            if entry.connector_id != integration or not entry.chat_executable:
                continue
            actions.append(f"{entry.action_key} — {entry.display_name}")
        return actions[:12]

    def _build_unresolved_turn(
        self,
        *,
        message: str,
        integration: str | None,
        connected_integrations: list[str],
        client: Any,
        org_id: str,
        environment_name: str,
        task_state: dict[str, Any],
    ) -> dict[str, Any]:
        from app.services.connector_action_workflows import format_capability_fallback_message
        from app.services.execution_envelope import (
            build_not_executable,
            format_not_executable_message,
            format_operator_response,
        )

        intent = self._infer_intent_summary(message)
        connected = {c.lower() for c in connected_integrations}

        if integration:
            availability = find_integration_availability(
                client,
                org_id,
                integration,
                self.settings,
                environment_name=environment_name,
                force_live=True,
            )
            vendor_label = integration.replace("_", " ").title()
            if availability is None or not availability.get("execution_available"):
                blocking = format_connector_blocking_message(integration, availability)
                planned = self._planned_details_from_message(message, integration)
                message_text = format_operator_response(
                    intent=intent,
                    status="blocked — connector not ready",
                    missing_connector=vendor_label,
                    planned=planned or None,
                    next_step=f"Connect {vendor_label} at /connectors, then retry this request.",
                    result=blocking,
                )
                payload = build_not_executable(
                    "missing_connector",
                    next_step=f"Connect {vendor_label} at /connectors, then retry.",
                    metadata={
                        "operator_format": True,
                        "intent": intent,
                        "status": "blocked — connector not ready",
                        "missing_connector": vendor_label,
                        "planned": planned,
                        "next_step": f"Connect {vendor_label} at /connectors, then retry.",
                        "result": blocking,
                    },
                )
                return {
                    "stop_pipeline": True,
                    "dialogue_mode": "answer",
                    "message": message_text,
                    "not_executable": payload,
                    "task_state": task_state,
                }

            if integration in connected and LIST_CREATE_INTENT.search(message):
                from app.services.connector_capability_analysis import (
                    analyze_capability_gaps,
                    resolve_missing_action,
                )

                available = self._list_chat_actions(integration)
                gaps = analyze_capability_gaps(integration, available)
                planned = self._planned_details_from_message(message, integration)
                if gaps.get("create_list"):
                    list_action = resolve_missing_action(integration, "create_list")
                    list_hint = (
                        planned.get("List name")
                        or planned.get("Name")
                        or "MSP Prospects"
                    )
                    if integration == "apollo":
                        message_text = (
                            f"I can create that in Apollo as a contact list "
                            f"(Apollo's API uses lists/labels rather than CRM segments).\n\n"
                            f"Reply with something like: "
                            f"\"Create an Apollo list named {list_hint}\" — "
                            f"or say **yes** after I propose the plan."
                        )
                    else:
                        message_text = (
                            f"I can create that as a contact list in {vendor_label}. "
                            f"Try: \"Create a {vendor_label} list named {list_hint}\"."
                        )
                    # Prefer auto-planning when we already inferred a list name.
                    if planned.get("List name") or planned.get("Name") or LIST_CREATE_INTENT.search(message):
                        inferred_name = str(
                            planned.get("List name") or planned.get("Name") or list_hint
                        ).strip()
                        if inferred_name and integration in {"apollo", "hubspot"}:
                            from app.services.connector_action_workflows import format_write_approval_message
                            from app.services.pack_common_intent_defaults import (
                                apply_pack_common_defaults,
                            )

                            # Wave 6–7 claim 4 — mark inferred list name so the panel can label it.
                            if integration == "apollo":
                                plan = ConnectorActionPlan(
                                    tool_name="apollo_lists_create",
                                    invoke_action="apollo.lists.create",
                                    integration="apollo",
                                    kind="write",
                                    label="Create contact list",
                                    args={"name": inferred_name[:200], "modality": "contacts"},
                                    inferred_fields=("name",),
                                    inference_sources={"name": "message_or_default_hint"},
                                    requires_approval=True,
                                )
                            else:
                                # Part 3 — HubSpot pack-common static list (MSPs default).
                                hs_name = inferred_name[:200]
                                if re.fullmatch(r"msps?", hs_name, re.I):
                                    hs_name = "MSPs"
                                if re.match(
                                    r"^(?:in|on|via|with|using)\s+hubspot\s*$",
                                    hs_name,
                                    re.I,
                                ):
                                    hs_name = "MSPs"
                                plan = ConnectorActionPlan(
                                    tool_name="hubspot_lists_create",
                                    invoke_action="hubspot.lists.create",
                                    integration="hubspot",
                                    kind="write",
                                    label="Create list",
                                    args={
                                        "name": hs_name,
                                        "processing_type": "MANUAL",
                                        "object_type_id": "0-1",
                                    },
                                    inferred_fields=("name", "processing_type", "object_type_id"),
                                    inference_sources={
                                        "name": "message_or_default_hint",
                                        "processing_type": "pack_common_default",
                                        "object_type_id": "pack_common_default",
                                    },
                                    requires_approval=True,
                                    destructive=True,
                                )
                            plan = apply_pack_common_defaults(plan, message=message or "")
                            pending = {
                                "type": "connector_action",
                                "status": "awaiting_confirm",
                                "params": {
                                    **ChatConnectorExecutionService.plan_to_dict(plan),
                                    "status": "awaiting_confirm",
                                    "source": f"{integration}_list_create_autoplan",
                                },
                            }
                            updated_state = {**task_state, "pending_task": pending}
                            return {
                                "stop_pipeline": True,
                                "dialogue_mode": "confirm",
                                "message": format_write_approval_message(plan),
                                "task_state": updated_state,
                                "pending_task": pending,
                                "persist_pending_task": True,
                            }
                    payload = build_not_executable(
                        "not_implemented",
                        next_step=(
                            f"List creation is available via `{list_action}`. "
                            "Retry with an explicit list name."
                        ),
                        metadata={
                            "operator_format": True,
                            "intent": intent,
                            "status": "blocked — action not matched",
                            "matched_action": list_action,
                            "available_actions": available,
                            "planned": planned,
                        },
                    )
                    return {
                        "stop_pipeline": True,
                        "dialogue_mode": "answer",
                        "message": message_text,
                        "not_executable": payload,
                        "task_state": task_state,
                    }
                else:
                    missing_action = resolve_missing_action(integration, "create_list")
                    message_text = format_capability_fallback_message(
                        integration=integration,
                        intent=intent,
                        missing_action=missing_action,
                        available_actions=available,
                        planned=planned or None,
                    )
                    payload = build_not_executable(
                        "unsupported_action",
                        next_step=(
                            f"The {vendor_label} connector can't create that type of list yet. "
                            "Describe the outcome you want and I'll suggest the closest supported step."
                        ),
                        metadata={
                            "operator_format": True,
                            "intent": intent,
                            "status": "blocked — action not in catalog",
                            "missing_action": missing_action,
                            "available_actions": available,
                            "planned": planned,
                        },
                    )
                return {
                    "stop_pipeline": True,
                    "dialogue_mode": "answer",
                    "message": message_text,
                    "not_executable": payload,
                    "task_state": task_state,
                }

            available = self._list_chat_actions(integration)
            message_text = format_operator_response(
                intent=intent,
                status="blocked — no matching catalog action",
                available_actions=available,
                next_step="Name the integration action explicitly (e.g. search Apollo companies).",
            )
            payload = build_not_executable(
                "not_implemented",
                next_step="Name the integration action explicitly (e.g. search Apollo companies).",
                metadata={
                    "operator_format": True,
                    "intent": intent,
                    "status": "blocked — no matching catalog action",
                    "available_actions": available,
                    "next_step": "Name the integration action explicitly (e.g. search Apollo companies).",
                },
            )
            return {
                "stop_pipeline": True,
                "dialogue_mode": "answer",
                "message": message_text,
                "not_executable": payload,
                "task_state": task_state,
            }

        if not connected_integrations:
            payload = build_not_executable(
                "missing_connector",
                next_step="Connect an integration under Connectors, then retry.",
                metadata={
                    "operator_format": True,
                    "intent": intent,
                    "status": "blocked — no connected integrations",
                    "next_step": "Connect an integration under Connectors, then retry.",
                },
            )
        else:
            mentioned = get_chat_action_mapper()._mentioned_integrations(message, connected_integrations)
            available = self._list_chat_actions(mentioned[0]) if mentioned else []
            payload = build_not_executable(
                "not_implemented",
                next_step="Name the integration and action explicitly (e.g. search HubSpot contacts).",
                metadata={
                    "operator_format": True,
                    "intent": intent,
                    "status": "blocked — no matching catalog action",
                    "available_actions": available,
                    "next_step": "Name the integration and action explicitly (e.g. search HubSpot contacts).",
                },
            )
        return {
            "stop_pipeline": True,
            "dialogue_mode": "answer",
            "message": format_not_executable_message(payload),
            "not_executable": payload,
            "task_state": task_state,
        }

    @staticmethod
    def _planned_details_from_message(message: str, integration: str) -> dict[str, str]:
        text = message.strip()
        planned: dict[str, str] = {}
        if integration == "asana":
            for_person = re.search(
                r"\bfor\s+(\w+)\s+to\s+(.+?)(?:\s+by\s+(\w+))?(?:[?.!]|$)",
                text,
                re.I,
            )
            if for_person:
                planned["Assignee"] = for_person.group(1).strip()
                planned["Task"] = for_person.group(2).strip()
                if for_person.group(3):
                    planned["Due"] = for_person.group(3).strip()
        if LIST_CREATE_INTENT.search(text):
            list_match = re.search(
                r"\b(?:list|group|segment)\s+(?:for|named|called)?\s*[\"']?([^\"'.]+)",
                text,
                re.I,
            )
            if list_match:
                candidate = list_match.group(1).strip()[:80]
                if re.fullmatch(r"msps?", candidate, re.I):
                    planned["List name"] = "MSP Prospects"
                else:
                    planned["List name"] = candidate
            elif "msp" in text.lower():
                planned["List name"] = "MSP Prospects"
        return planned

    def _verify_plan_executable(
        self,
        client: Any,
        org_id: str,
        plan: ConnectorActionPlan,
        *,
        environment_name: str = "production",
        facts: dict[str, Any] | None = None,
    ) -> str | None:
        availability = find_integration_availability(
            client,
            org_id,
            plan.integration,
            self.settings,
            environment_name=environment_name,
            force_live=True,
            action_key=plan.invoke_action,
        )
        if facts is not None:
            facts.update(availability_facts(availability))
        if availability and availability.get("execution_available"):
            return None
        return format_connector_blocking_message(
            plan.integration,
            availability,
            action_key=plan.invoke_action,
        )

    def _prefer_static_tool_name(self, registry_key: str, integration: str) -> str | None:
        """Prefer curated static ToolRegistry names when they map to the same invoke action."""
        return self._registry.preferred_static_tool_name(registry_key, integration)

    @staticmethod
    def is_connector_intent(message: str, task_state: dict[str, Any]) -> bool:
        pending = task_state.get("pending_task") or {}
        pending_type = str(pending.get("type") or "")
        if pending_type == "connector_orchestration":
            # Only a live orchestration owns continuation. A blocked/finished
            # plan must not permanently suppress a new single-connector ask.
            if str(pending.get("status") or "") in {
                "awaiting_plan_confirm", "awaiting_step_confirm", "executing", "claimed",
            }:
                return False
        if pending_type == "connector_action":
            return True
        params = pending.get("params") if isinstance(pending, dict) else None
        if (
            isinstance(params, dict)
            and str(params.get("invoke_action") or "").strip()
            and str(pending.get("status") or "") in {"awaiting_confirm", "awaiting_admin_approval"}
            and str(params.get("kind") or "write").lower() != "read"
        ):
            return True
        text = message.strip()
        if not text or len(text) < 8:
            return False
        if message_mentions_any_connector(text) or CONNECTOR_MENTION.search(text):
            return bool(ACTION_VERB.search(text))
        return False

    def plan_action(
        self,
        message: str,
        *,
        connected_integrations: list[str],
        task_state: dict[str, Any],
        structured_plan: ConnectorActionPlan | None = None,
    ) -> ConnectorActionPlan | None:
        from app.services.parameter_ledger import (
            apply_ledger_to_plan,
            is_awaiting_params,
            resume_awaiting_params,
        )

        pending = task_state.get("pending_task") or {}
        pending_status = str(pending.get("status") or "") if isinstance(pending, dict) else ""
        pending_confirmed = pending_status in {
            "awaiting_confirm",
            "awaiting_admin_approval",
        }
        from app.services.execution_dispatch import resolve_executable_connector_plan
        from app.services.parameter_ledger import is_awaiting_params, resume_awaiting_params

        canonical = resolve_executable_connector_plan(task_state)
        if canonical is not None and (canonical.invoke_action or canonical.integration):
            if is_awaiting_params(task_state):
                resumed, _ledger, patch = resume_awaiting_params(message, task_state)
                if patch:
                    task_state.update(patch)
                    task_state["__resume_state_patch"] = patch
                if resumed is not None:
                    merged_args = dict(canonical.args)
                    for key, value in dict(resumed.args or {}).items():
                        if value and not merged_args.get(key):
                            merged_args[key] = value
                    canonical = ConnectorActionPlan(
                        tool_name=canonical.tool_name,
                        invoke_action=canonical.invoke_action,
                        integration=canonical.integration,
                        kind=canonical.kind,
                        label=canonical.label,
                        args=merged_args,
                        requires_approval=canonical.requires_approval,
                        approval_reason=canonical.approval_reason,
                        destructive=canonical.destructive,
                        inferred_fields=canonical.inferred_fields,
                        inference_sources=canonical.inference_sources,
                    )
            return self._sanitize_plan_message_bodies(canonical)

        # Wave 1: structured ReAct tool_calls win over NL phrase matching — but never
        # override a frozen approval card already staged in pending_task.
        if (
            structured_plan is not None
            and structured_plan.invoke_action
            and not (
                isinstance(pending, dict)
                and pending.get("type") == "connector_action"
                and pending_confirmed
            )
        ):
            return structured_plan

        if isinstance(pending, dict) and pending.get("type") == "connector_action":
            if pending_confirmed:
                from app.services.approval_action_binding import plan_from_approved_params

                raw_params = pending.get("params")
                if isinstance(raw_params, dict):
                    approved = plan_from_approved_params(
                        raw_params,
                        registry=self._registry,
                    )
                    if approved is not None:
                        approved = apply_ledger_to_plan(approved, task_state)
                        return self._sanitize_plan_message_bodies(approved)
            # Module B — generic multi-turn resume (all connectors, not Slack-only).
            if is_awaiting_params(task_state):
                resumed, _ledger, patch = resume_awaiting_params(message, task_state)
                # Always merge live ledger + advanced pending_task.args into the
                # caller's task_state. process_turn must persist this even when
                # execution is later blocked (disconnected connector).
                if patch:
                    task_state.update(patch)
                    task_state["__resume_state_patch"] = patch
                if resumed is not None:
                    tool_name = resumed.tool_name or ""
                    if tool_name and self._registry.get_spec(tool_name):
                        return self._sanitize_plan_message_bodies(resumed)
                    # Allow resume even when static tool registry lacks a name
                    # (catalog invoke_action is authoritative).
                    if resumed.invoke_action:
                        return self._sanitize_plan_message_bodies(resumed)
            raw_params = pending.get("params")
            if isinstance(raw_params, dict):
                params = dict(raw_params)
            else:
                clarified = task_state.get("clarified_params")
                params = dict(clarified) if isinstance(clarified, dict) else {}
            tool_name = str(params.get("tool_name") or "")
            spec = self._registry.get_spec(tool_name)
            if not spec:
                return None
            # STA-305 — restore inferred_fields / inference_sources via plan_from_dict.
            if not params.get("invoke_action"):
                params["invoke_action"] = spec.invoke_action
            if not params.get("integration"):
                params["integration"] = spec.integration
            if not params.get("label"):
                params["label"] = tool_name
            plan = self.plan_from_dict(params)
            if plan:
                plan = apply_ledger_to_plan(plan, task_state)
            return self._sanitize_plan_message_bodies(plan) if plan else None

        mapper = get_chat_action_mapper()
        match = mapper.match_segment(message, connected_integrations=connected_integrations)
        if match:
            kind = match.entry.kind
            tool_name = self._prefer_static_tool_name(
                match.entry.registry_key,
                match.entry.connector_id,
            ) or match.tool_name
            plan = ConnectorActionPlan(
                tool_name=tool_name,
                invoke_action=match.entry.registry_key,
                integration=match.entry.connector_id,
                kind=kind,
                label=match.entry.display_name,
                args=match.args,
                destructive=match.entry.destructive,
            )
            # Unprompted cross-turn: bind email/channel/etc. from ledger.
            return apply_ledger_to_plan(plan, task_state)

        connected = {c.lower() for c in connected_integrations}
        registered = set(list_registered_actions())
        best: tuple[int, ConnectorActionPlan] | None = None
        for tool_name in self._registry.list_tool_names():
            spec = self._registry.get_spec(tool_name)
            if not spec or spec.always_available or spec.name.startswith("assistant_"):
                continue
            if spec.integration not in connected:
                continue
            score = self._score_tool(message, spec)
            if score <= 0:
                continue
            args = self._extract_args(message, spec)
            if args is None:
                continue
            invoke_action = spec.invoke_action
            if spec.name == "salesforce_update_record":
                invoke_action = self._registry.resolve_invoke_action(spec, args)
            if invoke_action not in registered:
                continue
            kind, destructive = self._catalog_metadata(invoke_action, spec.integration)
            label = self._human_label(spec, args)
            plan = ConnectorActionPlan(
                tool_name=spec.name,
                invoke_action=invoke_action,
                integration=spec.integration,
                kind=kind,
                label=label,
                args=args,
                destructive=destructive,
            )
            if best is None or score > best[0]:
                best = (score, plan)
        if best is None:
            return None
        return apply_ledger_to_plan(best[1], task_state)

    def plan_fallback_segment(
        self,
        segment: str,
        *,
        connected_integrations: list[str],
    ) -> ConnectorActionPlan | None:
        """Best-effort single-segment plan when strict NL matching fails."""
        match = get_chat_action_mapper().match_segment(segment, connected_integrations=connected_integrations)
        if match:
            tool_name = self._prefer_static_tool_name(
                match.entry.registry_key,
                match.entry.connector_id,
            ) or match.tool_name
            return ConnectorActionPlan(
                tool_name=tool_name,
                invoke_action=match.entry.registry_key,
                integration=match.entry.connector_id,
                kind=match.entry.kind,
                label=match.entry.display_name,
                args=match.args,
                destructive=match.entry.destructive,
            )
        connected = {c.lower() for c in connected_integrations}
        text = segment.strip()
        lowered = text.lower()
        query = self._search_query(text) or text[:120]

        if ("hubspot" in lowered or "crm" in lowered) and "hubspot" in connected:
            spec = self._registry.get_spec("hubspot_search_contacts")
            if spec and "hubspot.contacts.search" in set(list_registered_actions()):
                if HUBSPOT_LIST_CONTACTS.search(text):
                    args = {"list_all": True, "limit": 10}
                    label = "List HubSpot contacts"
                else:
                    args = {"query": query, "limit": 10}
                    label = f"Search HubSpot for “{query[:60]}”"
                return ConnectorActionPlan(
                    tool_name="hubspot_search_contacts",
                    invoke_action="hubspot.contacts.search",
                    integration="hubspot",
                    kind="read",
                    label=label,
                    args=args,
                )
        if "salesforce" in lowered and "salesforce" in connected:
            args = self._extract_args(text, self._registry.get_spec("salesforce_query"))
            if args:
                return ConnectorActionPlan(
                    tool_name="salesforce_query",
                    invoke_action="salesforce.query",
                    integration="salesforce",
                    kind="read",
                    label="Query Salesforce",
                    args=args,
                )
        if "slack" in lowered and "slack" in connected:
            spec = self._registry.get_spec("slack_send_message")
            if spec:
                args = self._extract_args(text, spec)
                if args:
                    kind, destructive = self._catalog_metadata(spec.invoke_action, spec.integration)
                    return ConnectorActionPlan(
                        tool_name=spec.name,
                        invoke_action=spec.invoke_action,
                        integration=spec.integration,
                        kind=kind,
                        label=self._human_label(spec, args),
                        args=args,
                        destructive=destructive,
                    )
        if "zendesk" in lowered and "zendesk" in connected:
            spec = self._registry.get_spec("zendesk_get_ticket")
            if spec:
                args = self._extract_args(text, spec)
                if args:
                    return ConnectorActionPlan(
                        tool_name=spec.name,
                        invoke_action=spec.invoke_action,
                        integration=spec.integration,
                        kind="read",
                        label=f"Get Zendesk ticket #{args.get('ticket_id')}",
                        args=args,
                    )
        return None

    @staticmethod
    def plan_to_dict(plan: ConnectorActionPlan) -> dict[str, Any]:
        from app.services.approval_action_binding import bind_plan_dict

        payload = {
            "tool_name": plan.tool_name,
            "invoke_action": plan.invoke_action,
            "integration": plan.integration,
            "kind": plan.kind,
            "label": plan.label,
            "args": dict(plan.args),
            "requires_approval": plan.requires_approval,
            "approval_reason": plan.approval_reason,
            "destructive": plan.destructive,
            "inferred_fields": list(plan.inferred_fields),
            "inference_sources": dict(plan.inference_sources),
        }
        return bind_plan_dict(payload)

    @staticmethod
    def plan_from_dict(payload: dict[str, Any]) -> ConnectorActionPlan:
        inferred = payload.get("inferred_fields") or []
        raw_args = safe_normalize_stored_dict(payload, key="args")
        return ConnectorActionPlan(
            tool_name=str(payload.get("tool_name") or ""),
            invoke_action=str(payload.get("invoke_action") or ""),
            integration=str(payload.get("integration") or ""),
            kind=str(payload.get("kind") or "write"),
            label=str(payload.get("label") or ""),
            args=raw_args,
            requires_approval=bool(payload.get("requires_approval")),
            approval_reason=payload.get("approval_reason"),
            destructive=bool(payload.get("destructive")),
            inferred_fields=tuple(str(item) for item in inferred),
            inference_sources=safe_normalize_stored_dict(payload, key="inference_sources"),
        )

    # Free-text write args that can inherit a leaked scope banner from task text.
    _FREE_TEXT_ARG_KEYS = (
        "message",
        "text",
        "body",
        "description",
        "content",
        "note",
        "html_body",
        "comment",
        "subject",
    )

    @classmethod
    def _sanitize_plan_message_bodies(cls, plan: ConnectorActionPlan) -> ConnectorActionPlan:
        """Strip scope banners from staged free-text write args (Slack and other connectors)."""
        from app.services.chat_message_normalize import strip_assistant_scope_prefix

        args = dict(plan.args or {})
        dirty = False
        for key in cls._FREE_TEXT_ARG_KEYS:
            raw = args.get(key)
            if not isinstance(raw, str) or not raw.strip():
                continue
            cleaned = strip_assistant_scope_prefix(raw)
            if cleaned != raw:
                args[key] = cleaned
                dirty = True
        if not dirty:
            return plan
        return replace(plan, args=args)

    async def process_turn(
        self,
        *,
        org_id: str,
        user_id: str,
        conversation_id: str,
        message: str,
        classification: dict[str, Any],
        task_state: dict[str, Any],
        connected_integrations: list[str],
        client: Any,
        environment_name: str = "production",
        structured_plan: ConnectorActionPlan | None = None,
        pending_reply_intent: str | None = None,
    ) -> dict[str, Any] | None:
        from app.services.chat_message_normalize import strip_assistant_scope_prefix
        from app.services.parameter_ledger import (
            get_ledger,
            ingest_message_slots,
            is_awaiting_params,
            ledger_patch,
        )
        from app.services.pending_reply_classifier import (
            build_pending_snapshot,
            classify_pending_reply,
            format_ambiguous_clarify,
            format_pending_meta_answer,
            format_unrelated_hold_prompt,
        )

        # Scope banners belong in the system prompt, not connector task text.
        message = strip_assistant_scope_prefix(message)
        # Module B — write-on-mention into the conversation-scoped ledger.
        turn_index = len(list((task_state or {}).get("recent_user_messages") or [])) + 1
        ledger = ingest_message_slots(
            message,
            turn_index=turn_index,
            ledger=get_ledger(task_state),
        )
        task_state = {**(task_state or {}), **ledger_patch(ledger)}
        try:
            await self._state.update_task_state(
                conversation_id,
                org_id,
                {
                    **ledger_patch(ledger),
                    "recent_user_messages": [message],
                },
                client=client,
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("parameter ledger ingest persist skipped: %s", exc)

        from app.services.canonical_cognitive_resolution import resolution_already_applied
        from app.services.cognitive_resolution_pipeline import run_cognitive_resolution
        from app.services.resolution_trace_service import attach_resolution_trace

        if resolution_already_applied(task_state, message):
            logger.debug("process_turn_skipped_duplicate_cognitive_resolution")
        else:
            cognitive_resolution = await run_cognitive_resolution(
                message=message,
                task_state=task_state,
                tenant_id=org_id,
                user_id=user_id,
                client=client,
                settings=self.settings,
                conversation_id=conversation_id,
                connected_integrations=connected_integrations,
            )
            task_state = attach_resolution_trace(task_state, cognitive_resolution.trace)
            task_state["cognitive_resolution_message"] = (message or "").strip()

        # Shared 7-way intents when caller did not already dispatch (direct process_turn).
        intent = pending_reply_intent or (task_state or {}).get("last_pending_reply_intent")
        if is_awaiting_params(task_state) and not intent:
            intent = await classify_pending_reply(
                message,
                task_state=task_state,
                settings=self.settings,
                org_id=org_id,
                use_model=True,
            )
        snap = build_pending_snapshot(task_state)
        if intent == "meta_clarify" and is_awaiting_params(task_state):
            return {
                "stop_pipeline": True,
                "dialogue_mode": "clarifying",
                "message": format_pending_meta_answer(snap),
                "task_state": task_state,
                "pending_task": task_state.get("pending_task"),
                "workflow_status": "needs clarification",
                "pending_reply_intent": "meta_clarify",
                "awaiting_params_intent": "meta_clarify",
            }
        if intent == "unrelated" and is_awaiting_params(task_state):
            patch = {
                "pending_hold_prompt": True,
                "pending_hold_new_request": message,
                "last_pending_reply_intent": "unrelated",
            }
            try:
                await self._state.update_task_state(
                    conversation_id, org_id, patch, client=client
                )
                task_state = {**task_state, **patch}
            except Exception:  # noqa: BLE001
                task_state = {**task_state, **patch}
            hold = format_unrelated_hold_prompt(snap, new_request=message)
            message_out = hold
            try:
                from app.services.conversational_reply_service import (
                    compose_pending_social_aside,
                )

                composed = await compose_pending_social_aside(
                    message,
                    task_state=task_state,
                    sober_fallback=hold,
                    settings=self.settings,
                    org_id=org_id,
                )
                if composed:
                    message_out = composed
            except Exception:  # noqa: BLE001
                message_out = hold
            return {
                "stop_pipeline": True,
                "dialogue_mode": "clarifying",
                "message": message_out,
                "task_state": task_state,
                "pending_task": task_state.get("pending_task"),
                "pending_reply_intent": "unrelated",
            }
        if intent == "ambiguous" and is_awaiting_params(task_state):
            clarify = format_ambiguous_clarify(snap, message=message)
            message_out = clarify
            try:
                from app.services.conversational_reply_service import (
                    compose_pending_social_aside,
                )

                composed = await compose_pending_social_aside(
                    message,
                    task_state=task_state,
                    sober_fallback=clarify,
                    settings=self.settings,
                    org_id=org_id,
                )
                if composed:
                    message_out = composed
            except Exception:  # noqa: BLE001
                message_out = clarify
            return {
                "stop_pipeline": True,
                "dialogue_mode": "clarifying",
                "message": message_out,
                "task_state": task_state,
                "pending_task": task_state.get("pending_task"),
                "pending_reply_intent": "ambiguous",
                "block_fabrication": True,
            }
        # reject while awaiting_params — honor cancel (previously ignored).
        if intent == "reject" and is_awaiting_params(task_state):
            try:
                await self._state.update_task_state(
                    conversation_id,
                    org_id,
                    {"pending_task": None, "pending_hold_prompt": False},
                    client=client,
                )
            except Exception:  # noqa: BLE001
                pass
            from app.services.gravitre_voice import format_operator_message

            return {
                "stop_pipeline": True,
                "dialogue_mode": "answer",
                "message": format_operator_message("pending_plan_cancelled"),
                "task_state": await self._state.get_task_state(
                    conversation_id, org_id, client=client
                ),
                "pending_reply_intent": "reject",
            }

        # Post-action inline preview — live vendor read from session entity (no new write path).
        preview_turn = await self._try_inline_preview_turn(
            org_id=org_id,
            user_id=user_id,
            conversation_id=conversation_id,
            message=message,
            task_state=task_state,
            client=client,
            classification=classification,
            environment_name=environment_name,
        )
        if preview_turn is not None:
            return preview_turn

        business_turn = None
        if not (task_state or {}).get("analytics_traffic_short_circuited"):
            from app.services.analytics_traffic_overview_service import try_analytics_traffic_overview_turn

            business_turn = await try_analytics_traffic_overview_turn(
                message=message,
                org_id=org_id,
                client=client,
                settings=self.settings,
                connected_integrations=connected_integrations,
                task_state=task_state,
            )
        if business_turn and business_turn.get("stop_pipeline"):
            patch = business_turn.get("task_state")
            if isinstance(patch, dict) and conversation_id:
                try:
                    await self._state.update_task_state(
                        conversation_id,
                        org_id,
                        patch,
                        client=client,
                    )
                    business_turn["task_state"] = await self._state.get_task_state(
                        conversation_id, org_id, client=client
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("analytics_traffic_overview_state_persist_failed: %s", exc)
            return business_turn

        if structured_plan is None and not self.is_connector_intent(message, task_state):
            return None

        from app.services.connector_marketing_intent import hubspot_email_campaign_catalog_gap

        marketing_gap = hubspot_email_campaign_catalog_gap(message)
        if marketing_gap:
            return {
                "stop_pipeline": True,
                "dialogue_mode": "answer",
                "message": marketing_gap,
                "task_state": task_state,
                "workflow_status": "catalog_gap",
            }

        connected_integrations = self._live_connected_integrations(
            client,
            org_id,
            environment_name=environment_name,
        )

        plan = self.plan_action(
            message,
            connected_integrations=connected_integrations,
            task_state=task_state,
            structured_plan=structured_plan,
        )
        # Fix 1 — persist resume advancement (pending_task.args + ledger) every turn.
        # Must happen before blocked-connector early returns, or args stall forever.
        resume_patch = (task_state or {}).pop("__resume_state_patch", None)
        if isinstance(resume_patch, dict) and resume_patch:
            try:
                await self._state.update_task_state(
                    conversation_id,
                    org_id,
                    resume_patch,
                    client=client,
                )
                task_state = {**(task_state or {}), **resume_patch}
            except Exception as exc:  # noqa: BLE001
                logger.warning("awaiting_params resume persist failed: %s", exc)
                task_state = {**(task_state or {}), **resume_patch}
        # Module B Phase 2 — schema-constrained extraction (FAST tier) for write plans.
        if plan is not None and structured_plan is None:
            try:
                from app.services.schema_param_extractor import enrich_plan_args_from_schema

                plan, extract_patch = await enrich_plan_args_from_schema(
                    plan,
                    message,
                    task_state=task_state,
                    settings=self.settings,
                    org_id=org_id,
                    use_model=True,
                )
                if extract_patch:
                    task_state = {**(task_state or {}), **extract_patch}
                    await self._state.update_task_state(
                        conversation_id,
                        org_id,
                        extract_patch,
                        client=client,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.debug("schema param extract skipped: %s", exc)
        if plan is not None:
            plan = self._sanitize_plan_message_bodies(plan)
        # Wave 6–7 claim 4 — omit-name "create a contact list" must reach the Apollo
        # auto-plan producer (inferred_fields → assumption_notes). plan_action otherwise
        # shadows it with apollo.lists.list / contacts.create when lists.create cannot
        # extract a name from the message.
        # Also applies when ReAct supplied a structured *read* plan (lists.list): that
        # used to skip this guard via ``structured_plan is None`` and dead-end creates
        # that said "plan the steps before executing" into a list/read fallback.
        if (
            plan is not None
            and LIST_CREATE_INTENT.search(message)
            and str(plan.integration or "").lower() == "apollo"
            and "lists.create" not in str(plan.invoke_action or "").lower()
        ):
            plan = None
        if not plan:
            if self.is_connector_intent(message, task_state):
                integration = self._detect_integration(message)
                if integration:
                    availability = find_integration_availability(
                        client,
                        org_id,
                        integration,
                        self.settings,
                        environment_name=environment_name,
                        force_live=True,
                        action_key="hubspot.contacts.search"
                        if integration == "hubspot" and "contact" in message.lower()
                        else None,
                    )
                    if availability is not None and not availability.get("execution_available"):
                        from app.services.execution_envelope import format_operator_response

                        intent = self._infer_intent_summary(message)
                        blocking = format_connector_blocking_message(
                            integration,
                            availability,
                            action_key="hubspot.contacts.search"
                            if integration == "hubspot" and "contact" in message.lower()
                            else None,
                        )
                        return {
                            "stop_pipeline": True,
                            "dialogue_mode": "answer",
                            "message": format_operator_response(
                                intent=intent,
                                status="blocked — connector not ready",
                                missing_connector=integration.replace("_", " ").title(),
                                result=blocking,
                                next_step=blocking,
                            ),
                            "task_state": task_state,
                        }
                unresolved = self._build_unresolved_turn(
                    message=message,
                    integration=integration,
                    connected_integrations=connected_integrations,
                    client=client,
                    org_id=org_id,
                    environment_name=environment_name,
                    task_state=task_state,
                )
                # STA-305 — auto-plan confirm must durable-persist pending_task (params),
                # same as ReAct materialize / governed write confirm.
                if unresolved and unresolved.pop("persist_pending_task", False):
                    pending = (unresolved.get("task_state") or {}).get("pending_task")
                    if pending:
                        await self._state.update_task_state(
                            conversation_id,
                            org_id,
                            {"pending_task": pending},
                            client=client,
                        )
                        unresolved["task_state"] = await self._state.get_task_state(
                            conversation_id, org_id, client=client
                        )
                        unresolved["pending_task"] = (
                            unresolved["task_state"] or {}
                        ).get("pending_task")
                return unresolved
            return None

        availability = {}
        blocked = self._verify_plan_executable(
            client,
            org_id,
            plan,
            environment_name=environment_name,
            facts=availability,
        )
        if blocked:
            # Module A + D: terminal blocked write still fans out (Runs/Notify/Audit/Learning)
            # and uses voice SoT — do not soft-return outside finalize_execution_outcome.
            from app.services.gravitre_voice import format_operator_message

            voiced = format_operator_message(
                "connector_connect_to_run",
                integration=plan.integration,
                confidence_register="blocked",
            )
            # Prefer connect house phrase when the blocker is missing connector;
            # otherwise keep availability detail inside blocked register.
            if "connect" in blocked.lower() and "connector" in blocked.lower():
                message = voiced
            else:
                message = format_operator_message(
                    "blocked",
                    blocker=blocked[:400],
                    next_action=f"Connect {plan.integration} at /connectors, then retry.",
                )
            failed = ExecutionResult(
                success=False,
                entity_type="connector",
                entity_id="",
                connector_management_url="/connectors",
                result_url=(f"/ai?c={conversation_id}" if conversation_id else "/ai"),
                title=plan.label,
                body=message,
                integration=plan.integration,
                task_label=plan.label,
                error_code="connector_not_connected",
            )
            run_id = self._finalize_connector_outcome(
                client,
                org_id=org_id,
                user_id=user_id,
                conversation_id=conversation_id,
                plan=plan,
                result=failed,
                environment_name=environment_name,
            )
            submit_execution_refused_audit(
                client,
                org_id=org_id,
                user_id=user_id,
                conversation_id=conversation_id,
                plan=plan,
                task_state=task_state,
                availability=availability,
                run_id=run_id,
                error_code=failed.error_code,
            )
            return self._turn_from_execution(failed, task_state, plan)

        from app.services.connector_action_workflows import (
            format_write_approval_message,
            missing_params_stage_patch,
            resolve_assignee_disambiguation,
            scrub_gmail_write_plan,
        )
        from app.services.connector_parameter_inference import (
            ParameterInferenceContext,
            infer_missing_parameters,
        )

        inference_context = ParameterInferenceContext(
            message=message,
            conversation_history=list((task_state or {}).get("recent_user_messages") or []),
            task_state=task_state,
            connector_session=load_connector_session(task_state),
            client=client,
            org_id=org_id,
            settings=self.settings,
            environment_name=environment_name,
        )
        plan = infer_missing_parameters(plan, inference_context)
        # STA-305 — omit-name apollo.lists.create must get MSP Prospects (or explicit
        # message name) before schema validation, or validate_connector_plan asks
        # for "list name" and never stages awaiting_confirm.
        plan = enrich_plan_inference_metadata(plan, message=message or "")
        from app.services.pack_common_intent_defaults import apply_pack_common_defaults

        plan = apply_pack_common_defaults(plan, message=message or "")
        plan = scrub_gmail_write_plan(plan)
        from app.services.recipient_resolution import (
            apply_resolution_to_stage,
            ground_email_recipient,
        )

        plan, recipient_lookup = await ground_email_recipient(
            plan,
            message,
            task_state,
            org_id=org_id,
            client=client,
            settings=self.settings,
            connected_integrations=connected_integrations,
            user_id=user_id,
            conversation_id=conversation_id,
        )
        staged_missing = apply_resolution_to_stage(
            missing_params_stage_patch(plan, message, task_state=task_state),
            recipient_lookup,
        )
        if staged_missing:
            # Module B — stage awaiting_params on the shared ledger so the next
            # turn resumes for any connector (not Slack-only). Shared with
            # unified-turn live + ReAct write staging (dual-path SoT).
            clarification, stage_patch = staged_missing
            try:
                await self._state.update_task_state(
                    conversation_id,
                    org_id,
                    {**stage_patch, "recent_user_messages": [message]},
                    client=client,
                )
                task_state = await self._state.get_task_state(
                    conversation_id, org_id, client=client
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("awaiting_params stage persist failed: %s", exc)
                task_state = {**(task_state or {}), **stage_patch}
            return {
                "stop_pipeline": True,
                "dialogue_mode": clarification.dialogue_mode,
                "message": clarification.message,
                "task_state": task_state,
                "pending_task": (task_state or {}).get("pending_task"),
                "workflow_status": clarification.status,
            }

        assignee_check = await resolve_assignee_disambiguation(
            client=client,
            org_id=org_id,
            plan=plan,
            settings=self.settings,
            environment_name=environment_name,
        )
        if assignee_check:
            if assignee_check.updated_plan is not None:
                plan = assignee_check.updated_plan
            elif assignee_check.candidates:
                return {
                    "stop_pipeline": True,
                    "dialogue_mode": assignee_check.dialogue_mode,
                    "message": assignee_check.message,
                    "task_state": task_state,
                    "workflow_status": assignee_check.status,
                }

        risk = await self._evaluate_risk(org_id, user_id, plan, classification)
        hitl = self._resolve_hitl_decision(client, org_id=org_id, user_id=user_id, plan=plan)
        approval_reason = risk.get("approval_reason") or (
            hitl.reason if hitl.requires_approval else None
        )
        plan = replace(
            plan,
            requires_approval=bool(
                risk.get("requires_approval")
                or hitl.requires_approval
                or plan.destructive
            ),
            approval_reason=approval_reason,
        )

        pending_params = {
            **self.plan_to_dict(plan),
            "status": "awaiting_confirm",
            "hitl_action_kind": hitl.action_kind,
            "hitl_policy_id": hitl.matched_policy_id,
            # Explainable pre-action fields (Mode A / Rank 3) — from RiskApprovalEvaluator.
            "estimated_impact": risk.get("estimated_impact")
            or ("medium" if plan.kind == "write" else "low"),
            "risk_level": risk.get("risk_level")
            or ("high" if plan.destructive else "low"),
            "conversation_id": conversation_id,
        }

        if DECLINE_PATTERN.match(message.strip()):
            await self._state.update_task_state(
                conversation_id,
                org_id,
                {"pending_task": None, "clarified_params": {}},
            )
            return {
                "stop_pipeline": True,
                "dialogue_mode": "answer",
                "message": "Cancelled — I won't run that connector action. Tell me if you'd like something else.",
                "task_state": await self._state.get_task_state(conversation_id, org_id, client=client),
            }

        awaiting = (task_state.get("pending_task") or {}).get("status") == "awaiting_confirm"
        from app.services.spoken_write_approval import (
            classify_spoken_write_approval,
            format_spoken_hold_commit,
        )

        spoken = classify_spoken_write_approval(
            message,
            task_state=task_state,
            expected_org_id=org_id,
            expected_actor_id=user_id,
            expected_conversation_id=conversation_id,
        )
        if spoken.decision == "hold_commit":
            return {
                "stop_pipeline": True,
                "dialogue_mode": "clarifying",
                "message": format_spoken_hold_commit(
                    pending_action_id=spoken.pending_action_id
                ),
                "task_state": await self._state.get_task_state(
                    conversation_id, org_id, client=client
                ),
                "pending_reply_intent": "hold_commit",
                "spoken_write_decision": "hold_commit",
                "provider_invoked": False,
            }
        if awaiting and spoken.decision == "clarify":
            from app.services.spoken_write_approval import format_spoken_clarify

            return {
                "stop_pipeline": True,
                "dialogue_mode": "clarifying",
                "message": format_spoken_clarify(),
                "task_state": await self._state.get_task_state(
                    conversation_id, org_id, client=client
                ),
                "spoken_write_decision": "clarify",
                "provider_invoked": False,
            }
        if awaiting and spoken.decision == "stale":
            from app.services.spoken_write_approval import (
                format_spoken_stale,
                format_spoken_unauthorized,
            )

            body = (
                format_spoken_unauthorized()
                if spoken.reason in {"foreign_org", "foreign_actor", "foreign_conversation"}
                else format_spoken_stale(reason=spoken.reason)
            )
            return {
                "stop_pipeline": True,
                "dialogue_mode": "answer",
                "message": body,
                "task_state": await self._state.get_task_state(
                    conversation_id, org_id, client=client
                ),
                "spoken_write_decision": spoken.reason,
                "provider_invoked": False,
            }
        confirmed = spoken.invoke_allowed or (
            awaiting
            and spoken.decision == "confirm"
            and (
                CONFIRM_PATTERN.match(message.strip())
                or message.strip().lower() in {"confirm", "run", "execute"}
            )
        )
        user_can_approve = self._user_can_approve_writes(
            client, org_id, user_id, plan=plan, hitl=hitl
        )

        if confirmed and plan.requires_approval:
            if not user_can_approve:
                return {
                    "stop_pipeline": True,
                    "dialogue_mode": "awaiting_approval",
                    "message": "Your request will be sent for approval.",
                    "task_state": task_state,
                    "pending_task": (task_state or {}).get("pending_task"),
                }
            plan = scrub_gmail_write_plan(plan)
            blocked = missing_params_stage_patch(plan, message, task_state=task_state)
            if blocked:
                clarification, stage_patch = blocked
                await self._state.update_task_state(
                    conversation_id,
                    org_id,
                    {**stage_patch, "recent_user_messages": [message]},
                    client=client,
                )
                refreshed = await self._state.get_task_state(
                    conversation_id, org_id, client=client
                )
                return {
                    "stop_pipeline": True,
                    "dialogue_mode": clarification.dialogue_mode or "clarify",
                    "message": clarification.message,
                    "task_state": refreshed,
                    "pending_task": (refreshed or {}).get("pending_task"),
                    "workflow_status": clarification.status,
                }
            from app.services.execution_dispatch import resolve_executable_connector_plan

            canonical_exec = resolve_executable_connector_plan(task_state)
            if canonical_exec is not None and canonical_exec.invoke_action:
                plan = canonical_exec
            staged_params = (task_state.get("pending_task") or {}).get("params")
            pending_params = (
                staged_params
                if isinstance(staged_params, dict) and staged_params.get("invoke_action")
                else self.plan_to_dict(plan)
            )
            execute_started = time.perf_counter()
            execution = await self.execute_plan(
                org_id=org_id,
                user_id=user_id,
                conversation_id=conversation_id,
                plan=plan,
                client=client,
                classification=classification,
                environment_name=environment_name,
                approved_params=pending_params if isinstance(pending_params, dict) else None,
            )
            execute_plan_ms = int((time.perf_counter() - execute_started) * 1000)
            try:
                structured = dict(execution.structured or {})
                structured["latency_budget"] = {
                    "execute_plan_ms": execute_plan_ms,
                    "includes": "provider_invoke_and_required_verification",
                }
                execution = replace(execution, structured=structured)
                logger.info(
                    "spoken_write_latency_budget org_id=%s conversation_id=%s execute_plan_ms=%s",
                    org_id,
                    conversation_id,
                    execute_plan_ms,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "spoken_write_latency_budget_skipped org_id=%s conversation_id=%s error=%s",
                    org_id,
                    conversation_id,
                    exc,
                )
            self._promote_confirmed_workspace_memory(
                client,
                org_id=org_id,
                conversation_id=conversation_id,
                task_state=task_state,
                plan=plan,
                execution=execution,
            )
            refreshed = await self._state.get_task_state(conversation_id, org_id, client=client)
            return self._turn_from_execution(execution, refreshed, plan)

        if not plan.requires_approval:
            execution = await self.execute_plan(
                org_id=org_id,
                user_id=user_id,
                conversation_id=conversation_id,
                plan=plan,
                client=client,
                classification=classification,
                environment_name=environment_name,
            )
            refreshed = await self._state.get_task_state(conversation_id, org_id, client=client)
            return self._turn_from_execution(execution, refreshed, plan)

        # A fresh user instruction is a fresh logical action, even when it uses the
        # same connector capability as a prior successful write. Replay protection
        # belongs to the frozen pending action / execution claim below, not to the
        # connector action name. Blocking here by invoke_action made legitimate
        # follow-ups such as "send another email" look like accidental retries.
        pending_status = "awaiting_confirm" if user_can_approve else "awaiting_admin_approval"
        pending_params = {**pending_params, "status": pending_status}
        approval_id: str | None = None
        if not user_can_approve:
            approval_id = self._queue_chat_write_for_admins(
                client,
                org_id=org_id,
                user_id=user_id,
                conversation_id=conversation_id,
                plan=plan,
                pending_params=pending_params,
                hitl=hitl,
            )
            if approval_id:
                pending_params = {**pending_params, "approval_id": approval_id}
        proposal = stamp_pending_write_binding(
            {
                "type": "connector_action",
                "status": pending_status,
                "actor_id": user_id,
                "params": pending_params,
            },
            org_id=org_id,
            actor_id=user_id,
            conversation_id=conversation_id,
            invoke_action=plan.invoke_action,
        )
        await self._state.update_task_state(
            conversation_id,
            org_id,
            {
                "clarified_params": pending_params,
                "pending_task": proposal,
                "recent_user_messages": [message],
                **self._session_updates_for_pending(task_state, plan),
            },
        )
        # Phase 2: promote confirmed ledger slots to durable store.
        try:
            from app.services.cross_conversation_ledger_memory import (
                promote_confirmed_ledger_slots,
            )

            promote_confirmed_ledger_slots(
                client,
                org_id=org_id,
                conversation_id=conversation_id,
                task_state=task_state,
            )
        except Exception:  # noqa: BLE001
            pass
        refreshed = await self._state.get_task_state(conversation_id, org_id, client=client)
        if user_can_approve:
            from app.services.recipient_resolution import approval_notice

            approval_message = format_write_approval_message(
                plan, grace_prefix=approval_notice(recipient_lookup)
            )
            # Prefer in-chat Approve button over "reply yes" for admins.
            approval_message = approval_message.replace(
                "Reply **yes** to proceed, or tell me what to change.",
                "Approve below to proceed, or tell me what to change.",
            ).replace(
                "Reply **yes** to create it, or tell me what to change "
                "(name, modality, or follow-up criteria to populate it).",
                "Approve below to create it, or tell me what to change "
                "(name, modality, or follow-up criteria to populate it).",
            )
            dialogue_mode = "confirm"
        else:
            approval_message = (
                f"I've prepared **{plan.label or plan.invoke_action}** in "
                f"{(plan.integration or 'the connected app').replace('_', ' ').title()}. "
                "Your request will be sent for approval."
            )
            dialogue_mode = "awaiting_approval"
        return {
            "stop_pipeline": True,
            "dialogue_mode": dialogue_mode,
            "message": approval_message,
            "task_state": refreshed,
            "pending_task": {
                "type": "connector_action",
                "status": pending_status,
                "params": pending_params,
                # C04 a1: the client names this proposal when it approves it.
                "id": proposal["id"],
                "expires_at": proposal["expires_at"],
            },
            "approval_id": approval_id,
        }

    async def execute_confirmed_task(
        self,
        *,
        org_id: str,
        user_id: str,
        conversation_id: str,
        client: Any,
        classification: dict[str, Any] | None = None,
        environment_name: str = "production",
        expected_pending_id: str | None = None,
    ) -> ExecutionResult:
        task_state = await self._state.get_task_state(conversation_id, org_id, client=client)
        pending = task_state.get("pending_task") or {}
        from app.services.spoken_write_approval import (
            CONFIRM_TARGET_REFUSAL_MESSAGES,
            confirm_target_refusal,
        )

        # C04 a1: the route authorized one proposal; if another replaced it (or
        # it expired) since, nothing runs.
        refusal = confirm_target_refusal(pending, expected_pending_id)
        if refusal:
            return ExecutionResult(
                success=False,
                entity_type="conversation",
                entity_id=conversation_id,
                result_url="/ai",
                title="Approval out of date",
                body=CONFIRM_TARGET_REFUSAL_MESSAGES[refusal],
                error_code=refusal,
            )
        if str(pending.get("type") or "") != "connector_action":
            return ExecutionResult(
                success=False,
                entity_type="conversation",
                entity_id=conversation_id,
                result_url="/ai",
                title="No connector task",
                body="No pending connector action to execute.",
            )
        params = pending.get("params") if isinstance(pending.get("params"), dict) else {}
        from app.services.approval_action_binding import (
            ApprovalActionMismatchError,
            MismatchAuditContext,
            assert_plan_matches_binding,
            format_approval_mismatch_message,
            plan_from_approved_params,
        )
        from app.services.execution_dispatch import resolve_executable_connector_plan

        canonical_exec = resolve_executable_connector_plan(task_state)
        audit = MismatchAuditContext(
            client=client,
            org_id=org_id,
            actor_id=user_id,
            conversation_id=conversation_id,
        )
        try:
            if canonical_exec is not None and canonical_exec.invoke_action:
                assert_plan_matches_binding(
                    canonical_exec,
                    params,
                    registry=self._registry,
                    audit=audit,
                )
                plan = canonical_exec
            else:
                plan = plan_from_approved_params(
                    params,
                    registry=self._registry,
                    audit=audit,
                )
        except ApprovalActionMismatchError as exc:
            return ExecutionResult(
                success=False,
                entity_type="connector",
                entity_id="",
                connector_management_url="/connectors",
                title="Approval mismatch",
                body=format_approval_mismatch_message(exc),
                error_code=ApprovalActionMismatchError.code,
            )
        if not plan:
            plan = self.plan_action("", connected_integrations=[], task_state=task_state)
        if not plan:
            return ExecutionResult(
                success=False,
                entity_type="connector",
                entity_id="",
                connector_management_url="/connectors",
                title="Task not ready",
                body="Missing connector action details.",
            )
        from app.services.connector_action_workflows import (
            missing_params_stage_patch,
            scrub_gmail_write_plan,
        )

        # Final safety net: never execute a Gmail write with framing-residue subject/body.
        plan = scrub_gmail_write_plan(plan)
        blocked = missing_params_stage_patch(plan, "", task_state=task_state)
        if blocked:
            clarification, stage_patch = blocked
            await self._state.update_task_state(
                conversation_id,
                org_id,
                stage_patch,
                client=client,
            )
            return ExecutionResult(
                success=False,
                entity_type="connector",
                entity_id=str(plan.integration or ""),
                connector_management_url="/connectors",
                title="Need a few details",
                body=(clarification.message or "").strip()
                or "I still need valid subject/body before I can send that email.",
            )
        return await self.execute_plan(
            org_id=org_id,
            user_id=user_id,
            conversation_id=conversation_id,
            plan=plan,
            client=client,
            classification=classification or {},
            environment_name=environment_name,
            approved_params=params if params else None,
        )

    async def _persist_recent_connector_invocation(
        self,
        *,
        conversation_id: str,
        org_id: str,
        plan: ConnectorActionPlan,
        result: ExecutionResult,
        client: Any | None = None,
    ) -> None:
        """Record that this vendor action ran, including validation_error terminals."""
        if not conversation_id or not org_id:
            return
        from app.services.action_availability_honesty import invocations_state_patch

        vendor = str(plan.integration or "").strip().lower()
        action = str(plan.invoke_action or "").strip().lower()
        if not vendor and "." in action:
            vendor = action.split(".", 1)[0]
        if not vendor:
            return
        patch = invocations_state_patch(
            [
                {
                    "vendor": vendor,
                    "action": action or vendor,
                    "error_code": str(getattr(result, "error_code", "") or ""),
                }
            ]
        )
        if not patch:
            return
        try:
            await self._state.update_task_state(
                conversation_id, org_id, patch, client=client
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug(
                "persist_recent_connector_invocation failed conversation_id=%s error=%s",
                conversation_id,
                exc,
            )

    @in_its_environment
    async def execute_plan(self, **kwargs: Any) -> ExecutionResult:
        """Execute a plan under a declared write authority (see write_authority).

        A confirmed write (``approved_params``) is a person's approval; otherwise
        the HITL policy decided no approval was needed. An outer caller that
        already declared authority (approval queue, orchestration) keeps it.
        """
        from app.services.write_authority import current_write_authority, write_authority

        plan = kwargs.get("plan")
        if isinstance(plan, ConnectorActionPlan) and plan.kind != "write" and plan.invoke_action:
            from app.services.outcome_verification import is_write_action

            # The catalog labels some mutating actions "advanced". Every write
            # guard below (idempotency claim, attempt budget, cancellation
            # shield, verification, effect record) keys on kind == "write".
            if is_write_action(plan.invoke_action):
                kwargs["plan"] = replace(plan, kind="write")
        if current_write_authority() is not None:
            return await self._execute_plan_shielded(**kwargs)
        kind = "human" if kwargs.get("approved_params") is not None else "policy"
        with write_authority(kind, f"chat:{kwargs.get('conversation_id') or ''}"):
            return await self._execute_plan_shielded(**kwargs)

    async def _execute_plan_shielded(self, **kwargs: Any) -> ExecutionResult:
        """Execute a connector plan; a WRITE finishes even if its turn is cancelled.

        A barge-in or stop cancels the turn that awaits this. Before the
        provider call, the cancelled turn stops the write (see
        ``begin_write_effect``). Once the call is under way it cannot be called
        back, so the write runs to the end and records its outcome: losing that
        record is what let a retry send the same thing twice.
        """
        plan = kwargs.get("plan")
        if getattr(plan, "kind", None) != "write":
            return await self._execute_plan(**kwargs)
        task = asyncio.ensure_future(self._execute_plan(**kwargs))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            _DETACHED_WRITES.add(task)
            task.add_done_callback(_finish_detached_write)
            raise

    async def _execute_plan(
        self,
        *,
        org_id: str,
        user_id: str,
        conversation_id: str,
        plan: ConnectorActionPlan,
        client: Any,
        classification: dict[str, Any],
        environment_name: str = "production",
        own_terminal_outcome: bool = True,
        approved_params: dict[str, Any] | None = None,
    ) -> ExecutionResult:
        """Execute a connector plan.

        When ``own_terminal_outcome`` is False (chat orchestration steps), skip
        Module A fanout here — the orchestration run owns the single terminal
        outcome so Runs/Notifications/Audit do not double-write.
        """
        queue_approval_id = str((approved_params or {}).get("_approval_queue_id") or "").strip()
        ctx = ToolContext(
            settings=self.settings,
            client=client,
            org_id=org_id,
            actor_id=user_id,
            environment_name=environment_name,
            conversation_id=conversation_id or None,
            turn_id=queue_approval_id or None,
            write_idempotency_required=bool(queue_approval_id and plan.kind == "write"),
        )
        from app.services.approval_action_binding import (
            ApprovalActionMismatchError,
            MismatchAuditContext,
            assert_plan_matches_binding,
            format_approval_mismatch_message,
        )

        pending_at_start: dict[str, Any] | None = None
        try:
            assert_plan_matches_binding(
                plan,
                approved_params or {},
                registry=self._registry,
                audit=MismatchAuditContext(
                    client=client,
                    org_id=org_id,
                    actor_id=user_id,
                    conversation_id=conversation_id,
                ),
            )
            from app.services.object_resolution import revalidate_bound_targets

            # The approved send names a file by id: it must still open for
            # the account it was found in, or nothing is sent.
            target_problem = revalidate_bound_targets(ctx, dict(plan.args or {}))
            if target_problem:
                blocked = ExecutionResult(
                    success=False,
                    entity_type="connector",
                    entity_id="",
                    connector_management_url="/connectors",
                    result_url=(f"/ai?c={conversation_id}" if conversation_id else "/ai"),
                    title=plan.label,
                    body=target_problem,
                    integration=plan.integration,
                    task_label=plan.label,
                    error_code="TARGET_REVALIDATION_FAILED",
                )
                if own_terminal_outcome:
                    self._finalize_connector_outcome(
                        client,
                        org_id=org_id,
                        user_id=user_id,
                        conversation_id=conversation_id,
                        plan=plan,
                        result=blocked,
                        environment_name=environment_name,
                    )
                return blocked
            from app.services.sync_back_policy_service import (
                evaluate_sync_back_gate,
                is_crm_sync_invoke_action,
            )

            if is_crm_sync_invoke_action(plan.invoke_action):
                org_row = (
                    client.table("organizations")
                    .select("settings")
                    .eq("id", org_id)
                    .limit(1)
                    .execute()
                    .data
                    or []
                )
                org_settings = (
                    org_row[0].get("settings")
                    if org_row and isinstance(org_row[0].get("settings"), dict)
                    else {}
                )
                dept = str(classification.get("department") or "").strip().lower() or None
                milestone = str(
                    (approved_params or {}).get("pipeline_milestone_stage_id")
                    or (approved_params or {}).get("sync_milestone_stage_id")
                    or ""
                ).strip() or None
                gate = evaluate_sync_back_gate(
                    org_settings,
                    invoke_action=plan.invoke_action,
                    department=dept,
                    explicit_milestone_stage_id=milestone,
                )
                if gate.get("defer"):
                    deferred = ExecutionResult(
                        success=False,
                        entity_type="connector",
                        entity_id="",
                        connector_management_url="/connectors",
                        result_url=(f"/ai?c={conversation_id}" if conversation_id else "/ai"),
                        title=plan.label,
                        body=str(gate.get("message") or "Sync deferred until pipeline milestone."),
                        integration=plan.integration,
                        task_label=plan.label,
                        error_code="sync_back_deferred",
                    )
                    if own_terminal_outcome:
                        self._finalize_connector_outcome(
                            client,
                            org_id=org_id,
                            user_id=user_id,
                            conversation_id=conversation_id,
                            plan=plan,
                            result=deferred,
                            environment_name=environment_name,
                        )
                    return deferred
            from app.connectors.action_catalog.f1_write_slice import is_f1_write_action
            from app.services.write_preflight import compile_write_for_context

            if is_f1_write_action(plan.invoke_action):
                raw_args = dict(plan.args or {})
                user_message = str(
                    (approved_params or {}).get("_user_message")
                    or raw_args.pop("_user_message", "")
                    or ""
                )
                from app.services.approval_action_binding import binding_from_params

                proof = compile_write_for_context(
                    ctx=ctx,
                    invoke_action=plan.invoke_action,
                    args=raw_args,
                    user_message=user_message,
                    connected_integrations=[plan.integration] if plan.integration else None,
                    # An approved write sends what the user approved; the
                    # request's original wording must not refill its fields.
                    args_approved=binding_from_params(approved_params or {}) is not None,
                )
                if not proof.ok:
                    failed = ExecutionResult(
                        success=False,
                        entity_type="connector",
                        entity_id="",
                        connector_management_url="/connectors",
                        result_url=(f"/ai?c={conversation_id}" if conversation_id else "/ai"),
                        title=plan.label,
                        body=proof.user_message() or "Write parameters could not be compiled.",
                        integration=plan.integration,
                        task_label=plan.label,
                        error_code=proof.error_class or "WRITE_COMPILE_BLOCKED",
                    )
                    if own_terminal_outcome:
                        self._finalize_connector_outcome(
                            client,
                            org_id=org_id,
                            user_id=user_id,
                            conversation_id=conversation_id,
                            plan=plan,
                            result=failed,
                            environment_name=environment_name,
                        )
                    return failed
                ctx = replace(ctx, preflight_result=proof)
                plan = replace(plan, args=dict(proof.compiled_parameters))
            prior_for_claim = await self._state.get_task_state(
                conversation_id, org_id, client=client, **({"strict": True} if queue_approval_id else {})
            )
            # The pending task as this write found it: a different draft by the
            # time the outcome lands is newer work the outcome must not overwrite.
            pending_at_start = (
                safe_normalize_stored_dict(prior_for_claim, key="pending_task") or None
            )
            if queue_approval_id:
                # A queue row may outlive its conversation draft. Never consume
                # another draft or reuse its same-action receipt as this approval.
                from app.services.approval_action_binding import digest_plan_args

                latest_params = safe_normalize_stored_dict(pending_at_start or {}, key="params")
                if (str(latest_params.get("approval_id") or "") != queue_approval_id
                        or digest_plan_args(latest_params.get("args")) != (approved_params or {}).get("bound_args_digest")
                        or (pending_at_start or {}).get("status") != "awaiting_admin_approval"):
                    return ExecutionResult(
                        success=False, entity_type="connector", entity_id="",
                        title=plan.label, body="This approval no longer matches the current draft. Nothing was sent.",
                        integration=plan.integration, error_code="APPROVAL_REVISION_STALE",
                    )
            else:
                replayed = await self._replay_existing_write_result(
                    prior_for_claim,
                    plan=plan,
                    conversation_id=conversation_id,
                    org_id=org_id,
                    user_id=user_id,
                    client=client,
                    own_terminal_outcome=own_terminal_outcome,
                    classification=classification,
                )
                if replayed is not None:
                    return replayed
            if plan.kind == "write":
                from app.services.turn_cancellation import current_turn_cancelled

                if current_turn_cancelled():
                    # Cancelled before anything was claimed or sent.
                    return ExecutionResult(
                        success=False,
                        entity_type="connector",
                        entity_id="",
                        connector_management_url="/connectors",
                        result_url=(f"/ai?c={conversation_id}" if conversation_id else "/ai"),
                        title=plan.label,
                        body="Stopped before sending. Nothing was sent.",
                        integration=plan.integration,
                        task_label=plan.label,
                        error_code="WRITE_COMMIT_INTERRUPTED",
                    )
            if plan.kind == "write":
                ctx = _bind_approved_write_connector(
                    ctx, client=client, org_id=org_id, environment_name=environment_name,
                    integration=plan.integration, args=dict(plan.args or {}), action=plan.invoke_action,
                )
            if plan.kind == "write" and own_terminal_outcome:
                claim_gate = await self._claim_write_before_invoke(
                    conversation_id,
                    org_id,
                    prior_for_claim,
                    client=client,
                    plan=plan,
                    actor_id=user_id,
                    ctx=ctx,
                )
                if claim_gate is not None:
                    return claim_gate
            # Orchestration steps never own a run, so nothing schedules their
            # source-of-record read later: prove the write before reporting it.
            verify_kw = {"verify_writes": True} if plan.kind == "write" and not own_terminal_outcome else {}
            observation = await self._registry.execute_invoke_action(
                ctx=ctx,
                invoke_action=plan.invoke_action,
                args=plan.args,
                tool_name=plan.tool_name,
                **verify_kw,
            )
        except ApprovalActionMismatchError as exc:
            failed = ExecutionResult(
                success=False,
                entity_type="connector",
                entity_id="",
                connector_management_url="/connectors",
                result_url=(f"/ai?c={conversation_id}" if conversation_id else "/ai"),
                title=plan.label,
                body=format_approval_mismatch_message(exc),
                integration=plan.integration,
                task_label=plan.label,
                error_code=ApprovalActionMismatchError.code,
            )
            if own_terminal_outcome:
                self._finalize_connector_outcome(
                    client,
                    org_id=org_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    plan=plan,
                    result=failed,
                    environment_name=environment_name,
                )
            await self._persist_recent_connector_invocation(
                conversation_id=conversation_id,
                org_id=org_id,
                plan=plan,
                result=failed,
                client=client,
            )
            return failed
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "chat connector execute failed org_id=%s action=%s error=%s",
                org_id,
                plan.invoke_action,
                exc,
            )
            uncertain = plan.kind == "write" and self._is_uncertain_write_error(exc)
            failed = ExecutionResult(
                success=False,
                entity_type="connector",
                entity_id="",
                connector_management_url="/connectors",
                result_url=(
                    f"/ai?c={conversation_id}" if conversation_id else "/ai"
                ),
                title=plan.label,
                body=self._uncertain_write_body(plan) if uncertain else str(exc),
                integration=plan.integration,
                task_label=plan.label,
                error_code="OUTCOME_UNCERTAIN" if uncertain else getattr(exc, "code", None),
            )
            if uncertain and own_terminal_outcome:
                from app.services.action_lifecycle import persist_uncertain_outcome_patch

                uncertain_error = str(exc)
                await self._state.update_task_state_from(
                    conversation_id,
                    org_id,
                    lambda state: persist_uncertain_outcome_patch(
                        task_state=state,
                        connector_plan=plan,
                        summary="Provider result is uncertain; reconcile before retrying.",
                        error=uncertain_error,
                        pending_at_start=pending_at_start,
                    ),
                    client=client,
                    effect_record=True,
                )
            if own_terminal_outcome:
                self._finalize_connector_outcome(
                    client,
                    org_id=org_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    plan=plan,
                    result=failed,
                    environment_name=environment_name,
                )
            await self._persist_recent_connector_invocation(
                conversation_id=conversation_id,
                org_id=org_id,
                plan=plan,
                result=failed,
                client=client,
            )
            return failed

        reported_connector = str(observation.get("connector_id") or "")
        bound_connector = str(ctx.connector_id or "")
        if plan.kind == "write" and bound_connector and reported_connector and reported_connector != bound_connector:
            observation = {"success": False, "outcome_uncertain": True,
                           "error_code": "outcome_uncertain", "connector_id": bound_connector}
        success = bool(observation.get("success"))
        connector_id = str(observation.get("connector_id") or bound_connector or "")
        result_data = observation.get("result") if isinstance(observation.get("result"), dict) else {}
        from app.services.action_lifecycle import provider_record_id
        provider_id = provider_record_id(result_data)
        external_url = self._external_url(plan.integration, plan.invoke_action, result_data, observation)
        if plan.integration == "hubspot" and external_url:
            from app.services.hubspot_urls import is_portal_scoped_hubspot_url

            if not is_portal_scoped_hubspot_url(external_url):
                external_url = None
        connector_management_url = build_connector_management_url(connector_id)
        # Primary CTA stays in Gravitre; vendor links are secondary only.
        primary_url = f"/ai?c={conversation_id}" if conversation_id else "/ai"
        structured_payload = dict(result_data or {})
        if external_url:
            structured_payload["external_url"] = external_url
        # Preserve send/read proof fields for chat + BusinessOutcome surfaces.
        for proof_key in ("to", "subject", "body", "email", "message_id", "threadId", "id"):
            if proof_key in (plan.args or {}) and proof_key not in structured_payload:
                structured_payload[proof_key] = plan.args[proof_key]

        if not success and plan.kind == "write" and (
            observation.get("outcome_uncertain") or observation.get("error_code") == "outcome_uncertain"
        ):
            uncertain_result = ExecutionResult(
                success=False,
                entity_type="connector",
                entity_id=connector_id,
                connector_management_url=connector_management_url,
                result_url=primary_url,
                external_url=external_url,
                integration=plan.integration,
                title=plan.label,
                body=self._uncertain_write_body(plan),
                task_label=plan.label,
                error_code="OUTCOME_UNCERTAIN",
                structured={**structured_payload, "outcome": "uncertain", "requires_reconciliation": True},
            )
            if own_terminal_outcome:
                from app.services.action_lifecycle import persist_uncertain_outcome_patch

                uncertain_error = str(observation.get("error") or "outcome_uncertain")
                await self._state.update_task_state_from(
                    conversation_id,
                    org_id,
                    lambda state: persist_uncertain_outcome_patch(
                        task_state=state,
                        connector_plan=plan,
                        summary="Provider result is uncertain; reconcile before retrying.",
                        error=uncertain_error,
                        pending_at_start=pending_at_start,
                    ),
                    client=client,
                    effect_record=True,
                )
                self._finalize_connector_outcome(
                    client,
                    org_id=org_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    plan=plan,
                    result=uncertain_result,
                    environment_name=environment_name,
                )
            await self._persist_recent_connector_invocation(
                conversation_id=conversation_id,
                org_id=org_id,
                plan=plan,
                result=uncertain_result,
                client=client,
            )
            return uncertain_result

        if not success:
            from app.services.tool_error_messages import format_tool_error_for_user

            error_code = str(observation.get("error_code") or "").strip() or None
            details = observation.get("details") if isinstance(observation.get("details"), dict) else {}
            body = format_tool_error_for_user(
                error_code,
                str(observation.get("error") or ""),
                integration=plan.integration,
                action=plan.invoke_action,
                reason=str(details.get("reason") or ""),
            )
            failed = ExecutionResult(
                success=False,
                entity_type="connector",
                entity_id=connector_id,
                connector_management_url=connector_management_url,
                result_url=primary_url,
                external_url=external_url,
                integration=plan.integration,
                title=plan.label,
                body=body,
                task_label=plan.label,
                error_code=error_code,
                structured=structured_payload or None,
            )
            if own_terminal_outcome:
                self._finalize_connector_outcome(
                    client,
                    org_id=org_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    plan=plan,
                    result=failed,
                    environment_name=environment_name,
                )
            await self._persist_recent_connector_invocation(
                conversation_id=conversation_id,
                org_id=org_id,
                plan=plan,
                result=failed,
                client=client,
            )
            if own_terminal_outcome:
                await self._persist_canonical_write_outcome(
                    conversation_id=conversation_id,
                    org_id=org_id,
                    plan=plan,
                    result=failed,
                    structured=structured_payload,
                    connector_id=connector_id,
                    provider_id=provider_id,
                    file_ledger_patch={},
                    session_updates={},
                    client=client,
                    ctx=ctx,
                    pending_at_start=pending_at_start,
                )
            return failed

        summary = self._summarize_result(plan, result_data, observation)
        from app.services.connector_outcome_effects import (
            classify_write_effect,
            is_already_existed_effect,
        )

        already_existed = is_already_existed_effect(result_data)
        write_effect = classify_write_effect(
            invoke_action=plan.invoke_action,
            result_data=result_data if isinstance(result_data, dict) else None,
            success=True,
            metadata={"already_existed": True} if already_existed else None,
        )
        if already_existed:
            structured_payload["already_existed"] = True
            structured_payload["outcome_effect"] = "already_existed"
        else:
            structured_payload["outcome_effect"] = write_effect
        if provider_id:
            structured_payload["provider_record_id"] = provider_id
            structured_payload.setdefault("id", provider_id)
        if isinstance(observation.get("verification"), dict):
            structured_payload["verification"] = safe_normalize_stored_dict(observation, key="verification")
            structured_payload["verification_status"] = (
                "verified" if observation.get("outcome_verified") else "unverified"
            )
        result = ExecutionResult(
            success=True,
            entity_type="connector",
            entity_id=provider_id or connector_id,
            connector_management_url=connector_management_url,
            result_url=primary_url,
            external_url=external_url,
            integration=plan.integration,
            title=plan.label,
            body=summary,
            notification_type="task_completed",
            task_label=plan.label,
            structured=structured_payload or None,
            assumption_notes=_assumption_notes_from_plan(plan),
            outcome_verified=bool(observation.get("outcome_verified")) if plan.kind == "write" else True,
            connector_id=connector_id or None,
        )
        if plan.kind == "write":
            from app.services.connector_output_contract import assert_execution_result_verifiable

            try:
                assert_execution_result_verifiable(result)
            except AssertionError as exc:
                logger.error(
                    "connector_write_unverifiable org_id=%s action=%s error=%s",
                    org_id,
                    plan.invoke_action,
                    exc,
                )
                from app.services.tool_error_messages import format_tool_error_for_user

                failed = ExecutionResult(
                    success=False,
                    entity_type="connector",
                    entity_id=connector_id,
                    connector_management_url=connector_management_url,
                    result_url=primary_url,
                    external_url=external_url,
                    integration=plan.integration,
                    title=plan.label,
                    body=format_tool_error_for_user(
                        "unverifiable_output",
                        str(exc),
                        integration=plan.integration,
                        action=plan.invoke_action,
                    ),
                    task_label=plan.label,
                    structured=structured_payload or None,
                    error_code="unverifiable_output",
                )
                if own_terminal_outcome:
                    self._finalize_connector_outcome(
                        client,
                        org_id=org_id,
                        user_id=user_id,
                        conversation_id=conversation_id,
                        plan=plan,
                        result=failed,
                        environment_name=environment_name,
                    )
                await self._persist_recent_connector_invocation(
                    conversation_id=conversation_id,
                    org_id=org_id,
                    plan=plan,
                    result=failed,
                    client=client,
                )
                return failed

        finalize_run_id: str | None = None
        if own_terminal_outcome:
            finalize_run_id = self._finalize_connector_outcome(
                client,
                org_id=org_id,
                user_id=user_id,
                conversation_id=conversation_id,
                plan=plan,
                result=result,
                tool_ctx=ctx,
                connector_id=connector_id,
                environment_name=environment_name,
            )

        awaiting_durable_completion = False
        durable_status = None
        if own_terminal_outcome and result.success and plan.kind == "write":
            if finalize_run_id:
                try:
                    rows = (client.table("workflow_runs").select("status")
                            .eq("org_id", org_id).eq("id", finalize_run_id)
                            .limit(1).execute().data)
                    durable_status = rows[0]["status"] if rows else None
                except Exception:
                    logger.warning("Chat write status unavailable run_id=%s", finalize_run_id)
            if durable_status != "completed":
                terminal_inconclusive = durable_status in {
                    "failed", "verification_inconclusive", "flagged_for_review",
                    "partial_success", "cancelled",
                }
                # Unknown or nonterminal status must not be reported as success.
                # A terminal non-success must not leave a pending verification.
                awaiting_durable_completion = not terminal_inconclusive
                structured_payload["durable_run_status"] = durable_status or "unavailable"
                structured_payload["durable_confirmation_pending"] = awaiting_durable_completion
                if finalize_run_id:
                    structured_payload["durable_run_id"] = finalize_run_id
                if terminal_inconclusive:
                    structured_payload["verification_status"] = "inconclusive"
                result = replace(
                    result, notification_type="system", outcome_verified=False,
                    structured=structured_payload,
                    body=(
                        "The provider accepted the request. Run confirmation is pending."
                        if awaiting_durable_completion
                        else "The provider accepted the request, but independent confirmation did not establish success. I did not retry it."
                    ),
                    result_url=f"/runs/{finalize_run_id}" if finalize_run_id else result.result_url,
                )

        try:
            prior_state: dict[str, Any] | None = await self._state.get_task_state(
                conversation_id, org_id, client=client, strict=True
            )
        except Exception as exc:  # noqa: BLE001
            # Unknown state: skip the session and file-ledger updates rather than
            # rebuild them from defaults (the outcome record itself is built
            # from the state read under the save lock).
            logger.warning(
                "post_execution_state_read_failed conversation_id=%s error=%s", conversation_id, exc
            )
            prior_state = None
        file_ledger_patch: dict[str, Any] = {}
        if (
            prior_state is not None
            and "search_files" in str(plan.invoke_action)
            and isinstance(result_data.get("files"), list)
        ):
            from app.services.parameter_ledger import ingest_connected_file_hits

            merged = ingest_connected_file_hits(prior_state, result_data["files"])
            if isinstance(merged.get("parameter_ledger"), dict):
                file_ledger_patch["parameter_ledger"] = merged["parameter_ledger"]
        session_updates = (
            self._session_updates_after_execution(
                prior_state,
                plan,
                result,
                result_data,
                client=client,
                org_id=org_id,
                conversation_id=conversation_id,
            )
            if prior_state is not None
            else {}
        )
        if own_terminal_outcome:
            await self._persist_canonical_write_outcome(
                conversation_id=conversation_id,
                org_id=org_id,
                plan=plan,
                result=result,
                structured=structured_payload,
                connector_id=connector_id,
                provider_id=provider_id,
                file_ledger_patch=file_ledger_patch,
                session_updates=session_updates,
                client=client,
                ctx=ctx,
                awaiting_durable_completion=awaiting_durable_completion,
                durable_status=durable_status,
                pending_at_start=pending_at_start,
            )
            if awaiting_durable_completion and finalize_run_id:
                # The background verifier can commit before pending-task
                # persistence. Re-read only this canonical run, never the provider.
                from app.services.write_success_verification import project_committed_chat_run
                from app.core.io_pool import run_io

                await run_io(project_committed_chat_run, client=client, org_id=org_id,
                             run_id=finalize_run_id, invoke_action=plan.invoke_action,
                             conversation_id=conversation_id)
            await self._record_outcomes(
                org_id, user_id, plan, result, observation, classification
            )
        elif file_ledger_patch or session_updates:
            # Orchestration owns pending_task / Module A; keep session ledger only.
            await self._state.update_task_state(
                conversation_id,
                org_id,
                {**file_ledger_patch, **session_updates},
            )
        await self._persist_recent_connector_invocation(
            conversation_id=conversation_id,
            org_id=org_id,
            plan=plan,
            result=result,
            client=client,
        )
        return result

    @staticmethod
    def _is_uncertain_write_error(exc: BaseException) -> bool:
        if str(getattr(exc, "code", "") or "") == "outcome_uncertain":
            return True
        name = type(exc).__name__.lower()
        text = str(exc).lower()
        return (
            "timeout" in name
            or "timeout" in text
            or "timed out" in text
            or "connection reset" in text
            or "temporarily unavailable" in text
        )

    async def _replay_existing_write_result(
        self,
        task_state: dict[str, Any] | None,
        *,
        plan: ConnectorActionPlan,
        conversation_id: str,
        org_id: str,
        user_id: str,
        client: Any,
        own_terminal_outcome: bool,
        classification: dict[str, Any],
    ) -> ExecutionResult | None:
        if plan.kind != "write":
            return None
        from app.services.action_lifecycle import (
            existing_successful_write,
            persist_write_outcome_patch,
            provider_record_id,
        )

        replay = existing_successful_write(task_state, invoke_action=plan.invoke_action)
        if not replay:
            return None
        structured = replay.get("structured") if isinstance(replay.get("structured"), dict) else {}
        if not structured and isinstance(replay, dict):
            structured = dict(replay)
        from app.services.outcome_verification import evidence_from, evidence_is_verified

        evidence = evidence_from(replay) or evidence_from(structured)
        verified = evidence_is_verified(evidence)
        record_id = provider_record_id(structured)
        result = ExecutionResult(
            success=True,
            entity_type="connector",
            entity_id=str(record_id or ""),
            result_url=f"/ai?c={conversation_id}" if conversation_id else "/ai",
            title=plan.label,
            body=("This action already completed. I did not run it again." if verified else
                  "A previous request was accepted, but independent confirmation is unavailable. I did not run it again."),
            outcome_verified=verified,
            notification_type="task_completed" if verified else "system",
            integration=plan.integration,
            task_label=plan.label,
            structured={**structured, "replayed": True, "verification_status": "verified" if verified else "unverified"},
        )
        if own_terminal_outcome and verified:
            prior = task_state if isinstance(task_state, dict) else {}
            if not prior.get("execution_observations"):

                def build_replay_patch(state: dict[str, Any]) -> dict[str, Any] | None:
                    if (state.get("execution_observations")
                            or state.get("pending_task") != prior.get("pending_task")
                            or existing_successful_write(state, invoke_action=plan.invoke_action) != replay):
                        return None
                    return persist_write_outcome_patch(
                        task_state=state,
                        connector_plan=plan,
                        success=True,
                        summary=result.body,
                        structured=result.structured or {},
                        pending_task=(
                            state.get("pending_task") if isinstance(state.get("pending_task"), dict) else None
                        ),
                        verification=evidence,
                    )

                await self._state.update_task_state_from(
                    conversation_id, org_id, build_replay_patch, client=client, effect_record=True
                )
        return result

    async def _claim_write_before_invoke(
        self,
        conversation_id: str,
        org_id: str,
        task_state: dict[str, Any] | None,
        *,
        client: Any,
        plan: ConnectorActionPlan,
        actor_id: str | None = None,
        ctx: ToolContext | None = None,
    ) -> ExecutionResult | None:
        from app.services.action_lifecycle import claim_pending_write, recover_orphaned_executing

        state = task_state if isinstance(task_state, dict) else {}
        pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else {}
        recovered = recover_orphaned_executing(pending)
        if recovered is not None:
            await self._state.update_task_state(
                conversation_id,
                org_id,
                {"pending_task": recovered},
                client=client,
            )
            pending = recovered
        if str(pending.get("status") or "").strip().lower() in _RECONCILE_STATUSES:
            gate, pending = await self._reconcile_before_claim(
                conversation_id,
                org_id,
                state,
                pending,
                client=client,
                plan=plan,
                ctx=ctx,
            )
            if gate is not None:
                return gate
        from app.services.approval_expectation import (
            APPROVAL_REVISION_STALE,
            approval_mismatch_reason,
        )

        mismatch = (
            approval_mismatch_reason(pending)
            if str(pending.get("status") or "").strip().lower() in {"awaiting_confirm", "awaiting_admin_approval"}
            else None
        )
        if mismatch is not None:
            # The go-ahead was for another version of this draft (revised or
            # never read back on this connection). Nothing is claimed or sent.
            from app.services.spoken_write_approval import format_spoken_stale

            logger.info(
                "write_claim_refused_approval_mismatch conversation_id=%s reason=%s",
                conversation_id,
                mismatch,
            )
            return ExecutionResult(
                success=False,
                entity_type="connector",
                entity_id="",
                result_url=f"/ai?c={conversation_id}" if conversation_id else "/ai",
                title=plan.label,
                body=format_spoken_stale(reason=mismatch),
                integration=plan.integration,
                task_label=plan.label,
                error_code=APPROVAL_REVISION_STALE,
            )
        stored_pending = pending
        if pending and not str(pending.get("actor_id") or "").strip():
            # C04 a2: a pending write that carries no actor belongs to the person
            # whose conversation it is. Bind it to them before the claim, so the
            # claim refuses anyone else, and refuse when the owner is unknown.
            try:
                owner = _conversation_owner(client, org_id, conversation_id)
            except _OwnerUnavailable:
                # Still refused (fails closed), but the member is not told they are
                # unauthorized because a read failed; they can try again.
                return ExecutionResult(
                    success=False,
                    entity_type="connector",
                    entity_id="",
                    result_url=f"/ai?c={conversation_id}" if conversation_id else "/ai",
                    title=plan.label,
                    body="I couldn't confirm who can approve this action right now. Please try again.",
                    integration=plan.integration,
                    task_label=plan.label,
                    error_code="WRITE_CLAIM_OWNER_UNAVAILABLE",
                )
            pending = {**pending, "actor_id": owner} if owner else pending
        else:
            owner = None
        outcome, claimed = claim_pending_write(pending, actor_id=actor_id)
        if pending and not str(pending.get("actor_id") or "").strip() and owner is None:
            outcome = "unauthorized"
        if outcome == "unauthorized":
            return ExecutionResult(
                success=False,
                entity_type="connector",
                entity_id="",
                result_url=f"/ai?c={conversation_id}" if conversation_id else "/ai",
                title=plan.label,
                body="You can't approve this action for another person.",
                integration=plan.integration,
                task_label=plan.label,
                error_code="WRITE_CLAIM_UNAUTHORIZED",
            )
        if outcome == "already_done":
            from app.services.action_lifecycle import replay_verification_status
            from app.services.outcome_verification import evidence_is_verified

            # C04 b2: a replay reports the stored stage; it never upgrades an unverified write.
            # The stored result must also still carry positive readback evidence.
            verified = (replay_verification_status(claimed) == "verified"
                        and evidence_is_verified(pending.get("result")))
            return ExecutionResult(
                success=True,
                entity_type="connector",
                entity_id="",
                result_url=f"/ai?c={conversation_id}" if conversation_id else "/ai",
                title=plan.label,
                body=("This action already completed. I did not run it again." if verified else
                      "This action was already sent, but I could not confirm it took effect. "
                      "I did not run it again."),
                integration=plan.integration,
                task_label=plan.label,
                outcome_verified=verified,
                notification_type="task_completed" if verified else "system",
                structured={"replayed": True, "verification_status": "verified" if verified else "unverified"},
            )
        if outcome == "already_claimed":
            return ExecutionResult(
                success=False,
                entity_type="connector",
                entity_id="",
                result_url=f"/ai?c={conversation_id}" if conversation_id else "/ai",
                title=plan.label,
                body="That action is already running. I will not start a second write.",
                integration=plan.integration,
                task_label=plan.label,
                error_code="WRITE_IN_FLIGHT",
            )
        if outcome != "claimed":
            if pending and str(pending.get("status") or ""):
                return ExecutionResult(
                    success=False,
                    entity_type="connector",
                    entity_id="",
                    result_url=f"/ai?c={conversation_id}" if conversation_id else "/ai",
                    title=plan.label,
                    body="There is no open approval for that action, so I will not run it.",
                    integration=plan.integration,
                    task_label=plan.label,
                    error_code="WRITE_CLAIM_CONFLICT",
                )
            return None
        expected = str(pending.get("status") or "awaiting_confirm")
        import inspect

        cls_fn = getattr(type(self._state), "compare_and_set_pending_status", None)
        if inspect.iscoroutinefunction(cls_fn):
            ok = await self._state.compare_and_set_pending_status(
                conversation_id,
                org_id,
                expected_status=expected,
                updates={"pending_task": claimed},
                client=client,
                actor_id=actor_id,
                expected_pending=stored_pending,
            )
            if not ok:
                return ExecutionResult(
                    success=False,
                    entity_type="connector",
                    entity_id="",
                    result_url=f"/ai?c={conversation_id}" if conversation_id else "/ai",
                    title=plan.label,
                    body="That confirmation was already used. I will not start a second write.",
                    integration=plan.integration,
                    task_label=plan.label,
                    error_code="WRITE_CLAIM_CONFLICT",
                )
        else:
            await self._state.update_task_state(
                conversation_id,
                org_id,
                {"pending_task": claimed},
                client=client,
            )
        return None

    @staticmethod
    def _uncertain_write_body(plan: ConnectorActionPlan) -> str:
        system = _integration_display(plan.integration)
        return (
            f"I sent \"{plan.label}\" to {system}, but the connection ended before {system} confirmed it. "
            "It may already have gone through, so I have not retried it. "
            "When you ask again I will check the record first and only re-run it if it is missing."
        )

    async def _reconcile_before_claim(
        self,
        conversation_id: str,
        org_id: str,
        state: dict[str, Any],
        pending: dict[str, Any],
        *,
        client: Any,
        plan: ConnectorActionPlan,
        ctx: ToolContext | None,
    ) -> tuple[ExecutionResult | None, dict[str, Any]]:
        """Settle an uncertain prior attempt against the source of record.

        applied     → report it as done (with evidence) and never write again;
        authoritative absence → reopen the approval so this confirmation runs it once;
        unknown     → stay blocked, saying exactly what could not be confirmed.
        """
        import asyncio

        from app.services.action_lifecycle import persist_write_outcome_patch
        from app.services.outcome_reconciliation import reconcile_uncertain_write

        url = f"/ai?c={conversation_id}" if conversation_id else "/ai"
        system = _integration_display(plan.integration)
        recon = await asyncio.to_thread(
            reconcile_uncertain_write, ctx=ctx, invoke_action=plan.invoke_action, args=plan.args
        )
        logger.info(
            "uncertain_write_reconciled org_id=%s action=%s state=%s detail=%s",
            org_id,
            plan.invoke_action,
            recon.state,
            recon.detail,
        )
        if recon.state == "applied":
            evidence = dict(recon.evidence or {})
            structured = {
                "replayed": True,
                "reconciled": True,
                "provider_record_id": recon.resource_id,
                "id": recon.resource_id,
                "verification": evidence,
                "verification_status": "verified",
            }
            body = (
                f"I checked {system}: \"{plan.label}\" already went through, so I did not run it again."
            )
            await self._state.update_task_state_from(
                conversation_id,
                org_id,
                lambda fresh: persist_write_outcome_patch(
                    task_state=fresh,
                    connector_plan=plan,
                    success=True,
                    summary=body,
                    structured=structured,
                    pending_task={**pending, "status": "executed"},
                    verification=evidence,
                    pending_at_start=pending,
                ),
                client=client,
                effect_record=True,
            )
            return (
                ExecutionResult(
                    success=True,
                    entity_type="connector",
                    entity_id=str(recon.resource_id or ""),
                    result_url=url,
                    title=plan.label,
                    body=body,
                    integration=plan.integration,
                    task_label=plan.label,
                    structured=structured,
                    outcome_verified=True,
                ),
                pending,
            )
        if recon.state == "not_applied" and recon.evidence.get("authoritative_absence") is True:
            # PR #611: generic empty pages or value mismatches cannot authorize
            # a second provider dispatch. Only independently verified absence can.
            reopened = {
                **pending,
                "status": "awaiting_confirm",
                "lifecycle": "AWAITING_CONFIRM",
                "reconciliation": recon.as_dict(),
            }
            reopened.pop("execution_claim_id", None)
            await self._state.update_task_state(
                conversation_id, org_id, {"pending_task": reopened}, client=client
            )
            return None, reopened
        return (
            ExecutionResult(
                success=False,
                entity_type="connector",
                entity_id="",
                result_url=url,
                title=plan.label,
                body=(
                    f"I still can't confirm whether \"{plan.label}\" went through in {system}, "
                    "so I won't run it again and risk a duplicate. "
                    f"You can check {system} directly. I need independent confirmation that the original action was not applied before I can retry."
                ),
                integration=plan.integration,
                task_label=plan.label,
                error_code="OUTCOME_UNCERTAIN",
                structured={"reconciliation": recon.as_dict()},
            ),
            pending,
        )

    async def _persist_canonical_write_outcome(
        self,
        *,
        conversation_id: str,
        org_id: str,
        plan: ConnectorActionPlan,
        result: ExecutionResult,
        structured: dict[str, Any],
        connector_id: str,
        provider_id: str | None,
        file_ledger_patch: dict[str, Any],
        session_updates: dict[str, Any],
        client: Any,
        ctx: ToolContext,
        awaiting_durable_completion: bool = False,
        durable_status: str | None = None,
        pending_at_start: dict[str, Any] | None = None,
    ) -> None:
        from app.services.action_lifecycle import persist_write_outcome_patch

        verification: dict[str, Any] | None = None
        if result.success and plan.kind == "write" and durable_status in {
            "failed", "verification_inconclusive", "flagged_for_review", "partial_success", "cancelled",
        }:
            verification = {"verified": False, "detail": "durable_run_not_completed",
                            "terminal_inconclusive": True}
        elif result.success and plan.kind == "write":
            from app.connectors.sdk.registry import get_public_partner_action
            from app.connectors.sdk.verification import bind_partner_verification_context
            partner = get_public_partner_action(plan.invoke_action)
            verify_ctx = (
                bind_partner_verification_context(ctx, plan.invoke_action, connector_id)
                if partner is not None else
                replace(ctx, connector_id=connector_id) if connector_id and not ctx.connector_id else ctx
            )
            try:
                if verify_ctx is None or not verify_ctx.connector_id:
                    raise ValueError("No bound connector account for verification")
                from app.services.write_success_verification import resolve_success_verification

                verification_spec = resolve_success_verification(plan.invoke_action)
                if verification_spec.mode == "follow_up_entity_get":
                    from app.services.entity_get_verify import verify_entity_get

                    verification = verify_entity_get(
                        invoke_action=plan.invoke_action,
                        result_data=structured,
                        ctx=verify_ctx,
                        settle=False,
                    ).as_dict()
                elif verification_spec.mode == "follow_up_field_assert":
                    from app.services.field_assert_verify import verify_field_assert

                    verification = verify_field_assert(
                        invoke_action=plan.invoke_action,
                        result_data=structured,
                        request_params=dict(plan.args or {}),
                        ctx=verify_ctx,
                        settle=False,
                    ).as_dict()
                elif verification_spec.mode == "follow_up_membership":
                    verification = {
                        "verified": False,
                        "detail": "verification_pending",
                        "follow_up_attempted": False,
                    }
                else:
                    verification = {
                        "verified": False,
                        "detail": "verification_unavailable",
                        "follow_up_attempted": False,
                        "terminal_inconclusive": True,
                    }
            except Exception:  # noqa: BLE001
                verification = {
                    "verified": False,
                    "detail": "verification_error",
                    "follow_up_attempted": True,
                }
        if result.structured is None:
            result = replace(result, structured={})
        if verification:
            result.structured["verification"] = verification
            result.structured["verification_status"] = (
                "inconclusive" if verification.get("terminal_inconclusive") else
                "verified" if verification.get("verified") else "unverified"
            )
        if awaiting_durable_completion:
            # Provider read-back is useful evidence, but cannot substitute for the
            # durable run's confirmation. Retain it separately from outward truth.
            if verification:
                result.structured["provider_verification"] = dict(verification)
            result.structured["verification"] = {
                "required": True, "verified": False,
                "detail": "durable_run_confirmation_pending",
            }
            result.structured["verification_status"] = "unverified"
        record_id = provider_id or (verification or {}).get("entity_id")
        merged_structured = {**dict(structured or {}), **dict(result.structured or {})}

        def build_outcome_patch(state: dict[str, Any]) -> dict[str, Any]:
            # Built from the state read under the conversation lock: a snapshot
            # read before the provider call and verification could be stale (a
            # newer draft) or defaults (a failed read).
            outcome_patch = persist_write_outcome_patch(
                task_state=state,
                connector_plan=plan,
                success=bool(result.success),
                summary=result.body or plan.label,
                structured=merged_structured,
                pending_task={
                    "type": "connector_action",
                    "status": "executed" if result.success else "failed",
                    "result": result.__dict__,
                },
                verification=(
                    result.structured.get("verification") if awaiting_durable_completion
                    else verification
                ),
                awaiting_durable_completion=awaiting_durable_completion,
                error=None if result.success else (result.body or result.error_code),
                pending_at_start=pending_at_start,
            )
            if not outcome_patch:
                # The same write is already recorded COMPLETED; a weaker late
                # outcome leaves it unchanged (C04 b1).
                logger.info(
                    "write_outcome_skipped_already_completed conversation_id=%s action=%s",
                    conversation_id,
                    plan.invoke_action,
                )
                return outcome_patch
            if "pending_task" not in outcome_patch:
                # A newer draft owns the conversation: keep only the record.
                logger.info(
                    "write_outcome_recorded_without_overwriting_newer_task conversation_id=%s action=%s",
                    conversation_id,
                    plan.invoke_action,
                )
                return outcome_patch
            return {
                **outcome_patch,
                "completed_steps": [
                    {
                        "step_id": f"connector_{plan.invoke_action}",
                        "label": plan.label,
                        "url": result.result_url,
                        "external_url": result.external_url,
                        "entity_type": "connector",
                        "entity_id": record_id or connector_id,
                        "provider_record_id": record_id,
                    }
                ],
                "approved_actions": [
                    {
                        "type": plan.invoke_action,
                        "tool_name": plan.tool_name,
                        "entity_id": record_id or connector_id,
                        "url": result.result_url,
                        "external_url": result.external_url,
                    }
                ],
                "execution_trace": {
                    "conversation_id": conversation_id,
                    "invoke_action": plan.invoke_action,
                    "provider_record_id": record_id,
                    "claimed": True,
                    "observation_persisted": True,
                    "verification": verification,
                    "plan_terminal": (outcome_patch.get("execution_plan") or {}).get("terminal_status"),
                    "lifecycle": outcome_patch.get("action_lifecycle"),
                },
                **file_ledger_patch,
                **session_updates,
            }

        await self._state.update_task_state_from(
            conversation_id,
            org_id,
            build_outcome_patch,
            client=client,
            effect_record=plan.kind == "write",
        )

    def _finalize_connector_outcome(
        self,
        client: Any,
        *,
        org_id: str,
        user_id: str,
        conversation_id: str,
        plan: ConnectorActionPlan,
        result: ExecutionResult,
        tool_ctx: ToolContext | None = None,
        connector_id: str | None = None,
        environment_name: str | None = None,
    ) -> str | None:
        """Route single-connector chat terminals through finalize_execution_outcome().

        Creates a lightweight workflow_run so Module A fanout includes Runs (not only
        notify/audit/learning). Titles/bodies are shaped by Module D inside finalize.

        Returns run_id when created. Population follow-up settle is scheduled async
        (Phase 3) so TTFT is not blocked by F6 backoff sleeps.
        """
        from app.services.speculative_execution import defer_if_speculative

        if defer_if_speculative(
            "connector.finalize_outcome",
            self._finalize_connector_outcome,
            client,
            org_id=org_id,
            user_id=user_id,
            conversation_id=conversation_id,
            plan=plan,
            result=result,
            tool_ctx=tool_ctx,
            connector_id=connector_id,
            environment_name=environment_name,
        ):
            # Speculative (unconfirmed) voice run: the run row, audit,
            # notification and learning fan-out happen only if it is adopted.
            return None
        from uuid import uuid4

        from datetime import datetime, timezone

        from app.services.connector_outcome_effects import (
            classify_write_effect,
            coerce_terminal_status_for_effect,
            is_already_existed_effect,
        )
        from app.services.execution_outcome import VerifiedOutputRef, finalize_execution_outcome
        from app.workflows.repository import create_run, create_step, merge_run_parameters, update_run, update_step

        structured = result.structured if isinstance(result.structured, dict) else {}
        already_existed = is_already_existed_effect(structured)
        outcome_effect = classify_write_effect(
            invoke_action=plan.invoke_action,
            result_data=structured,
            success=bool(result.success),
            metadata={"already_existed": already_existed} if already_existed else None,
        )
        outcome_uncertain = str(getattr(result, "error_code", "") or "").upper() == "OUTCOME_UNCERTAIN"
        if result.success and already_existed:
            # Idempotent find ≠ successful populate/write — never sell as COMPLETED.
            status = "partial_success"
        elif result.success:
            status = "completed"
        elif outcome_uncertain:
            # The provider may have applied it: not a failure, not a success.
            status = "verification_inconclusive"
        else:
            status = "failed"
        if not outcome_uncertain:
            status = coerce_terminal_status_for_effect(
                status=status,
                effect=outcome_effect,
                invoke_action=plan.invoke_action,
            )
        # Provider acceptance is never terminal success for a write. Inline source
        # proof may complete immediately; declared follow-up reads transition the
        # run to VERIFYING and terminalize only from the verification worker.
        schedule_async_verification = False
        inline_source_verified = False
        inline_evidence: dict[str, Any] | None = None
        verification_mode = "accepted_async"
        try:
            from app.services.collection_population_verify import (
                apply_population_verify_to_status,
                is_population_write_action,
            )

            status, effect_override, pop_verify = apply_population_verify_to_status(
                status=status,
                invoke_action=plan.invoke_action,
                result_data=structured,
                client=client,
                org_id=org_id,
                settings=self.settings,
                ctx=None,  # force non-blocking; settle happens async with tool_ctx
            )
            if effect_override:
                outcome_effect = effect_override
            if pop_verify and pop_verify.verified:
                inline_source_verified = True
                inline_evidence = {
                    "verified": True,
                    "method": "membership",
                    "action": plan.invoke_action,
                    "effect": pop_verify.effect,
                    "observed": pop_verify.membership_count,
                    "detail": pop_verify.detail,
                }
            if pop_verify and not pop_verify.verified:
                structured = {
                    **structured,
                    "population_verify": {
                        "verified": pop_verify.verified,
                        "effect": pop_verify.effect,
                        "membership_count": pop_verify.membership_count,
                        "detail": pop_verify.detail,
                    },
                }
                schedule_async_verification = is_population_write_action(plan.invoke_action)
        except Exception as pop_exc:  # noqa: BLE001
            logger.warning(
                "collection population verify skipped action=%s err=%s",
                plan.invoke_action,
                pop_exc,
            )
        # entity_get / field_assert prove themselves only by re-reading the vendor,
        # and nothing above schedules them: the population branch fires solely for
        # membership writes whose inline check already failed. Left as-is, every
        # such write is reported to the user with nothing having verified it.
        if result.success and plan.kind == "write":
            try:
                from app.services.write_success_verification import (
                    action_requires_followup_read,
                    resolve_success_verification,
                )

                verification_mode = resolve_success_verification(plan.invoke_action).mode
                if not inline_source_verified:
                    schedule_async_verification = (
                        schedule_async_verification
                        or action_requires_followup_read(plan.invoke_action)
                    )
            except Exception as mode_exc:  # noqa: BLE001
                logger.warning(
                    "write verification mode lookup skipped action=%s err=%s",
                    plan.invoke_action,
                    mode_exc,
                )
        # Phase 4 — statistical batch degeneracy (independent of schema / Phase 3).
        try:
            from app.services.batch_degeneracy import apply_batch_degeneracy_to_status

            status, deg = apply_batch_degeneracy_to_status(
                status=status,
                invoke_action=plan.invoke_action,
                result_data=structured,
            )
            if deg and deg.flagged:
                outcome_effect = "flagged_for_review"
                structured = {**structured, "batch_degeneracy": deg.as_dict()}
                schedule_async_verification = False  # do not upgrade a flagged batch later
        except Exception as deg_exc:  # noqa: BLE001
            logger.warning(
                "batch degeneracy check skipped action=%s err=%s",
                plan.invoke_action,
                deg_exc,
            )
        run_id: str | None = None
        try:
            created = create_run(
                client,
                org_id=org_id,
                triggered_by=user_id,
                definition_snapshot={
                    "name": plan.label or plan.invoke_action,
                    "source": "assistant_chat",
                    "steps": [
                        {
                            "id": "connector",
                            "name": plan.label or plan.invoke_action,
                            "type": "invoke_tool",
                            "config": {"action": plan.invoke_action},
                        }
                    ],
                },
                parameters={
                    "conversation_id": conversation_id,
                    "invoke_action": plan.invoke_action,
                    "integration": plan.integration,
                    "tool_name": plan.tool_name,
                    "label": plan.label,
                    # Durable execution proof (recipient/subject/etc.) for Runs UI.
                    "action_args": _proof_args_for_run(plan),
                    "already_existed": already_existed,
                    "outcome_effect": outcome_effect,
                    # This lightweight chat run represents exactly one connector write,
                    # so its verifier owns the eventual terminal transition. Multi-step
                    # workflow runs deliberately omit this flag.
                    "verification_owns_terminal": bool(plan.kind == "write"),
                    # Phase 6 — durable Phase 4 finding for Activity/BusinessOutcome.
                    **(
                        {"batch_degeneracy": structured.get("batch_degeneracy")}
                        if isinstance(structured.get("batch_degeneracy"), dict)
                        else {}
                    ),
                    **(
                        {"population_verify": structured.get("population_verify")}
                        if isinstance(structured.get("population_verify"), dict)
                        else {}
                    ),
                },
                run_hash=f"chat-connector-{uuid4().hex[:16]}",
                workflow_id=None,
                environment_name=(getattr(tool_ctx, "environment_name", None) or environment_name or "production"),
                # workflow_runs_trigger_type_check allows manual/schedule/rollback/webhook/api/hubspot
                trigger_type="api",
                run_type="execute",
            )
            run_id = str(created["id"])
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "chat connector run create skipped org_id=%s action=%s error=%s",
                org_id,
                plan.invoke_action,
                exc,
            )
        # The connector result belongs to this persisted run. Emit only an
        # opt-in HMAC pseudonym, never tool arguments/provider output.
        from app.services.runtime_execution_edge_telemetry import ExecutionCorrelation

        correlation = ExecutionCorrelation.from_run_id(run_id)
        if correlation is not None:
            correlation.record(owner="connector", stage="observed",
                               source="connector_result")
        # Persist a real workflow_steps row so Runs UI is not 0/0 with COMPLETED.
        if run_id:
            try:
                step_row = create_step(
                    client,
                    run_id,
                    org_id,
                    step_id="connector",
                    step_index=0,
                    step_name=plan.label or plan.invoke_action,
                    step_type="invoke_tool",
                )
                step_uuid = str(step_row.get("id") or "")
                now = datetime.now(timezone.utc).isoformat()
                # Keep step completed for partial_success finds so timeline shows the probe;
                # run-level status carries the honesty signal.
                if step_uuid:
                    update_step(
                        client,
                        step_uuid,
                        status="completed" if result.success else "failed",
                        output_snapshot={
                            "summary": (result.body or "")[:2000],
                            "already_existed": already_existed,
                            "outcome_effect": outcome_effect,
                            "invoke_action": plan.invoke_action,
                            "integration": plan.integration,
                            "tool_name": plan.tool_name,
                            "success": bool(result.success),
                            # Deep links so Runs timeline can "Open in source" without
                            # digging through Module A metadata only.
                            "result_url": result.result_url,
                            "external_url": result.external_url,
                            "entity_type": result.entity_type,
                            "entity_id": result.entity_id,
                            "structured": structured,
                        },
                        started_at=now,
                        completed_at=now,
                        error_message=None if result.success else (result.body or "Connector action failed"),
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "chat connector step persist skipped org_id=%s run_id=%s action=%s error=%s",
                    org_id,
                    run_id,
                    plan.invoke_action,
                    exc,
                )
        # Prefer durable run detail as the primary Gravitre CTA once the run exists.
        # partial_success (idempotent find) still links to the run for transparency.
        primary_result_url = (
            f"/runs/{run_id}"
            if run_id and result.success
            else (result.result_url or (f"/runs/{run_id}" if run_id else None))
        )
        from app.connectors.sdk.registry import get_public_partner_action
        from app.connectors.sdk.verification import bind_partner_verification_context

        partner = get_public_partner_action(plan.invoke_action)
        sdk_verify_ctx = bind_partner_verification_context(
            tool_ctx, plan.invoke_action, getattr(result, "connector_id", None))
        native_connector_id = str(connector_id or getattr(tool_ctx, "connector_id", None) or "").strip()
        can_schedule_verification = bool(
            (bool(native_connector_id) if partner is None else sdk_verify_ctx is not None)
            and result.success
            and plan.kind == "write"
            and schedule_async_verification
            and run_id
            and tool_ctx is not None
            and not inline_source_verified
            and status != "flagged_for_review"
        )
        if (
            result.success
            and plan.kind == "write"
            and not already_existed
            and status != "flagged_for_review"
            and not inline_source_verified
        ):
            if can_schedule_verification and run_id:
                try:
                    merge_run_parameters(
                        client,
                        run_id,
                        {
                            "execution_lifecycle": "verifying",
                            "verification_status": "pending",
                            "verification_mode": verification_mode,
                            "verification_owns_terminal": True,
                            "provider_accepted": True,
                            "provider_acceptance_is_terminal_success": False,
                            "verification_context": {
                                "summary": (result.body or "")[:2000] or None,
                                "result_url": primary_result_url,
                                "external_url": result.external_url,
                                "entity_type": result.entity_type or "connector",
                                "entity_id": result.entity_id or None,
                                "integration": result.integration or plan.integration,
                            },
                        },
                    )
                    update_run(client, run_id, "verifying")
                except Exception as verify_state_exc:  # noqa: BLE001
                    logger.warning(
                        "write verify state persist skipped run_id=%s action=%s err=%s",
                        run_id,
                        plan.invoke_action,
                        verify_state_exc,
                    )
            else:
                # Provider acceptance without an independent source check is not
                # success. Terminalize explicitly as inconclusive.
                status = "verification_inconclusive"

        should_finalize_now = not can_schedule_verification
        if should_finalize_now:
            try:
                finalize_execution_outcome(
                    client,
                    org_id=org_id,
                    status=status,
                    source="assistant_chat",
                    actor_id=user_id,
                    run_id=run_id,
                    persist_run=bool(run_id),
                    error_summary=(
                        (result.body or "The provider did not confirm this change.")
                        if outcome_uncertain
                        else "Source-of-record verification is unavailable for this action."
                        if status == "verification_inconclusive"
                        else (None if result.success else (result.body or "Connector action failed"))
                    ),
                    verified_output=VerifiedOutputRef(
                        summary=(result.body or "")[:2000] or None,
                        result_url=primary_result_url,
                        external_url=result.external_url,
                        entity_type=result.entity_type or "connector",
                        entity_id=result.entity_id or run_id or None,
                        integration=result.integration or plan.integration,
                    ),
                    notification_body=(result.body or "")[:2000] or None,
                    metadata={
                        "conversation_id": conversation_id,
                        "invoke_action": plan.invoke_action,
                        "tool_name": plan.tool_name,
                        "integration": plan.integration,
                        "path": "chat_connector_execute_plan",
                        "error_code": getattr(result, "error_code", None),
                        "action_args": _proof_args_for_run(plan),
                        "already_existed": already_existed,
                        "outcome_effect": outcome_effect,
                        "structured": structured,
                        "verification_status": (
                            "inconclusive"
                            if status == "verification_inconclusive"
                            else ("verified" if inline_source_verified else None)
                        ),
                        **({"verification": inline_evidence} if inline_evidence else {}),
                        "requires_outcome_verification": plan.kind == "write",
                        "outcome_uncertain": outcome_uncertain,
                        "execution_lifecycle": status,
                        "provider_acceptance_is_terminal_success": False,
                    },
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "chat connector outcome finalize skipped org_id=%s action=%s error=%s",
                    org_id,
                    plan.invoke_action,
                    exc,
                )
        else:
            logger.info(
                "chat connector write awaiting verification org_id=%s run_id=%s action=%s mode=%s",
                org_id,
                run_id,
                plan.invoke_action,
                verification_mode,
            )

        # Phase 3 — verification runs after provider acceptance without blocking
        # conversational delivery. The run remains VERIFYING until this worker
        # attaches source proof and terminalizes it.
        if can_schedule_verification and run_id and tool_ctx is not None:
            try:
                from app.services.write_success_verification import (
                    schedule_write_success_verification,
                )

                verify_ctx = sdk_verify_ctx if partner is not None else tool_ctx
                if partner is None and not getattr(verify_ctx, "connector_id", None):
                    verify_ctx = replace(tool_ctx, connector_id=native_connector_id)
                schedule_write_success_verification(
                    client=client,
                    org_id=org_id,
                    run_id=run_id,
                    invoke_action=plan.invoke_action,
                    result_data=structured,
                    settings=self.settings,
                    ctx=verify_ctx,
                    environment_name=getattr(tool_ctx, "environment_name", None) or "production",
                    request_params=dict(plan.args or {}),
                )
            except Exception as sched_exc:  # noqa: BLE001
                logger.warning(
                    "async write verification schedule skipped action=%s err=%s",
                    plan.invoke_action,
                    sched_exc,
                )
        return run_id

    async def _try_inline_preview_turn(
        self,
        *,
        org_id: str,
        user_id: str,
        conversation_id: str,
        message: str,
        task_state: dict[str, Any],
        client: Any,
        classification: dict[str, Any],
        environment_name: str,
    ) -> dict[str, Any] | None:
        """On preview intent, fetch the live vendor object via an existing read action."""
        from app.services.post_action_experience_service import (
            build_preview_plan_from_session,
            format_inline_preview_message,
            is_inline_preview_intent,
        )

        if not is_inline_preview_intent(message):
            return None
        plan = build_preview_plan_from_session(message, task_state)
        if plan is None:
            return None
        # Strip preview-only args before invoke (catalog may reject unknown keys).
        invoke_args = {
            key: value
            for key, value in dict(plan.args or {}).items()
            if not str(key).startswith("preview_")
        }
        invoke_plan = replace(plan, args=invoke_args)
        try:
            execution = await self.execute_plan(
                org_id=org_id,
                user_id=user_id,
                conversation_id=conversation_id,
                plan=invoke_plan,
                client=client,
                classification=classification,
                environment_name=environment_name,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("inline_preview_failed org_id=%s error=%s", org_id, exc)
            return {
                "stop_pipeline": True,
                "dialogue_mode": "answer",
                "message": (
                    "I couldn't fetch a live preview from the vendor right now. "
                    f"Open the record from the completion card, or retry shortly. ({exc})"
                ),
                "task_state": task_state,
            }
        # Re-attach preview filter args for formatter matching.
        preview_plan = replace(invoke_plan, args=dict(plan.args or {}))
        session_fallback: dict[str, Any] | None = None
        pending = (task_state or {}).get("pending_task") or {}
        pending_result = pending.get("result") if isinstance(pending, dict) else None
        if isinstance(pending_result, dict):
            structured = pending_result.get("structured")
            if isinstance(structured, dict):
                session_fallback = structured
        if session_fallback is None:
            from app.services.connector_session_state import load_connector_session

            session = load_connector_session(task_state)
            for entity in reversed(list(session.active_entities.values())):
                attrs = entity.get("attributes") if isinstance(entity.get("attributes"), dict) else {}
                if attrs:
                    session_fallback = dict(attrs)
                    if entity.get("entityId") and "list_id" not in session_fallback:
                        # entityId may be connector id; prefer attrs.list_id when present
                        pass
                    break
        body = format_inline_preview_message(
            plan=preview_plan,
            result=execution,
            session_fallback=session_fallback,
        )
        serialized = serialize_execution_result(execution)
        structured = safe_normalize_stored_dict(serialized, key="structured")
        structured["inlinePreview"] = True
        structured["source"] = "post_action_inline_preview"
        serialized["structured"] = structured
        serialized["body"] = body
        return {
            "stop_pipeline": True,
            "dialogue_mode": "answer",
            "message": body,
            "execution_result": serialized,
            "task_state": task_state,
            "post_action_experience": {
                "kind": "inline_preview",
                "integration": plan.integration,
                "invokeAction": plan.invoke_action,
            },
        }

    def _promote_confirmed_workspace_memory(
        self,
        client: Any,
        *,
        org_id: str,
        conversation_id: str | None,
        task_state: dict[str, Any] | None,
        plan: ConnectorActionPlan | None,
        execution: ExecutionResult | None = None,
    ) -> None:
        """Persist typed memories after a confirmed connector turn (best-effort).

        Only for an action that went through: a failed, blocked or uncertain
        write must not teach the workspace "Confirmed action: ..." or the
        recipient it was aimed at.
        """
        if execution is not None and (
            not execution.success or execution.error_code == "OUTCOME_UNCERTAIN"
        ):
            logger.info(
                "confirmed_workspace_memory_skipped_unsuccessful org_id=%s error_code=%s",
                org_id,
                execution.error_code,
            )
            return
        from app.services.speculative_execution import defer_if_speculative

        if defer_if_speculative(
            "memory.confirmed_workspace_memory",
            self._promote_confirmed_workspace_memory,
            client,
            org_id=org_id,
            conversation_id=conversation_id,
            task_state=task_state,
            plan=plan,
            execution=execution,
        ):
            return
        from app.services.turn_cancellation import superseded_write

        if superseded_write("memory.confirmed_workspace_memory"):
            return
        try:
            from app.services.cross_conversation_ledger_memory import (
                promote_confirmed_ledger_slots,
            )
            from app.services.workspace_memory_service import promote_turn_memories

            promote_confirmed_ledger_slots(
                client,
                org_id=org_id,
                conversation_id=conversation_id,
                task_state=task_state,
            )
            typed: list[dict[str, Any]] = []
            if isinstance(task_state, dict):
                raw = task_state.get("typed_memories") or task_state.get("workspace_memories")
                if isinstance(raw, list):
                    typed = [m for m in raw if isinstance(m, dict)]
            if not typed and plan is not None:
                label = getattr(plan, "label", None) or getattr(plan, "invoke_action", None)
                if label:
                    typed = [
                        {
                            "content": f"Confirmed action: {label}",
                            "category": "procedural",
                            "confidence": 75,
                        }
                    ]
            if typed:
                lineage = self._connector_memory_lineage(execution)
                if not lineage and getattr(self.settings, "memory_source_lineage_enabled", False) is True:
                    # Learned from a connector action we cannot name, so a disconnect
                    # could never purge it: do not store it at all.
                    logger.info(
                        "confirmed_workspace_memory_skipped_no_lineage org_id=%s integration=%s",
                        org_id,
                        getattr(plan, "integration", None),
                    )
                    return
                promote_turn_memories(
                    client,
                    org_id=org_id,
                    memories=[{**lineage, **m} for m in typed],
                    conversation_id=conversation_id,
                    provenance="connector_confirm",
                    settings=self.settings,
                )
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _connector_memory_lineage(execution: ExecutionResult | None) -> dict[str, str]:
        """source_connector_id / source_record_ref for memories learned from this action."""
        connector_id = str(getattr(execution, "connector_id", None) or "").strip()
        if not connector_id:
            return {}
        lineage = {"source_connector_id": connector_id}
        record_ref = str(getattr(execution, "entity_id", None) or "").strip()
        if record_ref and record_ref != connector_id:
            lineage["source_record_ref"] = record_ref
        return lineage

    def _turn_from_execution(
        self,
        execution: ExecutionResult,
        task_state: dict[str, Any],
        plan: ConnectorActionPlan | None = None,
    ) -> dict[str, Any]:
        from app.services.post_action_experience_service import enrich_execution_turn

        connector_tool = None
        if plan is not None:
            connector_tool = {
                "tool_name": plan.tool_name,
                "invoke_action": plan.invoke_action,
                "integration": plan.integration,
                "kind": plan.kind,
                "label": plan.label,
                "args": dict(plan.args),
            }
        return enrich_execution_turn(
            message="",
            execution=execution,
            plan=plan,
            task_state=task_state,
            connector_tool=connector_tool,
        )

    async def _evaluate_risk(
        self,
        org_id: str,
        user_id: str,
        plan: ConnectorActionPlan,
        classification: dict[str, Any],
    ) -> dict[str, Any]:
        evaluator = get_risk_approval_evaluator(self.settings)
        action_payload = {
            "type": plan.invoke_action,
            "estimated_impact": "medium" if plan.kind == "write" else "low",
            "is_destructive": plan.destructive,
            # Write approval is governed by HITL user permission settings, not integration heuristics.
            "is_customer_facing": False,
        }
        merged_classification = {
            **classification,
            "risk_level": "high" if plan.destructive else classification.get("risk_level", "low"),
            "requires_approval": bool(plan.destructive),
        }
        return await evaluator.evaluate(
            org_id,
            user_id,
            action_payload,
            merged_classification,
            {},
        )

    def _score_tool(self, message: str, spec: Any) -> int:
        text = message.lower()
        score = 0
        if not text_mentions_connector(text, spec.integration, exclude_generic=False):
            return 0
        score += 12
        action_tail = spec.invoke_action.split(".")[-1]
        if any(hint in spec.invoke_action or hint in action_tail for hint in READ_ACTION_HINTS):
            if re.search(r"\b(search|find|list|get|lookup|query|show|fetch)\b", text):
                score += 10
        if re.search(r"\b(create|update|post|send|write|close|log|notify|message)\b", text):
            if "write" in spec.description.lower() or "create" in spec.description.lower() or "send" in spec.description.lower():
                score += 10
        if spec.name.replace("_", " ") in text:
            score += 6
        if spec.integration in text:
            score += 4
        if "slack" in text and spec.integration == "slack" and "message" in text:
            score += 8
        if "hubspot" in text or "crm" in text:
            if "contact" in text and "contact" in spec.name:
                score += 6
            if "deal" in text and "deal" in spec.name:
                score += 6
        if "zendesk" in text and "ticket" in text and "ticket" in spec.name:
            score += 8
        return score

    def _extract_args(self, message: str, spec: Any) -> dict[str, Any] | None:
        name = spec.name
        quoted = [m.group(1).strip() for m in QUOTED.finditer(message)]
        try:
            if name == "hubspot_search_contacts":
                if HUBSPOT_LIST_CONTACTS.search(message):
                    return {"list_all": True, "limit": 10}
                query = self._search_query(message) or (quoted[0] if quoted else None)
                if not query:
                    return None
                return {"query": query, "limit": 10}
            if name == "hubspot_create_contact":
                args: dict[str, Any] = {}
                email = EMAIL.search(message)
                if email:
                    args["email"] = email.group(0)
                if quoted:
                    parts = quoted[0].split()
                    if len(parts) >= 2:
                        args["firstname"], args["lastname"] = parts[0], parts[-1]
                    elif "firstname" not in args:
                        args["firstname"] = quoted[0]
                if not args.get("email") and not args.get("firstname"):
                    return None
                return args
            if name == "hubspot_update_deal":
                deal = DEAL_ID.search(message)
                if not deal:
                    return None
                props: dict[str, Any] = {}
                if quoted:
                    props["dealstage"] = quoted[0]
                stage_match = re.search(r"\bstage\s+(?:to\s+)?([\w\s-]+)", message, re.I)
                if stage_match:
                    props["dealstage"] = stage_match.group(1).strip()
                if not props:
                    return None
                return {"deal_id": deal.group(1), "properties": props, "stage": props.get("dealstage")}
            if name == "hubspot_log_activity":
                body = quoted[0] if quoted else None
                if not body and "log" in message.lower():
                    body = re.sub(r"^.*\blog\b", "", message, flags=re.I).strip(" :.-")
                if not body:
                    return None
                return {"body": body[:2000]}
            if name == "salesforce_query":
                soql_match = re.search(r"\bSELECT\b.+", message, re.I | re.DOTALL)
                if soql_match:
                    return {"soql": soql_match.group(0).strip()}
                query = self._search_query(message)
                if not query:
                    return None
                return {
                    "soql": f"SELECT Id, Name, Email FROM Lead WHERE Name LIKE '%{query[:80]}%' LIMIT 10"
                }
            if name == "slack_send_message":
                channel_match = re.search(r"(#[\w-]+|<#[^>]+>|@\w+)", message)
                channel = channel_match.group(1) if channel_match else None
                message_text = quoted[-1] if len(quoted) >= 2 else (quoted[0] if quoted else None)
                if not message_text:
                    post_match = re.search(
                        r"(?:post|send|message)\s+(?:to\s+)?(?:#[\w-]+|<#[^>]+>|@\w+|\w[\w-]*)\s*[:\-]?\s*(.+)$",
                        message,
                        re.I,
                    )
                    if post_match:
                        message_text = post_match.group(1).strip()
                if not channel or not message_text:
                    return None
                clean_channel = channel.lstrip("#").replace("<", "").replace(">", "")
                if clean_channel.startswith("#"):
                    clean_channel = clean_channel[1:]
                return {"channel": clean_channel, "message": message_text}
            if name == "github_create_issue":
                repo = GITHUB_REPO.search(message)
                title = quoted[0] if quoted else None
                if not repo or not title:
                    return None
                body = quoted[1] if len(quoted) > 1 else None
                payload: dict[str, Any] = {"repo": repo.group(1), "title": title}
                if body:
                    payload["body"] = body
                return payload
            if name == "github_search_issues":
                repo = GITHUB_REPO.search(message)
                if not repo:
                    return None
                return {"repo": repo.group(1), "limit": 10}
            if name == "jira_create_ticket":
                summary = quoted[0] if quoted else None
                project_match = re.search(r"\bproject\s+([\w-]+)\b", message, re.I)
                if not summary or not project_match:
                    return None
                return {"project": project_match.group(1), "summary": summary}
            if name == "jira_search_issues":
                jql_match = re.search(r"\b(?:jql|query)\s+(.+)$", message, re.I)
                if jql_match:
                    return {"jql": jql_match.group(1).strip()}
                query = self._search_query(message)
                if not query:
                    return None
                return {"jql": f'text ~ "{query[:80]}"'}
            if name == "zendesk_get_ticket":
                ticket = TICKET_ID.search(message)
                if not ticket:
                    return None
                return {"ticket_id": ticket.group(1)}
            if name == "zendesk_update_ticket":
                ticket = TICKET_ID.search(message)
                if not ticket:
                    return None
                payload = {"ticket_id": ticket.group(1)}
                if quoted:
                    payload["comment"] = quoted[0]
                status_match = re.search(r"\b(close|open|pending|solved)\b", message, re.I)
                if status_match:
                    payload["status"] = status_match.group(1).lower()
                if len(payload) <= 1:
                    return None
                return payload
        except (TypeError, ValueError):
            return None
        return None

    def _resolve_hitl_decision(
        self,
        client: Any,
        *,
        org_id: str,
        user_id: str,
        plan: ConnectorActionPlan,
    ) -> Any:
        from app.services.hitl_policy_service import (
            HitlDecision,
            classify_action_kind,
            get_hitl_policy_service,
        )

        kind = classify_action_kind(
            kind=plan.kind,
            destructive=bool(plan.destructive),
            invoke_action=plan.invoke_action,
            tool_name=plan.tool_name,
            label=plan.label,
        )
        try:
            return get_hitl_policy_service(self.settings).resolve(
                client,
                org_id=org_id,
                user_id=user_id,
                action_kind=kind,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("HITL resolve failed org=%s error=%s", org_id, exc)
            return HitlDecision(
                requires_approval=False,
                matched_policy_id=None,
                matched_policy_name=None,
                action_kind=kind,
                required_approvals=0,
                approver_roles=[],
                approver_user_ids=[],
                reason="HITL resolve failed; defaulting to auto-run",
            )

    def _user_can_approve_writes(
        self,
        client: Any,
        org_id: str,
        user_id: str,
        plan: ConnectorActionPlan | None = None,
        hitl: Any | None = None,
    ) -> bool:
        from app.workflows.policy import PolicyResolutionError, get_user_role

        decision = hitl
        if decision is None and plan is not None:
            decision = self._resolve_hitl_decision(
                client, org_id=org_id, user_id=user_id, plan=plan
            )
        try:
            role = get_user_role(client, org_id, user_id)
        except PolicyResolutionError:
            role = None
        except Exception:  # noqa: BLE001
            role = None
        if decision is not None:
            return bool(decision.can_approve(role=role, user_id=user_id))
        from app.auth.platform_admin import is_org_admin_role

        return is_org_admin_role(role)

    def _queue_chat_write_for_admins(
        self,
        client: Any,
        *,
        org_id: str,
        user_id: str,
        conversation_id: str,
        plan: ConnectorActionPlan,
        pending_params: dict[str, Any],
        hitl: Any | None = None,
    ) -> str | None:
        """Persist a Decision Queue row and notify configured approvers — not a polite no-op."""
        from app.services.approval_action_binding import digest_plan_args
        from app.services.approval_record_service import create_contract_approval

        vendor = (plan.integration or "connector").replace("_", " ").title()
        label = plan.label or plan.invoke_action or "connector write"
        action_kind = str(getattr(hitl, "action_kind", None) or "write")
        title = f"Approve chat {action_kind}: {label}"
        description = (
            f"Member requested {label} in {vendor} from chat. "
            "Approve in the Decision Queue to execute."
        )
        row = create_contract_approval(
            client,
            org_id=org_id,
            title=title,
            description=description,
            approval_type="connector_chat",
            priority="medium",
            status="pending",
            requested_by=user_id,
            context={
                "conversation_id": conversation_id,
                "environment_name": bound_environment() or "production",
                "gate_type": "chat_connector_write",
                "hitl_action_kind": action_kind,
                "hitl_policy_id": getattr(hitl, "matched_policy_id", None),
                "integration": plan.integration,
                "invoke_action": plan.invoke_action,
                "tool_name": plan.tool_name,
                "label": label,
                "entity": vendor,
                "action": label,
                "impact": pending_params.get("estimated_impact")
                or ("medium" if plan.kind == "write" else "low"),
                "estimated_impact": pending_params.get("estimated_impact")
                or ("medium" if plan.kind == "write" else "low"),
                "risk_level": pending_params.get("risk_level")
                or ("high" if plan.destructive else "low"),
                "approval_reason": plan.approval_reason
                or pending_params.get("approval_reason"),
                # What the approver approves: this tool, action and integration with
                # exactly these arguments. The approve route refuses anything else.
                "binding": {
                    "tool_name": plan.tool_name,
                    "invoke_action": plan.invoke_action,
                    "integration": plan.integration,
                    "args_digest": digest_plan_args(plan.args),
                },
            },
            parameters=dict(pending_params),
            payload={"args": dict(plan.args or {})},
        )
        approval_id = str((row or {}).get("id") or "") or None
        result_url = (
            f"/approvals?id={approval_id}" if approval_id else "/approvals"
        )
        # Requester acknowledgment — titles/bodies from Module D gravitre_voice
        from app.services.gravitre_voice import format_operator_message

        try:
            emit_notification(
                client,
                org_id=org_id,
                user_id=user_id,
                event_type="approval_needed",
                title=format_operator_message("approval_needed_requester_title"),
                body=format_operator_message("approval_needed_requester", label=label),
                entity_ref={
                    "entity_type": "approval",
                    "entity_id": approval_id or conversation_id,
                    "result_url": result_url,
                    "integration": plan.integration,
                    "estimated_impact": pending_params.get("estimated_impact"),
                    "risk_level": pending_params.get("risk_level"),
                    "approval_reason": plan.approval_reason
                    or pending_params.get("approval_reason"),
                },
                channel_hints={"bell": True, "email": False},
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("chat write requester notify failed: %s", exc)

        # Activity projection of PreAction fields (Phase D item 18).
        try:
            from app.services.activity_feed_service import record_activity_event

            record_activity_event(
                client,
                org_id=org_id,
                user_id=user_id,
                source="connector_write",
                event_type="approval_needed",
                title=title,
                body=description,
                status="pending",
                entity_type="approval",
                entity_id=approval_id or conversation_id,
                url=result_url,
                integration=plan.integration,
                metadata={
                    "estimated_impact": pending_params.get("estimated_impact"),
                    "risk_level": pending_params.get("risk_level"),
                    "approval_reason": plan.approval_reason
                    or pending_params.get("approval_reason"),
                    "conversation_id": conversation_id,
                    "approval_id": approval_id,
                    "pre_action": True,
                },
            )
        except Exception as act_exc:  # noqa: BLE001
            logger.debug("pre_action activity projection skipped: %s", act_exc)

        # Approver inbox — configured HITL roles/users, else org admins
        for approver_id in self._org_approver_user_ids(client, org_id, hitl=hitl):
            if approver_id == user_id:
                continue
            try:
                emit_notification(
                    client,
                    org_id=org_id,
                    user_id=approver_id,
                    event_type="approval_needed",
                    title=title,
                    body=description,
                    entity_ref={
                        "entity_type": "approval",
                        "entity_id": approval_id or conversation_id,
                        "result_url": result_url,
                    },
                    channel_hints={"bell": True, "email": False},
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "chat write admin notify failed org=%s admin=%s error=%s",
                    org_id,
                    approver_id,
                    exc,
                )
        return approval_id

    @staticmethod
    def _org_approver_user_ids(
        client: Any, org_id: str, hitl: Any | None = None
    ) -> list[str]:
        roles = list(getattr(hitl, "approver_roles", None) or ["admin", "owner"])
        explicit = [str(u).strip() for u in (getattr(hitl, "approver_user_ids", None) or []) if u]
        out: list[str] = []
        seen: set[str] = set()
        for uid in explicit:
            if uid and uid not in seen:
                seen.add(uid)
                out.append(uid)
        try:
            rows = (
                client.table("organization_members")
                .select("user_id, role")
                .eq("org_id", org_id)
                .in_("role", roles or ["admin", "owner"])
                .execute()
                .data
                or []
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("org approver lookup failed org=%s error=%s", org_id, exc)
            rows = []
        for row in rows:
            uid = str(row.get("user_id") or "").strip()
            if uid and uid not in seen:
                seen.add(uid)
                out.append(uid)
        return out

    @staticmethod
    def _followup_message_body(message: str) -> str | None:
        """Treat a short follow-up as Slack message body (strip sure/ok/yes lead-ins)."""
        from app.services.chat_message_normalize import strip_assistant_scope_prefix

        text = strip_assistant_scope_prefix(message)
        if not text:
            return None
        cleaned = re.sub(
            r"^(?:sure|ok|okay|yes|yep|yeah|please)[,!.]?\s+",
            "",
            text,
            flags=re.I,
        ).strip()
        cleaned = re.sub(
            r"^(?:say|post|send|write)\s+",
            "",
            cleaned,
            flags=re.I,
        ).strip(" \"'")
        if not cleaned or len(cleaned) < 2:
            return None
        # Avoid treating a new connector ask as a body.
        if CONNECTOR_MENTION.search(cleaned) and ACTION_VERB.search(cleaned):
            return None
        return cleaned[:3000]

    @staticmethod
    def _search_query(message: str) -> str | None:
        match = SEARCH_FOR.search(message.strip())
        if match:
            return match.group(1).strip(" .\"'")
        return None

    @staticmethod
    def _catalog_metadata(invoke_action: str, integration: str) -> tuple[str, bool]:
        spec = get_vendor_spec(integration)
        if spec:
            for action in spec.all_actions():
                if action.id == invoke_action:
                    return action.kind, action.destructive
        if any(h in invoke_action for h in READ_ACTION_HINTS):
            return "read", False
        return "write", True

    @staticmethod
    def _human_label(spec: Any, args: dict[str, Any]) -> str:
        if spec.name == "slack_send_message":
            return f"Post to Slack #{args.get('channel', 'channel')}"
        if spec.name == "hubspot_search_contacts":
            return f"Search HubSpot for “{args.get('query', '')}”"
        if spec.name == "hubspot_create_contact":
            return f"Create HubSpot contact ({args.get('email') or args.get('firstname', 'contact')})"
        if spec.name == "zendesk_update_ticket":
            return f"Update Zendesk ticket #{args.get('ticket_id')}"
        return spec.description.split(".")[0][:80]

    @staticmethod
    def _external_url(
        integration: str,
        invoke_action: str,
        result_data: dict[str, Any],
        observation: dict[str, Any],
    ) -> str | None:
        candidates: list[Any] = [result_data, observation.get("result")]
        # Tools (HubSpot/Slack/etc.) often stamp deep links as result_url — include it.
        url_keys = ("result_url", "url", "html_url", "link", "permalink", "web_url")
        for container in candidates:
            if not isinstance(container, dict):
                continue
            for key in url_keys:
                value = container.get(key)
                if isinstance(value, str) and value.startswith(("http://", "https://")):
                    return value
            for nested_key in ("contact", "deal", "issue", "ticket", "data", "message"):
                nested = container.get(nested_key)
                if isinstance(nested, dict):
                    for key in url_keys:
                        value = nested.get(key)
                        if isinstance(value, str) and value.startswith(("http://", "https://")):
                            return value
                    if nested_key == "issue" and nested.get("html_url"):
                        return str(nested["html_url"])
        if integration == "github" and isinstance(result_data.get("issue"), dict):
            url = result_data["issue"].get("html_url")
            if url:
                return str(url)
        if integration == "zendesk" and isinstance(result_data.get("ticket"), dict):
            ticket = result_data["ticket"]
            url = ticket.get("url")
            if isinstance(url, str) and url.startswith(("http://", "https://")):
                return url
        if integration == "jira" and isinstance(result_data.get("issue"), dict):
            issue = result_data["issue"]
            for key in ("self", "browseUrl"):
                url = issue.get(key)
                if isinstance(url, str) and url.startswith(("http://", "https://")):
                    return url
        if integration == "engagebay" and invoke_action in {
            "engagebay.contacts.create",
            "engagebay.contacts.update",
        }:
            from app.services.connector_output_mappers.engagebay import resolve_contact_result_url

            return resolve_contact_result_url(result_data)
        if integration == "apollo" and invoke_action == "apollo.lists.create":
            from app.services.connector_output_mappers.apollo import resolve_list_result_url

            apollo_url = resolve_list_result_url(result_data)
            if apollo_url:
                return apollo_url
            # Also check nested observation.result when already_existed payloads differ.
            nested = observation.get("result") if isinstance(observation.get("result"), dict) else None
            return resolve_list_result_url(nested)
        if integration == "gmail" and invoke_action == "gmail.messages.send":
            thread_id = str(
                result_data.get("threadId")
                or result_data.get("thread_id")
                or result_data.get("id")
                or ""
            ).strip()
            if thread_id:
                return f"https://mail.google.com/mail/u/0/#all/{thread_id}"
        from app.services.connector_output_mappers.generic import resolve_generic_result_url

        return resolve_generic_result_url(result_data)

    @staticmethod
    def _session_updates_for_pending(
        task_state: dict[str, Any],
        plan: ConnectorActionPlan,
    ) -> dict[str, Any]:
        session = load_connector_session(task_state)
        session = replace(
            session,
            pending_approval={
                "invokeAction": plan.invoke_action,
                "integration": plan.integration,
                "label": plan.label,
                "args": dict(plan.args or {}),
                "status": "awaiting_confirm",
            },
            session_summary=build_session_summary(
                completed_steps=list(task_state.get("completed_steps") or []),
                step_outputs=session.step_outputs,
                active_entities=session.active_entities,
            ),
        )
        return {
            **connector_session_patch(session),
            "resolved_entities": sync_legacy_resolved_entities(session),
        }

    @staticmethod
    def _session_updates_after_execution(
        task_state: dict[str, Any],
        plan: ConnectorActionPlan,
        result: ExecutionResult,
        structured: dict[str, Any],
        *,
        client: Any | None = None,
        org_id: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        session = load_connector_session(task_state)
        step_id = f"connector_{plan.invoke_action}"
        session = record_step_output(
            session,
            step_id=step_id,
            invoke_action=plan.invoke_action,
            label=plan.label,
            success=result.success,
            summary=result.body,
            url=result.result_url,
            structured=structured,
        )
        if result.success:
            session = record_entity_from_execution(
                session,
                integration=plan.integration,
                invoke_action=plan.invoke_action,
                entity_id=result.entity_id or None,
                structured=structured,
                label=plan.label,
                client=client,
                org_id=org_id,
                conversation_id=conversation_id,
            )
        completed = list(task_state.get("completed_steps") or [])
        completed.append(
            {
                "step_id": step_id,
                "label": plan.label,
                "url": result.result_url,
            }
        )
        session = replace(
            session,
            pending_approval=None,
            session_summary=build_session_summary(
                completed_steps=completed,
                step_outputs=session.step_outputs,
                active_entities=session.active_entities,
            ),
        )
        return {
            **connector_session_patch(session),
            "resolved_entities": sync_legacy_resolved_entities(session),
        }

    @staticmethod
    def _summarize_result(
        plan: ConnectorActionPlan,
        result_data: dict[str, Any],
        observation: dict[str, Any],
    ) -> str:
        if plan.kind == "read":
            contacts = result_data.get("contacts")
            if contacts is None and isinstance(result_data.get("search"), dict):
                raw = result_data["search"].get("results") or []
                contacts = raw if isinstance(raw, list) else None
            if contacts is not None:
                count = len(contacts)
                if count == 0:
                    return "No HubSpot contacts matched that request."
                sample = contacts[0]
                if isinstance(sample, dict):
                    props = sample.get("properties") or sample
                    name_bits = [
                        str(props.get("firstname") or "").strip(),
                        str(props.get("lastname") or "").strip(),
                    ]
                    name = " ".join(bit for bit in name_bits if bit) or str(props.get("email") or "contact")
                    if count == 1:
                        return f"Found 1 HubSpot contact: {name}."
                # Pattern 11 — large list reads → compact insights (not 500 raw records).
                if count > 12:
                    try:
                        from app.services.tool_result_summarizer import summarize_tool_payload

                        summarized = summarize_tool_payload(
                            {"contacts": contacts},
                            action=plan.invoke_action or "hubspot.contacts",
                        )
                        return str(summarized.get("summary") or f"Found {count} HubSpot contact(s).")
                    except Exception:  # noqa: BLE001
                        pass
                return f"Found {count} HubSpot contact(s)."
            if "records" in result_data:
                count = len(result_data.get("records") or [])
                if count > 12:
                    try:
                        from app.services.tool_result_summarizer import summarize_tool_payload

                        summarized = summarize_tool_payload(
                            result_data,
                            action=plan.invoke_action or "salesforce.query",
                        )
                        return str(summarized.get("summary") or f"Salesforce returned {count} record(s).")
                    except Exception:  # noqa: BLE001
                        pass
                return f"Salesforce returned {count} record(s)."
            if "channels" in result_data:
                count = len(result_data.get("channels") or [])
                return f"Listed {count} Slack channel(s)."
            if "ticket" in result_data:
                ticket = result_data["ticket"]
                if isinstance(ticket, dict):
                    return f"Zendesk ticket #{ticket.get('id', '')} — {ticket.get('subject', 'loaded')}."
            # Generic large-list fallback for other read actions.
            try:
                from app.services.tool_result_summarizer import summarize_tool_payload

                summarized = summarize_tool_payload(
                    result_data if isinstance(result_data, dict) else {},
                    action=plan.invoke_action,
                )
                if summarized.get("truncated") and summarized.get("record_count", 0) > 12:
                    return str(summarized.get("summary") or "")
            except Exception:  # noqa: BLE001
                pass
        if plan.invoke_action == "slack.post_message":
            channel = (result_data or {}).get("channel") or plan.args.get("channel")
            return f"Message posted to Slack #{channel}."
        if plan.invoke_action == "hubspot.deals.create":
            deal = result_data.get("deal") if isinstance(result_data.get("deal"), dict) else result_data
            if isinstance(deal, dict):
                props = deal.get("properties") if isinstance(deal.get("properties"), dict) else deal
                name = str(props.get("dealname") or plan.args.get("dealname") or "deal").strip()
                deal_id = deal.get("id") or props.get("hs_object_id")
                if name and deal_id:
                    return f'Created HubSpot deal "{name}" (id: {deal_id}).'
                if name:
                    return f'Created HubSpot deal "{name}".'
        if plan.invoke_action == "hubspot.contacts.create":
            contact = result_data.get("contact") if isinstance(result_data.get("contact"), dict) else result_data
            if isinstance(contact, dict):
                props = contact.get("properties") if isinstance(contact.get("properties"), dict) else contact
                name_bits = [
                    str(props.get("firstname") or "").strip(),
                    str(props.get("lastname") or "").strip(),
                ]
                name = " ".join(bit for bit in name_bits if bit) or str(props.get("email") or "contact")
                contact_id = contact.get("id") or props.get("hs_object_id")
                if contact_id:
                    return f'Created HubSpot contact {name} (id: {contact_id}).'
                return f"Created HubSpot contact {name}."
        if plan.invoke_action == "github.issues.create":
            issue = result_data.get("issue")
            if isinstance(issue, dict):
                number = issue.get("number")
                title = issue.get("title") or plan.args.get("title")
                if number and title:
                    return f'Created GitHub issue #{number}: "{title}".'
                if number:
                    return f"Created GitHub issue #{number}."
        if plan.invoke_action == "zendesk.tickets.create":
            ticket = result_data.get("ticket")
            if isinstance(ticket, dict):
                return (
                    f'Created Zendesk ticket #{ticket.get("id", "")} — '
                    f'{ticket.get("subject", "ticket")}.'
                )
        if plan.invoke_action == "jira.issues.create":
            issue = result_data.get("issue") if isinstance(result_data.get("issue"), dict) else result_data
            if isinstance(issue, dict):
                key = issue.get("key")
                fields = issue.get("fields") if isinstance(issue.get("fields"), dict) else {}
                summary = fields.get("summary") or issue.get("summary") or plan.args.get("summary")
                if key and summary:
                    return f'Created Jira issue {key}: "{summary}".'
                if key:
                    return f"Created Jira issue {key}."
        if plan.invoke_action == "gmail.messages.send":
            to = str(plan.args.get("to") or plan.args.get("email") or "").strip()
            subject = str(plan.args.get("subject") or "").strip()
            nested_message = (
                result_data.get("message") if isinstance(result_data.get("message"), dict) else {}
            )
            message_id = str(
                result_data.get("id")
                or result_data.get("message_id")
                or nested_message.get("id")
                or ""
            ).strip()
            # Plain language only: the message id stays in structured data.
            _ = message_id
            if to and subject:
                return f'Sent to {to} with the subject "{subject}".'
            if to:
                return f"Sent to {to}."
            return "Gmail message sent."
        if plan.integration == "apollo" and plan.invoke_action == "apollo.lists.create":
            from app.services.connector_outcome_effects import (
                already_existed_list_summary,
                is_already_existed_effect,
            )

            label_data = result_data.get("label")
            already = is_already_existed_effect(result_data)
            if already:
                name = None
                list_id = None
                if isinstance(label_data, dict):
                    name = label_data.get("name") or plan.args.get("name")
                    list_id = label_data.get("id") or label_data.get("_id")
                else:
                    name = plan.args.get("name")
                return already_existed_list_summary(
                    name=str(name) if name else None,
                    list_id=str(list_id) if list_id else None,
                )
            verb = "Created"
            if isinstance(label_data, dict):
                name = label_data.get("name") or plan.args.get("name")
                list_id = label_data.get("id") or label_data.get("_id")
                if name and list_id:
                    return f'{verb} contact list "{name}" (id: {list_id}).'
                if name:
                    return f'{verb} contact list "{name}".'
            name = plan.args.get("name")
            if name:
                return f'{verb} contact list "{name}".'
        if plan.integration == "engagebay" and plan.invoke_action in {
            "engagebay.contacts.create",
            "engagebay.contacts.update",
        }:
            from app.services.connector_output_mappers.engagebay import summarize_contact_write

            return summarize_contact_write(
                action=plan.invoke_action,
                result_data=result_data,
                args=dict(plan.args or {}),
            )
        from app.services.connector_output_mappers.generic import summarize_write_action

        return summarize_write_action(
            action=plan.invoke_action,
            result_data=result_data,
            args=dict(plan.args or {}),
        )

    async def _record_outcomes(
        self,
        org_id: str,
        user_id: str,
        plan: ConnectorActionPlan,
        result: ExecutionResult,
        observation: dict[str, Any],
        classification: dict[str, Any],
    ) -> None:
        connector_id = str(observation.get("connector_id") or result.entity_id or "")
        try:
            from app.services.outcome_learning_service import get_outcome_learning_service

            await get_outcome_learning_service(self.settings).record_connector_action_outcome(
                org_id,
                connector_id or org_id,
                plan.invoke_action,
                "connector_action_executed" if result.success else "connector_action_failed",
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("connector outcome record skipped: %s", exc)
        try:
            from app.services.intelligence_outcome_coordinator import get_intelligence_outcome_coordinator

            get_intelligence_outcome_coordinator(self.settings).record_response_async(
                org_id,
                agent_id=None,
                message_id=None,
                action_taken={
                    "type": "chat_connector_execute",
                    "action": plan.invoke_action,
                    "tool_name": plan.tool_name,
                    "connector_id": connector_id,
                },
                response={
                    "answer": result.body,
                    "success": result.success,
                    "url": result.result_url,
                    "strategy_key": "chat_connector_execute:v1",
                },
                classification={
                    **classification,
                    "intent": "workflow_execution",
                    "learning_layers": ["v1", "v7", "v8"],
                },
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("intelligence outcome record skipped: %s", exc)


_chat_connector_execution_service: ChatConnectorExecutionService | None = None


def get_chat_connector_execution_service(
    settings: Settings | None = None,
) -> ChatConnectorExecutionService:
    global _chat_connector_execution_service
    if _chat_connector_execution_service is None or settings is not None:
        _chat_connector_execution_service = ChatConnectorExecutionService(settings)
    return _chat_connector_execution_service
