"""Unified tool invocation for agents and workflows (STA-10)."""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from app.config import Settings
from app.connectors.email import body_hash as _body_hash
from app.connectors.email import extract_to_domain
from app.connectors.email import send_email_smtp
from app.connectors.email import subject_hash as _subject_hash
from app.connectors.rate_limit import RateLimitError, clear_connector_admission, enforce_rate_limit
from app.connectors.repository import get_connector, get_connector_by_type, get_decrypted_secret
from app.connectors.resend import spread
from app.connectors.slack import (
    conversation_history,
    get_user,
    join_conversation,
    list_conversations,
    list_users,
    message_hash,
    send_slack_message,
)
from app.connectors.webhook import (
    ALLOWED_HEADER_NAMES as WEBHOOK_ALLOWED_HEADERS,
    build_headers,
    build_url,
    coerce_payload,
    parse_connector_config,
    payload_hash as _payload_hash,
    resolve_and_validate_host,
    sanitize_headers,
    send_webhook,
    validate_path,
)
from app.connectors.crypto import decrypt_secret
from app.connectors.hubspot import (
    HubSpotAPIError,
    add_contact_to_list,
    create_association,
    create_company,
    create_contact,
    create_deal,
    create_note,
    create_task as hubspot_create_task,
    create_ticket as hubspot_create_ticket,
    delete_contact,
    delete_deal,
    delete_note,
    enroll_contact_in_sequence,
    get_company,
    get_contact,
    get_deal,
    get_list as hubspot_get_list,
    get_list_memberships as hubspot_get_list_memberships,
    get_task as hubspot_get_task,
    get_ticket as hubspot_get_ticket,
    list_companies,
    list_contacts,
    list_deal_pipelines,
    list_deals,
    list_marketing_emails,
    # Aliased: app.connectors.zendesk exports list_tickets too and is imported
    # later, so the bare name would silently resolve to Zendesk's.
    list_tickets as hubspot_list_tickets,
    list_owners,
    list_associations as hubspot_list_associations,
    get_meeting as hubspot_get_meeting,
    search_companies,
    search_contact_emails as hubspot_search_contact_emails,
    search_contacts,
    search_crm_objects_all as hubspot_search_crm_objects_all,
    search_deals,
    search_meetings as hubspot_search_meetings,
    search_tickets,
    update_company as hubspot_update_company,
    update_contact,
    update_deal,
    update_deal_stage,
    update_marketing_email,
)
from app.connectors.salesforce import (
    SalesforceAPIError,
    create_account,
    create_lead,
    create_opportunity,
    create_task,
    get_account,
    get_lead,
    get_opportunity,
    query_soql,
    read_open_opportunities,
    valid_opportunity_id,
    search_leads,
    update_account,
    update_lead,
    update_opportunity,
    update_opportunity_stage,
)
from app.connectors.quickbooks import (
    QuickBooksAPIError,
    create_customer,
    create_invoice,
    create_journal_entry,
    create_payment,
    get_bill,
    get_company_info,
    get_customer,
    get_invoice,
    get_vendor,
    list_accounts,
    list_bills,
    list_customers,
    list_invoices as quickbooks_list_invoices,
    list_payments,
    list_vendors,
    search_customers,
)
from app.connectors.quickbooks_oauth import ensure_quickbooks_session
from app.connectors.stripe_api import (
    StripeAPIError,
    get_subscription,
    list_invoices,
    list_subscriptions,
    resolve_stripe_credentials,
    subscription_state,
    update_subscription,
)
from app.connectors.pagerduty import (
    PagerDutyAPIError,
    acknowledge_incident,
    add_incident_note,
    escalate_incident,
    fetch_current_user as fetch_pagerduty_user,
    get_incident,
    list_incident_notes,
    list_incidents,
    list_oncalls,
    list_services,
    reassign_incident,
    resolve_incident,
)
from app.connectors.pagerduty_oauth import ensure_pagerduty_session
from app.connectors.jira import (
    JiraAPIError,
    add_issue_comment,
    assign_issue,
    create_issue as jira_create_issue,
    get_issue as jira_get_issue,
    list_issue_transitions,
    list_projects,
    search_issues,
    search_users,
    transition_issue,
    update_issue as jira_update_issue,
)
from app.connectors.jira_oauth import ensure_jira_session
from app.connectors.salesforce_oauth import ensure_salesforce_session
from app.connectors.github_api import (
    GitHubAPIError,
    close_pull_request,
    create_issue,
    create_issue_comment,
    create_pull_request,
    create_release,
    dispatch_workflow,
    get_issue,
    get_pull_request,
    get_repository,
    list_issues,
    list_pull_requests,
    list_workflow_runs,
    merge_pull_request,
    request_pull_request_reviewer,
    update_issue,
)
from app.connectors.google_calendar import (
    GoogleCalendarAPIError,
    create_event,
    default_window_iso,
    list_calendars,
    list_events,
    query_freebusy,
)
from app.connectors.hubspot_oauth import ensure_hubspot_access_token
from app.connectors.zendesk import (
    ZendeskAPIError,
    add_ticket_tags,
    close_ticket,
    create_ticket,
    get_ticket,
    get_user as zendesk_get_user,
    list_tickets,
    update_ticket,
)
from app.services.agent_tool_permissions import assert_agent_tool_permission
from app.services.record_fields import refuse_fields_the_app_does_not_have, values_to_send
from app.services.step_values import event_value, is_event_value, set_value, top_level_names, whole_before_part
from app.services.tool_types import (
    NormalizedResult,
    ToolAuthExpiredError,
    ToolContext,
    ToolConnectorNotConnectedError,
    ToolError,
    ToolNotFoundError,
    ToolOutcomeUncertainError,
    ToolPermissionDeniedError,
    ToolRateLimitedError,
    ToolValidationError,
)
from app.workflows.audit import write_audit_event
from app.workflows.constants import RESOURCE_TYPE_WORKFLOW_RUN

ToolExecutor = Callable[[ToolContext, dict[str, Any]], NormalizedResult]

logger = logging.getLogger(__name__)

_MAX_RETRIES = 2
_RETRY_BACKOFF_SEC = (0.5, 1.0)

_AUTH_HINTS = ("unauthorized", "invalid_auth", "token", "expired", "authentication", "401")
_CHANNEL_HINTS = ("channel_not_found", "not_in_channel", "is_archived")
_SCOPE_HINTS = ("missing_scope", "insufficient scope", "required scope", "missing scopes", "oauth_scopes")
_TIMEOUT_HINTS = ("timeout", "timed out")
_STATEMENT_TIMEOUT_HINTS = (
    "canceling statement due to statement timeout",
    "cancelling statement due to statement timeout",
    "sqlstate 57014",
    "57014",
)
# Substrings, not just exception types, because a transport fault raised deeper
# in a vendor client is often re-raised as a plain Exception carrying the text.
_TRANSPORT_HINTS = (
    "connectionterminated",
    "connection terminated",
    "connection reset",
    "connection aborted",
    "connection refused",
    "server disconnected",
    "remote protocol error",
    "temporarily unavailable",
    "broken pipe",
    "network is unreachable",
    "eof occurred",
)


# Failures that happen before a request leaves the host: replaying them cannot
# duplicate a side effect.
_PRE_SEND_HINTS = ("connection refused", "network is unreachable", "name or service not known")



def is_ambiguous_delivery_failure(exc: BaseException, tool_exc: ToolError | None = None) -> bool:
    """True when a request may have reached the provider before failing.

    A timeout or a dropped connection after send leaves the vendor-side effect
    unknown. For a write that means: do not retry, reconcile first.
    """
    import httpx

    if isinstance(exc, ToolOutcomeUncertainError):
        return True
    msg = str(exc).lower()
    if any(h in msg for h in _PRE_SEND_HINTS) or isinstance(exc, httpx.ConnectError):
        return False
    if (tool_exc is not None and tool_exc.code == "statement_timeout") or _is_statement_timeout(exc):
        # Postgres rolled the statement back: nothing was applied.
        return False
    if tool_exc is not None and tool_exc.code == "connector_timeout":
        return True
    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError, TimeoutError)):
        return True
    return any(h in msg for h in _TIMEOUT_HINTS) or any(h in msg for h in _TRANSPORT_HINTS)


_SERVER_ERROR_HINTS = (
    "server error",
    "internal server error",
    "bad gateway",
    "service unavailable",
    "gateway timeout",
    " 500",
    " 502",
    " 503",
    " 504",
)
_SERVER_ERROR_CODES = frozenset({"server_error", "provider_error", "upstream_error", "http_5xx"})


def _provider_server_error(exc: BaseException, tool_exc: ToolError | None = None) -> bool:
    """True for a 5xx from the provider: it may have committed before failing."""
    import httpx

    if isinstance(exc, httpx.HTTPStatusError):
        try:
            return int(exc.response.status_code) >= 500
        except Exception:  # noqa: BLE001
            return True
    if tool_exc is not None and str(tool_exc.code or "") in _SERVER_ERROR_CODES:
        return True
    msg = f" {str(exc).lower()}"
    return any(h in msg for h in _SERVER_ERROR_HINTS)


def write_retry_is_safe(exc: BaseException, tool_exc: ToolError | None = None) -> bool:
    """A failed write may be retried only when the provider cannot have applied it.

    Safe: rate limited (429 is a refusal), a failure before the request was sent
    (connection refused, DNS), or Postgres rolling the statement back. Anything
    else (a 5xx, a timeout, a dropped connection, an unknown error) may have
    landed at the provider, and without a provider idempotency key a retry can
    send the email or create the record twice.
    """
    import httpx

    if isinstance(tool_exc, ToolRateLimitedError):
        return True
    if (tool_exc is not None and tool_exc.code == "statement_timeout") or _is_statement_timeout(exc):
        return True
    msg = str(exc).lower()
    if isinstance(exc, httpx.ConnectError) or any(h in msg for h in _PRE_SEND_HINTS):
        return True
    return False


def _invoke_attempt_budget(ctx: ToolContext, action: str) -> int:
    """Autonomous side effects have no automatic provider resend allowance."""
    # Census reads own a fixed governed request budget; writes sealed for
    # replay or autonomous dispatch must never acquire a resend allowance.
    if action == "hubspot.contacts.search" and getattr(ctx, "planning_contact_census", None) is not None:
        return 1
    if _is_write_invoke(action) and (
        getattr(ctx, "autonomous_write_guarded", False) or getattr(ctx, "write_idempotency_required", False)
    ):
        return 1
    return _MAX_RETRIES + 1


def _is_write_invoke(action: str) -> bool:
    from app.services.outcome_verification import is_write_action

    return is_write_action(action)


def _is_statement_timeout(exc: Exception) -> bool:
    """True when Postgres actually canceled the statement (SQLSTATE 57014)."""
    name = type(exc).__name__.lower()
    if "querycanceled" in name or "querycancelled" in name:
        return True
    sqlstate = getattr(exc, "sqlstate", None) or getattr(exc, "pgcode", None)
    if str(sqlstate or "").strip() == "57014":
        return True
    msg = str(exc).lower()
    return any(hint in msg for hint in _STATEMENT_TIMEOUT_HINTS)


def _classify_error(exc: Exception) -> ToolError:
    import httpx

    from app.services.tool_types import (
        ToolChannelNotFoundError,
        ToolConnectorNotConnectedError,
        ToolMissingScopeError,
    )

    if isinstance(exc, ToolError):
        return exc
    if isinstance(exc, RateLimitError):
        return ToolRateLimitedError(str(exc))
    if _is_statement_timeout(exc):
        return ToolError(str(exc), code="statement_timeout")
    msg = str(exc).lower()
    if any(h in msg for h in _CHANNEL_HINTS):
        return ToolChannelNotFoundError(str(exc))
    if any(h in msg for h in _SCOPE_HINTS):
        return ToolMissingScopeError(str(exc))
    if "no active" in msg and "connector" in msg:
        return ToolConnectorNotConnectedError(str(exc))
    if any(h in msg for h in _AUTH_HINTS):
        return ToolAuthExpiredError(str(exc))
    # A dropped connection, a reset, a GOAWAY or a timeout is not the caller's
    # parameters. Falling through to ToolValidationError told users to "check
    # required fields" for a fault they did not cause and a retry would likely
    # clear, and made a transient failure look permanent.
    if isinstance(exc, httpx.TimeoutException) or any(h in msg for h in _TIMEOUT_HINTS):
        return ToolError(str(exc), code="connector_timeout")
    if isinstance(exc, (httpx.TransportError, OSError)) or any(h in msg for h in _TRANSPORT_HINTS):
        return ToolError(str(exc))
    return ToolValidationError(str(exc))


def _audit_resource_id(ctx: ToolContext) -> str:
    if ctx.task_id:
        return ctx.task_id
    if ctx.run_id:
        return ctx.run_id
    return ctx.org_id


def _audit_resource_type(ctx: ToolContext) -> str:
    if ctx.task_id or ctx.agent_id:
        return "agent_task"
    return RESOURCE_TYPE_WORKFLOW_RUN


# Of a failure's details, the ones that say how it failed and nothing of what was sent.
_DETAILS_TO_RECORD = frozenset({"requires_reconciliation", "underlying_code", "attempt", "reason", "status_code"})


def _audit_metadata(ctx: ToolContext, action: str, connector_id: str | None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "action": action,
        "connector_id": connector_id,
        "step_id": ctx.step_id,
    }
    if ctx.agent_id:
        meta["agent_id"] = ctx.agent_id
    if ctx.task_id:
        meta["task_id"] = ctx.task_id
    if ctx.run_id:
        meta["run_id"] = ctx.run_id
    if getattr(ctx, "plan_id", None):
        meta["plan_id"] = ctx.plan_id
    try:
        from uuid import UUID

        UUID(str(ctx.actor_id))
        meta["execution_actor_source"] = "authenticated_user"
    except (TypeError, ValueError):
        meta["execution_actor_source"] = "unattributable_label"
    proof = getattr(ctx, "preflight_result", None)
    if proof is not None:
        meta["preflight_status"] = getattr(proof, "status", None)
        meta["preflight_duration_ms"] = getattr(proof, "duration_ms", None)
        meta["spec_revision"] = getattr(proof, "spec_revision", None)
        meta["capability_id"] = getattr(proof, "capability_id", None)
        meta["turn_id"] = getattr(proof, "turn_id", None)
        if getattr(proof, "plan_id", None):
            meta["plan_id"] = proof.plan_id
        if getattr(proof, "step_id", None):
            meta["step_id"] = proof.step_id
        meta["provider_invoked"] = True
    if extra:
        meta.update(extra)
    return meta


def _write_tool_audit(
    ctx: ToolContext,
    action: str,
    connector_id: str | None,
    audit_action: str,
    extra: dict[str, Any] | None = None,
) -> None:
    write_audit_event(
        ctx.client,
        ctx.org_id,
        ctx.actor_id,
        action=audit_action,
        resource_type=_audit_resource_type(ctx),
        resource_id=_audit_resource_id(ctx),
        metadata=_audit_metadata(ctx, action, connector_id, extra),
    )


def _enforce_tool_rate_limit(
    ctx: ToolContext,
    connector_type: str,
    connector_id: str,
) -> None:
    step_type = ctx.step_type or connector_type
    enforce_rate_limit(ctx.client, ctx.org_id, step_type, connector_type, connector_id)


def _hubspot_connector_and_token(
    ctx: ToolContext, params: dict[str, Any], *, admit_read=None, expected_deal_hub: str | None = None,
) -> tuple[str, str]:
    if ctx.settings.disable_connectors:
        raise ToolValidationError("Connectors are disabled")
    connector_id = params.get("connector_id") or ctx.connector_id
    conn = None
    if connector_id:
        conn = get_connector(ctx.client, ctx.org_id, str(connector_id), environment_name=ctx.environment_name)
    else:
        conn = get_connector_by_type(ctx.client, ctx.org_id, "hubspot", environment_name=ctx.environment_name)
    if not conn:
        from app.services.tool_types import ToolConnectorNotConnectedError

        raise ToolConnectorNotConnectedError("No active HubSpot connector found for org")
    cid = str(conn["id"])
    if admit_read is None:
        _enforce_tool_rate_limit(ctx, "hubspot", cid)
    elif not admit_read(cid):
        raise ToolRateLimitedError("Scoped contact search admission unavailable")
    token, err = ensure_hubspot_access_token(
        ctx.client,
        ctx.org_id,
        cid,
        ctx.settings,
        environment_name=conn.get("environment") or ctx.environment_name,
        **({"expected_deal_hub": expected_deal_hub} if expected_deal_hub is not None else {}),
    )
    if err or not token:
        raise ToolAuthExpiredError(err or "HubSpot OAuth not connected")
    return cid, token


def _hubspot_hub_id(ctx: ToolContext, connector_id: str) -> str | None:
    """Portal id for deep links — never invent portal-less HubSpot URLs without this."""
    from app.connectors.hubspot_oauth import load_oauth_tokens
    from app.services.hubspot_urls import extract_hub_id

    conn = get_connector(ctx.client, ctx.org_id, connector_id, environment_name=ctx.environment_name)
    tokens = None
    try:
        tokens = load_oauth_tokens(ctx.client, connector_id, ctx.settings, org_id=ctx.org_id)
    except Exception:  # noqa: BLE001
        tokens = None
    return extract_hub_id((conn or {}).get("config"), tokens, conn)


def _handle_hubspot_error(exc: HubSpotAPIError) -> ToolError:
    status = exc.status_code
    if status == 429:
        return ToolRateLimitedError(str(exc))
    if status == 401:
        return ToolAuthExpiredError(str(exc))
    if status == 403:
        return ToolPermissionDeniedError(str(exc))
    if status is not None and 400 <= status < 500:
        return ToolValidationError(str(exc))
    # A missing status code means the reply never arrived — a timeout or a
    # transport failure — and 5xx means HubSpot itself failed. Neither is the
    # caller's parameters, so classifying them as validation_error tells the
    # user to "check required fields" for something that was never wrong, and
    # hides a retryable fault behind a permanent-sounding one.
    text = str(exc).lower()
    if status is None and ("timeout" in text or "timed out" in text):
        return ToolError(str(exc), code="connector_timeout")
    return ToolError(str(exc))


def _hubspot_evidence(record_type: str, token: str, record_id: str) -> dict[str, Any] | None:
    """Normalized source-of-record evidence (stage outcome, amounts, lifecycle) for verification."""
    from app.connectors import hubspot_evidence

    readers = {
        "contact": hubspot_evidence.fetch_contact_evidence,
        "deal": hubspot_evidence.fetch_deal_evidence,
        "company": hubspot_evidence.fetch_company_evidence,
        "meeting": hubspot_evidence.fetch_meeting_evidence,
    }
    try:
        return readers[record_type](token, record_id)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc


def _exec_hubspot_contacts_outreach(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Delivered/reply evidence for one contact. Unknown counts stay None, never 0."""
    from app.connectors.hubspot_evidence import fetch_contact_outreach_evidence

    cid, token = _hubspot_connector_and_token(ctx, params)
    contact_id = str(params.get("contact_id") or params.get("contactId") or "").strip()
    if not contact_id:
        raise ToolValidationError("hubspot.contacts.outreach requires contact_id")
    since = params.get("since") or params.get("since_iso")
    try:
        evidence = fetch_contact_outreach_evidence(token, contact_id, since_iso=str(since) if since else None)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    delivered = evidence.get("delivered_count")
    replies = evidence.get("reply_count")
    evidence["summary"] = (
        f"Contact {contact_id}: delivered={'unknown' if delivered is None else delivered}, "
        f"replies={'unknown' if replies is None else replies}"
    )
    return NormalizedResult(
        success=True,
        action="hubspot.contacts.outreach",
        connector_id=cid,
        data={"evidence": evidence, "id": contact_id, "summary": evidence["summary"]},
    )


def _exec_hubspot_contacts_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    try:
        data = get_contact(
            token,
            contact_id=params.get("contact_id") or params.get("contactId"),
            email=params.get("email"),
            properties=params.get("properties"),
        )
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    payload: dict[str, Any] = {"contact": data}
    contact_id = str(params.get("contact_id") or params.get("contactId") or (data or {}).get("id") or "").strip()
    if params.get("include_evidence") and contact_id:
        payload["evidence"] = _hubspot_evidence("contact", token, contact_id)
    return NormalizedResult(
        success=True,
        action="hubspot.contacts.get",
        connector_id=cid,
        data=payload,
    )


def _exec_hubspot_contacts_update(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    contact_id = params.get("contact_id") or params.get("contactId")
    properties = values_to_send("hubspot.contacts.update", params, params.get("properties"))
    if not isinstance(properties, dict) or not properties:
        raise ToolValidationError("hubspot.contacts.update requires properties object")
    try:
        data = update_contact(token, str(contact_id), properties)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.contacts.update",
        connector_id=cid,
        data={"contact": data},
    )


def _exec_hubspot_notes_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    body = str(params.get("body") or params.get("note") or "")
    try:
        data = create_note(
            token,
            body=body,
            contact_id=params.get("contact_id") or params.get("contactId"),
            deal_id=params.get("deal_id") or params.get("dealId"),
            company_id=params.get("company_id") or params.get("companyId"),
        )
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.notes.create",
        connector_id=cid,
        data={"note": data},
    )


_TASK_FIELDS = ("company_id", "subject", "body", "due_at")


def _exec_hubspot_tasks_prepare(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """The task as it would be made, for the person who looks after the company now. Nothing is made."""
    cid, token = _hubspot_connector_and_token(ctx, params)
    task = {name: str(params.get(name) or "").strip() for name in _TASK_FIELDS}
    if missing := [name for name, value in task.items() if not value]:
        raise ToolValidationError(f"hubspot.tasks.prepare requires {', '.join(missing)}")
    try:
        company = get_company(token, company_id=task["company_id"], properties=["name", "hubspot_owner_id"])
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    told = company.get("properties") or {}
    owner = str(told.get("hubspot_owner_id") or "").strip()
    if str(company.get("id") or "") != task["company_id"] or not owner:
        raise ToolValidationError("This company has no owner in HubSpot, so there's nobody to give the task to")
    return NormalizedResult(success=True, action="hubspot.tasks.prepare", connector_id=cid,
                            data={**task, "owner_id": owner, "company_name": told.get("name"), "connector_id": cid,
                                  "summary": f"A task for the owner of {told.get('name') or 'this company'} is ready"})


def _exec_hubspot_tasks_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    try:
        task = hubspot_create_task(token, owner_id=str(params.get("owner_id") or ""), **{name: str(params.get(name) or "") for name in _TASK_FIELDS})
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(success=True, action="hubspot.tasks.create", connector_id=cid,
                            data={"task": task, "task_id": str(task.get("id") or ""), "company_id": str(params["company_id"])})


def _exec_hubspot_tasks_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    task_id = str(params.get("task_id") or params.get("taskId") or "").strip()
    if not task_id:
        raise ToolValidationError("hubspot.tasks.get requires task_id")
    try:
        task = hubspot_get_task(token, task_id)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(success=True, action="hubspot.tasks.get", connector_id=cid, data={"task": task})


def _exec_hubspot_notes_delete(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    note_id = params.get("note_id") or params.get("noteId")
    if not note_id:
        raise ToolValidationError("hubspot.notes.delete requires note_id")
    try:
        delete_note(token, str(note_id))
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.notes.delete",
        connector_id=cid,
        data={"note_id": str(note_id), "deleted": True},
    )


def _exec_hubspot_deals_update_stage(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    deal_id = params.get("deal_id") or params.get("dealId")
    dealstage = params.get("dealstage") or params.get("stage")
    try:
        from app.services.outcome_attribution_service import maybe_record_hubspot_deal_outcome_baseline

        maybe_record_hubspot_deal_outcome_baseline(
            ctx,
            deal_id=str(deal_id),
            action_type="hubspot.deals.update_stage",
            token=token,
        )
        data = update_deal_stage(token, str(deal_id), str(dealstage))
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.deals.update_stage",
        connector_id=cid,
        data={"deal": data},
    )


def _exec_hubspot_contacts_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    properties = params.get("properties")
    if not isinstance(properties, dict) or not properties:
        raise ToolValidationError("hubspot.contacts.create requires properties object")
    try:
        data = create_contact(token, properties)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    contact_id = str((data or {}).get("id") or (data or {}).get("contactId") or "").strip() or None
    return NormalizedResult(
        success=True,
        action="hubspot.contacts.create",
        connector_id=cid,
        data={"contact": data, "contact_id": contact_id, "id": contact_id},
    )


def _exec_hubspot_contacts_delete(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    contact_id = params.get("contact_id") or params.get("contactId")
    if not contact_id:
        raise ToolValidationError("hubspot.contacts.delete requires contact_id")
    try:
        delete_contact(token, str(contact_id))
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.contacts.delete",
        connector_id=cid,
        data={"contact_id": str(contact_id), "deleted": True},
    )


_HUBSPOT_TEXT_SEARCH_PROPERTIES: dict[str, tuple[str, ...]] = {
    "contacts": ("email", "firstname", "lastname", "company"),
    "deals": ("dealname",),
    "companies": ("name", "domain"),
    "tickets": ("subject",),
}


def _hubspot_text_filter_groups(object_type: str, query: str) -> list[dict[str, Any]]:
    """Turn the advertised `query` parameter into filterGroups HubSpot accepts.

    HubSpot ORs groups and ANDs the filters inside a group, so one group per
    property gives "matches any of these".
    """
    props = _HUBSPOT_TEXT_SEARCH_PROPERTIES.get(object_type) or ("name",)
    return [
        {"filters": [{"propertyName": prop, "operator": "CONTAINS_TOKEN", "value": query}]}
        for prop in props
    ]


def _resolve_hubspot_search(
    object_type: str, params: dict[str, Any]
) -> list[dict[str, Any]] | None:
    """Resolve a catalog search call into something the vendor will accept.

    The catalog advertises these searches with `required: []` and an optional
    `query`, so a model following that schema legitimately sends `query` alone,
    or no criteria at all. Both used to be rejected outright by the executor,
    which is a contract the caller was never shown. Honour the advertised shape
    instead: build the vendor filter from `query`, and return None for a
    criteria-less search so the caller can serve it from the list endpoint,
    which is what an unfiltered search actually means.
    """
    filter_groups = params.get("filter_groups") or params.get("filterGroups")
    if isinstance(filter_groups, list) and filter_groups:
        return filter_groups
    for key in ("query", "q", "search", "search_term", "keyword"):
        raw = params.get(key)
        if isinstance(raw, str) and raw.strip():
            return _hubspot_text_filter_groups(object_type, raw.strip())
    return None


def _exec_hubspot_planning_contacts(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.dispatch import connector_capacity
    from app.services.objective_execution_scope import active_environment_id
    from app.services.objective_qualified_contact_trend import (
        ContactCensusWindow, qualified_contact_filter, qualified_contact_trend, _FIELDS,
    )
    from app.services.planning_batch_scope import PlanningBatchScope, admit_planning_request

    action = "hubspot.contacts.search"
    scope = ctx.planning_batch_scope
    request = ctx.planning_contact_census
    def unavailable():
        return NormalizedResult(success=False, action=action, error_code="PLANNING_CONTACT_EVIDENCE_UNAVAILABLE")
    if (not isinstance(scope, PlanningBatchScope) or not scope.matches(ctx)
            or not isinstance(request, tuple) or len(request) != 2
            or not isinstance(request[0], ContactCensusWindow) or not isinstance(request[1], str)):
        return unavailable()
    window, pinned = request
    limit = params.get("limit")
    filters = qualified_contact_filter(window)
    if (not pinned or params.get("connector_id") != pinned or _resolve_hubspot_search("contacts", params) != filters
            or type(limit) is not int or not 1 <= limit <= 100):
        return unavailable()

    def workspace():
        return active_environment_id(ctx.client,ctx.org_id,ctx.environment_name)

    def admit(cid):
        _, refill = connector_capacity("hubspot")
        return (cid == pinned and refill > 0 and admit_planning_request(
            scope,ctx,active_workspace=workspace,
            debit=lambda: _enforce_tool_rate_limit(ctx,"hubspot",cid),
            rate_denied=RateLimitError,retry_interval=1.0/refill,
        ) > 0)

    import time

    try:
        cid, token = _hubspot_connector_and_token(ctx,params,admit_read=admit)
        if cid != pinned or workspace() != scope.workspace or not scope.matches(ctx):
            return unavailable()
        remaining = scope.deadline - time.monotonic()
        if remaining <= 0:
            return unavailable()
        page = search_contacts(token,filter_groups=filters,properties=list(_FIELDS),
                               limit=limit,request_timeout=remaining)
        if workspace() != scope.workspace or not scope.matches(ctx):
            return unavailable()
    except (HubSpotAPIError, RateLimitError, ToolError):
        return unavailable()
    verified = qualified_contact_trend(page,window=window,scope=f"{ctx.org_id}/{scope.workspace}",
                                       connector=pinned,returned_connector=cid,limit=limit)
    if verified is None:
        return unavailable()
    return NormalizedResult(success=True,action=action,connector_id=cid,planning_contact_trend=verified)


def _exec_hubspot_contacts_search(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    if ctx.planning_contact_census is not None:
        return _exec_hubspot_planning_contacts(ctx,params)
    cid, token = _hubspot_connector_and_token(ctx, params)
    limit = int(params.get("limit") or 10)
    list_all = bool(params.get("list_all") or params.get("listAll"))
    filter_groups = _resolve_hubspot_search("contacts", params)
    try:
        if list_all or filter_groups is None:
            data = list_contacts(token, properties=params.get("properties"), limit=limit)
        else:
            data = search_contacts(
                token,
                filter_groups=filter_groups,
                properties=params.get("properties"),
                limit=limit,
            )
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    contacts = data.get("results") or []
    normalized = [
        {
            "id": row.get("id"),
            "properties": row.get("properties") or {},
        }
        for row in contacts
        if isinstance(row, dict)
    ]
    from app.services.hubspot_urls import resolve_search_or_list_result_url

    result_url = resolve_search_or_list_result_url(
        _hubspot_hub_id(ctx, cid),
        object_type="contacts",
        records=normalized,
    )
    payload: dict[str, Any] = {
        "contacts": normalized,
        "total": data.get("total", len(normalized)),
        "search": data,
        "summary": f"Found {len(normalized)} HubSpot contact(s)",
    }
    if result_url:
        payload["result_url"] = result_url
    return NormalizedResult(
        success=True,
        action="hubspot.contacts.search",
        connector_id=cid,
        data=payload,
    )


def _exec_hubspot_contacts_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """List recent contacts (GET /crm/v3/objects/contacts) — Batch 1 expansion."""
    cid, token = _hubspot_connector_and_token(ctx, params)
    limit = int(params.get("limit") or 10)
    try:
        data = list_contacts(token, properties=params.get("properties"), limit=limit)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    contacts = data.get("results") or []
    normalized = [
        {"id": row.get("id"), "properties": row.get("properties") or {}}
        for row in contacts
        if isinstance(row, dict)
    ]
    from app.services.hubspot_urls import resolve_search_or_list_result_url

    result_url = resolve_search_or_list_result_url(
        _hubspot_hub_id(ctx, cid),
        object_type="contacts",
        records=normalized,
    )
    payload: dict[str, Any] = {
        "contacts": normalized,
        "total": len(normalized),
        "paging": data.get("paging"),
        "summary": f"Listed {len(normalized)} HubSpot contact(s)",
    }
    if result_url:
        payload["result_url"] = result_url
    return NormalizedResult(
        success=True,
        action="hubspot.contacts.list",
        connector_id=cid,
        data=payload,
    )


def _exec_hubspot_associations_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Associate two CRM objects (PUT associations/default) — Batch 1 expansion."""
    cid, token = _hubspot_connector_and_token(ctx, params)
    from_type = str(params.get("from_type") or params.get("fromType") or "").strip()
    from_id = str(params.get("from_id") or params.get("fromId") or "").strip()
    to_type = str(params.get("to_type") or params.get("toType") or "").strip()
    to_id = str(params.get("to_id") or params.get("toId") or "").strip()
    if not from_type or not from_id or not to_type or not to_id:
        raise ToolValidationError(
            "hubspot.associations.create requires from_type, from_id, to_type, to_id"
        )
    try:
        data = create_association(
            token,
            from_type=from_type,
            from_id=from_id,
            to_type=to_type,
            to_id=to_id,
        )
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    from app.services.hubspot_urls import record_url

    result_url = record_url(_hubspot_hub_id(ctx, cid), object_type=to_type, record_id=to_id)
    assoc_payload: dict[str, Any] = {
        "association": data if isinstance(data, dict) else {"raw": data},
        "from_type": from_type,
        "from_id": from_id,
        "to_type": to_type,
        "to_id": to_id,
        "summary": f"Associated {from_type}/{from_id} → {to_type}/{to_id}",
    }
    if result_url:
        assoc_payload["result_url"] = result_url
    return NormalizedResult(
        success=True,
        action="hubspot.associations.create",
        connector_id=cid,
        data=assoc_payload,
    )


def _exec_hubspot_deals_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    deal_id = params.get("deal_id") or params.get("dealId")
    source = getattr(ctx, "expected_measurement_source", None)
    if source is not None and getattr(ctx, "step_id", None) == "stale_run_reconcile":
        if (not source.get("account") or source.get("record_id") != deal_id
                or source.get("connector_id") != params.get("connector_id")
                or source.get("environment") != ctx.environment_name
                or params.get("properties") != ["hs_next_step"]):
            raise ToolValidationError("Deal recovery source changed")
        cid, token = _hubspot_connector_and_token(ctx, params, expected_deal_hub=source["account"])
    else:
        cid, token = _hubspot_connector_and_token(ctx, params)
    if not deal_id:
        raise ToolValidationError("hubspot.deals.get requires deal_id")
    try:
        data = get_deal(token, str(deal_id), properties=params.get("properties"))
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    payload: dict[str, Any] = {"deal": data}
    if params.get("include_evidence"):
        payload["evidence"] = _hubspot_evidence("deal", token, str(deal_id))
    return NormalizedResult(
        success=True,
        action="hubspot.deals.get",
        connector_id=cid,
        data=payload,
    )


def _exec_hubspot_deals_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    properties = params.get("properties")
    if not isinstance(properties, dict) or not properties:
        raise ToolValidationError("hubspot.deals.create requires properties object")
    try:
        data = create_deal(
            token,
            properties,
            contact_id=params.get("contact_id") or params.get("contactId"),
        )
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.deals.create",
        connector_id=cid,
        data={"deal": data},
    )


