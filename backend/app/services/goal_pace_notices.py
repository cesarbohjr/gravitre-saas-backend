"""Tells owners and admins that a Goal is measurably behind the target they confirmed, once per target period, in the shared inbox.

Only the canonical Goal measurement counts: results re-read from their source for a confirmed, dated target. Missing, stale or
contradictory evidence tells nobody anything. Not a forecast and no cause is given; it plans, approves and starts nothing.
"""
from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from threading import Lock
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from app.core.logging import get_logger

logger = get_logger(__name__)
KIND = "goal_behind_pace"
_PAGE = 50
_BUDGET_S = 60.0
# Early days and small gaps are noise. Only whole days that have passed count, so nobody is behind for a day that has just begun.
_DAYS_PASSED = 3
_PERIOD_PASSED = 0.25
_SHORT_BY = 0.10
_tick_lock = Lock()
# Where each list was left. A new process starts somewhere at random, so frequent restarts don't keep favouring the same Goals.
_left_at: dict[str, str | None] = {"goals": str(uuid4()), "notices": str(uuid4())}


def goal_pace(client: Any, org_id: str, goal_id: str, *, now: datetime | None = None) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """``(state, goal, pace)``. State is behind, fine, closed (stopped, or its period ended) or unknown (nothing may be said)."""
    from app.services.objective_capability_composer import _revision_id, load_objective, objective_progress
    from app.services.objective_completion import agreed_dated_target, validated_dated_outcome

    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    goal = load_objective(client, org_id, goal_id)
    if not goal or goal.get("status") != "active":
        return "closed", {}, {}
    metrics = goal.get("success_metrics") or {}
    contract, revision = metrics.get("contract") or {}, _revision_id(goal.get("plan"))
    bound = contract.get("environmentId")
    dates = agreed_dated_target(contract, bound)
    if dates and now.date() > dates[1]:
        return "closed", goal, {}
    if metrics.get("promotion") or not dates or not revision:
        return "unknown", goal, {}
    outcome = validated_dated_outcome(objective_progress(client, org_id, goal_id, decision_at=now), contract, bound,
                                      objective_id=goal_id, revision_id=revision, now=now)
    if not outcome:
        return "unknown", goal, {}
    pace = {**outcome, **_even_pace(outcome, now.date())}
    return ("behind" if outcome["status"] == "behind" and pace["worthSaying"] else "fine"), goal, pace


def _even_pace(outcome: dict[str, Any], today: date) -> dict[str, Any]:
    start, end = date.fromisoformat(outcome["windowStart"]), date.fromisoformat(outcome["windowEnd"])
    days, passed = (end - start).days + 1, (today - start).days
    even = outcome["target"] * passed / days
    return {"even": even, "evenBy": str(today - timedelta(days=1)),
            "worthSaying": passed >= _DAYS_PASSED and passed / days >= _PERIOD_PASSED and outcome["measured"] <= even * (1 - _SHORT_BY)}


def _amount(value: float, currency: str | None) -> str:
    return f"{currency} {value:,.2f}" if currency else f"{value:,.1f}".removesuffix(".0")


def _body(pace: dict[str, Any]) -> str:
    money = pace.get("currency")
    return (f"Verified so far: {_amount(pace['measured'], money)} of {_amount(pace['target'], money)}, due {pace['windowEnd']}. "
            f"An even pace would have been {_amount(pace['even'], money)} by the end of {pace['evenBy']}. This counts only results from "
            "this Goal's own work that Gravitre checked in the source. It isn't a forecast.")


def notice_id(org_id: str, goal_id: str, pace: dict[str, Any], user_id: str) -> str:
    """One per person, target and period: the same news from any server is the same notice."""
    about = f"{org_id}:{goal_id}:{pace['windowStart']}:{pace['windowEnd']}:{pace['target']}:{pace.get('currency')}"
    return str(uuid5(NAMESPACE_URL, f"gravitre:goal-pace:{about}:{user_id}"))


def notice_still_true(client: Any, *, org_id: str, user_id: str, goal_id: str, notification_id: str) -> bool:
    """Measured again now, and about the target and period the notice names."""
    state, _, pace = goal_pace(client, org_id, goal_id)
    return state == "behind" and notification_id == notice_id(org_id, goal_id, pace, user_id)


