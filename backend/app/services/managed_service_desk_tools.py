"""Managed/Nango service desk tool executors.

These tools use Gravitre's canonical invoke_tool spine. Nango provides managed
authorization/proxying only; permissions, approvals, audit, retries, and write
verification remain owned by Gravitre.
"""
from __future__ import annotations

from app.core.safe_dict import safe_normalize_stored_dict

import time
from datetime import datetime
from typing import Any

import httpx

from app.connectors.nango_client import proxy_request, scoped_connection
from app.connectors.repository import get_connector, get_connector_by_type
from app.connectors.dispatch import connector_capacity
from app.connectors.rate_limit import RateLimitError, enforce_rate_limit, note_connector_admitted
from app.services.approved_measurement_source import (
    FRESHSERVICE_STATUS_WRITE,
    freshservice_account,
    freshservice_provider_id,
)
from app.services.tool_types import (
    NormalizedResult,
    ToolAuthExpiredError,
    ToolContext,
    ToolError,
    ToolValidationError,
)


def _reported_account(remote: Any) -> str | None:
    config = remote.get("connection_config") if isinstance(remote, dict) else None
    return freshservice_account(config.get("subdomain")) if isinstance(config, dict) else None


def _unreachable(exc: Exception) -> bool:
    """The service didn't answer or said it is down, as opposed to refusing this connection."""
    return isinstance(exc, httpx.TransportError) or (
        isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code >= 500)


def _unavailable(vendor: str) -> ToolError:
    return ToolError(f"{vendor} could not be reached", code="connector_unavailable")


def _managed_connector(
    ctx: ToolContext,
    vendor: str,
    params: dict[str, Any],
) -> tuple[str, str, str]:
    conn, connection_id, integration_id, _remote = _managed_connection(ctx, vendor, params)
    return str(conn["id"]), connection_id, integration_id


def _managed_connector_row(
    ctx: ToolContext,
    vendor: str,
    params: dict[str, Any],
) -> tuple[dict[str, Any], str, dict[str, Any], str, str]:
    """The tenant-verified managed connector row and its managed ids (no provider or Nango call)."""
    # Same order as invoke_tool, whose PHI check covers the id it resolves.
    connector_id = params.get("connector_id") or ctx.connector_id or params.get("connectorId")
    conn = None
    if connector_id:
        conn = get_connector(
            ctx.client,
            ctx.org_id,
            str(connector_id),
            environment_name=ctx.environment_name,
        )
    else:
        conn = get_connector_by_type(ctx.client, ctx.org_id, vendor, environment_name=ctx.environment_name)
    if not conn:
        raise ToolValidationError(f"No active {vendor} connector found for org")

    stored_vendor = str(conn.get("vendor") or conn.get("type") or "").strip().lower()
    if stored_vendor != vendor:
        raise ToolValidationError("Connector vendor mismatch")

    if conn.get("org_id") != ctx.org_id or str(conn.get("environment") or ctx.environment_name) != ctx.environment_name:
        raise ToolValidationError("Connector organization or environment mismatch")
    if conn.get("status") not in {"active", "connected", "healthy", "syncing"}:
        raise ToolAuthExpiredError("Connector is not active; reconnect the connector")
    cid = str(conn["id"])
    config = safe_normalize_stored_dict(conn, key="config")
    if str(config.get("auth_provider") or "").strip().lower() != "managed":
        raise ToolValidationError(f"{vendor} connector is not using managed authorization")

    connection_id = str(config.get("managed_connection_id") or "").strip()
    integration_id = str(config.get("managed_integration_id") or "").strip()
    from app.connectors.nango_registry import get_nango_connector_spec
    spec = get_nango_connector_spec(vendor, integration_id=integration_id)
    if spec is None:
        raise ToolValidationError("Managed integration mismatch")
    if not connection_id or not integration_id:
        raise ToolAuthExpiredError(
            f"{vendor} authorization is incomplete; reconnect the connector"
        )

    return conn, cid, config, connection_id, integration_id


def _connection_body(ctx: ToolContext, vendor: str, cid: str, connection_id: str, integration_id: str) -> Any:
    """Nango's record of this workspace's own connection. Reads nothing from the app itself."""
    try:
        remote = scoped_connection(ctx.settings, connection_id=connection_id, integration_id=integration_id,
                                   org_id=ctx.org_id, connector_id=cid)
        if remote.get("error") or remote.get("errors"):
            raise ValueError("Invalid managed credentials")
    except (httpx.HTTPError, ValueError) as exc:
        if _unreachable(exc):
            raise _unavailable(vendor) from exc
        raise ToolAuthExpiredError("Managed account ownership or authorization could not be verified") from exc
    return remote


