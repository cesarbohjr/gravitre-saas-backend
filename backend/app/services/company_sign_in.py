"""Signing in with a company's own identity provider (SAML or OpenID Connect), including the first time.

What a provider says about a person counts only for email domains the workspace has proved are its own: any workspace
can connect any provider, and a provider can claim any address. Each attempt is used once, belongs to the browser that
started it, and accepts only the answer to its own question. Nobody becomes an owner or admin this way, and someone who
was removed comes back only by invitation.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
import jwt
from onelogin.saml2.auth import OneLogin_Saml2_Auth
from onelogin.saml2.errors import OneLogin_Saml2_Error
from postgrest.exceptions import APIError

from app.config import Settings
from app.connectors.webhook import resolve_and_validate_host
from app.core.logging import get_logger
from app.core.org_state_cache import invalidate_org_and_users
from app.services.domain_verification_service import _resolve_txt, generate_verification_token, verification_txt_host
from app.services.org_member_guard import load_member, profiles_with_email
from app.services.org_member_invite_service import normalize_org_member_role
from app.workflows.audit import write_audit_event

logger = get_logger(__name__)

ATTEMPT_LASTS = timedelta(minutes=10)
PROOF_LASTS = timedelta(days=30)
GOOGLE = "https://accounts.google.com"
_DOMAIN = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")
_EMAIL = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@(?P<domain>[a-z0-9.-]+)")


class DomainTaken(Exception):
    """Another workspace has proved this domain, and its DNS record is still there."""


class SignInRefused(Exception):
    """``reason`` goes back to the login page, which has the words for it. ``why`` is for our own logs."""

    def __init__(self, reason: str, why: str = "") -> None:
        super().__init__(why or reason)
        self.reason = reason


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _when(value: Any) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def clean_email(value: Any) -> tuple[str, str]:
    """The address and its domain, or a refusal. Exactly one plain address: nothing that two readers could read differently."""
    email = str(value or "").strip().lower()
    found = _EMAIL.fullmatch(email)
    if not found or not _DOMAIN.fullmatch(found["domain"]) or len(email) > 254:
        raise SignInRefused("no_email", "no usable email address")
    return email, found["domain"]


def clean_domain(value: str) -> str:
    domain = str(value or "").strip().lower().rstrip(".")
    if not _DOMAIN.fullmatch(domain) or len(domain) > 253:
        raise ValueError("Enter a domain like example.com")
    return domain


# Domains -------------------------------------------------------------------------------------------------------------

def dns_record(row: dict[str, Any]) -> dict[str, Any]:
    return {"id": str(row["id"]), "domain": row["domain"], "verified_at": row.get("verified_at"),
            "record_type": "TXT", "record_host": verification_txt_host(row["domain"]), "record_value": f"gravitre-verify={row['token']}"}


def list_domains(client: Any, org_id: str) -> list[dict[str, Any]]:
    return [dns_record(row) for row in client.table("sso_domains").select("*").eq("org_id", org_id).order("domain").execute().data or []]


def add_domain(client: Any, org_id: str, domain: str) -> dict[str, Any]:
    known = client.table("sso_domains").select("*").eq("org_id", org_id).eq("domain", domain).limit(1).execute().data
    row = known[0] if known else client.table("sso_domains").insert(
        {"org_id": org_id, "domain": domain, "token": generate_verification_token()}).execute().data[0]
    return dns_record(row)


def _proved(row: dict[str, Any]) -> bool:
    return f"gravitre-verify={row['token']}" in _resolve_txt(verification_txt_host(row["domain"]))


def verify_domain(client: Any, org_id: str, domain_id: str) -> dict[str, Any] | None:
    """None if there is no such domain here. A domain that changed hands goes to whoever can prove it now."""
    rows = client.table("sso_domains").select("*").eq("org_id", org_id).eq("id", domain_id).limit(1).execute().data
    if not rows:
        return None
    row = rows[0]
    if _proved(row):
        for other in client.table("sso_domains").select("*").eq("domain", row["domain"]).neq("org_id", org_id).execute().data or []:
            if other.get("verified_at") and not _proved(other):
                client.table("sso_domains").update({"verified_at": None}).eq("id", other["id"]).execute()
        try:
            row = client.table("sso_domains").update({"verified_at": _now().isoformat()}).eq("id", row["id"]).execute().data[0]
        except APIError as exc:
            if exc.code != "23505":
                raise
            raise DomainTaken from exc
    return dns_record(row)


def _owner_of(client: Any, domain: str) -> str | None:
    """The workspace that has proved this exact domain. Old proof is checked again, as domains change hands."""
    rows = client.table("sso_domains").select("*").eq("domain", domain).not_.is_("verified_at", "null").limit(1).execute().data
    if not rows:
        return None
    row = rows[0]
    if _when(row["verified_at"]) < _now() - PROOF_LASTS:
        if not _proved(row):
            logger.warning("company_sign_in_domain_proof_gone org_id=%s", row["org_id"])
            return None
        client.table("sso_domains").update({"verified_at": _now().isoformat()}).eq("id", row["id"]).execute()
    return str(row["org_id"])


# Starting ------------------------------------------------------------------------------------------------------------

def _connection(client: Any, settings: Settings, org_id: str) -> dict[str, Any]:
    """The workspace's provider, if it is switched on and its plan includes it."""
    from app.middleware.entitlements import resolve_entitlements

    rows = client.table("sso_configurations").select("*").eq("org_id", org_id).eq("is_enabled", True).limit(1).execute().data
    if not rows or not (resolve_entitlements(settings, org_id).get("features") or {}).get("sso_saml"):
        raise SignInRefused("not_set_up", "no provider switched on, or not in the plan")
    return rows[0]


