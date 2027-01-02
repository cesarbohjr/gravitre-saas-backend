"""Unified durable notification emission for bell, inbox, and email channels."""
from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from app.core.safe_dict import safe_normalize_stored_dict

logger = logging.getLogger(__name__)


def _is_uuid(value: Any) -> bool:
    """True when value is a real UUID — notifications.entity_id is uuid-typed."""
    text = str(value or "").strip()
    if not text:
        return False
    try:
        uuid.UUID(text)
        return True
    except (TypeError, ValueError):
        return False

NotificationEventType = Literal[
    "run_completed",
    "run_failed",
    "run_cancelled",
    "approval_needed",
    "assignment_changed",
    "scheduled_run_completed",
    "scheduled_run_failed",
    "task_completed",
    "agent_created",
    "workflow_created",
    "run_started",
    "system",
]

CANONICAL_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "run_completed",
        "run_failed",
        "run_cancelled",
        "approval_needed",
        "assignment_changed",
        "scheduled_run_completed",
        "scheduled_run_failed",
        "task_completed",
        "source_attention",
        "goal_behind_pace",
        "sales_down",
        "briefing_ready",
        "weekly_summary",
        "agent_created",
        "workflow_created",
        "run_started",
        "system",
        "mention",
        "team_invite",
        "assignment_created",
    }
)

_EVENT_TYPE_ALIASES: dict[str, str] = {
    "assignment_created": "assignment_changed",
    "approval_delegated": "approval_needed",  # To the person it was handed to, it is one waiting for them.
    # Agent lifecycle aliases → canonical Module A / bell types
    "agent_started": "run_started",
    "agent_discovery": "task_completed",
    "agent_task_completed": "task_completed",
}

_ACTIVITY_STATUS_BY_EVENT: dict[str, str] = {
    "run_verification_inconclusive": "verification_inconclusive",
    "run_flagged_for_review": "flagged_for_review",
    "run_cancelled": "cancelled",
}

_AGENT_ACTIVITY_ENTITY_TYPES = frozenset(
    {"agent", "agent_job", "workflow_run", "operator"}
)


def normalize_event_type(event_type: str) -> str:
    normalized = str(event_type or "system").strip() or "system"
    return _EVENT_TYPE_ALIASES.get(normalized, normalized)


