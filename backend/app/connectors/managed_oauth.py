"""In-memory token adapter for explicitly reauthorized native OAuth accounts."""
from __future__ import annotations

from typing import Any

import httpx

from app.connectors.nango_client import scoped_connection
from app.connectors.nango_registry import get_nango_connector_spec
from app.core.safe_dict import safe_normalize_stored_dict
from app.intelligence_packs.shared.auth_mode import canonical_connector_vendor


class ManagedOAuthAccessToken(str):
    """Ephemeral managed Bearer credential, distinct from a native key or token.

    Adapters use the type only to choose the reviewed managed route (Bearer
    scheme, fixed vendor host); it is never stored, logged or returned.
    """

    __slots__ = ()

    def __repr__(self) -> str:  # never render the credential in a repr/traceback
        return "ManagedOAuthAccessToken(<redacted>)"


def _canonical_auth_vendor(value: str) -> str:
    # Retain legacy GA aliases also accepted by the native Google OAuth resolver.
    vendor = canonical_connector_vendor(value)
    return "google_analytics" if vendor in {"ga", "ga4"} else vendor


def managed_oauth_row(
    client: Any, org_id: str, connector_id: str, *, environment_name: str | None = None,
    expected_vendor: str | None = None, allowed_vendors: frozenset[str] | None = None,
) -> dict | None:
    query = (client.table("connectors").select("id,org_id,vendor,type,environment,status,config")
             .eq("org_id", org_id).eq("id", connector_id).is_("deleted_at", "null"))
    if environment_name:
        query = query.eq("environment", environment_name)
    rows = query.limit(1).execute().data
    if not rows or not isinstance(rows[0], dict):
        if expected_vendor is not None or allowed_vendors is not None:
            raise ValueError("Connector not found in requested authorization scope")
        return None
    row = rows[0]
    config = safe_normalize_stored_dict(row, key="config")
    is_managed = config.get("auth_provider") == "managed"
    vendor = _canonical_auth_vendor(str(row.get("vendor") or row.get("type") or ""))
    # Real rows select both identity and vendor. Never return another vendor's
    # managed token, including through a native resolver's fallback path.
    if expected_vendor is not None and vendor != _canonical_auth_vendor(expected_vendor):
        raise ValueError("Managed connector vendor mismatch")
    if allowed_vendors is not None and vendor not in allowed_vendors:
        raise ValueError("Managed connector vendor mismatch")
    if (is_managed or expected_vendor is not None or allowed_vendors is not None) and (
            str(row.get("id") or "") != str(connector_id) or str(row.get("org_id") or "") != str(org_id)
            or (environment_name is not None and row.get("environment") != environment_name)):
        raise ValueError("Managed connector identity mismatch")
    return row if is_managed else None


def managed_oauth_tokens(
    client: Any, org_id: str, connector_id: str, settings: Any, *, environment_name: str | None = None,
    expected_vendor: str | None = None, allowed_vendors: frozenset[str] | None = None,
) -> dict | None:
    row = managed_oauth_row(
        client, org_id, connector_id, environment_name=environment_name,
        expected_vendor=expected_vendor, allowed_vendors=allowed_vendors,
    )
    if row is None:
        return None
    config = safe_normalize_stored_dict(row, key="config")
    vendor = _canonical_auth_vendor(str(row.get("vendor") or row.get("type") or ""))
    spec = get_nango_connector_spec(vendor, integration_id=str(config.get("managed_integration_id") or ""))
    connection_id = str(config.get("managed_connection_id") or "").strip()
    # Only adapters explicitly supported by the native bridge may receive a
    # Bearer token. Hosted API-key/proxy providers remain on their current path.
    if (not spec or not spec.native_fallback or spec.auth_mode != "OAUTH2" or not connection_id
            or row.get("status") not in {"active", "healthy", "connected", "syncing"}):
        raise ValueError("Managed authorization is incomplete; reconnect this account")
    try:
        body = scoped_connection(settings, connection_id=connection_id, integration_id=spec.integration_id,
                                 org_id=org_id, connector_id=connector_id)
        if (not isinstance(body, dict) or body.get("connection_id") != connection_id
                or body.get("provider_config_key") != spec.integration_id or body.get("error") or body.get("errors")):
            raise ValueError("Invalid managed connection")
        credentials = body.get("credentials")
        token = credentials.get("access_token") if isinstance(credentials, dict) else None
        if not isinstance(token, str) or not token.strip():
            raise ValueError("No access token")
        # Nango refreshes the token. Never store it or pass its refresh token to
        # native OAuth refreshers; existing governed executors receive it in memory.
        return {"access_token": token}
    except (httpx.HTTPError, ValueError) as exc:
        raise ValueError("Managed authorization unavailable; reconnect this account") from exc
