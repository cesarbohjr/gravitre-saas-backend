"""BE-00: Auth and org context. Supabase Auth (email + magic link); org from DB (single-org-per-user)."""
import asyncio
import functools
import time
from typing import Annotated
from weakref import WeakKeyDictionary

import jwt
from fastapi import Depends, HTTPException, Header, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from supabase import Client

from app.auth.jwt_verify import decode_supabase_jwt
from app.connectors.constants import normalize_environment_name
from app.auth.platform_admin import (
    can_trigger_knowledge_sync,
    is_org_admin_role,
    is_org_member_role,
    is_platform_admin,
)
from app.auth.org_role_permissions import CAPABILITY_KEYS, capability_denied_detail, has_capability
from app.config import Settings, get_settings
from app.core.logging import get_logger, org_id_ctx, user_id_ctx
from app.core.pages_only import ChangeRefused, pages_only

security = HTTPBearer(auto_error=False)
logger = get_logger(__name__)

# key -> Client, lazy singleton per (url, service_role_key) pair.
#
# Perf fix (2026-09-07): every dependency in this module previously called
# `create_client(...)` fresh on every single request (confirmed: 4 separate
# call sites — get_org_context, require_admin, require_org_member,
# require_platform_admin — each constructing a brand-new httpx-backed
# Supabase client, with its own connection pool, per call, with zero
# connection reuse across requests). Reusing one client per (url, key) pair
# is safe: supabase-py's sync Client wraps httpx.Client, which is documented
# as thread-safe for concurrent use, and the credentials/URL are static for
# the life of the process. Same pattern as the AsyncAnthropic client-reuse
# fix in app/services/providers/anthropic_adapter.py.
_service_client_cache: dict[tuple[str, str], Client] = {}


def _get_cached_service_client(settings: Settings) -> Client:
    # Local (not module-level) import deliberately preserved: tests patch
    # `supabase.create_client` directly (`patch("supabase.create_client", ...)`)
    # and rely on that attribute lookup happening at call time, not at this
    # module's import time — an eager top-level `from supabase import
    # create_client` would bind the *original* function before any patch
    # applies and silently defeat those tests. Because the result is cached
    # below, this import (and the real `create_client` call) still only
    # happens once per (url, key) pair in production.
    from supabase import create_client

    key = (settings.supabase_url, settings.supabase_service_role_key)
    client = _service_client_cache.get(key)
    if client is None:
        if getattr(create_client, "__module__", "").startswith("supabase"):
            from app.core.db import shared_http_options

            client = create_client(*key, options=shared_http_options())
        else:
            client = create_client(*key)
        _service_client_cache[key] = client
    return client


def clear_cached_service_client() -> None:
    """Test-only escape hatch so patched `create_client` mocks aren't stuck cached."""
    _service_client_cache.clear()


