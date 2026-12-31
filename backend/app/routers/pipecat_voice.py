"""Pipecat WebSocket voice surface — flag-gated Phase 1 orchestration."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.websockets import WebSocketState

from app.auth.dependencies import require_current_voice_workspace
from app.auth.jwt_verify import decode_supabase_jwt
from app.auth.platform_admin import is_platform_admin
from app.billing.seat_context import assert_agent_voice_use, resolve_seat_context
from app.billing.service import get_supabase_client
from app.billing.voice_access import assert_voice_org_enabled
from app.config import get_settings
from app.connectors.constants import normalize_environment_name
from app.services.approval_expectation import bind_environment
from app.core.logging import get_logger
from app.services.org_membership import (
    list_member_org_ids,
    load_user_primary_org_id,
    pick_default_org_id,
)
from app.workflows.policy import ACCESS_REMOVED_MESSAGE

logger = get_logger(__name__)

router = APIRouter(prefix="/api/voice/pipecat", tags=["voice-pipecat"])


def _pipecat_available() -> bool:
    try:
        import pipecat  # noqa: F401

        return True
    except ImportError:
        return False


def _token_from_websocket(websocket: WebSocket) -> str:
    auth = (
        websocket.headers.get("authorization")
        or websocket.headers.get("Authorization")
        or ""
    )
    if auth.lower().startswith("bearer "):
        return auth.split(" ", 1)[1].strip()
    q = websocket.query_params
    return (q.get("access_token") or q.get("token") or "").strip()


def _ws_error(detail: Any) -> str:
    if isinstance(detail, dict):
        return str(detail.get("message") or detail.get("error") or detail)[:300]
    return str(detail)[:300]


def _resolve_session_access(
    settings: Any,
    *,
    user_id: str,
    requested_org: str,
    agent_id: str | None,
) -> dict[str, Any]:
    """Blocking org/seat/agent checks for one voice socket (run in a worker thread).

    Returns {"error", "error_class"} on refusal, else {"client", "org_id", "agent"}.
    """
    client = get_supabase_client(settings)
    try:
        member_org_ids = list_member_org_ids(client, user_id)
    except Exception:  # noqa: BLE001
        member_org_ids = None
    platform_admin = is_platform_admin(client, user_id)
    if member_org_ids is None and not platform_admin:
        # Not knowing is not a refusal: this one is retried, and doesn't claim access was removed.
        return {"error": "Voice couldn't check your workspace access. Try again.", "error_class": "service_failure"}
    member_org_ids = member_org_ids or []
    if requested_org:
        if requested_org not in member_org_ids and not platform_admin:
            return {
                "error": ACCESS_REMOVED_MESSAGE,
                "error_class": "forbidden",
            }
        resolved_org = requested_org
    else:
        primary = load_user_primary_org_id(client, user_id)
        resolved_org = (
            pick_default_org_id(
                member_org_ids,
                primary_org_id=primary,
                requested_org_id=None,
            )
            or ""
        )
    if not resolved_org:
        return {"error": "Organization required", "error_class": "auth"}

    try:
        voice_settings = assert_voice_org_enabled(client, org_id=resolved_org) or {}
        seat = resolve_seat_context(client, org_id=resolved_org, user_id=user_id)
        assert_agent_voice_use(client, seat, org_id=resolved_org, agent_id=agent_id)
    except HTTPException as exc:
        return {"error": _ws_error(exc.detail), "error_class": "forbidden"}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)[:300], "error_class": "forbidden"}

    agent: dict[str, Any] | None = None
    if agent_id:
        try:
            rows = (
                client.table("agents")
                .select("id,name,voice_profile,department,model,trained_model_id,config")
                .eq("org_id", resolved_org)
                .eq("id", agent_id)
                .limit(1)
                .execute()
                .data
                or []
            )
            agent = rows[0] if rows else {"id": agent_id}
        except Exception:  # noqa: BLE001
            agent = {"id": agent_id}
    return {
        "client": client,
        "org_id": resolved_org,
        "agent": agent,
        "trial_quota_reserved": bool(voice_settings.get("trial_quota_reserved")),
    }


async def _run_in(environment_name: str, runner: Any, task: Any) -> None:
    """Everything the connection does belongs to the environment it was opened in."""
    with bind_environment(environment_name):
        await runner.run(task)


@router.websocket("/ws")
async def pipecat_voice_ws(
    websocket: WebSocket,
    agent_id: str | None = Query(default=None),
    conversation_id: str | None = Query(default=None),
    voice: str | None = Query(default=None),
    org_id: str | None = Query(default=None),
    opening: bool = Query(default=False),  # The person just opened Voice; a reconnect doesn't say this.
    environment: str | None = Query(default=None),  # The one picked in the app. A browser socket can't send it as a header.
) -> None:
    """Full-duplex Pipecat session: browser JSON/PCM ↔ Deepgram ↔ Cognitive ↔ ElevenLabs.

    Requires VOICE_PIPECAT_ENABLED=true. Governance stays inside GravitreCognitiveLLMService
    → execute_task_streaming(spoken_mode=True).
    """
    await websocket.accept()
    settings = get_settings()
    environment_name = normalize_environment_name(environment)
    if not bool(getattr(settings, "voice_pipecat_enabled", False)):
        await websocket.send_json(
            {
                "type": "error",
                "error": "VOICE_PIPECAT_ENABLED is false",
                "error_class": "not_enabled",
            }
        )
        await websocket.close(code=1008)
        return
    if not _pipecat_available():
        await websocket.send_json(
            {
                "type": "error",
                "error": "pipecat-ai not installed",
                "error_class": "not_configured",
            }
        )
        await websocket.close(code=1013)
        return

    token = _token_from_websocket(websocket)
    if not token:
        await websocket.send_json(
            {"type": "error", "error": "Missing bearer token", "error_class": "auth"}
        )
        await websocket.close(code=1008)
        return
    try:
        payload = decode_supabase_jwt(token, settings)
    except Exception:  # noqa: BLE001
        await websocket.send_json(
            {
                "type": "error",
                "error": "Invalid or expired token",
                "error_class": "auth",
            }
        )
        await websocket.close(code=1008)
        return

    user_id = str(payload.get("sub") or payload.get("id") or "").strip()
    if not user_id:
        await websocket.send_json(
            {"type": "error", "error": "Invalid token", "error_class": "auth"}
        )
        await websocket.close(code=1008)
        return

    requested_org = (org_id or websocket.headers.get("x-org-id") or "").strip()
    # Membership, seat and agent lookups are blocking Supabase calls. On the
    # event loop they stall audio pacing for every live voice session on this
    # worker while someone connects, so they run in a worker thread.
    access = await asyncio.to_thread(
        _resolve_session_access,
        settings,
        user_id=user_id,
        requested_org=requested_org,
        agent_id=agent_id,
    )
    if access.get("error"):
        await websocket.send_json(
            {
                "type": "error",
                "error": access["error"],
                "error_class": access["error_class"],
            }
        )
        await websocket.close(code=1008)
        return
    client = access["client"]
    resolved_org = str(access["org_id"])
    from app.billing.entitlement_service import PlanRequiredError, assert_org_can_start_work

    try:  # The billing block for pages doesn't see WebSockets.
        await asyncio.to_thread(assert_org_can_start_work, client, resolved_org)
    except PlanRequiredError as exc:
        await websocket.send_json({"type": "error", "error": str(exc.detail["message"]), "error_class": "plan_required"})
        await websocket.close(code=1008)
        return
    except Exception as exc:  # noqa: BLE001 - said out loud, not a dropped connection
        logger.warning("voice plan check failed org_id=%s error=%s", resolved_org, type(exc).__name__)
        await websocket.send_json({"type": "error", "error": "Voice couldn't start just now. Try again.", "error_class": "unavailable"})
        await websocket.close(code=1011)
        return
    agent: dict[str, Any] | None = access.get("agent")

    async def require_history_access() -> None:
        await require_current_voice_workspace(settings, user_id, resolved_org)

    keyterms: list[str] = []
    keyterm_meta: dict[str, Any] = {"keyterms_enabled": False}
    if bool(getattr(settings, "voice_keyterms_v1", False)):
        from app.services.connector_snapshot_cache import (
            list_connected_integrations_cached,
        )
        from app.services.pipecat_voice.voice_keyterm_service import (
            build_voice_keyterms,
        )

        org_name: str | None = None
        try:
            org_rows = (
                client.table("organizations")
                .select("name")
                .eq("id", resolved_org)
                .limit(1)
                .execute()
                .data
                or []
            )
            if org_rows:
                org_name = str(org_rows[0].get("name") or "").strip() or None
        except Exception:  # noqa: BLE001
            org_name = None
        try:
            connected = list_connected_integrations_cached(
                client, resolved_org, environment_name=environment_name, force_live=False
            )
        except Exception:  # noqa: BLE001
            connected = []
        keyterms, keyterm_meta = build_voice_keyterms(
            enabled=True,
            org_name=org_name,
            agent=agent,
            connected_integrations=connected,
            identity={"company_name": org_name} if org_name else None,
            max_terms=int(getattr(settings, "voice_keyterms_max", 50) or 50),
        )

    from pipecat.pipeline.runner import PipelineRunner

    from app.services.pipecat_voice.pipeline import build_pipecat_voice_task
    from app.services.pipecat_voice.stt_factory import (
        log_stt_fallback,
        resolve_pipecat_stt_fallback,
        resolve_pipecat_stt_provider,
    )

    primary = resolve_pipecat_stt_provider(settings)
    fallback_enabled = bool(
        getattr(settings, "voice_pipecat_stt_fallback_enabled", True)
    )
    fallback = resolve_pipecat_stt_fallback(settings)
    providers: list[tuple[str | None, str | None, str | None]] = [(primary, None, None)]
    if fallback_enabled and fallback != primary:
        providers.append((fallback, primary, "primary_pipeline_failed"))

    minted_conversation = False
    if not (conversation_id or "").strip():
        # Talk opened on a new chat. Give the session its conversation id now
        # (reported in session.ready, which the web client adopts) so the first
        # turn's pending approvals and offers have a row to live on; the row
        # itself is created at the first confirmed turn, never for an empty
        # session. Before this, turn 1 ran with no id and its task state was
        # silently dropped.
        import uuid

        conversation_id = str(uuid.uuid4())
        minted_conversation = True

    if conversation_id and not minted_conversation:
        # A stop marker left by an earlier socket on this conversation (barge-in
        # just before a reconnect, or Talk reopened within its 120 s TTL) would
        # make every turn on this socket return without answering.
        from app.services.chat_turn_cancel_service import clear_stop

        try:
            await asyncio.to_thread(
                clear_stop, resolved_org, conversation_id, settings=settings
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("pipecat_voice_stop_marker_clear_failed error=%s", exc)

    reporters: list[Any] = []
    try:
        last_exc: Exception | None = None
        for idx, (prov, fb_from, fb_reason) in enumerate(providers):
            try:
                if fb_from:
                    log_stt_fallback(
                        primary=fb_from, fallback=str(prov), reason=str(fb_reason)
                    )
                    if websocket.client_state == WebSocketState.CONNECTED:
                        try:
                            await websocket.send_json(
                                {
                                    "type": "stt_fallback",
                                    "primary": fb_from,
                                    "fallback": prov,
                                    "reason": fb_reason,
                                }
                            )
                        except Exception:  # noqa: BLE001
                            pass
                task, _meta = build_pipecat_voice_task(
                    websocket=websocket,
                    settings=settings,
                    org_id=resolved_org,
                    user_id=user_id,
                    agent=agent,
                    conversation_id=conversation_id,
                    require_history_access=require_history_access,
                    voice_key=voice,
                    stt_provider=prov,
                    stt_fallback_from=fb_from,
                    stt_fallback_reason=fb_reason,
                    keyterms=keyterms or None,
                    keyterm_meta=keyterm_meta,
                    say_opening=opening,
                    environment_name=environment_name,
                )
                reporter = getattr(task, "gravitre_interrupt_reporter", None)
                if reporter is not None:
                    reporters.append(reporter)
                runner = PipelineRunner(handle_sigint=False)
                if access.get("trial_quota_reserved"):
                    from app.billing.safety import reserve_trial_units

                    async def trial_lease():
                        while True:
                            await asyncio.sleep(60)
                            await asyncio.to_thread(
                                reserve_trial_units,
                                client,
                                settings,
                                resolved_org,
                                "voice_minutes",
                                1,
                            )

                    pipeline = asyncio.create_task(_run_in(environment_name, runner, task))
                    lease = asyncio.create_task(trial_lease())
                    try:
                        done, _ = await asyncio.wait(
                            {pipeline, lease}, return_when=asyncio.FIRST_COMPLETED
                        )
                        for completed in done:
                            await completed
                    finally:
                        for running in (pipeline, lease):
                            if not running.done():
                                running.cancel()
                        await asyncio.gather(pipeline, lease, return_exceptions=True)
                else:
                    await _run_in(environment_name, runner, task)
                last_exc = None
                break
            except HTTPException:
                if websocket.client_state == WebSocketState.CONNECTED:
                    await websocket.send_json(
                        {
                            "type": "error",
                            "error": "Trial voice allowance exhausted or unavailable",
                            "error_class": "billing",
                        }
                    )
                    await websocket.close(code=1008)
                break
            except WebSocketDisconnect:
                raise
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.exception(
                    "pipecat_voice_ws_failed attempt=%s stt=%s error=%s",
                    idx,
                    prov,
                    exc,
                )
                if idx + 1 >= len(providers):
                    break
                # Only retry fallback while the socket is still usable.
                if websocket.client_state != WebSocketState.CONNECTED:
                    break
        if last_exc is not None and websocket.client_state == WebSocketState.CONNECTED:
            try:
                await websocket.send_json(
                    {
                        "type": "error",
                        "error": str(last_exc)[:400],
                        "error_class": "service_failure",
                    }
                )
            except Exception:  # noqa: BLE001
                pass
    except WebSocketDisconnect:
        logger.info("pipecat_voice_ws_disconnected org_id=%s", resolved_org)
    finally:
        for reporter in reporters:
            try:
                await reporter.release_stop_marker()
            except Exception as exc:  # noqa: BLE001
                logger.warning("pipecat_voice_stop_marker_release_failed error=%s", exc)
            session = getattr(reporter, "voice_session", None)
            if session is not None:
                from app.services.pipecat_voice.voice_connection_recovery import (
                    release_conversation,
                )

                release_conversation(
                    resolved_org,
                    reporter.conversation_id or conversation_id,
                    getattr(session, "connection_token", None),
                )
        if websocket.client_state == WebSocketState.CONNECTED:
            try:
                await websocket.close()
            except Exception:  # noqa: BLE001
                pass