def _resolve_entity_ref(entity_ref: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize refs for the notifications table.

    ``notifications.entity_id`` is uuid. Vendor ids (HubSpot list_id ``\"19\"``,
    Apollo contact ints, etc.) must never be written there — keep them as
    ``external_entity_id`` / activity metadata instead.
    """
    ref = dict(entity_ref or {})
    result_url = ref.get("result_url") or ref.get("url")
    if result_url is not None:
        ref["result_url"] = str(result_url)

    raw_entity_id = ref.get("entity_id")
    if raw_entity_id is not None and not _is_uuid(raw_entity_id):
        vendor = str(raw_entity_id).strip()
        if vendor:
            ref["external_entity_id"] = str(ref.get("external_entity_id") or vendor)
            activity = safe_normalize_stored_dict(ref, key="activity_metadata")
            activity.setdefault("external_entity_id", vendor)
            ref["activity_metadata"] = activity
        ref.pop("entity_id", None)
    elif raw_entity_id is not None:
        ref["entity_id"] = str(raw_entity_id).strip()
    return ref


# Preference-only events stored under an existing notifications.type value, so
# no constraint change is needed; channel routing still uses the event name.
_ROW_TYPES: dict[str, str] = {
    "source_attention": "system", "weekly_summary": "system", "goal_behind_pace": "system", "sales_down": "system", "briefing_ready": "system",
    # The table refuses these names, so nobody was told that a run was cancelled, needs a look or isn't confirmed yet.
    "run_cancelled": "system", "run_flagged_for_review": "system", "run_verification_inconclusive": "system",
}


def _insert_notification_row(
    client: Any,
    *,
    org_id: str,
    user_id: str,
    event_type: str,
    title: str,
    body: str,
    entity_ref: dict[str, Any],
    delivery_id: str | None = None,
    late_since: str | None = None,
) -> tuple[str | None, bool]:
    entity_id = entity_ref.get("entity_id")
    if entity_id is not None and not _is_uuid(entity_id):
        # Defense in depth — never send non-UUID to the uuid column.
        entity_id = None
    row = {
        "org_id": org_id,
        "user_id": user_id,
        "type": _ROW_TYPES.get(event_type, event_type),
        "title": title[:200],
        "body": body[:2000],
        "url": entity_ref.get("result_url"),
        "entity_type": entity_ref.get("entity_type"),
        "entity_id": entity_id,
        "is_read": False,
        "is_archived": False,
        **({"is_read": event_type != "run_failed", "created_at": late_since} if late_since else {}),
    }
    try:
        if delivery_id:
            from app.core.durable_insert import insert_once
            row["id"] = delivery_id
            acknowledged, created = insert_once(client, "notifications", row,
                identity=("org_id", "user_id", "type", "entity_type", "entity_id"))
            return (delivery_id if acknowledged else None), created
        response = client.table("notifications").insert(row).execute()
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "notification insert failed org_id=%s user_id=%s event_type=%s: %s",
            org_id,
            user_id,
            event_type,
            exc,
        )
        return None, False
    if response.data and isinstance(response.data, list) and response.data:
        return (str(response.data[0].get("id") or "") or None), True
    return None, False


def _record_connector_activity(
    client: Any,
    *,
    org_id: str,
    user_id: str,
    event_type: str,
    title: str,
    body: str,
    entity_ref: dict[str, Any],
    notification_id: str | None,
) -> None:
    entity_type = str(entity_ref.get("entity_type") or "").strip().lower()
    if entity_type == "connector":
        source = "connector_write"
    elif entity_type in _AGENT_ACTIVITY_ENTITY_TYPES:
        source = "agent"
    else:
        return
    from app.services.activity_feed_service import record_activity_event

    if event_type in {"run_failed", "scheduled_run_failed"}:
        status = "failed"
    elif event_type in _ACTIVITY_STATUS_BY_EVENT:
        # A run that did not establish success is never shown as completed (C04 c3).
        status = _ACTIVITY_STATUS_BY_EVENT[event_type]
    elif event_type in {"run_started", "approval_needed"}:
        status = "running" if event_type == "run_started" else "pending"
    else:
        status = "completed"
    metadata = safe_normalize_stored_dict(entity_ref, key="activity_metadata")
    if notification_id:
        metadata["notification_id"] = notification_id
    record_activity_event(
        client,
        org_id=org_id,
        user_id=user_id,
        source=source,
        event_type=event_type,
        title=title,
        body=body,
        status=status,
        entity_type=entity_type,
        entity_id=str(entity_ref.get("entity_id") or "") or None,
        url=entity_ref.get("result_url"),
        integration=str(entity_ref.get("integration") or "") or None,
        metadata=metadata,
    )


def _publish_live_notification(
    *,
    org_id: str,
    user_id: str,
    notification_id: str,
    event_type: str,
) -> None:
    from app.services.notification_live_bus import tell

    tell(org_id, user_id, notification_id, "new", event_type)


def _is_old_news(happened_at: str | None) -> bool:
    try:
        at = datetime.fromisoformat(str(happened_at).replace("Z", "+00:00"))
    except ValueError:
        return False
    return datetime.now(UTC) - (at if at.tzinfo else at.replace(tzinfo=UTC)) > timedelta(days=1)


def _still_belongs(client: Any, org_id: str, user_id: str) -> bool:
    """Who may enter the workspace, as at sign-in. If that can't be read, nothing is sent outside."""
    from app.auth.platform_admin import is_platform_admin
    from app.services.org_membership import list_member_org_ids

    try:
        return str(org_id) in list_member_org_ids(client, user_id) or is_platform_admin(client, user_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("membership not read before sending outside: %s", type(exc).__name__)
        return False


def emit_notification(
    client: Any,
    *,
    org_id: str,
    user_id: str,
    event_type: str,
    title: str,
    body: str,
    entity_ref: dict[str, Any] | None = None,
    channel_hints: dict[str, bool] | None = None,
    email_context: dict[str, Any] | None = None,
    delivery_id: str | None = None,
    happened_at: str | None = None,
) -> str | None:
    """Persist a notification durably, then optionally trigger ephemeral channels.

    What happened over a day ago is kept in the history under its own date and announced nowhere; only a failure is left unread.
    """
    if not org_id or not user_id:
        return None
    late_since = happened_at if _is_old_news(happened_at) else None

    hints = dict(channel_hints or {})
    canonical_type = normalize_event_type(event_type)
    ref = _resolve_entity_ref(entity_ref)

    notification_id, created = _insert_notification_row(
        client,
        org_id=org_id,
        user_id=user_id,
        event_type=canonical_type,
        title=title,
        body=body,
        entity_ref=ref, delivery_id=delivery_id, late_since=late_since,
    )
    if notification_id is None:
        return None
    if not created or late_since:
        # Core inbox effect exists. Do not repeat best-effort external channels.
        return notification_id

    from app.core.asked_once import asked_once
    from app.services.notification_preference_service import channel_enabled, held_by_quiet_hours

    with asked_once():  # One look at what this person chose, for every channel.
        bell_allowed = channel_enabled(client, org_id, user_id, canonical_type, "bell")
        email_allowed = bool(hints.get("email")) and channel_enabled(client, org_id, user_id, canonical_type, "email")
        slack_allowed = hints.get("slack", True) and channel_enabled(client, org_id, user_id, canonical_type, "slack")
    # Quiet hours (Settings > Notifications) skip email and Slack, never the
    # inbox row above, and never urgent approvals.
    if (email_allowed or slack_allowed) and held_by_quiet_hours(
        client, org_id, user_id, canonical_type, "email"
    ):
        logger.info(
            "quiet hours: email and slack skipped notification_id=%s event_type=%s",
            notification_id,
            canonical_type,
        )
        email_allowed = False
        slack_allowed = False

    # A run can end after the person who started it was removed. The inbox asks who may enter; email and Slack must too.
    if ((slack_allowed and hints.get("slack", True)) or (email_allowed and hints.get("email"))) and not _still_belongs(client, org_id, user_id):
        logger.info("email and slack skipped, not a member notification_id=%s", notification_id)
        email_allowed = slack_allowed = False

    # Slack is opt-in per event in Settings > Notifications; it never sends
    # unless the person switched it on, so no caller hint is needed.
    if slack_allowed and hints.get("slack", True):
        _send_slack_dm_if_configured(
            client,
            org_id=org_id,
            user_id=user_id,
            title=title,
            body=body,
            entity_ref=ref,
        )

    if hints.get("email") and email_allowed:
        _send_email_if_configured(
            client,
            org_id=org_id,
            user_id=user_id,
            event_type=canonical_type,
            title=title,
            body=body,
            entity_ref=ref,
            email_context=email_context,
        )

    if hints.get("bell", True) and not bell_allowed:
        logger.debug(
            "bell channel disabled by preference notification_id=%s event_type=%s",
            notification_id,
            canonical_type,
        )

    if hints.get("bell", True) and bell_allowed:
        _publish_live_notification(
            org_id=org_id,
            user_id=user_id,
            notification_id=notification_id,
            event_type=canonical_type,
        )

    _record_connector_activity(
        client,
        org_id=org_id,
        user_id=user_id,
        event_type=canonical_type,
        title=title,
        body=body,
        entity_ref=ref,
        notification_id=notification_id,
    )

    return notification_id


def _send_slack_dm_if_configured(
    client: Any,
    *,
    org_id: str,
    user_id: str,
    title: str,
    body: str,
    entity_ref: dict[str, Any],
) -> bool:
    """DM the person from the workspace's Slack app. Best effort, never raises."""
    try:
        from app.config import get_settings
        from app.connectors.connector_tool_auth import resolve_slack_bot_token
        from app.connectors.repository import get_connector_by_type
        from app.connectors.slack import send_slack_message, slack_api_call
        from app.services.notification_email_service import _app_base_url, resolve_user_email

        settings = get_settings()
        if settings.disable_connectors:
            return False
        email = resolve_user_email(client, org_id, user_id)
        if not email:
            # organization_members ids are auth UIDs; public.users links them via auth_user_id.
            rows = (
                client.table("users").select("email").eq("auth_user_id", user_id).limit(1).execute().data
                or []
            )
            email = str((rows[0] if rows else {}).get("email") or "").strip()
        if not email:
            return False
        conn = get_connector_by_type(client, org_id, "slack")
        if not conn:
            return False
        token = resolve_slack_bot_token(client, org_id, str(conn["id"]), settings)
        if not token:
            return False
        member = slack_api_call(token, "users.lookupByEmail", params={"email": email})
        slack_user_id = str(((member or {}).get("user") or {}).get("id") or "")
        if not slack_user_id:
            return False
        text = f"*{title}*\n{body}".strip()
        url = str(entity_ref.get("result_url") or "")
        if url:
            if url.startswith("/"):
                url = f"{_app_base_url(settings)}{url}"
            text = f"{text}\n<{url}|Open in Gravitre>"
        send_slack_message(token, slack_user_id, text)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.info("slack notification skipped org_id=%s user_id=%s: %s", org_id, user_id, exc)
        return False


def _send_email_if_configured(
    client: Any,
    *,
    org_id: str,
    user_id: str,
    event_type: str,
    title: str,
    body: str,
    entity_ref: dict[str, Any],
    email_context: dict[str, Any] | None = None,
) -> None:
    try:
        from app.config import get_settings
        from app.services.notification_email_service import (
            email_notifications_enabled,
            send_assignment_completion_email,
            send_marketplace_install_email,
            send_swarm_completion_email,
            send_workflow_completion_email,
        )

        settings = get_settings()
        if not settings.notification_email_enabled:
            return
        if not email_notifications_enabled(client, org_id, user_id, event_type):
            return

        ctx = dict(email_context or {})
        kind = str(ctx.get("kind") or "").strip()
        if kind == "workflow_completion":
            send_workflow_completion_email(
                client,
                settings,
                org_id=org_id,
                user_id=user_id,
                run_id=str(ctx.get("run_id") or ""),
                workflow_name=str(ctx.get("workflow_name") or "Workflow"),
                final_status=str(ctx.get("final_status") or "completed"),
            )
            return
        if kind == "swarm_completion":
            send_swarm_completion_email(
                client,
                settings,
                org_id=org_id,
                user_id=user_id,
                swarm_run_id=str(ctx.get("swarm_run_id") or ""),
                objective=str(ctx.get("objective") or "Multi-agent run"),
                final_recommendation=ctx.get("final_recommendation"),
                final_confidence=ctx.get("final_confidence"),
                decision_method=str(ctx.get("decision_method") or "majority_vote"),
                subtasks=list(ctx.get("subtasks") or []),
                dissenting_opinions=list(ctx.get("dissenting_opinions") or []),
            )
            return
        if kind == "assignment_completion":
            send_assignment_completion_email(
                client,
                settings,
                org_id=org_id,
                user_id=user_id,
                job_id=str(ctx.get("job_id") or ""),
                task_title=str(ctx.get("task_title") or title),
                requires_approval=bool(ctx.get("requires_approval")),
                final_status=str(ctx.get("final_status") or "completed"),
            )
            return
        if kind == "marketplace_install":
            send_marketplace_install_email(
                client,
                settings,
                org_id=org_id,
                user_id=user_id,
                asset_title=str(ctx.get("asset_title") or title),
                asset_type=str(ctx.get("asset_type") or ""),
                view_path=str(ctx.get("view_path") or entity_ref.get("result_url") or "/marketplace/installed"),
            )
            return

        if kind == "notice":
            from app.services.notification_email_service import send_notice_email

            send_notice_email(
                client,
                settings,
                org_id=org_id,
                user_id=user_id,
                headline=title,
                summary=body,
                view_path=str(entity_ref.get("result_url") or "/"),
                cta_label=str(ctx.get("cta_label") or "Open in Gravitre"),
            )
            return

        logger.info(
            "email channel requested without dispatch context event_type=%s user_id=%s",
            event_type,
            user_id,
        )
        _ = (title, body, entity_ref)
    except Exception as exc:  # noqa: BLE001
        logger.warning("notification email channel skipped event_type=%s: %s", event_type, exc)


def create_user_notification(
    client: Any,
    *,
    org_id: str,
    user_id: str,
    notification_type: str,
    title: str,
    body: str,
    url: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    channel_hints: dict[str, bool] | None = None,
    delivery_id: str | None = None,
) -> str | None:
    """Backward-compatible wrapper — prefer emit_notification for new call sites."""
    return emit_notification(
        client,
        org_id=org_id,
        user_id=user_id,
        event_type=notification_type,
        title=title,
        body=body,
        entity_ref={
            "entity_type": entity_type,
            "entity_id": entity_id,
            "result_url": url,
        },
        channel_hints=channel_hints,
        delivery_id=delivery_id,
    )
