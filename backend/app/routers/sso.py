from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Annotated, Any
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from onelogin.saml2.settings import OneLogin_Saml2_Settings
from pydantic import BaseModel, Field
from supabase import create_client
from app.core.db import shared_service_client

from app.auth.dependencies import get_current_user, get_org_context
from app.config import Settings, get_settings
from app.core.io_pool import run_io_to_the_end
from app.core.logging import get_logger
from app.core.supabase_response import response_error
from app.middleware.entitlements import require_feature
from app.services import company_sign_in
from app.services.org_member_invite_service import normalize_org_member_role
from app.workflows.audit import write_audit_event

logger = get_logger(__name__)
router = APIRouter(prefix="/api/auth/sso", tags=["sso"])
BROWSER_COOKIE = "gravitre_sso"
_WHY = {
    "not_set_up": "Your company hasn't set up sign in with Gravitre. Use another way to sign in, or ask your admin.",
    "no_email": "Enter your work email address.",
    "provider": "Your company's sign in page can't be reached or isn't set up correctly. Ask your admin.",
    "try_again": "Sign in didn't start. Try again.",
}


def _is_missing_table_error(error: Exception | None) -> bool:
    if error is None:
        return False
    return "does not exist" in str(error).lower()


def _assert_org_admin(client, org_id: str, user_id: str) -> None:
    membership = (
        client.table("organization_members")
        .select("role")
        .eq("org_id", org_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    membership_err = response_error(membership)
    if membership_err:
        raise HTTPException(status_code=500, detail=str(membership_err))
    if not membership.data:
        raise HTTPException(status_code=403, detail="Not a member of this organization")
    role = str(membership.data[0].get("role") or "").strip().lower()
    if role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Admin role required")


def _assert_may_choose_who_signs_people_in(client, org_id: str, user_id: str) -> None:
    """Whoever picks the provider can sign in as anyone at the workspace's domains, its owner too. So only an owner picks it,
    as only an owner may change an owner. Older workspaces without one keep their admins."""
    _assert_org_admin(client, org_id, user_id)
    roles = {str(r["user_id"]): str(r["role"] or "").strip().lower()
             for r in client.table("organization_members").select("user_id,role").eq("org_id", org_id).execute().data or []}
    if "owner" in roles.values() and roles.get(str(user_id)) != "owner":
        raise HTTPException(status_code=403, detail="Only an owner can choose how the company signs in")


def _note_change(client, org_id: str, user_id: str, action: str, config: dict[str, Any]) -> None:
    write_audit_event(client, org_id=org_id, actor_id=user_id, action=action, resource_type="sso_configuration",
                      resource_id=str(config["id"]), metadata={"provider_type": config.get("provider_type")})


def _normalize_cert(certificate: str | None) -> str:
    if not certificate:
        return ""
    cert = certificate.strip()
    if "BEGIN CERTIFICATE" in cert:
        cert = (
            cert.replace("-----BEGIN CERTIFICATE-----", "")
            .replace("-----END CERTIFICATE-----", "")
            .replace("\r", "")
            .replace("\n", "")
            .strip()
        )
    return cert


def _external_base_url(settings: Settings, request: Request | None = None) -> str:
    configured = (settings.public_app_url or "").strip().rstrip("/")
    if configured:
        return configured
    if request is None:
        return "http://localhost:3000"

    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}".rstrip("/")


def _saml_settings_data(config: dict[str, Any], settings: Settings, request: Request | None = None) -> dict[str, Any]:
    base_url = _external_base_url(settings, request)
    acs_url = f"{base_url}/api/auth/sso/callback"
    metadata_url = f"{base_url}/api/auth/sso/metadata"
    cert = _normalize_cert(config.get("saml_certificate"))

    idp_block: dict[str, Any] = {
        "entityId": config["saml_entity_id"],
        "singleSignOnService": {
            "url": config["saml_sso_url"],
            "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
        },
        "x509cert": cert,
    }
    if config.get("saml_slo_url"):
        idp_block["singleLogoutService"] = {
            "url": config["saml_slo_url"],
            "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
        }

    return {
        "strict": True,
        "debug": False,
        "sp": {
            "entityId": metadata_url,
            "assertionConsumerService": {
                "url": acs_url,
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST",
            },
            "singleLogoutService": {
                "url": acs_url,
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
            },
            "NameIDFormat": config.get("saml_name_id_format")
            or "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress",
            "x509cert": "",
            "privateKey": "",
        },
        "idp": idp_block,
        "security": {
            "authnRequestsSigned": False,
            "wantAssertionsSigned": True,
            "wantMessagesSigned": True,
            "wantNameIdEncrypted": False,
            "wantAssertionsEncrypted": False,
            "rejectDeprecatedAlgorithm": True,
        },
    }


class SSOConfigurationCreate(BaseModel):
    provider_type: str = Field(..., pattern="^(saml|oidc)$")
    saml_entity_id: str | None = None
    saml_sso_url: str | None = None
    saml_slo_url: str | None = None
    saml_certificate: str | None = None
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    oidc_authorization_endpoint: str | None = None
    oidc_token_endpoint: str | None = None
    oidc_userinfo_endpoint: str | None = None
    auto_provision_users: bool = True
    default_role: str = "member"
    allowed_domains: list[str] | None = None
    attribute_mapping: dict[str, str] | None = None


class SSOConfigurationResponse(BaseModel):
    id: str
    org_id: str
    provider_type: str
    is_enabled: bool
    saml_entity_id: str | None
    saml_sso_url: str | None
    oidc_issuer: str | None
    oidc_client_id: str | None
    auto_provision_users: bool
    default_role: str
    allowed_domains: list[str] | None
    created_at: str


class SSOInitResponse(BaseModel):
    redirect_url: str


@router.get("/config")
def get_sso_config(
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    _feature: Annotated[dict[str, Any], Depends(require_feature("sso_saml"))],
) -> SSOConfigurationResponse | None:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    result = client.table("sso_configurations").select("*").eq("org_id", org_id).limit(1).execute()
    result_err = response_error(result)
    if _is_missing_table_error(result_err):
        return None
    if result_err:
        raise HTTPException(status_code=500, detail=str(result_err))
    if not result.data:
        return None
    config = result.data[0]
    return SSOConfigurationResponse(
        id=str(config["id"]),
        org_id=str(config["org_id"]),
        provider_type=config["provider_type"],
        is_enabled=bool(config.get("is_enabled") or False),
        saml_entity_id=config.get("saml_entity_id"),
        saml_sso_url=config.get("saml_sso_url"),
        oidc_issuer=config.get("oidc_issuer"),
        oidc_client_id=config.get("oidc_client_id"),
        auto_provision_users=bool(config.get("auto_provision_users", True)),
        default_role=config.get("default_role") or "member",
        allowed_domains=config.get("allowed_domains"),
        created_at=config["created_at"],
    )


@router.post("/config")
def create_or_update_sso_config(
    data: SSOConfigurationCreate,
    org_id: Annotated[str | None, Depends(get_org_context)],
    user: Annotated[dict[str, Any], Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    _feature: Annotated[dict[str, Any], Depends(require_feature("sso_saml"))],
) -> SSOConfigurationResponse:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    _assert_may_choose_who_signs_people_in(client, org_id, user["user_id"])

    if data.provider_type == "saml":
        if not data.saml_entity_id or not data.saml_sso_url or not data.saml_certificate:
            raise HTTPException(status_code=400, detail="SAML requires entity_id, sso_url, and certificate")
    else:
        if not data.oidc_issuer or not data.oidc_client_id or not data.oidc_client_secret:
            raise HTTPException(status_code=400, detail="OIDC requires issuer, client_id, and client_secret")

    role = normalize_org_member_role(data.default_role)
    if role == "admin":
        raise HTTPException(status_code=400, detail="People who sign in with your company can't start as admins. Change their role in Team.")

    config_data = {
        "org_id": org_id,
        "provider_type": data.provider_type,
        "saml_entity_id": data.saml_entity_id,
        "saml_sso_url": data.saml_sso_url,
        "saml_slo_url": data.saml_slo_url,
        "saml_certificate": data.saml_certificate,
        "oidc_issuer": data.oidc_issuer,
        "oidc_client_id": data.oidc_client_id,
        "oidc_client_secret": data.oidc_client_secret,
        "oidc_authorization_endpoint": data.oidc_authorization_endpoint,
        "oidc_token_endpoint": data.oidc_token_endpoint,
        "oidc_userinfo_endpoint": data.oidc_userinfo_endpoint,
        "auto_provision_users": data.auto_provision_users,
        "default_role": role,
        "allowed_domains": data.allowed_domains,
        "attribute_mapping": data.attribute_mapping
        or {"email": "email", "first_name": "firstName", "last_name": "lastName", "groups": "groups"},
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    owner_lookup = (
        client.table("users")
        .select("id")
        .eq("org_id", org_id)
        .eq("auth_user_id", user["user_id"])
        .limit(1)
        .execute()
    )
    if not response_error(owner_lookup) and owner_lookup.data:
        config_data["created_by"] = owner_lookup.data[0].get("id")

    result = client.table("sso_configurations").upsert(config_data, on_conflict="org_id").execute()
    result_err = response_error(result)
    if _is_missing_table_error(result_err):
        raise HTTPException(status_code=500, detail="SSO tables are missing. Run migrations first.")
    if result_err:
        raise HTTPException(status_code=500, detail=str(result_err))
    config = result.data[0]
    _note_change(client, org_id, user["user_id"], "sso.configuration.saved", config)
    return SSOConfigurationResponse(
        id=str(config["id"]),
        org_id=str(config["org_id"]),
        provider_type=config["provider_type"],
        is_enabled=bool(config.get("is_enabled") or False),
        saml_entity_id=config.get("saml_entity_id"),
        saml_sso_url=config.get("saml_sso_url"),
        oidc_issuer=config.get("oidc_issuer"),
        oidc_client_id=config.get("oidc_client_id"),
        auto_provision_users=bool(config.get("auto_provision_users", True)),
        default_role=config.get("default_role") or "member",
        allowed_domains=config.get("allowed_domains"),
        created_at=config["created_at"],
    )


@router.post("/config/enable")
def enable_sso(
    org_id: Annotated[str | None, Depends(get_org_context)],
    user: Annotated[dict[str, Any], Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    _feature: Annotated[dict[str, Any], Depends(require_feature("sso_saml"))],
) -> dict[str, bool]:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    _assert_may_choose_who_signs_people_in(client, org_id, user["user_id"])
    result = (
        client.table("sso_configurations")
        .update({"is_enabled": True, "updated_at": datetime.now(timezone.utc).isoformat()})
        .eq("org_id", org_id)
        .execute()
    )
    result_err = response_error(result)
    if _is_missing_table_error(result_err):
        raise HTTPException(status_code=500, detail="SSO tables are missing. Run migrations first.")
    if result_err:
        raise HTTPException(status_code=500, detail=str(result_err))
    if not result.data:
        raise HTTPException(status_code=404, detail="SSO not configured")
    _note_change(client, org_id, user["user_id"], "sso.configuration.enabled", result.data[0])
    return {"enabled": True}


@router.post("/config/disable")
def disable_sso(
    org_id: Annotated[str | None, Depends(get_org_context)],
    user: Annotated[dict[str, Any], Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    _feature: Annotated[dict[str, Any], Depends(require_feature("sso_saml"))],
) -> dict[str, bool]:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    _assert_org_admin(client, org_id, user["user_id"])
    result = (
        client.table("sso_configurations")
        .update({"is_enabled": False, "updated_at": datetime.now(timezone.utc).isoformat()})
        .eq("org_id", org_id)
        .execute()
    )
    result_err = response_error(result)
    if _is_missing_table_error(result_err):
        raise HTTPException(status_code=500, detail="SSO tables are missing. Run migrations first.")
    if result_err:
        raise HTTPException(status_code=500, detail=str(result_err))
    if result.data:
        _note_change(client, org_id, user["user_id"], "sso.configuration.disabled", result.data[0])
    return {"enabled": False}


@router.delete("/config")
def delete_sso_config(
    org_id: Annotated[str | None, Depends(get_org_context)],
    user: Annotated[dict[str, Any], Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    _feature: Annotated[dict[str, Any], Depends(require_feature("sso_saml"))],
) -> dict[str, str]:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    _assert_org_admin(client, org_id, user["user_id"])
    result = client.table("sso_configurations").delete().eq("org_id", org_id).execute()
    result_err = response_error(result)
    if _is_missing_table_error(result_err):
        raise HTTPException(status_code=500, detail="SSO tables are missing. Run migrations first.")
    if result_err:
        raise HTTPException(status_code=500, detail=str(result_err))
    if result.data:
        _note_change(client, org_id, user["user_id"], "sso.configuration.deleted", result.data[0])
    return {"status": "deleted"}


@router.get("/metadata")
def saml_metadata(
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    request: Request,
    _feature: Annotated[dict[str, Any], Depends(require_feature("sso_saml"))],
) -> Response:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    result = client.table("sso_configurations").select("*").eq("org_id", org_id).limit(1).execute()
    if response_error(result) or not result.data:
        raise HTTPException(status_code=404, detail="SSO configuration not found")
    config = result.data[0]
    if config.get("provider_type") != "saml":
        raise HTTPException(status_code=400, detail="SAML configuration is not active for this organization")
    settings_data = _saml_settings_data(config, settings, request)
    saml_settings = OneLogin_Saml2_Settings(settings_data, None, True)
    metadata_xml = saml_settings.get_sp_metadata()
    errors = saml_settings.validate_metadata(metadata_xml)
    if errors:
        raise HTTPException(status_code=500, detail=f"Invalid SP metadata: {', '.join(errors)}")
    return Response(content=metadata_xml, media_type="application/samlmetadata+xml")


@router.get("/service-provider")
def sso_service_provider(
    request: Request,
    _user: Annotated[dict[str, Any], Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, str]:
    """What an admin pastes into their IdP: the same URLs the SAML settings above use."""
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    base_url = _external_base_url(settings, request)
    metadata_url = f"{base_url}/api/auth/sso/metadata"
    return {
        "metadata_url": metadata_url,
        "entity_id": metadata_url,
        "acs_url": f"{base_url}/api/auth/sso/callback",
    }


class SignInStart(BaseModel):
    email: str = Field(..., max_length=254)


class SignInDomain(BaseModel):
    domain: str = Field(..., max_length=253)


def _send_away(settings: Settings, request: Request, response: Response, start: Any, *who: str) -> SSOInitResponse:
    """Note this browser and answer with the provider's address."""
    browser = secrets.token_urlsafe(32)
    base_url = _external_base_url(settings, request)
    client = shared_service_client(settings, create_client)
    try:
        address = start(client, settings, *who, browser, base_url, lambda config: _saml_settings_data(config, settings, request))
    except company_sign_in.SignInRefused as refused:
        logger.info("company_sign_in_not_started reason=%s why=%s", refused.reason, refused)
        raise HTTPException(status_code=404 if refused.reason == "not_set_up" else 400, detail=_WHY.get(refused.reason, _WHY["try_again"])) from refused
    # The provider answers from its own site, so the cookie has to come along from there.
    response.set_cookie(BROWSER_COOKIE, browser, max_age=int(company_sign_in.ATTEMPT_LASTS.total_seconds()), path="/api/auth/sso",
                        secure=True, httponly=True, samesite="none")
    return SSOInitResponse(redirect_url=address)


@router.post("/start")
def start_company_sign_in(
    body: SignInStart, request: Request, response: Response, settings: Annotated[Settings, Depends(get_settings)],
) -> SSOInitResponse:
    """For someone who isn't signed in: their email's domain says which workspace's provider to go to."""
    return _send_away(settings, request, response, company_sign_in.start_for_email, body.email)


@router.post("/init")
def init_sso(
    request: Request, response: Response,
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SSOInitResponse:
    """A member trying their own workspace's provider."""
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    return _send_away(settings, request, response, company_sign_in.start, org_id)


@router.api_route("/callback", methods=["GET", "POST"])
async def sso_callback(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> RedirectResponse:
    """Where the provider sends the browser back. It leaves signed in, or on the login page with a reason."""
    form = {key: str(value) for key, value in (await request.form()).items()} if request.method == "POST" else {}
    base_url = _external_base_url(settings, request)
    try:
        token = await run_io_to_the_end(
            company_sign_in.finish, shared_service_client(settings, create_client), settings,
            state=form.get("RelayState") or request.query_params.get("state") or "", browser=request.cookies.get(BROWSER_COOKIE) or "",
            code=request.query_params.get("code"), issuer=request.query_params.get("iss"), form=form, base_url=base_url,
            saml_settings=lambda config: _saml_settings_data(config, settings, request))
        address = f"{base_url}/auth/callback?" + urlencode({"token_hash": token, "type": "magiclink", "next": "/home"})
    except company_sign_in.SignInRefused as refused:
        logger.warning("company_sign_in_refused reason=%s why=%s", refused.reason, refused)
        address = f"{base_url}/login?" + urlencode({"error": "company_sign_in", "reason": refused.reason})
    except Exception as exc:  # noqa: BLE001 - a person is looking at this; the login page tells them more than an error page
        logger.error("company_sign_in_failed error=%s", type(exc).__name__, exc_info=True)
        address = f"{base_url}/login?" + urlencode({"error": "company_sign_in", "reason": "try_again"})
    response = RedirectResponse(url=address, status_code=303, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    response.delete_cookie(BROWSER_COOKIE, path="/api/auth/sso", secure=True, httponly=True, samesite="none")
    return response


def _domains_client(settings: Settings, org_id: str | None, user: dict[str, Any]) -> Any:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    _assert_org_admin(client, org_id, user["user_id"])
    return client


@router.get("/domains")
def list_sign_in_domains(
    org_id: Annotated[str | None, Depends(get_org_context)],
    user: Annotated[dict[str, Any], Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    _feature: Annotated[dict[str, Any], Depends(require_feature("sso_saml"))],
) -> dict[str, Any]:
    return {"domains": company_sign_in.list_domains(_domains_client(settings, org_id, user), org_id)}


@router.post("/domains")
def add_sign_in_domain(
    body: SignInDomain,
    org_id: Annotated[str | None, Depends(get_org_context)],
    user: Annotated[dict[str, Any], Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    _feature: Annotated[dict[str, Any], Depends(require_feature("sso_saml"))],
) -> dict[str, Any]:
    client = _domains_client(settings, org_id, user)
    _assert_may_choose_who_signs_people_in(client, org_id, user["user_id"])
    try:
        domain = company_sign_in.clean_domain(body.domain)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return company_sign_in.add_domain(client, org_id, domain)


@router.post("/domains/{domain_id}/verify")
def verify_sign_in_domain(
    domain_id: UUID,
    org_id: Annotated[str | None, Depends(get_org_context)],
    user: Annotated[dict[str, Any], Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    _feature: Annotated[dict[str, Any], Depends(require_feature("sso_saml"))],
) -> dict[str, Any]:
    client = _domains_client(settings, org_id, user)
    _assert_may_choose_who_signs_people_in(client, org_id, user["user_id"])
    try:
        checked = company_sign_in.verify_domain(client, org_id, str(domain_id))
    except company_sign_in.DomainTaken as exc:
        raise HTTPException(status_code=409, detail="Another workspace has verified this domain and its DNS record is still there. Remove that record first.") from exc
    if checked is None:
        raise HTTPException(status_code=404, detail="Domain not found")
    if checked["verified_at"]:
        write_audit_event(client, org_id=org_id, actor_id=user["user_id"], action="sso.domain.verified", resource_type="sso_domain",
                          resource_id=str(domain_id), metadata={"domain": checked["domain"]})
    return checked


@router.delete("/domains/{domain_id}")
def delete_sign_in_domain(
    domain_id: UUID,
    org_id: Annotated[str | None, Depends(get_org_context)],
    user: Annotated[dict[str, Any], Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    _feature: Annotated[dict[str, Any], Depends(require_feature("sso_saml"))],
) -> dict[str, str]:
    client = _domains_client(settings, org_id, user)
    gone = client.table("sso_domains").delete().eq("org_id", org_id).eq("id", str(domain_id)).execute().data
    if not gone:
        raise HTTPException(status_code=404, detail="Domain not found")
    write_audit_event(client, org_id=org_id, actor_id=user["user_id"], action="sso.domain.removed", resource_type="sso_domain",
                      resource_id=str(domain_id), metadata={"domain": gone[0]["domain"]})
    return {"status": "deleted"}