def start_for_email(client: Any, settings: Settings, email: str, browser: str, base_url: str, saml_settings: Any) -> str:
    org_id = _owner_of(client, clean_email(email)[1])
    if not org_id:
        raise SignInRefused("not_set_up", "no workspace has proved this domain")
    return start(client, settings, org_id, browser, base_url, saml_settings)


def start(client: Any, settings: Settings, org_id: str, browser: str, base_url: str, saml_settings: Any) -> str:
    """Where to send the browser."""
    config = _connection(client, settings, org_id)
    state, nonce, request_id = secrets.token_urlsafe(32), secrets.token_urlsafe(24), None
    if config["provider_type"] == "saml":
        auth = _saml(config, saml_settings, _saml_request(base_url))
        address, request_id = auth.login(return_to=state), auth.get_last_request_id()
    else:
        page = _endpoints(config)["authorization_endpoint"]
        address = page + ("&" if "?" in page else "?") + urlencode({
            "client_id": config["oidc_client_id"], "redirect_uri": f"{base_url}/api/auth/sso/callback", "response_type": "code",
            "scope": config.get("oidc_scopes") or "openid email profile", "state": state, "nonce": nonce})
    client.table("sso_sessions").delete().lt("expires_at", (_now() - ATTEMPT_LASTS).isoformat()).execute()  # Nobody finished these.
    client.table("sso_sessions").insert({
        "org_id": org_id, "state": state, "nonce": nonce, "saml_request_id": request_id, "browser_hash": _hash(browser),
        "expires_at": (_now() + ATTEMPT_LASTS).isoformat()}).execute()
    return address


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# Finishing -----------------------------------------------------------------------------------------------------------

def finish(client: Any, settings: Settings, *, state: str, browser: str, code: str | None, issuer: str | None = None, form: dict[str, Any], base_url: str,
           saml_settings: Any) -> str:
    """Check the provider's answer and return a one-time token that signs this browser in."""
    # Taken out before anything is checked: an attempt gets one answer, right or wrong.
    taken = client.table("sso_sessions").delete().eq("state", state).execute().data if state else None
    if not taken or _when(taken[0]["expires_at"]) < _now():
        raise SignInRefused("expired", "unknown, used or expired attempt")
    attempt, org_id = taken[0], str(taken[0]["org_id"])
    if not browser or not hmac.compare_digest(str(attempt.get("browser_hash") or ""), _hash(browser)):
        raise SignInRefused("expired", "another browser started this attempt")
    config = _connection(client, settings, org_id)
    if config["provider_type"] == "saml":
        said = _saml_answer(config, form, attempt, base_url, saml_settings)
    else:
        said = _oidc_answer(config, code, issuer, attempt, base_url)
    names = config.get("attribute_mapping") or {}
    email, domain = clean_email(said.get(names.get("email") or "email") or said.get("email"))
    if _owner_of(client, domain) != org_id or domain not in [str(d).lower() for d in config.get("allowed_domains") or [domain]]:
        raise SignInRefused("other_domain", "the provider named an address outside the workspace's domains")
    full_name = " ".join(filter(None, (str(said.get(names.get(part) or part) or said.get(usual) or "").strip()
                                       for part, usual in (("first_name", "given_name"), ("last_name", "family_name")))))[:200]
    user_id = _let_in(client, settings, org_id, config, email, full_name)
    write_audit_event(client, org_id=org_id, actor_id=user_id, action="auth.company_sign_in", resource_type="sso_configuration",
                      resource_id=str(config["id"]), metadata={"provider_type": config["provider_type"]})
    return _one_time_token(settings, email, user_id)