def _exec_hubspot_deals_delete(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    deal_id = params.get("deal_id") or params.get("dealId")
    if not deal_id:
        raise ToolValidationError("hubspot.deals.delete requires deal_id")
    try:
        delete_deal(token, str(deal_id))
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.deals.delete",
        connector_id=cid,
        data={"deal_id": str(deal_id), "deleted": True},
    )


def _exec_hubspot_deals_update(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    deal_id = params.get("deal_id") or params.get("dealId")
    properties = values_to_send("hubspot.deals.update", params, params.get("properties"))
    if not deal_id:
        raise ToolValidationError("hubspot.deals.update requires deal_id")
    if not isinstance(properties, dict) or not properties:
        raise ToolValidationError("hubspot.deals.update requires properties object")
    try:
        from app.services.outcome_attribution_service import maybe_record_hubspot_deal_outcome_baseline

        maybe_record_hubspot_deal_outcome_baseline(
            ctx,
            deal_id=str(deal_id),
            action_type="hubspot.deals.update",
            token=token,
        )
        data = update_deal(token, str(deal_id), properties)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.deals.update",
        connector_id=cid,
        data={"deal": data},
    )


def _exec_hubspot_lists_add_contact(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    list_id = params.get("list_id") or params.get("listId")
    contact_id = params.get("contact_id") or params.get("contactId")
    if not list_id or not contact_id:
        raise ToolValidationError("hubspot.lists.add_contact requires list_id and contact_id")
    try:
        data = add_contact_to_list(token, str(list_id), str(contact_id))
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.lists.add_contact",
        connector_id=cid,
        data={
            "membership": data,
            "list_id": str(list_id),
            "contact_id": str(contact_id),
            # Membership proof for list-populate honesty (count > 0).
            "added_count": 1,
            "contact_count": 1,
        },
    )


def _exec_hubspot_lists_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Read HubSpot list metadata + membership for F6 population verify."""
    cid, token = _hubspot_connector_and_token(ctx, params)
    list_id = params.get("list_id") or params.get("listId") or params.get("id")
    if not list_id:
        raise ToolValidationError("hubspot.lists.get requires list_id")
    limit = int(params.get("limit") or 100)
    try:
        list_payload = hubspot_get_list(token, str(list_id))
        memberships = hubspot_get_list_memberships(token, str(list_id), limit=limit)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc

    list_obj = list_payload.get("list") if isinstance(list_payload, dict) else None
    if not isinstance(list_obj, dict) and isinstance(list_payload, dict):
        list_obj = list_payload

    results = []
    if isinstance(memberships, dict):
        raw_results = memberships.get("results")
        if isinstance(raw_results, list):
            results = [r for r in raw_results if isinstance(r, dict)]

    size: int | None = None
    if isinstance(memberships, dict) and memberships.get("total") is not None:
        try:
            size = int(memberships.get("total"))
        except (TypeError, ValueError):
            size = None
    if size is None and isinstance(list_obj, dict):
        for key in ("size", "membershipCount", "hs_list_size"):
            if list_obj.get(key) is not None:
                try:
                    size = int(list_obj.get(key))
                    break
                except (TypeError, ValueError):
                    pass
        addl = list_obj.get("additionalProperties")
        if size is None and isinstance(addl, dict) and addl.get("hs_list_size") is not None:
            try:
                size = int(addl.get("hs_list_size"))
            except (TypeError, ValueError):
                size = None
    if size is None:
        size = len(results)

    from app.services.hubspot_urls import list_membership_url

    result_url = list_membership_url(_hubspot_hub_id(ctx, cid), list_id=str(list_id))
    return NormalizedResult(
        success=True,
        action="hubspot.lists.get",
        connector_id=cid,
        data={
            "list_id": str(list_id),
            "list": list_obj if isinstance(list_obj, dict) else list_payload,
            "memberships": results,
            "size": int(size),
            "membershipCount": int(size),
            "contact_count": int(size),
            "member_count": int(size),
            "result_url": result_url,
        },
    )


def _exec_hubspot_lists_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.hubspot import (
        create_list as hubspot_create_list,
        normalize_hubspot_list_processing_type,
    )

    cid, token = _hubspot_connector_and_token(ctx, params)
    name = params.get("name") or params.get("list_name") or params.get("listName")
    if not name:
        raise ToolValidationError("hubspot.lists.create requires name")

    processing_type = normalize_hubspot_list_processing_type(
        params.get("processing_type") or params.get("processingType") or "MANUAL"
    )
    try:
        data = hubspot_create_list(
            token,
            str(name),
            object_type_id=str(params.get("object_type_id") or params.get("objectTypeId") or "0-1"),
            processing_type=processing_type,
        )
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    list_id = str((data or {}).get("listId") or (data or {}).get("list", {}).get("listId") or (data or {}).get("id") or "")
    from app.services.hubspot_urls import list_membership_url

    result_url = list_membership_url(_hubspot_hub_id(ctx, cid), list_id=list_id)
    try:
        from app.services.intelligence_pack_tools import emit_pack_source_notification

        emit_pack_source_notification(
            ctx,
            title=f"HubSpot list created: {name}",
            body=f"Created HubSpot list {list_id or name}",
            result_url=result_url,
            action="hubspot.lists.create",
        )
    except Exception:  # noqa: BLE001
        pass
    return NormalizedResult(
        success=True,
        action="hubspot.lists.create",
        connector_id=cid,
        data={"list": data, "list_id": list_id or None, "result_url": result_url},
    )


def _exec_hubspot_sequences_enroll(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    try:
        data = enroll_contact_in_sequence(
            token,
            contact_id=str(params.get("contact_id") or params.get("contactId")),
            sequence_id=str(params.get("sequence_id") or params.get("sequenceId")),
            sender_email=params.get("sender_email") or params.get("senderEmail"),
        )
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.sequences.enroll",
        connector_id=cid,
        data={"enrollment": data},
    )


def _exec_hubspot_companies_search(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    filter_groups = _resolve_hubspot_search("companies", params)
    try:
        if filter_groups is None:
            data = list_companies(
                token,
                properties=params.get("properties"),
                limit=int(params.get("limit", 10)),
            )
        else:
            data = search_companies(
                token,
                filter_groups=filter_groups,
                properties=params.get("properties"),
                limit=int(params.get("limit", 10)),
            )
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.companies.search",
        connector_id=cid,
        data=data,
    )


def _exec_hubspot_pipelines_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    try:
        data = list_deal_pipelines(token)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    from app.services.hubspot_urls import pipelines_url

    result_url = pipelines_url(_hubspot_hub_id(ctx, cid))
    if isinstance(data, dict):
        payload = {**data}
    else:
        payload = {"pipelines": data}
    if result_url:
        payload["result_url"] = result_url
    from app.connectors.hubspot_evidence import stage_catalog

    # crm.pipeline.stages.read: stage identity, closed state and order in vendor-neutral fields, with
    # the connection this read ran on, so a stage guard never reads HubSpot's own field names.
    payload["stage_catalog"] = {"vendor": "hubspot", "connector_id": cid,
                                "pipelines": stage_catalog(data)}
    try:
        from app.services.intelligence_pack_tools import emit_pack_source_notification

        pipelines = payload.get("pipelines") or payload.get("results") or []
        count = len(pipelines) if isinstance(pipelines, list) else 0
        emit_pack_source_notification(
            ctx,
            title="HubSpot pipelines listed",
            body=f"Listed {count} deal pipeline(s)",
            result_url=result_url,
            action="hubspot.pipelines.list",
        )
    except Exception:  # noqa: BLE001
        pass
    return NormalizedResult(
        success=True,
        action="hubspot.pipelines.list",
        connector_id=cid,
        data=payload,
    )


def _exec_hubspot_tickets_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    properties = params.get("properties")
    if not isinstance(properties, dict) or not properties:
        raise ToolValidationError("hubspot.tickets.create requires properties object")
    try:
        data = hubspot_create_ticket(token, properties)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.tickets.create",
        connector_id=cid,
        data={"ticket": data},
    )


def _hubspot_max_records(params: dict[str, Any], *, cap: int = 10000) -> int | None:
    raw = params.get("max_records") if params.get("max_records") is not None else params.get("maxRecords")
    if raw is None or raw == "":
        return None
    try:
        return min(max(int(raw), 1), cap)
    except (TypeError, ValueError):
        raise ToolValidationError("max_records must be an integer") from None


def _exec_hubspot_deals_search(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    limit = int(params.get("limit") or 25)
    filter_groups = _resolve_hubspot_search("deals", params)
    max_records = _hubspot_max_records(params)
    open_only = params.get("open_only") is True
    if open_only and max_records is None:
        raise ToolValidationError("open_only requires a bounded paginated deal census")
    if max_records is not None:
        # Paginated census: follow the ``after`` cursor until exhausted or capped.
        try:
            page = hubspot_search_crm_objects_all(
                token,
                "deals",
                filter_groups=filter_groups,
                properties=params.get("properties")
                or ["dealname", "dealstage", "amount", "closedate", "pipeline", "createdate", "deal_currency_code"],
                max_records=max_records,
                **({"after": str(params["after"])} if params.get("after") else {}),
            )
        except HubSpotAPIError as exc:
            raise _handle_hubspot_error(exc) from exc
        results = list(page.get("results") or [])
        data = {
            "results": results,
            "total": page.get("total"),
            "pages": page.get("pages"),
            "truncated": bool(page.get("truncated")),
            **({"after": page["after"]} if page.get("after") else {}),
            "coverage": {
                "returned": len(results),
                "total_reported": page.get("total"),
                "complete": not bool(page.get("truncated")),
                "max_records": max_records,
            },
        }
        if open_only:
            from app.connectors.open_pipeline_evidence import filter_open_pipeline
            try:
                pipelines = list_deal_pipelines(token)
            except HubSpotAPIError as exc:
                raise _handle_hubspot_error(exc) from exc
            data = filter_open_pipeline(data, pipelines)
            # The open-record filter already read the provider's stage catalog
            # on this exact connection. Preserve that read-only evidence for
            # the existing Play's next-step selection; do not infer transition
            # authority or make another provider call.
            from app.connectors.hubspot_evidence import stage_catalog

            data["stage_catalog"] = {"vendor": "hubspot", "connector_id": cid,
                                     "pipelines": stage_catalog(pipelines)}
        return NormalizedResult(success=True, action="hubspot.deals.search", connector_id=cid, data=data)
    try:
        if filter_groups is None:
            data = list_deals(token, properties=params.get("properties"), limit=limit)
        else:
            data = search_deals(
                token,
                filter_groups=filter_groups,
                properties=params.get("properties"),
                limit=limit,
            )
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(success=True, action="hubspot.deals.search", connector_id=cid, data=data)


def _annotate_hubspot_planning_list_coverage(page: Any, requested_limit: int) -> Any:
    """Qualify a short terminal page from the trusted HubSpot list adapter only."""
    if not isinstance(page, dict) or type(requested_limit) is not int:
        return page
    # Leave explicit provider indicators untouched; don't invent counts or interpret malformed cursors.
    if any(key in page for key in ("coverage", "total", "next", "nextCursor", "next_cursor",
                                   "has_more", "hasMore", "truncated")):
        return page
    if "paging" in page and page["paging"] != {}:
        return page
    records = page.get("results")
    cap = min(max(requested_limit, 1), 100)
    if not isinstance(records, list) or not 0 < len(records) < cap:
        return page
    ids = [r.get("id") if isinstance(r, dict) else None for r in records]
    if not all(isinstance(rid, str) and rid.strip() for rid in ids) or len(set(ids)) != len(ids):
        return page
    return {**page, "coverage": {"complete": True, "returned": len(records)}}


def _exec_hubspot_deals_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    max_records = _hubspot_max_records(params)
    try:
        if max_records is not None:
            # Paginated census (unfiltered search follows the ``after`` cursor).
            page = hubspot_search_crm_objects_all(
                token,
                "deals",
                properties=["dealname", "dealstage", "amount", "closedate", "pipeline", "createdate", "deal_currency_code"],
                max_records=max_records,
            )
            results_all = list(page.get("results") or [])
            data = {
                "results": results_all,
                "total": page.get("total") if isinstance(page.get("total"), int) else len(results_all),
                "pages": page.get("pages"),
                "truncated": bool(page.get("truncated")),
                "coverage": {
                    "returned": len(results_all),
                    "total_reported": page.get("total"),
                    "complete": not bool(page.get("truncated")),
                    "max_records": max_records,
                },
            }
        else:
            limit = int(params.get("limit") or 25)
            data = list_deals(token, limit=limit)
            if ctx.planning_environment_id is not None:
                data = _annotate_hubspot_planning_list_coverage(data, limit)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    from app.services.hubspot_urls import resolve_search_or_list_result_url

    if isinstance(data, dict):
        payload: dict[str, Any] = {**data}
        results = payload.get("results") or payload.get("deals") or []
    else:
        results = data if isinstance(data, list) else []
        payload = {"results": results}
    records = [row for row in results if isinstance(row, dict)] if isinstance(results, list) else []
    result_url = resolve_search_or_list_result_url(
        _hubspot_hub_id(ctx, cid),
        object_type="deals",
        records=records,
    )
    # Provider payload cannot assert server-verified census evidence.
    payload.pop("planningVerifiedDeals", None)
    records_for_planning = None
    if ctx.planning_batch_scope is not None and max_records is None:
        from app.connectors.hubspot_evidence import fetch_deal_planning_evidence_batch
        from app.services.objective_execution_scope import active_environment_id
        from app.connectors.dispatch import connector_capacity
        from app.services.planning_batch_scope import admit_planning_request, collect_deal_planning_batch

        def workspace():
            return active_environment_id(ctx.client, ctx.org_id, ctx.environment_name)

        def fetch_batch(ids):
            _, refill_per_sec = connector_capacity("hubspot")
            if refill_per_sec <= 0:
                return None
            def admit():
                return admit_planning_request(
                    ctx.planning_batch_scope, ctx, active_workspace=workspace,
                    debit=lambda: _enforce_tool_rate_limit(ctx, "hubspot", cid),
                    rate_denied=RateLimitError, retry_interval=1.0 / refill_per_sec,
                )
            return fetch_deal_planning_evidence_batch(token, ids, admit=admit)

        try:
            records_for_planning = collect_deal_planning_batch(
                ctx=ctx, page=data, limit=limit, resolved_connector=cid,
                requested_connector=params.get("connector_id") or ctx.connector_id,
                active_workspace=workspace,
                fetch=fetch_batch,
            )
        except (HubSpotAPIError, RateLimitError, ToolError):
            # A refusal of the independent reread must not rerun the admitted
            # list or expose unverified evidence as a batch result.
            records_for_planning = None
    if result_url:
        payload["result_url"] = result_url
    try:
        from app.services.intelligence_pack_tools import emit_pack_source_notification

        count = len(records)
        emit_pack_source_notification(
            ctx,
            title="HubSpot deals listed",
            body=f"Listed {count} deal(s) for account health",
            result_url=result_url,
            action="hubspot.deals.list",
        )
    except Exception:  # noqa: BLE001
        pass
    return NormalizedResult(
        success=True, action="hubspot.deals.list", connector_id=cid,
        data=payload, planning_verified_deals=records_for_planning,
    )


def _exec_hubspot_companies_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    try:
        data = get_company(
            token,
            company_id=params.get("company_id"),
            domain=params.get("domain"),
        )
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    payload: dict[str, Any] = {"company": data}
    company_id = str(params.get("company_id") or (data or {}).get("id") or "").strip()
    if params.get("include_evidence") and company_id:
        payload["evidence"] = _hubspot_evidence("company", token, company_id)
    return NormalizedResult(success=True, action="hubspot.companies.get", connector_id=cid, data=payload)


def _exec_hubspot_tickets_search(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    limit = int(params.get("limit") or 25)
    filter_groups = _resolve_hubspot_search("tickets", params)
    try:
        if filter_groups is None:
            data = hubspot_list_tickets(token, properties=params.get("properties"), limit=limit)
        else:
            data = search_tickets(token, filter_groups=filter_groups, limit=limit)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(success=True, action="hubspot.tickets.search", connector_id=cid, data=data)


def _exec_hubspot_companies_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Create a company (POST /crm/v3/objects/companies) — Batch 1b."""
    cid, token = _hubspot_connector_and_token(ctx, params)
    properties = params.get("properties")
    if not isinstance(properties, dict) or not properties:
        properties = {}
        for key in ("name", "domain", "website", "industry", "phone", "city", "state", "country"):
            if params.get(key) is not None:
                properties[key] = params[key]
    if not properties:
        raise ToolValidationError("hubspot.companies.create requires properties (e.g. name/domain)")
    try:
        data = create_company(token, properties)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    company_id = str((data or {}).get("id") or "")
    from app.services.hubspot_urls import record_url

    result_url = record_url(_hubspot_hub_id(ctx, cid), object_type="companies", record_id=company_id)
    company_payload: dict[str, Any] = {
        "company": data,
        "company_id": company_id or None,
        "summary": f"Created HubSpot company {company_id or properties.get('name') or ''}".strip(),
    }
    if result_url:
        company_payload["result_url"] = result_url
    return NormalizedResult(
        success=True,
        action="hubspot.companies.create",
        connector_id=cid,
        data=company_payload,
    )


def _exec_hubspot_companies_update(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Update a company (PATCH /crm/v3/objects/companies/{id})."""
    cid, token = _hubspot_connector_and_token(ctx, params)
    company_id = str(params.get("company_id") or params.get("companyId") or params.get("id") or "").strip()
    if not company_id:
        raise ToolValidationError("hubspot.companies.update requires company_id")
    properties = params.get("properties")
    if not isinstance(properties, dict) or not properties:
        raise ToolValidationError("hubspot.companies.update requires properties object")
    try:
        data = hubspot_update_company(token, company_id, properties)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    from app.services.hubspot_urls import record_url

    result_url = record_url(_hubspot_hub_id(ctx, cid), object_type="companies", record_id=company_id)
    payload: dict[str, Any] = {
        "company": data,
        "company_id": company_id,
        "id": str((data or {}).get("id") or company_id),
        "updated_properties": sorted(str(k) for k in properties),
        "summary": f"Updated HubSpot company {company_id}",
    }
    if result_url:
        payload["result_url"] = result_url
    return NormalizedResult(success=True, action="hubspot.companies.update", connector_id=cid, data=payload)


def _exec_hubspot_meetings_search(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Search meeting engagements (optionally by associated contact/deal/company)."""
    from app.connectors.hubspot import association_filter_group

    cid, token = _hubspot_connector_and_token(ctx, params)
    if params.get("qualified_opportunity_evidence") is True:
        from app.connectors.hubspot_opportunity_candidate import read_opportunity_candidate

        try:
            evidence = read_opportunity_candidate(token, cid)
        except HubSpotAPIError as exc:
            raise _handle_hubspot_error(exc) from exc
        return NormalizedResult(success=True, action="hubspot.meetings.search", connector_id=cid, data=evidence)

    filter_groups = params.get("filter_groups") or params.get("filterGroups")
    if not (isinstance(filter_groups, list) and filter_groups):
        filter_groups = None
        for key, obj in (("contact_id", "contacts"), ("deal_id", "deals"), ("company_id", "companies")):
            if params.get(key):
                filter_groups = [association_filter_group(obj, str(params[key]))]
                break
    since_ms = params.get("since_ms")
    if since_ms is not None:
        try:
            since_filter = {"propertyName": "hs_meeting_start_time", "operator": "GTE", "value": str(int(since_ms))}
        except (TypeError, ValueError):
            raise ToolValidationError("since_ms must be epoch milliseconds") from None
        if filter_groups:
            filter_groups = [{"filters": list(g.get("filters") or []) + [since_filter]} for g in filter_groups]
        else:
            filter_groups = [{"filters": [since_filter]}]
    max_records = _hubspot_max_records(params, cap=2000) or int(params.get("limit") or 100)
    try:
        page = hubspot_search_meetings(token, filter_groups=filter_groups, max_records=max_records)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    meetings = [
        {"id": row.get("id"), "properties": row.get("properties") or {}}
        for row in (page.get("results") or [])
        if isinstance(row, dict)
    ]
    data = {
        "meetings": meetings,
        "results": meetings,
        "total": page.get("total"),
        "truncated": bool(page.get("truncated")),
        "summary": f"Found {len(meetings)} HubSpot meeting(s)",
    }
    return NormalizedResult(success=True, action="hubspot.meetings.search", connector_id=cid, data=data)


def _exec_hubspot_meetings_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    meeting_id = str(params.get("meeting_id") or params.get("meetingId") or params.get("id") or "").strip()
    if not meeting_id:
        raise ToolValidationError("hubspot.meetings.get requires meeting_id")
    try:
        data = hubspot_get_meeting(token, meeting_id)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.meetings.get",
        connector_id=cid,
        data={"meeting": data, "id": str((data or {}).get("id") or meeting_id)},
    )


