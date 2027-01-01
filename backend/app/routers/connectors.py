"""BE-30: Integration registry API. Admin-only. Never return secrets."""
from __future__ import annotations

import logging
import httpx
from datetime import datetime, timezone
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from supabase import create_client
from app.core.db import shared_service_client

logger = logging.getLogger(__name__)

from app.auth.dependencies import get_current_user, get_environment_context, get_org_context, require_admin, require_capability
from app.config import Settings, get_settings
from app.connectors.repository import (
    create_connector,
    get_connector,
    get_decrypted_secret,
    get_decrypted_secrets_bulk,
    list_connectors,
    set_secret,
    update_connector,
)
from app.core.crypto import decrypt_value, encrypt_value
from app.core.errors import error_detail
from app.core.safe_dict import safe_normalize_stored_dict
from app.core.supabase_response import response_error
from app.billing.service import ADVANCED_CONNECTORS, get_plan_for_org, require_feature
from app.middleware.entitlements import resolve_entitlements
from app.connectors.connection_health import map_auth_status_to_connector_status, resolve_connector_auth_status
from app.connectors.nango_registry import NANGO_CONNECTOR_VENDORS
from app.connectors.platform import (
    is_connector_type_schema_error,
    masked_api_key_for_response,
    raise_connector_type_schema_error,
    store_connector_api_key,
)
from app.services.partner_marketplace_service import is_published_partner_vendor
from app.services.member_email_visibility import EmailFilter
from app.services.twilio_tools import resolve_twilio_account_sid_from_api_key
from app.connectors.hubspot_oauth import ensure_hubspot_access_token, normalize_vendor
from app.connectors.salesforce_oauth import ensure_salesforce_access_token, normalize_vendor as normalize_salesforce_vendor
from app.workflows.audit import write_audit_event

router = APIRouter(prefix="/api/integrations", tags=["integrations"])
connectors_router = APIRouter(prefix="/api/connectors", tags=["connectors"])

INTEGRATION_TYPES = frozenset(
    {
        "slack",
        "email",
        "webhook",
        "salesforce",
        "hubspot",
        "postgresql",
        "microsoft_365",
        "excel",
        "custom",
    }
)


class CreateIntegrationRequest(BaseModel):
    type: str = Field(
        ...,
        pattern="^(slack|email|webhook|salesforce|hubspot|postgresql|microsoft_365|excel|custom)$",
    )
    config: dict = Field(default_factory=dict)


class UpdateIntegrationRequest(BaseModel):
    config: dict | None = None
    status: str | None = Field(None, pattern="^(active|inactive|error)$")


class SetSecretRequest(BaseModel):
    key_name: str = Field(..., min_length=1, max_length=64)
    value: str = Field(..., min_length=1)


TOOL_CONNECTOR_VENDORS = frozenset(
    {
        "zendesk",
        "connectwise",
        "github",
        "google_calendar",
        "fhir",
        "clio",
        "pipedrive",
    }
)

ALLOWED_CONNECTOR_VENDORS = frozenset(
    {
        "salesforce",
        "hubspot",
        "quickbooks",
        "netsuite",
        "workday",
        "marketo",
        "segment",
        "linkedin",
        "jira",
        "confluence",
        "pagerduty",
        "notion",
        "google_analytics",
        "google_search_console",
        "google_ads",
        "gmail",
        "google_drive",
        "google_docs",
        "google_sheets",
        "google_calendar",
        "slack",
        "postgresql",
        "stripe",
        "microsoft365",
        "microsoft_teams",
        "outlook",
        "zendesk",
        "connectwise",
        "github",
        "email",
        "mailchimp",
        "mixpanel",
        "xero",
        "plaid",
        "twilio",
        "sendgrid",
        "airtable",
        "asana",
        "monday",
        "clickup",
        "zapier",
        "intercom",
        "freshdesk",
        "gorgias",
        "bamboohr",
        "greenhouse",
        "gusto",
        "adp",
        "aws_s3",
        "mongodb",
        "snowflake",
        "motion",
        "constant_contact",
        "hootsuite",
        "n8n",
        "claude",
        "semrush",
        "ahrefs",
        "finseo",
        "ai_visibility_ui",
        "stackadapt",
        "odoo",
        "absorb_lms",
        "canva",
        "figma",
        "apollo",
        "clay",
        "fhir",
        "clio",
        "pipedrive",
        # Phase 1 intelligence / category sources
        "fred",
        "sec_edgar",
        "world_bank",
        "oecd",
        "opencorporates",
        "nvd",
        "cisa_kev",
        "zoominfo",
        "linkedin_sales_navigator",
        "crunchbase",
        "pdl",
        # Phase 2 OAuth / API connectors
        "linear",
        "gitlab",
        "shopify",
        "paypal",
        "brevo",
        "meta_marketing",
        "connectwise",
    }
) | NANGO_CONNECTOR_VENDORS


class ConnectorCreateRequest(BaseModel):
    name: str = Field(..., min_length=1)
    vendor: str = Field(..., min_length=1)
    description: str | None = None
    api_key: str | None = Field(default=None, alias="apiKey")
    webhook_url: str | None = Field(default=None, alias="webhookUrl")
    sync_frequency: str | None = Field(default=None, alias="syncFrequency")
    environment_id: str | None = Field(default=None, alias="environmentId")
    config: dict | None = None
    secrets: dict[str, str] | None = None

    model_config = {"populate_by_name": True}


class ConnectorUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    api_key: str | None = Field(default=None, alias="apiKey")
    webhook_url: str | None = Field(default=None, alias="webhookUrl")
    sync_frequency: str | None = Field(default=None, alias="syncFrequency")
    status: str | None = None
    config: dict | None = None
    phi_capable: bool | None = Field(default=None, alias="phiCapable")

    model_config = {"populate_by_name": True}


class ConnectorDeleteRequest(BaseModel):
    confirm_name: str = Field(..., alias="confirmName")

    model_config = {"populate_by_name": True}


class ConnectorSyncRequest(BaseModel):
    full_sync: bool | None = Field(default=None, alias="fullSync")


def _docs_url(vendor: str) -> str | None:
    mapping = {
        "salesforce": "https://developer.salesforce.com/docs",
        "hubspot": "https://developers.hubspot.com/docs",
        "pipedrive": "https://developers.pipedrive.com/docs/api/v1",
        "slack": "https://api.slack.com/docs",
        "postgresql": "https://www.postgresql.org/docs/",
        "stripe": "https://stripe.com/docs/api",
        "microsoft365": "https://docs.microsoft.com/en-us/graph/",
        "quickbooks": "https://developer.intuit.com/app/developer/qbo/docs",
        "jira": "https://developer.atlassian.com/cloud/jira/platform/rest/v3/intro/",
        "confluence": "https://developer.atlassian.com/cloud/confluence/rest/v2/intro/",
        "pagerduty": "https://developer.pagerduty.com/docs/",
        "notion": "https://developers.notion.com/docs",
        "google_analytics": "https://developers.google.com/analytics/devguides/config/admin/v1",
        "google_search_console": "https://developers.google.com/webmaster-tools/v1/api_reference_index",
        "google_ads": "https://developers.google.com/google-ads/api/docs/start",
        "google_calendar": "https://developers.google.com/calendar/api/guides/overview",
        "gmail": "https://developers.google.com/gmail/api",
        "google_drive": "https://developers.google.com/drive/api",
        "google_docs": "https://developers.google.com/docs/api",
        "google_sheets": "https://developers.google.com/sheets/api",
        "apollo": "https://docs.apollo.io/docs/use-oauth-20-authorization-flow-to-access-apollo-user-information-partners",
        "clay": "https://university.clay.com/docs/using-clay-as-an-api",
    }
    return mapping.get(vendor)


