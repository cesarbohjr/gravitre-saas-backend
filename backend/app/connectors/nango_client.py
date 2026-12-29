"""Minimal Nango backend client for Gravitre-managed long-tail auth and proxying."""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from app.config import Settings
from app.core.tls import trusted


DEFAULT_NANGO_API_BASE_URL = "https://api.nango.dev"


def customer_connector_config(config: dict[str, Any]) -> dict[str, Any]:
    """Managed routing is server-owned; customer settings cannot replace it.

    ``freshservice_subdomain`` too: the managed sign-in finds it out, and every connection to that account shares one
    request allowance, so a made-up one would spend somebody else's. Neither can they save ``*_triggers``, which start workflows from a vendor's events: only the admin trigger
    routes do that. Callers merge the result over the stored settings, so saved ones stay.
    """
    return {key: value for key, value in config.items()
            if key not in ("auth_provider", "freshservice_subdomain") and not key.startswith("managed_") and not key.endswith("_triggers")}


def scoped_connection(settings: Settings, *, connection_id: str, integration_id: str,
                      org_id: str, connector_id: str) -> dict[str, Any]:
    """Validate remote ownership before using a platform-wide Nango API key."""
    with httpx.Client(timeout=20, verify=trusted()) as client:
        response = client.get(f"{_base_url(settings)}/connections/{quote(connection_id, safe='')}",
                              headers=_auth_headers(settings), params={"provider_config_key": integration_id})
    response.raise_for_status()
    body = response.json()
    tags = body.get("tags") if isinstance(body, dict) else None
    if (not isinstance(body, dict) or body.get("connection_id") != connection_id
            or body.get("provider_config_key") != integration_id or not isinstance(tags, dict)
            or tags.get("organization_id") != org_id or tags.get("connector_id") != connector_id):
        raise ValueError("Managed connection ownership could not be verified")
    return body


def nango_configured(settings: Settings) -> bool:
    return bool((settings.nango_secret_key or "").strip())


def _base_url(settings: Settings) -> str:
    return (settings.nango_api_base_url or DEFAULT_NANGO_API_BASE_URL).strip().rstrip("/")


def _auth_headers(settings: Settings) -> dict[str, str]:
    secret = (settings.nango_secret_key or "").strip()
    if not secret:
        raise ValueError("Nango is not configured")
    return {"Authorization": f"Bearer {secret}"}


def create_connect_session(
    settings: Settings,
    *,
    end_user_id: str,
    end_user_email: str | None,
    organization_id: str,
    organization_name: str | None,
    integration_ids: list[str],
    connector_id: str | None = None,
    connection_id: str | None = None,
    attempt_id: str | None = None,
) -> dict[str, Any]:
    """Create a short-lived Connect UI session. Provider credentials never enter Gravitre."""
    tags: dict[str, str] = {
        "end_user_id": str(end_user_id),
        "organization_id": str(organization_id),
    }
    if end_user_email:
        tags["end_user_email"] = str(end_user_email)
    if connector_id:
        tags["connector_id"] = str(connector_id)

    if attempt_id:
        tags["auth_attempt_id"] = attempt_id

    payload: dict[str, Any] = {
        "tags": tags,
        "allowed_integrations": [str(value) for value in integration_ids if str(value).strip()],
    }
    if connection_id:
        payload.pop("allowed_integrations")
        payload["connection_id"] = connection_id
        payload["integration_id"] = integration_ids[0]
    if organization_name:
        payload["organization"] = {
            "id": str(organization_id),
            "display_name": str(organization_name),
        }

    with httpx.Client(timeout=30.0, verify=trusted()) as client:
        response = client.post(
            f"{_base_url(settings)}/connect/sessions" + ("/reconnect" if connection_id else ""),
            headers={**_auth_headers(settings), "Content-Type": "application/json"},
            json=payload,
        )
        response.raise_for_status()
        body = response.json()
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict) or not data.get("token"):
        raise ValueError("Nango connect session response did not include a token")
    return data


def proxy_request(
    settings: Settings,
    *,
    method: str,
    endpoint: str,
    connection_id: str,
    integration_id: str,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    extra_headers: dict[str, str] | None = None,
) -> httpx.Response:
    """Proxy a provider request through Nango while keeping execution inside Gravitre."""
    path = endpoint if endpoint.startswith("/") else f"/{endpoint}"
    headers = {
        **_auth_headers(settings),
        "Connection-Id": connection_id,
        "Provider-Config-Key": integration_id,
        **(extra_headers or {}),
    }
    with httpx.Client(timeout=60.0, verify=trusted()) as client:
        return client.request(
            method.upper(),
            f"{_base_url(settings)}/proxy{path}",
            headers=headers,
            params=params,
            json=json_body,
        )


def delete_managed_connection(settings: Settings, *, connection_id: str, integration_id: str) -> None:
    """Remove Nango credentials on confirmed connector removal. Missing is idempotent."""
    with httpx.Client(timeout=30.0, verify=trusted()) as client:
        response = client.delete(
            f"{_base_url(settings)}/connections/{quote(connection_id, safe='')}",
            headers=_auth_headers(settings), params={"provider_config_key": integration_id},
        )
    if response.status_code == 404:
        return
    response.raise_for_status()
    body = response.json()
    if not isinstance(body, dict) or body.get("success") is not True:
        raise ValueError("Managed connection removal was not confirmed")
