"""What Voice says first when someone opens it, if they asked for that. It reads the shared inbox and adds no feed of its own.

Off until the person turns it on (Settings > Notifications). ``neutral`` says only that something is waiting; ``details`` names one
notice. Before anything is said: the person still belongs to the workspace, the notice is unread, not dismissed, not already said on
any device, still true, and of a kind they get in the app. Saying it approves and starts nothing.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.logging import get_logger
from app.services.notification_preference_service import VOICE_OPENING_KEY, channel_on, stored_preferences, voice_opening_mode

logger = get_logger(__name__)
_FRESH = timedelta(days=7)
_MOST = 20
_MOST_GOALS = 3  # Each is measured again before Voice opens. More than that would be a wait.
_RUN_ENDED = {"run_completed": "completed", "scheduled_run_completed": "completed", "run_failed": "failed", "scheduled_run_failed": "failed"}
# What needs the person comes before what is only news.
_RANK = {"approval_needed": 0, "run_failed": 1, "scheduled_run_failed": 1, "source_attention": 2, "sales_down": 3,
         "goal_behind_pace": 4, "briefing_ready": 5, "run_completed": 5, "scheduled_run_completed": 5}
_STORED_AS_SYSTEM = {"source": "source_attention", "goal": "goal_behind_pace", "sales_change": "sales_down", "business_briefing": "briefing_ready"}
_NUMBER = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")


@dataclass(frozen=True)
class VoiceOpening:
    text: str
    notification_ids: tuple[str, ...]  # Those this sentence tells the person about.
    gist: int = 0  # Heard less than this many characters, they weren't told.


def _kind(row: dict[str, Any]) -> str | None:
    """The kind of news it is. A source's, Goal's or sales notice is stored as ``system``; other system notices aren't said."""
    kind = _STORED_AS_SYSTEM.get(str(row.get("entity_type"))) if row["type"] == "system" else row["type"]
    return kind if kind in _RANK else None


def _still_true(client: Any, org_id: str, user_id: str, row: dict[str, Any]) -> bool:
    """A notice is said only while its request or run is in the state it names. A source's is settled when the source recovers."""
    if _kind(row) == "source_attention":
        return True
    if _kind(row) == "goal_behind_pace":
        from app.services.goal_pace_notices import notice_still_true

        return bool(row.get("entity_id")) and notice_still_true(client, org_id=org_id, user_id=user_id, goal_id=str(row["entity_id"]),
                                                                notification_id=str(row["id"]))
    if _kind(row) == "sales_down":
        from app.services import sales_change_notices

        return bool(row.get("entity_id")) and sales_change_notices.notice_still_true(
            client, org_id=org_id, user_id=user_id, notification_id=str(row["id"]), entity_id=str(row["entity_id"]))
    if _kind(row) == "briefing_ready":  # Until a newer one is asked for.
        from app.services.ops_notifications import org_member_user_ids

        if user_id not in org_member_user_ids(client, org_id, ["owner", "admin"]):
            return False  # They could open it when it was sent, and can't now.
        newest = (client.table("intelligence_overview_sweeps").select("id").eq("org_id", org_id).order("created_at", desc=True).limit(1).execute().data or [])
        return bool(newest) and str(newest[0]["id"]) == str(row.get("entity_id"))
    if row.get("entity_type") == "approval" and row.get("entity_id"):
        waiting = client.table("approvals").select("status").eq("org_id", org_id).eq("id", row["entity_id"]).limit(1).execute().data or []
        return bool(waiting) and waiting[0].get("status") == "pending"
    if row.get("entity_type") != "workflow_run" or not row.get("entity_id"):
        return False  # Nothing to check it against.
    found = client.table("workflow_runs").select("status").eq("org_id", org_id).eq("id", row["entity_id"]).limit(1).execute().data or []
    status = found[0].get("status") if found else None
    if row["type"] == "approval_needed":
        return status in ("pending_approval", "awaiting_approval")
    return status == _RUN_ENDED[row["type"]]


def _plain(text: Any) -> str:
    said = " ".join(str(text or "").split()).rstrip(".")
    return said if len(said) <= 140 else said[:140].rsplit(" ", 1)[0]


def _count(number: int) -> str:
    return _NUMBER[number] if number < len(_NUMBER) else str(number)


