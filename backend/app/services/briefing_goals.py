"""How a goal made from a business briefing is going, counted again over the list that briefing kept.

Which briefing and finding a goal came from is kept apart from the goal, where members can't write (``briefing_goals``). The list, what counts and the
target are read from that briefing, which nobody can change: editing the goal, moving a date or a newer list doesn't change what is counted. Each later
briefing looks the same records up again in the app they came from. What is settled for a record stays; once the dates have passed and nothing is
still to come, the count stands. Nothing here starts any work.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.services.business_assessment import Reading, count, moment
from app.services.renewals import SETTLED_DAYS

MAX_GOALS = 50  # For each briefing, those tried longest ago first.
LINK_DAYS = 7
SETTLED = "renewed_settled"  # Renewed, and the time for its payment to fail is over.
# What each list is called in a briefing, the app's records it is counted in, and the words for its counts. The first is what the goal is about.
PARTS: dict[str, dict[str, Any]] = {
    "renewals_at_risk": {"part": "renewals", "kind": "subscriptions", "noun": "customer", "good": "renewed", "metric": "Customers renewed", "settled": SETTLED_DAYS, "until": 60,
                         "words": {"renewed": "renewed", "ended": "ended", "pending": "still to be known", "unknown": "couldn't be told"}},
    "orders_at_risk": {"part": "deliveries", "kind": "orders", "noun": "order", "good": "in_time", "metric": "Orders sent in time", "settled": 1, "until": 1,
                       "words": {"in_time": "left in time", "late": "late", "part": "sent only in part", "cancelled": "cancelled", "pending": "still to go", "unknown": "couldn't be told"}},
}


class CannotCount(Exception):
    """A goal that can't be tied to this briefing, in words for the person who asked."""


def _part(finding: Any) -> dict[str, Any] | None:
    return PARTS.get(str(finding).partition(":")[2])


def _lists(client: Any, org_id: str, ids: list[str]) -> dict[str, dict[str, Any]]:
    """This workspace's own briefings alone."""
    rows = (client.table("intelligence_overview_sweeps").select("id,created_at,results->briefing->renewals,results->briefing->deliveries")
            .eq("org_id", org_id).in_("id", ids).in_("status", ["completed", "partial"]).execute().data or []) if ids else []
    return {str(r["id"]): r for r in rows}


def _link(client: Any, org_id: str, goal_id: str) -> dict[str, Any] | None:
    rows = client.table("briefing_goals").select("*").eq("org_id", org_id).eq("goal_id", goal_id).limit(1).execute().data or []
    return rows[0] if rows else None


def tie(client: Any, org_id: str, goal_id: str, briefing_id: str, finding: str, by: str | None, now: datetime) -> bool:
    """Ties a goal of this workspace to the finding it was made from, once. Asked again for the same one, it's done already: False."""
    what, row = _part(finding), _lists(client, org_id, [briefing_id]).get(briefing_id)
    kept = ((row or {}).get(what["part"]) or {}) if what else {}
    made = moment((row or {}).get("created_at"))
    if not kept.get("due") or not kept.get("goal") or made is None:
        raise CannotCount("This briefing has no list to count this goal from.")
    was = _link(client, org_id, goal_id)
    if was is None:
        if now - made > timedelta(days=LINK_DAYS):  # How it went may be known already.
            raise CannotCount("This briefing is more than a week old. Refresh it and make the goal from there.")
        try:
            client.table("briefing_goals").insert({"goal_id": goal_id, "org_id": org_id, "sweep_id": briefing_id, "finding": finding, "linked_by": by}).execute()
            return True
        except Exception:
            if (was := _link(client, org_id, goal_id)) is None:
                raise
    if (str(was["sweep_id"]), was["finding"]) != (briefing_id, finding):
        raise CannotCount("This goal is already counted from another briefing.")
    return False


def _enough_read(what: dict[str, Any], kept: dict[str, Any], readings: list[Reading]) -> bool:
    """Whether every account on the list was read far enough to say how its records went. What wasn't read would look gone, or paid."""
    accounts = {d["connector"] for d in kept["due"]}
    books = [r for r in readings if r.kind == what["kind"]]
    if any(r.rows is None or not r.complete for r in books) or accounts - {str(r.connector) for r in books}:
        return False
    if what["part"] != "renewals":
        return True
    bills = {str(r.connector): r for r in readings if r.kind == "invoices"}
    first = min((at for d in kept["due"] for p in d["plans"] if (at := moment(p["due"]))), default=None)
    for account in accounts:
        read = bills.get(account)
        if read is None or read.rows is None or first is None:
            return False
        # Newest first, so a part is enough when it goes back to before the first renewal.
        if not read.complete and not (read.newest_first and any(b.get("created") and b["created"] < first - timedelta(days=1) for b in read.rows)):
            return False
    return True


