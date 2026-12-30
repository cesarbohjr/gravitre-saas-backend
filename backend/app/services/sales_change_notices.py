"""Tells owners and admins that won sales went down, when approved Goal research measured it over two equal periods.

It reads the research record Core already keeps and asks no provider. Only a complete read of every deal counts. It gives no cause and
no forecast, and it plans, approves and starts nothing.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from app.core.logging import get_logger
from app.services.notice_delivery import settle, tell_owners

logger = get_logger(__name__)
KIND = "sales_down"
ENTITY = "sales_change"
_FRESH = timedelta(days=7)
_SHORTEST_DAYS = 7  # Shorter periods, and drops under a tenth, are noise.
_LEAST_DROP = Decimal("0.10")
_REPEAT = 10  # Percentage points: a fall this close to the one already told is the same news, measured on another day.
_PAGE = 200
_MOST_PAGES = 10
_NAMES = {"hubspot": "HubSpot", "salesforce": "Salesforce"}


def _obj(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _window(value: Any) -> tuple[date, date, Decimal] | None:
    try:
        start, end = date.fromisoformat(value["start"]), date.fromisoformat(value["endExclusive"])
        amount = Decimal(str(value["value"]))
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return None
    return (start, end, amount) if start < end and amount.is_finite() and amount >= 0 else None


def _comparison(packet: dict[str, Any]) -> dict[str, Any] | None:
    """Won sales in two equal periods, one right after the other, as the planner recorded them."""
    if packet.get("observedChange"):
        packet = _obj(packet["observedChange"])
        before, after, unit = packet.get("earlier"), packet.get("latest"), packet.get("unit")
    else:
        before, after, unit = packet.get("referencePeriod"), packet.get("baseline"), packet.get("currency")
    before, after, system = _window(before), _window(after), packet.get("sourceSystem")
    if (packet.get("metricKey") != "won_revenue" or not isinstance(system, str) or not system or not before or not after
            or before[1] != after[0] or before[1] - before[0] != after[1] - after[0] or not isinstance(unit, str) or not re.fullmatch("[A-Z]{3}", unit)):
        return None
    return {"system": system, "before": before, "after": after, "unit": unit}


def sales_finding(row: dict[str, Any]) -> dict[str, Any] | None:
    """What one research record says about won sales, or None if it says nothing. ``down`` is None when its own two readings disagree."""
    found = [c for c in (_comparison(_obj(row.get(key))) for key in ("targetResearch", "targetProposal")) if c]
    if not found or not row.get("objectiveId") or not row.get("environmentId"):
        return None
    first = found[0]
    was, now = first["before"][2], first["after"][2]
    drop = (was - now) / was if was else Decimal(0)
    down = drop >= _LEAST_DROP and (first["after"][1] - first["after"][0]).days >= _SHORTEST_DAYS
    return {**first, "environment": str(row["environmentId"]), "goalId": str(row["objectiveId"]), "drop": drop, "down": None if any(c != first for c in found) else down}


def _entity(org_id: str, finding: dict[str, Any]) -> str:
    """Won sales in one workspace environment, connected system and length of period: only that is replaced by a later measurement."""
    days = (finding["after"][1] - finding["after"][0]).days
    return str(uuid5(NAMESPACE_URL, f"gravitre:sales-change:{org_id}:{finding['environment']}:{finding['system']}:{days}"))


def _notice_id(entity: str, finding: dict[str, Any], user_id: str) -> str:
    measured = ":".join(str(v) for v in (finding["unit"], *finding["before"], *finding["after"]))
    return str(uuid5(NAMESPACE_URL, f"{entity}:{measured}:{user_id}"))


def _standing(client: Any, now: datetime, org_id: str | None = None) -> tuple[dict[tuple[str, str], dict[str, Any]], bool]:
    """``(findings, whole)``: the newest finding of a Goal still pursued, per workspace and thing measured, from the last few days."""
    newest: dict[tuple[str, str], dict[str, Any]] = {}
    goals: dict[tuple[str, str], bool] = {}
    for page in range(_MOST_PAGES):
        asked = (client.table("audit_logs")
                 .select("org_id,created_at,details->>objectiveId,details->>environmentId,details->targetResearch,details->targetProposal")
                 .eq("action", "objective.approved_research").gte("created_at", (now - _FRESH).isoformat())
                 .or_("details->>targetResearch.not.is.null,details->>targetProposal.not.is.null"))
        if org_id:
            asked = asked.eq("org_id", org_id)
        rows = asked.order("created_at", desc=True).order("id").range(page * _PAGE, page * _PAGE + _PAGE - 1).execute().data or []
        for row in rows:
            finding = sales_finding(row)
            if not finding or not timedelta(0) <= now.date() - finding["after"][1] <= _FRESH:
                continue
            org = str(row["org_id"])
            key, goal = (org, _entity(org, finding)), (org, finding["goalId"])
            if key in newest:
                continue
            if goal not in goals:
                goals[goal] = _pursued(client, *goal)
            if goals[goal]:
                newest[key] = {**finding, "at": str(row["created_at"])}
        if len(rows) < _PAGE:
            return newest, True
    return newest, False


def _pursued(client: Any, org_id: str, goal_id: str) -> bool:
    rows = client.table("goals").select("status").eq("org_id", org_id).eq("id", goal_id).limit(1).execute().data or []
    return bool(rows) and rows[0].get("status") == "active"


def _still_connected(client: Any, org_id: str, finding: dict[str, Any]) -> bool:
    """The system it was read from is still connected there. A connection made since may be another account's."""
    from app.connectors.constants import ACTIVE_CONNECTOR_STATUSES

    places = (client.table("environments").select("name").eq("org_id", org_id).eq("id", finding["environment"]).eq("is_active", True)
              .limit(1).execute().data or [])
    return bool(places and client.table("connectors").select("id").eq("org_id", org_id).eq("environment", places[0]["name"])
                .eq("type", finding["system"]).in_("status", sorted(ACTIVE_CONNECTOR_STATUSES)).is_("deleted_at", "null")
                .lte("created_at", finding["at"]).limit(1).execute().data)