def choose_voice_opening(client: Any, *, org_id: str, user_id: str, now: datetime | None = None) -> VoiceOpening | None:
    """The one thing to say, or None. Reads only. Any failure means silence."""
    from app.services.notification_emitter import _still_belongs

    try:
        preferences = stored_preferences(client, org_id, user_id)
        mode = voice_opening_mode(preferences.get(VOICE_OPENING_KEY))
        if mode == "off" or not _still_belongs(client, org_id, user_id):
            return None
        since = ((now or datetime.now(timezone.utc)) - _FRESH).isoformat()
        rows = (client.table("notifications").select("id,type,title,entity_type,entity_id,created_at").eq("org_id", org_id)
                .eq("user_id", user_id).eq("is_read", False).eq("is_archived", False).is_("spoken_at", "null").in_("type", [*_RANK, "system"])
                .gte("created_at", since).order("created_at", desc=True).limit(_MOST).execute().data or [])
        read = len(rows)
        rows = [r for r in rows if _kind(r) and channel_on(preferences, _kind(r), "bell")]
        rows.sort(key=lambda r: _RANK[_kind(r)])  # Stable, so the newest of a kind stays first.
        unmeasured = {r["id"] for r in [r for r in rows if _kind(r) == "goal_behind_pace"][_MOST_GOALS:]}
        uncounted = read == _MOST or bool(unmeasured)  # Then a number would be a guess.
        true = [r for r in rows if r["id"] not in unmeasured and _still_true(client, org_id, user_id, r)]
    except Exception as exc:  # noqa: BLE001 - Voice opens as usual
        logger.warning("voice opening skipped org_id=%s error=%s", org_id, type(exc).__name__)
        return None
    if not true:
        return None
    if mode == "neutral":
        number = "several" if uncounted and len(true) > 1 else _count(len(true))
        # No question: a "yes" couldn't be answered without naming what this choice keeps unsaid.
        said = f"You have {number} new {'updates' if len(true) > 1 else 'update'} in your notifications."
        return VoiceOpening(said, tuple(str(r["id"]) for r in true), len(said) // 2)
    first, others = true[0], len(true) - 1
    title = _plain(first["title"])
    said = f"{title}. "
    if others:
        said += f"You also have {'several' if uncounted and others > 1 else _count(others)} other {'updates' if others > 1 else 'update'}. "
    # Asked only when Voice can answer it: it can look up a run. An approval's "yes" must never be loose in a conversation.
    then = ("It's on the Approvals page." if first["type"] == "approval_needed" else
            "It's in your notifications." if _kind(first) == "source_attention" else
            "It's on the Business briefing page." if _kind(first) == "briefing_ready" else
            "Want to talk about what you could do next?" if _kind(first) == "sales_down" else "Do you want to know more?")
    return VoiceOpening(said + then, (str(first["id"]),), len(title)) if title else None


def claim_voice_opening(client: Any, *, org_id: str, user_id: str, opening: VoiceOpening) -> bool:
    """Taken by one device at a time, right before it is said. False if it was read, dismissed or said meanwhile."""
    now = datetime.now(timezone.utc).isoformat()
    taken = (client.table("notifications").update({"spoken_at": now}).eq("org_id", org_id).eq("user_id", user_id)
             .in_("id", list(opening.notification_ids)).is_("spoken_at", "null").eq("is_read", False).eq("is_archived", False).execute().data or [])
    if len(taken) == len(opening.notification_ids):
        return True
    if taken:
        release_voice_opening(client, org_id=org_id, user_id=user_id, ids=tuple(str(r["id"]) for r in taken))
    return False


def release_voice_opening(client: Any, *, org_id: str, user_id: str, ids: tuple[str, ...]) -> None:
    """None of it was played: it may be said next time."""
    client.table("notifications").update({"spoken_at": None}).eq("org_id", org_id).eq("user_id", user_id).in_("id", list(ids)).execute()


def opening_for(settings: Any, *, org_id: str, user_id: str) -> VoiceOpening | None:
    """Chosen and claimed in one go, off the event loop."""
    from app.workflows.repository import get_supabase_client

    client = get_supabase_client(settings)
    opening = choose_voice_opening(client, org_id=org_id, user_id=user_id)
    try:
        return opening if opening and claim_voice_opening(client, org_id=org_id, user_id=user_id, opening=opening) else None
    except Exception as exc:  # noqa: BLE001 - Voice opens as usual
        logger.warning("voice opening not claimed org_id=%s error=%s", org_id, type(exc).__name__)
        return None