def _exec_hubspot_emails_search(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Email engagements for a contact (direction, timestamp, status)."""
    cid, token = _hubspot_connector_and_token(ctx, params)
    contact_id = str(params.get("contact_id") or params.get("contactId") or "").strip()
    if not contact_id:
        raise ToolValidationError("hubspot.emails.search requires contact_id")
    since_ms = params.get("since_ms")
    try:
        since_val = int(since_ms) if since_ms not in (None, "") else None
    except (TypeError, ValueError):
        raise ToolValidationError("since_ms must be epoch milliseconds") from None
    max_records = _hubspot_max_records(params, cap=2000) or 500
    try:
        page = hubspot_search_contact_emails(token, contact_id, since_ms=since_val, max_records=max_records)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    emails = []
    for row in page.get("results") or []:
        if not isinstance(row, dict):
            continue
        props = row.get("properties") or {}
        emails.append(
            {
                "id": row.get("id"),
                "direction": props.get("hs_email_direction"),
                "timestamp": props.get("hs_timestamp"),
                "status": props.get("hs_email_status"),
                "subject": props.get("hs_email_subject"),
            }
        )
    data = {
        "contact_id": contact_id,
        "emails": emails,
        "total": page.get("total"),
        "truncated": bool(page.get("truncated")),
        "summary": f"Found {len(emails)} email engagement(s) for contact {contact_id}",
    }
    return NormalizedResult(success=True, action="hubspot.emails.search", connector_id=cid, data=data)


def _exec_hubspot_associations_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Read associations — GET /crm/v4/objects/{from}/{id}/associations/{to}."""
    cid, token = _hubspot_connector_and_token(ctx, params)
    from_type = str(params.get("from_type") or params.get("fromType") or "").strip()
    from_id = str(params.get("from_id") or params.get("fromId") or "").strip()
    to_type = str(params.get("to_type") or params.get("toType") or "").strip()
    if not from_type or not from_id or not to_type:
        raise ToolValidationError("hubspot.associations.list requires from_type, from_id, to_type")
    try:
        data = hubspot_list_associations(token, from_type=from_type, from_id=from_id, to_type=to_type)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    ids = list(data.get("ids") or [])
    return NormalizedResult(
        success=True,
        action="hubspot.associations.list",
        connector_id=cid,
        data={
            "from_type": from_type,
            "from_id": from_id,
            "to_type": to_type,
            "ids": ids,
            "results": data.get("results") or [],
            "total": len(ids),
            "summary": f"{len(ids)} {to_type} associated with {from_type} {from_id}",
        },
    )


def _exec_hubspot_owners_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """List CRM owners (GET /crm/v3/owners) — Batch 1b."""
    cid, token = _hubspot_connector_and_token(ctx, params)
    try:
        data = list_owners(
            token,
            limit=int(params.get("limit") or 100),
            archived=bool(params.get("archived") or False),
        )
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    results = (data or {}).get("results") if isinstance(data, dict) else data
    owners = results if isinstance(results, list) else []
    # Settings deep links are unreliable without portal context — omit vendor URL.
    return NormalizedResult(
        success=True,
        action="hubspot.owners.list",
        connector_id=cid,
        data={
            "owners": owners,
            "total": len(owners),
            "summary": f"Listed {len(owners)} HubSpot owner(s)",
        },
    )


def _exec_hubspot_tickets_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Get a ticket (GET /crm/v3/objects/tickets/{id}) — Batch 1b."""
    cid, token = _hubspot_connector_and_token(ctx, params)
    ticket_id = params.get("ticket_id") or params.get("ticketId")
    if not ticket_id:
        raise ToolValidationError("hubspot.tickets.get requires ticket_id")
    try:
        data = hubspot_get_ticket(token, str(ticket_id), properties=params.get("properties"))
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    from app.services.hubspot_urls import record_url

    result_url = record_url(_hubspot_hub_id(ctx, cid), object_type="tickets", record_id=str(ticket_id))
    ticket_payload: dict[str, Any] = {
        "ticket": data,
        "ticket_id": str(ticket_id),
        "summary": f"Fetched HubSpot ticket {ticket_id}",
    }
    if result_url:
        ticket_payload["result_url"] = result_url
    return NormalizedResult(
        success=True,
        action="hubspot.tickets.get",
        connector_id=cid,
        data=ticket_payload,
    )


def _exec_hubspot_campaigns_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    try:
        data = list_marketing_emails(token, limit=int(params.get("limit") or 25))
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    rows = data.get("results") if isinstance(data, dict) else []
    return NormalizedResult(
        success=True,
        action="hubspot.campaigns.list",
        connector_id=cid,
        data={"campaigns": rows or [], "count": len(rows or [])},
    )


def _exec_hubspot_campaigns_update(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _hubspot_connector_and_token(ctx, params)
    email_id = params.get("campaign_id") or params.get("campaignId") or params.get("email_id") or params.get("emailId")
    properties = params.get("properties")
    if not email_id:
        raise ToolValidationError("hubspot.campaigns.update requires campaign_id (marketing email id)")
    if not isinstance(properties, dict) or not properties:
        raise ToolValidationError("hubspot.campaigns.update requires properties object")
    try:
        data = update_marketing_email(token, str(email_id), properties)
    except HubSpotAPIError as exc:
        raise _handle_hubspot_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="hubspot.campaigns.update",
        connector_id=cid,
        data={"campaign": data},
    )


def _salesforce_connector_and_session(ctx: ToolContext, params: dict[str, Any], *, admit_read=None) -> tuple[str, str, str]:
    if ctx.settings.disable_connectors:
        raise ToolValidationError("Connectors are disabled")
    connector_id = params.get("connector_id") or ctx.connector_id
    conn = None
    if connector_id:
        conn = get_connector(ctx.client, ctx.org_id, str(connector_id), environment_name=ctx.environment_name)
    else:
        conn = get_connector_by_type(ctx.client, ctx.org_id, "salesforce", environment_name=ctx.environment_name)
    if not conn or str(conn.get("vendor") or conn.get("type") or "").lower() != "salesforce":
        from app.services.tool_types import ToolConnectorNotConnectedError

        raise ToolConnectorNotConnectedError("No active Salesforce connector found for org")
    cid = str(conn["id"])
    if admit_read is None:
        _enforce_tool_rate_limit(ctx, "salesforce", cid)
    elif not admit_read(cid):
        raise ToolRateLimitedError("Salesforce read admission unavailable")
    token, instance_url, err = ensure_salesforce_session(
        ctx.client,
        ctx.org_id,
        cid,
        ctx.settings,
        environment_name=conn.get("environment") or ctx.environment_name,
    )
    if err or not token or not instance_url:
        raise ToolAuthExpiredError(err or "Salesforce OAuth not connected")
    return cid, token, instance_url


def _handle_salesforce_error(exc: SalesforceAPIError) -> ToolError:
    if exc.status_code == 429:
        return ToolRateLimitedError(str(exc))
    if exc.status_code in {401, 403}:
        return ToolAuthExpiredError(str(exc))
    return ToolValidationError(str(exc))


def _exec_salesforce_leads_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    lead_id = params.get("lead_id") or params.get("leadId")
    if not lead_id:
        raise ToolValidationError("salesforce.leads.get requires lead_id")
    fields = params.get("fields")
    field_list = fields if isinstance(fields, list) else None
    try:
        data = get_lead(instance_url, token, str(lead_id), fields=field_list)
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="salesforce.leads.get",
        connector_id=cid,
        data={"lead": data},
    )


def _exec_salesforce_leads_update(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    lead_id = params.get("lead_id") or params.get("leadId")
    fields = values_to_send("salesforce.leads.update", params, params.get("fields") or params.get("properties"))
    if not lead_id:
        raise ToolValidationError("salesforce.leads.update requires lead_id")
    if not isinstance(fields, dict) or not fields:
        raise ToolValidationError("salesforce.leads.update requires fields object")
    try:
        data = update_lead(instance_url, token, str(lead_id), fields)
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="salesforce.leads.update",
        connector_id=cid,
        data={"lead": data or {"id": lead_id, "updated": True}},
    )


def _exec_salesforce_accounts_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    account_id = params.get("account_id") or params.get("accountId")
    if not account_id:
        raise ToolValidationError("salesforce.accounts.get requires account_id")
    fields = params.get("fields")
    field_list = fields if isinstance(fields, list) else None
    try:
        data = get_account(instance_url, token, str(account_id), fields=field_list)
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="salesforce.accounts.get",
        connector_id=cid,
        data={"account": data},
    )


def _exec_salesforce_opportunities_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    fields = params.get("fields") or params.get("properties")
    if not isinstance(fields, dict) or not fields:
        raise ToolValidationError("salesforce.opportunities.create requires fields object")
    try:
        data = create_opportunity(instance_url, token, fields)
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="salesforce.opportunities.create",
        connector_id=cid,
        data={"opportunity": data},
    )


def _exec_salesforce_opportunities_update_stage(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    opportunity_id = params.get("opportunity_id") or params.get("opportunityId")
    stage_name = params.get("stage_name") or params.get("stageName") or params.get("stage")
    if not opportunity_id:
        raise ToolValidationError("salesforce.opportunities.update_stage requires opportunity_id")
    if not stage_name:
        raise ToolValidationError("salesforce.opportunities.update_stage requires stage_name")
    try:
        data = update_opportunity_stage(instance_url, token, str(opportunity_id), str(stage_name))
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="salesforce.opportunities.update_stage",
        connector_id=cid,
        data={"opportunity": data or {"id": opportunity_id, "StageName": stage_name}},
    )


def _exec_salesforce_tasks_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    fields = params.get("fields") or params.get("properties")
    if not isinstance(fields, dict):
        fields = {}
    subject = params.get("subject")
    if subject and "Subject" not in fields:
        fields = {**fields, "Subject": str(subject)}
    who_id = params.get("who_id") or params.get("whoId")
    what_id = params.get("what_id") or params.get("whatId")
    if who_id and "WhoId" not in fields:
        fields = {**fields, "WhoId": str(who_id)}
    if what_id and "WhatId" not in fields:
        fields = {**fields, "WhatId": str(what_id)}
    description = params.get("description") or params.get("body")
    if description and "Description" not in fields:
        fields = {**fields, "Description": str(description)}
    status = params.get("status")
    if status and "Status" not in fields:
        fields = {**fields, "Status": str(status)}
    if not fields.get("Subject"):
        raise ToolValidationError("salesforce.tasks.create requires subject or fields.Subject")
    try:
        data = create_task(instance_url, token, fields)
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="salesforce.tasks.create",
        connector_id=cid,
        data={"task": data},
    )


def _exec_salesforce_leads_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    fields = params.get("fields") or params.get("properties")
    if not isinstance(fields, dict) or not fields:
        raise ToolValidationError("salesforce.leads.create requires fields object")
    try:
        data = create_lead(instance_url, token, fields)
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="salesforce.leads.create",
        connector_id=cid,
        data={"lead": data},
    )


def _exec_salesforce_leads_search(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    soql = params.get("soql")
    if soql and not isinstance(soql, str):
        raise ToolValidationError("salesforce.leads.search soql must be a string")
    if not soql and not any(params.get(k) for k in ("email", "company", "status")):
        raise ToolValidationError(
            "salesforce.leads.search requires soql or at least one of email, company, status"
        )
    try:
        data = search_leads(
            instance_url,
            token,
            soql=str(soql) if soql else None,
            email=params.get("email"),
            company=params.get("company"),
            status=params.get("status"),
            limit=int(params.get("limit") or 25),
        )
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="salesforce.leads.search",
        connector_id=cid,
        data={"results": data},
    )


def _exec_salesforce_contacts_search(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.salesforce import search_contacts

    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    soql = params.get("soql")
    if soql and not isinstance(soql, str):
        raise ToolValidationError("salesforce.contacts.search soql must be a string")
    name = params.get("name") or params.get("query") or params.get("q")
    if not soql and not any(params.get(k) for k in ("email",)) and not name:
        raise ToolValidationError(
            "salesforce.contacts.search requires soql, email, or name/query"
        )
    try:
        data = search_contacts(
            instance_url,
            token,
            soql=str(soql) if soql else None,
            email=params.get("email"),
            name=str(name) if name else None,
            limit=int(params.get("limit") or 25),
        )
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="salesforce.contacts.search",
        connector_id=cid,
        data={"results": data},
    )


def _exec_salesforce_query(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Arbitrary SOQL via Salesforce /query — Phase 1 Batch 1 read primitive."""
    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    if params.get("open_only") is True:
        if any(key in params for key in ("soql", "q", "query")):
            raise ToolValidationError("Open opportunity census does not accept caller-supplied SOQL")
        max_records = params.get("max_records")
        if type(max_records) is not int or not 1 <= max_records <= 10000:
            raise ToolValidationError("open_only requires a bounded paginated opportunity census")
        try:
            data = read_open_opportunities(instance_url, token, max_records=max_records)
        except SalesforceAPIError as exc:
            raise _handle_salesforce_error(exc) from exc
        return NormalizedResult(success=True, action="salesforce.query", connector_id=cid, data=data)
    soql = params.get("soql") or params.get("q") or params.get("query")
    if not soql or not isinstance(soql, str) or not soql.strip():
        raise ToolValidationError("salesforce.query requires soql (SOQL string)")
    try:
        data = query_soql(instance_url, token, soql.strip())
    except SalesforceAPIError as exc:
        if exc.status_code == 400 and "INVALID_FIELD" in str(exc.details):
            raise ToolValidationError(f"{exc} INVALID_FIELD") from exc
        raise _handle_salesforce_error(exc) from exc
    records = data.get("records") if isinstance(data, dict) else None
    count = len(records) if isinstance(records, list) else data.get("totalSize") if isinstance(data, dict) else None
    return NormalizedResult(
        success=True,
        action="salesforce.query",
        connector_id=cid,
        data={
            "results": data,
            "total_size": count,
            "summary": f"Salesforce SOQL returned {count if count is not None else 'n/a'} record(s)",
        },
    )


def _exec_salesforce_opportunities_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    opportunity_id = params.get("opportunity_id") or params.get("opportunityId")
    if not opportunity_id:
        raise ToolValidationError("salesforce.opportunities.get requires opportunity_id")
    fields = params.get("fields")
    field_list = fields if isinstance(fields, list) else None
    try:
        data = get_opportunity(instance_url, token, str(opportunity_id), fields=field_list)
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="salesforce.opportunities.get",
        connector_id=cid,
        data={"opportunity": data},
    )


def _validate_salesforce_shared_deal_update(params: dict[str, Any]) -> None:
    """The qualified existing-record Play can support an exact next step, not
    an unverified transition into another Sales Process/record-type stage.
    Direct Salesforce tools retain their existing, separately authorized contract.
    """
    record_id = params.get("deal_id")
    if not valid_opportunity_id(record_id) or any(
        params[key] != record_id for key in ("opportunity_id", "opportunityId") if key in params
    ):
        raise ToolValidationError("Shared CRM update requires one provider-returned opportunity ID")
    properties = params.get("properties")
    if ("clear_fields" in params or not isinstance(properties, dict) or set(properties) != {"NextStep"}
            or not isinstance(properties["NextStep"], str) or not properties["NextStep"].strip()
            or ("fields" in params and params["fields"] != properties)):
        raise ToolValidationError("Qualified shared Salesforce update requires only an exact NextStep")


def _exec_salesforce_opportunities_update(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    identifiers = [params[key] for key in ("opportunity_id", "opportunityId", "deal_id") if key in params]
    opportunity_id = identifiers[0] if identifiers else None
    if not opportunity_id or any(value != opportunity_id for value in identifiers):
        raise ToolValidationError("salesforce.opportunities.update requires one unambiguous opportunity_id")
    if "deal_id" in params:
        _validate_salesforce_shared_deal_update(params)
    if "fields" in params and "properties" in params and params["fields"] != params["properties"]:
        raise ToolValidationError("Conflicting Salesforce field payloads")
    fields = values_to_send("salesforce.opportunities.update", params, params.get("fields") or params.get("properties"))
    if not isinstance(fields, dict) or not fields:
        raise ToolValidationError("salesforce.opportunities.update requires fields object")
    try:
        data = update_opportunity(instance_url, token, str(opportunity_id), fields)
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="salesforce.opportunities.update",
        connector_id=cid,
        data={"opportunity": data or {"id": opportunity_id, "updated": True}},
    )


def _exec_salesforce_accounts_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    fields = params.get("fields") or params.get("properties")
    if not isinstance(fields, dict) or not fields:
        raise ToolValidationError("salesforce.accounts.create requires fields object")
    try:
        data = create_account(instance_url, token, fields)
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="salesforce.accounts.create",
        connector_id=cid,
        data={"account": data},
    )


def _exec_salesforce_accounts_update(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, instance_url = _salesforce_connector_and_session(ctx, params)
    account_id = params.get("account_id") or params.get("accountId")
    fields = values_to_send("salesforce.accounts.update", params, params.get("fields") or params.get("properties"))
    if not account_id:
        raise ToolValidationError("salesforce.accounts.update requires account_id")
    if not isinstance(fields, dict) or not fields:
        raise ToolValidationError("salesforce.accounts.update requires fields object")
    try:
        data = update_account(instance_url, token, str(account_id), fields)
    except SalesforceAPIError as exc:
        raise _handle_salesforce_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="salesforce.accounts.update",
        connector_id=cid,
        data={"account": data or {"id": account_id, "updated": True}},
    )


def _quickbooks_connector_and_session(ctx: ToolContext, params: dict[str, Any]) -> tuple[str, str, str]:
    if ctx.settings.disable_connectors:
        raise ToolValidationError("Connectors are disabled")
    connector_id = params.get("connector_id") or ctx.connector_id
    conn = None
    if connector_id:
        conn = get_connector(ctx.client, ctx.org_id, str(connector_id), environment_name=ctx.environment_name)
    else:
        conn = get_connector_by_type(ctx.client, ctx.org_id, "quickbooks", environment_name=ctx.environment_name)
    if not conn:
        from app.services.tool_types import ToolConnectorNotConnectedError

        raise ToolConnectorNotConnectedError("No active QuickBooks connector found for org")
    cid = str(conn["id"])
    _enforce_tool_rate_limit(ctx, "quickbooks", cid)
    token, _realm, api_base, err = ensure_quickbooks_session(
        ctx.client,
        ctx.org_id,
        cid,
        ctx.settings,
        environment_name=conn.get("environment") or ctx.environment_name,
    )
    if err or not token or not api_base:
        raise ToolAuthExpiredError(err or "QuickBooks OAuth not connected")
    return cid, token, api_base


def _handle_quickbooks_error(exc: QuickBooksAPIError) -> ToolError:
    if exc.status_code == 429:
        return ToolRateLimitedError(str(exc))
    if exc.status_code in {401, 403}:
        return ToolAuthExpiredError(str(exc))
    return ToolValidationError(str(exc))


def _exec_quickbooks_invoices_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    try:
        data = quickbooks_list_invoices(
            api_base,
            token,
            max_results=int(params.get("max_results") or params.get("limit") or 25),
            start_position=int(params.get("start_position") or params.get("startPosition") or 1),
        )
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.invoices.list",
        connector_id=cid,
        data={"queryResponse": data.get("QueryResponse") or data},
    )


def _exec_quickbooks_invoices_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    invoice_id = params.get("invoice_id") or params.get("invoiceId")
    if not invoice_id:
        raise ToolValidationError("quickbooks.invoices.get requires invoice_id")
    try:
        data = get_invoice(api_base, token, str(invoice_id))
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.invoices.get",
        connector_id=cid,
        data={"invoice": data.get("Invoice") or data},
    )


def _exec_quickbooks_payments_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    try:
        data = list_payments(
            api_base,
            token,
            max_results=int(params.get("max_results") or params.get("limit") or 25),
            start_position=int(params.get("start_position") or params.get("startPosition") or 1),
        )
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.payments.list",
        connector_id=cid,
        data={"queryResponse": data.get("QueryResponse") or data},
    )


def _exec_quickbooks_vendors_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    vendor_id = params.get("vendor_id") or params.get("vendorId")
    if not vendor_id:
        raise ToolValidationError("quickbooks.vendors.get requires vendor_id")
    try:
        data = get_vendor(api_base, token, str(vendor_id))
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.vendors.get",
        connector_id=cid,
        data={"vendor": data.get("Vendor") or data},
    )


def _exec_quickbooks_customers_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    try:
        data = list_customers(
            api_base,
            token,
            max_results=int(params.get("max_results") or params.get("limit") or 25),
            start_position=int(params.get("start_position") or params.get("startPosition") or 1),
        )
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.customers.list",
        connector_id=cid,
        data={"queryResponse": data.get("QueryResponse") or data},
    )


def _exec_quickbooks_customers_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    customer_id = params.get("customer_id") or params.get("customerId")
    if not customer_id:
        raise ToolValidationError("quickbooks.customers.get requires customer_id")
    try:
        data = get_customer(api_base, token, str(customer_id))
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.customers.get",
        connector_id=cid,
        data={"customer": data.get("Customer") or data},
    )


def _exec_quickbooks_customers_search(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    display_name = params.get("display_name") or params.get("displayName") or params.get("name")
    email = params.get("email")
    if not display_name and not email:
        raise ToolValidationError("quickbooks.customers.search requires display_name or email")
    try:
        data = search_customers(
            api_base,
            token,
            display_name=str(display_name) if display_name else None,
            email=str(email) if email else None,
            max_results=int(params.get("max_results") or params.get("limit") or 25),
        )
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.customers.search",
        connector_id=cid,
        data={"queryResponse": data.get("QueryResponse") or data},
    )


def _exec_quickbooks_vendors_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    try:
        data = list_vendors(
            api_base,
            token,
            max_results=int(params.get("max_results") or params.get("limit") or 25),
            start_position=int(params.get("start_position") or params.get("startPosition") or 1),
        )
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.vendors.list",
        connector_id=cid,
        data={"queryResponse": data.get("QueryResponse") or data},
    )


def _exec_quickbooks_accounts_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    try:
        data = list_accounts(
            api_base,
            token,
            max_results=int(params.get("max_results") or params.get("limit") or 25),
            start_position=int(params.get("start_position") or params.get("startPosition") or 1),
        )
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.accounts.list",
        connector_id=cid,
        data={"queryResponse": data.get("QueryResponse") or data},
    )


def _exec_quickbooks_bills_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    try:
        data = list_bills(
            api_base,
            token,
            max_results=int(params.get("max_results") or params.get("limit") or 25),
            start_position=int(params.get("start_position") or params.get("startPosition") or 1),
        )
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.bills.list",
        connector_id=cid,
        data={"queryResponse": data.get("QueryResponse") or data},
    )


def _exec_quickbooks_bills_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    bill_id = params.get("bill_id") or params.get("billId")
    if not bill_id:
        raise ToolValidationError("quickbooks.bills.get requires bill_id")
    try:
        data = get_bill(api_base, token, str(bill_id))
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.bills.get",
        connector_id=cid,
        data={"bill": data.get("Bill") or data},
    )


def _exec_quickbooks_companyinfo_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    try:
        data = get_company_info(api_base, token)
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.companyinfo.get",
        connector_id=cid,
        data={"companyInfo": data.get("CompanyInfo") or data},
    )


def _payload_from_params(params: dict[str, Any], reserved: frozenset[str]) -> dict[str, Any]:
    payload = params.get("payload")
    if isinstance(payload, dict):
        return payload
    return {k: v for k, v in params.items() if k not in reserved and v is not None}


_QB_WRITE_RESERVED = frozenset({"connector_id", "payload"})


def _exec_quickbooks_invoices_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    payload = _payload_from_params(params, _QB_WRITE_RESERVED)
    if not payload:
        raise ToolValidationError("quickbooks.invoices.create requires invoice payload")
    try:
        data = create_invoice(api_base, token, payload)
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    invoice = data.get("Invoice") or data
    invoice_id = str((invoice or {}).get("Id") or "")
    if invoice_id:
        from app.services.outcome_attribution_service import maybe_record_quickbooks_invoice_outcome_baseline

        maybe_record_quickbooks_invoice_outcome_baseline(
            ctx,
            invoice_id=invoice_id,
            action_type="quickbooks.invoices.create",
            invoice_payload=data,
        )
    return NormalizedResult(
        success=True,
        action="quickbooks.invoices.create",
        connector_id=cid,
        data={"invoice": data.get("Invoice") or data},
    )


def _exec_quickbooks_customers_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    payload = _payload_from_params(params, _QB_WRITE_RESERVED)
    if not payload:
        raise ToolValidationError("quickbooks.customers.create requires customer payload")
    try:
        data = create_customer(api_base, token, payload)
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.customers.create",
        connector_id=cid,
        data={"customer": data.get("Customer") or data},
    )


def _exec_quickbooks_payments_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    payload = _payload_from_params(params, _QB_WRITE_RESERVED)
    if not payload:
        raise ToolValidationError("quickbooks.payments.create requires payment payload")
    try:
        data = create_payment(api_base, token, payload)
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.payments.create",
        connector_id=cid,
        data={"payment": data.get("Payment") or data},
    )


def _exec_quickbooks_journalentries_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, api_base = _quickbooks_connector_and_session(ctx, params)
    payload = _payload_from_params(params, _QB_WRITE_RESERVED)
    if not payload:
        raise ToolValidationError("quickbooks.journalentries.create requires journal entry payload")
    try:
        data = create_journal_entry(api_base, token, payload)
    except QuickBooksAPIError as exc:
        raise _handle_quickbooks_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="quickbooks.journalentries.create",
        connector_id=cid,
        data={"journalEntry": data.get("JournalEntry") or data},
    )


def _stripe_connector_and_key(ctx: ToolContext, params: dict[str, Any]) -> tuple[str, str, str | None]:
    if ctx.settings.disable_connectors:
        raise ToolValidationError("Connectors are disabled")
    connector_id = params.get("connector_id") or ctx.connector_id
    conn = None
    if connector_id:
        conn = get_connector(ctx.client, ctx.org_id, str(connector_id), environment_name=ctx.environment_name)
    else:
        conn = get_connector_by_type(ctx.client, ctx.org_id, "stripe", environment_name=ctx.environment_name)
    if not conn:
        from app.services.tool_types import ToolConnectorNotConnectedError

        raise ToolConnectorNotConnectedError("No active Stripe connector found for org")
    cid = str(conn["id"])
    _enforce_tool_rate_limit(ctx, "stripe", cid)
    try:
        api_key, stripe_account = resolve_stripe_credentials(ctx.client, ctx.org_id, cid, ctx.settings)
    except StripeAPIError as exc:
        raise _handle_stripe_error(exc) from exc
    return cid, api_key, stripe_account


def stripe_connection_auth_status(client: Any, org_id: str, connector_id: str, settings: Settings) -> str:
    """Whether a key is saved for this connection. Stripe isn't asked, as with the other apps: a key it refuses shows when it's used."""
    try:
        resolve_stripe_credentials(client, org_id, connector_id, settings)
    except StripeAPIError:
        return "pending_auth"
    except Exception:  # noqa: BLE001 - our own database, so neither connected nor lost as far as anyone knows
        return "unreachable"
    return "connected"


def _handle_stripe_error(exc: StripeAPIError) -> ToolError:
    if exc.status_code == 429:
        return ToolRateLimitedError(str(exc))
    if exc.status_code in {401, 403}:
        return ToolAuthExpiredError(str(exc))
    return ToolValidationError(str(exc))


def _exec_stripe_invoices_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, api_key, stripe_account = _stripe_connector_and_key(ctx, params)
    try:
        data = list_invoices(
            api_key,
            stripe_account=stripe_account,
            customer_id=params.get("customer_id") or params.get("customerId"),
            status=params.get("status"),
            limit=int(params.get("limit") or params.get("max_results") or 10),
            starting_after=params.get("starting_after") or params.get("startingAfter"),
        )
    except StripeAPIError as exc:
        raise _handle_stripe_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="stripe.invoices.list",
        connector_id=cid,
        data={"invoices": data},
    )


def _exec_stripe_subscriptions_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, api_key, stripe_account = _stripe_connector_and_key(ctx, params)
    try:
        data = list_subscriptions(api_key, stripe_account=stripe_account, limit=int(params.get("limit") or 10), starting_after=params.get("starting_after"))
    except StripeAPIError as exc:
        raise _handle_stripe_error(exc) from exc
    return NormalizedResult(success=True, action="stripe.subscriptions.list", connector_id=cid, data={"subscriptions": data})


def _exec_stripe_subscriptions_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, api_key, stripe_account = _stripe_connector_and_key(ctx, params)
    subscription_id = params.get("subscription_id") or params.get("subscriptionId")
    if not subscription_id:
        raise ToolValidationError("stripe.subscriptions.get requires subscription_id")
    try:
        data = get_subscription(api_key, str(subscription_id), stripe_account=stripe_account)
    except StripeAPIError as exc:
        raise _handle_stripe_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="stripe.subscriptions.get",
        connector_id=cid,
        data={"subscription": data},
    )