def _connector_response_item(
    row: dict,
    *,
    environment_name: str,
    settings: Settings,
    client,
    org_id: str,
    force_live: bool = False,
    preloaded_api_key_secrets: dict[str, str | None] | None = None,
) -> dict:
    from app.connectors.connector_availability_service import evaluate_connector_availability

    connector_id = str(row["id"])
    vendor = str(row.get("vendor") or row.get("type") or "").strip()
    raw_config = row.get("config")
    config = raw_config if isinstance(raw_config, dict) else {}
    try:
        availability = evaluate_connector_availability(
            client,
            org_id,
            row,
            settings,
            environment_name=str(row.get("environment") or environment_name),
            force_live=force_live,
        )
    except Exception:  # noqa: BLE001 — one bad availability check must not 500 the hub
        logger.exception(
            "connector availability evaluation failed id=%s vendor=%s",
            connector_id,
            vendor,
        )
        availability = {
            "health_status": row.get("status") or "error",
            "auth_status": "error",
            "display_status": "error",
            "configured": False,
            "authenticated": False,
            "token_valid": False,
            "scopes_valid": False,
            "execution_available": False,
            "blocking_reason": "availability_eval_failed",
            "recovery_action": "Retry loading connectors or reconnect this integration.",
            "last_checked_at": None,
            "source_of_truth": "connectors_list_fallback",
        }
    try:
        if preloaded_api_key_secrets is not None and connector_id in preloaded_api_key_secrets:
            api_key = masked_api_key_for_response(
                client,
                connector_id,
                row,
                settings,
                preloaded_secret=preloaded_api_key_secrets[connector_id],
                org_id=org_id,
            )
        else:
            api_key = masked_api_key_for_response(client, connector_id, row, settings, org_id=org_id)
    except Exception:  # noqa: BLE001
        logger.exception("connector api key mask failed id=%s", connector_id)
        api_key = None
    return {
        "id": connector_id,
        "name": row.get("name") or "",
        "vendor": vendor,
        "type": vendor,
        "description": row.get("description"),
        "status": availability.get("health_status") or row.get("status") or "healthy",
        "authStatus": availability.get("auth_status"),
        "displayStatus": availability.get("display_status"),
        "environment": row.get("environment") or environment_name,
        "lastSync": row.get("last_sync_at"),
        "createdAt": row.get("created_at"),
        "recordsSynced": row.get("records_synced") or 0,
        "syncFrequency": row.get("sync_frequency") or "1h",
        "availability": {
            "configured": availability.get("configured"),
            "authenticated": availability.get("authenticated"),
            "tokenValid": availability.get("token_valid"),
            "scopesValid": availability.get("scopes_valid"),
            "healthy": availability.get("display_status") in {"connected", "syncing"},
            "executable": availability.get("execution_available"),
            "blockingReason": availability.get("blocking_reason"),
            "recoveryAction": availability.get("recovery_action"),
            "lastCheckedAt": availability.get("last_checked_at"),
            "sourceOfTruth": availability.get("source_of_truth"),
        },
        "config": {
            "apiKey": api_key,
            "webhookUrl": row.get("webhook_url"),
            "authType": config.get("auth_type"),
            "authProvider": config.get("auth_provider"),
            # Which Freshservice workspace and client ticket changes are limited to. Identifiers, not secrets.
            "freshserviceWorkspaceId": config.get("freshservice_workspace_id"),
            "freshserviceClientId": config.get("freshservice_client_id"),
        },
        "docsUrl": row.get("docs_url"),
        "phiCapable": bool(row.get("phi_capable")),
    }


def _visible_on_connectors_hub(row: dict) -> bool:
    """Drop vendor-less template stubs from the Connectors hub list."""
    vendor = str(row.get("vendor") or row.get("type") or "").strip()
    if not vendor:
        return False
    status = str(row.get("status") or "").strip().lower()
    if status == "needs_connection":
        return False
    config = row.get("config") if isinstance(row.get("config"), dict) else {}
    if config.get("staged") or config.get("needs_connection"):
        return False
    return True


def _validate_webhook(url: str | None) -> None:
    if not url:
        return
    if not url.startswith("https://"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_detail("webhookUrl must be HTTPS", "INVALID_CONFIG"),
        )


def _shown_config(config: Any, emails: EmailFilter) -> dict[str, Any]:
    """Settings of a connection without its stored secrets, or any setting that names a teammate by email.

    Those are left out, not masked: a caller may save what it was shown, and a mask would replace the address.
    """
    stored = safe_normalize_stored_dict({"config": config}, key="config")
    return {
        key: value for key, value in stored.items()
        if not key.endswith("_encrypted")
        and (emails.manager or (key != "pagerduty_requester_email" and emails.clean(value) == value))
    }


@router.get("")
def list_integrations_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """List integrations. No secrets ever."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = shared_service_client(settings, create_client)
    items = list_connectors(client, org_id, environment_name=environment_name)
    emails = EmailFilter.for_viewer(client, org_id, _user)
    return {
        "integrations": [
            {
                "id": str(c["id"]),
                "type": c["type"],
                "status": c["status"],
                "config": _shown_config(c.get("config"), emails),
                "environment": c.get("environment", environment_name),
                "updated_at": c.get("updated_at"),
            }
            for c in items
        ]
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_integration_route(
    body: CreateIntegrationRequest,
    _admin: Annotated[tuple, Depends(require_capability("manage_connectors"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Create integration. Config only; add secrets via POST /:id/secrets."""
    _user, org_id = _admin
    service_client = shared_service_client(settings, create_client)
    entitlements = resolve_entitlements(settings, org_id)
    connector_limit = (entitlements.get("limits") or {}).get("connectors")
    if connector_limit is not None:
        connector_count_resp = (
            service_client.table("connectors")
            .select("id", count="exact")
            .eq("org_id", org_id)
            .is_("deleted_at", "null")
            .execute()
        )
        connector_count = (
            connector_count_resp.count
            if hasattr(connector_count_resp, "count") and connector_count_resp.count is not None
            else len(connector_count_resp.data or [])
        )
        if connector_count >= int(connector_limit):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Connector limit reached for {entitlements.get('tier', 'current')} tier",
            )
    plan = get_plan_for_org(service_client, org_id)
    normalized = (body.type or "").strip().lower()
    vendor_key = "microsoft365" if normalized == "microsoft_365" else normalized
    if vendor_key in ADVANCED_CONNECTORS:
        require_feature(plan, "advanced_connectors")
    client = service_client
    from app.connectors.nango_client import customer_connector_config
    config = customer_connector_config(body.config or {})
    conn = create_connector(client, org_id, body.type, config, _user["user_id"], environment_name=environment_name)
    return {
        "id": str(conn["id"]),
        "type": conn["type"],
        "status": conn["status"],
        "config": _shown_config(conn.get("config"), EmailFilter.for_viewer(client, org_id, _user)),
        "environment": conn.get("environment", environment_name),
        "updated_at": conn.get("updated_at"),
    }