def _key(listed: dict[str, Any]) -> str:
    return f"{listed['connector']}:{listed['id']}"


def _missing(what: dict[str, Any], kept: dict[str, Any], readings: list[Reading]) -> set[str]:
    """Those of the list that the app no longer gives. That isn't the same as one it gives that can't be told."""
    have = {(str(r.connector), x["id"]) for r in readings if r.kind == what["kind"] for x in r.rows or []}
    return {_key(d) for d in kept["due"] if any((d["connector"], x) not in have for x in ([p["id"] for p in d["plans"]] if what["part"] == "renewals" else [d["id"]]))}


def _states(what: dict[str, Any], kept: dict[str, Any], readings: list[Reading], now: datetime, before: dict[str, str]) -> dict[str, str] | None:
    """How each record went, by its account and ID. None when too little was read to say."""
    from app.services import late_deliveries, renewals

    if not _enough_read(what, kept, readings):
        return None
    orders, missing = what["part"] == "deliveries", _missing(what, kept, readings)
    went = (late_deliveries if orders else renewals).how_listed(readings, kept["due"], now)
    listed_at, out = moment(kept["from"]) or now, {}
    for d, state in zip(kept["due"], went, strict=True):
        key = _key(d)
        was = before.get(key)
        if orders and state == "cancelled":
            if late_deliveries.already_late(d, listed_at):
                state = "late"
            elif late_deliveries.already_late(d, now):  # First seen cancelled once its date had passed: it may have been late before that.
                state = was if was in {"cancelled", "part"} else "unknown"
        # What was known of a record the app no longer gives still is. An order's date settles how it went. A renewal's payment can still
        # fail after it was first read, so it's settled only once that time is over.
        if was and ((orders and was in {"in_time", "late"}) or was == SETTLED or (key in missing and was not in {"pending", "renewed"})):
            state = was
        elif not orders and state == "renewed" and all((due := moment(p["due"])) and now >= due + timedelta(days=what["settled"]) for p in d["plans"]):
            state = SETTLED
        out[key] = state
    return out


def _tally(what: dict[str, Any], states: dict[str, str]) -> dict[str, int]:
    return {k: sum(s == k or (s == SETTLED and k == "renewed") for s in states.values()) for k in what["words"]}


def count_goals(client: Any, org_id: str, readings: list[Reading], now: datetime) -> int:
    """Counts every goal tied to a briefing that isn't over, from what was read for this one. How many were counted."""
    ours = lambda link, change: client.table("briefing_goals").update(change).eq("org_id", org_id).eq("goal_id", link["goal_id"])  # noqa: E731
    links = (client.table("briefing_goals").select("*").eq("org_id", org_id).eq("final", False)
             .order("tried_at", desc=False, nullsfirst=True).limit(MAX_GOALS).execute().data or [])
    lists, done = _lists(client, org_id, sorted({str(x["sweep_id"]) for x in links})), 0
    for link in links:
        what = _part(link["finding"])
        kept = ((lists.get(str(link["sweep_id"])) or {}).get(what["part"]) or {}) if what else {}
        until = moment(kept.get("to"))
        if (at := moment(link.get("counted_at"))) and at >= now:
            continue  # A newer briefing counted it already.
        states = _states(what, kept, readings, now, link.get("states") or {}) if what and kept.get("due") and until else None
        if what is None or until is None or states is None:
            ours(link, {"tried_at": now.isoformat()}).execute()
            continue
        over = now >= until + timedelta(days=what["settled"]) and ("pending" not in states.values() or now >= until + timedelta(days=what["until"]))
        change = ours(link, {"states": states, "counted_at": now.isoformat(), "tried_at": now.isoformat(), "final": over})
        # Counted by another briefing meanwhile: that one stands, and the next goes on from it.
        change = change.eq("counted_at", link["counted_at"]) if link.get("counted_at") else change.is_("counted_at", "null")
        done += bool(change.execute().data)
    return done


