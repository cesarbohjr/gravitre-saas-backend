"""Canonical connector availability, health, and execution readiness."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.config import Settings, get_settings
from app.connectors.connection_health import (
    map_auth_status_to_connector_status,
    resolve_connector_auth_status,
    resolve_display_connector_status,
)
from app.connectors.hubspot_oauth import (
    load_oauth_tokens,
    normalize_vendor as normalize_hubspot_vendor,
)
from app.connectors.repository import list_connectors
from app.services.tool_service import list_registered_actions

SOURCE_OF_TRUTH = "connector_availability_service"

HUBSPOT_ACTION_REQUIRED_SCOPES: dict[str, tuple[str, ...]] = {
    "hubspot.contacts.search": ("crm.objects.contacts.read",),
    "hubspot.contacts.get": ("crm.objects.contacts.read",),
    "hubspot.contacts.create": ("crm.objects.contacts.write",),
    "hubspot.contacts.update": ("crm.objects.contacts.write",),
    "hubspot.deals.get": ("crm.objects.deals.read",),
    "hubspot.deals.create": ("crm.objects.deals.write",),
    "hubspot.deals.update": ("crm.objects.deals.write",),
}

WRITE_ACTION_HINTS = (".create", ".update", ".delete", ".write", ".post", ".send", ".enroll")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_vendor(vendor: str) -> str:
    return str(vendor or "").strip().lower().replace(" ", "").replace("-", "")


def _hubspot_oauth_configured(settings: Settings, environment_name: str | None) -> bool:
    from app.connectors.hubspot_oauth import hubspot_oauth_configured

    return hubspot_oauth_configured(settings, environment_name)


def _hubspot_scopes_valid(tokens: dict[str, Any] | None, action_key: str | None) -> tuple[bool, str | None]:
    if not tokens:
        return False, "missing_scope"
    # Connected-integration listing (no action_key) must not require the full
    # authorize-time scope set. Smoke / partial grants (contacts+deals+lists
    # without companies/tickets/notes) are still a connected HubSpot connector;
    # per-action gates apply when action_key is set.
    if not action_key:
        return True, None
    required = HUBSPOT_ACTION_REQUIRED_SCOPES.get(action_key, ())
    if not required:
        return True, None
    # Account connection is separate from authorization for a specific action.
    # Missing or malformed grant metadata cannot establish required scopes.
    granted = tokens.get("scopes")
    if not isinstance(granted, (list, tuple, set, frozenset)) or not all(
        isinstance(scope, str) for scope in granted
    ):
        return False, "missing_scope"
    scopes = {scope.strip() for scope in granted if scope.strip()}
    missing = [scope for scope in required if scope not in scopes]
    if missing:
        return False, "missing_scope"
    return True, None


def _registered_action_matches_vendor(vendor: str, action_key: str) -> bool:
    """Registration establishes an executor, not ownership by every connector.

    Retain the canonical catalog's explicit aliases; do not infer ownership
    from a connected account or a substring in the action name.
    """
    if action_key not in set(list_registered_actions()):
        return False
    owner = _canonical_executable_vendor(normalize_hubspot_vendor(vendor))
    namespace, separator, _ = action_key.partition(".")
    if separator and _canonical_executable_vendor(namespace) == owner:
        return True
    from app.connectors.action_catalog.tool_aliases import REGISTRY_VENDOR_PREFIX_ALIASES

    if any(
        _canonical_executable_vendor(catalog_vendor) == owner
        and _canonical_executable_vendor(registry_vendor) == _canonical_executable_vendor(namespace)
        for catalog_vendor, registry_vendor in REGISTRY_VENDOR_PREFIX_ALIASES.items()
    ):
        return True
    # Exact aliases (Outlook -> Microsoft365) and native catalog ownership
    # cannot be generalized into permission for the entire other namespace.
    from app.services.connector_execution_matrix import build_connector_execution_matrix

    return any(
        _canonical_executable_vendor(entry.connector_id) == owner
        and action_key in {entry.action_key, entry.registry_key}
        for entry in build_connector_execution_matrix()
    )


def _blocking_details(
    *,
    vendor: str,
    configured: bool,
    authenticated: bool,
    token_valid: bool,
    scopes_valid: bool,
    auth_status: str | None,
    action_key: str | None,
    action_registered: bool,
) -> tuple[str | None, str | None]:
    if not configured:
        return "misconfigured", f"Configure {vendor} OAuth in server settings or complete connector setup."
    if auth_status == "misconfigured":
        if _normalize_vendor(vendor) in {"googleads", "google_ads"}:
            return "misconfigured", (
                "Google Ads needs a developer token on the API "
                "(GOOGLE_ADS_DEVELOPER_TOKEN from Ads Manager → Tools → API Center), "
                "plus Google OAuth with the Ads API scope. This is not the same as "
                "connecting Gmail or Analytics alone."
            )
        return "misconfigured", f"Configure {vendor} OAuth in server settings or complete connector setup."
    if auth_status == "unreachable":  # Neither connected nor lost, as far as anyone knows.
        return "unreachable", f"The {vendor} connection couldn't be checked just now. Try again in a minute."
    if auth_status == "pending_auth":
        return "pending_auth", f"Finish signing in to {vendor} on the Connectors page."
    if auth_status == "pending_property":
        return "pending_auth", "Link a GA4 property for this Google Analytics connector."
    if auth_status == "pending_site":
        return "pending_auth", "Link a Search Console site for this Google Search Console connector."
    if auth_status == "pending_customer":
        return "pending_auth", "Link a Google Ads customer account for this connector."
    if auth_status == "auth_expired" or not token_valid:
        return "token_expired", f"{vendor.title()} is configured, but authentication has expired. Reconnect {vendor.title()}."
    if not authenticated:
        return "pending_auth", f"Finish signing in to {vendor} on the Connectors page."
    if not scopes_valid:
        return "missing_scope", (
            f"{vendor.title()} is connected, but required OAuth scopes are missing. "
            f"Reconnect {vendor.title()} and approve contact access."
        )
    if action_key and not action_registered:
        return "unsupported_action", (
            f"{vendor.title()} is connected, but {action_key} is not executable because the action is not registered for this connector."
        )
    return None, None


def evaluate_connector_availability(
    client: Any,
    org_id: str,
    row: dict[str, Any],
    settings: Settings,
    *,
    environment_name: str = "production",
    force_live: bool = False,
    action_key: str | None = None,
) -> dict[str, Any]:
    connector_id = str(row.get("id") or "")
    vendor = str(row.get("vendor") or row.get("type") or "")
    normalized_vendor = _normalize_vendor(vendor)
    env = str(row.get("environment") or environment_name)
    raw_status = str(row.get("status") or "disconnected")

    # An SDK registration is code availability, never account authorization.
    # The package's trusted readiness evaluator owns this vendor's actual
    # grant/tenant check; unknown/missing readiness must not hit the generic
    # health path that may treat an active database row as connected.
    from app.connectors.sdk.registry import public_partner_readiness

    partner = public_partner_readiness(
        client, org_id, row, settings, environment_name=environment_name,
        force_live=force_live, action_key=action_key,
    )
    if partner is not None:
        available = partner["available"]
        from app.services.connector_certification_scorecard import attach_internal_readiness
        status = "connected" if available else "disconnected"
        return attach_internal_readiness({
            "connector_id": connector_id, "vendor": vendor,
            "configured": partner["configured"], "authenticated": available,
            "token_valid": available, "scopes_valid": available,
            "health_status": status, "execution_available": available,
            "read_available": partner["read_available"], "write_available": partner["write_available"],
            "last_checked_at": _utc_now(), "source_of_truth": SOURCE_OF_TRUTH,
            "blocking_reason": partner["reason"],
            "recovery_action": None if available else "Verify the partner connector account and requested action grant.",
            "auth_status": "connected" if available else "pending_auth",
            "display_status": status, "status": status, "connected": available,
            "raw_status": raw_status, "environment": env, "name": str(row.get("name") or vendor),
        }, action_key=action_key)

    auth_status = resolve_connector_auth_status(
        client,
        org_id,
        connector_id,
        vendor,
        settings,
        environment_name=env,
        validate_remote=force_live,
    )
    mapped_status = map_auth_status_to_connector_status(auth_status, raw_status)
    display_status = resolve_display_connector_status(mapped_status, auth_status)

    configured = True
    authenticated = auth_status == "connected"
    token_valid = auth_status == "connected"
    scopes_valid = True

    from app.connectors.nango_registry import get_nango_connector_spec
    from app.connectors.nango_client import nango_configured
    managed_spec = get_nango_connector_spec(vendor)
    if managed_spec and managed_spec.native_fallback:
        from app.core.safe_dict import safe_normalize_stored_dict
        if safe_normalize_stored_dict(row, key="config").get("auth_provider") != "managed":
            managed_spec = None
    if managed_spec:
        configured = nango_configured(settings) and bool(settings.nango_webhook_signing_key.strip())

    # Phase 3: gravitre_managed uses platform credentials (no tenant OAuth)
    from app.intelligence_packs.shared.auth_mode import AuthMode, get_auth_mode, resolve_credential_source
    from app.services.gravitre_connector_activation import _platform_env_present

    if get_auth_mode(vendor) == AuthMode.GRAVITRE_MANAGED:
        present = _platform_env_present(vendor, settings)
        resolved = resolve_credential_source(
            vendor,
            org_has_secret=False,
            platform_env_present=present,
            settings=settings,
        )
        configured = True
        if resolved.get("ok") and raw_status in {"active", "connected", "healthy", "syncing"}:
            authenticated = True
            token_valid = True
            auth_status = "connected"
            mapped_status = map_auth_status_to_connector_status(auth_status, raw_status)
            display_status = resolve_display_connector_status(mapped_status, auth_status)
        elif resolved.get("ok") and raw_status in {"needs_connection", "pending_auth", "pending"}:
            authenticated = False
            token_valid = False
            auth_status = "pending_auth"
            mapped_status = "needs_connection"
            display_status = "disconnected"
            blocking_reason = "pending_auth"
            recovery_action = f"Activate {vendor} (Gravitre-managed) — no customer credentials required."
            action_registered = True
            if action_key:
                action_registered = _registered_action_matches_vendor(vendor, action_key)
            from app.services.connector_certification_scorecard import attach_internal_readiness

            return attach_internal_readiness(
                {
                "connector_id": connector_id,
                "vendor": vendor,
                "configured": configured,
                "authenticated": False,
                "token_valid": False,
                "scopes_valid": True,
                "health_status": mapped_status,
                "execution_available": False,
                "read_available": False,
                "write_available": False,
                "last_checked_at": _utc_now(),
                "source_of_truth": SOURCE_OF_TRUTH,
                "blocking_reason": blocking_reason,
                "recovery_action": recovery_action,
                "auth_status": auth_status,
                "display_status": display_status,
                "status": display_status,
                "connected": False,
                "raw_status": raw_status,
                "environment": env,
                "name": str(row.get("name") or vendor or "connector"),
                "auth_mode": AuthMode.GRAVITRE_MANAGED.value,
                },
                action_key=action_key,
            )
        else:
            authenticated = False
            token_valid = False
            auth_status = "misconfigured"
            mapped_status = "error"
            display_status = "error"

    if normalize_hubspot_vendor(vendor) == "hubspot":
        configured = _hubspot_oauth_configured(settings, env)
        tokens = load_oauth_tokens(client, connector_id, settings, org_id=org_id) if configured else None
        if configured and not tokens:
            authenticated = False
            token_valid = False
        if auth_status != "connected":
            token_valid = False
        if token_valid:
            scopes_valid, _ = _hubspot_scopes_valid(tokens, action_key)

    action_registered = True
    if action_key:
        action_registered = _registered_action_matches_vendor(vendor, action_key)

    blocking_reason, recovery_action = _blocking_details(
        vendor=vendor,
        configured=configured,
        authenticated=authenticated,
        token_valid=token_valid,
        scopes_valid=scopes_valid,
        auth_status=auth_status,
        action_key=action_key,
        action_registered=action_registered,
    )

    execution_available = blocking_reason is None and display_status in {"connected", "syncing"}
    read_available = execution_available
    write_available = execution_available
    if action_key and execution_available:
        if any(hint in action_key for hint in WRITE_ACTION_HINTS):
            read_available = False
        else:
            write_available = False

    if managed_spec and not managed_spec.native_fallback:
        from app.services.managed_service_desk_tools import MANAGED_SERVICE_DESK_TOOL_EXECUTORS
        from app.services.managed_security_tools import MANAGED_SECURITY_TOOL_EXECUTORS
        from app.services.managed_business_tools import MANAGED_BUSINESS_TOOL_EXECUTORS
        managed_actions = {a for a in (set(MANAGED_SERVICE_DESK_TOOL_EXECUTORS) | set(MANAGED_SECURITY_TOOL_EXECUTORS) | set(MANAGED_BUSINESS_TOOL_EXECUTORS)) if a.startswith(vendor + ".")}
        if action_key and action_key not in managed_actions:
            execution_available = read_available = write_available = False
            if authenticated:
                blocking_reason, recovery_action = "unsupported_action", "This action is not supported for this connector."
        elif not action_key:
            read_available = execution_available and any(not any(h in a for h in WRITE_ACTION_HINTS) for a in managed_actions)
            write_available = execution_available and any(any(h in a for h in WRITE_ACTION_HINTS) for a in managed_actions)
            execution_available = read_available or write_available
            if authenticated and not execution_available:
                blocking_reason, recovery_action = "unsupported_action", "Account connected; workflow actions are not available yet."

    out = {
        "connector_id": connector_id,
        "vendor": vendor,
        "configured": configured,
        "authenticated": authenticated,
        "token_valid": token_valid,
        "scopes_valid": scopes_valid,
        "health_status": mapped_status,
        "execution_available": execution_available,
        "read_available": read_available,
        "write_available": write_available,
        "last_checked_at": _utc_now(),
        "source_of_truth": SOURCE_OF_TRUTH,
        "blocking_reason": blocking_reason,
        "recovery_action": recovery_action,
        "auth_status": auth_status,
        "display_status": display_status,
        "status": display_status,
        "connected": display_status in {"connected", "syncing"},
        "raw_status": raw_status,
        "environment": env,
        "name": str(row.get("name") or vendor or "connector"),
    }

    # Apollo discovery BYO-tier: surface plan limit at connect/availability time
    if normalized_vendor == "apollo" and authenticated and connector_id:
        try:
            from app.connectors.apollo_discovery_capability import (
                APOLLO_DISCOVERY_REQUIREMENT_NOTE,
                APOLLO_DISCOVERY_REQUIRES,
                APOLLO_DISCOVERY_USER_MESSAGE,
                probe_apollo_discovery_capabilities,
            )

            out["requirementNote"] = APOLLO_DISCOVERY_REQUIREMENT_NOTE
            out["capabilityNotes"] = [
                "Can create list? yes (typically works on free Apollo)",
                f"Can search companies/people? requires: {APOLLO_DISCOVERY_REQUIRES}",
            ]
            if force_live:
                probe = probe_apollo_discovery_capabilities(
                    client,
                    org_id,
                    connector_id,
                    settings,
                    environment_name=env,
                )
                out["discoveryProbe"] = {
                    "probed": probe.get("probed"),
                    "planLimited": probe.get("planLimited"),
                    "searchPeople": probe.get("searchPeople"),
                    "searchCompanies": probe.get("searchCompanies"),
                }
                if probe.get("planLimited"):
                    out["discoveryLimitation"] = APOLLO_DISCOVERY_USER_MESSAGE
                    # Do not block connector as a whole — lists still work
                    if not out.get("recovery_action"):
                        out["recovery_action"] = APOLLO_DISCOVERY_USER_MESSAGE
                else:
                    out["discoveryLimitation"] = None
            else:
                # Static label even without live probe (catalog honesty)
                out["discoveryLimitation"] = None
        except Exception:  # noqa: BLE001
            pass

    # SEMrush / Ahrefs BYO — static honesty until executors exist
    if get_auth_mode(normalized_vendor) == AuthMode.BYO_REQUIRED and normalized_vendor in {
        "semrush",
        "ahrefs",
    }:
        try:
            from app.connectors.seo_byo_capability import (
                byo_seo_capability_notes,
                byo_seo_requirement_note,
            )

            note = byo_seo_requirement_note(normalized_vendor)
            if note:
                out["requirementNote"] = note
            caps = byo_seo_capability_notes(normalized_vendor)
            if caps:
                out["capabilityNotes"] = caps
            if not authenticated:
                out["recovery_action"] = (
                    out.get("recovery_action")
                    or f"Connect your own {normalized_vendor} API key (BYO — no shared Gravitre key)."
                )
        except Exception:  # noqa: BLE001
            pass

    from app.services.connector_certification_scorecard import attach_internal_readiness

    return attach_internal_readiness(out, action_key=action_key)


def list_connector_availability(
    client: Any,
    org_id: str,
    settings: Settings,
    *,
    environment_name: str = "production",
    force_live: bool = False,
    action_key: str | None = None,
) -> list[dict[str, Any]]:
    from app.core.logging import get_logger

    logger = get_logger(__name__)
    rows = list_connectors(client, org_id, environment_name=environment_name)
    out: list[dict[str, Any]] = []
    for row in rows:
        try:
            out.append(
                evaluate_connector_availability(
                    client,
                    org_id,
                    row,
                    settings,
                    environment_name=environment_name,
                    force_live=force_live,
                    action_key=action_key,
                )
            )
        except PermissionError:
            # A tenant authorization denial is not a token refresh problem
            # and must not be relabelled as an expired OAuth connection.
            raise
        except Exception as exc:  # noqa: BLE001 — one bad connector must not kill chat/listing
            vendor = str(row.get("vendor") or row.get("type") or "unknown")
            logger.warning(
                "connector_availability_eval_failed org_id=%s connector_id=%s vendor=%s error=%s",
                org_id,
                row.get("id"),
                vendor,
                str(exc)[:240],
            )
            from app.services.connector_certification_scorecard import attach_internal_readiness

            out.append(
                attach_internal_readiness(
                    {
                    "connector_id": str(row.get("id") or ""),
                    "vendor": vendor,
                    "configured": True,
                    "authenticated": False,
                    "token_valid": False,
                    "scopes_valid": True,
                    "health_status": "error",
                    "execution_available": False,
                    "read_available": False,
                    "write_available": False,
                    "last_checked_at": _utc_now(),
                    "source_of_truth": SOURCE_OF_TRUTH,
                    "blocking_reason": "availability_check_failed",
                    "recovery_action": f"Unable to verify {vendor.title()} connection readiness. Retry the status check.",
                    "auth_status": "unknown",
                    "display_status": "error",
                    "status": "error",
                    "connected": False,
                    "raw_status": str(row.get("status") or "error"),
                    "environment": str(row.get("environment") or environment_name),
                    "name": str(row.get("name") or vendor or "connector"),
                    }
                )
            )
    return out


def _canonical_executable_vendor(vendor: str) -> str:
    key = _normalize_vendor(vendor)
    if key in {"googleads", "adwords"}:
        return "google_ads"
    return key


def list_executable_integrations(
    client: Any,
    org_id: str,
    settings: Settings,
    *,
    environment_name: str = "production",
    force_live: bool = True,
    action_key: str | None = None,
) -> list[str]:
    integrations: set[str] = set()
    for item in list_connector_availability(
        client,
        org_id,
        settings,
        environment_name=environment_name,
        force_live=force_live,
        action_key=action_key,
    ):
        if not item.get("execution_available"):
            continue
        vendor = _canonical_executable_vendor(str(item.get("vendor") or ""))
        if vendor:
            integrations.add(vendor)
    return sorted(integrations)


def find_integration_availability(
    client: Any,
    org_id: str,
    integration: str,
    settings: Settings,
    *,
    environment_name: str = "production",
    force_live: bool = True,
    action_key: str | None = None,
) -> dict[str, Any] | None:
    target = _normalize_vendor(integration)
    matches = [
        item
        for item in list_connector_availability(
            client,
            org_id,
            settings,
            environment_name=environment_name,
            force_live=force_live,
            action_key=action_key,
        )
        if _canonical_executable_vendor(str(item.get("vendor") or "")) == _canonical_executable_vendor(target)
    ]
    if not matches:
        return None
    return max(matches, key=lambda item: bool(item.get("execution_available")))


def error_code_for_unavailable_integration(
    availability: dict[str, Any] | None,
) -> str:
    """Map connector availability to chat/clarify chip errorCode.

    Expired OAuth must surface as ``auth_expired`` (reconnect copy), not
    ``tool_not_available`` (which implies the connector was never connected /
    not permitted for the agent).
    """
    # STA-303 — no availability row means never connected / not configured.
    # Map to connector_not_connected (reconnect/connect copy), not tool_not_available
    # (which implies agent permission / tool registry short-circuit).
    if not availability:
        return "connector_not_connected"
    auth = str(availability.get("auth_status") or "").strip().lower()
    reason = str(availability.get("blocking_reason") or "").strip().lower()
    if auth == "auth_expired" or reason == "token_expired":
        return "auth_expired"
    if reason == "missing_scope":
        return "missing_scope"
    if auth in {"not_connected", "pending_auth", "disconnected", "inactive"} or reason in {
        "pending_auth",
        "not_connected",
        "no_connector",
    }:
        return "connector_not_connected"
    return "tool_not_available"


def format_connector_blocking_message(
    integration: str,
    availability: dict[str, Any] | None,
    *,
    action_key: str | None = None,
) -> str:
    vendor_label = integration.replace("_", " ").title()
    if availability is None:
        return (
            f"No {vendor_label} connector is configured for this organization. "
            f"Add and connect {vendor_label} under Connectors, then retry."
        )
    if availability.get("execution_available"):
        return f"{vendor_label} is connected and ready."

    reason = str(availability.get("blocking_reason") or "not_available")
    recovery = str(availability.get("recovery_action") or "").strip()
    action_label = (action_key or "this action").replace(".", " ")

    if reason == "token_expired":
        return recovery or f"{vendor_label} is configured, but authentication has expired. Reconnect {vendor_label}."
    if reason == "missing_scope":
        if action_key:
            return (
                f"{vendor_label} is connected, but {action_label} is not executable because required OAuth scopes are missing. "
                f"Reconnect {vendor_label} and approve the requested permissions."
            )
        return recovery or f"{vendor_label} is connected, but required OAuth scopes are missing."
    if reason == "unsupported_action" and action_key:
        return (
            f"{vendor_label} is connected, but {action_label} is not executable because the action is not supported yet."
        )
    if reason == "pending_auth":
        return recovery or f"{vendor_label} is configured but not authenticated. Complete OAuth on the Connectors page."
    if reason == "misconfigured":
        return recovery or f"{vendor_label} is not fully configured yet."
    return recovery or f"{vendor_label} is not available for connector actions right now."


class ConnectorAvailabilityService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def list_for_org(
        self,
        client: Any,
        org_id: str,
        *,
        environment_name: str = "production",
        force_live: bool = False,
        action_key: str | None = None,
    ) -> list[dict[str, Any]]:
        return list_connector_availability(
            client,
            org_id,
            self.settings,
            environment_name=environment_name,
            force_live=force_live,
            action_key=action_key,
        )

    def list_executable_integrations(
        self,
        client: Any,
        org_id: str,
        *,
        environment_name: str = "production",
        force_live: bool = True,
        action_key: str | None = None,
    ) -> list[str]:
        return list_executable_integrations(
            client,
            org_id,
            self.settings,
            environment_name=environment_name,
            force_live=force_live,
            action_key=action_key,
        )

    def find_integration(
        self,
        client: Any,
        org_id: str,
        integration: str,
        *,
        environment_name: str = "production",
        force_live: bool = True,
        action_key: str | None = None,
    ) -> dict[str, Any] | None:
        return find_integration_availability(
            client,
            org_id,
            integration,
            self.settings,
            environment_name=environment_name,
            force_live=force_live,
            action_key=action_key,
        )

    def format_blocking_message(
        self,
        integration: str,
        availability: dict[str, Any] | None,
        *,
        action_key: str | None = None,
    ) -> str:
        return format_connector_blocking_message(integration, availability, action_key=action_key)


_service: ConnectorAvailabilityService | None = None


def get_connector_availability_service(settings: Settings | None = None) -> ConnectorAvailabilityService:
    global _service
    if _service is None or settings is not None:
        _service = ConnectorAvailabilityService(settings)
    return _service
