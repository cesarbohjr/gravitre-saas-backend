"""Google Analytics (GA4) OAuth2 + property linking (STA-40)."""
from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlencode

import httpx

from app.config import Settings
from app.connectors.google_oauth_common import (
    GOOGLE_AUTHORIZE_URL,
    google_oauth_configured,
    google_oauth_credentials,
    google_oauth_redirect_uri,
)
from app.connectors.google_oauth_tokens import (
    format_google_refresh_failure,
    GoogleOAuthRefreshError,
    refresh_google_token,
)
from app.connectors.hubspot_oauth import (
    _connector_environment,
    load_oauth_tokens,
    mark_connector_oauth_failure,
    store_oauth_tokens,
    token_needs_refresh,
)
from app.core.safe_dict import safe_normalize_stored_dict

logger = logging.getLogger(__name__)

GA4_READONLY_SCOPE = "https://www.googleapis.com/auth/analytics.readonly"
TOKEN_REFRESH_BUFFER_SEC = 300


def normalize_vendor(vendor: str) -> str:
    key = vendor.strip().lower().replace(" ", "").replace("-", "").replace("_", "")
    if key in {"googleanalytics", "google_analytics", "ga4", "ga"}:
        return "google_analytics"
    return key


def google_analytics_credentials(settings: Settings, environment_name: str | None = None) -> tuple[str, str]:
    return google_oauth_credentials(settings, environment_name)


def google_analytics_oauth_configured(settings: Settings, environment_name: str | None = None) -> bool:
    return google_oauth_configured(settings, environment_name)


def google_analytics_redirect_uri(settings: Settings) -> str:
    return google_oauth_redirect_uri(settings, "google_analytics")


def google_analytics_authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    query = urlencode(
        {
            "client_id": client_id,
            "response_type": "code",
            "scope": GA4_READONLY_SCOPE,
            "redirect_uri": redirect_uri,
            "state": state,
            "access_type": "offline",
            "prompt": "select_account",
            "include_granted_scopes": "true",
        }
    )
    return f"{GOOGLE_AUTHORIZE_URL}?{query}"


def refresh_google_analytics_tokens_if_needed(
    client: Any,
    org_id: str,
    connector_id: str,
    settings: Settings,
    *,
    environment_name: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    from app.connectors.managed_oauth import managed_oauth_tokens
    try:
        managed = managed_oauth_tokens(client, org_id, connector_id, settings,
                                       environment_name=environment_name, expected_vendor="google_analytics")
    except ValueError:
        return None, "Managed authorization unavailable; reconnect this account"
    if managed is not None:
        return managed, None
    env = environment_name or _connector_environment(client, org_id, connector_id)
    client_id, client_secret = google_analytics_credentials(settings, env)
    if not client_id or not client_secret:
        return None, "Google Analytics OAuth is not configured on the server"
    if not settings.connector_secrets_encryption_key:
        return None, "Connector secrets encryption is not configured"

    tokens = load_oauth_tokens(client, connector_id, settings, org_id=org_id)
    if not tokens or not tokens.get("access_token"):
        return None, "OAuth not completed"

    refresh_token = tokens.get("refresh_token")
    if token_needs_refresh(tokens, TOKEN_REFRESH_BUFFER_SEC) and refresh_token:
        try:
            tokens = refresh_google_token(
                str(refresh_token),
                client_id=client_id,
                client_secret=client_secret,
            )
            store_oauth_tokens(client, org_id, connector_id, tokens, settings)
            logger.info(
                "google_analytics_token_refreshed org_id=%s connector_id=%s", org_id, connector_id
            )
        except (GoogleOAuthRefreshError, httpx.HTTPError) as exc:
            msg = format_google_refresh_failure(exc)
            mark_connector_oauth_failure(client, org_id, connector_id, msg)
            return None, msg

    return tokens, None


def ensure_google_analytics_session(
    client: Any,
    org_id: str,
    connector_id: str,
    settings: Settings,
    *,
    environment_name: str | None = None,
) -> tuple[str | None, str | None]:
    """Return (access_token, error_message)."""
    env = environment_name or _connector_environment(client, org_id, connector_id)
    tokens, err = refresh_google_analytics_tokens_if_needed(
        client, org_id, connector_id, settings, environment_name=env
    )
    if err or not tokens:
        return None, err or "OAuth not completed"
    token = str(tokens.get("access_token") or "")
    if not token:
        return None, "OAuth not completed"
    return token, None


def _connector_property_id(client: Any, org_id: str, connector_id: str) -> str | None:
    row = (
        client.table("connectors")
        .select("config")
        .eq("id", connector_id)
        .eq("org_id", org_id)
        .limit(1)
        .execute()
    )
    config = safe_normalize_stored_dict((row.data or [{}])[0], key="config")
    property_id = (config.get("property_id") or config.get("propertyId") or "").strip()
    return property_id or None


def _apply_property_link(
    client: Any,
    org_id: str,
    connector_id: str,
    *,
    property_id: str,
    property_name: str | None = None,
    property_resource: str | None = None,
) -> None:
    existing = (
        client.table("connectors")
        .select("config")
        .eq("id", connector_id)
        .eq("org_id", org_id)
        .limit(1)
        .execute()
    )
    config = safe_normalize_stored_dict((existing.data or [{}])[0], key="config")
    config["property_id"] = property_id
    if property_name:
        config["property_name"] = property_name
    if property_resource:
        config["property_resource"] = property_resource
    # Mirror GSC link_gsc_site: property link completes connect (not pending_property).
    health = safe_normalize_stored_dict(config, key="health") if isinstance(config.get("health"), dict) else {}
    health["authStatus"] = "connected"
    config["health"] = health
    client.table("connectors").update({"config": config, "status": "connected"}).eq(
        "id", connector_id
    ).eq("org_id", org_id).execute()


def link_ga4_property(
    client: Any,
    org_id: str,
    connector_id: str,
    *,
    property_id: str,
    property_name: str | None = None,
    property_resource: str | None = None,
) -> None:
    pid = property_id.strip()
    if not pid:
        raise ValueError("property_id is required")
    resource = property_resource or f"properties/{pid}"
    _apply_property_link(
        client,
        org_id,
        connector_id,
        property_id=pid,
        property_name=property_name,
        property_resource=resource,
    )


def google_analytics_connection_auth_status(
    client: Any,
    org_id: str,
    connector_id: str,
    settings: Settings,
    *,
    environment_name: str | None = None,
) -> str:
    env = environment_name or _connector_environment(client, org_id, connector_id)
    if not google_analytics_oauth_configured(settings, env):
        return "misconfigured"
    tokens = load_oauth_tokens(client, connector_id, settings, org_id=org_id)
    if not tokens:
        return "pending_auth"
    if token_needs_refresh(tokens, TOKEN_REFRESH_BUFFER_SEC) and not tokens.get("refresh_token"):
        return "auth_expired"
    token, err = ensure_google_analytics_session(
        client, org_id, connector_id, settings, environment_name=env
    )
    if err or not token:
        return "auth_expired"
    if not _connector_property_id(client, org_id, connector_id):
        return "pending_property"
    return "connected"