# 401 reason categories for logging (never log raw tokens)
REASON_MISSING_TOKEN = "missing_token"
REASON_INVALID_SIGNATURE = "invalid_signature"
REASON_EXPIRED = "expired"
REASON_INVALID_CLAIMS = "invalid_claims"


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Strict auth only: validate Supabase JWT (iss, aud, leeway). Raises 401 if missing or invalid."""
    if not credentials:
        logger.warning("401 auth_failure reason=%s", REASON_MISSING_TOKEN)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authorization header",
        )
    token = credentials.credentials
    if not token:
        logger.warning("401 auth_failure reason=%s", REASON_MISSING_TOKEN)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token",
        )

    try:
        payload = decode_supabase_jwt(token, settings)
    except jwt.ExpiredSignatureError:
        logger.warning("401 auth_failure reason=%s", REASON_EXPIRED)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    except jwt.InvalidSignatureError:
        logger.warning("401 auth_failure reason=%s", REASON_INVALID_SIGNATURE)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    except jwt.InvalidAudienceError:
        logger.warning("401 auth_failure reason=%s", REASON_INVALID_CLAIMS)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    except jwt.InvalidIssuerError:
        logger.warning("401 auth_failure reason=%s", REASON_INVALID_CLAIMS)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    except jwt.PyJWTError:
        logger.warning("401 auth_failure reason=%s", REASON_INVALID_CLAIMS)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )

    user_id = payload.get("sub")
    if not user_id:
        logger.warning("401 auth_failure reason=%s", REASON_INVALID_CLAIMS)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        )

    user_id_ctx.set(user_id)

    return {
        "user_id": user_id,
        "email": payload.get("email") or None,
        "expires_at": payload["exp"] + settings.supabase_jwt_leeway_seconds if payload.get("exp") else None,  # As sign-in itself counts it.
    }


class _OrgContextForbidden(Exception):
    """Internal signal: the singleflight-shared resolution determined 403.

    Raised (never HTTPException) inside `_resolve_org_context_live` — see
    that function's docstring for why HTTPException must not cross the
    singleflight boundary directly.
    """


class _OrgContextUnavailable(Exception):
    """Membership lookup failed transiently — must not be cached as Forbidden.

    Treating lookup errors as empty membership previously caused false
    "Not a member of the requested organization" 403s (and a 20s forbidden
    cache), which blanked /intelligence even when the user was a member.
    """


async def _resolve_org_context_live(
    settings: Settings,
    user_id: str,
    requested_org_id: str,
    email: str | None,
    *,
    allow_delegated: bool = True,
) -> str | None:
    """Do the real (network) org-context resolution — no caching, no contextvars.

    Perf fix (2026-09-07): the two independent membership lookups
    (`is_platform_admin`, `list_member_org_ids`) now run concurrently via
    `asyncio.to_thread` instead of sequentially and synchronously on the
    event loop — this alone halves the cold/cache-miss latency and, more
    importantly, stops this call from blocking *other* concurrent requests
    on the same worker for its full network round-trip duration.

    Deliberately does NOT set `org_id_ctx` — this function's result may be
    shared across several concurrent callers via `resolve_singleflight`
    (each running in its own asyncio Task with its own copied contextvar
    context), so only the caller (`get_org_context` itself, once per real
    request) may safely set that contextvar. Raises `_OrgContextForbidden`
    (not `HTTPException`) for the 403 case for the same reason: a shared
    singleflight task's exception is re-raised as-is to every awaiting
    caller, and `get_org_context` translates it back to a real
    `HTTPException(403)` for each of its own individual callers.
    """
    from app.services.org_membership import (
        ensure_user_workspace,
        list_member_org_ids,
        load_user_primary_org_id,
        pick_default_org_id,
    )

    client = _get_cached_service_client(settings)

    platform_admin_task = asyncio.to_thread(is_platform_admin, client, user_id)
    member_org_ids_task = asyncio.to_thread(list_member_org_ids, client, user_id)
    platform_admin, member_org_ids_result = await asyncio.gather(
        platform_admin_task,
        member_org_ids_task,
        return_exceptions=True,
    )
    if isinstance(platform_admin, Exception):
        logger.warning("platform_admin_lookup_failed user_id=%s error=%s", user_id, str(platform_admin))
        platform_admin = False
    if isinstance(member_org_ids_result, Exception):
        logger.warning("org_lookup_failed user_id=%s error=%s", user_id, str(member_org_ids_result))
        # Never treat a failed membership query as "not a member" — that false
        # 403 was cached for TTL and blanked org-scoped product surfaces.
        if requested_org_id and not platform_admin:
            raise _OrgContextUnavailable() from member_org_ids_result
        member_org_ids: list[str] = []
    else:
        member_org_ids = member_org_ids_result

    if requested_org_id:
        if requested_org_id in member_org_ids or platform_admin:
            return requested_org_id
        if allow_delegated and bool(getattr(settings, "msp_parent_org_enabled", False)):
            from app.services.msp_org_context import msp_parent_grants_access

            if msp_parent_grants_access(
                client,
                user_id=user_id,
                requested_org_id=requested_org_id,
                member_org_ids=member_org_ids,
            ):
                return requested_org_id
        # Fail loud — never silently substitute the caller's default org.
        # Shared path: every require_org_member / get_org_context caller benefits.
        logger.warning(
            "org_context_requested_not_member user_id=%s org_id=%s",
            user_id,
            requested_org_id,
        )
        raise _OrgContextForbidden()

    if member_org_ids:
        primary_org_id = await asyncio.to_thread(load_user_primary_org_id, client, user_id)
        org_id = pick_default_org_id(
            member_org_ids,
            primary_org_id=primary_org_id,
            requested_org_id=None,
        )
        if org_id:
            if len(member_org_ids) > 1:
                logger.info(
                    "org_context_multi_org_default user_id=%s org_id=%s membership_count=%s",
                    user_id,
                    org_id,
                    len(member_org_ids),
                )
            return org_id

    if pages_only():  # Making their workspace is for the main server, and "none" mustn't be remembered here.
        raise ChangeRefused("This process makes no workspace")
    org_id = await asyncio.to_thread(ensure_user_workspace, client, user_id, email=email)
    if org_id:
        return org_id

    logger.warning("org_membership_missing user_id=%s", user_id)
    return None


CHECK_WITHIN_S = 10
_asking: dict[tuple[int, str, str], "asyncio.Future[str | None]"] = {}
_checks: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()


def _few_at_once() -> asyncio.Semaphore:
    """Once this process is back in touch, every open connection asks at the same moment. Pages use the same threads and go on."""
    return _checks.setdefault(asyncio.get_running_loop(), asyncio.Semaphore(2))


async def still_belongs(settings: Settings, user_id: str, org_id: str) -> bool:
    """For a connection that stays open: may this person still enter? No, if that can't be found out. Never makes a workspace."""
    from app.auth.org_context_cache import get_cached_org_context, org_context_epoch, set_cached_org_context

    known = get_cached_org_context(user_id, org_id)
    if known is not None:
        return known == (org_id, False)
    epoch = org_context_epoch()

    async def ask() -> str | None:
        async with _few_at_once():
            return await asyncio.wait_for(_resolve_org_context_live(settings, user_id, org_id, None), CHECK_WITHIN_S)
    # A person's devices share one lookup, but never one from before the last change. It isn't any one device's to cancel.
    key = (epoch, user_id, org_id)
    shared = _asking.get(key)
    if shared is None:
        shared = _asking[key] = asyncio.ensure_future(ask())
        shared.add_done_callback(lambda done: (_asking.pop(key, None), done.cancelled() or done.exception()))
    try:
        found = await asyncio.shield(shared)
    except _OrgContextForbidden:
        set_cached_org_context(user_id, org_id, org_id=None, forbidden=True, epoch=epoch)
        return False
    except (_OrgContextUnavailable, asyncio.TimeoutError):
        return False
    set_cached_org_context(user_id, org_id, org_id=found, forbidden=False, epoch=epoch)
    return found == org_id


