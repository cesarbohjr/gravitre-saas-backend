"""Account resolution on the existing Core invoke spine.

Generated connector adapters declare the repository key they actually use.
Reviewed native executors share the same resolver; SDK registrations keep
their existing stricter readiness and permission contract. Platform tools
and untraced adapter families are not assigned guessed connector identities.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any

from app.connectors.constants import normalize_environment_name
from app.intelligence_packs.shared.auth_mode import canonical_connector_vendor, connector_type_lookup_keys
from app.services.tool_types import ToolConnectorNotConnectedError, ToolContext


# These native executor families pass ctx.connector_id to tenant-scoped
# repository/credential lookup. Do not add a prefix without tracing its handler.
_NATIVE_VENDORS = frozenset({
    "hubspot", "gmail", "asana", "salesforce", "quickbooks", "stripe",
    "pagerduty", "jira", "slack", "zendesk", "github", "microsoft365",
    "google_calendar", "google_drive", "google_docs", "google_sheets",
    "google_analytics", "google_ads", "apollo", "pipedrive", "canva", "freshservice", "okta",
})
_NATIVE_MODULES = frozenset({
    "app.services.tool_service", "app.services.priority_connector_tools",
    "app.services.asana_tools", "app.services.apollo_tools", "app.services.pipedrive_tools",
    "app.services.canva_tools", "app.services.managed_service_desk_tools", "app.services.managed_security_tools",
})
_DISCONNECTED = frozenset({
    "needs_connection", "pending_auth", "pending", "disconnected",
    "inactive", "disabled", "revoked",
})


def account_vendor(action: str, executor: Any) -> str | None:
    """Resolve only a reviewed actual adapter, not the LLM's integration hint."""
    declared = getattr(executor, "connector_account_vendor", None)
    if isinstance(declared, str) and declared:
        return declared
    vendor = canonical_connector_vendor(action.split(".", 1)[0])
    if getattr(executor, "__module__", None) in _NATIVE_MODULES and vendor in _NATIVE_VENDORS:
        return vendor
    return None


def bind_repository_account(
    ctx: ToolContext, vendor: str, params: dict[str, Any],
) -> ToolContext:
    from app.connectors.repository import get_connector, get_connector_by_type

    if not ctx.org_id or ctx.client is None:
        raise ToolConnectorNotConnectedError("Connector tenant context is unavailable")
    requested = {str(value) for value in (params.get("connector_id"), params.get("connectorId"), ctx.connector_id) if value}
    if len(requested) > 1:
        raise ToolConnectorNotConnectedError("Connector account mismatch")
    explicit = next(iter(requested), None)
    row = (get_connector(ctx.client, ctx.org_id, explicit, environment_name=ctx.environment_name)
           if explicit else get_connector_by_type(ctx.client, ctx.org_id, vendor, environment_name=ctx.environment_name))
    if not isinstance(row, dict) or not row.get("id"):
        raise ToolConnectorNotConnectedError(f"No tenant-owned {vendor} connection is available")
    if str(row.get("org_id") or "") != str(ctx.org_id):
        raise ToolConnectorNotConnectedError("Connector tenant mismatch")
    if not row.get("environment") or normalize_environment_name(row["environment"]) != normalize_environment_name(ctx.environment_name):
        raise ToolConnectorNotConnectedError("Connector workspace mismatch")
    actual = str(row.get("vendor") or row.get("type") or "").strip().lower()
    if actual not in connector_type_lookup_keys(vendor) and canonical_connector_vendor(actual) != canonical_connector_vendor(vendor):
        raise ToolConnectorNotConnectedError(f"Approved connector does not belong to the {vendor} provider")
    if explicit and str(row["id"]) != explicit:
        raise ToolConnectorNotConnectedError("Connector account mismatch")
    if str(row.get("status") or "").strip().lower() in _DISCONNECTED:
        raise ToolConnectorNotConnectedError(f"Selected {vendor} account is not connected")
    return replace(ctx, connector_id=str(row["id"]))


def bind_write_account(ctx: ToolContext, action: str, params: dict[str, Any], executor: Any) -> ToolContext:
    from app.connectors.sdk.registry import get_public_partner_action, resolve_public_partner_connector

    if get_public_partner_action(action) is not None:
        row = resolve_public_partner_connector(ctx, action, params)
        return replace(ctx, connector_id=str(row["id"]))
    vendor = account_vendor(action, executor)
    return bind_repository_account(ctx, vendor, params) if vendor else ctx


def bind_verification_account(ctx: ToolContext, action: str, connector_id: Any) -> ToolContext | None:
    """An independent source read must use the actual write account."""
    from app.connectors.sdk.verification import bind_partner_verification_context

    if ctx is None or not connector_id:
        return None
    if ctx.connector_id and str(ctx.connector_id) != str(connector_id):
        return None
    bound = bind_partner_verification_context(ctx, action, connector_id)
    return replace(bound, connector_id=str(connector_id)) if bound is not None else None