def _saml_request(base_url: str, form: dict[str, Any] | None = None) -> dict[str, Any]:
    """Our own public address, not what the request's headers claim: the answer must be addressed to it."""
    at = urlparse(base_url)
    return {"https": "on" if at.scheme == "https" else "off", "http_host": at.netloc, "script_name": "/api/auth/sso/callback",
            "get_data": {}, "post_data": form or {}}


def _saml(config: dict[str, Any], saml_settings: Any, request: dict[str, Any]) -> OneLogin_Saml2_Auth:
    try:
        return OneLogin_Saml2_Auth(request, old_settings=saml_settings(config))
    except OneLogin_Saml2_Error as exc:
        raise SignInRefused("provider", f"unusable SAML details: {exc}") from exc


def _saml_answer(config: dict[str, Any], form: dict[str, Any], attempt: dict[str, Any], base_url: str, saml_settings: Any) -> dict[str, Any]:
    if not form.get("SAMLResponse") or not attempt.get("saml_request_id"):
        raise SignInRefused("provider", "no SAML answer")
    auth = _saml(config, saml_settings, _saml_request(base_url, form))
    try:
        auth.process_response(request_id=attempt["saml_request_id"])
    except Exception as exc:  # noqa: BLE001 - anything the parser can't take is a refusal
        raise SignInRefused("provider", f"unreadable SAML answer: {type(exc).__name__}") from exc
    if auth.get_errors() or not auth.is_authenticated():
        raise SignInRefused("provider", f"SAML answer refused: {auth.get_errors()} {auth.get_last_error_reason()}")
    if auth.get_last_response_in_response_to() != attempt["saml_request_id"]:  # The library lets an answer without one through.
        raise SignInRefused("provider", "SAML answer to no question of ours")
    said = {}
    for name, values in (auth.get_attributes() or {}).items():
        if len(values) == 1:  # Two addresses would leave us choosing who this is.
            said[name] = values[0]
    said.setdefault("email", auth.get_nameid())
    return said


def _fetch(method: str, url: str, **asked: Any) -> dict[str, Any]:
    """The provider's address comes from a customer, so it must be a public one. Redirects aren't followed."""
    at = urlparse(str(url or ""))
    try:
        if at.scheme != "https" or at.username or not at.hostname:
            raise ValueError("not an https address")
        resolve_and_validate_host(at.netloc)
        with httpx.Client(timeout=10, follow_redirects=False) as http:
            answer = http.request(method, url, **asked)
        found = answer.json() if answer.status_code == 200 else None
    except (ValueError, httpx.HTTPError) as exc:
        raise SignInRefused("provider", f"provider unreachable: {type(exc).__name__}") from exc
    if not isinstance(found, dict):
        raise SignInRefused("provider", f"provider answered {answer.status_code}")
    return found


def _endpoints(config: dict[str, Any]) -> dict[str, Any]:
    issuer = str(config["oidc_issuer"])
    published = _fetch("GET", f"{issuer.rstrip('/')}/.well-known/openid-configuration")
    if published.get("issuer") != issuer and str(published.get("issuer")).rstrip("/") != issuer.rstrip("/"):
        raise SignInRefused("provider", "the provider names another issuer")
    found = {"issuer": published["issuer"]}
    for name in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint"):
        found[name] = config.get(f"oidc_{name}") or published.get(name)
    if urlparse(str(found["authorization_endpoint"] or "")).scheme != "https":
        raise SignInRefused("provider", "the provider has no https sign-in page")
    return found


def _oidc_answer(config: dict[str, Any], code: str | None, named: str | None, attempt: dict[str, Any], base_url: str) -> dict[str, Any]:
    if not code or (named and named.rstrip("/") != str(config["oidc_issuer"]).rstrip("/")):
        raise SignInRefused("provider", "the provider sent no code")
    at = _endpoints(config)
    tokens = _fetch("POST", at["token_endpoint"], data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": f"{base_url}/api/auth/sso/callback",
        "client_id": config["oidc_client_id"], "client_secret": config["oidc_client_secret"]})
    try:
        # It came straight from the provider over TLS, which OpenID Connect Core 3.1.3.7 accepts in place of its signature.
        said = jwt.decode(str(tokens.get("id_token") or ""), options={
            "verify_signature": False, "verify_exp": True, "verify_aud": True, "verify_iss": True, "require": ["exp", "iss", "aud", "sub", "nonce"]},
            audience=config["oidc_client_id"], issuer=at["issuer"], leeway=60)
    except jwt.PyJWTError as exc:
        raise SignInRefused("provider", f"ID token refused: {type(exc).__name__}") from exc
    if not hmac.compare_digest(str(said["nonce"]), str(attempt["nonce"])) or said.get("azp", config["oidc_client_id"]) != config["oidc_client_id"]:
        raise SignInRefused("provider", "ID token for another attempt or application")
    if not said.get("email") and at["userinfo_endpoint"]:
        more = _fetch("GET", at["userinfo_endpoint"], headers={"Authorization": f"Bearer {tokens.get('access_token')}"})
        if more.get("sub") != said["sub"]:
            raise SignInRefused("provider", "user info about someone else")
        said = {**more, **said}
    if at["issuer"] == GOOGLE and not said.get("hd"):  # A personal account opened with a work address outlives the mailbox.
        raise SignInRefused("other_domain", "a personal Google account")
    if said.get("email_verified") not in (None, True, "true"):
        raise SignInRefused("no_email", "the provider hasn't confirmed this address")
    return said