def _exec_stripe_subscriptions_renewal(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Whether one subscription renewed on the date it was due, by the same rule as the business briefing."""
    from datetime import datetime, timedelta, timezone

    from app.services.business_assessment import moment
    from app.services.renewals import one_renewal

    cid, api_key, stripe_account = _stripe_connector_and_key(ctx, params)
    subscription_id, due = str(params.get("subscription_id") or "").strip(), moment(params.get("due_at"))
    if not subscription_id or due is None:
        raise ToolValidationError("stripe.subscriptions.renewal requires subscription_id and due_at")
    try:
        plan = get_subscription(api_key, subscription_id, stripe_account=stripe_account)
        who = plan.get("customer")
        customer = str((who.get("id") if isinstance(who, dict) else who) or "")
        others = list_subscriptions(api_key, stripe_account=stripe_account, customer_id=customer, limit=100) if customer else {}
        bills = list_invoices(api_key, stripe_account=stripe_account, customer_id=customer, limit=100) if customer else {}
    except StripeAPIError as exc:
        raise _handle_stripe_error(exc) from exc
    invoices = [b for b in bills.get("data") or [] if isinstance(b, dict)]
    told = one_renewal(plan, [s for s in others.get("data") or [] if isinstance(s, dict)], invoices, due=due, now=datetime.now(timezone.utc), followed_up=moment(params.get("followed_up_at")))
    first = moment(invoices[-1].get("created")) if invoices else None
    if str(plan.get("id") or "") != subscription_id or not customer or others.get("has_more") or (bills.get("has_more") and (first is None or first >= due - timedelta(days=1))):
        told = {"state": "unknown", "open": False}  # Newest first, and those since its date weren't all read.
    summary = {"renewed": "It renewed", "ended": "It ended", "pending": "It hasn't renewed or ended yet"}.get(told["state"], "It can't be told whether it renewed")
    return NormalizedResult(success=True, action="stripe.subscriptions.renewal", connector_id=cid, data={
        "renewal": {"subscription_id": subscription_id, "due_at": due.isoformat(), "state": told["state"]}, "summary": summary,
        # Only one whose date is still to come counts as found: a run that follows it up stops without it.
        "records": [{"id": subscription_id}] if told["open"] else [],
        # Each date is a renewal of its own: next year's isn't this one counted again.
        "measured_by": {"renewal": f"{subscription_id}:{due:%Y-%m-%d}", "subscription_id": subscription_id, "due_at": due.isoformat()},
    })


def _exec_stripe_subscriptions_update(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, api_key, stripe_account = _stripe_connector_and_key(ctx, params)
    subscription_id = params.get("subscription_id") or params.get("subscriptionId")
    if not subscription_id:
        raise ToolValidationError("stripe.subscriptions.update requires subscription_id")
    changes = params.get("changes") if isinstance(params.get("changes"), dict) else {}
    if not changes:
        for key in (
            "cancel_at_period_end",
            "cancel_at",
            "description",
            "metadata",
            "items",
            "proration_behavior",
            "trial_end",
        ):
            if key in params:
                changes[key] = params[key]
    if not changes:
        raise ToolValidationError("stripe.subscriptions.update requires at least one change field")
    try:
        before_payload = get_subscription(
            api_key,
            str(subscription_id),
            stripe_account=stripe_account,
        )
        before = subscription_state(before_payload)
        data = update_subscription(
            api_key,
            str(subscription_id),
            changes,
            stripe_account=stripe_account,
        )
    except StripeAPIError as exc:
        raise _handle_stripe_error(exc) from exc
    # The baseline is the state read before the write, recorded only once the
    # write succeeded: a refused or failed update has no outcome to attribute.
    from app.services.outcome_attribution_service import (
        maybe_record_stripe_subscription_outcome_baseline,
    )

    maybe_record_stripe_subscription_outcome_baseline(
        ctx,
        subscription_id=str(subscription_id),
        action_type="stripe.subscriptions.update",
        before_state=before,
    )
    return NormalizedResult(
        success=True,
        action="stripe.subscriptions.update",
        connector_id=cid,
        data={"subscription": data},
    )


def _pagerduty_str_list(params: dict[str, Any], *keys: str) -> list[str] | None:
    for key in keys:
        val = params.get(key)
        if val is None:
            continue
        if isinstance(val, list):
            return [str(item) for item in val if item is not None]
        if isinstance(val, str):
            parts = [part.strip() for part in val.split(",") if part.strip()]
            return parts or None
    return None


def _pagerduty_connector_session(
    ctx: ToolContext, params: dict[str, Any]
) -> tuple[str, str, dict[str, Any]]:
    if ctx.settings.disable_connectors:
        raise ToolValidationError("Connectors are disabled")
    connector_id = params.get("connector_id") or ctx.connector_id
    conn: dict[str, Any] | None = None
    if connector_id:
        conn = get_connector(ctx.client, ctx.org_id, str(connector_id), environment_name=ctx.environment_name)
    else:
        conn = get_connector_by_type(ctx.client, ctx.org_id, "pagerduty", environment_name=ctx.environment_name)
    if not conn:
        from app.services.tool_types import ToolConnectorNotConnectedError

        raise ToolConnectorNotConnectedError("No active PagerDuty connector found for org")
    cid = str(conn["id"])
    _enforce_tool_rate_limit(ctx, "pagerduty", cid)
    token, err = ensure_pagerduty_session(
        ctx.client,
        ctx.org_id,
        cid,
        ctx.settings,
        environment_name=conn.get("environment") or ctx.environment_name,
    )
    if err or not token:
        raise ToolAuthExpiredError(err or "PagerDuty OAuth not connected")
    return cid, token, conn


def _pagerduty_connector_read(ctx: ToolContext, params: dict[str, Any]) -> tuple[str, str]:
    cid, token, _conn = _pagerduty_connector_session(ctx, params)
    return cid, token


def _pagerduty_connector_and_token(
    ctx: ToolContext, params: dict[str, Any]
) -> tuple[str, str, str]:
    cid, token, conn = _pagerduty_connector_session(ctx, params)
    config = conn.get("config") or {}
    from_email = (
        params.get("from_email")
        or params.get("fromEmail")
        or params.get("requester_email")
        or config.get("pagerduty_requester_email")
    )
    if not from_email:
        try:
            user = fetch_pagerduty_user(token)
            from_email = user.get("email")
        except PagerDutyAPIError:
            from_email = None
    if not from_email:
        raise ToolValidationError(
            "pagerduty actions require from_email or a connected user with email on the connector"
        )
    return cid, token, str(from_email)


def _handle_pagerduty_error(exc: PagerDutyAPIError) -> ToolError:
    if exc.status_code == 429:
        return ToolRateLimitedError(str(exc))
    if exc.status_code in {401, 403}:
        return ToolAuthExpiredError(str(exc))
    return ToolValidationError(str(exc))


def _exec_pagerduty_incidents_acknowledge(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, from_email = _pagerduty_connector_and_token(ctx, params)
    incident_id = params.get("incident_id") or params.get("incidentId")
    if not incident_id:
        raise ToolValidationError("pagerduty.incidents.acknowledge requires incident_id")
    try:
        data = acknowledge_incident(token, str(incident_id), from_email=from_email)
    except PagerDutyAPIError as exc:
        raise _handle_pagerduty_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="pagerduty.incidents.acknowledge",
        connector_id=cid,
        data={"incidents": data.get("incidents", data)},
    )


def _exec_pagerduty_incidents_add_note(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, from_email = _pagerduty_connector_and_token(ctx, params)
    incident_id = params.get("incident_id") or params.get("incidentId")
    content = params.get("content") or params.get("note") or params.get("body")
    if not incident_id:
        raise ToolValidationError("pagerduty.incidents.add_note requires incident_id")
    if not content:
        raise ToolValidationError("pagerduty.incidents.add_note requires content")
    try:
        data = add_incident_note(token, str(incident_id), str(content), from_email=from_email)
    except PagerDutyAPIError as exc:
        raise _handle_pagerduty_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="pagerduty.incidents.add_note",
        connector_id=cid,
        data={"note": data.get("note", data)},
    )


def _exec_pagerduty_incidents_escalate(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, from_email = _pagerduty_connector_and_token(ctx, params)
    incident_id = params.get("incident_id") or params.get("incidentId")
    if not incident_id:
        raise ToolValidationError("pagerduty.incidents.escalate requires incident_id")
    level = params.get("escalation_level") or params.get("escalationLevel")
    level_int = int(level) if level is not None else None
    try:
        data = escalate_incident(
            token,
            str(incident_id),
            from_email=from_email,
            escalation_level=level_int,
        )
    except PagerDutyAPIError as exc:
        raise _handle_pagerduty_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="pagerduty.incidents.escalate",
        connector_id=cid,
        data={"incidents": data.get("incidents", data)},
    )


def _exec_pagerduty_incidents_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _pagerduty_connector_read(ctx, params)
    incident_id = params.get("incident_id") or params.get("incidentId")
    if not incident_id:
        raise ToolValidationError("pagerduty.incidents.get requires incident_id")
    try:
        data = get_incident(token, str(incident_id))
    except PagerDutyAPIError as exc:
        raise _handle_pagerduty_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="pagerduty.incidents.get",
        connector_id=cid,
        data={"incident": data},
    )


def _exec_pagerduty_incidents_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _pagerduty_connector_read(ctx, params)
    try:
        data = list_incidents(
            token,
            statuses=_pagerduty_str_list(params, "statuses", "status"),
            service_ids=_pagerduty_str_list(params, "service_ids", "serviceIds", "service_id"),
            urgencies=_pagerduty_str_list(params, "urgencies", "urgency"),
            limit=int(params.get("limit") or params.get("max_results") or 25),
            offset=int(params.get("offset") or 0),
            since=params.get("since"),
            until=params.get("until"),
        )
    except PagerDutyAPIError as exc:
        raise _handle_pagerduty_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="pagerduty.incidents.list",
        connector_id=cid,
        data={"incidents": data.get("incidents", data), "more": data.get("more")},
    )


def _exec_pagerduty_incidents_notes_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _pagerduty_connector_read(ctx, params)
    incident_id = params.get("incident_id") or params.get("incidentId")
    if not incident_id:
        raise ToolValidationError("pagerduty.incidents.notes.list requires incident_id")
    try:
        data = list_incident_notes(token, str(incident_id))
    except PagerDutyAPIError as exc:
        raise _handle_pagerduty_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="pagerduty.incidents.notes.list",
        connector_id=cid,
        data=data,
    )


def _exec_pagerduty_services_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _pagerduty_connector_read(ctx, params)
    try:
        data = list_services(
            token,
            query=params.get("query") or params.get("q"),
            limit=int(params.get("limit") or params.get("max_results") or 25),
        )
    except PagerDutyAPIError as exc:
        raise _handle_pagerduty_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="pagerduty.services.list",
        connector_id=cid,
        data={"services": data.get("services", data), "more": data.get("more")},
    )


def _exec_pagerduty_oncalls_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _pagerduty_connector_read(ctx, params)
    try:
        data = list_oncalls(
            token,
            schedule_ids=_pagerduty_str_list(params, "schedule_ids", "scheduleIds", "schedule_id"),
            escalation_policy_ids=_pagerduty_str_list(
                params, "escalation_policy_ids", "escalationPolicyIds", "escalation_policy_id"
            ),
            limit=int(params.get("limit") or params.get("max_results") or 25),
        )
    except PagerDutyAPIError as exc:
        raise _handle_pagerduty_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="pagerduty.oncalls.list",
        connector_id=cid,
        data={"oncalls": data.get("oncalls", data), "more": data.get("more")},
    )


def _exec_pagerduty_incidents_resolve(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, from_email = _pagerduty_connector_and_token(ctx, params)
    incident_id = params.get("incident_id") or params.get("incidentId")
    if not incident_id:
        raise ToolValidationError("pagerduty.incidents.resolve requires incident_id")
    resolution = params.get("resolution") or params.get("resolve_note") or params.get("note")
    try:
        data = resolve_incident(
            token,
            str(incident_id),
            from_email=from_email,
            resolution=str(resolution) if resolution else None,
        )
    except PagerDutyAPIError as exc:
        raise _handle_pagerduty_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="pagerduty.incidents.resolve",
        connector_id=cid,
        data={"incidents": data.get("incidents", data)},
    )


def _exec_pagerduty_incidents_reassign(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, from_email = _pagerduty_connector_and_token(ctx, params)
    incident_id = params.get("incident_id") or params.get("incidentId")
    user_id = params.get("user_id") or params.get("userId") or params.get("assignee_id")
    if not incident_id:
        raise ToolValidationError("pagerduty.incidents.reassign requires incident_id")
    if not user_id:
        raise ToolValidationError("pagerduty.incidents.reassign requires user_id")
    try:
        data = reassign_incident(token, str(incident_id), str(user_id), from_email=from_email)
    except PagerDutyAPIError as exc:
        raise _handle_pagerduty_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="pagerduty.incidents.reassign",
        connector_id=cid,
        data={"incidents": data.get("incidents", data)},
    )


def _jira_connector_and_session(ctx: ToolContext, params: dict[str, Any]) -> tuple[str, str, str]:
    if ctx.settings.disable_connectors:
        raise ToolValidationError("Connectors are disabled")
    connector_id = params.get("connector_id") or ctx.connector_id
    conn = None
    if connector_id:
        conn = get_connector(ctx.client, ctx.org_id, str(connector_id), environment_name=ctx.environment_name)
    else:
        conn = get_connector_by_type(ctx.client, ctx.org_id, "jira", environment_name=ctx.environment_name)
    if not conn:
        from app.services.tool_types import ToolConnectorNotConnectedError

        raise ToolConnectorNotConnectedError("No active Jira connector found for org")
    cid = str(conn["id"])
    _enforce_tool_rate_limit(ctx, "jira", cid)
    token, cloud_id, err = ensure_jira_session(
        ctx.client,
        ctx.org_id,
        cid,
        ctx.settings,
        environment_name=conn.get("environment") or ctx.environment_name,
    )
    if err or not token or not cloud_id:
        raise ToolAuthExpiredError(err or "Jira OAuth not connected")
    return cid, token, cloud_id


def _handle_jira_error(exc: JiraAPIError) -> ToolError:
    if exc.status_code == 429:
        return ToolRateLimitedError(str(exc))
    if exc.status_code in {401, 403}:
        return ToolAuthExpiredError(str(exc))
    return ToolValidationError(str(exc))


def _exec_jira_issues_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, cloud_id = _jira_connector_and_session(ctx, params)
    project_key = params.get("project_key") or params.get("projectKey")
    summary = params.get("summary")
    issue_type = params.get("issue_type") or params.get("issueType") or "Task"
    if not project_key:
        raise ToolValidationError("jira.issues.create requires project_key")
    if not summary:
        raise ToolValidationError("jira.issues.create requires summary")
    extra = params.get("fields")
    field_dict = extra if isinstance(extra, dict) else None
    try:
        data = jira_create_issue(
            cloud_id,
            token,
            project_key=str(project_key),
            summary=str(summary),
            issue_type=str(issue_type),
            description=params.get("description"),
            fields=field_dict,
        )
    except JiraAPIError as exc:
        raise _handle_jira_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="jira.issues.create",
        connector_id=cid,
        data={"issue": data},
    )


def _exec_jira_issues_assign(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, cloud_id = _jira_connector_and_session(ctx, params)
    issue_id = params.get("issue_id") or params.get("issueId") or params.get("issue_key") or params.get("issueKey")
    account_id = params.get("account_id") or params.get("accountId") or params.get("assignee_account_id")
    if not issue_id:
        raise ToolValidationError("jira.issues.assign requires issue_id or issue_key")
    if not account_id:
        raise ToolValidationError("jira.issues.assign requires account_id")
    try:
        data = assign_issue(cloud_id, token, str(issue_id), str(account_id))
    except JiraAPIError as exc:
        raise _handle_jira_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="jira.issues.assign",
        connector_id=cid,
        data={"assigned": data or {"ok": True}},
    )


def _exec_jira_issues_transition(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, cloud_id = _jira_connector_and_session(ctx, params)
    issue_id = params.get("issue_id") or params.get("issueId") or params.get("issue_key") or params.get("issueKey")
    transition_id = params.get("transition_id") or params.get("transitionId")
    if not issue_id:
        raise ToolValidationError("jira.issues.transition requires issue_id or issue_key")
    if not transition_id:
        raise ToolValidationError("jira.issues.transition requires transition_id")
    try:
        data = transition_issue(cloud_id, token, str(issue_id), str(transition_id))
    except JiraAPIError as exc:
        raise _handle_jira_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="jira.issues.transition",
        connector_id=cid,
        data={"transition": data or {"ok": True}},
    )


def _exec_jira_issues_comment(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, cloud_id = _jira_connector_and_session(ctx, params)
    issue_id = params.get("issue_id") or params.get("issueId") or params.get("issue_key") or params.get("issueKey")
    body = params.get("body") or params.get("comment") or params.get("text")
    if not issue_id:
        raise ToolValidationError("jira.issues.comment requires issue_id or issue_key")
    if not body:
        raise ToolValidationError("jira.issues.comment requires body")
    try:
        data = add_issue_comment(cloud_id, token, str(issue_id), str(body))
    except JiraAPIError as exc:
        raise _handle_jira_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="jira.issues.comment",
        connector_id=cid,
        data={"comment": data},
    )


def _issue_id_from_params(params: dict[str, Any]) -> str | None:
    raw = params.get("issue_id") or params.get("issueId") or params.get("issue_key") or params.get("issueKey")
    return str(raw).strip() if raw else None


def _exec_jira_issues_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, cloud_id = _jira_connector_and_session(ctx, params)
    issue_id = _issue_id_from_params(params)
    if not issue_id:
        raise ToolValidationError("jira.issues.get requires issue_id or issue_key")
    fields = params.get("fields")
    field_list = fields if isinstance(fields, list) else None
    try:
        data = jira_get_issue(cloud_id, token, issue_id, fields=field_list)
    except JiraAPIError as exc:
        raise _handle_jira_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="jira.issues.get",
        connector_id=cid,
        data={"issue": data},
    )


def _exec_jira_issues_search(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, cloud_id = _jira_connector_and_session(ctx, params)
    jql = params.get("jql")
    if not jql:
        project = params.get("project_key") or params.get("projectKey")
        status = params.get("status")
        assignee = params.get("assignee")
        parts: list[str] = []
        if project:
            parts.append(f'project = "{project}"')
        if status:
            parts.append(f'status = "{status}"')
        if assignee:
            parts.append(f'assignee = "{assignee}"')
        jql = " AND ".join(parts) if parts else ""
    if not jql:
        raise ToolValidationError(
            "jira.issues.search requires jql or at least one of project_key, status, assignee"
        )
    fields = params.get("fields")
    field_list = fields if isinstance(fields, list) else None
    limit = int(params.get("limit") or params.get("max_results") or 50)
    try:
        data = search_issues(cloud_id, token, str(jql), max_results=limit, fields=field_list, next_page_token=params.get("next_page_token"))
    except JiraAPIError as exc:
        raise _handle_jira_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="jira.issues.search",
        connector_id=cid,
        data={"search": data},
    )


def _exec_jira_issues_update(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, cloud_id = _jira_connector_and_session(ctx, params)
    issue_id = _issue_id_from_params(params)
    fields = params.get("fields") or {}
    if not issue_id:
        raise ToolValidationError("jira.issues.update requires issue_id or issue_key")
    if not isinstance(fields, dict) or not fields:
        summary = params.get("summary")
        description = params.get("description")
        if summary:
            fields = {"summary": summary}
        if description:
            fields = {**fields, "description": description}
    if not fields:
        raise ToolValidationError("jira.issues.update requires fields object or summary/description")
    try:
        data = jira_update_issue(cloud_id, token, issue_id, fields)
    except JiraAPIError as exc:
        raise _handle_jira_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="jira.issues.update",
        connector_id=cid,
        data={"issue": data or {"ok": True}},
    )


def _exec_jira_issues_transitions_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, cloud_id = _jira_connector_and_session(ctx, params)
    issue_id = _issue_id_from_params(params)
    if not issue_id:
        raise ToolValidationError("jira.issues.transitions.list requires issue_id or issue_key")
    try:
        data = list_issue_transitions(cloud_id, token, issue_id)
    except JiraAPIError as exc:
        raise _handle_jira_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="jira.issues.transitions.list",
        connector_id=cid,
        data={"transitions": data},
    )


def _exec_jira_projects_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, cloud_id = _jira_connector_and_session(ctx, params)
    try:
        data = list_projects(
            cloud_id,
            token,
            query=params.get("query"),
            max_results=int(params.get("limit") or params.get("max_results") or 50),
        )
    except JiraAPIError as exc:
        raise _handle_jira_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="jira.projects.list",
        connector_id=cid,
        data={"projects": data},
    )


def _exec_jira_users_search(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token, cloud_id = _jira_connector_and_session(ctx, params)
    query = params.get("query") or params.get("email") or params.get("display_name")
    if not query:
        raise ToolValidationError("jira.users.search requires query, email, or display_name")
    try:
        data = search_users(
            cloud_id,
            token,
            str(query),
            max_results=int(params.get("limit") or params.get("max_results") or 20),
        )
    except JiraAPIError as exc:
        raise _handle_jira_error(exc) from exc
    users = data if isinstance(data, list) else data.get("users") or data
    return NormalizedResult(
        success=True,
        action="jira.users.search",
        connector_id=cid,
        data={"users": users},
    )


def _slack_connector_and_token(ctx: ToolContext, params: dict[str, Any]) -> tuple[str, str]:
    from app.connectors.connector_tool_auth import resolve_slack_bot_token

    conn = _connector_by_type(ctx, "slack", params)
    cid = str(conn["id"])
    _enforce_tool_rate_limit(ctx, "slack", cid)
    token = resolve_slack_bot_token(ctx.client, ctx.org_id, cid, ctx.settings, environment_name=ctx.environment_name)
    if not token:
        raise ToolAuthExpiredError("Slack connector missing bot token")
    return cid, token


def _exec_slack_post_message(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _slack_connector_and_token(ctx, params)
    channel = (params.get("channel") or "").strip()
    text = (params.get("message") or params.get("text") or "").strip()
    if not channel:
        raise ToolValidationError("Slack channel is required")
    if not text:
        raise ToolValidationError("Slack message is required")
    result = send_slack_message(token, channel, text)
    ts = result.get("ts")
    result_url = (
        f"https://app.slack.com/archives/{channel}/p{str(ts).replace('.', '')}"
        if ts
        else f"https://app.slack.com/archives/{channel}"
    )
    return NormalizedResult(
        success=True,
        action="slack.post_message",
        connector_id=cid,
        latency_ms=int(result.get("_latency_ms", 0) or 0),
        data={
            "executed": True,
            "channel": channel,
            "ts": ts,
            "ok": True,
            "result_url": result_url,
            "summary": f"Posted message to {channel}",
        },
    )


def _exec_slack_conversations_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _slack_connector_and_token(ctx, params)
    try:
        data = list_conversations(
            token,
            types=str(params.get("types") or "public_channel,private_channel"),
            limit=int(params.get("limit") or 100),
            cursor=params.get("cursor"),
        )
    except ValueError as exc:
        raise ToolValidationError(str(exc)) from exc
    channels = data.get("channels") or []
    first_id = None
    if isinstance(channels, list) and channels and isinstance(channels[0], dict):
        first_id = channels[0].get("id")
    result_url = (
        f"https://app.slack.com/archives/{first_id}" if first_id else "https://app.slack.com"
    )
    return NormalizedResult(
        success=True,
        action="slack.conversations.list",
        connector_id=cid,
        latency_ms=int(data.get("_latency_ms", 0) or 0),
        data={
            "channels": channels,
            "response_metadata": data.get("response_metadata"),
            "result_url": result_url,
            "summary": f"Listed {len(channels) if isinstance(channels, list) else 0} Slack channel(s)",
        },
    )


def _exec_slack_conversations_history(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _slack_connector_and_token(ctx, params)
    channel = params.get("channel")
    if not channel:
        raise ToolValidationError("slack.conversations.history requires channel")
    try:
        data = conversation_history(
            token,
            str(channel),
            limit=int(params.get("limit") or 50),
            cursor=params.get("cursor"),
        )
    except ValueError as exc:
        raise ToolValidationError(str(exc)) from exc
    messages = data.get("messages") or []
    result_url = f"https://app.slack.com/archives/{channel}"
    return NormalizedResult(
        success=True,
        action="slack.conversations.history",
        connector_id=cid,
        latency_ms=int(data.get("_latency_ms", 0) or 0),
        data={
            "messages": messages,
            "response_metadata": data.get("response_metadata"),
            "result_url": result_url,
            "summary": f"Read {len(messages) if isinstance(messages, list) else 0} message(s) from {channel}",
        },
    )


def _exec_slack_users_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _slack_connector_and_token(ctx, params)
    try:
        data = list_users(
            token,
            limit=int(params.get("limit") or 100),
            cursor=params.get("cursor"),
        )
    except ValueError as exc:
        raise ToolValidationError(str(exc)) from exc
    members = data.get("members") or []
    return NormalizedResult(
        success=True,
        action="slack.users.list",
        connector_id=cid,
        latency_ms=int(data.get("_latency_ms", 0) or 0),
        data={
            "members": members,
            "response_metadata": data.get("response_metadata"),
            "result_url": "https://app.slack.com",
            "summary": f"Listed {len(members) if isinstance(members, list) else 0} Slack user(s)",
        },
    )


def _exec_slack_users_info(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _slack_connector_and_token(ctx, params)
    user = str(params.get("user") or params.get("user_id") or "").strip()
    if not user:
        raise ToolValidationError("slack.users.info requires user")
    try:
        data = get_user(token, user)
    except ValueError as exc:
        raise ToolValidationError(str(exc)) from exc
    profile = (data.get("user") or {}) if isinstance(data, dict) else {}
    name = None
    if isinstance(profile, dict):
        name = (profile.get("profile") or {}).get("real_name") or profile.get("name")
    return NormalizedResult(
        success=True,
        action="slack.users.info",
        connector_id=cid,
        latency_ms=int(data.get("_latency_ms", 0) or 0) if isinstance(data, dict) else 0,
        data={
            "user": profile,
            "result_url": f"https://app.slack.com/team/{user}",
            "summary": f"Got Slack user {name or user}",
        },
    )


def _exec_slack_conversations_join(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _slack_connector_and_token(ctx, params)
    channel = str(params.get("channel") or params.get("channel_id") or "").strip()
    if not channel:
        raise ToolValidationError("slack.conversations.join requires channel")
    try:
        data = join_conversation(token, channel)
    except ValueError as exc:
        raise ToolValidationError(str(exc)) from exc
    ch = data.get("channel") if isinstance(data, dict) else None
    channel_id = (ch.get("id") if isinstance(ch, dict) else None) or channel
    return NormalizedResult(
        success=True,
        action="slack.conversations.join",
        connector_id=cid,
        latency_ms=int(data.get("_latency_ms", 0) or 0) if isinstance(data, dict) else 0,
        data={
            "channel": ch or {"id": channel_id},
            "result_url": f"https://app.slack.com/archives/{channel_id}",
            "summary": f"Joined Slack channel {channel_id}",
        },
    )


def _exec_email_send(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    if ctx.settings.disable_connectors:
        raise ToolValidationError("Connectors are disabled")
    connector_id = params.get("connector_id") or ctx.connector_id
    if not connector_id:
        raise ToolValidationError("email.send requires connector_id")
    conn = get_connector(ctx.client, ctx.org_id, str(connector_id), environment_name=ctx.environment_name)
    if not conn:
        raise ToolValidationError("Connector not found")
    if conn.get("type") != "email":
        raise ToolValidationError("Connector must be type email")
    cid = str(conn["id"])
    _enforce_tool_rate_limit(ctx, "email", cid)
    to_addr = (params.get("to") or "").strip()
    subject = str(params.get("subject") or "")
    body = str(params.get("body") or "")
    if not to_addr:
        raise ToolValidationError("email.send requires to")
    content_type = (params.get("content_type") or "text/plain").strip()
    if content_type not in ("text/plain", "text/html"):
        content_type = "text/plain"
    conn_config = conn.get("config") or {}
    use_tls = conn_config.get("use_tls", True)
    smtp_host = get_decrypted_secret(ctx.client, cid, "SMTP_HOST", ctx.settings, org_id=ctx.org_id)
    smtp_port = get_decrypted_secret(ctx.client, cid, "SMTP_PORT", ctx.settings, org_id=ctx.org_id)
    smtp_user = get_decrypted_secret(ctx.client, cid, "SMTP_USERNAME", ctx.settings, org_id=ctx.org_id)
    smtp_pass = get_decrypted_secret(ctx.client, cid, "SMTP_PASSWORD", ctx.settings, org_id=ctx.org_id)
    smtp_from = get_decrypted_secret(ctx.client, cid, "SMTP_FROM", ctx.settings, org_id=ctx.org_id)
    if not smtp_host:
        raise ToolValidationError("Email connector missing SMTP_HOST secret")
    if not smtp_from:
        raise ToolValidationError("Email connector missing SMTP_FROM secret")
    port = int(smtp_port) if smtp_port else (587 if use_tls else 25)
    to_domain = extract_to_domain(to_addr)
    subj_h = _subject_hash(subject)
    body_h = _body_hash(body)
    msg_id, latency_ms = send_email_smtp(
        host=smtp_host,
        port=port,
        username=smtp_user or "",
        password=smtp_pass or "",
        from_addr=smtp_from,
        to_addr=to_addr,
        subject=subject,
        body=body,
        content_type=content_type,
        use_tls=use_tls,
    )
    out: dict[str, Any] = {
        "simulated": False,
        "to_domain": to_domain,
        "subject_hash": subj_h,
        "body_hash": body_h,
        "content_type": content_type,
    }
    if msg_id:
        out["message_id"] = msg_id[:200]
    return NormalizedResult(
        success=True,
        action="email.send",
        connector_id=cid,
        latency_ms=latency_ms,
        data=out,
    )


def _email_connector(ctx: ToolContext, params: dict[str, Any]) -> str:
    connector_id = params.get("connector_id") or ctx.connector_id
    if not connector_id:
        raise ToolValidationError("email action requires connector_id")
    conn = get_connector(ctx.client, ctx.org_id, str(connector_id), environment_name=ctx.environment_name)
    if not conn or conn.get("type") != "email":
        raise ToolValidationError("Active email connector required")
    return str(conn["id"])


def _exec_email_messages_queue(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid = _email_connector(ctx, params)
    return NormalizedResult(success=True, action="email.messages.queue", connector_id=cid, data={"queue": [], "note": "SMTP connectors do not expose a remote queue API"})


def _exec_email_delivery_status(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid = _email_connector(ctx, params)
    message_id = params.get("message_id")
    return NormalizedResult(
        success=True,
        action="email.delivery.status",
        connector_id=cid,
        data={"message_id": message_id, "status": "unknown", "note": "Delivery status requires provider webhooks"},
    )


def _exec_email_send_template(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    template = params.get("template") or params.get("template_id")
    variables = params.get("variables") or {}
    body = str(params.get("body") or "")
    if template and isinstance(variables, dict):
        for key, value in variables.items():
            body = body.replace(f"{{{{{key}}}}}", str(value))
    merged = {**params, "body": body or str(template or "")}
    result = _exec_email_send(ctx, merged)
    return NormalizedResult(success=True, action="email.send.template", connector_id=result.connector_id, data=result.data)


def _exec_email_batch_send(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    messages = params.get("messages")
    if not isinstance(messages, list) or not messages:
        raise ToolValidationError("email.batch.send requires messages[]")
    cid = _email_connector(ctx, params)
    # The checked and approved account sends every message. Refuse before the first one goes out.
    if any(str(item.get(key) or cid) != cid for item in messages if isinstance(item, dict)
           for key in ("connector_id", "connectorId")):
        raise ToolValidationError("email.batch.send uses one connector; a message names another. Nothing was sent")
    sent = []
    for item in messages:
        if not isinstance(item, dict):
            continue
        merged = {**params, **item, "connector_id": cid}
        sent.append(_exec_email_send(ctx, merged).data)
    return NormalizedResult(success=True, action="email.batch.send", connector_id=cid, data={"sent": sent, "count": len(sent)})


def _exec_webhook_post(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    if ctx.settings.disable_connectors:
        raise ToolValidationError("Connectors are disabled")
    connector_id = params.get("connector_id") or ctx.connector_id
    if not connector_id:
        raise ToolValidationError("webhook.post requires connector_id")
    conn = get_connector(ctx.client, ctx.org_id, str(connector_id), environment_name=ctx.environment_name)
    if not conn:
        raise ToolValidationError("Connector not found")
    if conn.get("type") != "webhook":
        raise ToolValidationError("Connector must be type webhook")
    if conn.get("status") != "active":
        raise ToolValidationError("Connector must be active")
    cid = str(conn["id"])
    _enforce_tool_rate_limit(ctx, "webhook", cid)
    conn_cfg = parse_connector_config(conn.get("config") or {})
    allowed_hosts = conn_cfg["allowed_hosts"]
    target_host = allowed_hosts[0]
    path = params.get("path") or conn_cfg.get("default_path") or "/"
    path = validate_path(str(path))
    payload = params.get("payload")
    if payload is None:
        raise ToolValidationError("webhook.post requires payload")
    payload_bytes = coerce_payload(payload)
    if len(payload_bytes) > conn_cfg["max_payload_bytes"]:
        raise ToolValidationError("webhook.post payload exceeds max_payload_bytes")
    step_headers = params.get("headers") or {}
    sanitize_headers(step_headers)
    ips = resolve_and_validate_host(target_host)
    connect_ip = ips[0]
    bearer_token = get_decrypted_secret(ctx.client, cid, "WEBHOOK_BEARER_TOKEN", ctx.settings, org_id=ctx.org_id)
    hmac_secret = get_decrypted_secret(ctx.client, cid, "WEBHOOK_HMAC_SECRET", ctx.settings, org_id=ctx.org_id)
    secret_headers: dict[str, str] = {}
    rows = (
        ctx.client.table("connector_secrets")
        .select("key_name, encrypted_value")
        .eq("org_id", ctx.org_id)
        .eq("connector_id", cid)
        .execute()
    )
    for row in rows.data or []:
        key_name = row.get("key_name", "")
        if not key_name.startswith("WEBHOOK_HEADER_"):
            continue
        header_name = key_name[len("WEBHOOK_HEADER_") :].replace("_", "-")
        if header_name.lower() not in WEBHOOK_ALLOWED_HEADERS:
            raise ToolValidationError(f"Header {header_name!r} not allowlisted")
        secret_val = decrypt_secret(row["encrypted_value"], ctx.settings.connector_secrets_encryption_key)
        secret_headers[header_name] = secret_val
    headers, preview_keys, request_id = build_headers(
        step_headers=step_headers,
        secret_headers=secret_headers,
        bearer_token=bearer_token,
        hmac_secret=hmac_secret,
        payload_bytes=payload_bytes,
    )
    build_url(target_host, path, conn_cfg["allowed_schemes"])
    p_hash = _payload_hash(payload_bytes)
    status_code, response_time_ms = send_webhook(
        host=target_host,
        path=path,
        connect_ip=connect_ip,
        payload_bytes=payload_bytes,
        headers=headers,
        timeout_seconds=conn_cfg["timeout_seconds"],
        retry_count=conn_cfg["retry_count"],
        retry_backoff_ms=conn_cfg["retry_backoff_ms"],
    )
    return NormalizedResult(
        success=True,
        action="webhook.post",
        connector_id=cid,
        latency_ms=int(response_time_ms),
        data={
            "simulated": False,
            "target_host": target_host,
            "path": path,
            "payload_hash": p_hash,
            "payload_bytes": len(payload_bytes),
            "status_code": status_code,
            "response_time_ms": int(response_time_ms),
            "retry_count_used": conn_cfg["retry_count"],
            "request_id": request_id,
            "headers_preview": preview_keys,
        },
    )


def _connector_by_type(ctx: ToolContext, connector_type: str, params: dict[str, Any]) -> dict:
    if ctx.settings.disable_connectors:
        raise ToolValidationError("Connectors are disabled")
    connector_id = params.get("connector_id") or ctx.connector_id
    conn = None
    if connector_id:
        conn = get_connector(ctx.client, ctx.org_id, str(connector_id), environment_name=ctx.environment_name)
    else:
        conn = get_connector_by_type(ctx.client, ctx.org_id, connector_type, environment_name=ctx.environment_name)
    if not conn:
        from app.services.tool_types import ToolConnectorNotConnectedError

        raise ToolConnectorNotConnectedError(
            f"No active {connector_type} connector found for org"
        )
    return conn


def _zendesk_credentials(
    ctx: ToolContext, params: dict[str, Any]
) -> tuple[str, str, str | None, str | None, str | None]:
    from app.connectors.connector_tool_auth import resolve_zendesk_auth

    conn = _connector_by_type(ctx, "zendesk", params)
    cid = str(conn["id"])
    _enforce_tool_rate_limit(ctx, "zendesk", cid)
    try:
        subdomain, email, api_token, oauth_token = resolve_zendesk_auth(
            ctx.client,
            ctx.org_id,
            conn,
            ctx.settings,
            environment_name=ctx.environment_name,
        )
    except ValueError as exc:
        raise ToolValidationError(str(exc)) from exc
    if oauth_token:
        return cid, subdomain, None, None, oauth_token
    if not email or not api_token:
        raise ToolAuthExpiredError("Zendesk OAuth or email/api_token secrets not configured")
    return cid, subdomain, email, api_token, None


def _github_token(ctx: ToolContext, params: dict[str, Any]) -> tuple[str, str]:
    from app.connectors.connector_tool_auth import resolve_github_access_token

    conn = _connector_by_type(ctx, "github", params)
    cid = str(conn["id"])
    _enforce_tool_rate_limit(ctx, "github", cid)
    token = resolve_github_access_token(
        ctx.client,
        ctx.org_id,
        cid,
        ctx.settings,
        environment_name=ctx.environment_name,
    )
    if not token:
        raise ToolAuthExpiredError("GitHub OAuth or PAT not configured")
    return cid, token


def _github_owner_repo(ctx: ToolContext, cid: str, params: dict[str, Any]) -> tuple[str, str]:
    conn = get_connector(ctx.client, ctx.org_id, cid, environment_name=ctx.environment_name) or {}
    cfg = conn.get("config") or {}
    owner = params.get("owner") or cfg.get("owner")
    repo = params.get("repo") or cfg.get("repo")
    if not owner or not repo:
        raise ToolValidationError("GitHub action requires owner and repo")
    return str(owner), str(repo)


def _google_vendor_token(ctx: ToolContext, vendor: str, params: dict[str, Any]) -> tuple[str, str]:
    from app.connectors.google_vendor_oauth import ensure_google_vendor_session, normalize_google_vendor
    from app.intelligence_packs.shared.auth_mode import canonical_connector_vendor
    from app.core.safe_dict import safe_normalize_stored_dict

    conn = _connector_by_type(ctx, vendor, params)
    stored_vendor = str(conn.get("vendor") or conn.get("type") or "")
    if (normalize_google_vendor(stored_vendor) or canonical_connector_vendor(stored_vendor)) != (
            normalize_google_vendor(vendor) or canonical_connector_vendor(vendor)):
        raise ToolValidationError("Google connector vendor mismatch")
    cid = str(conn["id"])
    _enforce_tool_rate_limit(ctx, vendor, cid)
    oauth_token, oauth_err = ensure_google_vendor_session(
        ctx.client, ctx.org_id, cid, ctx.settings, environment_name=ctx.environment_name, vendor=vendor
    )
    if oauth_token:
        return cid, oauth_token
    if vendor == "google_calendar" and safe_normalize_stored_dict(conn, key="config").get("auth_provider") != "managed":
        legacy = get_decrypted_secret(ctx.client, cid, "access_token", ctx.settings, org_id=ctx.org_id)
        if legacy:
            return cid, legacy
    raise ToolAuthExpiredError(oauth_err or f"{vendor} not connected")


def _google_calendar_token(ctx: ToolContext, params: dict[str, Any]) -> tuple[str, str]:
    return _google_vendor_token(ctx, "google_calendar", params)


def _ga_property_id(conn: dict[str, Any], params: dict[str, Any]) -> str:
    pid = params.get("property_id") or params.get("propertyId")
    if pid:
        return str(pid).strip()
    cfg = conn.get("config") or {}
    linked = (cfg.get("property_id") or cfg.get("propertyId") or "").strip()
    if not linked:
        raise ToolValidationError("analytics actions require property_id or linked GA4 property")
    return linked


def _gsc_site_url(conn: dict[str, Any], params: dict[str, Any]) -> str:
    site = params.get("site_url") or params.get("siteUrl")
    if site:
        return str(site).strip()
    cfg = conn.get("config") or {}
    linked = (cfg.get("site_url") or cfg.get("siteUrl") or "").strip()
    if not linked:
        raise ToolValidationError(
            "searchconsole actions require site_url or a linked Search Console site"
        )
    return linked


def _ads_developer_token(ctx: ToolContext) -> str:
    token = (getattr(ctx.settings, "google_ads_developer_token", None) or "").strip()
    if not token:
        raise ToolValidationError(
            "Google Ads developer token is not configured. "
            "Set GOOGLE_ADS_DEVELOPER_TOKEN (Google Ads Manager → Tools → API Center)."
        )
    return token


def _ads_customer_id(conn: dict[str, Any], params: dict[str, Any]) -> str:
    cid = params.get("customer_id") or params.get("customerId")
    if cid:
        return str(cid).strip().replace("-", "")
    cfg = conn.get("config") or {}
    linked = str(cfg.get("customer_id") or cfg.get("customerId") or "").strip().replace("-", "")
    if not linked:
        raise ToolValidationError(
            "google_ads actions require customer_id or a linked Google Ads customer"
        )
    return linked


def _ads_login_customer_id(conn: dict[str, Any], params: dict[str, Any]) -> str | None:
    login = params.get("login_customer_id") or params.get("loginCustomerId")
    if login:
        return str(login).strip().replace("-", "")
    cfg = conn.get("config") or {}
    linked = str(cfg.get("login_customer_id") or cfg.get("loginCustomerId") or "").strip().replace(
        "-", ""
    )
    return linked or None


def _exec_googleads_campaigns_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_ads import GoogleAdsAPIError, list_campaigns

    conn = _connector_by_type(ctx, "google_ads", params)
    cid, token = _google_vendor_token(ctx, "google_ads", params)
    try:
        campaigns = list_campaigns(
            token,
            _ads_customer_id(conn, params),
            developer_token=_ads_developer_token(ctx),
            login_customer_id=_ads_login_customer_id(conn, params),
            limit=int(params.get("limit") or 50),
        )
    except GoogleAdsAPIError as exc:
        raise _vendor_api_error(exc, "google_ads") from exc
    return NormalizedResult(
        success=True,
        action="googleads.campaigns.list",
        connector_id=cid,
        data={
            "campaigns": campaigns,
            "result_url": f"https://ads.google.com/aw/campaigns?ocid={_ads_customer_id(conn, params)}",
        },
    )


def _exec_googleads_campaigns_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_ads import GoogleAdsAPIError, get_campaign

    conn = _connector_by_type(ctx, "google_ads", params)
    cid, token = _google_vendor_token(ctx, "google_ads", params)
    campaign_id = str(params.get("campaign_id") or params.get("campaignId") or "").strip()
    if not campaign_id:
        raise ToolValidationError("campaign_id is required")
    try:
        campaign = get_campaign(
            token,
            _ads_customer_id(conn, params),
            campaign_id,
            developer_token=_ads_developer_token(ctx),
            login_customer_id=_ads_login_customer_id(conn, params),
        )
    except GoogleAdsAPIError as exc:
        raise _vendor_api_error(exc, "google_ads") from exc
    return NormalizedResult(
        success=True,
        action="googleads.campaigns.get",
        connector_id=cid,
        data=campaign,
    )


def _exec_googleads_ad_groups_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_ads import GoogleAdsAPIError, list_ad_groups

    conn = _connector_by_type(ctx, "google_ads", params)
    cid, token = _google_vendor_token(ctx, "google_ads", params)
    try:
        groups = list_ad_groups(
            token,
            _ads_customer_id(conn, params),
            developer_token=_ads_developer_token(ctx),
            campaign_id=str(params.get("campaign_id") or params.get("campaignId") or "").strip()
            or None,
            login_customer_id=_ads_login_customer_id(conn, params),
            limit=int(params.get("limit") or 50),
        )
    except GoogleAdsAPIError as exc:
        raise _vendor_api_error(exc, "google_ads") from exc
    return NormalizedResult(
        success=True,
        action="googleads.ad_groups.list",
        connector_id=cid,
        data={"ad_groups": groups},
    )


def _exec_googleads_reports_performance(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_ads import GoogleAdsAPIError, performance_report

    conn = _connector_by_type(ctx, "google_ads", params)
    cid, token = _google_vendor_token(ctx, "google_ads", params)
    try:
        report = performance_report(
            token,
            _ads_customer_id(conn, params),
            developer_token=_ads_developer_token(ctx),
            start_date=str(params.get("start_date") or params.get("startDate") or "7daysAgo"),
            end_date=str(params.get("end_date") or params.get("endDate") or "yesterday"),
            campaign_id=str(params.get("campaign_id") or params.get("campaignId") or "").strip()
            or None,
            login_customer_id=_ads_login_customer_id(conn, params),
            limit=int(params.get("limit") or 50),
        )
    except GoogleAdsAPIError as exc:
        raise _vendor_api_error(exc, "google_ads") from exc
    return NormalizedResult(
        success=True,
        action="googleads.reports.performance",
        connector_id=cid,
        data=report,
    )


def _exec_googleads_keywords_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_ads import GoogleAdsAPIError, list_keywords

    conn = _connector_by_type(ctx, "google_ads", params)
    cid, token = _google_vendor_token(ctx, "google_ads", params)
    try:
        keywords = list_keywords(
            token,
            _ads_customer_id(conn, params),
            developer_token=_ads_developer_token(ctx),
            campaign_id=str(params.get("campaign_id") or params.get("campaignId") or "").strip()
            or None,
            ad_group_id=str(params.get("ad_group_id") or params.get("adGroupId") or "").strip()
            or None,
            login_customer_id=_ads_login_customer_id(conn, params),
            limit=int(params.get("limit") or 50),
        )
    except GoogleAdsAPIError as exc:
        raise _vendor_api_error(exc, "google_ads") from exc
    return NormalizedResult(
        success=True,
        action="googleads.keywords.list",
        connector_id=cid,
        data={"keywords": keywords},
    )


def _exec_googleads_campaigns_update_budget(
    ctx: ToolContext, params: dict[str, Any]
) -> NormalizedResult:
    from app.connectors.google_ads import GoogleAdsAPIError, update_campaign_budget

    conn = _connector_by_type(ctx, "google_ads", params)
    cid, token = _google_vendor_token(ctx, "google_ads", params)
    campaign_id = str(params.get("campaign_id") or params.get("campaignId") or "").strip()
    if not campaign_id:
        raise ToolValidationError("campaign_id is required")
    amount = params.get("amount_micros") or params.get("amountMicros")
    if amount is None and params.get("daily_budget"):
        # Convenience: daily_budget in account currency units → micros
        amount = int(float(params["daily_budget"]) * 1_000_000)
    if amount is None:
        raise ToolValidationError("amount_micros or daily_budget is required")
    try:
        result = update_campaign_budget(
            token,
            _ads_customer_id(conn, params),
            developer_token=_ads_developer_token(ctx),
            campaign_id=campaign_id,
            amount_micros=int(amount),
            login_customer_id=_ads_login_customer_id(conn, params),
        )
    except GoogleAdsAPIError as exc:
        raise _vendor_api_error(exc, "google_ads") from exc
    return NormalizedResult(
        success=True,
        action="googleads.campaigns.update_budget",
        connector_id=cid,
        data=result,
    )


def _budget_split_call(ctx: ToolContext, params: dict[str, Any], *budgets: str) -> tuple[str, str, str, dict[str, Any]]:
    """Connector id, token, customer and arguments for a budget move between two campaigns."""
    from decimal import Decimal, InvalidOperation

    try:
        amount = Decimal(str(params.get("daily_amount"))) * 1_000_000
        if not amount.is_finite() or amount != int(amount):
            raise ValueError
        approved = {name: int(str(params.get(name))) for name in budgets}
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ToolValidationError(f"{', '.join(('daily_amount', *budgets))} must be given as numbers") from exc
    campaigns = {name: str(params.get(name) or "").strip() for name in ("from_campaign_id", "to_campaign_id")}
    if not all(campaigns.values()):
        raise ToolValidationError("from_campaign_id and to_campaign_id are required")
    conn = _connector_by_type(ctx, "google_ads", params)
    cid, token = _google_vendor_token(ctx, "google_ads", params)
    return cid, token, _ads_customer_id(conn, params), {
        "developer_token": _ads_developer_token(ctx), "login_customer_id": _ads_login_customer_id(conn, params),
        "amount_micros": int(amount), **campaigns, **approved}


def _exec_googleads_campaigns_get_budget_split(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_ads import GoogleAdsAPIError, read_budget_split

    cid, token, customer, arguments = _budget_split_call(ctx, params)
    try:
        result = read_budget_split(token, customer, **arguments)
    except GoogleAdsAPIError as exc:
        raise _vendor_api_error(exc, "google_ads") from exc
    return NormalizedResult(success=True, action="googleads.campaigns.get_budget_split", connector_id=cid, data={**result, "connector_id": cid})


def _exec_googleads_campaigns_update_budget_split(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_ads import GoogleAdsAPIError, move_campaign_budget

    cid, token, customer, arguments = _budget_split_call(ctx, params, "from_budget_micros", "to_budget_micros")
    try:
        result = move_campaign_budget(token, customer, **arguments)
    except GoogleAdsAPIError as exc:
        raise _vendor_api_error(exc, "google_ads") from exc
    return NormalizedResult(success=True, action="googleads.campaigns.update_budget_split", connector_id=cid, data={**result, "connector_id": cid})


def _exec_googleads_campaigns_pause(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_ads import GoogleAdsAPIError, set_campaign_status

    conn = _connector_by_type(ctx, "google_ads", params)
    cid, token = _google_vendor_token(ctx, "google_ads", params)
    campaign_id = str(params.get("campaign_id") or params.get("campaignId") or "").strip()
    if not campaign_id:
        raise ToolValidationError("campaign_id is required")
    try:
        result = set_campaign_status(
            token,
            _ads_customer_id(conn, params),
            developer_token=_ads_developer_token(ctx),
            campaign_id=campaign_id,
            status="PAUSED",
            login_customer_id=_ads_login_customer_id(conn, params),
        )
    except GoogleAdsAPIError as exc:
        raise _vendor_api_error(exc, "google_ads") from exc
    return NormalizedResult(
        success=True,
        action="googleads.campaigns.pause",
        connector_id=cid,
        data=result,
    )


def _exec_googleads_campaigns_resume(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_ads import GoogleAdsAPIError, set_campaign_status

    conn = _connector_by_type(ctx, "google_ads", params)
    cid, token = _google_vendor_token(ctx, "google_ads", params)
    campaign_id = str(params.get("campaign_id") or params.get("campaignId") or "").strip()
    if not campaign_id:
        raise ToolValidationError("campaign_id is required")
    try:
        result = set_campaign_status(
            token,
            _ads_customer_id(conn, params),
            developer_token=_ads_developer_token(ctx),
            campaign_id=campaign_id,
            status="ENABLED",
            login_customer_id=_ads_login_customer_id(conn, params),
        )
    except GoogleAdsAPIError as exc:
        raise _vendor_api_error(exc, "google_ads") from exc
    return NormalizedResult(
        success=True,
        action="googleads.campaigns.resume",
        connector_id=cid,
        data=result,
    )


def _exec_googleads_accounts_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_ads import GoogleAdsAPIError, list_accessible_customers

    cid, token = _google_vendor_token(ctx, "google_ads", params)
    try:
        customers = list_accessible_customers(
            token,
            developer_token=_ads_developer_token(ctx),
        )
    except GoogleAdsAPIError as exc:
        raise _vendor_api_error(exc, "google_ads") from exc
    return NormalizedResult(
        success=True,
        action="googleads.accounts.list",
        connector_id=cid,
        data={
            "customers": customers,
            "result_url": "https://ads.google.com/",
        },
    )


def _exec_googleads_structure_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_ads import GoogleAdsAPIError, create_search_campaign_structure

    conn = _connector_by_type(ctx, "google_ads", params)
    cid, token = _google_vendor_token(ctx, "google_ads", params)
    campaigns = params.get("campaigns")
    if not isinstance(campaigns, list) or not campaigns:
        raise ToolValidationError("campaigns array is required")
    budget = params.get("daily_budget_total")
    if budget is None:
        budget = params.get("dailyBudgetTotal") or params.get("total_daily_budget")
    if budget is None:
        raise ToolValidationError(
            "daily_budget_total is required (total daily budget across all campaigns)"
        )
    negatives = params.get("negative_keywords") or params.get("negativeKeywords") or []
    if isinstance(negatives, str):
        negatives = [part.strip() for part in negatives.split(",") if part.strip()]
    conversions = params.get("conversion_actions") or params.get("conversionActions") or []
    if not isinstance(conversions, list):
        conversions = []
    try:
        data = create_search_campaign_structure(
            token,
            _ads_customer_id(conn, params),
            developer_token=_ads_developer_token(ctx),
            daily_budget_total=float(budget),
            campaigns=campaigns,
            negative_keywords=[str(x) for x in negatives],
            conversion_actions=conversions,
            status=str(params.get("status") or "PAUSED"),
            login_customer_id=_ads_login_customer_id(conn, params),
        )
    except GoogleAdsAPIError as exc:
        raise _vendor_api_error(exc, "google_ads") from exc
    return NormalizedResult(
        success=True,
        action="googleads.structure.create",
        connector_id=cid,
        data=data,
    )


def _exec_searchconsole_sites_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_search_console import GoogleSearchConsoleAPIError, list_gsc_sites

    cid, token = _google_vendor_token(ctx, "google_search_console", params)
    try:
        sites = list_gsc_sites(token)
    except GoogleSearchConsoleAPIError as exc:
        raise _vendor_api_error(exc, "google_search_console") from exc
    return NormalizedResult(
        success=True,
        action="searchconsole.sites.list",
        connector_id=cid,
        data={"sites": sites, "result_url": "https://search.google.com/search-console"},
    )


def _exec_searchconsole_search_analytics_query(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_search_console import GoogleSearchConsoleAPIError, query_search_analytics
    from app.intelligence_packs.shared.gsc_data_governance import annotate_gsc_tool_result

    conn = _connector_by_type(ctx, "google_search_console", params)
    cid, token = _google_vendor_token(ctx, "google_search_console", params)
    site_url = _gsc_site_url(conn, params)
    start_date = str(params.get("start_date") or params.get("startDate") or "7daysAgo")
    end_date = str(params.get("end_date") or params.get("endDate") or "today")
    raw_dims = params.get("dimensions")
    if isinstance(raw_dims, list) and raw_dims:
        dimensions = [str(d) for d in raw_dims]
    else:
        dimensions = ["page"]
    row_limit = int(params.get("row_limit") or params.get("rowLimit") or 25)
    try:
        payload = query_search_analytics(
            token,
            site_url,
            start_date=start_date,
            end_date=end_date,
            dimensions=dimensions,
            row_limit=row_limit,
            page_url=str(params.get("page_url") or params.get("page") or "") or None,
        )
    except GoogleSearchConsoleAPIError as exc:
        raise _vendor_api_error(exc, "google_search_console") from exc
    return NormalizedResult(
        success=True,
        action="searchconsole.searchAnalytics.query",
        connector_id=cid,
        data=annotate_gsc_tool_result(payload),
    )


def _vendor_api_error(exc: Exception, vendor: str) -> ToolError:
    status = getattr(exc, "status_code", None)
    if status == 429:
        return ToolRateLimitedError(str(exc))
    if status == 401:
        return ToolAuthExpiredError(str(exc))
    if status == 403:
        return ToolPermissionDeniedError(str(exc))
    return ToolValidationError(str(exc))


def _exec_zendesk_tickets_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, subdomain, email, token, oauth_token = _zendesk_credentials(ctx, params)
    ticket_id = params.get("ticket_id") or params.get("ticketId")
    if not ticket_id:
        raise ToolValidationError("zendesk.tickets.get requires ticket_id")
    try:
        ticket = get_ticket(
            subdomain,
            email,
            token,
            ticket_id,
            oauth_access_token=oauth_token,
        )
    except ZendeskAPIError as exc:
        raise _vendor_api_error(exc, "zendesk") from exc
    return NormalizedResult(success=True, action="zendesk.tickets.get", connector_id=cid, data={"ticket": ticket})


def _exec_zendesk_tickets_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, subdomain, email, token, oauth_token = _zendesk_credentials(ctx, params)
    subject = params.get("subject")
    comment = params.get("comment") or params.get("body")
    if not subject or not comment:
        raise ToolValidationError("zendesk.tickets.create requires subject and comment")
    try:
        ticket = create_ticket(
            subdomain,
            email,
            token,
            subject=str(subject),
            comment=str(comment),
            requester_email=params.get("requester_email") or params.get("requesterEmail"),
            priority=params.get("priority"),
            tags=params.get("tags"),
            oauth_access_token=oauth_token,
        )
    except ZendeskAPIError as exc:
        raise _vendor_api_error(exc, "zendesk") from exc
    return NormalizedResult(success=True, action="zendesk.tickets.create", connector_id=cid, data={"ticket": ticket})


def _exec_zendesk_tickets_update(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, subdomain, email, token, oauth_token = _zendesk_credentials(ctx, params)
    ticket_id = params.get("ticket_id") or params.get("ticketId")
    if not ticket_id:
        raise ToolValidationError("zendesk.tickets.update requires ticket_id")
    try:
        ticket = update_ticket(
            subdomain,
            email,
            token,
            ticket_id,
            status=params.get("status"),
            priority=params.get("priority"),
            comment=params.get("comment"),
            tags=params.get("tags"),
            oauth_access_token=oauth_token,
        )
    except ZendeskAPIError as exc:
        raise _vendor_api_error(exc, "zendesk") from exc
    return NormalizedResult(success=True, action="zendesk.tickets.update", connector_id=cid, data={"ticket": ticket})


def _exec_zendesk_tickets_close(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, subdomain, email, token, oauth_token = _zendesk_credentials(ctx, params)
    ticket_id = params.get("ticket_id") or params.get("ticketId")
    if not ticket_id:
        raise ToolValidationError("zendesk.tickets.close requires ticket_id")
    try:
        ticket = close_ticket(
            subdomain,
            email,
            token,
            ticket_id,
            comment=params.get("comment"),
            oauth_access_token=oauth_token,
        )
    except ZendeskAPIError as exc:
        raise _vendor_api_error(exc, "zendesk") from exc
    return NormalizedResult(success=True, action="zendesk.tickets.close", connector_id=cid, data={"ticket": ticket})


def _exec_zendesk_tickets_add_tags(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, subdomain, email, token, oauth_token = _zendesk_credentials(ctx, params)
    ticket_id = params.get("ticket_id") or params.get("ticketId")
    tags = params.get("tags")
    if not ticket_id or not isinstance(tags, list) or not tags:
        raise ToolValidationError("zendesk.tickets.add_tags requires ticket_id and tags[]")
    try:
        result = add_ticket_tags(
            subdomain,
            email,
            token,
            ticket_id,
            [str(t) for t in tags],
            oauth_access_token=oauth_token,
        )
    except ZendeskAPIError as exc:
        raise _vendor_api_error(exc, "zendesk") from exc
    return NormalizedResult(success=True, action="zendesk.tickets.add_tags", connector_id=cid, data={"tags": result})


def _exec_zendesk_tickets_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, subdomain, email, token, oauth_token = _zendesk_credentials(ctx, params)
    try:
        tickets = list_tickets(
            subdomain,
            email,
            token,
            status=params.get("status"),
            limit=int(params.get("limit") or 25),
            page=int(params.get("page") or 1),
            newest_first=params.get("newest_first") is True,
            with_requester=params.get("with_requester") is True,
            oauth_access_token=oauth_token,
        )
    except ZendeskAPIError as exc:
        raise _vendor_api_error(exc, "zendesk") from exc
    result_url = f"https://{subdomain}.zendesk.com/agent/filters/all"
    payload = {"tickets": tickets, "result_url": result_url, "subdomain": subdomain}
    try:
        from app.services.intelligence_pack_tools import emit_pack_source_notification

        count = len(tickets) if isinstance(tickets, list) else 0
        emit_pack_source_notification(
            ctx,
            title=f"Zendesk tickets listed ({subdomain})",
            body=f"Listed {count} ticket(s)",
            result_url=result_url,
            action="zendesk.tickets.list",
        )
    except Exception:  # noqa: BLE001
        pass
    return NormalizedResult(
        success=True,
        action="zendesk.tickets.list",
        connector_id=cid,
        data=payload,
    )


def _exec_zendesk_users_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, subdomain, email, token, oauth_token = _zendesk_credentials(ctx, params)
    user_id = params.get("user_id") or params.get("userId")
    if not user_id:
        raise ToolValidationError("zendesk.users.get requires user_id")
    try:
        user = zendesk_get_user(
            subdomain,
            email,
            token,
            user_id,
            oauth_access_token=oauth_token,
        )
    except ZendeskAPIError as exc:
        raise _vendor_api_error(exc, "zendesk") from exc
    return NormalizedResult(
        success=True,
        action="zendesk.users.get",
        connector_id=cid,
        data={"user": user},
    )


def _microsoft365_token(ctx: ToolContext, params: dict[str, Any]) -> tuple[str, str]:
    from app.connectors.connector_tool_auth import resolve_microsoft365_access_token

    conn = _connector_by_type(ctx, "microsoft365", params)
    cid = str(conn["id"])
    _enforce_tool_rate_limit(ctx, "microsoft365", cid)
    token = resolve_microsoft365_access_token(
        ctx.client,
        ctx.org_id,
        cid,
        ctx.settings,
        environment_name=ctx.environment_name,
    )
    if not token:
        raise ToolAuthExpiredError("Microsoft 365 OAuth not connected")
    return cid, token


def _exec_microsoft365_users_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.microsoft365 import Microsoft365APIError, get_user

    cid, token = _microsoft365_token(ctx, params)
    user_id = str(params.get("user_id") or params.get("userId") or "me")
    try:
        user = get_user(token, user_id=user_id)
    except Microsoft365APIError as exc:
        raise _vendor_api_error(exc, "microsoft365") from exc
    return NormalizedResult(
        success=True,
        action="microsoft365.users.get",
        connector_id=cid,
        data={"user": user},
    )


def _exec_microsoft365_mail_messages_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.microsoft365 import Microsoft365APIError, list_mail_messages

    cid, token = _microsoft365_token(ctx, params)
    user_id = str(params.get("user_id") or params.get("userId") or "me")
    try:
        data = list_mail_messages(
            token,
            user_id=user_id,
            top=int(params.get("top") or params.get("limit") or 25),
            filter_query=params.get("filter") or params.get("filter_query"),
            search=str(params.get("search") or "") or None,
        )
    except Microsoft365APIError as exc:
        raise _vendor_api_error(exc, "microsoft365") from exc
    return NormalizedResult(
        success=True,
        action="microsoft365.mail.messages.list",
        connector_id=cid,
        data=data,
    )


def _exec_microsoft365_calendar_events_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.microsoft365 import Microsoft365APIError, list_calendar_events

    cid, token = _microsoft365_token(ctx, params)
    user_id = str(params.get("user_id") or params.get("userId") or "me")
    try:
        data = list_calendar_events(
            token,
            user_id=user_id,
            top=int(params.get("top") or params.get("limit") or 25),
            start_datetime=params.get("start") or params.get("start_datetime"),
            end_datetime=params.get("end") or params.get("end_datetime"),
        )
    except Microsoft365APIError as exc:
        raise _vendor_api_error(exc, "microsoft365") from exc
    return NormalizedResult(
        success=True,
        action="microsoft365.calendar.events.list",
        connector_id=cid,
        data=data,
    )


def _exec_github_pulls_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    try:
        pulls = list_pull_requests(token, owner, repo, state=str(params.get("state") or "open"))
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    return NormalizedResult(success=True, action="github.pulls.list", connector_id=cid, data={"pull_requests": pulls})


def _exec_github_issues_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    issue_number = params.get("issue_number") or params.get("issueNumber")
    if not issue_number:
        raise ToolValidationError("github.issues.get requires issue_number")
    try:
        issue = get_issue(token, owner, repo, int(issue_number))
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    return NormalizedResult(success=True, action="github.issues.get", connector_id=cid, data={"issue": issue})


def _exec_github_repos_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    try:
        repository = get_repository(token, owner, repo)
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    return NormalizedResult(success=True, action="github.repos.get", connector_id=cid, data={"repository": repository})


def _exec_github_issues_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    title = params.get("title")
    if not title:
        raise ToolValidationError("github.issues.create requires title")
    try:
        issue = create_issue(token, owner, repo, title=str(title), body=params.get("body"), labels=params.get("labels"))
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    result_url = (issue or {}).get("html_url") if isinstance(issue, dict) else None
    return NormalizedResult(
        success=True,
        action="github.issues.create",
        connector_id=cid,
        data={"issue": issue, "result_url": result_url},
    )


def _exec_github_pulls_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Create a pull request — Batch 1 expansion."""
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    title = params.get("title")
    head = params.get("head")
    base = params.get("base")
    if not title or not head or not base:
        raise ToolValidationError("github.pulls.create requires title, head, and base")
    try:
        pull = create_pull_request(
            token,
            owner,
            repo,
            title=str(title),
            head=str(head),
            base=str(base),
            body=params.get("body"),
            draft=bool(params.get("draft") or False),
        )
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    result_url = (pull or {}).get("html_url") if isinstance(pull, dict) else None
    return NormalizedResult(
        success=True,
        action="github.pulls.create",
        connector_id=cid,
        data={"pull_request": pull, "result_url": result_url},
    )


def _exec_github_actions_runs_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """List workflow runs — Batch 1 expansion."""
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    try:
        data = list_workflow_runs(
            token,
            owner,
            repo,
            per_page=int(params.get("per_page") or params.get("limit") or 10),
            status=params.get("status"),
            branch=params.get("branch"),
        )
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    runs = (data or {}).get("workflow_runs") if isinstance(data, dict) else []
    if not isinstance(runs, list):
        runs = []
    first_url = runs[0].get("html_url") if runs and isinstance(runs[0], dict) else None
    result_url = first_url or f"https://github.com/{owner}/{repo}/actions"
    return NormalizedResult(
        success=True,
        action="github.actions.runs.list",
        connector_id=cid,
        data={
            "workflow_runs": runs,
            "total_count": (data or {}).get("total_count") if isinstance(data, dict) else len(runs),
            "result_url": result_url,
            "summary": f"Listed {len(runs)} GitHub workflow run(s)",
        },
    )


def _exec_github_issues_update(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Update an issue — Batch 1 expansion."""
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    issue_number = params.get("issue_number") or params.get("issueNumber")
    if not issue_number:
        raise ToolValidationError("github.issues.update requires issue_number")
    try:
        issue = update_issue(
            token,
            owner,
            repo,
            int(issue_number),
            title=params.get("title"),
            body=params.get("body"),
            state=params.get("state"),
            labels=params.get("labels"),
        )
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    result_url = (issue or {}).get("html_url") if isinstance(issue, dict) else None
    return NormalizedResult(
        success=True,
        action="github.issues.update",
        connector_id=cid,
        data={"issue": issue, "result_url": result_url},
    )


def _exec_github_issues_comment(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    issue_number = params.get("issue_number") or params.get("issueNumber")
    body = params.get("body") or params.get("comment")
    if not issue_number or not body:
        raise ToolValidationError("github.issues.comment requires issue_number and body")
    try:
        comment = create_issue_comment(token, owner, repo, int(issue_number), str(body))
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    return NormalizedResult(success=True, action="github.issues.comment", connector_id=cid, data={"comment": comment})


def _exec_github_pulls_request_reviewer(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    pull_number = params.get("pull_number") or params.get("pullNumber")
    reviewers = params.get("reviewers")
    if not pull_number or not isinstance(reviewers, list):
        raise ToolValidationError("github.pulls.request_reviewer requires pull_number and reviewers[]")
    try:
        result = request_pull_request_reviewer(
            token, owner, repo, int(pull_number), [str(r) for r in reviewers]
        )
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    return NormalizedResult(
        success=True,
        action="github.pulls.request_reviewer",
        connector_id=cid,
        data={"requested_reviewers": result},
    )


def _exec_github_actions_dispatch(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    workflow_id = params.get("workflow_id") or params.get("workflowId")
    ref = params.get("ref")
    if not workflow_id or not ref:
        raise ToolValidationError("github.actions.dispatch requires workflow_id and ref")
    inputs = params.get("inputs")
    if inputs is not None and not isinstance(inputs, dict):
        raise ToolValidationError("github.actions.dispatch inputs must be an object")
    try:
        dispatch_workflow(
            token,
            owner,
            repo,
            str(workflow_id),
            ref=str(ref),
            inputs={str(k): str(v) for k, v in inputs.items()} if inputs else None,
        )
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    return NormalizedResult(
        success=True,
        action="github.actions.dispatch",
        connector_id=cid,
        data={"dispatched": True, "workflow_id": str(workflow_id), "ref": str(ref)},
    )


def _exec_github_pulls_merge(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    pull_number = params.get("pull_number") or params.get("pullNumber")
    if not pull_number:
        raise ToolValidationError("github.pulls.merge requires pull_number")
    try:
        result = merge_pull_request(
            token,
            owner,
            repo,
            int(pull_number),
            commit_title=params.get("commit_title") or params.get("commitTitle"),
            commit_message=params.get("commit_message") or params.get("commitMessage"),
            merge_method=params.get("merge_method") or params.get("mergeMethod"),
        )
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    return NormalizedResult(success=True, action="github.pulls.merge", connector_id=cid, data=result)


def _exec_github_releases_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    tag_name = params.get("tag_name") or params.get("tagName")
    if not tag_name:
        raise ToolValidationError("github.releases.create requires tag_name")
    try:
        release = create_release(
            token,
            owner,
            repo,
            tag_name=str(tag_name),
            name=params.get("name"),
            body=params.get("body"),
            draft=bool(params.get("draft", False)),
            prerelease=bool(params.get("prerelease", False)),
            target_commitish=params.get("target_commitish") or params.get("targetCommitish"),
        )
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    return NormalizedResult(success=True, action="github.releases.create", connector_id=cid, data={"release": release})


def _exec_github_issues_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    try:
        issues = list_issues(token, owner, repo, state=str(params.get("state") or "open"))
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    return NormalizedResult(success=True, action="github.issues.list", connector_id=cid, data={"issues": issues})


def _exec_github_pulls_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    pull_number = params.get("pull_number") or params.get("pullNumber")
    if not pull_number:
        raise ToolValidationError("github.pulls.get requires pull_number")
    try:
        pull = get_pull_request(token, owner, repo, int(pull_number))
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    return NormalizedResult(success=True, action="github.pulls.get", connector_id=cid, data={"pull_request": pull})


def _exec_github_pulls_close(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _github_token(ctx, params)
    owner, repo = _github_owner_repo(ctx, cid, params)
    pull_number = params.get("pull_number") or params.get("pullNumber")
    if not pull_number:
        raise ToolValidationError("github.pulls.close requires pull_number")
    try:
        pull = close_pull_request(token, owner, repo, int(pull_number))
    except GitHubAPIError as exc:
        raise _vendor_api_error(exc, "github") from exc
    return NormalizedResult(success=True, action="github.pulls.close", connector_id=cid, data={"pull_request": pull})


def _exec_calendar_freebusy(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _google_calendar_token(ctx, params)
    calendar_id = str(params.get("calendar_id") or params.get("calendarId") or "primary")
    time_min = params.get("time_min") or params.get("timeMin")
    time_max = params.get("time_max") or params.get("timeMax")
    if not time_min or not time_max:
        time_min, time_max = default_window_iso()
    try:
        data = query_freebusy(token, calendar_id=calendar_id, time_min=str(time_min), time_max=str(time_max))
    except GoogleCalendarAPIError as exc:
        raise _vendor_api_error(exc, "google_calendar") from exc
    return NormalizedResult(success=True, action="calendar.freebusy", connector_id=cid, data={"freebusy": data})


def _exec_calendar_events_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _google_calendar_token(ctx, params)
    summary = params.get("summary") or params.get("title")
    start_iso = params.get("start") or params.get("start_iso")
    end_iso = params.get("end") or params.get("end_iso")
    if not summary or not start_iso or not end_iso:
        raise ToolValidationError("calendar.events.create requires summary, start, end")
    try:
        event = create_event(
            token,
            calendar_id=str(params.get("calendar_id") or "primary"),
            summary=str(summary),
            description=params.get("description"),
            start_iso=str(start_iso),
            end_iso=str(end_iso),
            attendees=params.get("attendees"),
        )
    except GoogleCalendarAPIError as exc:
        raise _vendor_api_error(exc, "google_calendar") from exc
    return NormalizedResult(success=True, action="calendar.events.create", connector_id=cid, data={"event": event})


def _exec_calendar_events_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _google_calendar_token(ctx, params)
    calendar_id = str(params.get("calendar_id") or params.get("calendarId") or "primary")
    time_min = params.get("time_min") or params.get("timeMin")
    time_max = params.get("time_max") or params.get("timeMax")
    if not time_min or not time_max:
        time_min, time_max = default_window_iso(hours=int(params.get("hours") or 168))
    try:
        data = list_events(
            token,
            calendar_id=calendar_id,
            time_min=str(time_min),
            time_max=str(time_max),
            max_results=int(params.get("max_results") or params.get("maxResults") or 25),
        )
    except GoogleCalendarAPIError as exc:
        raise _vendor_api_error(exc, "google_calendar") from exc
    return NormalizedResult(
        success=True,
        action="calendar.events.list",
        connector_id=cid,
        data={"events": data.get("items") or [], "nextPageToken": data.get("nextPageToken")},
    )


def _exec_calendar_calendars_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    cid, token = _google_calendar_token(ctx, params)
    try:
        data = list_calendars(token, max_results=int(params.get("max_results") or params.get("maxResults") or 25))
    except GoogleCalendarAPIError as exc:
        raise _vendor_api_error(exc, "google_calendar") from exc
    return NormalizedResult(
        success=True,
        action="calendar.calendars.list",
        connector_id=cid,
        data={"calendars": data.get("items") or [], "nextPageToken": data.get("nextPageToken")},
    )


def _exec_analytics_properties_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_analytics import GoogleAnalyticsAPIError, list_ga4_properties

    cid, token = _google_vendor_token(ctx, "google_analytics", params)
    try:
        properties = list_ga4_properties(token)
    except GoogleAnalyticsAPIError as exc:
        raise _vendor_api_error(exc, "google_analytics") from exc
    return NormalizedResult(
        success=True,
        action="analytics.properties.list",
        connector_id=cid,
        data={"properties": properties},
    )


def _exec_analytics_reports_run(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_analytics import GoogleAnalyticsAPIError, run_ga4_report

    conn = _connector_by_type(ctx, "google_analytics", params)
    cid, token = _google_vendor_token(ctx, "google_analytics", params)
    property_id = _ga_property_id(conn, params)
    try:
        report = run_ga4_report(
            token,
            property_id,
            start_date=str(params.get("start_date") or params.get("startDate") or "7daysAgo"),
            end_date=str(params.get("end_date") or params.get("endDate") or "today"),
            dimensions=params.get("dimensions"),
            metrics=params.get("metrics"),
        )
    except GoogleAnalyticsAPIError as exc:
        raise _vendor_api_error(exc, "google_analytics") from exc
    return NormalizedResult(
        success=True,
        action="analytics.reports.run",
        connector_id=cid,
        data={"property_id": property_id, "report": report},
    )


def _exec_analytics_metadata_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_analytics import GoogleAnalyticsAPIError, list_property_metadata

    conn = _connector_by_type(ctx, "google_analytics", params)
    cid, token = _google_vendor_token(ctx, "google_analytics", params)
    property_id = _ga_property_id(conn, params)
    try:
        metadata = list_property_metadata(token, property_id)
    except GoogleAnalyticsAPIError as exc:
        raise _vendor_api_error(exc, "google_analytics") from exc
    return NormalizedResult(
        success=True,
        action="analytics.metadata.list",
        connector_id=cid,
        data={"property_id": property_id, "metadata": metadata},
    )


def _exec_gmail_messages_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.gmail import GmailAPIError, list_messages

    cid, token = _google_vendor_token(ctx, "gmail", params)
    try:
        data = list_messages(
            token,
            query=params.get("query") or params.get("q"),
            max_results=int(params.get("max_results") or params.get("maxResults") or 25),
            page_token=str(params.get("page_token") or params.get("pageToken") or "") or None,
            label_ids=[str(v) for v in (params.get("label_ids") or params.get("labelIds") or []) if str(v)]
            or None,
        )
    except GmailAPIError as exc:
        raise _vendor_api_error(exc, "gmail") from exc
    return NormalizedResult(success=True, action="gmail.messages.list", connector_id=cid, data=data)


def _exec_gmail_messages_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.gmail import GmailAPIError, get_message

    cid, token = _google_vendor_token(ctx, "gmail", params)
    message_id = params.get("message_id") or params.get("messageId")
    if not message_id:
        raise ToolValidationError("gmail.messages.get requires message_id")
    try:
        headers = params.get("metadata_headers") or params.get("metadataHeaders")
        data = get_message(
            token,
            str(message_id),
            format=str(params.get("format") or "full"),
            metadata_headers=[str(h) for h in headers] if isinstance(headers, list) else None,
        )
    except GmailAPIError as exc:
        raise _vendor_api_error(exc, "gmail") from exc
    return NormalizedResult(success=True, action="gmail.messages.get", connector_id=cid, data={"message": data})


def _exec_gmail_messages_send(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.gmail import GmailAPIError, send_message

    cid, token = _google_vendor_token(ctx, "gmail", params)
    to = params.get("to")
    subject = params.get("subject")
    body = params.get("body") or params.get("text")
    if not to or not subject or not body:
        raise ToolValidationError("gmail.messages.send requires to, subject, body")
    from app.services.object_resolution import body_with_file_link

    # This send has no attachment support: an approved file goes in as a link.
    body = body_with_file_link(str(body), params)
    try:
        data = send_message(token, to=str(to), subject=str(subject), body=str(body))
    except GmailAPIError as exc:
        raise _vendor_api_error(exc, "gmail") from exc
    return NormalizedResult(success=True, action="gmail.messages.send", connector_id=cid, data=data)


def _exec_gmail_labels_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.gmail import GmailAPIError, list_labels

    cid, token = _google_vendor_token(ctx, "gmail", params)
    try:
        data = list_labels(token, user_id=str(params.get("user_id") or params.get("userId") or "me"))
    except GmailAPIError as exc:
        raise _vendor_api_error(exc, "gmail") from exc
    return NormalizedResult(success=True, action="gmail.labels.list", connector_id=cid, data=data)


def _exec_drive_files_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_drive import GoogleDriveAPIError, list_files

    cid, token = _google_vendor_token(ctx, "google_drive", params)
    try:
        data = list_files(
            token,
            page_size=int(params.get("page_size") or params.get("pageSize") or 25),
            query=params.get("query") or params.get("q"),
        )
    except GoogleDriveAPIError as exc:
        raise _vendor_api_error(exc, "google_drive") from exc
    return NormalizedResult(success=True, action="drive.files.list", connector_id=cid, data=data)


def _exec_drive_files_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_drive import GoogleDriveAPIError, get_file

    cid, token = _google_vendor_token(ctx, "google_drive", params)
    file_id = params.get("file_id") or params.get("fileId")
    if not file_id:
        raise ToolValidationError("drive.files.get requires file_id")
    try:
        data = get_file(token, str(file_id))
    except GoogleDriveAPIError as exc:
        raise _vendor_api_error(exc, "google_drive") from exc
    return NormalizedResult(success=True, action="drive.files.get", connector_id=cid, data={"file": data})


def _exec_drive_permissions_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_drive import GoogleDriveAPIError, list_permissions

    cid, token = _google_vendor_token(ctx, "google_drive", params)
    file_id = params.get("file_id") or params.get("fileId")
    if not file_id:
        raise ToolValidationError("drive.permissions.list requires file_id")
    try:
        data = list_permissions(token, str(file_id))
    except GoogleDriveAPIError as exc:
        raise _vendor_api_error(exc, "google_drive") from exc
    return NormalizedResult(success=True, action="drive.permissions.list", connector_id=cid, data=data)


def _exec_sheets_spreadsheets_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_sheets import GoogleSheetsAPIError, get_spreadsheet

    cid, token = _google_vendor_token(ctx, "google_sheets", params)
    spreadsheet_id = params.get("spreadsheet_id") or params.get("spreadsheetId")
    if not spreadsheet_id:
        raise ToolValidationError("sheets.spreadsheets.get requires spreadsheet_id")
    try:
        data = get_spreadsheet(token, str(spreadsheet_id))
    except GoogleSheetsAPIError as exc:
        raise _vendor_api_error(exc, "google_sheets") from exc
    return NormalizedResult(
        success=True,
        action="sheets.spreadsheets.get",
        connector_id=cid,
        data={"spreadsheet": data},
    )


def _exec_sheets_values_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_sheets import GoogleSheetsAPIError, get_values

    cid, token = _google_vendor_token(ctx, "google_sheets", params)
    spreadsheet_id = params.get("spreadsheet_id") or params.get("spreadsheetId")
    range_a1 = params.get("range") or params.get("rangeA1")
    if not spreadsheet_id or not range_a1:
        raise ToolValidationError("sheets.values.get requires spreadsheet_id and range")
    try:
        data = get_values(token, str(spreadsheet_id), str(range_a1))
    except GoogleSheetsAPIError as exc:
        raise _vendor_api_error(exc, "google_sheets") from exc
    return NormalizedResult(success=True, action="sheets.values.get", connector_id=cid, data=data)


def _exec_sheets_values_batch_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_sheets import GoogleSheetsAPIError, batch_get_values

    cid, token = _google_vendor_token(ctx, "google_sheets", params)
    spreadsheet_id = params.get("spreadsheet_id") or params.get("spreadsheetId")
    ranges = params.get("ranges")
    if not spreadsheet_id or not isinstance(ranges, list) or not ranges:
        raise ToolValidationError("sheets.values.batch_get requires spreadsheet_id and ranges[]")
    try:
        data = batch_get_values(token, str(spreadsheet_id), [str(r) for r in ranges])
    except GoogleSheetsAPIError as exc:
        raise _vendor_api_error(exc, "google_sheets") from exc
    return NormalizedResult(success=True, action="sheets.values.batch_get", connector_id=cid, data=data)


def _exec_docs_documents_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_docs import GoogleDocsAPIError, document_plain_text, get_document

    cid, token = _google_vendor_token(ctx, "google_docs", params)
    document_id = params.get("document_id") or params.get("documentId")
    if not document_id:
        raise ToolValidationError("docs.documents.get requires document_id")
    try:
        doc = get_document(token, str(document_id))
        text = document_plain_text(doc)
    except GoogleDocsAPIError as exc:
        raise _vendor_api_error(exc, "google_docs") from exc
    return NormalizedResult(
        success=True,
        action="docs.documents.get",
        connector_id=cid,
        data={"document": doc, "plain_text": text},
    )


def _exec_docs_documents_batch_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    from app.connectors.google_docs import GoogleDocsAPIError, batch_get_documents, document_plain_text

    cid, token = _google_vendor_token(ctx, "google_docs", params)
    document_ids = params.get("document_ids") or params.get("documentIds")
    if not isinstance(document_ids, list) or not document_ids:
        raise ToolValidationError("docs.documents.batch_get requires document_ids[]")
    try:
        docs = batch_get_documents(token, [str(d) for d in document_ids])
    except GoogleDocsAPIError as exc:
        raise _vendor_api_error(exc, "google_docs") from exc
    return NormalizedResult(
        success=True,
        action="docs.documents.batch_get",
        connector_id=cid,
        data={
            "documents": [
                {"document": doc, "plain_text": document_plain_text(doc)} for doc in docs
            ]
        },
    )


_TOOL_REGISTRY: dict[str, ToolExecutor] = {
    "slack.post_message": _exec_slack_post_message,
    "slack.conversations.list": _exec_slack_conversations_list,
    "slack.conversations.history": _exec_slack_conversations_history,
    "slack.users.list": _exec_slack_users_list,
    "slack.users.info": _exec_slack_users_info,
    "slack.conversations.join": _exec_slack_conversations_join,
    "email.send": _exec_email_send,
    "email.messages.queue": _exec_email_messages_queue,
    "email.delivery.status": _exec_email_delivery_status,
    "email.send.template": _exec_email_send_template,
    "email.batch.send": _exec_email_batch_send,
    "webhook.post": _exec_webhook_post,
    "hubspot.contacts.get": _exec_hubspot_contacts_get,
    "hubspot.contacts.update": _exec_hubspot_contacts_update,
    "hubspot.notes.create": _exec_hubspot_notes_create,
    "hubspot.notes.delete": _exec_hubspot_notes_delete,
    "hubspot.tasks.prepare": _exec_hubspot_tasks_prepare,
    "hubspot.tasks.create": _exec_hubspot_tasks_create,
    "hubspot.tasks.get": _exec_hubspot_tasks_get,
    "hubspot.deals.update_stage": _exec_hubspot_deals_update_stage,
    "hubspot.sequences.enroll": _exec_hubspot_sequences_enroll,
    "hubspot.contacts.create": _exec_hubspot_contacts_create,
    "hubspot.contacts.delete": _exec_hubspot_contacts_delete,
    "hubspot.contacts.search": _exec_hubspot_contacts_search,
    "hubspot.contacts.list": _exec_hubspot_contacts_list,
    "hubspot.associations.create": _exec_hubspot_associations_create,
    "hubspot.deals.get": _exec_hubspot_deals_get,
    "hubspot.deals.create": _exec_hubspot_deals_create,
    "hubspot.deals.delete": _exec_hubspot_deals_delete,
    "hubspot.deals.update": _exec_hubspot_deals_update,
    "hubspot.lists.add_contact": _exec_hubspot_lists_add_contact,
    "hubspot.lists.create": _exec_hubspot_lists_create,
    "hubspot.lists.get": _exec_hubspot_lists_get,
    "hubspot.companies.search": _exec_hubspot_companies_search,
    "hubspot.companies.create": _exec_hubspot_companies_create,
    "hubspot.companies.update": _exec_hubspot_companies_update,
    "hubspot.meetings.search": _exec_hubspot_meetings_search,
    "hubspot.meetings.get": _exec_hubspot_meetings_get,
    "hubspot.emails.search": _exec_hubspot_emails_search,
    "hubspot.contacts.outreach": _exec_hubspot_contacts_outreach,
    "hubspot.associations.list": _exec_hubspot_associations_list,
    "hubspot.pipelines.list": _exec_hubspot_pipelines_list,
    "hubspot.tickets.create": _exec_hubspot_tickets_create,
    "hubspot.tickets.get": _exec_hubspot_tickets_get,
    "hubspot.owners.list": _exec_hubspot_owners_list,
    "hubspot.deals.search": _exec_hubspot_deals_search,
    "hubspot.deals.list": _exec_hubspot_deals_list,
    "hubspot.companies.get": _exec_hubspot_companies_get,
    "hubspot.tickets.search": _exec_hubspot_tickets_search,
    "hubspot.campaigns.list": _exec_hubspot_campaigns_list,
    "hubspot.campaigns.update": _exec_hubspot_campaigns_update,
    "salesforce.leads.get": _exec_salesforce_leads_get,
    "salesforce.leads.update": _exec_salesforce_leads_update,
    "salesforce.accounts.get": _exec_salesforce_accounts_get,
    "salesforce.opportunities.create": _exec_salesforce_opportunities_create,
    "salesforce.opportunities.update_stage": _exec_salesforce_opportunities_update_stage,
    "salesforce.tasks.create": _exec_salesforce_tasks_create,
    "salesforce.leads.create": _exec_salesforce_leads_create,
    "salesforce.leads.search": _exec_salesforce_leads_search,
    "salesforce.contacts.search": _exec_salesforce_contacts_search,
    "salesforce.query": _exec_salesforce_query,
    "salesforce.opportunities.get": _exec_salesforce_opportunities_get,
    "salesforce.opportunities.update": _exec_salesforce_opportunities_update,
    "salesforce.accounts.create": _exec_salesforce_accounts_create,
    "salesforce.accounts.update": _exec_salesforce_accounts_update,
    "quickbooks.invoices.list": _exec_quickbooks_invoices_list,
    "quickbooks.invoices.get": _exec_quickbooks_invoices_get,
    "quickbooks.payments.list": _exec_quickbooks_payments_list,
    "quickbooks.vendors.get": _exec_quickbooks_vendors_get,
    "quickbooks.customers.list": _exec_quickbooks_customers_list,
    "quickbooks.customers.get": _exec_quickbooks_customers_get,
    "quickbooks.customers.search": _exec_quickbooks_customers_search,
    "quickbooks.vendors.list": _exec_quickbooks_vendors_list,
    "quickbooks.accounts.list": _exec_quickbooks_accounts_list,
    "quickbooks.bills.list": _exec_quickbooks_bills_list,
    "quickbooks.bills.get": _exec_quickbooks_bills_get,
    "quickbooks.companyinfo.get": _exec_quickbooks_companyinfo_get,
    "quickbooks.invoices.create": _exec_quickbooks_invoices_create,
    "quickbooks.customers.create": _exec_quickbooks_customers_create,
    "quickbooks.payments.create": _exec_quickbooks_payments_create,
    "quickbooks.journalentries.create": _exec_quickbooks_journalentries_create,
    "stripe.invoices.list": _exec_stripe_invoices_list,
    "stripe.subscriptions.get": _exec_stripe_subscriptions_get,
    "stripe.subscriptions.renewal": _exec_stripe_subscriptions_renewal,
    "stripe.subscriptions.list": _exec_stripe_subscriptions_list,
    "stripe.subscriptions.update": _exec_stripe_subscriptions_update,
    "pagerduty.incidents.acknowledge": _exec_pagerduty_incidents_acknowledge,
    "pagerduty.incidents.add_note": _exec_pagerduty_incidents_add_note,
    "pagerduty.incidents.escalate": _exec_pagerduty_incidents_escalate,
    "pagerduty.incidents.get": _exec_pagerduty_incidents_get,
    "pagerduty.incidents.list": _exec_pagerduty_incidents_list,
    "pagerduty.incidents.notes.list": _exec_pagerduty_incidents_notes_list,
    "pagerduty.incidents.resolve": _exec_pagerduty_incidents_resolve,
    "pagerduty.incidents.reassign": _exec_pagerduty_incidents_reassign,
    "pagerduty.services.list": _exec_pagerduty_services_list,
    "pagerduty.oncalls.list": _exec_pagerduty_oncalls_list,
    "jira.issues.create": _exec_jira_issues_create,
    "jira.issues.get": _exec_jira_issues_get,
    "jira.issues.search": _exec_jira_issues_search,
    "jira.issues.update": _exec_jira_issues_update,
    "jira.issues.assign": _exec_jira_issues_assign,
    "jira.issues.transition": _exec_jira_issues_transition,
    "jira.issues.transitions.list": _exec_jira_issues_transitions_list,
    "jira.issues.comment": _exec_jira_issues_comment,
    "jira.projects.list": _exec_jira_projects_list,
    "jira.users.search": _exec_jira_users_search,
    "zendesk.tickets.get": _exec_zendesk_tickets_get,
    "zendesk.tickets.create": _exec_zendesk_tickets_create,
    "zendesk.tickets.close": _exec_zendesk_tickets_close,
    "zendesk.tickets.update": _exec_zendesk_tickets_update,
    "zendesk.tickets.add_tags": _exec_zendesk_tickets_add_tags,
    "zendesk.tickets.list": _exec_zendesk_tickets_list,
    "zendesk.users.get": _exec_zendesk_users_get,
    "microsoft365.users.get": _exec_microsoft365_users_get,
    "microsoft365.mail.messages.list": _exec_microsoft365_mail_messages_list,
    "microsoft365.calendar.events.list": _exec_microsoft365_calendar_events_list,
    "github.pulls.list": _exec_github_pulls_list,
    "github.issues.get": _exec_github_issues_get,
    "github.repos.get": _exec_github_repos_get,
    "github.issues.create": _exec_github_issues_create,
    "github.issues.update": _exec_github_issues_update,
    "github.issues.comment": _exec_github_issues_comment,
    "github.pulls.create": _exec_github_pulls_create,
    "github.pulls.request_reviewer": _exec_github_pulls_request_reviewer,
    "github.actions.dispatch": _exec_github_actions_dispatch,
    "github.actions.runs.list": _exec_github_actions_runs_list,
    "github.pulls.merge": _exec_github_pulls_merge,
    "github.releases.create": _exec_github_releases_create,
    "github.issues.list": _exec_github_issues_list,
    "github.pulls.get": _exec_github_pulls_get,
    "github.pulls.close": _exec_github_pulls_close,
    "calendar.freebusy": _exec_calendar_freebusy,
    "calendar.events.create": _exec_calendar_events_create,
    "calendar.events.list": _exec_calendar_events_list,
    "calendar.calendars.list": _exec_calendar_calendars_list,
    "analytics.properties.list": _exec_analytics_properties_list,
    "analytics.reports.run": _exec_analytics_reports_run,
    "analytics.metadata.list": _exec_analytics_metadata_list,
    "searchconsole.sites.list": _exec_searchconsole_sites_list,
    "searchconsole.searchAnalytics.query": _exec_searchconsole_search_analytics_query,
    "googleads.campaigns.list": _exec_googleads_campaigns_list,
    "googleads.campaigns.get": _exec_googleads_campaigns_get,
    "googleads.ad_groups.list": _exec_googleads_ad_groups_list,
    "googleads.reports.performance": _exec_googleads_reports_performance,
    "googleads.keywords.list": _exec_googleads_keywords_list,
    "googleads.campaigns.update_budget": _exec_googleads_campaigns_update_budget,
    "googleads.campaigns.get_budget_split": _exec_googleads_campaigns_get_budget_split,
    "googleads.campaigns.update_budget_split": _exec_googleads_campaigns_update_budget_split,
    "googleads.campaigns.pause": _exec_googleads_campaigns_pause,
    "googleads.campaigns.resume": _exec_googleads_campaigns_resume,
    "googleads.accounts.list": _exec_googleads_accounts_list,
    "googleads.structure.create": _exec_googleads_structure_create,
    "gmail.messages.list": _exec_gmail_messages_list,
    "gmail.messages.get": _exec_gmail_messages_get,
    "gmail.messages.send": _exec_gmail_messages_send,
    "gmail.labels.list": _exec_gmail_labels_list,
    "drive.files.list": _exec_drive_files_list,
    "drive.files.get": _exec_drive_files_get,
    "drive.permissions.list": _exec_drive_permissions_list,
    "sheets.spreadsheets.get": _exec_sheets_spreadsheets_get,
    "sheets.values.get": _exec_sheets_values_get,
    "sheets.values.batch_get": _exec_sheets_values_batch_get,
    "docs.documents.get": _exec_docs_documents_get,
    "docs.documents.batch_get": _exec_docs_documents_batch_get,
}

from app.services.linkedin_tools import LINKEDIN_TOOL_EXECUTORS
from app.services.marketo_tools import TOOL_EXECUTORS as MARKETO_TOOL_EXECUTORS
from app.services.netsuite_tools import NETSUITE_TOOL_EXECUTORS
from app.services.segment_tools import TOOL_EXECUTORS as SEGMENT_TOOL_EXECUTORS
from app.services.workday_tools import WORKDAY_TOOL_EXECUTORS
from app.services.xero_tools import XERO_TOOL_EXECUTORS
from app.services.bamboohr_tools import BAMBOOHR_TOOL_EXECUTORS
from app.services.fhir_tools import FHIR_TOOL_EXECUTORS
from app.services.clio_tools import CLIO_TOOL_EXECUTORS
from app.services.real_estate_tools import REAL_ESTATE_TOOL_EXECUTORS
from app.services.greenhouse_tools import GREENHOUSE_TOOL_EXECUTORS
from app.services.constant_contact_tools import CONSTANT_CONTACT_TOOL_EXECUTORS
from app.services.clickup_tools import CLICKUP_TOOL_EXECUTORS
from app.services.intercom_tools import INTERCOM_TOOL_EXECUTORS
from app.services.asana_tools import ASANA_TOOL_EXECUTORS
from app.services.monday_tools import MONDAY_TOOL_EXECUTORS
from app.services.odoo_tools import ODOO_TOOL_EXECUTORS
from app.services.canva_tools import CANVA_TOOL_EXECUTORS
from app.services.figma_tools import FIGMA_TOOL_EXECUTORS
from app.services.microsoft365_teams_tools import MICROSOFT365_TEAMS_SHAREPOINT_TOOLS
from app.services.connected_files_tools import CONNECTED_FILE_TOOLS
from app.services.apollo_tools import APOLLO_TOOL_EXECUTORS
from app.services.clay_tools import CLAY_TOOL_EXECUTORS
from app.services.engagebay_tools import ENGAGEBAY_TOOL_EXECUTORS
from app.services.pipedrive_tools import PIPEDRIVE_TOOL_EXECUTORS
from app.services.semrush_tools import SEMRUSH_TOOL_EXECUTORS
from app.services.ahrefs_tools import AHREFS_TOOL_EXECUTORS
from app.services.finseo_tools import FINSEO_TOOL_EXECUTORS
from app.services.ai_visibility_ui_tools import AI_VISIBILITY_UI_TOOL_EXECUTORS
from app.services.pdl_tools import PDL_TOOL_EXECUTORS
from app.services.plaid_tools import PLAID_TOOL_EXECUTORS
from app.services.gusto_tools import GUSTO_TOOL_EXECUTORS
from app.services.platform_health_tools import PLATFORM_HEALTH_TOOL_EXECUTORS
from app.services.connectwise_tools import CONNECTWISE_TOOL_EXECUTORS
from app.services.managed_service_desk_tools import MANAGED_SERVICE_DESK_TOOL_EXECUTORS
from app.services.managed_security_tools import MANAGED_SECURITY_TOOL_EXECUTORS
from app.services.managed_business_tools import MANAGED_BUSINESS_TOOL_EXECUTORS

_TOOL_REGISTRY.update(NETSUITE_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(WORKDAY_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(MARKETO_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(SEGMENT_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(LINKEDIN_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(XERO_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(BAMBOOHR_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(FHIR_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(CLIO_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(REAL_ESTATE_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(GREENHOUSE_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(CONSTANT_CONTACT_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(CLICKUP_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(INTERCOM_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(ASANA_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(MONDAY_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(ODOO_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(CANVA_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(FIGMA_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(MICROSOFT365_TEAMS_SHAREPOINT_TOOLS)
_TOOL_REGISTRY.update(CONNECTED_FILE_TOOLS)
_TOOL_REGISTRY.update(APOLLO_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(CLAY_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(ENGAGEBAY_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(PIPEDRIVE_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(SEMRUSH_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(AHREFS_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(FINSEO_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(AI_VISIBILITY_UI_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(PDL_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(PLAID_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(GUSTO_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(PLATFORM_HEALTH_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(CONNECTWISE_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(MANAGED_SERVICE_DESK_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(MANAGED_SECURITY_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(MANAGED_BUSINESS_TOOL_EXECUTORS)

from app.services.priority_connector_tools import PRIORITY_CONNECTOR_TOOLS
from app.services.intelligence_pack_tools import INTELLIGENCE_PACK_TOOL_EXECUTORS
from app.connectors.catalog_http.registry import build_catalog_http_executors

from app.services.generated_image_tool import execute_generate_image
_TOOL_REGISTRY["assistant.generate_image"] = execute_generate_image
from app.services.native_runtime.tools import NATIVE_EXECUTORS
_TOOL_REGISTRY.update(NATIVE_EXECUTORS)

_TOOL_REGISTRY.update(PRIORITY_CONNECTOR_TOOLS)
_TOOL_REGISTRY.update(INTELLIGENCE_PACK_TOOL_EXECUTORS)
_TOOL_REGISTRY.update(build_catalog_http_executors(skip=set(_TOOL_REGISTRY.keys())))

# Workflow step type → canonical tool action
STEP_TYPE_TO_ACTION: dict[str, str] = {
    "slack_post_message": "slack.post_message",
    "email_send": "email.send",
    "webhook_post": "webhook.post",
}


def _resolve_tool_executor(action: str, ctx: ToolContext | None = None) -> ToolExecutor | None:
    """Resolve built-in, org-private sandbox, or public partner tool executor."""
    from app.connectors.action_catalog.tool_aliases import resolve_registry_action

    resolved = resolve_registry_action(action, set(_TOOL_REGISTRY.keys()))
    executor = _TOOL_REGISTRY.get(resolved)
    if executor:
        return executor
    from app.connectors.sdk.registry import get_public_partner_executor
    partner = get_public_partner_executor(action)
    if partner is not None:
        return partner
    if ctx and ctx.client and ctx.org_id and ctx.settings.private_connector_runtime_enabled:
        vendor = action.split(".", 1)[0] if "." in action else ""
        if vendor:
            from app.connectors.private.runtime import make_private_executor
            from app.connectors.sdk.manifest import parse_manifest
            from app.services.private_connector_bundle_service import (
                ensure_private_scopes_registered,
                get_active_bundle_for_vendor,
            )

            bundle = get_active_bundle_for_vendor(ctx.client, ctx.org_id, vendor)
            if bundle:
                sources = bundle.get("package_sources") or {}
                handler_source = sources.get("handlers.py") if isinstance(sources, dict) else None
                if handler_source:
                    ensure_private_scopes_registered(parse_manifest(bundle.get("manifest") or {}))
                    return make_private_executor(handler_source, action, ctx.settings)
    if action.startswith("smartlead."):
        from app.connectors.partners.smartlead_outreach import ensure_smartlead_registered
        ensure_smartlead_registered()
        from app.connectors.sdk.registry import get_partner_executor
        return get_partner_executor(action)
    if action.startswith("prospecting."):
        from app.plays.prospecting_stage_handlers import register_prospecting_stage_handlers
        register_prospecting_stage_handlers()
        from app.connectors.sdk.registry import get_partner_executor
        return get_partner_executor(action)
    if action.startswith(("hunter.", "emailable.", "apollo.", "snov.", "millionverifier.")):
        from app.connectors.partners.prospecting_providers import register_prospecting_handlers
        from app.connectors.sdk.registry import get_partner_executor
        # Existing built-ins were already checked above. Prospecting partner
        # handlers only fill actions that have no canonical implementation.
        register_prospecting_handlers()
        return get_partner_executor(action)
    from app.connectors.sdk.registry import get_partner_executor

    return get_partner_executor(action)


def list_registered_actions() -> list[str]:
    from app.connectors.sdk.registry import list_partner_actions

    return sorted(set(_TOOL_REGISTRY.keys()) | set(list_partner_actions()))


def registered_actions_fingerprint() -> tuple[object, frozenset[str], frozenset[str], int]:
    """Capture the actual action-key sets for registry-derived discovery caches.

    A registry dictionary can replace or rename an action without changing its
    length. Counts alone left cached tool/Play discovery stale, including when
    partner actions were swapped one-for-one. Preserve registry object identity
    to detect replacement and compare immutable key snapshots to detect
    same-size mutations. This is metadata only: no credentials or provider calls.
    """
    from app.connectors.sdk.registry import list_partner_actions, partner_registry_revision

    return (
        _TOOL_REGISTRY,
        frozenset(_TOOL_REGISTRY),
        frozenset(list_partner_actions()),
        partner_registry_revision(),
    )


logger = logging.getLogger(__name__)


def _finalize_dispatched_write(ctx, action, result, *, key, token, connector_id, audit_unconfirmed=True):
    """One canonical finalizer for provider responses, including bound readbacks."""
    from app.services.write_invoke_idempotency import finalize_write_invoke

    status = "completed" if result.success else "uncertain"
    final = finalize_write_invoke(
        ctx.client, org_id=ctx.org_id, idempotency_key=key, claim_token=token,
        status=status, **({"result": result} if result.success else {}),
    )
    if final.outcome != "finalized":
        logger.error("write_provider_finalize_unconfirmed org_id=%s action=%s outcome=%s",
                     ctx.org_id, action, final.outcome)
        if result.success and audit_unconfirmed:
            _write_tool_audit(ctx, action, result.connector_id or connector_id,
                              "tool.invoke.outcome_uncertain", {"reason": "ledger_finalize_unconfirmed"})
    if not result.success or final.outcome != "finalized":
        return NormalizedResult(
            success=False, action=action, connector_id=result.connector_id or connector_id,
            error_code="outcome_uncertain",
            error_message="The write could not be verified or durably settled. Reconcile before any retry.",
            recovery_key=key,
        )
    return replace(result, recovery_key=key)


def _write_takes_claim(ctx: ToolContext, action: str, *, run_dispatch_required: bool) -> bool:
    """A run-dispatch write always takes its claim; another write when its context requires one or the flag is on."""
    return run_dispatch_required or (
        _is_write_invoke(action) and (
            getattr(ctx, "write_idempotency_required", False)
            or bool(getattr(ctx.settings, "write_invoke_idempotency_enabled", False))
        )
    )


def _log_would_claim(ctx: ToolContext, action: str) -> None:
    """Measurement only (N4 gap 7, owner decision): a write that would take an idempotency claim
    if ``write_invoke_idempotency_enabled`` were on. Identifiers only, no payload; no behaviour.

    The count is an upper bound: the log is written before later refusals (approval scope,
    the queued-write refusal, provider errors), so some logged writes never reach a provider."""
    logger.info(
        "write_idempotency_would_claim org_id=%s action=%s run_id=%s",
        getattr(ctx, "org_id", None), action, getattr(ctx, "run_id", None),
    )


def _resolve_dispatch_connector(ctx: ToolContext, action: str) -> str | None:
    """Resolve the connector a governed run write's executor would use implicitly: the org's active
    connector for the action's system in the run's environment, without allowing a tenant or
    environment fallback.

    The connector is a routing key outside the approval seal. A failed lookup resolves nothing,
    so the write is refused before it is claimed.
    """
    from app.connectors.repository import ACTIVE_CONNECTOR_STATUSES, get_connector_by_type
    from app.services.managed_service_desk_tools import ACTION_PREFIX_CONNECTOR_TYPES

    prefix = str(action or "").split(".", 1)[0].strip().lower()
    vendor = ACTION_PREFIX_CONNECTOR_TYPES.get(prefix, prefix)
    if not vendor or not ctx.client or not ctx.org_id or not ctx.environment_name:
        return None
    try:
        row = get_connector_by_type(ctx.client, ctx.org_id, vendor, environment_name=ctx.environment_name)
    except Exception:
        logger.warning("dispatch_connector_lookup_failed action=%s", action)
        return None
    if (not isinstance(row, dict) or not row.get("id") or str(row.get("org_id") or "") != str(ctx.org_id)
            or row.get("environment") != ctx.environment_name or row.get("status") not in ACTIVE_CONNECTOR_STATUSES):
        return None
    return str(row["id"])


def invoke_tool(ctx: ToolContext, action: str, params: dict[str, Any] | None = None) -> NormalizedResult:
    """Invoke a registered connector tool with audit, rate limits, retries, and agent permissions."""
    from dataclasses import replace

    if getattr(ctx, "write_idempotency_required", False) and not _is_write_invoke(action):
        raise ToolValidationError("Queue-approved action must be classified as a write", code="WRITE_LEDGER_CLASSIFICATION_REQUIRED")
    params = dict(params or {})
    from app.connectors.action_catalog.f1_write_slice import is_f1_write_action
    from app.services.write_preflight import enforce_invoke_write_preflight

    f1_write = is_f1_write_action(action)
    if not f1_write and not params.get("_capability_resolved_from"):
        from app.services.capability_availability import invoke_capability_with_fallback, is_capability_action

        if is_capability_action(action):
            # Capabilities resolve to a connected provider here, skipping providers that
            # recently refused work and (for Play/objective steps) falling back to the
            # next alternative on a plan, auth or rate-limit refusal.
            return invoke_capability_with_fallback(ctx, action, params, invoke=invoke_tool)
    if f1_write:
        params = enforce_invoke_write_preflight(ctx, action, params)

    from app.services.voice_barge_in_write import (
        raise_if_barge_in_blocks_invoke,
        raise_if_speculative_blocks_invoke,
    )

    raise_if_speculative_blocks_invoke(action)
    raise_if_barge_in_blocks_invoke(ctx, action)

    from app.capability_ontology.resolver import resolve_capability_invoke_action
    from app.connectors.action_catalog.tool_aliases import resolve_registry_action

    from app.services.capability_availability import scoped_connected_hint

    connected_hint = scoped_connected_hint(ctx, params)

    # Catalog F1 WRITE keys (e.g. email.send) collide with capability ids — do not re-resolve.
    cap_resolution = None if f1_write else resolve_capability_invoke_action(
        action,
        connected_integrations=connected_hint or None,
        query=str(params.pop("_capability_query", "") or ""),
        classification=params.pop("_capability_classification", None),
        args=params,
    )
    if cap_resolution is not None:
        if cap_resolution.ambiguous:
            raise ToolValidationError(
                (
                    f"Capability '{cap_resolution.capability_id}' is ambiguous across connected systems "
                    f"({', '.join(cap_resolution.candidates)}). Specify preferred_vendor or name the system."
                ),
                code="CAPABILITY_AMBIGUOUS",
            )
        if not cap_resolution.ok or not cap_resolution.resolved_action:
            raise ToolValidationError(
                f"Capability '{cap_resolution.capability_id}' could not be resolved ({cap_resolution.reason}).",
                code="CAPABILITY_UNRESOLVED",
            )
        registered = set(list_registered_actions())
        action = resolve_registry_action(cap_resolution.resolved_action, registered)
        params["_capability_resolved_from"] = cap_resolution.capability_id
        params["_capability_resolved_vendor"] = cap_resolution.resolved_vendor

    if params.get("_capability_resolved_from"):
        from app.services.capability_availability import enforce_capability_parameters

        params = enforce_capability_parameters(params["_capability_resolved_from"], params)

    # One write-authority check for every caller (shadow by default; see write_authority).
    from app.services.write_authority import WriteAuthorityError, check_write_authority

    try:
        declared_authority = check_write_authority(
            action,
            settings=getattr(ctx, "settings", None),
            org_id=ctx.org_id,
            actor_id=getattr(ctx, "actor_id", None),
        )
    except WriteAuthorityError as exc:
        raise ToolValidationError(str(exc), code=WriteAuthorityError.code) from exc

    # Explicit autonomous writes cannot fall back to the global shadow policy.
    # A fresh, same-tenant approved run is required at the shared invoke spine.
    if _is_write_invoke(action) and getattr(ctx, "autonomous_write_guarded", False):
        from app.services.canvas_write_gate import require_approved_authority_run
        if (declared_authority is None or declared_authority.kind != "run"
                or not ctx.run_id):
            raise ToolValidationError(
                "Autonomous write requires verified run approval",
                code="autonomous_write_approval_required",
            )
        require_approved_authority_run(
            client=ctx.client, org_id=ctx.org_id, run_id=ctx.run_id,
            authority_ref=declared_authority.ref,
        )

    approved_authority_run = None
    if declared_authority is not None and declared_authority.kind == "run":
        from app.services.canvas_write_gate import require_approved_authority_run

        approved_authority_run = require_approved_authority_run(
            client=ctx.client, org_id=ctx.org_id, run_id=ctx.run_id,
            authority_ref=declared_authority.ref,
        )

    # Module 0 — credential/isolation guard on the shared write spine (chat/ReAct/canvas).
    from app.services.conversation_write_guard import (
        ConversationWriteBlockedError,
        assert_org_write_allowed,
    )

    try:
        assert_org_write_allowed(
            ctx.org_id,
            actor_id=getattr(ctx, "actor_id", None),
            resource="tool invoke",
        )
    except ConversationWriteBlockedError as exc:
        raise ToolValidationError(str(exc), code="ORG_WRITE_ISOLATION") from exc
    federation_token = params.pop("federation_token", None) or params.pop("federationToken", None)
    federation_grant_id = params.pop("federation_grant_id", None) or params.pop("federationGrantId", None)
    federated_grant = None
    if federation_token or federation_grant_id:
        from app.services.federated_connector_service import (
            FederatedConnectorError,
            resolve_federated_tool_context,
        )

        try:
            federated_grant = resolve_federated_tool_context(
                ctx.client,
                grantee_org_id=ctx.org_id,
                action=action,
                federation_token=str(federation_token) if federation_token else None,
                federation_grant_id=str(federation_grant_id) if federation_grant_id else None,
            )
        except FederatedConnectorError as exc:
            raise ToolValidationError(str(exc), code=exc.code) from exc
        params["connector_id"] = federated_grant.connector_id
        ctx = replace(
            ctx,
            org_id=federated_grant.grantor_org_id,
            connector_id=federated_grant.connector_id,
        )
    if ctx.run_id:
        from app.services.agent_interrupt_service import AgentExecutionInterrupted, enforce_interrupt

        try:
            enforce_interrupt(ctx.client, ctx.org_id, "workflow_run", str(ctx.run_id), actor_id=ctx.actor_id)
        except AgentExecutionInterrupted as exc:
            raise ToolValidationError(f"Execution interrupted ({exc.signal})") from exc
    if ctx.task_id:
        from app.services.agent_interrupt_service import AgentExecutionInterrupted, enforce_interrupt

        try:
            enforce_interrupt(ctx.client, ctx.org_id, "agent_job", str(ctx.task_id), actor_id=ctx.actor_id)
        except AgentExecutionInterrupted as exc:
            raise ToolValidationError(f"Execution interrupted ({exc.signal})") from exc
    if ctx.operator_id:
        from app.services.autonomous_budget_service import (AutonomousBudgetExceededError, AutonomousBudgetUnavailableError, enforce_autonomous_tool_budget)

        try:
            enforce_autonomous_tool_budget(
                ctx.client,
                ctx.org_id,
                str(ctx.operator_id),
                actor_id=ctx.actor_id or None,
                require_autonomous=bool(getattr(ctx, "autonomous_write_guarded", False)),
            )
        except (AutonomousBudgetExceededError, AutonomousBudgetUnavailableError) as exc:
            raise ToolValidationError(str(exc), code=exc.code) from exc

    from app.connectors.action_catalog.f1_read_slice import is_f1_read_action
    from app.connectors.action_catalog.f1_write_slice import is_f1_write_action
    from app.services.read_preflight import enforce_invoke_preflight
    from app.services.write_preflight import enforce_invoke_write_preflight

    if is_f1_read_action(action):
        params = enforce_invoke_preflight(ctx, action, params)
        proof = ctx.preflight_result
        if getattr(ctx, "cognitive_invoke", False):
            plan_id = getattr(proof, "plan_id", None) or getattr(ctx, "plan_id", None)
            step_id = getattr(proof, "step_id", None) or getattr(ctx, "step_id", None)
            if not plan_id or not step_id:
                raise ToolValidationError(
                    "Cognitive connector execution requires plan_id and step_id",
                    code="PLAN_LINEAGE_REQUIRED",
                )
            if proof is not None:
                if not getattr(proof, "plan_id", None):
                    proof.plan_id = plan_id
                if not getattr(proof, "step_id", None):
                    proof.step_id = step_id
    elif is_f1_write_action(action):
        params = enforce_invoke_write_preflight(ctx, action, params)

    if getattr(ctx, "write_idempotency_required", False) and not _is_write_invoke(action):
        raise ToolValidationError("Queue-approved action must be classified as a write", code="WRITE_LEDGER_CLASSIFICATION_REQUIRED")
    executor = _resolve_tool_executor(action, ctx)
    if not executor:
        raise ToolNotFoundError(f"Unknown tool action: {action}")
    if action == "salesforce.opportunities.update" and "deal_id" in params:
        _validate_salesforce_shared_deal_update(params)

    from app.connectors.sdk.registry import get_public_partner_action
    from app.services.connector_execution_authority import account_vendor, bind_write_account

    partner = get_public_partner_action(action)
    explicit_account = params.get("connector_id") or params.get("connectorId") or ctx.connector_id
    if _is_write_invoke(action) or (explicit_account and account_vendor(action, executor)):
        try:
            ctx = bind_write_account(ctx, action, params, executor)
        except ToolConnectorNotConnectedError as exc:
            # Account admission failed before provider dispatch. Never record an
            # untrusted (potentially foreign) connector identifier or argument.
            _write_tool_audit(ctx, action, None, "tool.invoke.failed", {
                "error_code": exc.code, "provider_invoked": False,
                "refusal_stage": "connector_account",
            })
            raise
        if partner is not None:
            params["connector_id"] = ctx.connector_id
    connector_id = params.get("connector_id") or ctx.connector_id
    connector_type = "platform" if action == "assistant.generate_image" or action in NATIVE_EXECUTORS else action.split(".", 1)[0] if "." in action else action
    cid = str(connector_id) if connector_id else None
    try:
        from app.services.hipaa_service import HipaaComplianceError, enforce_hipaa_for_tool_invoke

        enforce_hipaa_for_tool_invoke(ctx.client, ctx.org_id, action, cid)
    except HipaaComplianceError as exc:
        _write_tool_audit(
            ctx,
            action,
            cid,
            "tool.invoke.failed",
            {"error_code": exc.code, "error": str(exc)[:200]},
        )
        raise ToolValidationError(str(exc), code=exc.code) from exc
    from app.services.agent_guardrail_limits import AgentGuardrailLimitError, enforce_agent_guardrail_limits

    try:
        enforce_agent_guardrail_limits(ctx, action)
    except AgentGuardrailLimitError as exc:
        _write_tool_audit(
            ctx,
            action,
            cid,
            "tool.invoke.failed",
            {"error_code": exc.code, "error": str(exc)[:200]},
        )
        return NormalizedResult(
            success=False,
            action=action,
            error_code=exc.code,
            error_message=str(exc),
            connector_id=cid,
        )
    if federated_grant is None:
        try:
            assert_agent_tool_permission(ctx, action, cid, connector_type)
        except ToolPermissionDeniedError as exc:
            _write_tool_audit(
                ctx,
                action,
                cid,
                "tool.invoke.failed",
                {"error_code": exc.code, "error": str(exc)[:200]},
            )
            return NormalizedResult(
                success=False,
                action=action,
                error_code=exc.code,
                error_message=str(exc),
                connector_id=cid,
            )
    _write_tool_audit(ctx, action, cid, "tool.invoke.requested")

    prepared_lineage_required = False
    prepared_binding: dict[str, Any] | None = None
    if _is_write_invoke(action) and ctx.run_id and ctx.client:
        from app.services.canvas_write_gate import load_run_for_write_gate
        from app.services.workflow_approval_scope import block_invoke_by_approval_scope, refusal_explanation

        run_row = approved_authority_run if approved_authority_run is not None else load_run_for_write_gate(ctx.client, ctx.org_id, str(ctx.run_id))
        if run_row is not None:
            definition = run_row.get("definition_snapshot") or run_row.get("definition")
            prepared_lineage_required = isinstance(definition, dict) and "_core_objective_binding" in definition
            if prepared_lineage_required:
                marker = definition.get("_core_objective_binding")
                prepared_binding = marker if isinstance(marker, dict) else {}
            params_raw = run_row.get("parameters") if isinstance(run_row.get("parameters"), dict) else {}
            scope_block = block_invoke_by_approval_scope(
                invoke_action=action,
                run_row=run_row,
                run_parameters=params_raw,
                definition=definition if isinstance(definition, dict) else None,
                invoke_params={**(params if isinstance(params, dict) else {}), **({"connector_id": cid} if cid else {})},
                step_id=str(ctx.step_id) if getattr(ctx, "step_id", None) else None,
                seal_backed=_gate_seal_backed(ctx) if approved_authority_run is not None else None,
            )
            if scope_block is not None:
                code = str(scope_block.get("error_code") or "APPROVAL_SCOPE_BLOCKED")
                # This refusal happens before idempotency, dispatch or a
                # provider call. Record the machine reason, never the blocked
                # arguments/fingerprint. A request audit alone is not proof
                # of refusal, and a preflight proof is not provider evidence.
                _write_tool_audit(ctx, action, cid, "tool.invoke.failed", {
                    "error_code": code, "provider_invoked": False,
                    "refusal_stage": "approval_scope", "explanation": refusal_explanation(code),
                })
                raise ToolValidationError(refusal_explanation(code), code=code)

            if (isinstance(definition, dict) and "_core_ticket_measurement" in definition
                    and action == "freshservice.tickets.update_status"):
                # An installed trigger is not a prepared Objective. Only after
                # checking the exact gate decision above may we join its sealed
                # status to the immutable ticket and reuse the v1 provider check.
                from app.services.gate_write_seal import matching_gate_seal
                from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY

                ticket = definition["_core_ticket_measurement"]
                seal = matching_gate_seal(
                    params_raw.get(APPROVAL_SCOPE_KEY), action,
                    {**params, **({"connector_id": cid} if cid else {})}, str(ctx.step_id or ""),
                )
                approved = (seal or {}).get("arguments") or {}
                if (prepared_binding is not None or approved_authority_run is None
                        or not isinstance(ticket, dict) or not ticket.get("account")
                        or not params_raw.get("_core_objective_environment")
                        or ticket["scope"]["environment_id"] != params_raw["_core_objective_environment"]
                        or approved.get("connector_id") != ticket["arguments"]["connector_id"]
                        or str(approved.get("ticket_id")) != ticket["arguments"]["ticket_id"]
                        or type(approved.get("status")) is not int):
                    raise ToolValidationError("Ticket scope does not match the approved write",
                                              code="freshservice_binding_ticket")
                prepared_binding = {**ticket, "arguments": {**ticket["arguments"], "status": approved["status"]}}

    compensation_snapshot = None
    if ctx.run_id:
        from app.services.compensation_service import prepare_forward_snapshot, record_compensatable_action, should_track_compensation

        if should_track_compensation(ctx, action):
            compensation_snapshot = prepare_forward_snapshot(ctx, action, params)

    from app.services.voice_barge_in_write import begin_write_effect, finish_write_effect

    write_idempotency_key: str | None = None
    write_logical_action_id: str | None = None
    write_claim_token: str | None = None
    run_dispatch_required = _is_write_invoke(action) and (
        getattr(ctx, "autonomous_write_guarded", False)
        or (declared_authority is not None and declared_authority.kind == "run")
    )
    if prepared_lineage_required and (
        not run_dispatch_required or getattr(ctx.settings, "nexus_durable_core_handoff_enabled", False) is not True
    ):
        raise ToolValidationError("Prepared Objective requires observed step lineage", code="prepared_lineage_required")
    run_dispatch_committed = False
    idempotency_enabled = _write_takes_claim(ctx, action, run_dispatch_required=run_dispatch_required)
    if not idempotency_enabled and _is_write_invoke(action):
        _log_would_claim(ctx, action)
    if idempotency_enabled:
        from app.services.write_invoke_idempotency import (
            WriteIdempotencyUnavailable,
            begun_under_older_key,
            build_write_idempotency_key,
            claim_write_invoke,
            inject_provider_idempotency,
        )

        recovery_connector_id = str(params.get("connector_id") or ctx.connector_id or "")
        resolved_implicit_connector = False
        if run_dispatch_required and prepared_binding is None and not recovery_connector_id:
            # The seal authenticates the write parameters, not routing metadata.
            # Resolve once before the claim, then use that exact connector for
            # both the fenced recovery evidence and the provider request.
            recovery_connector_id = _resolve_dispatch_connector(ctx, action) or ""
            if not recovery_connector_id:
                from app.services.write_connector_readiness import assert_write_connector_ready

                assert_write_connector_ready(ctx, action, params)  # a known disconnect says so
                raise WriteIdempotencyUnavailable(
                    "No active connector resolves in the run's environment; nothing was claimed or sent",
                    code="write_connector_unresolved",
                )
            resolved_implicit_connector = True
            cid = recovery_connector_id
        write_idempotency_key, write_logical_action_id = build_write_idempotency_key(ctx, action, params)
        if begun_under_older_key(ctx, action, params, write_idempotency_key):
            raise WriteIdempotencyUnavailable("This run began this change on an earlier server, so it isn't sent again. Check the connected "
                                              "app before starting a new run.", code="write_idempotency_blocked")
        if run_dispatch_required:
            from app.services.write_invoke_idempotency import claim_approved_autonomous_write
            if getattr(ctx.settings, "nexus_durable_core_handoff_enabled", False) is True:
                if not ctx.run_id or not ctx.step_id:
                    raise WriteIdempotencyUnavailable("Missing governed step identity for lineage check")
                verdict = ctx.client.rpc("stage_durable_core_handoff", {
                    "p_org_id": ctx.org_id, "p_environment": ctx.environment_name,
                    "p_run_id": ctx.run_id, "p_step_key": ctx.step_id,
                    "p_action_key": action, "p_write_key": write_idempotency_key,
                }).execute().data
                if prepared_lineage_required and verdict == "absent":
                    # Only the plan's sole governed write may go ahead without a handoff (Nexus review
                    # does not apply to it), and only once that decision is recorded on the run.
                    from app.services.objective_single_write import (
                        record_single_write_exemption,
                        single_write_exemption,
                    )
                    exemption = single_write_exemption(
                        ctx.client, ctx.org_id, run_row,
                        run_id=str(ctx.run_id), step_key=str(ctx.step_id), action=action)
                    if exemption is None or not record_single_write_exemption(
                            ctx.client, ctx.org_id, ctx.actor_id, exemption):
                        raise WriteIdempotencyUnavailable("Prepared Objective has no observed step lineage")
                if verdict not in ("absent", "staged", "duplicate"):
                    raise WriteIdempotencyUnavailable("Scoped planner lineage did not match the governed step")
            claim = claim_approved_autonomous_write(
                ctx.client,
                org_id=ctx.org_id, run_id=ctx.run_id,
                idempotency_key=write_idempotency_key,
                invoke_action=action,
                logical_action_id_value=write_logical_action_id,
            )
        else:
            claim = claim_write_invoke(
                ctx.client,
                org_id=ctx.org_id,
                idempotency_key=write_idempotency_key,
                invoke_action=action,
                logical_action_id_value=write_logical_action_id,
            )
        if claim.outcome == "replay" and claim.replay is not None:
            _write_tool_audit(
                ctx,
                action,
                cid,
                "tool.invoke.completed",
                {"idempotency_replay": True, "idempotency_key": write_idempotency_key[:16]},
            )
            return replace(claim.replay, recovery_key=write_idempotency_key)
        if claim.outcome == "blocked":
            if run_dispatch_required and claim.reason == "reconciliation_required" and claim.status == "uncertain":
                # This run's own receipt: an earlier attempt may have reached the
                # provider. Dispatch stays blocked; the runtime reconciles it.
                from app.services.write_invoke_idempotency import (
                    WriteReconciliationRequired,
                )
                raise WriteReconciliationRequired(
                    "Write requires reconciliation before anything else is sent",
                    details={"action": action, "params": dict(params) if isinstance(params, dict) else {},
                             "requires_reconciliation": True,
                             "idempotency_key": write_idempotency_key},
                )
            raise WriteIdempotencyUnavailable(
                f"Write already in progress or requires reconciliation ({claim.status or claim.reason})",
                code="write_idempotency_blocked",
            )
        if claim.outcome == "error":
            raise WriteIdempotencyUnavailable(
                "Write idempotency ledger unavailable; refusing duplicate-risk invoke",
                code="write_idempotency_unavailable",
            )
        if not claim.claim_token:
            raise WriteIdempotencyUnavailable(
                "Write claim lacks a fencing token; refusing provider dispatch",
                code="write_idempotency_unavailable",
            )
        write_claim_token = claim.claim_token
        if not run_dispatch_required:
            # Generic ledger-backed writes also need durable readback identity.
            # Keep the newer run-specific approval and source binding below intact.
            from app.services.write_invoke_idempotency import (
                bind_write_recovery_context,
                finalize_write_invoke,
            )

            recovery_args = {**params, "_gravitre_recovery_environment": ctx.environment_name}
            if not bind_write_recovery_context(
                ctx.client, org_id=ctx.org_id, idempotency_key=write_idempotency_key,
                claim_token=write_claim_token, invoke_action=action,
                connector_id=cid or "", original_args=recovery_args,
            ):
                cleanup = finalize_write_invoke(
                    ctx.client, org_id=ctx.org_id, idempotency_key=write_idempotency_key,
                    claim_token=write_claim_token, status="failed",
                )
                if cleanup.outcome != "finalized":
                    logger.warning("write_recovery_bind_cleanup_unconfirmed org_id=%s action=%s outcome=%s",
                                   ctx.org_id, action, cleanup.outcome)
                raise WriteIdempotencyUnavailable(
                    "Durable recovery context unavailable; refusing provider dispatch",
                    code="write_idempotency_unavailable",
                )
        if run_dispatch_required and prepared_binding is None:
            from app.services.approved_measurement_source import (
                RECEIPT_SOURCE_ARG,
                approved_create_source,
                approved_write_source,
            )
            from app.services.write_invoke_idempotency import bind_write_recovery_context

            recovery_args = {key: value for key, value in params.items() if key != RECEIPT_SOURCE_ARG}
            # A9 (Core contract, #638 7683610046): the approved measurement source rides on this same fenced
            # receipt, before dispatch, so it survives a worker crash. Connector: the one resolved before the
            # claim; account: the connector's own record; record: the id the write's contract names. Any field
            # missing binds no source: the write still runs and earns no Objective credit.
            try:
                approved_source = approved_write_source(
                    ctx.client, ctx.org_id, environment=str(ctx.environment_name or ""),
                    connector_id=recovery_connector_id, action=action, arguments=recovery_args)
                if approved_source is None:
                    # A create names no record yet: bind connector, environment and account only; the record
                    # id is recorded later, once, from a verified sealed read-back (Core 7686358689).
                    approved_source = approved_create_source(
                        ctx.client, ctx.org_id, environment=str(ctx.environment_name or ""),
                        connector_id=recovery_connector_id, action=action, arguments=recovery_args)
            except Exception as exc:  # noqa: BLE001 — provenance never blocks an authorized write
                logger.warning("approved_measurement_source_unavailable action=%s error_type=%s", action, type(exc).__name__)
                approved_source = None
            if approved_source is not None:
                recovery_args = {**recovery_args, "connector_id": approved_source["connector_id"],
                                 RECEIPT_SOURCE_ARG: approved_source}
            if not bind_write_recovery_context(
                ctx.client, org_id=ctx.org_id,
                idempotency_key=write_idempotency_key,
                claim_token=write_claim_token, invoke_action=action,
                connector_id=recovery_connector_id,
                original_args=recovery_args,
            ):
                # Nothing has crossed the provider boundary. Release only the
                # same fenced claim as failed so a later authorized request can
                # retry the pre-dispatch preparation. This is *not* an uncertain
                # delivery and must never be reconciled as a provider side effect.
                # If the ledger itself is unavailable, the failed finalization
                # leaves the reservation blocked (fail closed).
                from app.services.write_invoke_idempotency import finalize_write_invoke

                cleanup = finalize_write_invoke(
                    ctx.client, org_id=ctx.org_id,
                    idempotency_key=write_idempotency_key,
                    claim_token=write_claim_token, status="failed",
                )
                if cleanup.outcome != "finalized":
                    logger.warning(
                        "write_recovery_bind_cleanup_unconfirmed org_id=%s action=%s outcome=%s",
                        ctx.org_id, action, cleanup.outcome,
                    )
                raise WriteIdempotencyUnavailable(
                    "Durable recovery context unavailable; refusing provider dispatch",
                    code="write_idempotency_unavailable",
                )
        if resolved_implicit_connector:
            params = {**params, "connector_id": recovery_connector_id}
        params = inject_provider_idempotency(params, write_idempotency_key)

    # Last stop check before the provider call, and the record a cancelled
    # voice turn reads to say what had already been done.
    write_effect = begin_write_effect(ctx, action)
    last_error: ToolError | None = None
    own_words = True
    # A single autonomous claim may invoke the provider at most once. Even a
    # seemingly pre-send transport failure is not sufficient evidence to issue
    # another request under the same durable authorization without reconciliation.
    attempts = _invoke_attempt_budget(ctx, action)
    for attempt in range(attempts):
        started = time.perf_counter()
        clear_connector_admission()
        try:
            if _is_write_invoke(action):
                from app.workers.workflow_queue import assert_current_workflow_claim_live

                try:
                    assert_current_workflow_claim_live()
                except Exception as exc:
                    raise ToolValidationError("Workflow execution ownership was lost; write refused", code="workflow_claim_lost") from exc
            if run_dispatch_required:
                # The atomic commitment below rechecks approval under the run lock.
                from app.services.canvas_write_gate import require_approved_authority_run
                require_approved_authority_run(
                    client=ctx.client, org_id=ctx.org_id, run_id=ctx.run_id,
                    authority_ref=declared_authority.ref,
                )
                if prepared_binding is not None:
                    # A sealed Objective write is re-verified against the provider
                    # before dispatch commits: a refusal here sends nothing.
                    from app.services.approved_measurement_source import (
                        OBSERVED_BEFORE, RECEIPT_SOURCE_ARG, measurement_source,
                    )
                    from app.services.write_invoke_idempotency import bind_write_recovery_context

                    if prepared_binding.get("action") != action:
                        raise ToolValidationError("This write is not the sealed Objective write",
                                                  code="prepared_binding_action_mismatch")
                    if prepared_binding.get("version") == 2:
                        # Connector-neutral binding: checked through its capability contract.
                        from app.services.approved_measurement_source import (
                            approved_create_source,
                            approved_write_source,
                        )
                        from app.services.objective_capability_binding import (
                            verify_governed_write_before_dispatch,
                        )

                        verify_governed_write_before_dispatch(ctx, params, prepared_binding)
                        sealed_connector_id = str(params.get("connector_id") or "")
                        sealed_args = {key: value for key, value in params.items() if key != RECEIPT_SOURCE_ARG}
                        # The approved source rides on this fenced receipt as for any governed write; a
                        # system without verified provenance binds none and earns no Objective credit.
                        try:
                            source = approved_write_source(
                                ctx.client, ctx.org_id, environment=str(ctx.environment_name or ""),
                                connector_id=sealed_connector_id, action=action, arguments=sealed_args,
                            ) or approved_create_source(
                                ctx.client, ctx.org_id, environment=str(ctx.environment_name or ""),
                                connector_id=sealed_connector_id, action=action, arguments=sealed_args)
                        except Exception as exc:  # noqa: BLE001 - provenance never blocks an authorized write
                            logger.warning("approved_measurement_source_unavailable action=%s error_type=%s",
                                           action, type(exc).__name__)
                            source = None
                        if source is not None and source["connector_id"] != sealed_connector_id:
                            source = None
                        # The durable recovery context is required before dispatch, with or without a source.
                        if not bind_write_recovery_context(
                            ctx.client, org_id=ctx.org_id, idempotency_key=write_idempotency_key,
                            claim_token=write_claim_token, invoke_action=action, connector_id=sealed_connector_id,
                            original_args={**sealed_args, **({RECEIPT_SOURCE_ARG: source} if source else {})},
                        ):
                            raise WriteIdempotencyUnavailable(
                                "Durable recovery context could not be bound before dispatch")
                    else:
                        from app.services.managed_service_desk_tools import (
                            FRESHSERVICE_STATUS_WRITE,
                            verify_freshservice_write_binding,
                        )

                        if action != FRESHSERVICE_STATUS_WRITE:
                            raise ToolValidationError("This write is not the sealed Objective write",
                                                      code="prepared_binding_action_mismatch")
                        verified = verify_freshservice_write_binding(ctx, params, prepared_binding)
                        source = measurement_source({
                            "connector_id": verified["connector_id"], "environment": ctx.environment_name,
                            "account": verified["account"], "record_id": verified["ticket_id"],
                        })
                        if source is not None and OBSERVED_BEFORE in verified:
                            source = {**source, OBSERVED_BEFORE: verified[OBSERVED_BEFORE]}
                        # Store observed provenance on this fenced receipt, not in the provider arguments.
                        # This remains available even if the worker dies after the write.
                        if source is None or not bind_write_recovery_context(
                            ctx.client, org_id=ctx.org_id, idempotency_key=write_idempotency_key,
                            claim_token=write_claim_token, invoke_action=action, connector_id=source["connector_id"],
                            original_args={**params, RECEIPT_SOURCE_ARG: source},
                        ):
                            raise WriteIdempotencyUnavailable("Approved measurement source could not be bound before dispatch")
                # The local connector token is admission, not delivery: take it
                # before the commit so a decline cannot strand a never-sent write
                # as uncertain behind the committed-dispatch fence.
                from app.services.managed_service_desk_tools import admit_write_before_dispatch
                from app.services.write_invoke_idempotency import commit_run_write_dispatch

                # A connector known to be disconnected is an ordinary refusal here, before the
                # commit; after it, the credential fetch would fence the claim uncertain (N4 gap 9).
                from app.services.write_connector_readiness import assert_write_connector_ready

                assert_write_connector_ready(ctx, action, params)
                # A field the app doesn't have is refused here too: nothing has been sent yet.
                refuse_fields_the_app_does_not_have(ctx, action, params)
                if prepared_binding is None:
                    # An ordinary Play step on a Goal run meets the same deal-write contract.
                    from app.services.objective_capability_binding import (
                        refuse_unprepared_objective_write,
                    )

                    refuse_unprepared_objective_write(ctx, action, params)
                # Nor one of a record that has changed since it was approved.
                from app.services.odoo_tools import refuse_a_plan_that_changed

                refuse_a_plan_that_changed(ctx, action, params)
                admit_write_before_dispatch(ctx, action, params, executor)
                # Current policy and approve-capable roles, re-checked by the commit under the
                # run lock with membership, approvals and run status (Nexus N4 gaps 1-3).
                from app.services.run_dispatch_authority import (
                    DispatchAuthorityUnresolved,
                    current_dispatch_authority,
                )

                try:
                    authority = current_dispatch_authority(ctx.client, str(ctx.org_id), str(ctx.run_id))
                except DispatchAuthorityUnresolved as exc:
                    raise ToolValidationError(
                        "The run's current approval policy could not be checked; nothing was sent",
                        code="workflow_approval_invalid",
                    ) from exc
                dispatch = commit_run_write_dispatch(
                    ctx.client, org_id=ctx.org_id, run_id=ctx.run_id,
                    idempotency_key=write_idempotency_key,
                    claim_token=write_claim_token, claim_generation=claim.claim_generation,
                    invoke_action=action, authority=authority,
                )
                if dispatch.outcome == "denied":
                    stricter = dispatch.reason in {"approval_policy_tightened", "approvals_not_eligible"}
                    raise ToolValidationError(
                        "Workflow approval no longer authorizes this write; nothing was sent "
                        f"({dispatch.reason})" + (". The approval rules, or who may approve, changed after it was approved. "
                                                  "Start the workflow again to have it approved as they are now." if stricter else ""),
                        code="workflow_approval_invalid",
                    )
                if dispatch.outcome != "committed":
                    raise ToolOutcomeUncertainError(
                        "Dispatch commitment could not be confirmed; no provider call was made by this worker",
                        details={"requires_reconciliation": True, "reason": dispatch.reason},
                    )
                run_dispatch_committed = True
            else:
                refuse_fields_the_app_does_not_have(ctx, action, params)
            own_words = False  # From here on, an error can hold what the app answered.
            result = executor(ctx, params)
            if _is_write_invoke(action) and cid and result.success:
                if result.connector_id and str(result.connector_id) != cid:
                    raise ToolOutcomeUncertainError("Provider result did not match the bound connector account")
            finish_write_effect(write_effect, "completed" if result.success else "failed")
            result.latency_ms = result.latency_ms or int((time.perf_counter() - started) * 1000)
            _write_tool_audit(
                ctx,
                action,
                result.connector_id,
                "tool.invoke.completed",
                {"latency_ms": result.latency_ms, "attempt": attempt + 1},
            )
            if federated_grant:
                from app.services.federated_connector_service import audit_federated_tool_invoke

                audit_federated_tool_invoke(
                    ctx.client,
                    grant=federated_grant,
                    action=action,
                    actor_id=ctx.actor_id,
                    success=True,
                )
            if ctx.transparency_log_id:
                try:
                    from app.services.transparency_service import append_tool_invocation

                    append_tool_invocation(
                        ctx.client,
                        org_id=ctx.org_id,
                        log_id=ctx.transparency_log_id,
                        action=action,
                        connector_id=result.connector_id or cid,
                        success=True,
                        latency_ms=result.latency_ms,
                    )
                except Exception:
                    pass
            try:
                from app.services.marketplace_billing_service import (
                    build_invoke_idempotency_key,
                    record_marketplace_usage_for_invoke,
                )

                record_marketplace_usage_for_invoke(
                    ctx.client,
                    ctx.settings,
                    customer_org_id=ctx.org_id,
                    connector_id=result.connector_id or cid,
                    vendor=connector_type,
                    action=action,
                    idempotency_key=build_invoke_idempotency_key(ctx, action, result.connector_id or cid),
                )
            except Exception:
                pass
            if ctx.run_id:
                from app.services.compensation_service import record_compensatable_action, should_track_compensation

                if should_track_compensation(ctx, action):
                    record_compensatable_action(
                        ctx.client,
                        org_id=ctx.org_id,
                        run_id=str(ctx.run_id),
                        step_id=ctx.step_id,
                        forward_action=action,
                        forward_params=params,
                        forward_result=result.data,
                        connector_id=result.connector_id or cid,
                        snapshot=compensation_snapshot,
                    )
            if run_dispatch_committed:
                result = _finalize_dispatched_write(
                    ctx, action, result, key=write_idempotency_key, token=write_claim_token, connector_id=cid,
                )
            elif write_idempotency_key and idempotency_enabled and (
                result.success or getattr(ctx, "write_idempotency_required", False)
            ):
                from app.services.write_invoke_idempotency import finalize_write_invoke

                final = finalize_write_invoke(
                    ctx.client,
                    org_id=ctx.org_id,
                    idempotency_key=write_idempotency_key,
                    claim_token=write_claim_token,
                    status="completed" if result.success else "uncertain",
                    result=result if result.success else None,
                )
                if getattr(ctx, "write_idempotency_required", False) and (
                    not result.success or final.outcome != "finalized"
                ):
                    result = NormalizedResult(
                        success=False, action=action, connector_id=result.connector_id or cid,
                        error_code="outcome_uncertain",
                        error_message="Provider outcome or durable receipt is unconfirmed. Reconcile before retry.",
                        recovery_key=write_idempotency_key,
                    )
            try:
                from app.services.post_publish_marketing_metrics_service import (
                    maybe_record_post_publish_marketing_baseline,
                )

                maybe_record_post_publish_marketing_baseline(ctx, action=action, params=params, result=result)
            except Exception:
                pass
            try:
                from app.services.event_intelligence_service import get_event_intelligence_service

                ei = get_event_intelligence_service(ctx.settings)
                if ei.is_write_action(action):
                    entity_id = str(
                        params.get("id")
                        or params.get("entity_id")
                        or (result.data if isinstance(result.data, dict) else {}).get("id")
                        or cid
                        or ""
                    )
                    payload = dict(params)
                    if isinstance(result.data, dict):
                        payload.update(result.data)
                    ei.schedule_connector_event(
                        ctx.org_id,
                        connector_type,
                        action,
                        entity_id,
                        payload,
                    )
            except Exception:
                pass
            return result
        except Exception as exc:
            tool_exc = _classify_error(exc)
            last_error = tool_exc
            if run_dispatch_committed:
                # Once the committed generation may have crossed the provider
                # boundary, a generic error class is not terminal non-delivery
                # evidence. Keep it uncertain; the recovery fence prevents retry.
                own_words = True
                last_error = ToolOutcomeUncertainError(
                    "Committed provider dispatch requires reconciliation",
                    details={"requires_reconciliation": True, "underlying_code": tool_exc.code},
                )
                break
            if (
                not isinstance(tool_exc, ToolRateLimitedError)
                and _is_write_invoke(action)
                and is_ambiguous_delivery_failure(exc, tool_exc)
            ):
                # Outcome Ownership: the provider may already have applied this
                # write. Replaying it can duplicate the side effect, so stop and
                # hand the caller an uncertain outcome to reconcile.
                last_error = ToolOutcomeUncertainError(
                    f"{action} may have been applied before the connection failed: {exc}",
                    details={
                        "requires_reconciliation": True,
                        "underlying_code": tool_exc.code,
                        "attempt": attempt + 1,
                    },
                )
                break
            if _is_write_invoke(action) and _provider_server_error(exc, tool_exc):
                # A 5xx after the request reached the provider: it may have
                # committed. Same rule as an ambiguous delivery: reconcile, do not
                # replay.
                last_error = ToolOutcomeUncertainError(
                    f"{action} failed at the provider and may have been applied: {exc}",
                    details={
                        "requires_reconciliation": True,
                        "underlying_code": tool_exc.code,
                        "attempt": attempt + 1,
                    },
                )
                break
            if _is_write_invoke(action) and not write_retry_is_safe(exc, tool_exc):
                break
            retryable = isinstance(tool_exc, ToolRateLimitedError) or (
                not isinstance(tool_exc, (ToolValidationError, ToolAuthExpiredError, ToolNotFoundError))
                and attempt < attempts - 1
            )
            if not retryable:
                break
            if attempt < len(_RETRY_BACKOFF_SEC):
                if isinstance(tool_exc, ToolRateLimitedError) and attempt + 1 < attempts:
                    # A transient admission denial is observable even when
                    # the subsequent retry succeeds. Distinguish local DB
                    # admission (never sent) from a provider's own 429.
                    _write_tool_audit(ctx, action, cid, "tool.invoke.deferred", {
                        "error_code": "rate_limited", "attempt": attempt + 1,
                        **({"provider_invoked": False, "refusal_stage": "connector_admission"}
                           if isinstance(exc, RateLimitError) else {}),
                    })
                time.sleep(spread(_RETRY_BACKOFF_SEC[attempt]))

    clear_connector_admission()
    if write_idempotency_key and idempotency_enabled and last_error is not None:
        from app.services.write_invoke_idempotency import finalize_write_invoke

        finalize_write_invoke(
            ctx.client,
            org_id=ctx.org_id,
            idempotency_key=write_idempotency_key,
            claim_token=write_claim_token,
            status="uncertain" if (isinstance(last_error, ToolOutcomeUncertainError) or getattr(ctx, "write_idempotency_required", False)) else "failed",
        )

    finish_write_effect(
        write_effect,
        "uncertain" if isinstance(last_error, ToolOutcomeUncertainError) else "failed",
    )
    assert last_error is not None
    _write_tool_audit(
        ctx,
        action,
        str(connector_id) if connector_id else None,
        "tool.invoke.failed",
        {
            "error_code": last_error.code,
            # What the app answered can repeat what was sent or what a record holds, so it stays with the step and out of this log.
            "error": str(last_error)[:500] if own_words else "The details are with the step that failed, not in this log.",
            **(
                {"vendor_details": kept}
                if (kept := {k: v for k, v in (getattr(last_error, "details", None) or {}).items() if k in _DETAILS_TO_RECORD})
                else {}
            ),
        },
    )
    if ctx.transparency_log_id:
        try:
            from app.services.transparency_service import append_tool_invocation

            append_tool_invocation(
                ctx.client,
                org_id=ctx.org_id,
                log_id=ctx.transparency_log_id,
                action=action,
                connector_id=str(connector_id) if connector_id else None,
                success=False,
                error_code=last_error.code,
            )
        except Exception:
            pass
    return NormalizedResult(
        success=False,
        action=action,
        error_code=last_error.code,
        error_message=str(last_error),
        connector_id=str(connector_id) if connector_id else None,
        recovery_key=write_idempotency_key if isinstance(last_error, ToolOutcomeUncertainError) else None,
    )


def tool_context_from_step(context: Any) -> ToolContext:
    """Build ToolContext from workflows StepContext."""
    params = context.parameters if isinstance(context.parameters, dict) else {}
    operator_id = None
    transparency_log_id = None
    if params.get("_transparency_log_id"):
        transparency_log_id = str(params["_transparency_log_id"])
    if params.get("_autonomous_run") and params.get("operator_id"):
        operator_id = str(params["operator_id"])
    parent_plan = (
        getattr(context, "plan_id", None)
        or params.get("plan_id")
        or params.get("parent_plan_id")
        or (f"workflow:{context.run_id}" if context.run_id else None)
    )
    conversation_id = (
        getattr(context, "conversation_id", None)
        or params.get("conversation_id")
        or None
    )
    return ToolContext(
        settings=context.settings,
        client=context.client,
        org_id=context.org_id,
        actor_id=context.user_id or "workflow_engine",
        environment_name=context.environment_name or "production",
        run_id=context.run_id,
        plan_id=parent_plan,
        step_id=context.step_id,
        step_type=context.step_type,
        operator_id=operator_id,
        transparency_log_id=transparency_log_id,
        connector_id=(context.config or {}).get("connector_id"),
        conversation_id=str(conversation_id) if conversation_id else None,
        cognitive_invoke=False,
        # An autonomous workflow must retain strict atomic approval/claim fencing
        # when crossing the workflow handler -> shared provider invoke boundary.
        autonomous_write_guarded=bool(params.get("_autonomous_run") and context.run_id),
        objective_run=(bool(isinstance(params.get("play"), dict) and params["play"].get("objective_id"))
                       if context.run_id else None),
    )


# Dollar-param aliases that agents were told to "set" but never write as run params.
# Prefer concrete step outputs so marketplace / canvas enrichment packs keep working.
_DOLLAR_STEP_FALLBACKS: dict[str, list[tuple[str, list[str]]]] = {
    "enriched_records": [
        ("clay_outputs", ["enriched_records"]),
        ("clay_outputs", ["records"]),
        ("clay_push", ["records"]),
        ("apollo_contacts_search", ["records"]),
        ("apollo_people_search", ["records"]),
    ],
    "clay_records": [
        ("apollo_contacts_search", ["records"]),
        ("apollo_people_search", ["records"]),
        ("clay_push", ["records"]),
        ("prepare_clay_batch", ["records"]),
    ],
    "records": [
        ("clay_outputs", ["records"]),
        ("clay_push", ["records"]),
        ("apollo_contacts_search", ["records"]),
        ("apollo_people_search", ["records"]),
    ],
}


# A declared ``from_step`` records source and the named steps it may fall back to when empty.
# Apollo contacts search returns ``contacts``, not ``records``; packs bound to it read people.
_FROM_STEP_RECORD_FALLBACKS: dict[str, tuple[str, ...]] = {
    "apollo_contacts_search": ("apollo_people_search",),
}


def _dig_step_path(step_outputs: dict[str, Any] | None, step_id: str, path: list[str]) -> Any:
    output = (step_outputs or {}).get(step_id) or {}
    value: Any = output
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _nonempty_records(value: Any) -> list[Any] | None:
    if isinstance(value, list) and value:
        return value
    return None


def _resolve_dollar_alias(
    name: str,
    parameters: dict[str, Any],
    step_outputs: dict[str, Any] | None,
) -> Any:
    direct = parameters.get(name)
    if direct is not None and direct != "":
        if name.endswith("records") or name == "records":
            nonempty = _nonempty_records(direct)
            if nonempty is not None:
                return nonempty
            # Empty list → try the named fallback steps below.
        else:
            return direct
    for step_id, path in _DOLLAR_STEP_FALLBACKS.get(name, []):
        value = _dig_step_path(step_outputs, step_id, path)
        if name.endswith("records") or name == "records":
            nonempty = _nonempty_records(value)
            if nonempty is not None:
                return nonempty
        elif value is not None and value != "":
            return value
    # Only the named sources above: never whatever other step produced records.
    return None


def _resolve_param_source(
    spec: Any,
    parameters: dict[str, Any],
    step_outputs: dict[str, Any] | None,
) -> Any:
    if isinstance(spec, dict) and spec.get("from_step"):
        step_id = str(spec["from_step"])
        path = spec.get("path") or []
        value = _dig_step_path(step_outputs, step_id, path)
        path_tail = str(path[-1]).lower() if path else ""
        if path_tail in {"records", "enriched_records", "clay_records"} and _nonempty_records(value) is None:
            # An empty declared records source falls back only to the named steps listed for it,
            # never to whatever other step produced records.
            for fallback_step in _FROM_STEP_RECORD_FALLBACKS.get(step_id, ()):
                nonempty = _nonempty_records(_dig_step_path(step_outputs, fallback_step, path))
                if nonempty is not None:
                    return nonempty
        return value
    if is_event_value(spec):
        return event_value(spec, parameters)
    if isinstance(spec, str) and spec.startswith("$"):
        return _resolve_dollar_alias(spec[1:], parameters, step_outputs)
    return spec


# An approved write sends what its reviewed step says, and nothing else its run carries. These two go along because the
# approval check reads them: a connection the step doesn't name is still refused there, not quietly replaced.
_KEPT_BESIDE_APPROVED_VALUES = frozenset({"approval_scope", "connector_id"})


_CLAY_RECORD_WRITES = frozenset({"clay.leads.push", "clay.enrichments.request", "clay.crm.sync"})
_CLAY_RECORD_KEYS = ("records", "record", "payload")


def _bind_clay_records_from_saved_config(
    params: dict[str, Any],
    saved_config: dict[str, Any] | None,
    parameters: dict[str, Any],
    step_outputs: dict[str, Any] | None,
) -> None:
    """A Clay record write sends only records its saved step config binds.

    Each record key is first removed, whatever put it there (run parameters such as a webhook
    body, or run-time enrichment of the config). It is then set only from the saved config's own
    binding (a literal, a ``from_step`` source, or a ``$NAME`` run input the author named), and
    only when that binding resolves to a non-empty value. A binding that is empty or null leaves
    the key absent: it is never filled from run parameters.
    """
    saved = saved_config if isinstance(saved_config, dict) else {}
    declared: dict[str, Any] = {}
    for block in (saved.get("params"), saved.get("param_sources")):
        if isinstance(block, dict):
            declared.update(block)
    for key in _CLAY_RECORD_KEYS:
        params.pop(key, None)
        if key not in declared:
            continue
        resolved = _resolve_param_source(declared[key], parameters, step_outputs)
        if resolved is None or (isinstance(resolved, (str, list, dict, tuple)) and not resolved):
            continue
        if isinstance(resolved, str) and not resolved.strip():
            continue
        if isinstance(resolved, (list, tuple)) and not any(isinstance(r, dict) and r for r in resolved):
            continue  # a list with no non-empty record is no records
        params[key] = resolved


def _is_clay_record_write(action: str) -> bool:
    """A Clay record write by its saved name or by the registry action it resolves to at call time."""
    name = str(action or "").strip().lower()
    if name in _CLAY_RECORD_WRITES:
        return True
    if not name:
        return False
    from app.services.action_selection_gate import resolve_call_time_action

    return str(resolve_call_time_action(str(action).strip()) or "").strip().lower() in _CLAY_RECORD_WRITES


def params_for_step(
    step_type: str,
    config: dict[str, Any],
    parameters: dict[str, Any],
    *,
    step_outputs: dict[str, Any] | None = None,
    declared_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Map workflow step config + parameters to invoke_tool params.

    ``declared_config`` is the saved, reviewed step config before any run-time enrichment
    (``enrich_canvas_step_config_from_ledger``); it alone decides a Clay record write's records.
    Defaults to ``config``.
    """
    cfg = config or {}
    params = dict(parameters)
    play = parameters.get("play")
    if isinstance(play, dict) and play.get("execution_authority") == "canonical_workflow_runtime":
        from app.services.catalog_write_authority import invoke_action_requires_write_approval

        action = (cfg.get("action") or cfg.get("tool_action")) if step_type == "invoke_tool" else STEP_TYPE_TO_ACTION.get(step_type)
        if action and invoke_action_requires_write_approval(str(action)):
            # The run owns routing metadata. Explicit step bindings below still
            # resolve against the original parameters, including a named Play input.
            params.pop("play", None)
    if cfg.get("connector_id"):
        params["connector_id"] = cfg["connector_id"]
    if step_type == "invoke_tool":
        # Merge static params + param_sources (sources win). Previously
        # param_sources OR params dropped literals when both were set.
        sources: dict[str, Any] = {}
        static = cfg.get("params")
        if isinstance(static, dict):
            sources.update(static)
        dynamic = cfg.get("param_sources")
        if isinstance(dynamic, dict):
            sources.update(dynamic)
        # Goal/Play run context stays on StepContext. Forward a context field
        # to the connector only when the reviewed step explicitly binds it.
        from app.services.catalog_write_authority import invoke_action_requires_write_approval

        if (
            isinstance(static, dict)
            and parameters.get("approval_scope")
            and invoke_action_requires_write_approval(str(cfg.get("action") or cfg.get("tool_action") or ""))
        ):
            # Everything else the run carries, such as the body of the event that started it, was not part of what was approved.
            params = {key: value for key, value in params.items() if key in sources or key in _KEPT_BESIDE_APPROVED_VALUES}
        for name in top_level_names(sources) - set(sources):
            params.pop(name, None)  # Only single fields are set here: a record the run carries under that name isn't the step's.
        for key, spec in whole_before_part(sources):
            resolved = _resolve_param_source(spec, parameters, step_outputs)
            if resolved is not None and resolved != "":
                set_value(params, key, resolved)
        action = str(cfg.get("action") or cfg.get("tool_action") or "")
        if _is_clay_record_write(action):
            _bind_clay_records_from_saved_config(
                params, config if declared_config is None else declared_config, parameters, step_outputs)
        # Safety net for the Clay output *read* only: with unbound records it takes them from the
        # named record steps (``$records`` fallbacks), never from any step.
        # Write actions take records only from a source the Play binds.
        if action == "clay.workflows.output.get":
            existing = params.get("records")
            if not _nonempty_records(existing):
                named = _resolve_dollar_alias("records", {}, step_outputs)
                if named is not None:
                    params["records"] = named
    if step_type == "slack_post_message":
        msg_key = cfg.get("message_input_key", "message")
        message = parameters.get(msg_key, parameters.get("message", ""))
        if cfg.get("message_from_step"):
            resolved = _resolve_param_source(cfg["message_from_step"], parameters, step_outputs)
            if resolved is not None and resolved != "":
                message = resolved
        params["message"] = message
        params["channel"] = cfg.get("channel") or parameters.get("channel", "")
    elif step_type == "email_send":
        params["to"] = parameters.get(cfg.get("to_input_key", "to"), "")
        params["subject"] = parameters.get(cfg.get("subject_input_key", "subject"), "")
        params["body"] = parameters.get(cfg.get("body_input_key", "body"), "")
        params["content_type"] = cfg.get("content_type", "text/plain")
    elif step_type == "webhook_post":
        payload_key = cfg.get("payload_input_key", "payload")
        params["payload"] = parameters.get(payload_key)
        params["path"] = cfg.get("path")
        params["headers"] = cfg.get("headers") or {}
    return params


def _gate_seal_backed(ctx: ToolContext):
    """The F1b provenance check for gate seals: the gate's current decision carries it, unspent."""
    from app.services.gate_write_seal import gate_seal_is_current

    def backed(seal: dict[str, Any]) -> bool:
        return gate_seal_is_current(ctx.client, str(ctx.org_id or ""), str(ctx.run_id or ""), seal)

    return backed