def _day(text: str | None) -> str:
    when = moment(text)
    return f"{when:%B} {when.day}" if when else "a day not known"


def how_it_goes(client: Any, org_id: str, goal_id: str) -> dict[str, Any] | None:
    """The same words for every app that shows or says it. None for a goal that isn't tied to such a list."""
    link = _link(client, org_id, goal_id)
    what = _part(link["finding"]) if link else None
    if link is None or what is None:
        return None
    row = _lists(client, org_id, [str(link["sweep_id"])]).get(str(link["sweep_id"])) or {}
    kept = row.get(what["part"]) or {}
    if not kept.get("due"):
        return None
    target, total, words = (kept.get("goal") or {}).get("target"), len(kept["due"]), what["words"]
    out = {"metric": what["metric"], "target": target, "total": total, "from": kept["from"], "to": kept["to"], "definition_version": (kept.get("definition") or {}).get("version"),
           "counted": (kept.get("definition") or {}).get(what["good"]), "before": _before(kept, what), "state": "not_counted", "value": None, "counts": None, "read_at": None}
    listed = f"The {count(total, what['noun'])} listed on {_day(row['created_at'])}"
    # Its app was removed, or not enough of it was read. Said for as long as that lasts.
    tried, last = moment(link.get("tried_at")), moment(link.get("counted_at"))
    failed = f" It couldn't be counted on {_day(link['tried_at'])}, because not enough of its app could be read." if tried and (last is None or tried > last) else ""
    if not link.get("states"):
        return {**out, "title": "Not counted yet", "text": f"{listed} {'is' if total == 1 else 'are'} counted each time your business briefing is refreshed.{failed}"}
    counts, read_at = _tally(what, link["states"]), link["counted_at"]
    # Cancelled before its date had passed: nothing was left to send in time, so the target doesn't ask for it.
    good, needed = counts[what["good"]], None if target is None else max(target - counts.get("cancelled", 0), 0)
    state = ("under_way" if not link["final"] else "recorded" if not needed else "reached" if good >= needed else "not_known" if good + counts["unknown"] + counts["pending"] >= needed else "missed")
    rest = ", ".join(f"{counts[k]} {word}" for k, word in words.items() if k != what["good"] and counts[k])
    told_text = f"{good} of {count(total, what['noun'])} {words[what['good']]}{' so far' if state == 'under_way' else ''}{'. ' + rest if rest else ''}."
    if target is not None and needed is not None:
        told_text += f" The goal was {target}{f', less {target - needed} cancelled since' if needed != target else ''}."
    return {**out, "state": state, "value": good, "counts": counts, "read_at": read_at, "text": f"{told_text} Read on {_day(read_at)}. It doesn't say why.{failed.replace('be counted', 'be counted again')}",
            "title": {"under_way": f"{good} so far", "recorded": "Counted", "reached": "Reached", "missed": "Missed", "not_known": "Couldn't be told"}[state]}


def tied_goals(client: Any, org_id: str, limit: int) -> list[dict[str, Any]]:
    """This workspace's goals that are counted from a briefing, newest first. Each member can see every goal on the Goals page."""
    links = client.table("briefing_goals").select("goal_id").eq("org_id", org_id).order("created_at", desc=True).limit(limit).execute().data or []
    return _goals(client, org_id, [str(x["goal_id"]) for x in links])


def _goals(client: Any, org_id: str, ids: list[str]) -> list[dict[str, Any]]:
    return (client.table("goals").select("id,objective,status").eq("org_id", org_id).in_("id", ids).order("created_at", desc=True).execute().data or []) if ids else []


def told_goal(client: Any, org_id: str, goal_id: str) -> dict[str, Any] | None:
    """One such goal and how it goes, in the words its page shows. None when it isn't counted from a briefing."""
    went = how_it_goes(client, org_id, goal_id)
    goal = next(iter(_goals(client, org_id, [goal_id])), None) if went else None
    return {"objectiveId": goal["id"], "statement": goal["objective"], "status": goal["status"], "countedFromBriefing": went} if goal else None


def _before(kept: dict[str, Any], what: dict[str, Any]) -> dict[str, Any] | None:
    """How the last ones had gone when the goal was suggested, where that was known."""
    last = kept.get("last")
    return {"value": last[what["good"]], "total": last.get("counted", last["total"]), "from": last["from"], "to": last["to"]} if last else None