def run_goal_pace_tick(client: Any, *, now: datetime | None = None, budget_s: float = _BUDGET_S) -> dict[str, int]:
    """Goals with a dated target and unread notices, in turn. What doesn't fit the time is first next time."""
    done = {"checked": 0, "told": 0, "settled": 0}
    if not _tick_lock.acquire(blocking=False):
        return done
    try:
        until, seen = time.monotonic() + budget_s, set()
        lists = [_in_turn(client, "goals"), _in_turn(client, "notices")]
        while lists:
            for each in list(lists):
                if time.monotonic() >= until:
                    return done
                found = next(each, None)
                if found is None:
                    lists.remove(each)
                elif found not in seen:
                    seen.add(found)
                    _check(client, *found, now, done)
        return done
    finally:
        _tick_lock.release()


def _check(client: Any, org_id: str, goal_id: str, now: datetime | None, done: dict[str, int]) -> None:
    done["checked"] += 1
    try:
        state, goal, pace = goal_pace(client, org_id, goal_id, now=now)
        if state == "behind":
            done["told"] += _tell(client, org_id, goal, pace, done)
        elif state in ("fine", "closed"):
            done["settled"] += _settle(client, org_id, goal_id)
    except Exception as exc:  # noqa: BLE001 - one Goal can't stop the others
        logger.warning("goal pace not checked org_id=%s goal_id=%s error=%s", org_id, goal_id, type(exc).__name__)


def _in_turn(client: Any, name: str) -> Iterator[tuple[str, str]]:
    """One page from where the last one was left, moving on only past what was handed out."""
    from app.services.objective_capability_composer import GOAL_CATEGORY

    if name == "goals":
        asked = (client.table("goals").select("id,org_id").eq("category", GOAL_CATEGORY).eq("status", "active")
                 .eq("success_metrics->contract->target->window->>kind", "dated"))
    else:
        asked = (client.table("notifications").select("id,org_id,entity_id").eq("entity_type", "goal").eq("type", "system")
                 .eq("is_read", False).eq("is_archived", False))
    try:
        rows = (asked.gt("id", _left_at[name]) if _left_at[name] else asked).order("id").limit(_PAGE).execute().data or []
    except Exception as exc:  # noqa: BLE001 - the other list is still read
        logger.warning("goal pace list not read list=%s error=%s", name, type(exc).__name__)
        return
    for row in rows:
        _left_at[name] = str(row["id"])
        goal_id = row["id"] if name == "goals" else row.get("entity_id")
        if goal_id:
            yield str(row["org_id"]), str(goal_id)
    if len(rows) < _PAGE:
        _left_at[name] = None


def _tell(client: Any, org_id: str, goal: dict[str, Any], pace: dict[str, Any], done: dict[str, int]) -> int:
    from app.services.notification_emitter import emit_notification
    from app.services.ops_notifications import org_member_user_ids

    goal_id = str(goal["id"])
    ids = {notice_id(org_id, goal_id, pace, user): user for user in org_member_user_ids(client, org_id, ["owner", "admin"])}
    if not ids:
        return 0
    known: set[str] = set()
    for i in range(0, len(ids), 100):
        found = client.table("notifications").select("id").eq("org_id", org_id).in_("id", list(ids)[i:i + 100]).execute().data or []
        known |= {str(r["id"]) for r in found}
    name = " ".join(str(goal.get("objective") or "").split())[:160] or "A Goal"
    told = 0
    for nid, user in ids.items():
        if nid not in known and emit_notification(
                client, org_id=org_id, user_id=user, event_type=KIND, title=f"Behind pace: {name}", body=_body(pace),
                entity_ref={"entity_type": "goal", "entity_id": goal_id, "result_url": f"/goals/{goal_id}"},
                channel_hints={"bell": True, "email": True, "slack": True},
                email_context={"kind": "notice", "cta_label": "Open the Goal"}, delivery_id=nid):
            told += 1
    done["settled"] += _settle(client, org_id, goal_id, keep=set(ids))  # An earlier target or period is no longer the news.
    return told


def _settle(client: Any, org_id: str, goal_id: str, *, keep: set[str] | None = None) -> int:
    """Nobody needs to look at it any more, on any device."""
    from app.services.notification_live_bus import tell

    unread = (client.table("notifications").select("id").eq("org_id", org_id).eq("entity_type", "goal").eq("type", "system")
              .eq("entity_id", goal_id).eq("is_read", False).limit(1000).execute().data or [])
    old = [str(r["id"]) for r in unread if str(r["id"]) not in (keep or set())]
    settled = 0
    for i in range(0, len(old), 100):
        rows = (client.table("notifications").update({"is_read": True}).eq("org_id", org_id).in_("id", old[i:i + 100])
                .eq("is_read", False).execute().data or [])
        for row in rows:
            tell(org_id, str(row["user_id"]), str(row["id"]), "read")
        settled += len(rows)
    return settled
