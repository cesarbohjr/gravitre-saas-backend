"""Independent sessions for mobile, desktop and extension clients.

The companions used to receive a copy of the web session's access token, which
expires after an hour, and they had no way to renew it. Sharing the web refresh
token is not an option either: Supabase rotates refresh tokens, so two clients
spending the same one would revoke each other.

``POST /api/auth/companion-session`` mints a separate Supabase session for the
signed-in user (magic-link token minted and verified server-side, no email is
sent). ``POST /api/auth/companion-refresh`` renews it. Each companion therefore
owns its own refresh-token family and signing out of one never signs out the
others.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import time
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, Field, model_validator
from redis.exceptions import RedisError

from app.auth.dependencies import get_current_user, security
from app.connectors.oauth_pkce import code_challenge_s256
from app.core.redis_client import get_redis_client
from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


class CompanionSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client: Literal["desktop", "extension", "mobile"]
    code_challenge: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{43}$")
    code_challenge_method: Literal["S256"] | None = None

    @model_validator(mode="after")
    def check_challenge(self):
        if (self.code_challenge is None) != (self.code_challenge_method is None):
            raise ValueError("Supply both S256 challenge fields")
        if self.client == "mobile" and self.code_challenge is None:
            raise ValueError("Mobile requires an S256 challenge")
        return self


class CompanionHandoffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client: Literal["desktop", "extension", "mobile"]
    handoff_id: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    code_verifier: str = Field(pattern=r"^[A-Za-z0-9._~-]{43,128}$")


def _handoff_key(settings: Settings, handoff_id: str) -> str:
    digest = hashlib.sha256(handoff_id.encode("ascii")).hexdigest()
    return f"companion:handoff:{settings.supabase_url_stripped}:{digest}"


def _store(settings: Settings):
    store = get_redis_client(settings)
    if store is None:
        raise HTTPException(503, "Device authorization unavailable")
    return store


class CompanionRefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=8, max_length=512)


def _auth_base(settings: Settings) -> str:
    return f"{settings.supabase_url_stripped}/auth/v1"


def _session_payload(body: dict[str, Any]) -> dict[str, Any]:
    access_token = str(body.get("access_token") or "")
    refresh_token = str(body.get("refresh_token") or "")
    if not access_token or not refresh_token:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Sign-in service returned no session")
    user = body.get("user") if isinstance(body.get("user"), dict) else {}
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_in": body.get("expires_in"),
        "expires_at": body.get("expires_at"),
        "user_id": user.get("id"),
    }


def _generate_link_hash(settings: Settings, *, email: str) -> str:
    base = _auth_base(settings)
    service = settings.supabase_service_role_key
    with httpx.Client(timeout=_TIMEOUT) as client:
        link = client.post(
            f"{base}/admin/generate_link",
            headers={"apikey": service, "Authorization": f"Bearer {service}"},
            json={"type": "magiclink", "email": email},
        )
        if link.status_code >= 400:
            logger.warning("companion_session generate_link failed status=%s", link.status_code)
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Could not start a session")
        link_body = link.json()
        props = link_body.get("properties") if isinstance(link_body.get("properties"), dict) else link_body
        token_hash = str((props or {}).get("hashed_token") or "")
        if not token_hash:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Could not start a session")
        return token_hash


def _verify_link(settings: Settings, token_hash: str, user_id: str) -> dict[str, Any]:
    with httpx.Client(timeout=_TIMEOUT) as client:
        verified = client.post(
            f"{_auth_base(settings)}/verify",
            headers={"apikey": settings.supabase_anon_key},
            json={"type": "magiclink", "token_hash": token_hash},
        )
        if verified.status_code >= 400:
            logger.warning("companion_session verify failed status=%s", verified.status_code)
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Could not start a session")
        session = _session_payload(verified.json())
        if not user_id or session["user_id"] != user_id:
            raise HTTPException(403, "Session does not match the signed-in user")
        return session


@router.post("/companion-session")
def create_companion_session(
    body: CompanionSessionRequest,
    response: Response,
    current_user: Annotated[dict, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Authorize an independent session; native exchanges bind it to an S256 verifier."""
    email = str(current_user.get("email") or "").strip()
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This account has no email address for companion sign-in",
        )
    response.headers["Cache-Control"] = "no-store"
    user_id = current_user.get("user_id")
    if not user_id:
        raise HTTPException(401, "Missing authenticated user")
    if body.code_challenge is None:
        return _verify_link(settings, _generate_link_hash(settings, email=email), user_id)

    store = _store(settings)
    handoff_id = secrets.token_urlsafe(32)
    expires_at = int(time.time()) + 60
    record = json.dumps({
        "user": user_id, "client": body.client, "challenge": body.code_challenge,
        "expires_at": expires_at, "link": _generate_link_hash(settings, email=email),
    })
    try:
        created = store.set(_handoff_key(settings, handoff_id), record, ex=60, nx=True)
    except RedisError:
        created = False
    if not created:
        raise HTTPException(503, "Device authorization unavailable")
    return {"handoff_id": handoff_id, "expires_at": expires_at}


@router.post("/companion-handoff")
def redeem_companion_handoff(
    body: CompanionHandoffRequest, response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        raw = _store(settings).getdel(_handoff_key(settings, body.handoff_id))
    except RedisError:
        raise HTTPException(503, "Device authorization unavailable") from None
    if raw is None:
        raise HTTPException(410, "Device authorization expired or already used")
    record = json.loads(raw)
    if time.time() >= record["expires_at"]:
        raise HTTPException(410, "Device authorization expired")
    if record["client"] != body.client or not hmac.compare_digest(
        record["challenge"], code_challenge_s256(body.code_verifier)
    ):
        raise HTTPException(403, "Device authorization mismatch")
    return _verify_link(settings, record["link"], record["user"])


@router.post("/companion-logout", status_code=204)
def logout_companion(
    current_user: Annotated[dict, Depends(get_current_user)],
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(security)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    """Revoke the authenticated device's own refresh-token family."""
    with httpx.Client(timeout=_TIMEOUT) as client:
        result = client.post(
            f"{_auth_base(settings)}/logout", params={"scope": "local"},
            headers={"apikey": settings.supabase_anon_key, "Authorization": f"Bearer {credentials.credentials}"},
        )
    if result.status_code in (401, 403):
        raise HTTPException(401, "Session expired")
    if not result.is_success:
        raise HTTPException(502, "Sign-out service unavailable")
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post("/companion-refresh")
def refresh_companion_session(
    body: CompanionRefreshRequest,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Renew a companion session. The refresh token is the credential."""
    with httpx.Client(timeout=_TIMEOUT) as client:
        res = client.post(
            f"{_auth_base(settings)}/token",
            params={"grant_type": "refresh_token"},
            headers={"apikey": settings.supabase_anon_key},
            json={"refresh_token": body.refresh_token},
        )
    if res.status_code in (400, 401, 403):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired. Sign in again.")
    if res.status_code >= 400:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Sign-in service unavailable")
    return _session_payload(res.json())