@router.get("/{integration_id}")
def get_integration_route(
    integration_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Get integration. No secrets."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = shared_service_client(settings, create_client)
    conn = get_connector(client, org_id, str(integration_id), environment_name=environment_name)
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integration not found")
    return {
        "id": str(conn["id"]),
        "type": conn["type"],
        "status": conn["status"],
        "config": _shown_config(conn.get("config"), EmailFilter.for_viewer(client, org_id, _user)),
        "environment": conn.get("environment", environment_name),
        "updated_at": conn.get("updated_at"),
    }


@router.patch("/{integration_id}")
def update_integration_route(
    integration_id: UUID,
    body: UpdateIntegrationRequest,
    _admin: Annotated[tuple, Depends(require_capability("manage_connectors"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Update integration config/status."""
    _user, org_id = _admin
    client = shared_service_client(settings, create_client)
    from app.connectors.nango_client import customer_connector_config
    config = None
    if body.config is not None:
        # Same merge as PATCH /api/connectors: what a caller may not send, or was not shown, stays as stored.
        stored = get_connector(client, org_id, str(integration_id), environment_name=environment_name)
        if not stored:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integration not found")
        config = {**safe_normalize_stored_dict(stored, key="config"), **customer_connector_config(body.config)}
    conn = update_connector(client, org_id, str(integration_id), config, body.status, environment_name=environment_name)
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integration not found")
    return {
        "id": str(conn["id"]),
        "type": conn["type"],
        "status": conn["status"],
        "config": _shown_config(conn.get("config"), EmailFilter.for_viewer(client, org_id, _user)),
        "environment": conn.get("environment", environment_name),
        "updated_at": conn.get("updated_at"),
    }


@router.post("/{integration_id}/secrets")
async def set_connector_secret(
    integration_id: UUID,
    body: SetSecretRequest,
    _admin: Annotated[tuple, Depends(require_capability("manage_connectors"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Set a secret. Never returned. Requires CONNECTOR_SECRETS_ENCRYPTION_KEY."""
    _user, org_id = _admin
    if not settings.connector_secrets_encryption_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Secrets encryption not configured",
        )
    client = shared_service_client(settings, create_client)
    conn = get_connector(client, org_id, str(integration_id), environment_name=environment_name)
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integration not found")
    set_secret(client, org_id, str(integration_id), body.key_name, body.value, settings)
    return {"key_name": body.key_name, "message": "Secret stored"}


@router.post("/{integration_id}/sync", status_code=status.HTTP_202_ACCEPTED)
def sync_integration_route(
    integration_id: UUID,
    _admin: Annotated[tuple, Depends(require_capability("manage_connectors"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Request a manual sync for an integration."""
    _user, org_id = _admin
    client = shared_service_client(settings, create_client)
    conn = get_connector(client, org_id, str(integration_id), environment_name=environment_name)
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integration not found")
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="integration.sync.requested",
        resource_type="integration",
        resource_id=str(integration_id),
        metadata={"environment": environment_name},
    )
    return {"id": str(conn["id"]), "status": conn.get("status") or "active", "message": "Sync requested"}


@connectors_router.get("")
def list_connectors_route_alias(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    live: bool = Query(default=False, description="Refresh OAuth token validity before responding"),
) -> dict:
    """List connectors (spec shape)."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    try:
        q = (
            client.table("connectors")
            .select(
                "id, org_id, name, vendor, type, description, status, environment, config, sync_frequency, "
                "last_sync_at, records_synced, docs_url, api_key_encrypted, webhook_url, created_at"
            )
            .eq("org_id", org_id)
            .eq("environment", environment_name)
            .is_("deleted_at", "null")
            .order("updated_at", desc=True)
            .execute()
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("connectors list query failed org_id=%s env=%s", org_id, environment_name)
        if is_connector_type_schema_error(exc):
            raise_connector_type_schema_error(exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=error_detail(
                "Failed to load connectors from the database.",
                "CONNECTORS_LIST_QUERY_FAILED",
            ),
        ) from exc
    q_error = response_error(q)
    if q_error:
        logger.error("connectors list query error org_id=%s error=%s", org_id, q_error)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=error_detail(
                "Failed to load connectors from the database.",
                "CONNECTORS_LIST_QUERY_FAILED",
            ),
        )

    visible_rows = [row for row in list(q.data or []) if _visible_on_connectors_hub(row)]
    # One batched connector_secrets read for every visible connector instead of
    # one read per connector. On failure fall back to per-connector reads.
    api_key_secrets: dict[str, str | None] | None
    try:
        api_key_secrets = get_decrypted_secrets_bulk(
            client,
            [str(row["id"]) for row in visible_rows if row.get("id") is not None],
            "api_key",
            settings,
            org_id=org_id,
        )
    except Exception:  # noqa: BLE001
        logger.exception("connector api key bulk read failed org_id=%s", org_id)
        api_key_secrets = None

    items: list[dict] = []
    for row in visible_rows:
        try:
            items.append(
                _connector_response_item(
                    row,
                    environment_name=environment_name,
                    settings=settings,
                    client=client,
                    org_id=org_id,
                    force_live=live,
                    preloaded_api_key_secrets=api_key_secrets,
                )
            )
        except Exception:  # noqa: BLE001 — isolate poison rows
            logger.exception(
                "Skipping connector that failed to serialize id=%s vendor=%s",
                row.get("id"),
                row.get("vendor") or row.get("type"),
            )
    return {"connectors": items}


@connectors_router.get("/catalog/simulation-coverage")
def list_connector_simulation_coverage(
    _user: Annotated[dict, Depends(get_current_user)],
) -> dict:
    """Per-vendor demo-safe simulation coverage (STA-285). Zero coverage = demo-blocked."""
    from app.connectors.simulation_coverage import build_simulation_coverage_report

    return build_simulation_coverage_report()


@connectors_router.get("/catalog/actions")
def list_connector_action_catalog(
    _user: Annotated[dict, Depends(get_current_user)],
) -> dict:
    """Full v1/v2/v3 action catalog and demo workflows for all connectors."""
    from app.connectors.action_catalog import list_full_catalog

    return list_full_catalog()


@connectors_router.get("/catalog/source-action-destination")
def list_connector_source_action_destination_coverage(
    _user: Annotated[dict, Depends(get_current_user)],
) -> dict:
    """Connector SOURCE/ACTION/DESTINATION coverage (complements integrationClass)."""
    from app.connectors.action_catalog import source_action_destination_coverage_report

    return source_action_destination_coverage_report()


@connectors_router.get("/catalog/capability-recipes")
def list_capability_department_recipes(
    _user: Annotated[dict, Depends(get_current_user)],
    department: str | None = None,
) -> dict:
    """Phase 3 — department recipes in capability terms (vendor resolution at runtime)."""
    from app.capability_ontology.recipes import list_recipes

    recipes = list_recipes(department=department)
    return {
        "recipeCount": len(recipes),
        "recipes": [recipe.to_dict() for recipe in recipes],
    }


class ResolveCapabilityRecipeBody(BaseModel):
    query: str = ""
    preferred_vendor: str | None = None


@connectors_router.post("/catalog/capability-recipes/{recipe_id}/resolve")
def resolve_capability_department_recipe(
    recipe_id: str,
    body: ResolveCapabilityRecipeBody | None = None,
    _user: Annotated[dict, Depends(get_current_user)] = None,
    org_id: Annotated[str | None, Depends(get_org_context)] = None,
    environment_name: Annotated[str, Depends(get_environment_context)] = "production",
    settings: Annotated[Settings, Depends(get_settings)] = None,
) -> dict:
    """Resolve a capability recipe to concrete catalog actions for this org's connected stack."""
    from app.capability_ontology.recipe_resolver import resolve_recipe
    from app.capability_ontology.recipes import get_recipe
    from app.services.tool_registry import get_tool_registry
    from app.workflows.repository import get_supabase_client

    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    recipe = get_recipe(recipe_id)
    if not recipe:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown recipe")

    req = body or ResolveCapabilityRecipeBody()
    client = get_supabase_client(settings)
    reg = get_tool_registry()
    connected = reg.list_connected_integrations(client, org_id, environment_name=environment_name)
    resolved = resolve_recipe(
        recipe_id,
        connected_integrations=connected,
        query=req.query,
        preferred_vendor=req.preferred_vendor,
    )
    assert resolved is not None
    return {
        "recipe": recipe.to_dict(),
        "connectedIntegrations": connected,
        "resolution": resolved.to_dict(),
    }


@connectors_router.get("/catalog/execution-matrix")
def list_connector_execution_matrix(
    _user: Annotated[dict, Depends(get_current_user)],
    vendor: str | None = None,
) -> dict:
    """Inspectable connector action execution matrix for chat and invoke_tool coverage."""
    from app.services.connector_execution_matrix import (
        get_execution_matrix,
        matrix_summary,
    )

    entries = get_execution_matrix()
    if vendor:
        entries = [row for row in entries if row.get("connectorId") == vendor.lower().strip()]
    return {"summary": matrix_summary(), "entries": entries}


@connectors_router.get("/catalog/actions/{vendor}")
def get_connector_action_catalog_vendor(
    vendor: str,
    _user: Annotated[dict, Depends(get_current_user)],
) -> dict:
    """Per-vendor v1 read, v2 write, v3 advanced tools and demo workflows."""
    from app.connectors.action_catalog import get_vendor_catalog_dict

    payload = get_vendor_catalog_dict(vendor)
    if not payload:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown vendor")
    return payload


_FIELDS_NOT_READ = {
    "connector_not_connected": "not_connected", "auth_expired": "sign_in_again",
    "permission_denied": "not_allowed", "missing_scope": "not_allowed", "rate_limited": "busy",
}


@connectors_router.get("/catalog/fields/{action}")
def get_connector_action_fields(
    action: str,
    _editor: Annotated[tuple, Depends(require_capability("create_agents_workflows"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    connector_id: UUID | None = None,
) -> dict:
    """What an action takes, and the record fields it can set in the connected app, custom ones included.

    Reads the app the step is connected to; changes nothing."""
    from app.connectors.action_catalog.registry import get_action_spec
    from app.services.record_fields import fields_for_action
    from app.services.tool_types import ToolContext, ToolError

    user, org_id = _editor
    spec = get_action_spec(action)
    described = {"action": action, "inputs": spec.to_dict(vendor=action.split(".", 1)[0], implemented=False)["inputSchema"] if spec else None}
    ctx = ToolContext(settings=settings, client=shared_service_client(settings, create_client), org_id=org_id,
                      actor_id=str(user["user_id"]), environment_name=environment_name)
    try:
        found = fields_for_action(ctx, action, str(connector_id) if connector_id else None)
    except ToolError as exc:
        logger.info("record_fields_not_read action=%s code=%s", action, exc.code)
        return {**described, "state": _FIELDS_NOT_READ.get(exc.code, "unavailable"), "fields": []}
    return {**described, **(found or {"fields": []}), "state": "ready"}


@connectors_router.get("/data-removal")
def connector_data_removal_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """What a disconnect removes under the current switches, and recent removal receipts."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    from app.services.data_removal_status import list_removals, removal_policy

    policy = removal_policy(settings)
    client = shared_service_client(settings, create_client)
    return {"policy": policy, "removals": list_removals(client, org_id, policy["dataRemoval"])}


@connectors_router.get("/{connector_id}")
async def get_connector_route_alias(
    connector_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Get connector (spec shape)."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    row = (
        client.table("connectors")
        .select(
                "id, org_id, name, vendor, type, description, status, environment, config, sync_frequency, "
            "last_sync_at, records_synced, docs_url, api_key_encrypted, webhook_url, created_at"
        )
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .eq("id", str(connector_id))
        .is_("deleted_at", "null")
        .limit(1)
        .execute()
    )
    if not row.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found")
    data = row.data[0]
    item = _connector_response_item(
        data,
        environment_name=environment_name,
        settings=settings,
        client=client,
        org_id=org_id,
    )
    item["credentials"] = _oauth_credentials_summary(client, str(connector_id), settings, org_id=org_id)
    return {"connector": item}


def _oauth_credentials_summary(client, connector_id: str, settings: Settings, *, org_id: str) -> dict:
    """What the stored OAuth grant allows, without the secret itself.

    Providers store scopes either as a list (``scopes``) or as the space
    separated ``scope`` string from the token response. Only names and the
    expiry leave the server; tokens never do.
    """
    summary: dict[str, Any] = {"hasOAuthTokens": False, "grantedScopes": [], "tokenExpiresAt": None}
    try:
        raw = get_decrypted_secret(client, connector_id, "oauth_tokens", settings, org_id=org_id)
    except Exception:  # noqa: BLE001 — an unreadable secret must not 500 the detail page
        logger.exception("connector oauth token read failed id=%s", connector_id)
        return summary
    if not raw:
        return summary
    try:
        import json

        tokens = json.loads(raw)
    except (TypeError, ValueError):
        return summary
    if not isinstance(tokens, dict):
        return summary
    summary["hasOAuthTokens"] = True
    scopes = tokens.get("scopes")
    if isinstance(scopes, str):
        scopes = scopes.split()
    if not isinstance(scopes, list):
        scope = tokens.get("scope")
        scopes = scope.replace(",", " ").split() if isinstance(scope, str) else []
    summary["grantedScopes"] = sorted({str(s).strip() for s in scopes if str(s).strip()})
    expires_at = tokens.get("expires_at")
    if isinstance(expires_at, (int, float)) and expires_at > 0:
        summary["tokenExpiresAt"] = datetime.fromtimestamp(float(expires_at), tz=timezone.utc).isoformat()
    elif isinstance(expires_at, str) and expires_at.strip():
        summary["tokenExpiresAt"] = expires_at.strip()
    return summary


@connectors_router.get("/{connector_id}/activity")
def connector_activity_route(
    connector_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: int = Query(default=50, ge=1, le=200),
) -> dict:
    """Audit trail for one connector: every audit event written against it, newest first."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    exists = (
        client.table("connectors")
        .select("id")
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .eq("id", str(connector_id))
        .is_("deleted_at", "null")
        .limit(1)
        .execute()
    )
    if not exists.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found")
    try:
        result = (
            client.table("audit_events")
            .select("id, action, actor_id, metadata, created_at", count="exact")
            .eq("org_id", org_id)
            .eq("resource_type", "connector")
            .eq("resource_id", str(connector_id))
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("connector activity query failed id=%s", connector_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=error_detail("Failed to load connector activity.", "CONNECTOR_ACTIVITY_QUERY_FAILED"),
        ) from exc
    rows = list(result.data or [])
    emails = EmailFilter.for_viewer(client, org_id, _user)
    events = [
        {
            "id": str(r.get("id") or ""),
            "action": str(r.get("action") or ""),
            "actorId": r.get("actor_id"),
            "metadata": emails.clean(r["metadata"]) if isinstance(r.get("metadata"), dict) else {},
            "createdAt": r.get("created_at"),
        }
        for r in rows
    ]
    total = getattr(result, "count", None)
    return {"events": events, "total": total if isinstance(total, int) else len(events)}


@connectors_router.post("/{connector_id}/test")
def test_connector_route(
    connector_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Test connector connectivity (OAuth token validity for HubSpot)."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    row = (
        client.table("connectors")
        .select("id, vendor, name, environment, config")
        .eq("org_id", org_id)
        .eq("id", str(connector_id))
        .is_("deleted_at", "null")
        .limit(1)
        .execute()
    )
    if not row.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found")
    data = row.data[0]
    vendor = normalize_vendor(data.get("vendor") or "")
    connector_env = data.get("environment") or environment_name
    from app.connectors.nango_registry import get_nango_connector_spec
    managed_spec = get_nango_connector_spec(vendor)
    managed_config = safe_normalize_stored_dict(data, key="config")
    if managed_spec and (not managed_spec.native_fallback or managed_config.get("auth_provider") == "managed"):
        from app.connectors.managed_health import UNREACHABLE, managed_auth_status
        auth = managed_auth_status(client, org_id, str(connector_id), settings,
                                   environment_name=environment_name, validate_remote=True)
        return {"success": auth == "connected", "message": "Managed authorization verified" if auth == "connected"
                else "The connection couldn't be checked just now. Try again in a minute." if auth == UNREACHABLE
                else "Reconnect or complete managed connector setup"}
    if vendor == "hubspot":
        token, err = ensure_hubspot_access_token(
            client,
            org_id,
            str(connector_id),
            settings,
            environment_name=connector_env,
        )
        if token:
            return {"success": True, "message": "HubSpot connection is valid"}
        return {"success": False, "message": err or "HubSpot connection failed"}
    if normalize_salesforce_vendor(vendor) == "salesforce":
        token, err = ensure_salesforce_access_token(
            client,
            org_id,
            str(connector_id),
            settings,
            environment_name=connector_env,
        )
        if token:
            return {"success": True, "message": "Salesforce connection is valid"}
        return {"success": False, "message": err or "Salesforce connection failed"}
    if vendor == "pipedrive":
        from app.services.pipedrive_tools import verify_pipedrive_connection

        ok, msg = verify_pipedrive_connection(
            client,
            org_id,
            str(connector_id),
            settings,
            environment_name=connector_env,
        )
        return {"success": ok, "message": msg}
    if vendor in TOOL_CONNECTOR_VENDORS:
        conn = get_connector(client, org_id, str(connector_id), environment_name=environment_name)
        if not conn:
            return {"success": False, "message": "Connector not found"}
        if vendor == "zendesk":
            from app.connectors.connector_tool_auth import resolve_zendesk_auth

            cfg = conn.get("config") or {}
            if not cfg.get("subdomain") and not cfg.get("zendesk_subdomain"):
                return {"success": False, "message": "Missing subdomain in config"}
            try:
                _sub, _email, api_tok, oauth_tok = resolve_zendesk_auth(
                    client, org_id, conn, settings, environment_name=environment_name
                )
            except ValueError as exc:
                return {"success": False, "message": str(exc)}
            if not oauth_tok and not (api_tok):
                return {"success": False, "message": "Missing Zendesk OAuth or api_token credentials"}
        if vendor == "github":
            from app.connectors.connector_tool_auth import resolve_github_access_token

            token = resolve_github_access_token(
                client, org_id, str(connector_id), settings, environment_name=environment_name
            )
            if not token:
                return {"success": False, "message": "Missing GitHub OAuth or PAT"}
        if vendor in {
            "google_calendar",
            "gmail",
            "google_drive",
            "google_docs",
            "google_sheets",
            "google_analytics",
            "google_search_console",
            "google_ads",
        }:
            from app.connectors.google_vendor_oauth import ensure_google_vendor_session

            token, err = ensure_google_vendor_session(
                client, org_id, str(connector_id), settings, environment_name=environment_name
            )
            if token:
                if vendor == "google_ads" and not (
                    getattr(settings, "google_ads_developer_token", None) or ""
                ).strip():
                    return {
                        "success": False,
                        "message": (
                            "Google Ads OAuth is connected, but GOOGLE_ADS_DEVELOPER_TOKEN "
                            "is not configured on the API (Manager account → Tools → API Center)."
                        ),
                    }
                return {"success": True, "message": f"{vendor} connection is valid"}
            if vendor == "google_calendar":
                legacy = get_decrypted_secret(client, str(connector_id), "access_token", settings, org_id=org_id)
                if legacy:
                    return {"success": True, "message": "Google Calendar access_token configured (legacy)"}
            return {"success": False, "message": err or f"{vendor} not connected"}
        return {"success": True, "message": f"{vendor} credentials configured"}
    return {"success": True, "message": "No automated test for this connector type"}


@connectors_router.post("/{connector_id}/secrets")
async def set_connector_secret_alias(
    connector_id: UUID,
    body: SetSecretRequest,
    _admin: Annotated[tuple, Depends(require_capability("manage_connectors"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Set encrypted connector secret (alias of integrations secrets route)."""
    return await set_connector_secret(connector_id, body, _admin, environment_name, settings)


@connectors_router.post("/{connector_id}/sync", status_code=status.HTTP_202_ACCEPTED)
async def sync_connector_route_alias(
    connector_id: UUID,
    _admin: Annotated[tuple, Depends(require_capability("manage_connectors"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    body: ConnectorSyncRequest | None = None,
) -> dict:
    """Manual sync — runs knowledge sync for Notion; legacy status for other connectors."""
    import asyncio

    from app.core.ingestion_kill_switch import INGESTION_DISABLED_DETAIL, IngestionDisabledError
    from app.services.ingestion_interlock import IngestionHeldError
    from app.services.knowledge_sync_service import SOURCE_REGISTRY, trigger_connector_knowledge_sync

    _user, org_id = _admin
    client = shared_service_client(settings, create_client)
    conn = (
        client.table("connectors")
        .select("id, status, name, vendor, type")
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .eq("id", str(connector_id))
        .is_("deleted_at", "null")
        .limit(1)
        .execute()
    )
    if not conn.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found")
    row = conn.data[0]
    vendor = str(row.get("type") or row.get("vendor") or "").lower()
    if vendor in SOURCE_REGISTRY:
        full_sync = bool((body or ConnectorSyncRequest()).full_sync)
        try:
            result = await asyncio.to_thread(
                trigger_connector_knowledge_sync,
                client,
                settings,
                org_id,
                str(connector_id),
                actor_id=str(_user["user_id"]),
                trigger_type="manual",
                full_sync=full_sync,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except IngestionDisabledError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=INGESTION_DISABLED_DETAIL
            ) from exc
        except IngestionHeldError:
            raise  # answered 503 INGESTION_HELD by the app-level handler
        except Exception as exc:  # noqa: BLE001
            # Surface PostgREST/schema errors (e.g. missing rag_sources.created_by) instead of opaque 500.
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=error_detail(str(exc)[:300] or "Knowledge sync failed", "KNOWLEDGE_SYNC_FAILED"),
            ) from exc
        return {
            "success": True,
            "status": "completed",
            "syncId": f"knowledge-{str(connector_id)[:8]}",
            **result,
        }

    status_value = row.get("status")
    if status_value == "syncing":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=error_detail("Sync already in progress", "SYNC_IN_PROGRESS"),
        )
    sync_id = f"sync-{str(connector_id)[:8]}-{_user['user_id'][:6]}"
    client.table("connectors").update(
        {"status": "syncing", "last_sync_id": sync_id, "last_sync_at": None}
    ).eq("id", str(connector_id)).eq("org_id", org_id).execute()
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="connector.sync.manual",
        resource_type="connector",
        resource_id=str(connector_id),
        metadata={"environment": environment_name},
    )
    return {"success": True, "syncId": sync_id, "status": "syncing"}


@connectors_router.post("", status_code=status.HTTP_201_CREATED)
def create_connector_route(
    body: ConnectorCreateRequest,
    _admin: Annotated[tuple, Depends(require_capability("manage_connectors"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    from app.connectors.nango_client import customer_connector_config
    body.config = customer_connector_config(body.config or {})
    _user, org_id = _admin
    entitlements = resolve_entitlements(settings, org_id)
    connector_limit = (entitlements.get("limits") or {}).get("connectors")
    vendor = (body.vendor or "").strip().lower().replace(" ", "")
    if vendor == "googlecalendar":
        vendor = "google_calendar"
    client = shared_service_client(settings, create_client)
    if vendor not in ALLOWED_CONNECTOR_VENDORS and not is_published_partner_vendor(client, vendor):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid vendor")
    if vendor == "snowflake":
        from app.connectors.snowflake_config import validate_snowflake_config

        sf_errors = validate_snowflake_config(body.config)
        if sf_errors:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=error_detail("; ".join(sf_errors), "SNOWFLAKE_CONFIG_INVALID"),
            )
    plan = get_plan_for_org(client, org_id)
    if vendor in ADVANCED_CONNECTORS:
        require_feature(plan, "advanced_connectors")
    _validate_webhook(body.webhook_url)
    docs_url = _docs_url(vendor)
    if connector_limit is not None:
        connector_count_resp = (
            client.table("connectors")
            .select("id", count="exact")
            .eq("org_id", org_id)
            .is_("deleted_at", "null")
            .execute()
        )
        connector_count = (
            connector_count_resp.count
            if hasattr(connector_count_resp, "count") and connector_count_resp.count is not None
            else len(connector_count_resp.data or [])
        )
        if connector_count >= int(connector_limit):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Connector limit reached for {entitlements.get('tier', 'current')} tier",
            )
    plan = get_plan_for_org(client, org_id)
    features = plan.get("features") or {}
    if vendor in ADVANCED_CONNECTORS and not features.get("advanced_connectors"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=error_detail("Upgrade required", "UNAUTHORIZED", {"feature": "advanced_connectors"}),
        )
    connector_status = "active" if vendor in TOOL_CONNECTOR_VENDORS else "healthy"
    row = {
        "org_id": org_id,
        "name": body.name.strip(),
        "vendor": vendor,
        "type": vendor,
        "description": body.description,
        "status": connector_status,
        "environment": environment_name,
        "sync_frequency": body.sync_frequency or "1h",
        "webhook_url": body.webhook_url,
        "docs_url": docs_url,
        "config": body.config or {},
    }
    if vendor == "fhir":
        row["phi_capable"] = True
        row["config"] = {
            **(row["config"] or {}),
            "sandbox": bool((row["config"] or {}).get("sandbox", True)),
            "base_url": (row["config"] or {}).get("base_url")
            or (row["config"] or {}).get("baseUrl")
            or "https://hapi.fhir.org/baseR4",
        }
    if vendor == "odoo":
        cfg = dict(body.config or {})
        odoo_url = (
            cfg.get("odoo_url")
            or cfg.get("odooUrl")
            or cfg.get("instance_url")
            or cfg.get("instanceUrl")
            or ""
        )
        row["description"] = body.description or "Odoo (API key)"
        row["config"] = {
            **cfg,
            "auth_type": "api_key",
            "odoo_url": str(odoo_url).strip().rstrip("/"),
            "database": str(cfg.get("database") or cfg.get("db") or "").strip(),
        }
        row["docs_url"] = "https://www.odoo.com/documentation/17.0/developer/reference/external_api.html"
    if vendor == "clay":
        cfg = dict(body.config or {})
        webhook = str(body.webhook_url or cfg.get("webhook_url") or cfg.get("webhookUrl") or "").strip()
        row["description"] = body.description or "Clay enrichment and data workflows"
        clay_config: dict[str, Any] = {
            **cfg,
            "auth_type": "api_key",
            "webhook_url": webhook,
            "table_name": str(cfg.get("table_name") or cfg.get("tableName") or "").strip(),
            "workspace_id": str(cfg.get("workspace_id") or cfg.get("workspaceId") or "").strip(),
        }
        if isinstance(cfg.get("tables"), list):
            clay_config["tables"] = cfg["tables"]
        crm_target = str(cfg.get("crm_sync_target") or cfg.get("crmSyncTarget") or "").strip()
        crm_connector_id = str(cfg.get("crm_connector_id") or cfg.get("crmConnectorId") or "").strip()
        if crm_target:
            clay_config["crm_sync_target"] = crm_target
        if crm_connector_id:
            clay_config["crm_connector_id"] = crm_connector_id
        row["config"] = clay_config
        if webhook:
            row["webhook_url"] = webhook
    connector_id: str
    try:
        r = client.table("connectors").insert(row).execute()
        if not r.data:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Connector create failed")
        connector_id = str(r.data[0]["id"])
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        if "23505" not in msg and "connectors_org_name_key" not in msg:
            if is_connector_type_schema_error(exc):
                raise_connector_type_schema_error(exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=error_detail(f"Connector create failed: {exc}", "CONNECTOR_CREATE_FAILED"),
            ) from exc
        existing = (
            client.table("connectors")
            .select("id, vendor")
            .eq("org_id", org_id)
            .eq("name", body.name.strip())
            .is_("deleted_at", "null")
            .limit(1)
            .execute()
        )
        if not existing.data:
            soft_deleted = (
                client.table("connectors")
                .select("id")
                .eq("org_id", org_id)
                .eq("name", body.name.strip())
                .not_.is_("deleted_at", "null")
                .limit(1)
                .execute()
            )
            if soft_deleted.data:
                connector_id = str(soft_deleted.data[0]["id"])
                update_payload = {k: v for k, v in row.items() if k not in {"org_id", "name"}}
                update_payload["deleted_at"] = None
                client.table("connectors").update(update_payload).eq("id", connector_id).eq(
                    "org_id", org_id
                ).execute()
            else:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=error_detail(
                        "Connector name already exists. Choose a different name.",
                        "CONNECTOR_NAME_CONFLICT",
                    ),
                ) from exc
        else:
            connector_id = str(existing.data[0]["id"])
            update_payload = {k: v for k, v in row.items() if k not in {"org_id", "name"}}
            client.table("connectors").update(update_payload).eq("id", connector_id).eq("org_id", org_id).execute()
    if body.api_key:
        api_key_plain = body.api_key.strip()
        encrypted = store_connector_api_key(client, org_id, connector_id, api_key_plain, settings)
        if encrypted:
            client.table("connectors").update({"api_key_encrypted": encrypted}).eq("id", connector_id).eq(
                "org_id", org_id
            ).execute()
        if vendor == "apollo" and settings.connector_secrets_encryption_key:
            set_secret(client, org_id, connector_id, "api_token", api_key_plain, settings)
    if body.secrets:
        if not settings.connector_secrets_encryption_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Secrets encryption not configured",
            )
        for key_name, value in body.secrets.items():
            if value:
                set_secret(client, org_id, connector_id, key_name, value, settings)
    if vendor == "twilio":
        cfg = dict(body.config or {})
        account_sid = str(cfg.get("account_sid") or "").strip()
        if not account_sid:
            api_key_sid = (body.secrets or {}).get("api_key_sid") or ""
            api_key_secret = (body.secrets or {}).get("api_key_secret") or ""
            if api_key_sid and api_key_secret:
                try:
                    account_sid = resolve_twilio_account_sid_from_api_key(
                        api_key_sid=str(api_key_sid).strip(),
                        api_key_secret=str(api_key_secret).strip(),
                    )
                    cfg["account_sid"] = account_sid
                    client.table("connectors").update({"config": cfg}).eq("id", connector_id).eq(
                        "org_id", org_id
                    ).execute()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("twilio_account_sid_auto_resolve_failed: %s", exc)
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="connector.created",
        resource_type="connector",
        resource_id=connector_id,
        metadata={"environment": environment_name},
    )
    if is_published_partner_vendor(client, vendor):
        try:
            from app.services.marketplace_billing_service import record_marketplace_install

            record_marketplace_install(
                client,
                customer_org_id=org_id,
                connector_id=connector_id,
                vendor=vendor,
            )
        except Exception:
            pass
    return {"id": connector_id}


@connectors_router.post("/{connector_id}/activate-gravitre")
async def activate_gravitre_connector_route(
    connector_id: UUID,
    _admin: Annotated[tuple, Depends(require_capability("manage_connectors"))],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Activate a gravitre_managed stub (needs_connection → active) using platform credentials."""
    from app.services.gravitre_connector_activation import activate_gravitre_connector

    _user, org_id = _admin
    client = shared_service_client(settings, create_client)
    try:
        result = activate_gravitre_connector(
            client,
            org_id=org_id,
            connector_id=str(connector_id),
            settings=settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return {"activated": True, **result}


@connectors_router.post(
    "/{connector_id}/activate-gravitree",
    deprecated=True,
    include_in_schema=True,
)
async def activate_gravitree_connector_route_alias(
    connector_id: UUID,
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Deprecated alias for POST /activate-gravitre (legacy spelling)."""
    return await activate_gravitre_connector_route(connector_id, _admin, settings)


@connectors_router.patch("/{connector_id}")
async def update_connector_route(
    connector_id: UUID,
    body: ConnectorUpdateRequest,
    _admin: Annotated[tuple, Depends(require_capability("manage_connectors"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    _validate_webhook(body.webhook_url)
    payload: dict = {}
    if body.name is not None:
        payload["name"] = body.name
    if body.description is not None:
        payload["description"] = body.description
    if body.sync_frequency is not None:
        payload["sync_frequency"] = body.sync_frequency
    if body.status is not None:
        payload["status"] = body.status
    if body.phi_capable is not None:
        # The PHI flag has one authority: the admin-only compliance route, which audits the change.
        # A general connector update never sets it (and nothing else in the request is applied).
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "phi_flag_not_set_here",
                "message": "The PHI flag is not changed by a connector update. "
                           "An administrator sets it in compliance settings.",
            },
        )
    if body.webhook_url is not None:
        payload["webhook_url"] = body.webhook_url
    client = shared_service_client(settings, create_client)
    if body.config is not None:
        existing_row = (
            client.table("connectors")
            .select("config")
            .eq("org_id", org_id)
            .eq("id", str(connector_id))
            .is_("deleted_at", "null")
            .limit(1)
            .execute()
        )
        current_config = {}
        if existing_row.data:
            current_config = safe_normalize_stored_dict(existing_row.data[0], key="config")
        from app.connectors.nango_client import customer_connector_config
        payload["config"] = {**current_config, **customer_connector_config(body.config)}
    api_key_plain = (body.api_key or "").strip() or None
    if api_key_plain:
        encrypted = store_connector_api_key(client, org_id, str(connector_id), api_key_plain, settings)
        if encrypted:
            payload["api_key_encrypted"] = encrypted
        # The key may be stored outside this row. Moving the revision here cancels approvals given for the old key.
        payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    if not payload:
        return await get_connector_route_alias(connector_id, _admin[0], org_id, environment_name, settings)
    updated = (
        client.table("connectors")
        .update(payload)
        .eq("org_id", org_id)
        .eq("id", str(connector_id))
        .is_("deleted_at", "null")
        .execute()
    )
    if not updated.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found")
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="connector.config.updated",
        resource_type="connector",
        resource_id=str(connector_id),
        metadata={"environment": environment_name, "fields": list(payload.keys())},
    )
    return await get_connector_route_alias(connector_id, _admin[0], org_id, environment_name, settings)


async def _delete_connector_impl(
    connector_id: UUID,
    body: ConnectorDeleteRequest,
    _admin: tuple,
    settings: Settings,
) -> dict:
    _user, org_id = _admin
    client = shared_service_client(settings, create_client)
    existing = (
        client.table("connectors")
        .select("id, name, environment, config, vendor, type")
        .eq("org_id", org_id)
        .eq("id", str(connector_id))
        .is_("deleted_at", "null")
        .limit(1)
        .execute()
    )
    if not existing.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found")
    row = existing.data[0]
    name = row.get("name") or ""
    if body.confirm_name.strip() != name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_detail("Name mismatch", "NAME_MISMATCH"),
        )
    try:
        deps = (
            client.table("workflow_nodes")
            .select("id, workflow_id")
            .eq("org_id", org_id)
            .eq("connector_id", str(connector_id))
            .execute()
        )
        if deps.data:
            workflows = list({str(d.get("workflow_id")) for d in deps.data if d.get("workflow_id")})
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=error_detail("Has dependencies", "HAS_DEPENDENCIES", {"workflows": workflows}),
            )
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        # workflow_nodes may be absent in some environments; do not block connector removal.
        pass

    config = row.get("config") if isinstance(row.get("config"), dict) else {}
    if config.get("auth_provider") == "managed" and config.get("managed_connection_id"):
        from app.connectors.nango_client import delete_managed_connection
        from app.connectors.nango_registry import get_nango_connector_spec
        spec = get_nango_connector_spec(str(row.get("vendor") or row.get("type") or ""))
        if spec is None or config.get("managed_integration_id") != spec.integration_id:
            raise HTTPException(status_code=400, detail="Managed integration mismatch")
        try:
            from app.connectors.nango_client import scoped_connection
            try:
                scoped_connection(settings, connection_id=str(config["managed_connection_id"]),
                                  integration_id=spec.integration_id, org_id=org_id, connector_id=str(connector_id))
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 404:
                    raise
            delete_managed_connection(settings, connection_id=str(config["managed_connection_id"]),
                                      integration_id=spec.integration_id)
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(status_code=502, detail="Managed account removal failed; connector was retained for retry") from exc

    deleted_at = datetime.now(timezone.utc).isoformat()
    updated = (
        client.table("connectors")
        .update({"deleted_at": deleted_at, "status": "disconnected"})
        .eq("id", str(connector_id))
        .eq("org_id", org_id)
        .is_("deleted_at", "null")
        .execute()
    )
    if not updated.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found")
    # Context built from this connector must stop being served now, not when the
    # disconnect purge runs (no-op unless MEMORY_SOURCE_LINEAGE_ENABLED).
    from app.services.memory_source_liveness import invalidate_org_derived_context

    invalidate_org_derived_context(org_id, settings=settings, reason="connector.deleted")
    # Always on: retrieval cached before the delete stops matching. The documents
    # were deactivated in the same transaction by a database trigger.
    from app.services.memory_source_liveness import invalidate_org_retrieval_cache

    invalidate_org_retrieval_cache(org_id, reason="connector.deleted")
    # Ask the provider to revoke the grant while we still hold the token (off by default).
    from app.services.source_lifecycle import revoke_on_disconnect

    revoke = revoke_on_disconnect(
        client,
        settings,
        org_id=org_id,
        connector_id=str(connector_id),
        vendor=str(row.get("vendor") or row.get("type") or ""),
        config=config,
    )
    # Soft-delete must drop OAuth tokens; otherwise "Add connector" resurrects the row
    # and auth health still reports connected even if HubSpot authorize fails.
    try:
        from app.connectors.platform import clear_connector_oauth_tokens

        clear_connector_oauth_tokens(client, str(connector_id), org_id=org_id)
    except Exception:  # noqa: BLE001
        pass
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="connector.deleted",
        resource_type="connector",
        resource_id=str(connector_id),
        metadata={"environment": row.get("environment"), "provider_revoke": revoke.as_dict()},
    )
    return {"success": True}


@connectors_router.delete("/{connector_id}")
async def delete_connector_route(
    connector_id: UUID,
    body: ConnectorDeleteRequest,
    _admin: Annotated[tuple, Depends(require_capability("manage_connectors"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    return await _delete_connector_impl(connector_id, body, _admin, settings)


@connectors_router.post("/{connector_id}/delete")
async def delete_connector_post_route(
    connector_id: UUID,
    body: ConnectorDeleteRequest,
    _admin: Annotated[tuple, Depends(require_capability("manage_connectors"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """POST alias for delete (avoids DELETE+body issues in some proxies)."""
    return await _delete_connector_impl(connector_id, body, _admin, settings)


@connectors_router.get("/{connector_id}/docs")
def get_connector_docs(
    connector_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    row = (
        client.table("connectors")
        .select("id, vendor, docs_url")
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .eq("id", str(connector_id))
        .is_("deleted_at", "null")
        .limit(1)
        .execute()
    )
    if not row.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found")
    vendor = row.data[0].get("vendor") or ""
    docs_url = row.data[0].get("docs_url") or _docs_url(vendor)
    return {"docsUrl": docs_url}


class PlaidLinkTokenRequest(BaseModel):
    name: str | None = None
    redirect_uri: str | None = Field(default=None, alias="redirectUri")
    connector_id: str | None = Field(default=None, alias="connectorId")

    model_config = {"populate_by_name": True}


class PlaidExchangeRequest(BaseModel):
    public_token: str = Field(..., alias="publicToken", min_length=1)
    name: str | None = None
    connector_id: str | None = Field(default=None, alias="connectorId")
    metadata: dict[str, Any] | None = None

    model_config = {"populate_by_name": True}


@connectors_router.get("/plaid/status")
def plaid_status(
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Public readiness check for platform Plaid Link keys (no secrets)."""
    from app.connectors.plaid_link import plaid_link_configured, plaid_platform_credentials
    from app.services.plaid_tools import resolve_plaid_api_base

    client_id, secret = plaid_platform_credentials(settings)
    api_base, plaid_env = resolve_plaid_api_base(settings=settings, params={"plaid_env": "sandbox"})
    return {
        "provider": "plaid",
        "configured": plaid_link_configured(settings),
        "clientIdPresent": bool(client_id),
        "clientSecretPresent": bool(secret),
        "plaidEnv": plaid_env,
        "apiBase": api_base,
        "redirectUri": "https://gravitre.app/connectors",
    }


@connectors_router.post("/plaid/link-token")
def plaid_create_link_token(
    body: PlaidLinkTokenRequest,
    _admin: Annotated[tuple, Depends(require_capability("manage_connectors"))],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Create a Plaid Link token (Sandbox). Uses Railway PLAID_CLIENT_ID / PLAID_SECRET."""
    from app.connectors.plaid_link import PlaidLinkError, create_link_token, plaid_link_configured

    user, org_id = _admin
    if not plaid_link_configured(settings):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=error_detail(
                "Plaid is not configured on this deployment (PLAID_CLIENT_ID / PLAID_SECRET)",
                "PLAID_NOT_CONFIGURED",
            ),
        )
    try:
        result = create_link_token(
            settings,
            client_user_id=f"{org_id}:{user['user_id']}",
            redirect_uri=body.redirect_uri,
        )
    except PlaidLinkError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY,
            detail=error_detail(str(exc), "PLAID_LINK_TOKEN_FAILED"),
        ) from exc
    return {
        "linkToken": result.get("link_token"),
        "expiration": result.get("expiration"),
        "plaidEnv": result.get("plaid_env"),
        "apiBase": result.get("api_base"),
        "redirectUri": result.get("redirect_uri"),
    }


@connectors_router.post("/plaid/exchange")
def plaid_exchange_public_token(
    body: PlaidExchangeRequest,
    _admin: Annotated[tuple, Depends(require_capability("manage_connectors"))],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Exchange Plaid Link public_token and persist access_token on the org connector."""
    from app.connectors.plaid_link import (
        PlaidLinkError,
        exchange_public_token,
        persist_plaid_connection,
        plaid_link_configured,
    )

    user, org_id = _admin
    if not plaid_link_configured(settings):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=error_detail(
                "Plaid is not configured on this deployment (PLAID_CLIENT_ID / PLAID_SECRET)",
                "PLAID_NOT_CONFIGURED",
            ),
        )
    try:
        exchanged = exchange_public_token(settings, public_token=body.public_token)
    except PlaidLinkError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY,
            detail=error_detail(str(exc), "PLAID_EXCHANGE_FAILED"),
        ) from exc
    access_token = exchanged.get("access_token")
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=error_detail("Plaid exchange returned no access_token", "PLAID_EXCHANGE_EMPTY"),
        )
    client = shared_service_client(settings, create_client)
    try:
        persisted = persist_plaid_connection(
            client,
            org_id=org_id,
            user_id=user["user_id"],
            settings=settings,
            access_token=str(access_token),
            item_id=exchanged.get("item_id"),
            plaid_env=str(exchanged.get("plaid_env") or "sandbox"),
            connector_id=body.connector_id,
            connector_name=body.name,
            environment_name=environment_name,
        )
    except PlaidLinkError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=error_detail(str(exc), "PLAID_PERSIST_FAILED"),
        ) from exc
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=user["user_id"],
        action="connector.plaid.link.completed",
        resource_type="connector",
        resource_id=persisted["connector_id"],
        metadata={
            "plaid_env": persisted.get("plaid_env"),
            "item_id": persisted.get("item_id"),
            "environment": environment_name,
        },
    )
    return {
        "success": True,
        "connectorId": persisted["connector_id"],
        "plaidEnv": persisted.get("plaid_env"),
        "itemId": persisted.get("item_id"),
    }