async def require_current_voice_workspace(settings: Settings, user_id: str, org_id: str) -> None:
    """Recheck the fixed workspace of a Voice session that already passed seat and agent admission."""
    if not org_id or not user_id:
        raise _OrgContextForbidden()
    resolved = await _resolve_org_context_live(settings, user_id, org_id, None, allow_delegated=False)
    if resolved != org_id:
        raise _OrgContextForbidden()


async def get_org_context(
    request: Request,
    current_user: Annotated[dict, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> str | None:
    """Resolve org_id from membership rows, optional x-org-id header, or auto-provision.

    Multi-org users are supported (STA-72). When several memberships exist and no
    valid org is requested, the user's primary org (public.users.org_id) or first
    non-demo membership is used. Authenticated users without any membership get a
    personal workspace auto-created so AI chat and core flows remain usable.

    Perf/regression fix (2026-09-07): this dependency resolves on nearly every
    authenticated request, including the voice legacy path's high-frequency
    `/turn-taking/event` endpoint. It previously did two sequential, blocking
    Supabase network calls inline in this `async def` with no `await` —
    confirmed live to serialize a burst of 15 concurrent turn-taking calls
    into a uniform ~2.5s each (see `org_context_cache.py`'s module docstring
    for the full, live-measured evidence). This now checks a short-TTL cache
    first (near-zero cost on a hit — the common case for repeat calls within
    one active voice utterance, which all share the same user_id +
    x-org-id), and de-duplicates concurrent cache-misses via singleflight so
    a cold burst triggers exactly one real resolution, not N.
    """
    from app.auth.org_context_cache import (
        get_cached_org_context,
        org_context_epoch,
        resolve_singleflight,
        set_cached_org_context,
    )

    started_at = time.perf_counter()
    user_id = current_user["user_id"]
    requested_org_id = (request.headers.get("x-org-id") or request.query_params.get("org_id") or "").strip()

    cached = get_cached_org_context(user_id, requested_org_id)
    if cached is not None:
        cached_org_id, forbidden = cached
        # Standing latency visibility (2026-09-07): the pre-fix regression had
        # NO instrumentation at all on this dependency — the only evidence of
        # its cost was a browser-side network trace + an ad-hoc live probe.
        # This closes that gap permanently so a future regression here shows
        # up in logs/metrics before a user has to report it.
        logger.info(
            "org_context_resolved user_id=%s cache=hit forbidden=%s elapsed_ms=%s",
            user_id,
            forbidden,
            int((time.perf_counter() - started_at) * 1000),
        )
        if forbidden:
            org_id_ctx.set("")
            logger.warning(
                "org_context_requested_not_member user_id=%s org_id=%s cache=hit",
                user_id,
                requested_org_id,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not a member of the requested organization",
            )
        org_id_ctx.set(cached_org_id or "")
        return cached_org_id

    singleflight_key = f"{user_id}:{requested_org_id}"
    epoch = org_context_epoch()

    async def _factory() -> str | None:
        return await _resolve_org_context_live(
            settings, user_id, requested_org_id, current_user.get("email")
        )

    try:
        org_id = await resolve_singleflight(singleflight_key, _factory)
    except _OrgContextUnavailable:
        org_id_ctx.set("")
        logger.warning(
            "org_context_membership_unavailable user_id=%s org_id=%s elapsed_ms=%s",
            user_id,
            requested_org_id,
            int((time.perf_counter() - started_at) * 1000),
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Organization membership temporarily unavailable — retry shortly",
        )
    except _OrgContextForbidden:
        set_cached_org_context(user_id, requested_org_id, org_id=None, forbidden=True, epoch=epoch)
        org_id_ctx.set("")
        logger.info(
            "org_context_resolved user_id=%s cache=miss forbidden=True elapsed_ms=%s",
            user_id,
            int((time.perf_counter() - started_at) * 1000),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not a member of the requested organization",
        )

    set_cached_org_context(user_id, requested_org_id, org_id=org_id, forbidden=False, epoch=epoch)
    org_id_ctx.set(org_id or "")
    logger.info(
        "org_context_resolved user_id=%s cache=miss forbidden=False elapsed_ms=%s",
        user_id,
        int((time.perf_counter() - started_at) * 1000),
    )
    return org_id


# The 403 detail of the membership dependencies; routes may map it to their own shape.
NOT_A_MEMBER_OF_ORG = "Not a member of this organization"


def _standing(client: Client, org_id: str, user_id: str) -> tuple[bool, list[dict]]:
    """(platform admin, membership rows), asked fresh each time. Two database reads: call it on a worker thread."""
    if is_platform_admin(client, user_id):
        return True, []
    found = (
        client.table("organization_members")
        .select("role")
        .eq("org_id", org_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    return False, found.data or []


def may_change_shared_agents(client: Client, org_id: str, user_id: str) -> bool:
    """An owner or admin, asked fresh. For server code that writes a shared agent for someone outside a require_admin route."""
    platform_admin, rows = _standing(client, org_id, user_id)
    return platform_admin or bool(rows and is_org_admin_role(str(rows[0].get("role") or "").strip().lower()))


async def require_admin(
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> tuple[dict, str]:
    """Require org + admin role. Returns (user, org_id). Raises 403 if not admin."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = _get_cached_service_client(settings)
    platform_admin, rows = await asyncio.to_thread(_standing, client, org_id, current_user["user_id"])
    if platform_admin:
        return current_user, org_id
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=NOT_A_MEMBER_OF_ORG,
        )
    role = (rows[0].get("role") or "").strip().lower()
    if not is_org_admin_role(role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role required",
        )
    return current_user, org_id


async def require_org_member(
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> tuple[dict, str, str]:
    """Require org membership. Returns (user, org_id, role). Raises 403 if not a member."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = _get_cached_service_client(settings)
    platform_admin, rows = await asyncio.to_thread(_standing, client, org_id, current_user["user_id"])
    if platform_admin:
        return current_user, org_id, "admin"
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=NOT_A_MEMBER_OF_ORG,
        )
    role = (rows[0].get("role") or "member").strip().lower()
    if not is_org_member_role(role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=NOT_A_MEMBER_OF_ORG,
        )
    return current_user, org_id, role


@functools.cache
def require_capability(capability: str):
    """Dependency factory: org member whose role holds ``capability`` in this workspace.

    Roles and their capabilities are edited in Trust & Safety > Role permissions
    (organizations.settings["role_permissions"]). Owners, admins and platform
    admins always pass. Returns (user, org_id) like ``require_admin``. Cached, so
    ``require_capability(key)`` is one dependency per key (tests can override it).
    """
    if capability not in CAPABILITY_KEYS:
        raise ValueError(f"Unknown capability: {capability}")

    async def _require_capability(
        current_user: Annotated[dict, Depends(get_current_user)],
        org_id: Annotated[str | None, Depends(get_org_context)],
        settings: Annotated[Settings, Depends(get_settings)],
    ) -> tuple[dict, str]:
        if org_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Organization context required",
            )
        client = _get_cached_service_client(settings)
        platform_admin, rows = await asyncio.to_thread(_standing, client, org_id, current_user["user_id"])
        if platform_admin:
            return current_user, org_id
        if not rows:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=NOT_A_MEMBER_OF_ORG,
            )
        role = (rows[0].get("role") or "member").strip().lower()
        if is_org_admin_role(role):
            return current_user, org_id
        if not is_org_member_role(role) or not await asyncio.to_thread(
            has_capability, client, org_id, role, capability
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=capability_denied_detail(capability),
            )
        return current_user, org_id

    _require_capability.__name__ = f"require_capability_{capability}"
    return _require_capability


async def require_platform_admin(
    current_user: Annotated[dict, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Require platform (Gravitre) admin. Returns user dict."""
    client = _get_cached_service_client(settings)
    if not await asyncio.to_thread(is_platform_admin, client, current_user["user_id"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform admin required",
        )
    return current_user



async def get_environment_context(
    x_environment: Annotated[str | None, Header()] = None,
) -> str:
    """Optional environment selector; defaults to 'production'."""
    return normalize_environment_name(x_environment)


def _user_can_use_department(client: Client, org_id: str, user_id: str, department: str) -> bool:
    """Org owners/admins, the department's admin, or its members may scope to it."""
    role_rows = (
        client.table("organization_members")
        .select("role")
        .eq("org_id", org_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    if not role_rows or not is_org_member_role(role_rows[0].get("role")):
        return False
    if is_org_admin_role(role_rows[0].get("role")):
        return True
    needle = department.strip().lower()
    departments = [
        row
        for row in (
            client.table("departments")
            .select("id, name, department_admin_id")
            .eq("org_id", org_id)
            .execute()
            .data
            or []
        )
        if str(row.get("name") or "").strip().lower() == needle
    ]
    if not departments:
        return False
    if any(str(row.get("department_admin_id") or "") == user_id for row in departments):
        return True
    member_rows = (
        client.table("department_members")
        .select("department_id")
        .eq("user_id", user_id)
        .in_("department_id", [str(row["id"]) for row in departments])
        .limit(1)
        .execute()
        .data
        or []
    )
    return bool(member_rows)


async def get_department_context(
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    x_department: Annotated[str | None, Header()] = None,
) -> str | None:
    """Optional department scope for cowork desk / Lite filtering.

    The header is a request, not a grant: it is honoured only for a caller who
    belongs to that department in the active org (member, department admin, or
    org owner/admin). Otherwise it is ignored (None), so callers fall back to the
    user's own department instead of failing the page.
    """
    raw = (x_department or "").strip()
    if not raw or raw.lower() in {"all", "any", "*"}:
        return None
    department = raw[:120]
    user_id = str(current_user.get("user_id") or "")
    if not org_id or not user_id:
        return None
    client = _get_cached_service_client(settings)
    try:
        allowed = await asyncio.to_thread(_user_can_use_department, client, org_id, user_id, department)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "department_context_check_failed user_id=%s org_id=%s error=%s", user_id, org_id, exc
        )
        allowed = False
    if not allowed:
        logger.info(
            "department_header_ignored user_id=%s org_id=%s department=%s", user_id, org_id, department
        )
        return None
    return department


def set_request_auth_context(user_id: str | None, org_id: str | None) -> None:
    """Set auth context for logging (middleware)."""
    if user_id:
        user_id_ctx.set(user_id)
    if org_id:
        org_id_ctx.set(org_id)