def _number(value: Decimal) -> str:
    return f"{value:,.2f}".removesuffix(".00")


def _text(finding: dict[str, Any]) -> tuple[str, str]:
    (first, _, was), (start, end, now) = finding["before"], finding["after"]
    unit, system = finding["unit"], _NAMES.get(finding["system"], "Your connected system")
    days, last = (end - start).days, end - timedelta(days=1)
    return (f"{system} showed won sales down {_percent(finding)}% in the {days} days to {last.day} {last:%B}, compared with the {days} days before",
            f"{_number(now)} {unit} won from {start} through {last}, down from {_number(was)} {unit} from {first} through "
            f"{start - timedelta(days=1)}. Every won deal in both periods was counted. This doesn't show why, and it isn't a forecast.")


def _percent(finding: dict[str, Any]) -> int:
    return int(finding["drop"] * 100)


def _same_news(notice: dict[str, Any], finding: dict[str, Any], now: datetime) -> bool:
    """Both periods end on the day of the research, so the same fall has new dates every day. It is told again after a whole period, when it
    is clearly a different size, or when the figures for the same days were corrected."""
    title, body = _text(finding)
    if (notice["title"], notice["body"]) == (title, body):
        return True
    said, last = re.search(r" down (\d+)% ", notice["title"]), re.search(r" through (\S+), down from ", notice["body"])
    (start, end, _) = finding["after"]
    return bool(said and last and last[1] != str(end - timedelta(days=1)) and abs(int(said[1]) - _percent(finding)) < _REPEAT
                and now - datetime.fromisoformat(notice["created_at"]) < end - start)


def _notices(client: Any, org_id: str, entity: str) -> Any:
    return (client.table("notifications").select("id,user_id,title,body,created_at").eq("org_id", org_id).eq("entity_type", ENTITY)
            .eq("entity_id", entity).order("created_at", desc=True).limit(1000))


def run_sales_change_tick(client: Any, *, now: datetime | None = None) -> dict[str, int]:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    done = {"checked": 0, "told": 0, "settled": 0}
    findings, whole = _standing(client, now)
    keep: set[tuple[str, str]] = set()  # What is still news, or couldn't be checked.
    for (org_id, entity), finding in findings.items():
        done["checked"] += 1
        try:
            if finding["down"] is None:  # Nothing certain: earlier news stays in the inbox, and Voice stops saying it.
                keep.add((org_id, entity))
                continue
            if not finding["down"] or not _still_connected(client, org_id, finding):
                continue
            keep.add((org_id, entity))
            newest: dict[str, dict[str, Any]] = {}
            for notice in _notices(client, org_id, entity).execute().data or []:
                newest.setdefault(str(notice["user_id"]), notice)
            # Each owner on their own: one whose notice couldn't be saved, or who joined later, is told next time.
            has = {user: str(notice["id"]) for user, notice in newest.items() if _same_news(notice, finding, now)}
            title, body = _text(finding)
            sent, settled = tell_owners(client, org_id, id_for=lambda user, e=entity, f=finding: _notice_id(e, f, user), event_type=KIND,
                                        entity_type=ENTITY, entity_id=entity, title=title, body=body, goal_id=finding["goalId"], has=has)
            done["told"] += sent
            done["settled"] += settled
        except Exception as exc:  # noqa: BLE001 - one workspace can't stop the others
            keep.add((org_id, entity))
            logger.warning("sales change not told org_id=%s error=%s", org_id, type(exc).__name__)
    if whole:  # Recovered, set aside, disconnected or no longer recent.
        unread = client.table("notifications").select("org_id,entity_id").eq("entity_type", ENTITY).eq("is_read", False).limit(1000).execute().data or []
        for org_id, entity in {(str(r["org_id"]), str(r["entity_id"])) for r in unread} - keep:
            done["settled"] += settle(client, org_id, ENTITY, entity)
    return done


def notice_still_true(client: Any, *, org_id: str, user_id: str, notification_id: str, entity_id: str, now: datetime | None = None) -> bool:
    """The newest measurement of the same sales still shows that fall, for a Goal still pursued and a system still connected."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    finding = _standing(client, now, org_id)[0].get((org_id, entity_id))
    if not finding or not finding["down"] or not _still_connected(client, org_id, finding):
        return False
    notice = _notices(client, org_id, entity_id).eq("user_id", user_id).eq("id", notification_id).execute().data or []
    return bool(notice) and _same_news(notice[0], finding, now)