def _let_in(client: Any, settings: Settings, org_id: str, config: dict[str, Any], email: str, full_name: str) -> str:
    """The sign-in behind this address, as a member of the workspace."""
    if any(str(row.get("status") or "").lower() == "disabled" for row in profiles_with_email(client, email, "email,status", org_id=org_id)):
        raise SignInRefused("turned_off", "turned off by the company directory")
    known = client.rpc("sign_in_for_email", {"p_email": email}).execute().data
    user_id = str(known[0]["id"]) if known else ""
    if user_id and load_member(client, org_id, user_id=user_id):
        _make_theirs(client, known[0], email)
        _join(client, org_id, user_id, email, None)  # Whatever role they have, they keep. Somebody invited opens this workspace first too.
        return user_id
    if user_id and client.table("org_former_members").select("user_id").eq("org_id", org_id).eq("user_id", user_id).limit(1).execute().data:
        raise SignInRefused("removed", "was removed from the workspace")
    if not config.get("auto_provision_users", True):
        raise SignInRefused("not_invited", "not a member, and new people aren't added")
    role = normalize_org_member_role(config.get("default_role"))
    if known:
        if not known[0]["proved"] and _addresses_go_unchecked(settings):
            raise SignInRefused("unproved", "sign-ups aren't confirmed by email here, so this account may be somebody else's")
        _make_theirs(client, known[0], email)
    else:
        made = client.auth.admin.create_user({"email": email, "email_confirm": True, "app_metadata": {"address_proved": email},
                                              "user_metadata": {"name": full_name} if full_name else {}})
        user_id = str(made.user.id)
    _join(client, org_id, user_id, email, "member" if role in ("owner", "admin") else role)
    write_audit_event(client, org_id=org_id, actor_id=user_id, action="org.member.joined", resource_type="org_member", resource_id=user_id,
                      metadata={"reason": "company_sign_in"})
    return user_id


def _join(client: Any, org_id: str, user_id: str, email: str, role: str | None) -> None:
    try:
        client.rpc("join_by_company_sign_in", {"p_org": org_id, "p_user": user_id, "p_email": email, "p_role": role}).execute()
    except APIError as exc:
        if exc.code != "P0002":
            raise
        raise SignInRefused("removed", "was removed while signing in") from exc
    invalidate_org_and_users(org_id, [user_id])


def _addresses_go_unchecked(settings: Settings) -> bool:
    """Whether the sign-in service lets people sign up as any address without opening a message sent to it. Yes, if it won't say."""
    try:
        with httpx.Client(timeout=10) as http:
            answer = http.get(f"{settings.supabase_url.rstrip('/')}/auth/v1/settings", headers={"apikey": settings.supabase_service_role_key})
        return answer.status_code != 200 or answer.json().get("mailer_autoconfirm") is not False
    except (httpx.HTTPError, ValueError, AttributeError):
        return True


def _make_theirs(client: Any, sign_in: dict[str, Any], email: str) -> None:
    """An account nobody confirmed may have been made by someone else, with a password they know. That password stops working."""
    if not sign_in["confirmed"]:
        account = str(sign_in["id"])
        client.auth.admin.update_user_by_id(account, {"password": secrets.token_urlsafe(48)})
        client.rpc("end_sign_in_sessions", {"p_user": account}).execute()
        # Last, so a try that breaks off is done again.
        client.auth.admin.update_user_by_id(account, {"email_confirm": True, "app_metadata": {"address_proved": email}})


def _one_time_token(settings: Settings, email: str, user_id: str) -> str:
    key = settings.supabase_service_role_key
    with httpx.Client(timeout=15) as http:
        answer = http.post(f"{settings.supabase_url.rstrip('/')}/auth/v1/admin/generate_link", json={"type": "magiclink", "email": email},
                           headers={"apikey": key, "Authorization": f"Bearer {key}"})
    made = answer.json() if answer.status_code == 200 else {}
    token = (made.get("properties") or made).get("hashed_token")
    if not token or str((made.get("user") or made).get("id")) != user_id:
        raise SignInRefused("try_again", f"no session link, status {answer.status_code}")
    return str(token)