def _managed_connection(
    ctx: ToolContext,
    vendor: str,
    params: dict[str, Any],
    *,
    check_account: bool = True,
) -> tuple[dict[str, Any], str, str, dict[str, Any]]:
    """The tenant-verified connector row, managed connection ids and Nango's connection body."""
    conn, cid, config, connection_id, integration_id = _managed_connector_row(ctx, vendor, params)
    enforce_rate_limit(ctx.client, ctx.org_id, vendor, vendor, cid)
    remote = _connection_body(ctx, vendor, cid, connection_id, integration_id)
    pinned = config.get("freshservice_subdomain") if vendor == "freshservice" else None
    if check_account and pinned is not None and (
            freshservice_account(pinned) is None or _reported_account(remote) != pinned):
        # The connector was pinned to one Freshservice account; Nango now reports another.
        raise ToolValidationError("Freshservice connection now points at a different account",
                                  code="freshservice_account_mismatch")
    return {**conn, "config": config}, connection_id, integration_id, remote if isinstance(remote, dict) else {}


def _request(
    ctx: ToolContext,
    params: dict[str, Any],
    *,
    vendor: str,
    method: str,
    endpoint: str,
    query: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    cid, connection_id, integration_id = _managed_connector(ctx, vendor, params)
    return cid, _proxy_json(ctx, vendor=vendor, connection_id=connection_id, integration_id=integration_id,
                            method=method, endpoint=endpoint, query=query, body=body)


def _proxy_json(
    ctx: ToolContext,
    *,
    vendor: str,
    connection_id: str,
    integration_id: str,
    method: str,
    endpoint: str,
    query: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        response = proxy_request(
            ctx.settings,
            method=method,
            endpoint=endpoint,
            connection_id=connection_id,
            integration_id=integration_id,
            params=query,
            json_body=body,
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status in {401, 403}:
            raise ToolAuthExpiredError(
                f"{vendor} managed authorization was rejected by the provider"
            ) from exc
        if method == "GET" and _unreachable(exc):  # A write that fails this way may have been applied.
            raise _unavailable(vendor) from exc
        raise ToolValidationError(
            f"{vendor} request failed ({status})"
        ) from exc
    except httpx.TimeoutException as exc:
        if method == "GET":
            raise _unavailable(vendor) from exc
        raise ToolError(f"{vendor} request timed out", code="connector_timeout") from exc
    except httpx.TransportError as exc:
        if method == "GET":
            raise _unavailable(vendor) from exc
        raise ToolError(f"{vendor} request failed: {exc}") from exc

    try:
        data = response.json() if response.content else {}
    except ValueError:
        data = {"raw": response.text[:2000]}
    if not isinstance(data, dict):
        data = {"result": data}
    return data


def _ticket_id(value: Any) -> str:
    text = str(value)
    if not text.isascii() or not text.isdigit() or int(text) <= 0:
        raise ToolValidationError("ticket_id must be a positive integer")
    return text


def _freshservice_tickets_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    allowed = ("filter", "requester_id", "email", "updated_since", "type", "workspace_id", "page", "per_page")
    query = {key: params[key] for key in allowed if params.get(key) is not None}
    cid, data = _request(
        ctx,
        params,
        vendor="freshservice",
        method="GET",
        endpoint="/api/v2/tickets",
        query=query or None,
    )
    tickets = data.get("tickets")
    if not isinstance(tickets, list):  # Not the same as having no tickets.
        raise ToolError("Freshservice didn't answer with a list of tickets")
    return NormalizedResult(
        success=True,
        action="freshservice.tickets.list",
        connector_id=cid,
        data={"tickets": tickets, "count": len(tickets), **{k: v for k, v in data.items() if k != "tickets"}},
    )


def _freshservice_tickets_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    ticket_id = params.get("ticket_id") or params.get("ticketId") or params.get("id")
    if ticket_id is None:
        raise ToolValidationError("freshservice.tickets.get requires ticket_id")
    ticket_id = _ticket_id(ticket_id)
    query = {}
    if params.get("include") is not None:
        query["include"] = params["include"]
    proof = None
    expected = ctx.expected_measurement_source
    if expected is None:
        cid, data = _request(
            ctx, params, vendor="freshservice", method="GET", endpoint=f"/api/v2/tickets/{ticket_id}",
            query=query or None,
        )
    else:
        from app.services.approved_measurement_source import measurement_source

        if (measurement_source(expected) != expected
                or expected["environment"] != ctx.environment_name
                or str(ticket_id) != expected["record_id"]
                or ctx.connector_id != expected["connector_id"]
                or (params.get("connector_id") or params.get("connectorId") or ctx.connector_id) != ctx.connector_id):
            raise ToolValidationError("Measurement read does not match the approved source")
        conn, connection_id, integration_id, remote = _managed_connection(ctx, "freshservice", params)
        cid = str(conn["id"])
        account = _reported_account(remote)
        if (cid != expected["connector_id"] or conn.get("environment") != expected["environment"]
                or account != expected["account"]):
            raise ToolValidationError("Original Freshservice measurement account is unavailable")
        binding = getattr(ctx, "expected_measurement_binding", None)
        if binding is not None:
            scope, args = binding.get("scope"), binding.get("arguments")
            config = conn.get("config") or {}
            if (binding.get("action") != FRESHSERVICE_STATUS_WRITE
                    or not isinstance(scope, dict) or not isinstance(args, dict)
                    or scope.get("org_id") != ctx.org_id or scope.get("environment_name") != ctx.environment_name
                    or args.get("connector_id") != cid or not _same_id(args.get("ticket_id"), ticket_id)
                    or not _same_id(config.get("freshservice_workspace_id"), binding.get("providerWorkspaceId"))
                    or not _same_id(config.get("freshservice_client_id"), binding.get("providerClientId"))):
                raise ToolValidationError("Original Freshservice measurement provider scope is unavailable")
        data = _proxy_json(ctx, vendor="freshservice", connection_id=connection_id, integration_id=integration_id,
                           method="GET", endpoint=f"/api/v2/tickets/{ticket_id}", query=query or None)
        # Never derive the observed record from the requested id as a fallback.
        observed_ticket = data.get("ticket") if isinstance(data.get("ticket"), dict) else data
        proof = measurement_source({"connector_id": cid, "environment": conn.get("environment"),
                                    "account": account, "record_id": observed_ticket.get("id")})
        if proof != expected:
            raise ToolValidationError("Freshservice returned a different or unidentified measurement record")
        if binding is not None and (
                not _same_id(observed_ticket.get("workspace_id"), binding.get("providerWorkspaceId"))
                or not _same_id(observed_ticket.get("client_id"), binding.get("providerClientId"))):
            raise ToolValidationError("Freshservice measurement record moved to another workspace or client")
    ticket = data.get("ticket") if isinstance(data.get("ticket"), dict) else data
    normalized_id = str(ticket.get("id") or ticket_id) if isinstance(ticket, dict) else str(ticket_id)
    return NormalizedResult(
        success=True,
        action="freshservice.tickets.get",
        connector_id=cid,
        data={"ticket": ticket, "id": normalized_id},
        measurement_source=proof,
    )


def _freshservice_ticket_activities(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    ticket_id = params.get("ticket_id") or params.get("ticketId") or params.get("id")
    if ticket_id is None:
        raise ToolValidationError("freshservice.tickets.activities requires ticket_id")
    ticket_id = _ticket_id(ticket_id)
    cid, data = _request(
        ctx,
        params,
        vendor="freshservice",
        method="GET",
        endpoint=f"/api/v2/tickets/{ticket_id}/activities",
    )
    return NormalizedResult(
        success=True,
        action="freshservice.tickets.activities",
        connector_id=cid,
        data={"ticket_id": str(ticket_id), **data},
    )


def _freshservice_ticket_update_status(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    ticket_id = params.get("ticket_id") or params.get("ticketId") or params.get("id")
    status_value = params.get("status")
    if ticket_id is None or status_value is None:
        raise ToolValidationError(
            "freshservice.tickets.update_status requires ticket_id and status"
        )
    ticket_id = _ticket_id(ticket_id)
    cid, data = _request(
        ctx,
        params,
        vendor="freshservice",
        method="PUT",
        endpoint=f"/api/v2/tickets/{ticket_id}",
        body={"status": status_value},
    )
    ticket = data.get("ticket") if isinstance(data.get("ticket"), dict) else data
    normalized_id = str(ticket.get("id") or ticket_id) if isinstance(ticket, dict) else str(ticket_id)
    return NormalizedResult(
        success=True,
        action="freshservice.tickets.update_status",
        connector_id=cid,
        data={
            "ticket": ticket,
            "id": normalized_id,
            "ticket_id": normalized_id,
            "outcome_effect": "updated",
        },
    )


def _refuse(scope: str, message: str) -> ToolValidationError:
    return ToolValidationError(message, code=f"freshservice_binding_{scope}")


def _refuse_unavailable(exc: ToolError) -> None:
    """An app that didn't answer is not a scope that moved. Every other refusal keeps its own scope code."""
    if exc.code == "connector_unavailable":
        raise ToolValidationError("Freshservice was not available to check the approved ticket; nothing was sent",
                                  code="connector_unavailable") from exc


def _same_id(observed: Any, bound: Any) -> bool:
    identifier = freshservice_provider_id(observed)
    return identifier is not None and identifier == freshservice_provider_id(bound)


def _same_instant(observed: Any, bound: Any) -> bool:
    try:
        left = datetime.fromisoformat(str(observed).replace("Z", "+00:00"))
        right = datetime.fromisoformat(str(bound).replace("Z", "+00:00"))
    except ValueError:
        return False
    return left.utcoffset() is not None and right.utcoffset() is not None and left == right


def verify_freshservice_write_binding(
    ctx: ToolContext, params: dict[str, Any], binding: dict[str, Any],
) -> dict[str, Any]:
    """Re-verify a sealed Freshservice write against the provider just before dispatch.

    Three separate checks, each with its own refusal code, so a refusal says
    which scope moved since the reviewer approved:

    * ``freshservice_binding_tenant``: the same connector, organization and
      environment the write was sealed for, with Nango confirming the managed
      connection still belongs to that organization and connector;
    * ``freshservice_binding_account``: the connector revision is unchanged and
      Nango reports the same Freshservice account (subdomain) the connector was
      pinned to, with the same pinned workspace and client;
    * ``freshservice_binding_ticket``: the request writes exactly the sealed
      ticket and status, and Freshservice reports that ticket in the sealed
      workspace and client.

    Raises a validation refusal (nothing has been sent) or returns the verified scope.
    """
    args = binding.get("arguments") if isinstance(binding, dict) else None
    scope = binding.get("scope") if isinstance(binding, dict) else None
    if (not isinstance(args, dict) or not isinstance(scope, dict)
            or binding.get("action") != FRESHSERVICE_STATUS_WRITE):
        raise _refuse("tenant", "The sealed Freshservice write is incomplete")

    # 1. Tenant: organization, environment and connector, then Nango ownership tags.
    connector_id = str(args.get("connector_id") or "")
    if (not connector_id or str(params.get("connector_id") or "") != connector_id
            or scope.get("org_id") != ctx.org_id or scope.get("environment_name") != ctx.environment_name):
        raise _refuse("tenant", "This write is not for the organization, environment or connector that was approved")
    try:
        conn, connection_id, integration_id, remote = _managed_connection(
            ctx, "freshservice", {"connector_id": connector_id}, check_account=False)
    except ToolError as exc:
        _refuse_unavailable(exc)
        raise _refuse("tenant", "The approved Freshservice connection could not be confirmed for this organization") from exc
    if conn.get("id") != connector_id or conn.get("org_id") != ctx.org_id:
        raise _refuse("tenant", "The approved Freshservice connection belongs to another organization")

    # 2. Original account: unchanged connector revision, and the provider reports the pinned account.
    config = conn.get("config") if isinstance(conn.get("config"), dict) else {}
    pinned = freshservice_account(config.get("freshservice_subdomain"))
    if (not _same_instant(conn.get("updated_at"), binding.get("connectorRevision"))
            or pinned is None or _reported_account(remote) != pinned
            or ("account" in binding and binding["account"] != pinned)
            or not _same_id(config.get("freshservice_workspace_id"), binding.get("providerWorkspaceId"))
            or not _same_id(config.get("freshservice_client_id"), binding.get("providerClientId"))):
        raise _refuse("account", "The Freshservice account changed after approval")

    # 3. Ticket scope: the exact sealed ticket and status, in the sealed workspace and client.
    if (not _same_id(params.get("ticket_id"), args.get("ticket_id"))
            or params.get("status") != args.get("status") or type(args.get("status")) is not int):
        raise _refuse("ticket", "This write is not the ticket change that was approved")
    ticket_id = _ticket_id(args["ticket_id"])
    try:
        data = _proxy_json(ctx, vendor="freshservice", connection_id=connection_id, integration_id=integration_id,
                           method="GET", endpoint=f"/api/v2/tickets/{ticket_id}")
    except ToolError as exc:
        _refuse_unavailable(exc)
        raise _refuse("ticket", "Freshservice did not confirm the approved ticket before the write") from exc
    ticket = data.get("ticket") if isinstance(data.get("ticket"), dict) else None
    if (ticket is None or not _same_id(ticket.get("id"), args["ticket_id"])
            or not _same_id(ticket.get("workspace_id"), binding.get("providerWorkspaceId"))
            or not _same_id(ticket.get("client_id"), binding.get("providerClientId"))):
        raise _refuse("ticket", "The approved ticket moved to another workspace or client")
    return {"connector_id": connector_id, "account": pinned, "ticket_id": int(ticket_id),
            "workspace_id": int(ticket["workspace_id"]), "client_id": int(ticket["client_id"]),
            # What the ticket held just before this write, for whoever checks one that got no answer.
            "observed_before": {"status": ticket.get("status"), "updated_at": ticket.get("updated_at")}}


MANAGED_SERVICE_DESK_TOOL_EXECUTORS = {
    "freshservice.tickets.list": _freshservice_tickets_list,
    "freshservice.tickets.get": _freshservice_tickets_get,
    "freshservice.tickets.activities": _freshservice_ticket_activities,
    "freshservice.tickets.update_status": _freshservice_ticket_update_status,
}


MANAGED_SERVICE_DESK_WRITES = frozenset({FRESHSERVICE_STATUS_WRITE})


# F1b: the reads before a write, the sealed one included, can empty the bucket (connector_capacity,
# refill 1/s), so admission waits a bounded time for a refill. Nothing has been sent or committed
# while it waits, and each request still takes one token.
ADMISSION_MAX_WAIT_S = 3.0
_sleep = time.sleep
_clock = time.monotonic


# Where each executor module takes its connector token, so the admission taken before the commit
# uses exactly the executor's own key and the executor's check consumes it instead of taking a second.
#   context: ``_enforce_tool_rate_limit`` -> ``(ctx.step_type or vendor, vendor, connector_id)``
#   vendor:  ``enforce_rate_limit(client, org, vendor, vendor, connector_id)``
# Vendors are the literal connector types each module passes; a write is admitted only when its
# action prefix is one of them. ``tests/connectors/test_dispatch_admission_keys.py`` pins this map to
# the modules' own calls, so a new executor module or key cannot be missed silently.
_CONTEXT = "context"
_VENDOR = "vendor"
DISPATCH_ADMISSION_KEYS: dict[str, tuple[str, frozenset[str]]] = {
    "app.services.tool_service": (_CONTEXT, frozenset({
        "email", "github", "gmail", "google_ads", "google_analytics", "google_calendar", "google_docs",
        "google_drive", "google_search_console", "google_sheets", "hubspot", "jira", "microsoft365",
        "pagerduty", "quickbooks", "salesforce", "slack", "stripe", "webhook", "zendesk"})),
    "app.services.linkedin_tools": (_CONTEXT, frozenset({"linkedin"})),
    "app.services.netsuite_tools": (_CONTEXT, frozenset({"netsuite"})),
    # The Google vendors and Gmail go through one non-literal call
    # (``enforce_rate_limit(ctx.client, ctx.org_id, vendor, vendor, cid)``): proven by the
    # executor-run harness, tests/connectors/test_dispatch_admission_executor_harness.py.
    "app.services.priority_connector_tools": (_VENDOR, frozenset({
        "gmail", "google_analytics", "google_calendar", "google_docs", "google_drive", "google_sheets",
        "microsoft365", "slack", "zendesk"})),
    "app.services.microsoft365_teams_tools": (_VENDOR, frozenset({"microsoft365"})),
    **{f"app.services.{vendor}_tools": (_VENDOR, frozenset({vendor})) for vendor in (
        "ahrefs", "apollo", "asana", "bamboohr", "canva", "clay", "clickup", "clio", "constant_contact",
        "engagebay", "fhir", "figma", "finseo", "greenhouse", "gusto", "intercom", "marketo", "monday",
        "odoo", "pdl", "pipedrive", "plaid", "segment", "semrush", "xero")},
    "app.services.ai_visibility_ui_tools": (_VENDOR, frozenset({"ai_visibility_ui"})),
}


# Action prefixes that name a connector type differently. The token check uses the connector
# type, so admission keys on it too (found by the executor-run harness).
ACTION_PREFIX_CONNECTOR_TYPES: dict[str, str] = {
    "analytics": "google_analytics", "calendar": "google_calendar", "docs": "google_docs",
    "drive": "google_drive", "googleads": "google_ads", "microsoft_teams": "microsoft365",
    "sheets": "google_sheets",
}


def _admission_connector_type(action: str) -> str:
    prefix = action.split(".", 1)[0]
    return ACTION_PREFIX_CONNECTOR_TYPES.get(prefix, prefix)


def dispatch_admission_key(ctx: ToolContext, action: str, executor: Any) -> tuple[str, str] | None:
    """``(step_type, connector_type)`` the executor's own token check will use, or None."""
    vendor = _admission_connector_type(action)
    entry = DISPATCH_ADMISSION_KEYS.get(str(getattr(executor, "__module__", "") or ""))
    if entry is None or vendor not in entry[1]:
        return None
    mode, _vendors = entry
    return ((getattr(ctx, "step_type", None) or vendor) if mode == _CONTEXT else vendor), vendor


def admit_write_before_dispatch(ctx: ToolContext, action: str, params: dict[str, Any], executor: Any) -> None:
    """Take a governed run write's connector token as the last step before its dispatch commits.

    Without this, the executor's own check ran after the commit: a local
    decline there (the sealed pre-write read takes the bucket's only token)
    left a write that never left Gravitre fenced as ``uncertain``. Declining
    here is an ordinary refusal before dispatch. The executor's check then
    uses this token, so each provider request still costs exactly one.

    Managed service-desk writes are admitted on their managed connector row. Other writes are
    admitted on the connector dispatch resolved (``params.connector_id``, else ``ctx.connector_id``),
    under the key the executor's module uses (``DISPATCH_ADMISSION_KEYS``). An executor outside that
    map (a private or partner runtime, a wrapper) is not admitted here and keeps its own check.
    """
    vendor = action.split(".", 1)[0]
    if action in MANAGED_SERVICE_DESK_WRITES:
        if executor is not MANAGED_SERVICE_DESK_TOOL_EXECUTORS.get(action):
            return  # only the managed executor takes this token; another executor admits nothing
        _conn, cid, _config, connection_id, integration_id = _managed_connector_row(ctx, vendor, params)
        # The executor looks the connection up again after the commit, where a failure can no longer be
        # told apart from a write that was sent. A connection already lost is refused here instead.
        _connection_body(ctx, vendor, cid, connection_id, integration_id)
        _admit_with_wait(ctx, vendor, vendor, cid)
        return
    key = dispatch_admission_key(ctx, action, executor)
    if key is None:
        return
    # Do not reserve a token for an unresolved connector: dispatch refuses that write earlier.
    cid = str((params or {}).get("connector_id") or getattr(ctx, "connector_id", None) or "")
    if not cid:
        return
    step_type, connector_type = key
    _admit_with_wait(ctx, step_type, connector_type, cid)
    if action == "clay.crm.sync" and str(getattr(executor, "__module__", "")) == "app.services.clay_tools":
        from app.services.clay_tools import admit_crm_sync_before_dispatch

        admit_crm_sync_before_dispatch(ctx, params, _take_with_wait)


def _admit_with_wait(ctx: ToolContext, step_type: str, vendor: str, cid: str) -> None:
    _take_with_wait(ctx, step_type, vendor, cid)
    note_connector_admitted(ctx.org_id, step_type, vendor, cid)


def _take_with_wait(ctx: ToolContext, step_type: str, vendor: str, cid: str) -> None:
    """Take one token, waiting for a refill up to ``ADMISSION_MAX_WAIT_S``; RateLimitError if not."""
    deadline = _clock() + ADMISSION_MAX_WAIT_S
    while True:
        try:
            enforce_rate_limit(ctx.client, ctx.org_id, step_type, vendor, cid)
            break
        except RateLimitError:
            # Wait for the bucket's next token, never past the deadline; a throttle that
            # does not free in time is still an ordinary refusal before dispatch.
            _capacity, refill = connector_capacity(vendor)
            remaining = deadline - _clock()
            if remaining <= 0 or not refill or float(refill) <= 0:
                raise
            _sleep(min(remaining, 1.0 / float(refill)))
